"""UI actions for profiles, logs, exchange and local audio preview."""
import copy
import json
import re
import threading
import time
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from core import audio_rule_matches, normalize_audio_name
from features import (LOG_CATEGORIES, PROFILE_KEYS, RULE_DEFAULT_FIELDS, game_key, import_rules,
                      migrate_profiles, select_profile, stash_profile, rule_defaults, RULE_DEFAULTS, batch_update_rules)
from media import read_audio
from rule_form import RuleForm
from rule_parameters import apply_fields


class ManagementMixin:
    def init_management(self):
        migrate_profiles(self.settings)
        self.settings.setdefault('logCategories', list(LOG_CATEGORIES))
        self.settings.setdefault('ruleDefaults', dict(RULE_DEFAULTS))
        if not self.settings.get('voiceCategoriesAdded'):
            for data in [self.settings, *self.settings.get('profiles',{}).values()]:
                categories = data.setdefault('logCategories', list(LOG_CATEGORIES))
                for category in ('voice','other'):
                    if category not in categories: categories.append(category)
            self.settings['voiceCategoriesAdded'] = True
        self.log_history = []
        self.deleted_rules = None
        self.batch_undo = None
        self.incoming_profile = None

    def build_profiles(self, parent):
        row = ttk.Frame(parent)
        row.pack(fill='x', pady=(0, 8))
        ttk.Label(row, text='游戏配置').pack(side='left')
        self.profile_box = ttk.Combobox(row, state='readonly')
        self.profile_box.pack(side='left', fill='x', expand=True, padx=8)
        self.profile_box.bind('<<ComboboxSelected>>', lambda event: self.activate_profile(key=self.profile_ids[self.profile_box.current()]))
        ttk.Button(row, text='选择游戏 / 新建配置', command=self.choose_profile).pack(side='left')
        ttk.Button(row, text='重命名', command=self.rename_profile).pack(side='left', padx=(6, 0))
        ttk.Button(row, text='切换到来讯游戏', command=self.follow_incoming_profile).pack(side='left', padx=(6, 0))
        self.refresh_profiles()

    def refresh_profiles(self):
        self.profile_ids = list(self.settings['profiles'])
        self.profile_box['values'] = [(Path(p['gameFolder']).name + ' · ' if p.get('gameFolder') else '') + p.get('name', '') for p in self.settings['profiles'].values()]
        self.profile_box.current(self.profile_ids.index(self.settings['activeProfile']))
        profile = self.settings['profiles'][self.settings['activeProfile']]
        self.game_label.set('当前游戏：' + profile.get('name', '') + '  ·  ' + profile.get('gameFolder', ''))
        self.configure_rpg_profile()
        if hasattr(self, 'ns_restore_button'):
            from nscripter_audio import nscripter_content
            from nscripter_live import NsPlayback, linked
            folder = nscripter_content(profile.get('gameFolder'))
            if linked(folder):
                self.ns_restore_button.pack(side='left', padx=8)
                if not self.ns_audio or self.ns_audio.root != folder:
                    self.ns_audio = NsPlayback(folder)
            else:
                self.ns_restore_button.pack_forget()
                self.ns_audio = None
        if hasattr(self, 'rgss_restore_button'):
            from rgss3 import rgss3_game, rgss3_linked
            from rgss3_audio import RgssPlayback
            rgss = rgss3_game(profile.get('gameFolder'))
            if rgss3_linked(rgss):
                self.rgss_restore_button.pack(side='left', padx=8)
                if not self.rgss_audio or self.rgss_audio.root != rgss.root:
                    self.rgss_audio = RgssPlayback(rgss.root)
            else:
                self.rgss_restore_button.pack_forget()
                self.rgss_audio = None
        if hasattr(self, 'kawagoe_restore_button'):
            from kawagoe import kawagoe_content, linked, KawagoePlayback
            folder = kawagoe_content(profile.get('gameFolder'))
            if linked(folder):
                self.kawagoe_restore_button.pack(side='left', padx=8)
                if not self.kawagoe_audio or self.kawagoe_audio.root != folder:
                    self.kawagoe_audio = KawagoePlayback(folder)
            else:
                self.kawagoe_restore_button.pack_forget()
                self.kawagoe_audio = None
        if hasattr(self,'audio_library_button'):
            from yaku_audio import yaku_content
            from nscripter_audio import nscripter_content
            from unity_audio import is_single, unity_content
            from rgss3 import rgss3_content
            from kawagoe import kawagoe_content
            folder=profile.get('gameFolder','')
            if folder and (yaku_content(folder) or nscripter_content(folder) or is_single(unity_content(folder)) or rgss3_content(folder) or kawagoe_content(folder)):self.audio_library_button.pack(side='left',padx=(0,5))
            else:self.audio_library_button.pack_forget()
        if hasattr(self,'henten_restore_button'):
            from henten import henten_content, electron_content, ORIGINAL
            folder=profile.get('gameFolder','')
            installed=folder and (henten_content(folder) or electron_content(folder)) and (Path(folder)/'resources'/ORIGINAL).is_file()
            if installed:self.henten_restore_button.pack(side='left',padx=8)
            else:self.henten_restore_button.pack_forget()
        if hasattr(self,'kurea_restore_button'):
            from kurea import kurea_content
            from unity_audio import unity_installed
            folder=profile.get('gameFolder','')
            if folder and kurea_content(folder) and (Path(folder)/'.dglab-kurea/installed.sha256').is_file():
                self.kurea_restore_button.configure(text='还原 Kurea')
                self.kurea_restore_button.pack(side='left',padx=8)
            elif folder and unity_installed(folder):
                self.kurea_restore_button.configure(text='还原 Unity 游戏')
                self.kurea_restore_button.pack(side='left',padx=8)
            else:self.kurea_restore_button.pack_forget()
        if hasattr(self,'yaku_disable_button'):
            from yaku import yaku_installed
            folder=self.settings.get('gameFolder')
            if folder and yaku_installed(folder):self.yaku_disable_button.pack(side='left',padx=8)
            else:self.yaku_disable_button.pack_forget()
        if hasattr(self,'heal_launch_button'):
            from heal import heal_content, installed_heal
            folder = self.settings.get('gameFolder')
            if folder and installed_heal(folder):
                self.heal_restore_button.pack(side='left', padx=8)
                if heal_content(folder):
                    self.heal_launch_button.pack(side='left', padx=8)
                else:
                    self.heal_launch_button.pack_forget()
            else:
                self.heal_launch_button.pack_forget()
                self.heal_restore_button.pack_forget()

    def choose_profile(self):
        folder = filedialog.askdirectory(title='选择游戏目录，规则和显示设置分别保存', initialdir=self.settings['gameFolder'])
        if folder:
            try:
                self.activate_profile(folder=folder)
            except Exception as error:
                messagebox.showerror('无法切换游戏', str(error))

    def rename_profile(self):
        profile = self.settings['profiles'][self.settings['activeProfile']]
        previous = profile.get('name', '')
        name = simpledialog.askstring('重命名游戏配置', '输入新的配置名称', initialvalue=previous, parent=self.root)
        if name is None or name.strip() == previous:
            return
        if not name.strip():
            messagebox.showerror('配置名称无效', '请输入非空的名称。', parent=self.root)
            return
        profile['name'] = name.strip()
        try:
            self.save()
        except (OSError, ValueError) as error:
            profile['name'] = previous
            messagebox.showerror('无法保存配置名称', str(error), parent=self.root)
            return
        self.refresh_profiles()

    def activate_profile(self, folder=None, key=None):
        if (key or game_key(folder)) == self.settings['activeProfile']:
            return
        self.halt_output()
        self.save()
        select_profile(self.settings, folder=folder, key=key)
        self.cap.set(str(self.settings.get('cap', 20)))
        self.audio_unconfigured.set(bool(self.settings.get('audioUnconfigured', False)))
        self.audio_unique.set(bool(self.settings.get('audioUnique',False)))
        self.audio_sort=tuple(self.settings.get('audioSort') or ['time',False])
        self.rule_sort = tuple(self.settings.get('rulesSort') or ('index', False))
        self.rule_name_search.set('')
        self.duration_factor.set(str(self.settings.get('durationFactor') or 1.0))
        self.audio_search.set('')
        self.audio_filter.set('全部')
        self.engine.set_rules(self.settings['rules'])
        self.engine.set_translations({})
        self.translation_label.configure(text='未加载翻译词典')
        if self.settings.get('translationFile'):
            try:
                self.load_translation(self.settings['translationFile'])
            except Exception as error:
                self.log('翻译文件未加载：' + str(error))
        self.deleted_rules = None
        self.batch_undo = None
        self.last_game_warning = None
        self.log_history.clear()
        self.clear_audio_log()
        self.refresh_profiles()
        self.refresh_rules()
        self.refresh_logs()
        self.http.preview = None
        self.save()
        self.log('已切换游戏配置：' + self.settings['profiles'][self.settings['activeProfile']]['name'])
        self.refresh_output_status()

    def delete_profile(self, confirmed=False):
        key = self.settings['activeProfile']
        profile = self.settings['profiles'][key]
        if not confirmed and not messagebox.askyesno('删除游戏配置', '删除“' + profile.get('name', '') + '”的配置和规则？\n会先备份配置；游戏文件、插件和存档保留。'):
            return
        self.save()
        stash_profile(self.settings)
        backup = self.path.parent / '配置备份'
        backup.mkdir(exist_ok=True)
        path = backup / (time.strftime('%Y%m%d-%H%M%S') + '-' + key + '.json')
        path.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding='utf-8')
        remaining = [k for k in self.settings['profiles'] if k != key]
        if not remaining:
            blank = '__unselected__' if key != '__unselected__' else '__empty__'
            self.settings['profiles'][blank] = {'name': '未选择游戏', 'gameFolder': '', 'rules': [], 'cap': 20,
                'translationFile': '', 'ruleDefaults': dict(RULE_DEFAULTS), 'logCategories': list(LOG_CATEGORIES),
                'audioUnconfigured': False}
            remaining = [blank]
        self.activate_profile(key=remaining[0])
        del self.settings['profiles'][key]
        self.incoming_profile = None
        self.refresh_profiles()
        self.save()
        self.log('游戏配置已删除；备份：' + str(path))

    def follow_incoming_profile(self):
        if self.incoming_profile:
            self.activate_profile(key=self.incoming_profile)
        else:
            messagebox.showinfo('来讯游戏', '尚无其他已配置游戏的来讯；未知目录请用“选择游戏 / 新建配置”。')

    def add_selected_audio_rules(self, selected):
        incoming, seen = [], set()
        previews = []
        defaults = rule_defaults(self.settings, audio=True)
        for identifier in selected:
            audio = self.audio_history[identifier]
            signature = normalize_audio_name(audio['audioName'])
            if signature in seen or self.audio_configured(audio):
                continue
            seen.add(signature)
            previews.append(audio)
            incoming.append(dict({'source': 'audio', 'name': '音频 · '+audio['audioName'],
                                  'audioName': audio['audioName'], 'durationMs': 's-d' if audio.get('durationMs') else 1000,
                                  'waveformId': 'auto', 'waveformLoop': 'loop', 'enabled': True}, **defaults))
        if not incoming:
            self.log('所选声音均已配置，无需重复添加')
            return
        if len(incoming) == 1:
            return self.edit_rule(new=True, preset=incoming[0], preview_audio=previews)
        dialog = tk.Toplevel(self.root)
        dialog.title(f'批量添加 {len(incoming)} 条音频规则')
        dialog.transient(self.root)
        dialog.grab_set()
        params = RuleForm(self, dialog, incoming[0], audio_only=True, preview_audio=previews)
        footer = ttk.Frame(dialog, padding=(12, 4, 12, 12))
        footer.pack(fill='x')
        defaults_check = dialog.default_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(footer, text='将通用参数设为本游戏新规则的默认值', variable=defaults_check).pack(side='left')

        def apply():
            try:
                options = params.read()
                saved = {key: options[key] for key in RULE_DEFAULT_FIELDS
                         if options.get(key) is not None} if defaults_check.get() else None
                count = self.import_rules_data([apply_fields(rule, options) for rule in incoming], defaults=saved)
                dialog.destroy()
                self.log(f'已逐音频添加 {count} 条独立规则')
            except Exception as error:
                messagebox.showerror('音频规则未保存', str(error), parent=dialog)

        dialog.save_button = ttk.Button(footer, text='添加独立规则', command=apply)
        dialog.save_button.pack(side='right')
        return dialog

    def append_log(self, text, category='system', color=None,color_runs=None):
        if category not in LOG_CATEGORIES:
            category = 'system'
        self.log_history.append({'time': time.strftime('%H:%M:%S'), 'text': str(text), 'category': category, 'color': color,'colorRuns':color_runs or []})
        self.log_history = self.log_history[-600:]
        self.refresh_logs()

    def refresh_logs(self):
        if not hasattr(self, 'logs'):
            return
        self.logs.configure(state='normal')
        self.logs.delete('1.0', 'end')
        categories = self.settings.get('logCategories', list(LOG_CATEGORIES))
        for index, entry in enumerate(self.log_history):
            if entry['category'] not in categories:
                continue
            self.logs.insert('end', entry['time']+'  ['+LOG_CATEGORIES[entry['category']]+'] '+entry['text']+'\n',
                             ('entry_'+str(index),))
        self.logs.see('end')
        self.logs.configure(state='disabled')

    def log_context(self,event):
        index=self.logs.index(f'@{event.x},{event.y}')
        markers=[tag for tag in self.logs.tag_names(index) if tag.startswith('entry_')]
        if not markers:return
        entry=self.log_history[int(markers[0][6:])]
        menu=tk.Menu(self.root,tearoff=False)
        def copy_text():self.root.clipboard_clear();self.root.clipboard_append(entry['text'])
        menu.add_command(label='复制这一条日志',command=copy_text);menu.tk_popup(event.x_root,event.y_root)

    def log_options(self):
        dialog = tk.Toplevel(self.root)
        dialog.title('显示消息类别')
        dialog.transient(self.root)
        form = ttk.Frame(dialog, padding=18)
        form.pack(fill='both', expand=True)
        selected = set(self.settings.get('logCategories', list(LOG_CATEGORIES)))
        variables = {}
        for row, (key, label) in enumerate(LOG_CATEGORIES.items()):
            variables[key] = tk.BooleanVar(value=key in selected)
            ttk.Checkbutton(form, text=label, variable=variables[key]).grid(row=row//3, column=row%3, sticky='w', padx=12, pady=6)
        def apply():
            self.settings['logCategories'] = [key for key, value in variables.items() if value.get()]
            self.refresh_logs()
            self.refresh_audio_log()
            self.save()
            dialog.destroy()
        ttk.Button(form, text='保存', command=apply).grid(row=6, column=0, columnspan=3, pady=12)

    def audio_configured(self, audio):
        name = normalize_audio_name(audio['audioName'])
        return any(rule.get('source') == 'audio' and audio_rule_matches(rule, name)
                   for rule in self.settings['rules'])

    def delete_selected_rules(self):
        indices = sorted((int(i) for i in self.selected_rule_ids()), reverse=True)
        if not indices:
            return
        self.halt_output()
        self.deleted_rules = copy.deepcopy(self.settings['rules'])
        for index in indices:
            del self.settings['rules'][index]
        self.rules_changed()
        self.log(f'已删除 {len(indices)} 条规则；可点击“撤销删除”恢复')

    def undo_delete(self):
        if self.deleted_rules is not None:
            self.halt_output()
            self.settings['rules'], self.deleted_rules = self.deleted_rules, None
            self.rules_changed()

    def rules_changed(self):
        self.engine.set_rules(self.settings['rules'])
        self.save()
        self.refresh_rules()

    def batch_edit_rules(self):
        indices = [int(item) for item in self.selected_rule_ids()]
        if not indices:
            messagebox.showinfo('先选择规则', '请按 Ctrl / Shift 多选规则，或点击“全选”，再批量修改。')
            return
        before = copy.deepcopy(self.settings['rules'])
        profile = self.settings['activeProfile']
        selected = [before[index] for index in indices]
        dialog = tk.Toplevel(self.root)
        dialog.title(f'批量修改 {len(indices)} 条规则')
        dialog.transient(self.root)
        dialog.grab_set()
        parameters = RuleForm(self, dialog, selected[0], batch=selected)
        footer = ttk.Frame(dialog, padding=(12, 3, 12, 12))
        footer.pack(fill='x')
        ttk.Label(footer, text='只改勾选的字段。* 表示所选规则的当前值不同。').pack(anchor='w', pady=(0, 5))
        default_var = dialog.default_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(footer, text='将已勾选的通用参数设为本游戏新规则的默认值',
                        variable=default_var).pack(side='left')

        def apply():
            try:
                if self.settings['activeProfile'] != profile or self.settings['rules'] != before:
                    raise ValueError('规则已发生变化，请关闭此窗口并重新选择')
                changes = parameters.read()
                updated, count = batch_update_rules(before, indices, changes)
                saved = None
                if default_var.get():
                    saved = dict(self.settings['ruleDefaults'])
                    for key in RULE_DEFAULT_FIELDS:
                        if key in changes:
                            if changes[key] is None:
                                saved.pop(key, None)
                            else:
                                saved[key] = changes[key]
                    rule_defaults(dict(self.settings, ruleDefaults=saved))
                if count:
                    backup = self.path.parent / '规则备份'
                    backup.mkdir(exist_ok=True)
                    filename = time.strftime('%Y%m%d-%H%M%S') + '-' + str(time.time_ns()) + '.json'
                    file = backup / filename
                    file.write_text(json.dumps({'format': 'DungeonBridgeRules/v1', 'game': self.settings['profiles'][profile]['name'],
                                                'rules': before}, ensure_ascii=False, indent=2), encoding='utf-8')
                    self.commit_rules(updated, defaults=saved, warm=[updated[index] for index in indices])
                    self.batch_undo = {'profile': profile, 'before': before, 'after': copy.deepcopy(updated)}
                    self.set_rule_selection(indices)
                    self.log(f'已批量修改 {count} 条规则，备份位置：{file}')
                elif saved is not None:
                    self.commit_rules(updated, defaults=saved)
                    self.log('本游戏的新规则默认参数已保存')
                else:
                    self.log('所选规则已是这些值，无需修改')
                dialog.destroy()
            except Exception as error:
                messagebox.showerror('批量修改未保存', str(error), parent=dialog)

        dialog.save_button = ttk.Button(footer, text=f'应用到选中的 {len(indices)} 条规则', command=apply)
        dialog.save_button.pack(side='right')
        ttk.Button(footer, text='取消', command=dialog.destroy).pack(side='right', padx=6)
        return dialog

    def undo_batch_rules(self):
        saved = self.batch_undo
        if not saved:
            messagebox.showinfo('没有可撤销的修改', '当前游戏没有可撤销的批量修改。')
            return
        if saved['profile'] != self.settings['activeProfile'] or saved['after'] != self.settings['rules']:
            messagebox.showinfo('规则已发生变化', '批量修改后又编辑了规则，请使用规则备份恢复需要的内容。')
            return
        self.halt_output()
        self.settings['rules'] = copy.deepcopy(saved['before'])
        try:
            self.rules_changed()
        except Exception as error:
            self.settings['rules'] = copy.deepcopy(saved['after'])
            self.engine.set_rules(self.settings['rules'])
            self.refresh_rules()
            messagebox.showerror('撤销未保存', str(error))
            return
        self.batch_undo = None
        self.log('已撤销最近一次批量修改')

    def import_rules_dialog(self):
        path = filedialog.askopenfilename(title='批量导入规则到当前游戏', filetypes=[('JSON', '*.json')])
        if path:
            try:
                added = self.import_rules_path(path)
                self.log(f'导入规则 {added} 条；完全相同的规则已跳过')
            except Exception as error:
                messagebox.showerror('未能导入，原规则保留', str(error))

    def import_rules_path(self, path):
        path = Path(path)
        if path.stat().st_size > 8 * 1024 * 1024:
            raise ValueError('规则文件超过 8 MB')
        return self.import_rules_data(json.loads(path.read_text(encoding='utf-8-sig')))

    def import_rules_data(self, data, defaults=None):
        before = self.settings['rules']
        merged, added = import_rules(before, data)
        if added or defaults is not None:
            self.commit_rules(merged, defaults=defaults, warm=merged[-added:] if added else ())
        return added

    def commit_rules(self, rules, defaults=None, warm=()):
        before = self.settings['rules']
        previous_defaults = self.settings['ruleDefaults']
        previous_audio_waveform = self.settings.get('audioRuleWaveform')
        profile = self.settings['activeProfile']
        profiles = self.settings['profiles']
        original_profile = profiles[profile].copy()
        self.settings['rules'] = rules
        if defaults is not None:
            self.settings['ruleDefaults'] = defaults
            if defaults.get('waveformId') and any(rule.get('source') == 'audio' for rule in warm):
                self.settings['audioRuleWaveform'] = defaults['waveformId']
        try:
            self.save()
        except Exception:
            self.settings.update(rules=before, ruleDefaults=previous_defaults)
            self.settings['audioRuleWaveform'] = previous_audio_waveform
            profiles[profile] = original_profile
            raise
        self.halt_output()
        self.engine.set_rules(rules)
        self.prewarm_loudness(warm)
        self.refresh_rules()

    def export_rules_dialog(self):
        path = filedialog.asksaveasfilename(title='导出选中规则；未选中时导出全部', defaultextension='.json', filetypes=[('JSON', '*.json')])
        if path:
            indices = [int(i) for i in self.selected_rule_ids()]
            rules = [self.settings['rules'][i] for i in indices] if indices else self.settings['rules']
            data = {'format': 'DungeonBridgeRules/v1', 'game': self.settings['profiles'][self.settings['activeProfile']]['name'], 'rules': rules}
            Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
            self.log(f'已导出 {len(rules)} 条规则')

    def export_game_audio(self):
        if getattr(self,'audio_export_running',False): return
        from audio_export import export_game_audio
        from unity_audio import is_mg, unity_content
        folder=self.settings['gameFolder']
        parent = None
        if is_mg(unity_content(folder)):
            import shutil
            from kurea_audio import catalog_for, wav_export_bytes
            try:
                needed = wav_export_bytes(catalog_for(folder)[1])
                if shutil.disk_usage(folder).free < needed:
                    chosen = filedialog.askdirectory(title=f'导出约需 {needed / 1024**3:.1f} GB，请选择空间充足的目录')
                    if not chosen:
                        return
                    parent = Path(chosen) / 'DGLAB-RPG_迷宫都市音频'
            except (OSError, ValueError) as error:
                messagebox.showerror('音频导出失败', str(error))
                return
        self.audio_export_running=True
        self.export_audio_cancel=threading.Event()
        self.export_audio_button.configure(state='disabled')
        self.audio_export_status.set('正在扫描音频…')
        self.export_cancel_button.configure(state='normal')
        def worker():
            try:
                report=export_game_audio(folder,lambda p:self.notify('audio_export_progress',p),self.export_audio_cancel,parent=parent)
                self.notify('audio_export_done',report)
            except Exception as error:self.notify('audio_export_error',str(error))
        threading.Thread(target=worker,daemon=True).start()

    def finish_audio_export(self, report=None, error=None):
        self.audio_export_running=False
        self.export_audio_button.configure(state='normal')
        self.export_cancel_button.configure(state='disabled')
        if error:
            self.audio_export_status.set('音频导出失败：'+error)
            self.log('音频导出失败：'+error)
            messagebox.showerror('音频导出失败',error);return
        self.last_audio_export=report['output']
        duplicates = report.get('duplicatesSkipped', 0)
        skipped = f'，跳过重复格式 {duplicates}' if duplicates else ''
        text=('已取消；' if report['cancelled'] else '导出完成：')+f"成功 {report['exported']}，失败 {report['failed']}{skipped}；{report['output']}"
        self.audio_export_status.set(text);self.log(text)
        self.export_open_button.configure(state='normal')

    def preview_audio(self):
        audio = self.selected_audio()
        if not audio:
            return
        folder = self.settings['gameFolder']
        profile = self.settings['activeProfile']
        self.log('正在准备本地试听：' + audio['audioName'])
        def prepare():
            try:
                data, mime = read_audio(folder, audio['audioKind'], audio['audioName'], observed_duration=audio.get('durationMs'))
                self.notify('preview', (profile, data, mime, audio['audioKind'] + '/' + audio['audioName']))
            except Exception as error:
                self.notify('preview_error', str(error))
        threading.Thread(target=prepare, daemon=True).start()

    def open_audio_library(self):
        folder=self.settings['gameFolder'];profile=self.settings['activeProfile']
        from nscripter_audio import nscripter_content
        from unity_audio import is_single, unity_content
        from rgss3 import rgss3_content
        from kawagoe import kawagoe_content
        if kawagoe_content(folder):
            from kawagoe_audio import CATEGORIES, entries, preview
            export_label = '导出全部音频'
        elif rgss3_content(folder):
            from rgss3_audio import CATEGORIES, entries, preview
            export_label = '导出全部音频'
        elif nscripter_content(folder):
            from nscripter_audio import CATEGORIES, entries, preview
            export_label = '导出全部音频'
        elif is_single(unity_content(folder)):
            from single_audio import CATEGORIES, entries, preview
            export_label = '导出全部 WAV'
        else:
            from yaku_audio import CATEGORIES, entries, preview
            export_label = '导出全部 WAV'
        try:clips={str(c['id']):c for c in entries(folder)}
        except (OSError,ValueError) as error:
            messagebox.showerror('打开音频库失败',str(error));return
        window=tk.Toplevel(self.root)
        window.title(self.settings['profiles'][profile]['name']+' · 游戏音频库')
        window.transient(self.root);window.geometry('1000x615');window.minsize(670,390);window.grab_set()
        content=ttk.Frame(window,padding=12);content.pack(expand=True,fill='both')
        top=ttk.Frame(content);top.pack(fill='x',pady=(0,6))
        category=tk.StringVar(window,value='全部'); search=tk.StringVar(window); status=tk.StringVar(window)
        ttk.Combobox(top,textvariable=category,state='readonly',values=('全部',*CATEGORIES.values()),width=12).pack(side='left',padx=(0,8))
        ttk.Label(top,text='搜索名称或资源路径').pack(side='left',padx=(0,5))
        ttk.Entry(top,textvariable=search).pack(side='left',fill='x',expand=True)
        table=self.table(content,[('kind','类别',80),('name','名称',185),('time','秒',66),('path','原始资源路径',625)],15)
        table.configure(selectmode='browse')
        def refresh(*_):
            keep=table.selection()
            table.delete(*table.get_children())
            query=search.get().strip().casefold(); chosen=category.get(); count=0
            for key,clip in clips.items():
                label=CATEGORIES[clip['kind']]
                if (chosen=='全部' or chosen==label) and (query in clip['name'].casefold() or query in clip['source'].casefold()):
                    duration = f"{clip['durationMs']/1000:.2f}" if clip['durationMs'] is not None else '—'
                    table.insert('','end',iid=key,values=(label,clip['name'],duration,clip['source']));count+=1
            if keep and table.exists(keep[0]):table.selection_set(keep[0])
            status.set(f'{count} / {len(clips)} 段 · 双击试听，不触发振动')
        def listen(_event=None):
            selected=table.selection()
            if not selected:return
            clip=clips[selected[0]]
            self.log('正在准备本地试听：'+clip['name'])
            def worker():
                try:
                    data,mime=preview(folder,clip['id'])
                    self.notify('preview',(profile,data,mime,clip['name']))
                except Exception as error:self.notify('preview_error',str(error))
            threading.Thread(target=worker,daemon=True).start()
        def export():
            window.destroy();self.pages.select(self.config_page);self.export_game_audio()
        bottom=ttk.Frame(content);bottom.pack(fill='x',pady=(7,0))
        ttk.Button(bottom,text='试听所选',command=listen).pack(side='left')
        ttk.Button(bottom,text=export_label,command=export).pack(side='left',padx=6)
        ttk.Label(bottom,textvariable=status).pack(side='left',padx=6)
        table.bind('<Double-1>',listen);table.bind('<Return>',listen)
        category.trace_add('write',refresh);search.trace_add('write',refresh);refresh()
        return window,table,listen

    def finish_preview(self, value):
        profile, data, mime, title = value
        if profile == self.settings['activeProfile']:
            webbrowser.open(self.http.set_preview(data, mime, title))
            self.log('已打开本地试听播放器；点击播放即可，不触发规则')
