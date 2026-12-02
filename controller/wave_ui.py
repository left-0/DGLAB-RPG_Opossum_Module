"""Waveform library, JSON editor, playback, shortcuts and rule preparation."""
import copy
import json
import secrets
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from media import read_duration
from waveforms import LOUDNESS_WAVE, WAVE_LOOPS as LOOPS, WaveLibrary, read_library, generate_wave, timing_options, cycle_ms, sample_at


class WaveMixin:
    def init_waves(self, resources):
        self.waves = WaveLibrary(resources/'负鼠波形/ovc-waveforms-dual-channel.json', self.settings.get('customWaveforms'))
        self.wave_duration_cache = {}
        self.hotkey_service = None
        self.wave_selected = tk.StringVar(value=self.settings.get('selectedWave', 'ALARM'))
        self.wave_loop = tk.StringVar(value=next((k for k,v in LOOPS.items() if v == self.settings.get('waveLoop', 'loop')), '循环'))
        self.wave_intensity = tk.StringVar(value=str(self.settings.get('waveIntensity', 10)))
        self.wave_channel = tk.StringVar(value=self.settings.get('waveChannel', 'AB'))
        self.long_wave = tk.StringVar()
        self.wave_play_key = tk.StringVar(value=self.settings.get('wavePlayKey', 'Ctrl+Alt+F6'))
        self.wave_stop_key = tk.StringVar(value=self.settings.get('waveStopKey', 'Ctrl+Alt+F7'))
        self.intensity_keys = {name: tk.StringVar(value=self.settings.get('intensity'+name+'Key', default))
                               for name, default in (('Up','Ctrl+Alt+F9'), ('Down','Ctrl+Alt+F8'), ('Reset','Ctrl+Alt+F10'))}
        defaults = self.settings.get('waveRuleDefaults', {})
        self.wave_period_factor = tk.StringVar(value=str(defaults.get('waveformPeriodFactor', 1.0)))
        self.wave_interval = tk.StringVar(value=str(defaults.get('waveformIntervalMs', 0)))
        self.wave_playback_status=tk.StringVar(value='手动播放应用当前周期系数与间隔，无需先保存。')

    def visible_waves(self):
        hidden = set(self.settings.get('hiddenWaveforms', ()))
        return {key: wave for key, wave in self.waves.all().items() if key not in hidden}

    def wave_choices(self, *, audio=False, keep=None):
        choices = {'自动（短音频恒定 / 长音频默认）': 'auto'}
        if audio:
            choices['跟随响度'] = LOUDNESS_WAVE
        waves = self.visible_waves()
        if keep and keep not in waves and keep in self.waves.all():
            waves[keep] = self.waves.get(keep)
        choices.update({wave['name']+' ['+key+']': key for key, wave in waves.items()})
        return choices

    def wave_label(self, key):
        return next((label for label, identity in self.wave_choices(audio=True, keep=key).items() if identity == key),
                    '未知波形 ['+str(key)+']')

    def build_wave_page(self):
        page = ttk.Frame(self.pages, padding=14)
        self.pages.add(page, text='波形控制')
        self.wave_page = page
        self.wave_table = self.table(page, [('name', '波形名称', 220), ('id', 'ID', 160), ('source', '来源', 90), ('length', '周期 ms', 100)], 10)
        self.wave_table.bind('<<TreeviewSelect>>', self.choose_wave_row)
        row = ttk.Frame(page)
        row.pack(fill='x', side='bottom', before=self.wave_table.master, pady=10)
        for label, command in [('导入波形', self.import_waves), ('导出选中', self.export_wave), ('编辑波形', self.edit_wave),
                               ('新建波形', lambda: self.edit_wave(new=True)), ('删除 / 隐藏', self.delete_waves),
                               ('恢复自带波形', self.restore_builtin_waves)]:
            ttk.Button(row, text=label, command=command).pack(side='left', padx=(0, 6))
        controls = ttk.LabelFrame(page, text='播放与默认设置', padding=12)
        controls.pack(fill='x', side='bottom', before=row)
        first = ttk.Frame(controls)
        first.pack(fill='x')
        ttk.Label(first, text='循环方式').pack(side='left')
        ttk.Combobox(first, textvariable=self.wave_loop, values=list(LOOPS), state='readonly', width=10).pack(side='left', padx=6)
        ttk.Label(first, text='通道').pack(side='left')
        ttk.Combobox(first, textvariable=self.wave_channel, values=['AB','A','B'], state='readonly', width=5).pack(side='left', padx=6)
        ttk.Label(first, text='强度').pack(side='left')
        ttk.Spinbox(first, textvariable=self.wave_intensity, from_=0, to=200, width=6).pack(side='left', padx=6)
        ttk.Button(first, text='播放选中波形', command=self.play_selected_wave).pack(side='left', padx=6)
        ttk.Button(first, text='停止波形', command=self.halt_output).pack(side='left')
        timing = ttk.Frame(controls); timing.pack(fill='x', pady=(10,0))
        ttk.Label(timing, text='周期时长系数 ×').pack(side='left')
        ttk.Spinbox(timing, from_=0.1, to=10, increment=0.1, textvariable=self.wave_period_factor, width=6).pack(side='left', padx=6)
        ttk.Label(timing, text='周期间隔 ms').pack(side='left')
        ttk.Spinbox(timing, from_=0, to=60000, increment=100, textvariable=self.wave_interval, width=8).pack(side='left', padx=6)
        ttk.Button(timing, text='设为全局默认', command=self.save_wave_defaults).pack(side='left', padx=8)
        second = ttk.Frame(controls)
        second.pack(fill='x', pady=(12,0))
        ttk.Label(second, text='长音频默认波形').pack(side='left')
        self.long_wave_box = ttk.Combobox(second, textvariable=self.long_wave, state='readonly', width=35)
        self.long_wave_box.pack(side='left', padx=6)
        ttk.Label(second, text='用于 >5s 音频及全部 BGS / BGM').pack(side='left')
        ttk.Button(second, text='保存波形设置', command=self.save_wave_options).pack(side='right', padx=8)
        shortcuts = ttk.Frame(controls)
        shortcuts.pack(fill='x', pady=(10, 0))
        for label, variable in [('播放',self.wave_play_key), ('停止',self.wave_stop_key),
                                ('额外 +1',self.intensity_keys['Up']), ('额外 -1',self.intensity_keys['Down']),
                                ('恢复 +0',self.intensity_keys['Reset'])]:
            ttk.Label(shortcuts, text=label).pack(side='left', padx=(0, 4))
            ttk.Entry(shortcuts, textvariable=variable, width=13, font=('Microsoft YaHei UI',9)).pack(side='left', padx=(0, 9))
        ttk.Label(controls,textvariable=self.wave_playback_status,wraplength=1060,foreground='#185a90').pack(anchor='w',pady=(8,0))
        self.wave_canvas = tk.Canvas(page, height=175, bg='white', highlightthickness=0)
        self.wave_canvas.pack(fill='x', side='bottom', before=controls, pady=8)
        self.wave_canvas.bind('<Configure>', lambda event: self.draw_wave())
        for variable in (self.wave_period_factor, self.wave_interval, self.wave_loop):
            variable.trace_add('write', lambda *args: self.draw_wave())
        self.refresh_waves()

    def refresh_waves(self):
        self.wave_table.delete(*self.wave_table.get_children())
        visible = self.visible_waves()
        for key, wave in visible.items():
            self.wave_table.insert('', 'end', iid=key, values=(wave['name'],key,'自定义' if key in self.waves.custom else '自带波形', max(len(a) for a in wave['channels'].values())*100))
        key = self.wave_selected.get()
        if key not in visible:
            key = next(iter(visible), 'CONSTANT')
            self.wave_selected.set(key)
        if key in visible:
            self.wave_table.selection_set(key)
        keep = self.settings.get('longAudioWaveform', 'ALARM')
        choices = {k:v for k,v in self.wave_choices(keep=keep).items() if v != 'auto'}
        self.long_wave_box['values'] = list(choices)
        self.long_wave.set(self.wave_label(self.settings.get('longAudioWaveform', 'ALARM')))
        self.draw_wave()

    def choose_wave_row(self, event=None):
        selected = self.wave_table.selection()
        if selected:
            self.wave_selected.set(selected[0])
            self.settings['selectedWave'] = selected[0]
            self.draw_wave()

    def draw_wave(self):
        if not hasattr(self, 'wave_canvas'): return
        self.wave_canvas.delete('all')
        wave = self.waves.get(self.wave_selected.get() if self.wave_selected.get() in self.waves.all() else 'CONSTANT')
        try: factor, gap = timing_options(float(self.wave_period_factor.get()), int(self.wave_interval.get()))
        except ValueError: return
        mode = LOOPS[self.wave_loop.get()]
        base = max(map(len,wave['channels'].values()))*100
        duration = cycle_ms(base//100, mode, factor, gap)
        width = max(300, self.wave_canvas.winfo_width())
        left, right = 40, width-20
        self.wave_canvas.create_text(left, 12, anchor='w', text=f'基础周期 {base/1000:g}s  × {factor:g}；间隔 {gap/1000:g}s；当前完整周期 {duration/1000:g}s')
        for tick in range(5):
            x = left+(right-left)*tick/4
            self.wave_canvas.create_line(x,30,x,145,fill='#e0e5ee')
            self.wave_canvas.create_text(x,160,text=f'{duration*tick/4000:g}s',fill='#667085')
        for channel, color, baseline in [('A','#2669a8',78),('B','#bc3479',140)]:
            frames=wave['channels'][channel]
            frames=frames+['0A0A0A0A00000000']*(base//100-len(frames))
            points=[]
            for index in range(1001):
                _,value=sample_at(frames,min(duration-0.001,duration*index/1000),mode,factor,gap)
                points.extend([left+index*(right-left)/1000,baseline-value*0.42])
            self.wave_canvas.create_text(12,baseline-22,text=channel,fill=color)
            self.wave_canvas.create_line(left,baseline,right,baseline,fill='#ccc')
            self.wave_canvas.create_line(*points,fill=color,width=2)

    def current_wave_timing(self):
        factor, gap = timing_options(float(self.wave_period_factor.get()), int(self.wave_interval.get()))
        return {'waveformPeriodFactor':factor, 'waveformIntervalMs':gap}

    def save_wave_defaults(self):
        try:
            timing=self.current_wave_timing()
            self.settings['waveRuleDefaults']=timing
            self.save();self.log('已保存全局波形周期与间隔默认值')
        except Exception as error:messagebox.showerror('默认设置未保存', str(error))

    def save_wave_options(self):
        try:
            from hotkeys import parse_hotkey
            bindings = [parse_hotkey(value) for value in [self.wave_play_key.get(), self.wave_stop_key.get(), *[v.get() for v in self.intensity_keys.values()]]]
            if len(set(bindings)) != len(bindings):
                raise ValueError('全局快捷键不能重复')
            self.settings.update({'intensity'+name+'Key': var.get() for name, var in self.intensity_keys.items()})
            if not 0 <= int(self.wave_intensity.get()) <= 200:raise ValueError('波形强度应在 0～200')
            timing = self.current_wave_timing()
            self.settings.update(waveLoop=LOOPS[self.wave_loop.get()], waveIntensity=int(self.wave_intensity.get()),waveChannel=self.wave_channel.get(),
                longAudioWaveform=self.wave_choices(keep=self.settings.get('longAudioWaveform', 'ALARM'))[self.long_wave.get()],wavePlayKey=self.wave_play_key.get(),waveStopKey=self.wave_stop_key.get(),selectedWave=self.wave_selected.get(),waveRuleDefaults=timing)
            self.save()
            self.register_wave_hotkeys()
            self.log('波形设置已保存')
        except Exception as error:messagebox.showerror('设置未保存',str(error))

    def register_wave_hotkeys(self):
        if not self.startup:return
        from hotkeys import GlobalHotkeys
        if self.hotkey_service:self.hotkey_service.close()
        self.hotkey_service=GlobalHotkeys(self.settings.get('wavePlayKey','Ctrl+Alt+F6'),self.settings.get('waveStopKey','Ctrl+Alt+F7'),self.notify, *[v.get() for v in self.intensity_keys.values()])

    def import_waves(self):
        path=filedialog.askopenfilename(title='导入波形 JSON',filetypes=[('JSON','*.json')])
        if not path:return
        try:
            if __import__('pathlib').Path(path).stat().st_size>8*1024*1024:raise ValueError('波形文件超过 8 MB')
            incoming=read_library(json.loads(__import__('pathlib').Path(path).read_text(encoding='utf-8-sig')))
            self.waves.custom.update(incoming);self.settings['customWaveforms']=copy.deepcopy(self.waves.custom)
            self.settings['hiddenWaveforms'] = sorted(set(self.settings.get('hiddenWaveforms', ())) - incoming.keys())
            self.save();self.refresh_waves();self.log(f'已导入 {len(incoming)} 个波形')
        except Exception as error:messagebox.showerror('波形导入失败',str(error))

    def export_wave(self):
        key=self.wave_selected.get()
        path=filedialog.asksaveasfilename(defaultextension='.json',filetypes=[('JSON','*.json')])
        if path:__import__('pathlib').Path(path).write_text(json.dumps({'waveforms':{key:self.waves.get(key)}},ensure_ascii=False,indent=2),encoding='utf-8')

    def delete_waves(self, confirmed=False):
        selected = set(self.wave_table.selection())
        if not selected:
            return
        custom = selected & self.waves.custom.keys()
        hidden = selected & self.waves.builtins.keys()
        removed = custom - hidden
        if not confirmed and not messagebox.askyesno('删除 / 隐藏波形',
                f'删除 {len(custom)} 个自定义波形，隐藏 {len(hidden)} 个自带波形？\n引用已删除波形的规则及默认值会改用自动波形。',
                parent=self.root):
            return
        old_settings, old_custom = copy.deepcopy(self.settings), self.waves.custom.copy()
        self.waves.custom = {key: wave for key, wave in old_custom.items() if key not in custom}
        self.settings['customWaveforms'] = self.waves.custom
        self.settings['hiddenWaveforms'] = sorted(set(self.settings.get('hiddenWaveforms', ())) | hidden)
        for profile in (self.settings, *self.settings['profiles'].values()):
            for rule in (*profile.get('rules', ()), profile.get('ruleDefaults') or {}):
                if rule.get('waveformId') in removed:
                    rule['waveformId'] = 'auto'
        if self.settings.get('longAudioWaveform') in removed:
            self.settings['longAudioWaveform'] = 'ALARM'
        if self.wave_selected.get() in selected:
            self.wave_selected.set(next(iter(self.visible_waves()), 'CONSTANT'))
            self.settings['selectedWave'] = self.wave_selected.get()
        try:
            self.save()
        except (OSError, ValueError) as error:
            self.settings, self.waves.custom = old_settings, old_custom
            self.wave_selected.set(self.settings.get('selectedWave', 'CONSTANT'))
            messagebox.showerror('波形删除未保存', str(error), parent=self.root)
            return
        self.halt_output()
        self.engine.set_rules(self.settings['rules'])
        self.refresh_waves()
        self.refresh_rules()

    def restore_builtin_waves(self):
        hidden = self.settings.pop('hiddenWaveforms', [])
        try:
            self.save()
        except (OSError, ValueError) as error:
            self.settings['hiddenWaveforms'] = hidden
            messagebox.showerror('未能恢复波形', str(error), parent=self.root)
            return
        self.refresh_waves()

    def edit_wave(self,new=False):
        from wave_editor import WaveEditor
        key='CUSTOM_'+secrets.token_hex(4) if new else self.wave_selected.get()
        wave=generate_wave('新波形','sine',2000) if new else copy.deepcopy(self.waves.get(key))
        def save(checked):
            self.waves.custom[key]=checked
            self.settings['customWaveforms']=copy.deepcopy(self.waves.custom)
            self.wave_selected.set(key);self.save();self.refresh_waves()
        return WaveEditor(self.root,wave,save,new)

    def prepare_rule(self,rule,result=None,apply_factor=True,loudness=None):
        ready=dict(rule)
        result=result or {}
        duration=ready['durationMs']
        if duration=='s-d':
            duration=result.get('durationMs')
            if not duration and loudness is not None:
                duration = max(0, (loudness[1] - result.get('offsetMs', 0))/result.get('pitch', 1))
            if not duration:
                key=(self.settings['gameFolder'],result.get('audioKind'),result.get('audioName'))
                if key not in self.wave_duration_cache:self.wave_duration_cache[key]=read_duration(*key)
                duration=self.wave_duration_cache[key]
        if type(duration) not in (int,float) or not 0<duration<=86400000:raise ValueError('音频时长未知，无法使用 s-d')
        factor=float(self.duration_factor.get()) if apply_factor else 1.0
        if not 0.1<=factor<=10:raise ValueError('整体时长系数应在 0.1～10 之间')
        ready['durationMs']=max(100,round(duration*factor))
        key=ready.get('waveformId','auto')
        if key=='auto':
            long_audio=result.get('source')=='audio' and (result.get('audioKind') in ('bgs','bgm') or (result.get('durationMs') or duration)>5000)
            key=self.settings.get('longAudioWaveform','ALARM') if long_audio else 'CONSTANT'
        if key == LOUDNESS_WAVE:
            if loudness is None:
                raise ValueError('还没有音频响度数据')
            from loudness import make_loudness_frames
            from waveforms import DEFAULT_LOUDNESS_CONTRAST, DEFAULT_LOUDNESS_RELEASE_MS
            frames = make_loudness_frames(loudness[0], rule.get('loudnessScale', 'fixed'), rule.get('loudnessCurve'),
                                          contrast=rule.get('loudnessContrast', DEFAULT_LOUDNESS_CONTRAST),
                                          release_ms=rule.get('loudnessReleaseMs', DEFAULT_LOUDNESS_RELEASE_MS))
            pitch = result.get('pitch', 1)
            ready.update(_waveChannels={'A': frames, 'B': frames}, waveformLoop='once', waveformPeriodFactor=1/pitch,
                         waveformIntervalMs=0, _waveStartMs=result.get('offsetMs', 0)/pitch)
        else:
            wave = self.waves.get(key)['channels']
            longest = max(map(len, wave.values()))
            ready['_waveChannels'] = {channel: frames+['0A0A0A0A00000000']*(longest-len(frames)) for channel, frames in wave.items()}
            timing_options(ready.get('waveformPeriodFactor',1.0),ready.get('waveformIntervalMs',0))
            audio_default=result.get('source')=='audio' and (result.get('audioKind') in ('bgm','bgs') or (result.get('durationMs') or duration)>5000)
            ready['waveformLoop']=ready.get('waveformLoop','loop' if audio_default or rule.get('waveformId','auto')=='auto' else self.settings.get('waveLoop','loop'))
        ready.pop('_continuous',None)
        if result.get('source') == 'audio' and result.get('loop') and rule['durationMs'] == 's-d':
            ready['_continuous'] = True
            if key == LOUDNESS_WAVE:
                ready['_audioLoopCycleMs'] = loudness[1]/result.get('pitch', 1)
        if result.get('source')=='audio' and result.get('playbackId'):
            ready['_audioPlayback']=(result['session'],result['playbackId'])
            ready['_audioEventTime'] = result.get('_receivedAt', time.monotonic())
        if '_outputOrder' in result:
            ready['_outputOrder'] = result['_outputOrder']
        if result.get('session'):
            ready['_gameSession'] = result['session']
        return ready

    def dispatch_rule(self,rule,used):
        for channel in (('A','B') if rule['channel']=='AB' else (rule['channel'],)):
            if channel in used:continue
            cap=int(self.cap.get())
            if not 0<=cap<=200:raise ValueError('强度上限应在 0～200')
            prepared=dict(rule,channel=channel,_waveFrames=rule['_waveChannels'][channel],
                          _displayOnly=rule.get('_displayOnly', not self.target_ready()))
            if self.scheduler.submit(prepared):
                self.log(('未连接设备，仅显示波形：' if prepared['_displayOnly'] else '已提交设备指令：')+
                         channel+' 通道 / '+str(min(rule['intensity'],cap))+' 强度','hit')
            elif self.scheduler.is_audio_waiting(prepared):
                self.log('音频暂让当前通道，仍播放时自动接续：'+rule['name']+' / '+channel,'priority')
            else:
                self.log('已忽略低优先级规则：'+rule['name']+' / '+channel,'priority')
            used.add(channel)

    def play_selected_wave(self):
        try:
            if self.root.grab_current():return
            if not self.armed.get():raise ValueError('请先点击右上角开始输出')
            if not self.target_ready() and not self.output_overlay.enabled.get():raise ValueError('请先连接负鼠，或在实时输出波形页开启悬浮窗')
            key=self.wave_selected.get();wave=self.waves.get(key);mode=LOOPS[self.wave_loop.get()]
            rule={'name':wave['name'],'channel':self.wave_channel.get(),'intensity':int(self.wave_intensity.get()),'durationMs':max(len(f) for f in wave['channels'].values())*100,
                  'priority':100,'waveformId':key,'waveformLoop':mode,**self.current_wave_timing()}
            rule['durationMs']=max(100,round(cycle_ms(max(map(len,wave['channels'].values())),mode,rule['waveformPeriodFactor'],rule['waveformIntervalMs'])))
            if not 0<=rule['intensity']<=200:raise ValueError('强度应在 0～200')
            ready=self.prepare_rule(rule,apply_factor=False);ready['_continuous']=mode!='once'
            self.dispatch_rule(ready,set())
            text=f"播放波形：{wave['name']} / 周期系数 ×{rule['waveformPeriodFactor']:g} / 周期间隔 {rule['waveformIntervalMs']}ms / 完整周期 {rule['durationMs']/1000:g}s"
            self.wave_playback_status.set(text)
            self.log(text)
        except Exception as error:self.log('波形未播放：'+str(error))
