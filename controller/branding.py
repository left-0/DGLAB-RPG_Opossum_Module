"""Application identity shared by source and packaged builds."""
from pathlib import Path
import sys
import tkinter as tk

VERSION = '1.0'
WINDOW_TITLE = 'DGLAB-RPG / 负鼠模块 1.0 正式版'


def apply_window_icon(root):
    resources = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]))
    icon = resources/'assets/app.ico'
    image = resources/'assets/app.png'
    root.app_icon = tk.PhotoImage(master=root, file=str(image))
    root.iconphoto(True, root.app_icon)
    if sys.platform == 'win32':
        root.iconbitmap(default=str(icon))
        root.iconbitmap(str(icon))
