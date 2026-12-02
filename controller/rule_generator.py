"""Build grouped audio-rule JSON from files and import it into the active game."""
import json
from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from core import validate_rule
from features import rule_defaults
from rule_form import RuleForm
from rule_parameters import GENERATOR_DEFAULTS, apply_fields


class AudioRuleGenerator(ttk.Frame):
    def __init__(self, app):
        super().__init__(app.pages, padding=12)
        self.app = app
        self.files = {}
        self.file_paths = {}
        self.generated = None
        self.status = tk.StringVar(value='已加入 0 个文件。')

        game = ttk.Label(self, textvariable=app.game_label)
        game.pack(anchor='w', pady=(0, 8))
        self.drop_label = tk.Label(self, text='将音频文件拖到此页，可分多次添加',
                                   bg='#e3effc', fg='#194270', pady=10)
        self.drop_label.pack(fill='x', pady=(0, 8))
        actions = ttk.Frame(self)
        actions.pack(side='bottom', fill='x', pady=(8, 0))
        ttk.Label(self, textvariable=self.status).pack(side='bottom', anchor='w', pady=(8, 0))
        content = ttk.Panedwindow(self, orient='vertical')
        content.pack(fill='both', expand=True)
        files = ttk.LabelFrame(content, text='已添加的文件', padding=6)
        content.add(files, weight=2)
        self.table = app.table(files, [('name', '文件名（无后缀）', 460),
                                       ('folder', '上级目录', 200)], 6)
        self.table.bind('<<TreeviewSelect>>', lambda event: self.update_buttons())
        self.table.bind('<Delete>', self.remove_selected)

        output = ttk.LabelFrame(content, text='生成的 JSON', padding=6)
        content.add(output, weight=3)
        self.preview = tk.Text(output, wrap='none', height=7, state='disabled',
                               undo=False, font=('Consolas', 11), padx=8, pady=6)
        vertical = ttk.Scrollbar(output, command=self.preview.yview)
        horizontal = ttk.Scrollbar(output, orient='horizontal', command=self.preview.xview)
        self.preview.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        horizontal.pack(side='bottom', fill='x')
        vertical.pack(side='right', fill='y')
        self.preview.pack(fill='both', expand=True)

        ttk.Button(actions, text='选择文件…', command=self.choose_files).pack(side='left', padx=(0, 6))
        ttk.Button(actions, text='生成参数…', command=self.edit_defaults).pack(side='left', padx=(0, 6))
        self.remove_button = ttk.Button(actions, text='移除选中', command=self.remove_selected)
        self.clear_button = ttk.Button(actions, text='清空', command=self.clear)
        for button in (self.remove_button, self.clear_button):
            button.pack(side='left', padx=(0, 6))
        self.generate_button = ttk.Button(actions, text='生成 JSON', command=self.generate)
        self.copy_button = ttk.Button(actions, text='复制 JSON', command=self.copy_json)
        self.import_button = ttk.Button(actions, text='一键导入触发规则', command=self.import_generated)
        for button in (self.import_button, self.copy_button, self.generate_button):
            button.pack(side='right', padx=(6, 0))
        self.update_buttons()
        self.file_drop = None
        if sys.platform == 'win32':
            from file_drop import WindowsFileDrop
            self.file_drop = WindowsFileDrop(self, self.add_files)
        if not self.file_drop or not self.file_drop.handles:
            self.drop_label.configure(text='点击「选择文件…」添加音频，可分多次选择')

    def choose_files(self):
        paths = filedialog.askopenfilenames(parent=self, title='选择要生成规则的音频文件',
                                            initialdir=self.app.settings.get('gameFolder') or None,
                                            filetypes=[('所有文件', '*.*')])
        if paths:
            self.add_files(paths)

    def add_files(self, paths):
        duplicates = skipped = 0
        last = None
        for raw in paths:
            path = Path(raw)
            name, folder = path.name.rsplit('.', 1)[0], path.parent.name
            try:
                valid = folder and name and path.is_file()
            except OSError:
                valid = False
            if not valid:
                skipped += 1
                continue
            key = (folder, name)
            if key in self.files:
                duplicates += 1
                continue
            last = self.table.insert('', 'end', values=(name, folder))
            self.files[key] = last
            self.file_paths[last] = path
        if last is not None:
            self.invalidate()
            self.table.see(last)
        self.status.set(f'已加入 {len(self.files)} 个文件。'
                        + (f'重复 {duplicates} 项。' if duplicates else '')
                        + (f'跳过 {skipped} 项。' if skipped else ''))

    def update_buttons(self):
        self.remove_button.configure(state='normal' if self.table.selection() else 'disabled')
        for button in (self.generate_button, self.clear_button):
            button.configure(state='normal' if self.files else 'disabled')
        for button in (self.copy_button, self.import_button):
            button.configure(state='normal' if self.generated is not None else 'disabled')

    def set_preview(self, text):
        self.preview.configure(state='normal')
        self.preview.delete('1.0', 'end')
        self.preview.insert('1.0', text)
        self.preview.see('1.0')
        self.preview.configure(state='disabled')

    def invalidate(self):
        self.generated = None
        self.set_preview('')
        self.status.set(f'已加入 {len(self.files)} 个文件。')
        self.update_buttons()

    def remove_selected(self, event=None):
        selected = set(self.table.selection())
        if selected:
            self.table.delete(*selected)
            self.files = {key: row for key, row in self.files.items() if row not in selected}
            for row in selected:
                self.file_paths.pop(row)
            self.invalidate()
        self.table.focus_set()
        return 'break'

    def clear(self):
        self.table.delete(*self.files.values())
        self.files.clear()
        self.file_paths.clear()
        self.invalidate()

    def generator_defaults(self):
        return dict(GENERATOR_DEFAULTS, **self.app.settings.get('generatorRuleDefaults', {}))

    def edit_defaults(self):
        dialog = tk.Toplevel(self)
        dialog.title('音频规则生成参数')
        dialog.transient(self.app.root)
        dialog.grab_set()
        selected = self.table.selection()
        rows = dict.fromkeys((*selected, *self.file_paths))
        paths = [self.file_paths[row] for row in rows]
        parameters = RuleForm(self.app, dialog, self.generator_defaults(), audio_only=True, show_name=True,
                              preview_files=paths[:100])
        controls = ttk.Frame(dialog, padding=(12, 4, 12, 12))
        controls.pack(fill='x')
        ttk.Button(controls, text='带入本游戏默认', command=lambda: parameters.set_values(
            dict(GENERATOR_DEFAULTS, **rule_defaults(self.app.settings)))).pack(side='left')
        ttk.Button(controls, text='还原初始参数', command=lambda: parameters.set_values(GENERATOR_DEFAULTS)).pack(side='left', padx=6)

        def apply():
            previous = self.app.settings.get('generatorRuleDefaults')
            try:
                values = parameters.read()
                validate_rule(apply_fields({'source':'audio', 'audioName':'示例'}, values))
                self.app.settings['generatorRuleDefaults'] = values
                try:
                    self.app.save()
                except (OSError, ValueError):
                    if previous is None:
                        self.app.settings.pop('generatorRuleDefaults', None)
                    else:
                        self.app.settings['generatorRuleDefaults'] = previous
                    raise
                self.invalidate()
                self.status.set('生成参数已保存。')
                dialog.destroy()
            except (OSError, ValueError) as error:
                messagebox.showerror('参数未保存', str(error), parent=dialog)

        dialog.save_button = ttk.Button(controls, text='保存生成参数', command=apply)
        dialog.save_button.pack(side='right')
        return dialog

    def generate(self):
        groups = {}
        for folder, name in self.files:
            groups.setdefault(folder, []).append(name)
        defaults = self.generator_defaults()
        try:
            rules = [validate_rule(apply_fields({'source':'audio', 'audioKind':folder, 'audioName':names}, defaults))
                     for folder, names in groups.items()]
        except ValueError as error:
            messagebox.showerror('规则未生成', str(error), parent=self)
            return
        self.generated = {'rules': rules}
        self.set_preview(json.dumps(self.generated, ensure_ascii=False, indent=2))
        self.status.set(f'已生成 {len(groups)} 组 JSON，包含 {len(self.files)} 个文件名。')
        self.update_buttons()

    def copy_json(self):
        try:
            self.clipboard_clear()
            self.clipboard_append(self.preview.get('1.0', 'end-1c'))
            self.status.set('已复制 JSON。')
        except tk.TclError:
            self.status.set('剪贴板暂时不可用，请重试。')

    def import_generated(self):
        try:
            count = self.app.import_rules_data(self.generated)
        except Exception as error:
            messagebox.showerror('未能导入规则', str(error), parent=self)
            return
        profile = self.app.settings['profiles'][self.app.settings['activeProfile']]['name']
        if count:
            status = f'已向「{profile}」导入 {count} 条音频规则。'
            self.app.pages.select(self.app.gameplay_page)
            total = len(self.app.settings['rules'])
            self.app.set_rule_selection(range(total - count, total), reveal=True)
        else:
            status = f'「{profile}」已有相同的规则，本次新增 0 条。'
        self.status.set(status)
        self.app.log(status)
