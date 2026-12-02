"""The same Tk rule controls for single editing, batches and JSON templates."""
import tkinter as tk
from tkinter import messagebox, ttk

from core import audio_rule_matches, normalize_audio_name
from rule_parameters import FIELD_DEFAULTS, MATCH_KEYS, OUTPUT_KEYS, WAVE_KEYS, field_text, parse_field
from waveforms import LOUDNESS_SCALES, LOUDNESS_WAVE, WAVE_LOOPS

LOOP_CHOICES = {'自动': None, **WAVE_LOOPS}
CHOICES = {'source': {'文字': 'dialogue', '音频': 'audio'},
           'textCategory': {'全部文字': 'all', '对话': 'dialogue', '战斗提示': 'battle',
                            '小字提示': 'popup', '技能说明': 'help', '滚动文字': 'scroll'},
           'channel': {key: key for key in ('AB', 'A', 'B')}, 'enabled': {'启用': True, '停用': False},
           'waveformLoop': LOOP_CHOICES, 'loudnessScale': LOUDNESS_SCALES}
LABELS = dict(source='触发类型', name='规则名称', keywords='关键词（用 | 分隔）', audioName='音频名称（用 | 分隔）',
              textCategory='消息类别', channel='通道', intensity='强度 0～200',
              durationMs='时长 ms / s-d', cooldownMs='冷却 ms', priority='优先级 0～100', enabled='启用状态',
              waveformId='波形选择', waveformLoop='波形循环方式', waveformPeriodFactor='波形周期系数 ×',
              waveformIntervalMs='波形间隔 ms', loudnessScale='响度强度尺度', loudnessCurve='dBFS:强度 %',
              loudnessMinStrength='最低振动强度（0 关闭）', loudnessContrast='脉冲对比度 ×（1 原样）',
              loudnessReleaseMs='响度回落 ms（0 立即）')
TEXT_ONLY = {'keywords', 'textCategory'}
TIMING = {'waveformLoop', 'waveformPeriodFactor', 'waveformIntervalMs'}


class RuleForm:
    def __init__(self, app, dialog, value, *, audio_only=False, show_name=False, batch=(), new=False,
                 preview_audio=(), preview_files=()):
        self.app, self.value, self.batch = app, value, tuple(batch)
        self.only_audio, self.new = audio_only, new
        self.preview_audio, self.preview_files = tuple(preview_audio), tuple(preview_files)
        self.variables, self.widgets, self.checks, self.check_widgets = {}, {}, {}, {}
        self.choices = dict(CHOICES)
        self.wave_id = value.get('waveformId', 'auto')
        self.choices['waveformId'] = app.wave_choices(audio=True, keep=self.wave_id)
        self.body = ttk.Frame(dialog, padding=(13, 12, 13, 6))
        self.body.pack(fill='both', expand=True)
        if not audio_only:
            self.group('匹配条件', MATCH_KEYS)
        elif show_name:
            self.group('规则名称', ('name',))
        self.group('输出参数', OUTPUT_KEYS)
        wave = self.group('波形', WAVE_KEYS)
        self.curve_button = ttk.Button(wave, text='曲线编辑与预览…', command=self.open_curve_editor)
        self.curve_button.grid(row=len(WAVE_KEYS), column=1, sticky='w', pady=(5, 2))
        self.response_hint = ttk.Label(wave, wraplength=290, foreground='#55677b')
        self.response_hint.grid(row=len(WAVE_KEYS)+1, column=0, columnspan=2, sticky='w', pady=(5,0))
        for key, var in self.variables.items():
            if key in ('source', 'waveformId', 'loudnessScale'):
                var.trace_add('write', self.update)
        for var in self.checks.values():
            var.trace_add('write', self.update)
        self.widgets['waveformId'].bind('<<ComboboxSelected>>', self.wave_selected)
        for key in ('fields', 'checks'):
            setattr(dialog, key, self.variables if key == 'fields' else self.checks)
        for alias, key in (('wave_var', 'waveformId'), ('scale_var', 'loudnessScale'), ('curve_var', 'loudnessCurve'),
                           ('minimum_var', 'loudnessMinStrength'),
                           ('loop_var', 'waveformLoop'), ('source_var', 'source'), ('keywords_var', 'keywords'),
                           ('audio_name_var', 'audioName')):
            if key in self.variables:
                setattr(dialog, alias, self.variables[key])
        self.update()

    def group(self, name, keys):
        panel = ttk.LabelFrame(self.body, text=name, padding=8)
        panel.pack(side='left', fill='both', expand=True, padx=(0, 6))
        for row, key in enumerate(keys):
            value = self.value.get(key, FIELD_DEFAULTS[key])
            options = self.choices.get(key)
            label = LABELS[key]
            if self.batch and any(rule.get(key, FIELD_DEFAULTS[key]) != value for rule in self.batch[1:]):
                label += ' *'
            if self.batch:
                check = self.checks[key] = tk.BooleanVar(value=False)
                control = self.check_widgets[key] = ttk.Checkbutton(panel, text=label, variable=check)
            else:
                control = ttk.Label(panel, text=label)
            control.grid(row=row, column=0, sticky='w', padx=(0, 6), pady=4)
            shown = next((label for label, stored in options.items() if value == stored), None) if options else None
            variable = self.variables[key] = tk.StringVar(value=shown if shown is not None else field_text(key, value))
            entries = ['s-d', '1000', '3000', '5000'] if key == 'durationMs' else None
            if options or entries:
                widget = ttk.Combobox(panel, values=list(options or entries), textvariable=variable, width=22)
            else:
                widget = ttk.Entry(panel, textvariable=variable, width=24)
            widget.grid(row=row, column=1, sticky='ew')
            self.widgets[key] = widget
        panel.columnconfigure(1, weight=1)
        return panel

    def selected(self, key):
        return self.choices[key].get(self.variables[key].get())

    def set_values(self, values):
        self.wave_id = values.get('waveformId', 'auto')
        self.choices['waveformId'] = self.app.wave_choices(audio=True, keep=self.wave_id)
        for key, var in self.variables.items():
            value = values.get(key, FIELD_DEFAULTS[key])
            options = self.choices.get(key, {})
            label = next((label for label, stored in options.items() if stored == value), None)
            var.set(label if label is not None else field_text(key, value))
        self.update()

    def update(self, *_):
        if 'source' in self.variables and (not self.batch or self.checks['source'].get()):
            sources = {self.selected('source')}
        elif self.batch:
            sources = {rule.get('source', 'dialogue') for rule in self.batch}
        else:
            sources = {'audio'}
        audio = sources == {'audio'}
        text = sources == {'dialogue'}
        previous_audio = getattr(self, 'audio_active', None)
        self.audio_active = audio
        self.choices['waveformId'] = self.app.wave_choices(audio=audio, keep=self.wave_id)
        self.widgets['waveformId'].configure(values=list(self.choices['waveformId']))
        wave_field = self.variables['waveformId']
        if wave_field.get() not in self.choices['waveformId']:
            wave_field.set(self.app.wave_label('auto'))
        elif self.new and audio and previous_audio is False:
            from features import rule_defaults
            wave_field.set(self.app.wave_label(rule_defaults(self.app.settings, audio=True)['waveformId']))
            self.wave_selected(None)
        if text and previous_audio and not self.batch and self.variables['durationMs'].get().lower() == 's-d':
            self.variables['durationMs'].set('1000')
        wave_is_set = not self.batch or self.checks['waveformId'].get()
        follow = self.selected('waveformId') == LOUDNESS_WAVE if wave_is_set else all(
            rule.get('waveformId') == LOUDNESS_WAVE for rule in self.batch)
        scale_is_set = not self.batch or self.checks['loudnessScale'].get()
        custom = self.selected('loudnessScale') == 'custom' if scale_is_set else all(
            rule.get('loudnessScale', 'fixed') == 'custom' for rule in self.batch)
        available = set(self.variables)
        if not text:
            available.difference_update(TEXT_ONLY)
        if not audio:
            available.discard('audioName')
        if follow:
            available.difference_update(TIMING)
        if not (audio and follow):
            available.difference_update(('loudnessScale', 'loudnessCurve', 'loudnessMinStrength',
                                         'loudnessContrast', 'loudnessReleaseMs'))
        elif not custom:
            available.discard('loudnessCurve')
        self.available = available
        for key, widget in self.widgets.items():
            allowed = key in available
            if self.batch:
                self.check_widgets[key].configure(state='normal' if allowed else 'disabled')
                allowed = allowed and self.checks[key].get()
            widget.configure(state=('readonly' if key in self.choices else 'normal') if allowed else 'disabled')
        self.curve_button.configure(state='normal' if 'loudnessCurve' in available else 'disabled')
        self.response_hint.configure(text='对比度越大，强弱差别越明显；回落越短，脉冲更利落。'
                                     if audio and follow else '')

    def wave_selected(self, _event):
        if self.new and self.selected('waveformId') == LOUDNESS_WAVE and self.variables['durationMs'].get() == '1000':
            self.variables['durationMs'].set('s-d')

    def preview_sources(self):
        sources = {}
        for path in self.preview_files:
            label = f'文件列表 · {path.parent.name}/{path.name}'
            sources.setdefault(label, ('file', path))
        recent = tuple(reversed(self.app.audio_history.values()))
        selected = [self.app.audio_history[row] for row in self.app.audio_table.selection() if row in self.app.audio_history]
        names = (parse_field('audioName', self.variables['audioName'].get()) if 'audioName' in self.variables
                 else self.value.get('audioName', []))
        matches = []
        if names:
            try:
                matches = [row for row in recent if audio_rule_matches({'audioName': names}, normalize_audio_name(row['audioName']))]
            except ValueError:
                pass
        chosen = [*self.preview_audio, *matches, *selected, *recent]
        for row in chosen:
            label = row['audioKind']+'/'+row['audioName']
            if row.get('durationMs'):
                label += f" · {row['durationMs']/1000:.2f}s"
            sources.setdefault(label, ('game', row))
            if len(sources) >= 200:
                break
        return sources

    def open_curve_editor(self):
        from loudness_editor import LoudnessEditor
        owner = self.body.winfo_toplevel()
        variable = self.variables['loudnessCurve']
        minimum_var = self.variables['loudnessMinStrength']
        try:
            points = parse_field('loudnessCurve', variable.get())
            minimum = parse_field('loudnessMinStrength', minimum_var.get())
            contrast = parse_field('loudnessContrast', self.variables['loudnessContrast'].get())
            release_ms = parse_field('loudnessReleaseMs', self.variables['loudnessReleaseMs'].get())
            levels = int(self.app.cap.get()), int(self.variables['intensity'].get())
            if not all(0 <= value <= 200 for value in levels):
                raise ValueError('强度和输出上限须在 0～200 之间')
            intensity = min(levels)
        except ValueError as error:
            messagebox.showerror('无法打开响度编辑器', str(error), parent=owner)
            return None

        def apply(curve, threshold):
            variable.set(curve)
            minimum_var.set(str(threshold))
            if self.batch:
                self.checks['loudnessCurve'].set(True)
                if threshold != minimum:
                    self.checks['loudnessMinStrength'].set(True)

        def apply_response(new_contrast, new_release):
            self.variables['loudnessContrast'].set(str(new_contrast))
            self.variables['loudnessReleaseMs'].set(str(new_release))
            if self.batch:
                if new_contrast != contrast:self.checks['loudnessContrast'].set(True)
                if new_release != release_ms:self.checks['loudnessReleaseMs'].set(True)

        return LoudnessEditor(owner, self.app, points, self.preview_sources(), intensity, minimum, apply,
                              contrast=contrast, release_ms=release_ms, on_response=apply_response)

    def read(self):
        result = {}
        for key, var in self.variables.items():
            if key in self.available and (not self.batch or self.checks[key].get()):
                try:
                    result[key] = self.choices[key][var.get()] if key in self.choices else parse_field(key, var.get())
                except (ValueError, KeyError) as error:
                    raise ValueError(f'{LABELS[key]}填写有误。{error}' if key == 'loudnessCurve' else f'{LABELS[key]}填写有误') from error
        if not self.batch and result.get('waveformId') == LOUDNESS_WAVE:
            result.update(waveformLoop='once', waveformPeriodFactor=1.0, waveformIntervalMs=0)
        return result
