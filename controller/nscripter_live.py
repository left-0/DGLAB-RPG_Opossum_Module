"""Reversible audio observation for the checked Lilitales NScripter build."""
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time

from nscripter_audio import catalogue, nscripter_content

BRIDGE = '.dglab-nscripter'
SOURCES = ('nscript.dat', 'system.lua')
STOCK = ('d74b6505e998607bd18ac6fe202c3bb5d430ff59a035c4d41df9b755567f5440',
         '8c7760b523f97585bcf8e23b16a13dcd92e1a26ee391a9a3b360f9d06ef60ee8')
EXE = 'Lilitales_cn.exe'
STOCK_EXE = 'ab25fb3da24e16dbdc51fff82af0f940384938e53a4b6d0a5effd771c639e616'
XOR = bytes(value ^ 0x84 for value in range(256))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def running_here(folder):
    if sys.platform != 'win32':
        return False
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)

    class Entry(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('usage', wintypes.DWORD), ('pid', wintypes.DWORD),
                    ('heap', ctypes.c_size_t), ('module', wintypes.DWORD), ('threads', wintypes.DWORD),
                    ('parent', wintypes.DWORD), ('priority', wintypes.LONG), ('flags', wintypes.DWORD),
                    ('exe', wintypes.WCHAR * 260)]

    def configure(name, result, *arguments):
        function = getattr(kernel, name)
        function.argtypes, function.restype = arguments, result
        return function

    snapshot = configure('CreateToolhelp32Snapshot', wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD)(2, 0)
    if not snapshot or snapshot == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    first = configure('Process32FirstW', wintypes.BOOL, wintypes.HANDLE, ctypes.POINTER(Entry))
    advance = configure('Process32NextW', wintypes.BOOL, wintypes.HANDLE, ctypes.POINTER(Entry))
    open_process = configure('OpenProcess', wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    read_path = configure('QueryFullProcessImageNameW', wintypes.BOOL, wintypes.HANDLE, wintypes.DWORD,
                          wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
    close = configure('CloseHandle', wintypes.BOOL, wintypes.HANDLE)
    names = {candidate.name.casefold() for candidate in folder.glob('*.exe')}
    entry = Entry(size=ctypes.sizeof(Entry))
    try:
        present = first(snapshot, ctypes.byref(entry))
        while present:
            if entry.exe.casefold() in names:
                process = open_process(0x1000, False, entry.pid)
                if process:
                    try:
                        buffer = ctypes.create_unicode_buffer(32768)
                        count = wintypes.DWORD(len(buffer))
                        if read_path(process, 0, buffer, ctypes.byref(count)) and Path(buffer.value).resolve().parent == folder:
                            return True
                    finally:
                        close(process)
            present = advance(snapshot, ctypes.byref(entry))
    finally:
        close(snapshot)
    return False


def linked(folder):
    return folder and (Path(folder)/BRIDGE/'installed.json').is_file()


def _files(root):
    return tuple((root/name).read_bytes() for name in SOURCES)


def _patched(stock, plugin):
    script = stock[0].translate(XOR)
    for before, after in ((b'_bgm $bgm_str', b'glbm $bgm_str'), (b'_bgmstop', b'glbmstop'), (b'_stop', b'glstp')):
        pattern = rb'(?m)^' + re.escape(before) + rb'(?=\r?$)'
        script, count = re.subn(pattern, after, script)
        if count != 1 or len(before) != len(after):
            raise ValueError('找不到经验证的莉莉传说播放指令')
    return script.translate(XOR), stock[1]+b'\r\n'+plugin.read_bytes()


def _replace(path, data):
    temp = path.with_name('.dglab-'+path.name+'.tmp')
    with temp.open('xb') as stream:
        stream.write(data)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _update(folder, before, after):
    completed = 0
    try:
        for name, data in zip(SOURCES, after):
            _replace(folder/name, data)
            completed += 1
    except OSError:
        for name, data in zip(SOURCES[:completed], before[:completed]):
            _replace(folder/name, data)
        raise


def install_nscripter(folder, plugin):
    root = nscripter_content(folder)
    if root is None or not (root/EXE).is_file() or digest((root/EXE).read_bytes()) != STOCK_EXE:
        raise ValueError('实时联动目前适配已核验的《莉莉传说》版本，可继续使用 NS2 音频库。')
    if running_here(root):
        raise ValueError('请完全退出游戏后再安装实时联动。')
    state = root/BRIDGE
    if state.is_symlink() or not state.resolve().is_relative_to(root):
        raise ValueError('NScripter 适配目录指向游戏目录之外。')
    manifest = state/'installed.json'
    original = _files(root)
    state.mkdir(exist_ok=True)
    if manifest.is_file():
        stock = _files(state)
        allowed = json.loads(manifest.read_text(encoding='utf-8'))
        if list(map(digest, original)) != allowed or tuple(map(digest, stock)) != STOCK:
            raise ValueError('游戏脚本或备份已变化，暂不能覆盖。')
    else:
        stock = original
        if tuple(map(digest, stock)) != STOCK:
            raise ValueError('不是已核验的《莉莉传说》脚本，保留游戏现有文件。')
        for name, data in zip(SOURCES, stock):
            target = state/name
            if not target.exists():
                with target.open('xb') as stream:
                    stream.write(data)
        if _files(state) != stock:
            raise ValueError('已有的脚本备份与游戏版本不一致。')
    patched = _patched(stock, Path(plugin))
    _update(root, original, patched)
    try:
        _replace(manifest, json.dumps(list(map(digest, patched))).encode('utf-8'))
    except OSError:
        _update(root, patched, original)
        raise
    return state


def restore_nscripter(folder):
    root = Path(folder).resolve()
    if running_here(root):
        raise ValueError('请完全退出游戏后再还原实时联动。')
    state = root/BRIDGE
    manifest = state/'installed.json'
    current, stock = _files(root), _files(state)
    expected = json.loads(manifest.read_text(encoding='utf-8'))
    if list(map(digest, current)) != expected or tuple(map(digest, stock)) != STOCK:
        raise ValueError('游戏脚本或备份已变化，暂不能覆盖。')
    _update(root, current, stock)
    try:
        manifest.unlink()
    except OSError:
        _update(root, stock, current)
        raise


class NsPlayback:
    """Follow only new commands. Loops and natural endings use media duration."""
    def __init__(self, folder, *, clock=time.monotonic, running=running_here):
        self.root = Path(folder).resolve()
        self.path = self.root/BRIDGE/'audio.tsv'
        self.clock, self.running = clock, running
        self.next_check = 0
        self.alive = False
        self.active, self.durations = {}, {}
        self.sequence = 0
        self.session, self.position = b'', 0
        try:
            with self.path.open('rb') as stream:
                self.session = stream.readline(256)
                self.position = stream.seek(0, os.SEEK_END)
        except FileNotFoundError:
            pass

    def emit(self, track, action, **fields):
        self.sequence += 1
        return dict(track, eventId=self.sequence, session='ns2-'+digest(self.session)[:20],
                    source='audio', audioAction=action, gameRoot=str(self.root), **fields)

    def end(self, channel):
        track = self.active.pop(channel, None)
        return [self.emit(track['event'], 'stop')] if track else []

    def stop_all(self):
        return [event for channel in list(self.active) for event in self.end(channel)]

    def command(self, raw, now):
        try:
            action, channel, loop, name = raw.decode('cp932').strip('\r\n').split('\t', 3)
        except (UnicodeError, ValueError):
            return []
        if action == 'quit':
            return self.stop_all()
        if channel != 'bgm' and (not channel.isdecimal() or len(channel)>3):
            return []
        if action not in ('start', 'stop'):
            return []
        events = self.end(channel)
        if action == 'stop':
            return events
        identity = name.lower().replace('\\', '/')
        clip = catalogue(self.root).get(identity)
        if clip is None:
            return events
        if identity not in self.durations:
            from media import duration_ms
            try:
                self.durations[identity] = duration_ms(clip.read()[0])
            except (OSError, ValueError):
                return events
        duration = self.durations[identity]
        track = dict(playbackId=str(self.sequence+1), audioKind=clip.kind,
                     audioName=clip.name.with_suffix('').as_posix(), durationMs=duration)
        self.active[channel] = dict(event=track, loop=loop=='1', deadline=now+duration/1000, index=0)
        return events+[self.emit(track, 'start')]

    def poll(self):
        now = self.clock()
        if now >= self.next_check:
            self.next_check = now+0.6
            self.alive = self.running(self.root)
        if not self.alive:
            return self.stop_all()
        events = []
        try:
            with self.path.open('rb') as stream:
                session = stream.readline(256)
                if not session.startswith(b'DGLABNS\t') or not session.endswith(b'\n'):
                    return self.stop_all()
                if self.session != session:
                    events.extend(self.stop_all())
                    self.session, self.position = session, stream.tell()
                stream.seek(self.position)
                for _ in range(250):
                    line = stream.readline(2048)
                    if not line.endswith(b'\n'):
                        break
                    self.position = stream.tell()
                    events.extend(self.command(line, now))
        except FileNotFoundError:
            return self.stop_all()
        for channel, track in list(self.active.items()):
            if now < track['deadline']:
                continue
            if track['loop']:
                step = track['event']['durationMs']/1000
                count = int((now-track['deadline'])//step)+1
                track['index'] += count
                track['deadline'] += count*step
                events.append(self.emit(track['event'], 'start', loopIndex=track['index']))
            else:
                events.extend(self.end(channel))
        return events
