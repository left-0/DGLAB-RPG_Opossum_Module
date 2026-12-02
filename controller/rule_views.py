"""Two synchronized views of the active game's trigger rules."""
import re
import unicodedata
import tkinter as tk
from tkinter import ttk

from core import audio_names

RULE_COLUMNS = (('type', '类型', 64), ('name', '名称', 155), ('keywords', '匹配内容', 252),
                ('channel', '通道', 45), ('intensity', '强度', 55), ('duration', '时长 ms / s-d', 104),
                ('cooldown', '冷却 ms', 77), ('priority', '优先级', 62), ('wave', '波形', 165))
NUMERIC_COLUMNS = {'intensity', 'duration', 'cooldown', 'priority'}


class RuleViewsMixin:
    def build_rule_panel(self, parent, height):
        tree = self.table(parent, RULE_COLUMNS, height)
        self.rule_views.append(tree)
        horizontal = ttk.Scrollbar(tree.master, orient='horizontal', command=tree.xview)
        horizontal.pack(side='bottom', fill='x', before=tree)
        tree.configure(xscrollcommand=horizontal.set)
        tree.bind('<<TreeviewSelect>>', lambda event: self.set_rule_selection(tree.selection()))
        tree.bind('<Double-1>', lambda event: self.edit_rule() if tree.identify_row(event.y) else None)
        tree.bind('<Control-a>', self.select_all_rules)
        tree.bind('<Control-A>', self.select_all_rules)
        for column, _, _ in RULE_COLUMNS:
            tree.heading(column, command=lambda key=column: self.sort_rules(key))

        commands = ttk.Frame(parent)
        commands.pack(fill='x', side='bottom', before=tree.master, pady=(4, 0))
        actions = [('添加规则', lambda: self.edit_rule(new=True)), ('编辑', self.edit_rule),
                   ('批量修改', self.batch_edit_rules), ('删除选中', self.delete_rule),
                   ('全选', lambda: self.set_rule_selection(tree.get_children())),
                   ('撤销删除', self.undo_delete), ('撤销修改', self.undo_batch_rules),
                   ('导入规则', self.import_rules_dialog), ('导出规则', self.export_rules_dialog)]
        for label, command in actions:
            ttk.Button(commands, text=label, command=command, style='Compact.TButton', width=7).pack(side='left', padx=(0, 3))
        ttk.Spinbox(commands, from_=0.1, to=10, increment=0.1, textvariable=self.duration_factor,
                    width=5, command=self.save).pack(side='right')
        ttk.Label(commands, text='整体时长系数 ×').pack(side='right', padx=(4, 3))

        search = ttk.Frame(parent)
        search.pack(fill='x', side='top', before=tree.master, pady=(0, 5))
        ttk.Label(search, text='名称关键词').pack(side='left')
        entry = ttk.Entry(search, textvariable=self.rule_name_search, width=24)
        entry.pack(side='left', padx=(6, 5))
        ttk.Combobox(search, textvariable=self.rule_search_match, values=('全部词', '任一词'),
                     width=7, state='readonly').pack(side='left')
        ttk.Button(search, text='选中匹配', command=self.select_rules_by_name, style='Compact.TButton').pack(side='left', padx=5)
        ttk.Button(search, text='原始顺序', command=lambda: self.sort_rules('index'),
                   style='Compact.TButton').pack(side='right')
        ttk.Label(search, textvariable=self.rule_selection_status).pack(side='left', padx=4)
        entry.bind('<Return>', lambda event: self.select_rules_by_name())
        return tree

    def select_all_rules(self, event):
        self.set_rule_selection(event.widget.get_children())
        return 'break'

    def build_rule_page(self):
        self.rules_page = ttk.Frame(self.pages, padding=10)
        self.pages.add(self.rules_page, text='触发规则')
        ttk.Label(self.rules_page, textvariable=self.game_label).pack(anchor='w', pady=(0, 6))
        self.full_rule_table = self.build_rule_panel(self.rules_page, 16)

    def selected_rule_ids(self):
        if hasattr(self, 'full_rule_table') and self.pages.select() == str(self.rules_page):
            return self.full_rule_table.selection()
        return self.rule_table.selection()

    def set_rule_selection(self, rows, reveal=False):
        rows = tuple(str(row) for row in rows)
        for tree in self.rule_views:
            picked = tuple(row for row in rows if tree.exists(row))
            if set(tree.selection()) != set(picked):
                tree.selection_set(picked)
            if reveal and picked:
                tree.focus(picked[0])
                tree.see(picked[0])
        self.rule_selection_status.set(f'已选 {len(rows)} 条')

    def select_rules_by_name(self):
        query = unicodedata.normalize('NFKC', self.rule_name_search.get()).casefold()
        terms = [term for term in re.split(r'[\s,，、]+', query) if term]
        if not terms:
            self.rule_selection_status.set('输入关键词，多个词用空格分隔')
            return
        combine = all if self.rule_search_match.get() == '全部词' else any
        rows = []
        for index, rule in enumerate(self.settings['rules']):
            name = unicodedata.normalize('NFKC', rule['name']).casefold()
            if combine(term in name for term in terms):
                rows.append(index)
        self.set_rule_selection(rows, reveal=True)

    def sort_rules(self, key):
        current, descending = self.rule_sort
        self.rule_sort = (key, key != 'index' and key == current and not descending)
        self.apply_rule_sort()
        self.save()

    def apply_rule_sort(self):
        column, descending = self.rule_sort
        for tree in self.rule_views:
            rows = sorted(tree.get_children(), key=int)
            if column in tree['columns']:
                def value(row):
                    data = tree.set(row, column)
                    if column in NUMERIC_COLUMNS:
                        return (0, int(data)) if data.isdecimal() else (1, 0)
                    return data.casefold()
                rows.sort(key=value, reverse=descending)
            tree.set_children('', *rows)
            for key, label, _ in RULE_COLUMNS:
                arrow = (' ▼' if descending else ' ▲') if column == key else ''
                tree.heading(key, text=label + arrow)

    def refresh_rules(self):
        waves = self.waves.all()
        for tree in self.rule_views:
            tree.delete(*tree.get_children())
        for index, rule in enumerate(self.settings['rules']):
            is_audio = rule.get('source') == 'audio'
            criteria = ' | '.join(audio_names(rule)) if is_audio else ' | '.join(rule.get('keywords', [])) or '任意文字'
            label = ('音频' if is_audio else '文字') + ('' if rule.get('enabled', True) else '（停用）')
            identity = rule.get('waveformId', 'auto')
            wave = ('跟随响度' if identity == 'loudness' else '自动（按音频）' if identity == 'auto'
                    else waves.get(identity, {}).get('name', identity))
            values = (label, rule['name'], criteria, rule['channel'], rule['intensity'], rule['durationMs'],
                      rule['cooldownMs'], rule.get('priority', 0), wave)
            for tree in self.rule_views:
                tree.insert('', 'end', iid=str(index), values=values)
        self.apply_rule_sort()
        self.set_rule_selection(())
        if hasattr(self, 'audio_table'):
            self.refresh_audio_log()
