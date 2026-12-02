"""A resizable transparent, topmost display of the submitted A/B output."""
from collections import deque
import sys
import time
import tkinter as tk
from tkinter import colorchooser, ttk
from PIL import ImageTk

from waveforms import render_frames
from heart_overlay import HeartMotion, HeartRenderer, LayeredSurface, heart_hit

TRANSPARENT = '#010203'
DEFAULTS = dict(enabled=False, opacity=1.0, colorA='#266baa', colorB='#5a4cac',
                heartColor='#ee26e9', heartFill='#f05be6', width=300, height=270, x=None, y=24,
                pulseWithOutput=True, pulseAmplitude=1.0, glowBrightness=1.0, design='softMagentaHeart')


class OutputSignal:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.channels = {}

    def submit(self, rule, cap):
        frames = render_frames(rule.get('_waveFrames'), rule.get('_waveOffsetMs', 0), rule['durationMs'],
                               rule.get('waveformLoop', 'loop'), rule.get('waveformPeriodFactor', 1.0),
                               rule.get('waveformIntervalMs', 0))
        strength = min(rule['intensity'], max(0, min(200, int(cap))))
        samples = tuple(value*strength/100 for frame in frames for value in bytes.fromhex(frame)[4:])
        now = self.clock()
        packet = (now, now+rule['durationMs']/1000, samples)
        for channel in ('A', 'B') if rule['channel'] == 'AB' else (rule['channel'],):
            self.channels[channel] = packet

    def value(self, channel, now=None):
        now = self.clock() if now is None else now
        packet = self.channels.get(channel)
        if packet is None or now < packet[0] or now >= packet[1]:
            return 0
        index = int((now-packet[0])*40)
        return packet[2][min(index, len(packet[2])-1)]

    def stop(self, channels=('A', 'B')):
        for channel in channels:
            self.channels.pop(channel, None)


class OutputOverlay:
    def __init__(self, app):
        self.app = app
        self.root = app.root
        saved = app.settings.get('outputOverlay')
        self.config = dict(DEFAULTS, **(saved if isinstance(saved, dict) else {}))
        if isinstance(saved, dict) and saved.get('design') != 'softMagentaHeart':
            if saved.get('design') not in ('opaqueHeart', 'glowingHeart', 'pinkPulseHeart', 'magentaPulseHeart'):
                self.config.update(width=300, height=270, opacity=1.0)
            self.config['design'] = 'softMagentaHeart'
            for key, old in (('colorA', ('#28b8ed', '#ffc1dc', '#f7a1c8')),
                             ('colorB', ('#c294ef', '#ff88bf', '#ef74af')),
                             ('heartFill', ('#602440', '#f5a0c6', '#f48be8')),
                             ('heartColor', ('#f28ab6', '#ff79b5', '#f14ce3'))):
                if self.config[key] in old:
                    self.config[key] = DEFAULTS[key]
        for key in ('transparent', 'background'):
            self.config.pop(key, None)
        self.signal = OutputSignal()
        self.enabled = tk.BooleanVar(self.root, value=bool(self.config['enabled']))
        self.pulse = tk.BooleanVar(self.root, value=bool(self.config['pulseWithOutput']))
        opacity = self.config['opacity']
        self.opacity = tk.DoubleVar(self.root, value=opacity if type(opacity) in (float, int) and 0.2 <= opacity <= 1 else 1.0)
        self.effects = {}
        for key in ('pulseAmplitude', 'glowBrightness'):
            value = self.config[key]
            self.effects[key] = tk.DoubleVar(self.root, value=value if type(value) in (float, int) and 0 <= value <= 5 else 1.0)
        self.save_job = None
        self.window = None
        self.job = None
        self.drag = None
        self.edge_pose = None
        self.last_pose = (1., 1.)
        self.surface = None
        self.surface_error = None
        self.renderer = HeartRenderer()
        self.heart_motion = HeartMotion()
        self.last_heart_effect = (1., 0.)
        self.history = {channel: deque(maxlen=200) for channel in ('A', 'B')}

    def build_page(self, notebook):
        self.page = ttk.Frame(notebook, padding=20)
        notebook.add(self.page, text='实时输出波形')
        panel = ttk.LabelFrame(self.page, text='粉色光晕心形 · 实时输出', padding=18)
        panel.pack(fill='x')
        switches = ttk.Frame(panel)
        switches.pack(fill='x')
        ttk.Checkbutton(switches, text='开启置顶波形显示', variable=self.enabled, command=self.apply).pack(side='left')
        self.pulse_button = ttk.Checkbutton(switches, text='随输出强度跳动与发光', variable=self.pulse, command=self.apply)
        self.pulse_button.pack(side='left', padx=24)
        colors = ttk.Frame(panel)
        colors.pack(fill='x', pady=14)
        self.color_buttons = {}
        for key, label in (('heartColor', '心形光晕颜色'), ('heartFill', '心形填充颜色'), ('colorA', 'A 通道颜色'),
                           ('colorB', 'B 通道颜色')):
            button = tk.Button(colors, text=label, command=lambda k=key: self.choose_color(k), relief='solid',
                               borderwidth=1, padx=14, pady=7)
            button.pack(side='left', padx=(0, 12))
            self.color_buttons[key] = button
        opacity = ttk.Frame(panel)
        opacity.pack(fill='x')
        ttk.Label(opacity, text='窗口不透明度').pack(side='left', padx=(0, 12))
        self.opacity_label = ttk.Label(opacity, width=6)
        self.opacity_label.pack(side='right')
        ttk.Scale(opacity, from_=0.2, to=1, variable=self.opacity,
                  command=lambda value: self.apply(save=False)).pack(side='left', fill='x', expand=True)
        self.page.bind('<ButtonRelease-1>', lambda event: self.persist(), add='+')
        # Scale releases have their own bind tag, so save explicitly after dragging.
        for widget in opacity.winfo_children():
            if isinstance(widget, ttk.Scale):
                widget.bind('<ButtonRelease-1>', lambda event: self.persist(), add='+')
                widget.bind('<KeyRelease>', lambda event: self.persist(), add='+')
        self.effect_labels, self.effect_scales = {}, {}
        for key, label in (('pulseAmplitude', '跳动幅度'), ('glowBrightness', '光晕亮度')):
            row = ttk.Frame(panel)
            row.pack(fill='x', pady=(12, 0))
            ttk.Label(row, text=label, width=12).pack(side='left')
            value_label = self.effect_labels[key] = ttk.Label(row, width=6)
            value_label.pack(side='right')
            slider = self.effect_scales[key] = ttk.Scale(row, from_=0, to=5, variable=self.effects[key],
                                                       command=lambda value: self.effect_changed())
            slider.pack(side='left', fill='x', expand=True)
            slider.bind('<ButtonRelease-1>', lambda event: self.persist(), add='+')
            slider.bind('<KeyRelease>', lambda event: self.persist(), add='+')
        ttk.Button(panel, text='恢复窗口位置与大小', command=self.reset_geometry).pack(anchor='w', pady=(16, 0))
        ttk.Label(self.page, text='心形中央叠加显示最近 4 秒的 A / B 软件输出波形，重合部分只画一条，不显示数字。', wraplength=850).pack(anchor='w', pady=(18, 8))
        ttk.Label(self.page, text='拖动心形内部移动，拖动心形边缘缩放；空白区域不挡鼠标，右键关闭，双击返回设置。', wraplength=850).pack(anchor='w')
        ttk.Label(self.page, text='心跳快速响应 A / B 较大的输出强度，附带上一帧淡虚影；关闭开关后保持静态心形。', wraplength=850).pack(anchor='w', pady=(8, 0))
        self.apply(save=False)

    def choose_color(self, key):
        color = colorchooser.askcolor(self.config[key], parent=self.root)[1]
        if color:
            self.config[key] = color
            self.apply()

    def apply(self, save=True):
        self.opacity_label.configure(text=f'{self.opacity.get():.0%}')
        self.update_effect_labels()
        for key, button in self.color_buttons.items():
            try:
                button.configure(background=self.config[key], foreground=self.text_color(self.config[key]))
            except tk.TclError:
                self.config[key] = DEFAULTS[key]
                button.configure(background=self.config[key], foreground=self.text_color(self.config[key]))
        if self.enabled.get():
            if self.window is None:
                self.create_window()
            self.window.configure(background=TRANSPARENT)
            self.canvas.configure(background=TRANSPARENT)
            self.window.attributes('-alpha', self.opacity.get())
            if sys.platform == 'win32':
                self.window.attributes('-transparentcolor', TRANSPARENT)
            if self.surface is not None:
                self.surface.reset_style()
            self.draw(time.monotonic())
        else:
            self.close_window()
        if save:
            self.persist()

    def update_effect_labels(self):
        for key, label in self.effect_labels.items():
            label.configure(text=f'{self.effects[key].get():.0%}')

    def effect_changed(self):
        self.update_effect_labels()
        if self.window is not None:
            self.draw(time.monotonic())
        if self.save_job is not None:
            self.root.after_cancel(self.save_job)
        self.save_job = self.root.after(300, self.persist)

    def text_color(self, color):
        red, green, blue = self.root.winfo_rgb(color)
        return '#102733' if (red*0.299+green*0.587+blue*0.114)/65535 > 0.55 else '#ffffff'

    def create_window(self):
        window = self.window = tk.Toplevel(self.root)
        window.withdraw()
        window.title('DGLAB-RPG · 实时输出波形')
        window.overrideredirect(True)
        window.attributes('-topmost', True)
        window.protocol('WM_DELETE_WINDOW', self.disable)
        width = self.dimension('width', 180, 1600)
        height = self.dimension('height', 150, 900)
        x = self.config['x']
        x = x if type(x) is int else max(0, self.root.winfo_screenwidth()-width-24)
        y = self.config['y'] if type(self.config['y']) is int else 24
        self.set_geometry(width, height, x, y)
        self.canvas = tk.Canvas(window, highlightthickness=0, borderwidth=0)
        self.canvas.pack(fill='both', expand=True)
        self.canvas.bind('<ButtonPress-1>', self.press)
        self.canvas.bind('<B1-Motion>', self.motion)
        self.canvas.bind('<ButtonRelease-1>', self.release)
        self.canvas.bind('<Motion>', self.cursor)
        self.canvas.bind('<Leave>', lambda event: self.clear_edge_pose())
        self.canvas.bind('<Double-Button-1>', lambda event: self.show_settings())
        self.canvas.bind('<Button-3>', self.context_menu)
        for history in self.history.values():
            history.clear()
        window.deiconify()
        window.update_idletasks()
        if sys.platform == 'win32':
            try:
                self.surface = LayeredSurface(window)
            except OSError as error:
                self.surface_error = str(error)
        self.tick()

    def show_settings(self):
        self.app.pages.select(self.page)
        self.root.deiconify()
        self.root.lift()

    def context_menu(self, event):
        menu = tk.Menu(self.window, tearoff=False)
        menu.add_command(label='波形显示设置', command=self.show_settings)
        menu.add_command(label='关闭悬浮窗', command=self.disable)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
            menu.destroy()

    def close(self):
        if self.save_job is not None:
            self.persist()
        self.signal.stop()
        self.close_window()

    def dimension(self, key, low, high):
        value = self.config[key]
        return max(low, min(high, value)) if type(value) is int else DEFAULTS[key]

    def set_geometry(self, width, height, x, y):
        x, y = max(0, x), max(0, y)
        self.window.geometry(f'{width}x{height}+{x}+{y}')

    def hit(self, x, y):
        return heart_hit(self.renderer.outline, x, y)

    def cursor(self, event):
        edges = self.hit(event.x, event.y)
        if edges:
            if self.edge_pose is None:
                self.edge_pose = self.last_pose
        elif self.drag is None:
            self.clear_edge_pose()
        cursor = 'bottom_right_corner' if edges in ('wn', 'es') else 'bottom_left_corner' if edges in ('ws', 'en') else 'sb_h_double_arrow' if edges in ('w', 'e') else 'sb_v_double_arrow' if edges else 'fleur' if edges == '' else 'arrow'
        self.canvas.configure(cursor=cursor)

    def clear_edge_pose(self):
        if self.drag is None:
            self.edge_pose = None

    def press(self, event):
        width, height = self.window.winfo_width(), self.window.winfo_height()
        edges = self.hit(event.x, event.y)
        if edges is None:
            return 'break'
        if edges:
            self.edge_pose = self.last_pose
        self.drag = (event.x_root, event.y_root, self.window.winfo_x(), self.window.winfo_y(), width, height,
                     edges)
        self.canvas.grab_set()

    def motion(self, event):
        if not self.drag:
            return
        start_x, start_y, left, top, width, height, edges = self.drag
        dx, dy = event.x_root-start_x, event.y_root-start_y
        if not edges:
            left, top = left+dx, top+dy
        else:
            horizontal = -dx if 'w' in edges else dx if 'e' in edges else None
            vertical = -dy if 'n' in edges else dy if 's' in edges else None
            if horizontal is None:
                factor = 1+vertical/height
            elif vertical is None:
                factor = 1+horizontal/width
            else:
                factor = 1+(horizontal*width+vertical*height)/(width*width+height*height)
            factor = min(1600/width, 900/height, max(180/width, 150/height, factor))
            new_width, new_height = round(width*factor), round(height*factor)
            if 'w' in edges:
                left += width-new_width
            elif 'e' not in edges:
                left += (width-new_width)//2
            if 'n' in edges:
                top += height-new_height
            elif 's' not in edges:
                top += (height-new_height)//2
            width, height = new_width, new_height
        self.set_geometry(width, height, left, top)

    def release(self, event):
        if self.drag:
            self.drag = None
            self.canvas.grab_release()
            self.edge_pose = None
            self.persist()

    def reset_geometry(self):
        self.config.update(width=300, height=270, x=None, y=24)
        if self.window is not None:
            self.set_geometry(300, 270, max(0, self.root.winfo_screenwidth()-324), 24)
        self.persist()

    def persist(self):
        if self.save_job is not None:
            self.root.after_cancel(self.save_job)
            self.save_job = None
        if self.window is not None:
            self.window.update_idletasks()
            self.config.update(width=self.window.winfo_width(), height=self.window.winfo_height(),
                               x=self.window.winfo_x(), y=self.window.winfo_y())
        self.config.update(enabled=self.enabled.get(), opacity=self.opacity.get(),
                           pulseWithOutput=self.pulse.get())
        self.config.update({key: value.get() for key, value in self.effects.items()})
        self.app.settings['outputOverlay'] = dict(self.config)
        self.app.save()

    def disable(self):
        self.enabled.set(False)
        self.persist()
        self.close_window()

    def close_window(self):
        if self.job is not None:
            self.root.after_cancel(self.job)
            self.job = None
        if self.window is not None:
            if self.surface is not None:
                self.surface.close()
                self.surface = None
            self.window.destroy()
            self.window = None
            self.photo = None
        self.drag = None
        self.edge_pose = None
        self.renderer.clear_trail()
        self.heart_motion = HeartMotion()

    def tick(self):
        self.job = None
        if self.window is None:
            return
        now = time.monotonic()
        for channel, history in self.history.items():
            history.append((now, self.signal.value(channel, now)))
            while history and history[0][0] < now-4:
                history.popleft()
        self.draw(now)
        self.job = self.root.after(max(5, 16-round((time.monotonic()-now)*1000)), self.tick)

    def draw(self, now):
        canvas = self.canvas
        canvas.delete('all')
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width < 20 or height < 50:
            return
        try:
            ceiling = max(1, int(self.app.cap.get()))
        except ValueError:
            ceiling = 200
        ceiling = max(ceiling, max((value for history in self.history.values() for _, value in history), default=0))
        traces = []
        size = min((width-28)/1.12, height-28)
        left, top = (width-size*1.12)/2, (height-size)/2
        for channel in ('A', 'B'):
            points = [(left+size*.26, top+size*.54)]
            for timestamp, value in self.history[channel]:
                position = max(0, min(1, (timestamp-(now-4))/4))
                points.append((left+size*(.26+position*.60), top+size*(.54-value/ceiling*.24)))
            if len(points) == 1:
                points.append((left+size*.86, top+size*.54))
            traces.append(points)
        strength = max(self.signal.value(channel, now) for channel in ('A', 'B'))
        zoom, glow = self.heart_motion.update(strength, now, self.pulse.get())
        amplitude = 4*self.effects['pulseAmplitude'].get() if self.pulse.get() else 0
        brightness = 3*self.effects['glowBrightness'].get()
        zoom = 1+(zoom-1)*amplitude
        # Reserve room for larger beats inside the unchanged window bounds.
        room = 1+.105*max(0, amplitude-1)
        if self.edge_pose is not None:
            zoom, room = self.edge_pose
        self.last_pose = (zoom, room)
        self.last_heart_effect = (zoom, glow*brightness)
        image = self.renderer.render(width, height, traces, (self.config['colorA'], self.config['colorB']),
                                     self.config['heartColor'], fill_color=self.config['heartFill'], zoom=zoom, glow=glow,
                                     brightness=brightness, motion_room=room,
                                     ghost=self.pulse.get() and amplitude > 0)
        if self.surface is not None:
            try:
                self.surface.present(image, self.window.winfo_x(), self.window.winfo_y(), self.opacity.get())
                return
            except OSError as error:
                self.surface_error = str(error)
                self.surface.close()
                self.surface = None
        self.photo = ImageTk.PhotoImage(image, master=canvas)
        canvas.create_image(0, 0, anchor='nw', image=self.photo)
