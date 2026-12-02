"""Shared light desktop theme."""
from tkinter import ttk


def apply_theme(root):
    root.option_add('*Font', ('Microsoft YaHei UI', 10))
    root.option_add('*Text.selectBackground', '#cceee8')
    root.option_add('*Listbox.background', '#ffffff')
    root.option_add('*Listbox.selectBackground', '#d7eee9')
    root.configure(background='#e3eef1')
    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('.', font=('Microsoft YaHei UI', 10), foreground='#152f3a', background='#e3eef1')
    style.configure('TFrame', background='#e3eef1')
    style.configure('TLabel', background='#e3eef1')
    style.configure('TLabelframe', background='#e3eef1', bordercolor='#cedbdf', relief='solid')
    style.configure('TLabelframe.Label', background='#e3eef1', foreground='#075b60', font=('Microsoft YaHei UI', 10, 'bold'))
    style.configure('TButton', background='#ffffff', bordercolor='#cedbdf', padding=(12, 7), focuscolor='#ffffff')
    style.map('TButton', background=[('active', '#dceeea'), ('pressed', '#c7e5de')])
    style.configure('Compact.TButton', padding=(6, 4), font=('Microsoft YaHei UI', 9))
    style.configure('TNotebook', background='#e3eef1', borderwidth=0)
    style.configure('TNotebook.Tab', padding=(18, 11), background='#e1e9ec', foreground='#183e4b')
    style.map('TNotebook.Tab', background=[('selected', '#ffffff')], foreground=[('selected', '#0b7068')])
    style.configure('Treeview', background='#ffffff', fieldbackground='#ffffff', rowheight=30,
                    bordercolor='#d5e0e4', foreground='#253c48', borderwidth=1)
    style.map('Treeview', background=[('selected', '#d3ebe5')], foreground=[('selected', '#124b47')])
    style.configure('Treeview.Heading', background='#c8dde3', foreground='#173d49', padding=(8, 9), relief='flat')
    style.configure('TEntry', fieldbackground='#ffffff', padding=5, bordercolor='#cedbdf')
    style.configure('TCombobox', fieldbackground='#ffffff', padding=4, bordercolor='#8baab4')
    style.map('TCombobox', foreground=[('readonly','#183542')], fieldbackground=[('readonly','#ffffff')],
              selectforeground=[('readonly','#183542')], selectbackground=[('readonly','#ffffff')])
    style.configure('TSpinbox', fieldbackground='#ffffff', padding=4, bordercolor='#cedbdf')
    style.configure('TCheckbutton', background='#e3eef1', padding=(2, 4))
    style.map('TCheckbutton', background=[('active', '#eef3f5')])
    style.configure('TScrollbar', background='#c7d7dc', troughcolor='#eef3f5', borderwidth=0, arrowsize=12)
