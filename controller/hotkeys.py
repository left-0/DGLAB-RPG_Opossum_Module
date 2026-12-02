"""Windows global playback hotkeys, isolated from the Tk message thread."""
import sys
import threading


def parse_hotkey(text):
    parts = [part.strip().upper() for part in text.split('+') if part.strip()]
    modifiers = {'ALT': 1, 'CTRL': 2, 'CONTROL': 2, 'SHIFT': 4, 'WIN': 8}
    if not parts:
        raise ValueError('快捷键不能为空')
    mask = 0
    for part in parts[:-1]:
        if part not in modifiers:
            raise ValueError('修饰键支持 Ctrl、Alt、Shift、Win')
        mask |= modifiers[part]
    key = parts[-1]
    if key.startswith('F') and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        code = 111+int(key[1:])
    elif len(key) == 1 and key.isascii() and key.isalnum():
        code = ord(key)
    else:
        raise ValueError('主键支持字母、数字、F1～F24')
    if not mask:
        raise ValueError('全局快捷键请至少使用一个修饰键')
    return mask | 0x4000, code


class GlobalHotkeys:
    def __init__(self, play, stop, notify, increase="Ctrl+Alt+F9", decrease="Ctrl+Alt+F8", reset="Ctrl+Alt+F10"):
        keys = (play, stop, increase, decrease, reset)
        self.bindings = [(index, *parse_hotkey(key)) for index, key in enumerate(keys, 1)]
        if len({binding[1:] for binding in self.bindings}) != len(keys):
            raise ValueError('全局快捷键不能重复')
        self.notify = notify
        self.thread_id = None
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        if sys.platform != 'win32':
            self.ready.set()
            return
        import ctypes
        from ctypes import wintypes
        user = ctypes.windll.user32
        self.thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        msg = wintypes.MSG()
        user.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        for identity, modifiers, key in self.bindings:
            if not user.RegisterHotKey(None, identity, modifiers, key):
                self.notify('hotkey_error', '快捷键被其他程序占用，请到波形控制页更换')
        self.ready.set()
        try:
            while user.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312:
                    self.notify('wave_hotkey', {1:'play', 2:'stop', 3:'increase', 4:'decrease', 5:'reset'}[msg.wParam])
        finally:
            for identity, _, _ in self.bindings:
                user.UnregisterHotKey(None, identity)

    def close(self):
        self.ready.wait(timeout=1)
        if self.thread_id:
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, 0x0012, 0, 0)
            self.thread.join(timeout=1)
