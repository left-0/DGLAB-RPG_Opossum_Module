"""Typed commands for the active RPG Maker MV/MZ session."""
import os
from pathlib import Path
import secrets
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

SKILL_MODES = {'原效果': '', '秒杀敌人': 'kill', '施法者自杀': 'suicide'}


def rpg_root(folder):
    if not folder:
        return None
    root = Path(folder).resolve()
    for content in (root, root/'www'):
        js = content/'js'
        if (content/'data/System.json').is_file() and any((js/file).is_file() for file in ('rpg_core.js', 'rmmz_core.js')):
            return content.parent if content.name.lower() == 'www' else content
    return None


def root_key(folder):
    try:
        return os.path.normcase(str(Path(folder).resolve())) if folder else ''
    except (OSError, RuntimeError) as error:
        raise ValueError('invalid game path') from error


class RpgControl:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.game = ''
        self.sessions = {}
        self.skills = {}
        self.command = None
        self.result = ''

    def configure(self, folder, overrides):
        game = root_key(folder)
        with self.lock:
            if game != self.game:
                self.game = game
                self.sessions.clear()
                self.command = None
                self.result = ''
            self.skills = {key: mode for key, mode in (overrides or {}).items()
                           if isinstance(key, str) and key.isdecimal() and mode in ('kill', 'suicide')}

    def set_result(self, message):
        with self.lock:
            self.result = message

    def live_sessions(self):
        now = self.clock()
        self.sessions = {key: info for key, info in self.sessions.items() if now - info['seen'] <= 5}
        if self.command and self.clock() > self.command['expires']:
            self.command = None
            self.result = '物品修改未确认，请检查当前存档。'
        return self.sessions

    @staticmethod
    def catalogue(data):
        return {group: tuple((row[0], row[1][:120]) for row in (data.get(group) or [])[:10000]
                             if isinstance(row, list) and len(row) == 2 and type(row[0]) is int
                             and 0 < row[0] <= 999999 and isinstance(row[1], str))
                for group in ('skills', 'items') if isinstance(data.get(group), list)}

    def exchange(self, data):
        folder, session, party = (data.get(key, '') for key in ('gameRoot', 'session', 'party'))
        if not all(isinstance(value, str) for value in (folder, session, party)) or not session or len(session)>128 or len(party)>128 or len(folder)>1024:
            raise ValueError('invalid session')
        game = root_key(folder)
        with self.lock:
            if not game or game != self.game:
                return {'active': False}
            info = self.live_sessions().setdefault(session, {'catalogue': None})
            info.update(seen=self.clock(), party=party)
            if isinstance(data.get('catalogue'), dict):
                info['catalogue'] = self.catalogue(data['catalogue'])
            reply = {'active': True, 'needCatalogue': info['catalogue'] is None, 'skills': self.skills, 'item': None}
            command = self.command
            if command and command['session'] == session:
                ack = data.get('ack')
                if isinstance(ack, dict) and ack.get('id') == command['id']:
                    if ack.get('count') == 999:
                        self.result = f"「{command['name']}」已设为 999，可在游戏中保存。"
                    else:
                        self.result = '物品修改未完成，当前存档或物品状态已变化。'
                    self.command = None
                elif party != command['party']:
                    self.command = None
                    self.result = '游戏已切换存档，物品修改已取消。'
                else:
                    reply['item'] = {key: command[key] for key in ('id', 'itemId', 'party')}
            return reply

    def snapshot(self):
        with self.lock:
            states = list(self.live_sessions().values())
            if len(states) != 1:
                return len(states), False, None, self.result
            return 1, bool(states[0]['party']), states[0]['catalogue'], self.result

    def set_item(self, item_id):
        with self.lock:
            states = self.live_sessions()
            if len(states) != 1:
                raise ValueError('请只保留当前游戏的一个运行窗口。')
            session, info = next(iter(states.items()))
            if not info['party'] or info['catalogue'] is None:
                raise ValueError('请先进入地图或战斗，并等待读取游戏数据。')
            name = dict(info['catalogue'].get('items', ())).get(item_id)
            if name is None:
                raise ValueError('当前游戏没有这个物品。')
            if self.command:
                raise ValueError('请等待上一条物品修改完成。')
            self.command = dict(id=secrets.token_hex(12), itemId=item_id, session=session,
                                party=info['party'], expires=self.clock()+8, name=name)
            self.result = f'正在设置「{name}」的数量…'


class RpgToolsMixin:
    def build_rpg_page(self):
        page = self.rpg_page = ttk.Frame(self.pages, padding=10)
        self.pages.add(page, text='RPG Maker 游戏工具')
        ttk.Label(page, textvariable=self.game_label).pack(anchor='w')
        self.rpg_status = tk.StringVar()
        self.rpg_result = tk.StringVar()
        ttk.Label(page, textvariable=self.rpg_status, foreground='#185a90', wraplength=970).pack(anchor='w', pady=(5, 0))
        ttk.Label(page, textvariable=self.rpg_result, foreground='#185a90').pack(anchor='w', pady=(4, 8))
        split = ttk.Panedwindow(page, orient='horizontal')
        split.pack(fill='both', expand=True)
        self.rpg_tables, self.rpg_queries = {}, {}
        for group, label in (('skills', '技能'), ('items', '物品')):
            panel = ttk.LabelFrame(split, text=label, padding=8)
            split.add(panel, weight=1)
            search = ttk.Frame(panel)
            search.pack(fill='x', pady=(0, 5))
            ttk.Label(search, text='名称 / ID').pack(side='left')
            query = tk.StringVar()
            self.rpg_queries[group] = query
            ttk.Entry(search, textvariable=query).pack(side='left', fill='x', expand=True, padx=7)
            columns = [('id', 'ID', 52), ('name', '名称', 230)]
            if group == 'skills':
                columns.append(('mode', '本游戏效果', 115))
            table = self.rpg_tables[group] = self.table(panel, columns, 14)
            table.configure(selectmode='browse')
            query.trace_add('write', lambda *args: self.refresh_rpg_page(force=True))
            actions = ttk.Frame(panel)
            actions.pack(fill='x', side='bottom', before=table.master, pady=(6, 0))
            if group == 'skills':
                for title, mode in SKILL_MODES.items():
                    ttk.Button(actions, text=title, command=lambda m=mode: self.set_rpg_skill(m)).pack(side='left', padx=(0, 5))
            else:
                ttk.Button(actions, text='将所选物品设为 999', command=self.set_rpg_item).pack(side='left')
                ttk.Label(actions, text='需要时在游戏中保存。').pack(side='left', padx=8)
        self.rpg_rendered = None

    def configure_rpg_profile(self):
        if not hasattr(self, 'rpg_page'):
            return
        self.rpg_game_root = rpg_root(self.settings.get('gameFolder'))
        self.rpg_tools.configure(self.rpg_game_root, self.settings.get('rpgSkillOverrides'))
        self.refresh_rpg_page(force=True)

    def refresh_rpg_page(self, force=False):
        count, party, catalogue, result = self.rpg_tools.snapshot()
        if not self.rpg_game_root:
            status = '当前配置不是可识别的 RPG Maker MV / MZ 游戏。'
        elif count > 1:
            status = '检测到同一游戏的多个运行窗口，请只保留一个。'
        elif not catalogue:
            status = '等待游戏数据。请安装或更新游戏插件，启动游戏并加载存档。'
        else:
            status = '已读取游戏数据。技能设置按当前游戏保存，战斗中生效。'
            if not party:
                status += '进入地图或战斗后可修改物品。'
        self.rpg_status.set(status)
        self.rpg_result.set(result)
        if not force and catalogue is self.rpg_rendered:
            return
        self.rpg_rendered = catalogue
        label_map = {mode: label for label, mode in SKILL_MODES.items()}
        overrides = self.settings.get('rpgSkillOverrides') or {}
        for group, table in self.rpg_tables.items():
            old_selection = table.selection()
            table.delete(*table.get_children())
            query = self.rpg_queries[group].get().strip().casefold()
            for identity, name in (catalogue or {}).get(group, ()):
                if query and query not in name.casefold() and query != str(identity):
                    continue
                values = (identity, name)
                if group == 'skills':
                    values += (label_map.get(overrides.get(str(identity), ''), '原效果'),)
                table.insert('', 'end', iid=str(identity), values=values)
            table.selection_set([row for row in old_selection if table.exists(row)])

    def set_rpg_skill(self, mode):
        selection = self.rpg_tables['skills'].selection()
        if not selection:
            self.rpg_result.set('请先选择一项技能。')
            return
        skill = selection[0]
        before = self.settings.get('rpgSkillOverrides')
        updated = dict(before or {})
        if mode:
            updated[skill] = mode
        else:
            updated.pop(skill, None)
        try:
            self.settings['rpgSkillOverrides'] = updated
            self.save()
        except (ValueError, OSError) as error:
            self.settings['rpgSkillOverrides'] = before
            messagebox.showerror('技能设置未保存', str(error), parent=self.root)
            return
        self.configure_rpg_profile()
        self.rpg_tools.set_result('技能效果已保存，游戏将在下一次连接同步时应用。')
        self.refresh_rpg_page()

    def set_rpg_item(self):
        selection = self.rpg_tables['items'].selection()
        if not selection:
            self.rpg_result.set('请先选择一件物品。')
            return
        try:
            self.rpg_tools.set_item(int(selection[0]))
            self.refresh_rpg_page()
        except ValueError as error:
            messagebox.showerror('物品未修改', str(error), parent=self.root)
