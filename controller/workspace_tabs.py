"""Full-height, beveled navigation tabs backed by a standard notebook."""
import tkinter as tk
from tkinter import ttk


class WorkspaceTabs(ttk.Notebook):
    def __init__(self, parent):
        style = ttk.Style(parent)
        style.layout('Workspace.TNotebook.Tab', [])
        super().__init__(parent, style='Workspace.TNotebook')
        self.navigation = tk.Canvas(parent, height=52, background='#d9e7eb', highlightthickness=0)
        self.navigation.pack(fill='x', pady=(0, 0))
        self.navigation.bind('<Configure>', self.redraw)
        self.bind('<<NotebookTabChanged>>', self.redraw, add='+')

    def add(self, child, **options):
        super().add(child, **options)
        self.after_idle(self.redraw)

    def redraw(self, event=None):
        canvas = self.navigation
        canvas.delete('all')
        pages = self.tabs()
        if not pages:
            return
        selected = self.select()
        width = max(canvas.winfo_width(), 600)/len(pages)
        for index, page in enumerate(pages):
            left, right = index*width+2, (index+1)*width-2
            tag = 'page_'+str(index)
            active = page == selected
            points = (left, 7, right, 7, right, 46, left, 46)
            canvas.create_polygon(points, fill='#075d61' if active else '#e7f0f2', outline='#799ca5', tags=tag)
            if active:
                canvas.create_polygon(left,7,right,7,right-7,14,left+7,14,fill='#034044',outline='',tags=tag)
                canvas.create_polygon(left,7,left+7,14,left+7,39,left,46,fill='#034044',outline='',tags=tag)
                canvas.create_polygon(left,46,right,46,right-7,39,left+7,39,fill='#4da5a5',outline='',tags=tag)
                canvas.create_polygon(right,7,right,46,right-7,39,right-7,14,fill='#398e91',outline='',tags=tag)
            else:
                canvas.create_line(left+1,45,left+1,8,right-1,8,fill='#ffffff',width=2,tags=tag)
                canvas.create_line(left+1,45,right-1,45,right-1,8,fill='#9db6bf',width=2,tags=tag)
            canvas.create_text((left+right)/2,27,text=self.tab(page,'text'),fill='#ffffff' if active else '#183e4b',
                               font=('Microsoft YaHei UI',10,'bold' if active else 'normal'),tags=tag)
            canvas.tag_bind(tag,'<Button-1>',lambda e,p=page:self.select(p))
