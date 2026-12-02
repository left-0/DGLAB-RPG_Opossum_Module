"""Drag-edit a dBFS-to-strength curve beside time-aligned audio previews."""
from copy import deepcopy
from math import nextafter
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk

from loudness import make_loudness_samples
from rule_parameters import curve_text
from waveforms import (DEFAULT_LOUDNESS_CONTRAST, DEFAULT_LOUDNESS_RELEASE_MS,
                       loudness_curve, loudness_min_strength, loudness_response)

BLUE, PINK, GRID, MUTED = '#235f9d', '#a02b67', '#e3e9f0', '#55677b'


def plot_samples(samples, pixels):
    """Keep the extremes of each bucket, in temporal order."""
    if len(samples) <= pixels:
        yield from enumerate(samples)
        return
    step = (len(samples)+pixels-1)//pixels
    for start in range(0, len(samples), step):
        end = min(start+step, len(samples))
        low = min(range(start, end), key=samples.__getitem__)
        high = max(range(start, end), key=samples.__getitem__)
        for index in sorted({low, high}):
            yield index, samples[index]


class LoudnessEditor(tk.Toplevel):
    def __init__(self, parent, app, points, sources, intensity, minimum, on_save, *,
                 contrast=DEFAULT_LOUDNESS_CONTRAST, release_ms=DEFAULT_LOUDNESS_RELEASE_MS, on_response=None):
        super().__init__(parent)
        self.title('自定义响度映射')
        self.transient(parent)
        self.geometry('950x650')
        self.minsize(760, 570)
        self.owner, self.app, self.on_save = parent, app, on_save
        self.points = loudness_curve(points)
        self.sources = dict(sources)
        self.intensity = intensity
        self.minimum = loudness_min_strength(minimum)
        self.contrast, self.release_ms = loudness_response(contrast, release_ms)
        self.on_response = on_response
        self.selection, self.dragging = None, False
        self.history = []
        self.pending = self.preview_timer = self.future = None
        self.levels = self.output = ()
        self.duration = 0
        self.bounds, self.timeline_bounds = None, {}

        body = ttk.Frame(self, padding=12)
        body.pack(fill='both', expand=True)
        tools = ttk.Frame(body)
        tools.pack(side='bottom', fill='x', pady=(7, 0))
        ttk.Button(tools, text='加点', command=self.add_point).pack(side='left')
        self.delete_button = ttk.Button(tools, text='删除选中点', command=self.delete_point)
        self.delete_button.pack(side='left', padx=5)
        self.undo_button = ttk.Button(tools, text='撤销', command=self.undo)
        self.undo_button.pack(side='left')
        self.point_status = tk.StringVar(value='拖动蓝点，或双击空白处加点。')
        ttk.Label(tools, textvariable=self.point_status).pack(side='left', padx=10)
        self.save_button = ttk.Button(tools, text='应用映射', command=self.apply)
        self.save_button.pack(side='right')
        ttk.Button(tools, text='取消', command=self.close).pack(side='right', padx=6)

        layout = ttk.Panedwindow(body, orient='horizontal')
        layout.pack(fill='both', expand=True)
        mapping = ttk.LabelFrame(layout, text='响度 → 基础强度（对比度处理前）', padding=8)
        preview = ttk.LabelFrame(layout, text='音频与振动对照', padding=8)
        mapping.configure(width=320)
        layout.add(mapping, weight=2)
        layout.add(preview, weight=3)
        self.map_canvas = self.canvas(mapping, 300)
        self.map_canvas.bind('<Configure>', lambda _: self.draw_mapping())
        self.map_canvas.bind('<Button-1>', lambda event: self.select_point(event.x, event.y))
        self.map_canvas.bind('<B1-Motion>', lambda event: self.drag_point(event.x, event.y))
        self.map_canvas.bind('<ButtonRelease-1>', lambda _: self.finish_drag())
        self.map_canvas.bind('<Double-1>', lambda event: self.insert_point(event.x, event.y))
        self.map_canvas.bind('<Delete>', lambda _: self.delete_point())

        picker = ttk.Frame(preview)
        picker.pack(fill='x', pady=(0, 5))
        self.clip_var = tk.StringVar()
        self.clip_box = ttk.Combobox(picker, textvariable=self.clip_var, state='readonly', values=list(self.sources), width=23)
        self.clip_box.pack(side='left', fill='x', expand=True)
        self.clip_box.bind('<<ComboboxSelected>>', lambda _: self.load_selection())
        ttk.Button(picker, text='选择本地音频…', command=self.choose_file).pack(side='left', padx=(6, 0))
        gate = ttk.Frame(preview)
        gate.pack(fill='x', pady=(0, 4))
        ttk.Label(gate, text='低于').pack(side='left')
        self.minimum_var = tk.StringVar(value=f'{self.minimum:g}')
        ttk.Spinbox(gate, from_=0, to=200, increment=0.1, width=7, textvariable=self.minimum_var).pack(side='left', padx=5)
        ttk.Label(gate, text='不振动（0 关闭）').pack(side='left')
        self.gate_error = tk.StringVar()
        ttk.Label(gate, textvariable=self.gate_error, foreground='#a02b67').pack(side='left', padx=6)
        self.minimum_var.trace_add('write', self.threshold_changed)
        response = ttk.Frame(preview)
        response.pack(fill='x', pady=(0, 4))
        ttk.Label(response, text='脉冲对比度 ×').pack(side='left')
        self.contrast_var = tk.StringVar(value=f'{self.contrast:g}')
        ttk.Spinbox(response, from_=1, to=4, increment=0.1, width=5, textvariable=self.contrast_var).pack(side='left', padx=4)
        ttk.Label(response, text='回落 ms').pack(side='left', padx=(6, 0))
        self.release_var = tk.StringVar(value=str(self.release_ms))
        ttk.Spinbox(response, from_=0, to=500, increment=5, width=6, textvariable=self.release_var).pack(side='left', padx=4)
        self.contrast_var.trace_add('write', self.threshold_changed)
        self.release_var.trace_add('write', self.threshold_changed)
        self.preview_status = tk.StringVar(value='从列表或本地选择一段音频。')
        ttk.Label(preview, textvariable=self.preview_status, wraplength=400).pack(side='bottom', anchor='w', pady=(6, 0))
        self.raw_canvas = self.canvas(preview, 115)
        self.output_canvas = self.canvas(preview, 115)
        for canvas in (self.raw_canvas, self.output_canvas):
            canvas.bind('<Configure>', lambda _: self.queue_preview())
            canvas.bind('<Motion>', lambda event, target=canvas: self.show_cursor(target, event.x))
            canvas.bind('<Leave>', lambda _: self.clear_cursor())
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.update_actions()
        self.grab_set()
        if self.sources:
            self.clip_box.current(0)
            self.load_selection()

    @staticmethod
    def canvas(parent, height):
        canvas = tk.Canvas(parent, width=200, height=height, background='white',
                           highlightthickness=1, highlightbackground='#d8e3ee')
        canvas.pack(fill='both', expand=True, pady=4)
        return canvas

    def draw_mapping(self):
        canvas = self.map_canvas
        canvas.delete('all')
        left, right, top, bottom = 42, max(120, canvas.winfo_width()-20), 29, max(100, canvas.winfo_height()-47)
        self.bounds = left, right, top, bottom
        for level in (-120, -90, -60, -30, 0):
            x, _ = self.to_canvas(level, 0)
            canvas.create_line(x, top, x, bottom, fill=GRID)
            canvas.create_text(x, bottom+14, text=str(level), fill=MUTED)
        for value in (0, 25, 50, 75, 100):
            _, y = self.to_canvas(0, value)
            canvas.create_line(left, y, right, y, fill=GRID)
            canvas.create_text(left-6, y, text=str(value), anchor='e', fill=MUTED)
        canvas.create_text(left, 12, text='规则强度占比 %', anchor='w', fill=MUTED)
        canvas.create_text(right, bottom+30, text='RMS 电平 dBFS', anchor='e', fill=MUTED)
        ends = [(-120, self.points[0][1]), *self.points, (0, self.points[-1][1])]
        coordinates = [coordinate for level, strength in ends for coordinate in self.to_canvas(level, strength)]
        canvas.create_line(*coordinates, fill=BLUE, width=2)
        for index, (level, strength) in enumerate(self.points):
            x, y = self.to_canvas(level, strength)
            picked = index == self.selection
            canvas.create_oval(x-5, y-5, x+5, y+5, fill=BLUE if picked else 'white', outline=BLUE, width=2)

    def to_canvas(self, level, strength):
        left, right, top, bottom = self.bounds
        return left+(level+120)*(right-left)/120, bottom-strength*(bottom-top)/100

    def from_canvas(self, x, y):
        left, right, top, bottom = self.bounds
        level = (x-left)*120/(right-left)-120
        strength = (bottom-y)*100/(bottom-top)
        return round(min(0, max(-120, level)), 1), round(min(100, max(0, strength)), 1)

    def nearest(self, x, y):
        positions = [self.to_canvas(*point) for point in self.points]
        distance, index = min(((px-x)**2+(py-y)**2, index) for index, (px, py) in enumerate(positions))
        return index if distance <= 100 else None

    def remember(self):
        self.history.append(deepcopy(self.points))
        self.history = self.history[-30:]

    def select_point(self, x, y):
        self.map_canvas.focus_set()
        self.selection = self.nearest(x, y)
        self.dragging = False
        self.changed()

    def drag_point(self, x, y):
        index = self.selection
        if index is None:
            return
        level, strength = self.from_canvas(x, y)
        left = nextafter(self.points[index-1][0], 0) if index else -120
        right = nextafter(self.points[index+1][0], -120) if index+1 < len(self.points) else 0
        if right-left > 0.2:
            left = max(left, round(left+0.1, 1)) if index else left
            right = min(right, round(right-0.1, 1)) if index+1 < len(self.points) else right
        point = [min(right, max(left, level)), strength]
        if point == self.points[index]:
            return
        if not self.dragging:
            self.remember()
            self.dragging = True
        self.points[index] = point
        self.changed()

    def finish_drag(self):
        self.dragging = False

    def insert_point(self, x, y):
        if self.nearest(x, y) is None:
            self.insert(*self.from_canvas(x, y))

    def insert(self, level, strength):
        if len(self.points) >= 16 or any(level == point[0] for point in self.points):
            return
        self.remember()
        self.points = sorted([*self.points, [level, strength]])
        self.selection = self.points.index([level, strength])
        self.changed()

    def add_point(self):
        index = min(self.selection if self.selection is not None else 0, len(self.points)-2)
        (low, a), (high, b) = self.points[index:index+2]
        self.insert((low+high)/2, (a+b)/2)

    def delete_point(self):
        if self.selection is not None and len(self.points) > 2:
            self.remember()
            self.points.pop(self.selection)
            self.selection = None
            self.changed()

    def undo(self):
        if self.history:
            self.points = self.history.pop()
            self.selection = None
            self.changed()

    def update_actions(self):
        picked = self.points[self.selection] if self.selection is not None else None
        self.delete_button.configure(state='normal' if picked and len(self.points)>2 else 'disabled')
        self.undo_button.configure(state='normal' if self.history else 'disabled')
        self.point_status.set(f'{picked[0]:g} dBFS  →  {picked[1]:g}%' if picked else '拖动蓝点，或双击空白处加点。')

    def changed(self):
        self.update_actions()
        self.draw_mapping()
        self.queue_preview()

    def choose_file(self):
        path = filedialog.askopenfilename(parent=self, title='选择要对照的音频',
                                          filetypes=[('音频', ('*.wav', '*.ogg', '*.m4a', '*.mp3'))])
        if path:
            label = f'本地 · {Path(path).name}'
            self.sources[label] = ('file', Path(path))
            self.clip_box.configure(values=list(self.sources))
            self.clip_var.set(label)
            self.load_selection()

    def load_selection(self):
        source = self.sources.get(self.clip_var.get())
        if source is None:
            return
        if self.pending is not None:
            self.after_cancel(self.pending)
            self.pending = None
        self.levels, self.output, self.duration, self.future = (), (), 0, None
        self.queue_preview()
        self.preview_status.set('正在分析音频…')
        kind, details = source
        try:
            self.future = (self.app.loudness.request_file(details) if kind == 'file'
                           else self.app.loudness.request(self.app.settings['gameFolder'], details))
            self.poll_audio()
        except (OSError, ValueError) as error:
            self.preview_status.set(f'无法分析音频：{error}')

    def poll_audio(self):
        self.pending = None
        if not self.future.done():
            self.pending = self.after(60, self.poll_audio)
            return
        try:
            self.levels, self.duration = self.future.result()
            self.preview_status.set(f'{self.duration/1000:.2f} 秒 · 输出上限 {self.intensity:g} · 移动鼠标对照同一时刻')
        except Exception as error:
            self.preview_status.set(f'无法分析音频：{error}')
        self.queue_preview()

    def queue_preview(self):
        if self.preview_timer is None:
            self.preview_timer = self.after(28, self.draw_preview)

    def threshold_changed(self, *_):
        try:
            self.minimum = loudness_min_strength(float(self.minimum_var.get()))
            self.contrast, self.release_ms = loudness_response(float(self.contrast_var.get()), int(self.release_var.get()))
        except ValueError:
            self.gate_error.set('强度 0～200；对比度 1～4；回落 0～500ms')
            self.save_button.state(['disabled'])
            return
        self.gate_error.set('')
        self.save_button.state(['!disabled'])
        self.queue_preview()

    def draw_preview(self):
        self.preview_timer = None
        if self.levels:
            samples = make_loudness_samples(self.levels, 'custom', self.points, intensity=self.intensity, minimum=self.minimum,
                                            contrast=self.contrast, release_ms=self.release_ms)
            self.output = [value*self.intensity/100 for value in samples]
        else:
            self.output = ()
        self.draw_timeline(self.raw_canvas, self.levels, (-120, -90, -60, -30, 0), '原始响度 · dBFS', BLUE)
        maximum = max(1, self.intensity, self.minimum)
        self.draw_timeline(self.output_canvas, self.output, (0, maximum/2, maximum), '映射后的振动强度', PINK)
        if self.minimum:
            left, right, top, bottom = self.timeline_bounds[self.output_canvas]
            y = bottom-self.minimum/maximum*(bottom-top)
            self.output_canvas.create_line(left, y, right, y, fill=MUTED, dash=(5, 3), tags='threshold')

    def draw_timeline(self, canvas, values, ticks, title, color):
        canvas.delete('all')
        self.timeline_bounds[canvas] = (left, right, top, bottom) = (
            45, max(150, canvas.winfo_width()-20), 28, max(72, canvas.winfo_height()-27))
        canvas.create_text(left, 13, text=title, fill=color, anchor='w')
        low, high = ticks[0], ticks[-1]
        for tick in ticks:
            y = bottom-(tick-low)/(high-low)*(bottom-top)
            canvas.create_line(left, y, right, y, fill=GRID)
            canvas.create_text(left-6, y, text=f'{tick:g}', anchor='e', fill=MUTED)
        for fraction in (0, 0.25, 0.5, 0.75, 1):
            x = left+(right-left)*fraction
            canvas.create_line(x, top, x, bottom, fill=GRID)
            if self.duration:
                canvas.create_text(x, bottom+13, text=f'{self.duration*fraction/1000:.2f}s', fill=MUTED)
        coordinates = []
        for index, value in plot_samples(values, max(1, int(right-left))):
            level = min(high, max(low, value))
            coordinates.extend((left+(right-left)*min(1, index*25/max(1, self.duration)),
                                bottom-(bottom-top)*(level-low)/(high-low)))
        if len(coordinates) >= 4:
            canvas.create_line(*coordinates, fill=color, width=1.4)
        elif coordinates:
            x, y = coordinates
            canvas.create_line(x, y, right, y, fill=color, width=1.4)

    def clear_cursor(self):
        for canvas in self.timeline_bounds:
            canvas.delete('cursor')

    def show_cursor(self, canvas, x):
        if not self.levels or not self.output or canvas not in self.timeline_bounds:
            return
        self.clear_cursor()
        left, right, _, _ = self.timeline_bounds[canvas]
        fraction = min(1, max(0, (x-left)/(right-left)))
        index = min(len(self.levels)-1, int(self.duration*fraction/25))
        for target, (left, right, top, bottom) in self.timeline_bounds.items():
            xx = left+(right-left)*fraction
            target.create_line(xx, top, xx, bottom, fill=MUTED, dash=(3, 3), tags='cursor')
        self.preview_status.set(f'{self.duration*fraction/1000:.2f}s   原始 {self.levels[index]:.1f} dBFS   振动 {self.output[index]:.1f}')

    def apply(self):
        if self.on_response:self.on_response(self.contrast, self.release_ms)
        self.on_save(curve_text(loudness_curve(self.points)), self.minimum)
        self.close()

    def close(self):
        self.destroy()
        if self.owner.winfo_exists():
            self.owner.grab_set()

    def destroy(self):
        for timer in (self.pending, self.preview_timer):
            if timer is not None:
                self.after_cancel(timer)
        super().destroy()
