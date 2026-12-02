"""Read-only game process watches and bounded per-game session liveness."""
from collections import deque
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import sys
import time


class WindowsGameProcesses:
    def __init__(self, folder, preferred_pid=None):
        self.handles = []
        self.uncertain = False
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        def bind(name, result, *args):
            function = getattr(self.kernel, name)
            function.argtypes, function.restype = args, result
            return function
        class Entry(ctypes.Structure):
            _fields_ = [('size', wintypes.DWORD), ('usage', wintypes.DWORD), ('pid', wintypes.DWORD),
                        ('heap', ctypes.c_size_t), ('module', wintypes.DWORD), ('threads', wintypes.DWORD),
                        ('parent', wintypes.DWORD), ('priority', wintypes.LONG), ('flags', wintypes.DWORD),
                        ('exe', wintypes.WCHAR*260)]
        snapshot = bind('CreateToolhelp32Snapshot', wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD)(2, 0)
        if not snapshot or snapshot == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        first = bind('Process32FirstW', wintypes.BOOL, wintypes.HANDLE, ctypes.POINTER(Entry))
        advance = bind('Process32NextW', wintypes.BOOL, wintypes.HANDLE, ctypes.POINTER(Entry))
        open_process = bind('OpenProcess', wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        read_path = bind('QueryFullProcessImageNameW', wintypes.BOOL, wintypes.HANDLE, wintypes.DWORD,
                         wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
        self.close_handle = bind('CloseHandle', wintypes.BOOL, wintypes.HANDLE)
        self.wait = bind('WaitForSingleObject', wintypes.DWORD, wintypes.HANDLE, wintypes.DWORD)
        names = {path.name.casefold() for path in folder.glob('*.exe')}
        entry = Entry(size=ctypes.sizeof(Entry))
        matches = []
        try:
            present = first(snapshot, ctypes.byref(entry))
            while present:
                if entry.exe.casefold() in names:
                    handle = open_process(0x1000 | 0x100000, False, entry.pid)
                    if handle:
                        path = ctypes.create_unicode_buffer(32768)
                        length = wintypes.DWORD(len(path))
                        if read_path(handle, 0, path, ctypes.byref(length)) and Path(path.value).resolve().parent == folder:
                            is_unity_player = (folder/(Path(path.value).stem+'_Data')).is_dir()
                            matches.append((entry.pid, entry.parent, handle, is_unity_player))
                        else:
                            self.close_handle(handle)
                    else:
                        self.uncertain = True
                present = advance(snapshot, ctypes.byref(entry))
        finally:
            self.close_handle(snapshot)
        preferred = [handle for pid, parent, handle, unity in matches if pid == preferred_pid]
        pids = {pid for pid, parent, handle, unity in matches}
        roots = [handle for pid, parent, handle, unity in matches if parent not in pids]
        # A launcher can remain alive after its child game exits. Unity's
        # executable is identified by its own adjacent <exe-name>_Data folder.
        unity_pids = {pid for pid, parent, handle, unity in matches if unity}
        players = [handle for pid, parent, handle, unity in matches if unity and parent not in unity_pids]
        self.handles = preferred or players or roots or [handle for pid, parent, handle, unity in matches]
        for pid, parent, handle, unity in matches:
            if handle not in self.handles:
                self.close_handle(handle)

    def alive(self):
        if any(self.wait(handle, 0) != 0 for handle in self.handles):
            return True
        return None if self.uncertain and not self.handles else False

    def close(self):
        for handle in self.handles:
            self.close_handle(handle)
        self.handles.clear()


def process_watch(folder, pid=None):
    folder = Path(folder).resolve()
    if sys.platform != 'win32' or not any(folder.glob('*.exe')):
        return None
    return WindowsGameProcesses(folder, pid)


class GameSessions:
    def __init__(self, clock=time.monotonic, factory=process_watch):
        self.clock, self.factory = clock, factory
        self.records, self.current = {}, {}
        self.retired = deque(maxlen=512)
        self.next_poll = 0

    def _end(self, key, reason):
        record = self.records.pop(key, None)
        if record and record['watch']:
            record['watch'].close()
        if self.current.get(key[0]) == key[1]:
            self.current.pop(key[0], None)
        if key not in self.retired:
            self.retired.append(key)
        return key[1], reason

    def observe(self, event):
        session, root = event.get('session'), event.get('gameRoot')
        if not isinstance(session, str) or not 1 <= len(session) <= 128 or not isinstance(root, str) or not root:
            return event.get('source') != 'lifecycle', []
        folder = Path(root).resolve()
        if folder.name.casefold() == 'www' and (folder/'data/System.json').is_file():
            folder = folder.parent
        root = os.path.normcase(str(folder))
        key, now, ended = (root, session), self.clock(), []
        if key in self.retired:
            return False, ended
        if event.get('source') == 'lifecycle' and event.get('action') == 'closed':
            ended.append(self._end(key, '游戏已退出或重新加载'))
            return False, ended
        previous = self.current.get(root)
        if previous is not None and previous != session:
            ended.append(self._end((root, previous), '游戏会话已重启'))
        record = self.records.get(key)
        if record is None:
            try:
                watch = self.factory(folder, event.get('processId'))
            except OSError:
                watch = None
            record = self.records[key] = dict(watch=watch, last_seen=now, heartbeat=False)
            self.current[root] = session
        if record['watch'] and record['watch'].alive() is False:
            ended.append(self._end(key, '游戏进程已退出'))
            return False, ended
        record['last_seen'] = now
        record['heartbeat'] |= event.get('sessionHeartbeat') is True or (
            event.get('source') == 'lifecycle' and event.get('action') == 'heartbeat')
        return True, ended

    def poll(self):
        now = self.clock()
        if now < self.next_poll:
            return []
        self.next_poll = now+.25
        ended = []
        for key, record in list(self.records.items()):
            if record['watch'] and record['watch'].alive() is False:
                ended.append(self._end(key, '游戏进程已退出'))
            elif record['heartbeat'] and now-record['last_seen'] > 3.5:
                ended.append(self._end(key, '游戏会话已失联'))
        return ended

    def close(self):
        for record in self.records.values():
            if record['watch']:
                record['watch'].close()
        self.records.clear()
        self.current.clear()
