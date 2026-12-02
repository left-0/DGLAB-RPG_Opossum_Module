"""Mouse-editable A/B waveforms with time axes and an optional raw-frame tab."""
import copy
import tkinter as tk
from tkinter import ttk, messagebox

from waveforms import validate_wave, generate_wave


def draw_chart(canvas, samples, duration_ms, channel='A', color='#2669a8'):
    canvas.delete('all')
    width = max(300, canvas.winfo_width())
    height = max(115, canvas.winfo_height())
    left, right, top, bottom = 44, width-20, 20, height-30
    for value in (0, 50, 100):
        y = bottom-(bottom-top)*value/100
        canvas.create_line(left, y, right, y, fill='#e0e5ee')
        canvas.create_text(left-7, y, text=str(value), anchor='e', fill='#6a7485')
    for tick in range(5):
        x = left+(right-left)*tick/4
        canvas.create_line(x, top, x, bottom, fill='#e0e5ee')
        canvas.create_text(x, bottom+15, text=f'{duration_ms*tick/4000:g}s', fill='#6a7485')
    canvas.create_text(left, 8, text=channel, anchor='w', fill=color)
    points = []
    step = max(1, len(samples)//1500)
    for index in range(0, len(samples), step):
        points.extend((left+(right-left)*index/max(1, len(samples)-1), bottom-(bottom-top)*samples[index]/100))
    if len(points) > 2:
        canvas.create_line(*points, fill=color, width=2)
    return left, right, top, bottom


class WaveEditor(tk.Toplevel):
    def __init__(self, root, wave, on_save, new=False):
        super().__init__(root)
        self.title('新建波形 · 曲线编辑' if new else '编辑波形 · 曲线编辑')
        self.transient(root)
        self.grab_set()
        self.geometry('900x690')
        self.minsize(760, 610)
        self.wave = copy.deepcopy(wave)
        self.on_save = on_save
        self.history = []
        self.last_point = None
        form = ttk.Frame(self, padding=14)
        form.pack(fill='both', expand=True)
        top = ttk.Frame(form); top.pack(fill='x')
        ttk.Label(top, text='波形名称').pack(side='left')
        self.name_var = tk.StringVar(value=wave['name'])
        ttk.Entry(top, textvariable=self.name_var).pack(side='left', fill='x', expand=True, padx=8)
        self.tabs = ttk.Notebook(form); self.tabs.pack(fill='both', expand=True, pady=10)
        visual = ttk.Frame(self.tabs, padding=8)
        raw = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(visual, text='可视化曲线')
        self.tabs.add(raw, text='高级：帧文本')
        ttk.Label(visual, text='在曲线上按住鼠标左键绘制；横轴为时间，纵轴为振动样本 0～100。').pack(anchor='w')
        self.canvases = {}
        self.bounds = {}
        for channel, color in [('A', '#2669a8'), ('B', '#bc3479')]:
            canvas = tk.Canvas(visual, background='white', height=150, highlightthickness=1, highlightbackground='#dce2ec')
            canvas.pack(fill='both', expand=True, pady=5)
            self.canvases[channel] = canvas
            canvas.bind('<Configure>', lambda e: self.redraw())
            canvas.bind('<Button-1>', lambda e, c=channel: self.begin_paint(c, e.x, e.y))
            canvas.bind('<B1-Motion>', lambda e, c=channel: self.paint(c, e.x, e.y))
            canvas.bind('<ButtonRelease-1>', lambda e: setattr(self, 'last_point', None))
        self.editors = {}
        ttk.Label(raw, text='每行一帧，16 位十六进制；一帧 100ms，后四字节为 0～100 的振动样本。').pack(anchor='w')
        for channel in ('A', 'B'):
            ttk.Label(raw, text=channel+' 通道').pack(anchor='w')
            field = tk.Text(raw, height=6, width=75)
            field.pack(fill='both', expand=True)
            self.editors[channel] = field
        ttk.Button(raw, text='应用帧文本到曲线', command=self.apply_raw).pack(anchor='e', pady=5)
        period = ttk.Frame(visual); period.pack(fill='x', pady=4)
        self.period_var = tk.StringVar(value=str(max(map(len, wave['channels'].values()))*100))
        ttk.Label(period, text='基础周期 ms').pack(side='left')
        ttk.Spinbox(period, from_=100, to=1800000, increment=100, textvariable=self.period_var, width=9).pack(side='left', padx=6)
        ttk.Button(period, text='调整周期并保留形状', command=self.resize_period).pack(side='left')
        self.link_channels = tk.BooleanVar(value=False)
        ttk.Checkbutton(period, text='绘制时同步 A/B', variable=self.link_channels).pack(side='left', padx=12)
        generation = ttk.Frame(form); generation.pack(fill='x')
        self.shapes = {'恒定':'constant', '渐强':'up', '渐弱':'down', '脉冲':'pulse', '正弦':'sine'}
        self.shape_var = tk.StringVar(value='正弦')
        self.target_var = tk.StringVar(value='AB')
        self.low_var = tk.StringVar(value='0'); self.high_var = tk.StringVar(value='100')
        ttk.Label(generation, text='快速生成').pack(side='left')
        ttk.Combobox(generation, textvariable=self.shape_var, values=list(self.shapes), width=6, state='readonly').pack(side='left', padx=5)
        ttk.Combobox(generation, textvariable=self.target_var, values=['AB','A','B'], width=4, state='readonly').pack(side='left')
        for label, var in [('下限', self.low_var), ('上限', self.high_var)]:
            ttk.Label(generation, text=label).pack(side='left', padx=(8,3))
            ttk.Spinbox(generation, from_=0, to=100, textvariable=var, width=5).pack(side='left')
        ttk.Button(generation, text='生成曲线', command=self.generate).pack(side='left', padx=10)
        bottom = ttk.Frame(form); bottom.pack(fill='x', pady=(10,0))
        ttk.Button(bottom, text='撤销曲线修改', command=self.undo).pack(side='left')
        ttk.Button(bottom, text='A 复制到 B', command=self.copy_a_to_b).pack(side='left', padx=6)
        self.save_button = ttk.Button(bottom, text='保存波形', command=self.save_wave)
        self.save_button.pack(side='right')
        self.sync_text(); self.after_idle(self.redraw)

    def remember(self):
        self.history.append(copy.deepcopy(self.wave['channels']))
        self.history = self.history[-30:]

    def sync_text(self):
        for channel, field in self.editors.items():
            field.delete('1.0', 'end'); field.insert('1.0', '\n'.join(self.wave['channels'][channel]))

    def redraw(self):
        duration = max(map(len, self.wave['channels'].values()))*100
        for channel, canvas in self.canvases.items():
            samples = [v for frame in self.wave['channels'][channel] for v in bytes.fromhex(frame)[4:]]
            samples += [0]*(duration//25-len(samples))
            self.bounds[channel] = draw_chart(canvas, samples, duration, channel, '#2669a8' if channel=='A' else '#bc3479')

    def begin_paint(self, channel, x, y):
        self.remember(); self.last_point = None; self.paint(channel, x, y)

    def paint(self, channel, x, y):
        left, right, top, bottom = self.bounds[channel]
        frames = self.wave['channels'][channel]
        index = round(max(0, min(1, (x-left)/(right-left)))*(len(frames)*4-1))
        value = round(max(0, min(100, (bottom-y)/(bottom-top)*100)))
        previous = self.last_point if self.last_point and self.last_point[0]==channel else (channel,index,value)
        _, old_index, old_value = previous
        targets = ('A','B') if self.link_channels.get() else (channel,)
        for target in targets:
            data = [bytearray.fromhex(frame) for frame in self.wave['channels'][target]]
            for slot in range(min(old_index,index), max(old_index,index)+1):
                if slot >= len(data)*4: continue
                fraction = (slot-old_index)/(index-old_index) if index!=old_index else 1
                data[slot//4][4+slot%4] = round(old_value+(value-old_value)*fraction)
            self.wave['channels'][target] = [frame.hex().upper() for frame in data]
        self.last_point = (channel,index,value)
        self.sync_text(); self.redraw()

    def apply_raw(self):
        try:
            checked = validate_wave({'name':self.name_var.get(), 'channels':{c:f.get('1.0','end').split() for c,f in self.editors.items()}})
            self.remember(); self.wave = checked
            self.period_var.set(str(max(map(len, checked['channels'].values()))*100))
            self.redraw(); self.tabs.select(0)
        except Exception as error: messagebox.showerror('帧文本无效', str(error), parent=self)

    def resize_period(self):
        try:
            duration = int(self.period_var.get())
            if not 100<=duration<=1800000: raise ValueError('基础周期须为 100～1800000ms')
            count = max(1, round(duration/100))*4
            self.remember()
            for channel, frames in self.wave['channels'].items():
                samples = [v for frame in frames for v in bytes.fromhex(frame)[4:]]
                values = [samples[min(len(samples)-1, int(i*len(samples)/count))] for i in range(count)]
                self.wave['channels'][channel] = [frames[min(len(frames)-1, int(i*len(frames)/(count//4)))][:8]+bytes(values[i*4:i*4+4]).hex().upper() for i in range(count//4)]
            self.period_var.set(str(count*25)); self.sync_text(); self.redraw()
        except Exception as error: messagebox.showerror('周期未调整', str(error), parent=self)

    def generate(self):
        try:
            generated = generate_wave(self.name_var.get(), self.shapes[self.shape_var.get()], int(self.period_var.get()), int(self.low_var.get()), int(self.high_var.get()))
            self.remember()
            for channel in (('A','B') if self.target_var.get()=='AB' else (self.target_var.get(),)):
                self.wave['channels'][channel] = generated['channels'][channel]
            self.sync_text(); self.redraw(); self.tabs.select(0)
        except Exception as error: messagebox.showerror('曲线未生成', str(error), parent=self)

    def undo(self):
        if self.history:
            self.wave['channels'] = self.history.pop()
            self.period_var.set(str(max(map(len, self.wave['channels'].values()))*100))
            self.sync_text(); self.redraw()

    def copy_a_to_b(self):
        self.remember(); self.wave['channels']['B'] = list(self.wave['channels']['A'])
        self.sync_text(); self.redraw()

    def save_wave(self):
        try:
            checked = validate_wave({'name':self.name_var.get(), 'channels':{c:f.get('1.0','end').split() for c,f in self.editors.items()}})
            self.on_save(checked); self.destroy()
        except Exception as error: messagebox.showerror('波形未保存', str(error), parent=self)
