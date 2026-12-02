"""Receive Windows Explorer file drops on a Tk widget."""
from collections import deque
import ctypes
from ctypes import wintypes


class WindowsFileDrop:
    def __init__(self, area, on_files):
        self.area = area
        self.on_files = on_files
        shell = ctypes.windll.shell32
        controls = ctypes.windll.comctl32
        size_t = ctypes.c_size_t
        result_t = ctypes.c_ssize_t
        handler_t = ctypes.WINFUNCTYPE(result_t, wintypes.HWND, wintypes.UINT,
                                       wintypes.WPARAM, wintypes.LPARAM, size_t, size_t)

        self.accept = shell.DragAcceptFiles
        self.accept.argtypes = (wintypes.HWND, wintypes.BOOL)
        self.accept.restype = None
        self.query = shell.DragQueryFileW
        self.query.argtypes = (wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT)
        self.query.restype = wintypes.UINT
        self.finish = shell.DragFinish
        self.finish.argtypes = (wintypes.HANDLE,)
        self.finish.restype = None

        register = controls.SetWindowSubclass
        register.argtypes = (wintypes.HWND, handler_t, size_t, size_t)
        register.restype = wintypes.BOOL
        self.remove = controls.RemoveWindowSubclass
        self.remove.argtypes = (wintypes.HWND, handler_t, size_t)
        self.remove.restype = wintypes.BOOL
        self.forward = controls.DefSubclassProc
        self.forward.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        self.forward.restype = result_t

        self.handler = handler_t(self.window_message)
        self.handles = set()
        self.pending = deque()
        widgets = [area]
        while widgets:
            widget = widgets.pop()
            widgets.extend(widget.winfo_children())
            handle = widget.winfo_id()
            if register(handle, self.handler, 1, 0):
                self.handles.add(handle)
                self.accept(handle, True)
        area.bind('<Destroy>', self.close, add='+')
        self.poll = area.after(40, self.deliver) if self.handles else None

    def window_message(self, hwnd, message, wparam, lparam, _identity, _data):
        if message == 0x0233:  # WM_DROPFILES
            try:
                paths = []
                for index in range(self.query(wparam, 0xffffffff, None, 0)):
                    length = self.query(wparam, index, None, 0)
                    buffer = ctypes.create_unicode_buffer(length + 1)
                    if self.query(wparam, index, buffer, len(buffer)):
                        paths.append(buffer.value)
                if paths:
                    # Tcl is dispatching this native message. Reentering Tk
                    # here can abort Python while Tk's main loop is active.
                    self.pending.append(paths)
            finally:
                self.finish(wparam)
            return 0
        if message == 0x0082:  # WM_NCDESTROY
            self.remove(hwnd, self.handler, 1)
            self.handles.discard(hwnd)
        return self.forward(hwnd, message, wparam, lparam)

    def deliver(self):
        self.poll = self.area.after(40, self.deliver)
        while self.pending:
            self.on_files(self.pending.popleft())

    def close(self, event):
        if event.widget == self.area:
            if self.poll is not None:
                self.area.after_cancel(self.poll)
                self.poll = None
            for handle in self.handles:
                self.accept(handle, False)
                self.remove(handle, self.handler, 1)
            self.handles.clear()
            self.pending.clear()
