import json
import os
import queue
import secrets
import sys
import threading
import time
import tempfile
from collections import OrderedDict
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from core import RuleEngine, audio_rule_matches, install_plugin, normalize_audio_name, validate_rule, audio_names
from server import start_server
from transport import V4Transport
from features import OutputScheduler, RULE_DEFAULT_FIELDS, event_profile, game_key, stash_profile, rule_defaults, audio_rows
from management import ManagementMixin
from rpg_tools import RpgControl, RpgToolsMixin
from loudness import LoudnessCache, gate_loudness_frames
from connections import ConnectionMixin
from ui import UiMixin, MODES
from wave_ui import WaveMixin
from waveforms import LOUDNESS_WAVE
from rule_form import RuleForm
from rule_parameters import apply_fields
from henten import henten_content, electron_content, install_henten, restore_henten
from heal import heal_content, cocos_content, install_heal, restore_heal, start_heal
from kurea import kurea_content, install_kurea, restore_kurea
from yaku import il2cpp_content, install_yaku, disable_yaku
from unity_audio import install_unity, restore_unity, unity_content
from nscripter_audio import nscripter_content
from nscripter_live import install_nscripter, restore_nscripter
from rgss3 import install_rgss3, restore_rgss3, rgss3_content
from kawagoe import kawagoe_content, install_kawagoe, restore_kawagoe
from output_overlay import OutputOverlay
from game_sessions import GameSessions

BASE = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent.parent
RESOURCES = Path(getattr(sys, '_MEIPASS', BASE))
DEFAULT_GAME = ''


def configure_dpi():
    if sys.platform == 'win32':
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()


class App(UiMixin, ConnectionMixin, ManagementMixin, WaveMixin, RpgToolsMixin):
    def __init__(self, root, settings_path=None, startup=True):
        self.root = root
        self.path = Path(settings_path) if settings_path else BASE / 'settings.json'
        self.settings = {'port': 17321, 'token': secrets.token_hex(24), 'server': 'wss://trex.dungeon-lab.cn/v4',
                         'cap': 20, 'gameFolder': DEFAULT_GAME, 'translationFile': '',
                         'rules': [], 'autoConnect': False}
        if self.path.exists():
            loaded = json.loads(self.path.read_text(encoding='utf-8-sig'))
            if not isinstance(loaded, dict):
                raise ValueError('settings.json 格式错误')
            self.settings.update(loaded)
        if not isinstance(self.settings['token'], str) or len(self.settings['token']) < 32:
            raise ValueError('本机连接口令格式错误')
        if type(self.settings['port']) is not int or not 1024 <= self.settings['port'] <= 65535:
            raise ValueError('端口必须在 1024～65535 之间')
        for config in [self.settings, *self.settings.get('profiles', {}).values()]:
            for key in ('logColors', 'followGameColor', 'showColorCodes'):
                config.pop(key, None)
            for rule in config.get('rules', []):
                if rule.pop('textColor', None) and not rule.get('keywords') and rule.get('source','dialogue') == 'dialogue':
                    rule['enabled'] = False
        self.init_management()
        self.ns_audio = None
        self.rgss_audio = None
        self.kawagoe_audio = None
        self.rpg_tools = RpgControl()
        self.engine = RuleEngine(self.settings['rules'])
        self.events = queue.Queue(maxsize=256)
        self.transport = V4Transport(self.notify)
        self.devices = []
        self.audio_history = OrderedDict()
        self.audio_sequence = 0
        self.target = None
        self.pair_url = ''
        self.startup = startup
        self.lan_relay = None
        self.connection_epoch = 0
        self.connecting = False
        self.want_connection = True
        self.next_connect_at = time.monotonic()+0.8
        self.show_pair_on_ready = False
        self.direct_search_started = None
        self.direct_search_paused = False
        self.settings.setdefault('lanKey', secrets.token_hex(24))
        self.armed = tk.BooleanVar(value=True)
        self.cap = tk.StringVar(value=str(self.settings['cap']))
        self.scheduler = OutputScheduler(self.play_rule, on_resume=self.audio_resumed)
        self.game_sessions = GameSessions()
        self.loudness = LoudnessCache()
        self.loudness_pending = {}
        self.status = tk.StringVar(value='设备输出已启用 · 等待负鼠连接')
        self.server_url = tk.StringVar(value=self.settings['server'])
        self.link_status = tk.StringVar(value='尚未连接')
        self.game_label = tk.StringVar()
        self.duration_factor=tk.StringVar(value=str(self.settings.get('durationFactor',1.0)))
        self.mode_var = tk.StringVar(value=next((k for k, v in MODES.items() if v == self.settings.get('connectionMode', 'relay')), '公网中继'))
        self.auto_connect = tk.BooleanVar(value=self.settings.get('autoConnect', False))
        from lan import local_addresses
        addresses = local_addresses()
        self.lan_address = tk.StringVar(value=self.settings.get('lanAddress') or (addresses[0] if addresses else ''))
        self.lan_port = tk.StringVar(value=str(self.settings.get('lanPort', 17322)))
        self.ble_address = tk.StringVar(value=self.settings.get('bleAddress', ''))
        self.init_waves(RESOURCES)
        self.output_overlay = OutputOverlay(self)
        self.build_ui()
        if self.settings['translationFile']:
            try:
                self.load_translation(self.settings['translationFile'])
            except Exception as error:
                self.log('翻译文件未加载：' + str(error))
        self.http = start_server(self.settings['port'], self.settings['token'], self.events, self.rpg_tools)
        self.save()
        self.log(f'游戏事件监听已启动：127.0.0.1:{self.settings["port"]}；设备连接后自动响应规则')
        self.root.protocol('WM_DELETE_WINDOW', self.close)
        self.root.after(50, self.pump)
        self.register_wave_hotkeys()

    def save(self):
        self.settings['server'] = self.server_url.get().strip()
        self.settings['connectionMode'] = MODES[self.mode_var.get()]
        self.settings['autoConnect'] = self.auto_connect.get()
        self.settings['lanAddress'] = self.lan_address.get().strip()
        try:
            self.settings['lanPort'] = int(self.lan_port.get())
        except ValueError:
            raise ValueError('局域网端口应为整数')
        self.settings['bleAddress'] = self.ble_address.get().split(' · ')[0].strip()
        value = int(self.cap.get())
        if not 0 <= value <= 200:
            raise ValueError('强度上限必须在 0～200 之间')
        self.settings['cap'] = value
        self.settings['audioUnconfigured'] = self.audio_unconfigured.get()
        self.settings['audioUnique'] = self.audio_unique.get()
        self.settings['audioSort'] = list(self.audio_sort)
        self.settings['rulesSort'] = list(self.rule_sort)
        factor=float(self.duration_factor.get())
        if not 0.1<=factor<=10:raise ValueError('整体时长系数应在 0.1～10 之间')
        self.settings['durationFactor']=factor
        offset = int(self.intensity_offset.get())
        if not -200 <= offset <= 200:
            raise ValueError('额外强度应在 -200～200 之间')
        self.settings['intensityOffset'] = offset
        self.settings.pop('intensityFactor', None)
        stash_profile(self.settings)
        temp = self.path.with_suffix('.json.tmp')
        temp.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(self.path)

    def notify(self, kind, value):
        try:
            self.events.put_nowait((kind, value))
        except queue.Full:
            pass

    def adjust_intensity_offset(self, action):
        current = int(self.intensity_offset.get())
        value = 0 if action == 'reset' else current + (1 if action == 'increase' else -1 if action == 'decrease' else 0)
        self.intensity_offset.set(str(min(200, max(-200, value))))
        self.save()
        now = self.scheduler.clock()
        for entry in list(self.scheduler.active.values()):
            if entry['end'] > now:
                self.scheduler._chunk(entry, now)

    def play_rule(self, rule):
        cap = int(self.cap.get())
        offset = int(self.intensity_offset.get())
        if not -200 <= offset <= 200:
            raise ValueError('额外强度应在 -200～200 之间')
        rule = dict(rule, intensity=min(200, max(0, rule['intensity']+offset)))
        minimum = rule.get('loudnessMinStrength', 0)
        if minimum and rule.get('waveformId') == LOUDNESS_WAVE:
            intensity = min(rule['intensity'], max(0, min(200, cap)))
            rule = dict(rule, _waveFrames=gate_loudness_frames(rule['_waveFrames'], intensity, minimum))
        if not rule.get('_displayOnly'):
            try:
                self.transport.play(self.target, rule, cap)
            except Exception:
                self.output_overlay.signal.stop()
                raise
        elif not self.output_overlay.enabled.get():
            return
        self.output_overlay.signal.submit(rule, cap)

    def audio_resumed(self, rule, position_ms):
        self.log('接续音频：'+rule['name']+' / '+rule['channel']+' 通道 / 当前进度 '+f'{position_ms/1000:.2f}s', 'hit')

    def finish_game_session(self, session, reason):
        for key, entry in tuple(self.loudness_pending.items()):
            if entry['result']['session'] == session:
                self.loudness_pending.pop(key, None)
        channels = self.scheduler.cancel_session(session)
        self.output_overlay.signal.stop(channels)
        if channels:
            try:
                self.transport.stop_channels(self.target, channels)
            except Exception as error:
                self.log('游戏结束停止指令未送达：'+str(error))
        self.log(reason+'；已清除旧会话的输出与待接续音频', 'system')
        self.scheduler.resume_channels(channels)

    def handle_lifecycle(self, event):
        if event.get('action') != 'heartbeat':
            return
        identities = event.get('activePlaybackIds')
        if not isinstance(identities, list) or len(identities) > 2048 or not all(isinstance(value, str) for value in identities):
            return
        session, live = event['session'], set(identities)
        ended = {key[2] for key in self.scheduler.ongoing_audio if key[1] == session and key[2] not in live}
        for entry in self.loudness_pending.values():
            audio = entry['result']
            if audio['session'] == session and audio.get('playbackId') and audio['playbackId'] not in live:
                ended.add(audio['playbackId'])
        channels = set()
        for identity in ended:
            self.engine.audio_ended[(session, identity)] = True
            channels.update(self.scheduler.cancel_audio(session, identity))
        for key, entry in tuple(self.loudness_pending.items()):
            if entry['result']['session'] == session and entry['result'].get('playbackId') in ended:
                self.loudness_pending.pop(key, None)
        if channels:
            channels = sorted(channels)
            self.output_overlay.signal.stop(channels)
            self.transport.stop_channels(self.target, channels)
            self.scheduler.resume_channels(channels)
            self.log('游戏播放状态已同步；已停止不再播放的音频输出', 'system')

    def log(self, text, category='system', color=None):
        self.append_log(text, category, color)

    def edit_rule(self, new=False, preset=None, preview_audio=()):
        selected = self.selected_rule_ids()
        if not new and not selected:
            return
        index = None if new else int(selected[0])
        if index is None:
            rule = {'name': '新规则', 'keywords': ['发情'], 'durationMs': 1000, 'enabled': True,
                    **(preset or {}), **rule_defaults(self.settings, audio=(preset or {}).get('source') == 'audio')}
        else:
            rule = dict(self.settings['rules'][index], **(preset or {}))
        if rule.get('source') != 'audio' and rule.get('waveformId') == LOUDNESS_WAVE:
            rule.pop('waveformLoop', None)
        dialog = tk.Toplevel(self.root)
        dialog.title('编辑触发规则')
        dialog.transient(self.root)
        dialog.grab_set()
        parameters = RuleForm(self, dialog, rule, new=new, preview_audio=preview_audio)
        dialog.open_curve_editor = parameters.open_curve_editor
        defaults = dialog.default_var = tk.BooleanVar(value=False)
        footer = ttk.Frame(dialog, padding=(14, 3, 14, 12))
        footer.pack(fill='x')
        ttk.Checkbutton(footer, text='将通道、强度、冷却、优先级及波形设为本游戏新规则的默认值',
                        variable=defaults).pack(side='left')

        def apply():
            try:
                updated = validate_rule(apply_fields(rule, parameters.read()))
                rules = list(self.settings['rules'])
                if index is None:
                    rules.append(updated)
                else:
                    rules[index] = updated
                saved = {key: updated[key] for key in RULE_DEFAULT_FIELDS if key in updated} if defaults.get() else None
                self.commit_rules(rules, defaults=saved, warm=[updated])
                dialog.destroy()
            except Exception as error:
                messagebox.showerror('规则未保存', str(error), parent=dialog)

        dialog.save_button = ttk.Button(footer, text='保存规则', command=apply)
        dialog.save_button.pack(side='right')
        return dialog

    def refresh_audio_log(self):
        for column,label in [('time','时间'),('kind','类别'),('name','音频名称'),('duration','时长 ms'),('count','次数')]:
            self.audio_table.heading(column,text=label+(' ▼' if self.audio_sort[1] else ' ▲') if column==self.audio_sort[0] else label)
        selected = self.audio_table.selection()
        self.audio_table.delete(*self.audio_table.get_children())
        kind, search = self.audio_filter.get(), self.audio_search.get().casefold()
        for identifier,item in audio_rows(self.audio_history,self.audio_unique.get(),self.audio_sort):
            if item['audioKind'] not in self.settings.get('logCategories',['se','bgm','bgs','me','voice','other']):continue
            if kind!='全部' and kind!=item['audioKind']:continue
            if self.audio_unconfigured.get() and self.audio_configured(item):continue
            if search not in item['audioName'].casefold():continue
            self.audio_table.insert('', 'end', iid=identifier,values=(item['time'],item['audioKind'],item['audioName'],
                round(item['durationMs']) if item.get('durationMs') else '未知',item['count']))
        keep=[identity for identity in selected if self.audio_table.exists(identity)]
        if keep:self.audio_table.selection_set(keep)
        elif self.audio_table.get_children() and self.audio_sort==('time',False):self.audio_table.see(self.audio_table.get_children()[-1])

    def sort_audio(self,column):
        self.audio_sort=(column,not self.audio_sort[1] if self.audio_sort[0]==column else False)
        self.refresh_audio_log();self.save()

    def save_audio_display(self):
        self.refresh_audio_log();self.save()

    def record_audio(self, result):
        self.audio_sequence += 1
        self.audio_history[str(self.audio_sequence)] = dict(result, time=time.strftime('%H:%M:%S'))
        if len(self.audio_history) > 1000:
            self.audio_history.popitem(last=False)
        self.refresh_audio_log()

    def selected_audio(self):
        selected = self.audio_table.selection()
        if not selected or selected[0] not in self.audio_history:
            messagebox.showinfo('先选择声音', '请在音频播放日志中选中一行。')
            return None
        return self.audio_history[selected[0]]

    def add_audio_rule(self):
        selected = self.audio_table.selection()
        if len(selected) > 1:
            return self.add_selected_audio_rules(selected)
        audio = self.selected_audio()
        if audio:
            return self.edit_rule(new=True, preset={'source': 'audio', 'name': '音频 · ' + audio['audioName'],
                                  'audioName': audio['audioName'],
                                  'durationMs': 's-d' if audio.get('durationMs') else 1000,'waveformLoop':'loop','waveformId': LOUDNESS_WAVE}, preview_audio=[audio])

    def clear_audio_log(self):
        self.audio_history.clear()
        self.refresh_audio_log()

    def delete_rule(self):
        self.delete_selected_rules()

    def install(self):
        folder = filedialog.askdirectory(title='选择游戏根目录（包含游戏 EXE）', initialdir=self.settings['gameFolder'])
        if not folder:
            return
        try:
            if kawagoe_content(folder):
                runtime = RESOURCES/'plugin/KawagoeAudio/runtime' if getattr(sys,'frozen',False) else BASE/'vendor/kawagoe-runtime'
                backup = install_kawagoe(folder, runtime)
                self.activate_profile(folder=folder)
                self.refresh_profiles()
                messagebox.showinfo('安装完成', 'Kawagoe Lua 音频适配已安装。请使用原游戏 EXE 启动。\n备份位于 '+str(backup))
                return
            if rgss3_content(folder):
                backup = install_rgss3(folder, RESOURCES/'plugin/Rgss3Audio.rb')
                self.activate_profile(folder=folder)
                self.refresh_profiles()
                self.log('RPG Maker VX Ace 音频适配已安装。')
                messagebox.showinfo('安装完成', '请用原来的游戏 EXE 启动。\n原文件备份：\n'+str(backup))
                return
            if nscripter_content(folder):
                self.activate_profile(folder=folder)
                backup = install_nscripter(folder, RESOURCES/'plugin/NscripterAudio.lua')
                self.refresh_profiles()
                self.log('《莉莉传说》实时音频适配已安装。')
                messagebox.showinfo('已安装 NScripter 音频适配', '请重新打开原来的游戏 EXE。\n脚本备份：\n'+str(backup))
                return
            if heal_content(folder) or cocos_content(folder):
                runtime = RESOURCES/'plugin/HealAudio/runtime' if getattr(sys,'frozen',False) else BASE/'vendor/cocos-runtime'
                launcher = install_heal(folder, runtime, self.settings['port'], self.settings['token'])
                self.activate_profile(folder=folder)
                self.refresh_profiles()
                self.log('Pixel Game Maker MV 实时音频适配已安装。')
                messagebox.showinfo('安装完成', '请用原来的 Game.exe 启动游戏。\n'+str(launcher))
                return
            if il2cpp_content(folder):
                runtime=RESOURCES/'plugin/YakuAudio/runtime' if getattr(sys,'frozen',False) else BASE/'vendor/yaku-runtime'
                install_yaku(folder, runtime, RESOURCES/'plugin/YakuAudio/audio-index.json',
                             self.settings['port'], self.settings['token'])
                self.activate_profile(folder=folder)
                self.refresh_profiles()
                self.log('Unity IL2CPP 实时音频适配已安装。')
                messagebox.showinfo('安装完成', '请用原来的游戏 EXE 启动。首次启动需要联网生成 Unity 接口。')
                return
            if kurea_content(folder):
                runtime=RESOURCES/'plugin/KureaAudio/runtime' if getattr(sys,'frozen',False) else BASE/'vendor/kurea-runtime'
                backup=install_kurea(folder,runtime,self.settings['port'],self.settings['token'])
                self.activate_profile(folder=folder)
                self.refresh_profiles()
                self.log('《Kurea Struggle》音频适配已安装；原程序集：'+str(backup))
                messagebox.showinfo('安装完成','现在可启动《Kurea Struggle》。')
                return
            if henten_content(folder) or electron_content(folder):
                backup = install_henten(folder, RESOURCES/'plugin/HentenAudio', self.settings['port'], self.settings['token'])
                self.activate_profile(folder=folder)
                self.refresh_profiles()
                self.log('Electron 音频适配已安装；原游戏归档：'+str(backup))
                messagebox.showinfo('安装完成','现在用原来的游戏 EXE 启动。')
                return
            if unity_content(folder):
                runtime = RESOURCES/'plugin/UnityAudio/runtime' if getattr(sys,'frozen',False) else BASE/'vendor/unity-runtime'
                backup = install_unity(folder, runtime, self.settings['port'], self.settings['token'])
                self.activate_profile(folder=folder)
                self.refresh_profiles()
                self.log('Unity 音频适配已安装。原程序集备份于 '+str(backup))
                messagebox.showinfo('安装完成', '现在用原来的游戏 EXE 启动。')
                return
            self.activate_profile(folder=folder)
            self.save()
            backup = install_plugin(folder, RESOURCES / 'plugin' / 'DungeonTextBridge.js',
                                    self.settings['port'], self.settings['token'])
            self.settings['gameFolder'] = folder
            self.save()
            self.log('插件已安装；备份：' + str(backup))
            messagebox.showinfo('安装完成', '请完全关闭并重新启动游戏。\n原文件备份在：\n' + str(backup))
        except Exception as error:
            messagebox.showerror('未能安装', str(error))

    def start_heal_game(self):
        try:
            start_heal(self.settings['gameFolder'])
        except (OSError, ValueError) as error:
            messagebox.showerror('无法启动游戏', str(error))

    def restore_nscripter_game(self):
        try:
            restore_nscripter(self.settings['gameFolder'])
            self.halt_output()
            self.refresh_profiles()
            self.log('已还原《莉莉传说》的原始脚本')
        except (ValueError, OSError) as error:
            messagebox.showerror('NScripter 还原失败', str(error), parent=self.root)

    def restore_kawagoe_game(self):
        try:
            restore_kawagoe(self.settings['gameFolder'])
            self.halt_output()
            self.refresh_profiles()
        except (OSError, ValueError) as error:
            messagebox.showerror('还原失败', str(error), parent=self.root)

    def restore_rgss3_game(self):
        try:
            restore_rgss3(self.settings['gameFolder'])
            self.halt_output()
            self.refresh_profiles()
            self.log('已停用 VX Ace 音频适配。')
        except (ValueError, OSError) as error:
            messagebox.showerror('VX Ace 还原失败', str(error), parent=self.root)

    def restore_heal_game(self):
        try:
            restore_heal(self.settings['gameFolder'])
            self.refresh_profiles()
            self.log('Pixel Game Maker MV 音频适配已停用。')
        except (OSError, ValueError, RuntimeError) as error:
            messagebox.showerror('无法停用游戏适配', str(error))

    def restore_henten_game(self):
        try:
            archive = restore_henten(self.settings['gameFolder'])
            self.refresh_profiles()
            self.log('Electron 游戏已还原：'+str(archive))
            messagebox.showinfo('已还原','已恢复原游戏启动方式。')
        except Exception as error:
            messagebox.showerror('未能还原',str(error))

    def restore_kurea_game(self):
        try:
            folder = self.settings['gameFolder']
            archive = restore_kurea(folder) if kurea_content(folder) else restore_unity(folder)
            self.refresh_profiles()
            self.log('Unity 游戏已还原：'+str(archive))
            messagebox.showinfo('已还原','已恢复原版游戏程序集。')
        except Exception as error:
            messagebox.showerror('未能还原',str(error))

    def disable_yaku_game(self):
        try:
            disable_yaku(self.settings['gameFolder'])
            self.refresh_profiles()
            self.log('《Yakuzarogue v1.1.3》实时音频适配已停用。')
        except Exception as error:
            messagebox.showerror('未能停用',str(error))

    def load_translation(self, path):
        data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
        self.engine.set_translations(data)
        self.settings['translationFile'] = str(path)
        self.translation_label.configure(text=f'已加载 {len(data)} 条译文')

    def choose_translation(self):
        path = filedialog.askopenfilename(title='选择原文到译文的 JSON', filetypes=[('JSON', '*.json')])
        if path:
            try:
                self.halt_output()
                self.load_translation(path)
                self.save()
            except Exception as error:
                messagebox.showerror('未能加载翻译', str(error))

    def clear_translation(self):
        self.halt_output()
        self.engine.set_translations({})
        self.settings['translationFile'] = ''
        self.translation_label.configure(text='未加载翻译词典')
        self.save()

    def show_qr(self):
        if not self.pair_url:
            messagebox.showinfo('尚未配对', '请先点击“连接 / 二维码”。')
            return
        import qrcode
        from PIL import ImageTk
        if getattr(self, 'qr_dialog', None) and self.qr_dialog.winfo_exists():
            self.qr_dialog.destroy()
        dialog = tk.Toplevel(self.root)
        self.qr_dialog = dialog
        dialog.title('使用 DG-LAB 4 扫描')
        # Keep integral module sizes and the quiet border for reliable scanning.
        qr = qrcode.QRCode(box_size=5, border=4)
        qr.add_data(self.pair_url)
        qr.make(fit=True)
        image = qr.make_image().get_image()
        dialog.qr_image = ImageTk.PhotoImage(image)
        ttk.Label(dialog, image=dialog.qr_image).pack(padx=16, pady=16)
        ttk.Label(dialog, text='在 DG-LAB 4 的 Socket 控制中扫描，并暴露已连接的负鼠。').pack(padx=16)
        ttk.Label(dialog, text='本次 APP 地址（包含 tid；重连后会变化）').pack(pady=(10, 4))
        socket_entry = ttk.Entry(dialog, width=70)
        socket_entry.insert(0, self.transport.app_socket_url)
        socket_entry.configure(state='readonly')
        socket_entry.pack(padx=16)
        def copy_link():
            self.root.clipboard_clear()
            self.root.clipboard_append(self.pair_url)
        buttons = ttk.Frame(dialog)
        buttons.pack(pady=16)
        ttk.Button(buttons, text='复制二维码链接', command=copy_link).pack(side='left')
        def copy_socket():
            self.root.clipboard_clear()
            self.root.clipboard_append(self.transport.app_socket_url)
        ttk.Button(buttons, text='复制 APP 连接地址', command=copy_socket).pack(side='left', padx=8)
        ttk.Label(dialog, text='中继地址供 PC 使用；手机手动连接请复制上方包含 tid 的完整地址。\n请保持本窗口连接，使用当前二维码；设备连接后按主窗口的输出开关响应游戏。').pack(padx=16, pady=(0, 12))

    def prewarm_loudness(self, rules):
        following = [rule for rule in rules if rule.get('enabled', True) and rule.get('waveformId') == LOUDNESS_WAVE]
        if not following:
            return
        seen = set()
        for result in reversed(self.audio_history.values()):
            name = normalize_audio_name(result['audioName'])
            key = result['audioKind'], name
            if key in seen:
                continue
            seen.add(key)
            if any(audio_rule_matches(rule, name) for rule in following):
                try:
                    self.loudness.request(self.settings['gameFolder'], result)
                except ValueError:
                    break

    def request_loudness(self, rule, result, used):
        channels = ('A', 'B') if rule['channel'] == 'AB' else (rule['channel'],)
        now = time.monotonic()
        future = None
        for channel in channels:
            if channel in used:
                continue
            used.add(channel)
            if future is None:
                future = self.loudness.request(self.settings['gameFolder'], result)
            key = (channel, result['session'], result.get('playbackId') or now)
            self.loudness_pending[key] = dict(rule=dict(rule, channel=channel), result=result,
                                                  future=future, since=now, target=self.target,
                                                  display_only=not self.target_ready())
        self.poll_loudness()

    def poll_loudness(self):
        now = time.monotonic()
        for key, entry in tuple(self.loudness_pending.items()):
            elapsed = round((now-entry['since'])*1000)
            observed = entry['result'].get('durationMs')
            if (not self.armed.get() or entry['target'] != self.target or
                    (not self.target_ready() and not (entry['display_only'] and self.output_overlay.enabled.get())) or elapsed > 45000 or
                    (observed and not entry['result'].get('loop') and elapsed >= observed)):
                self.loudness_pending.pop(key, None)
                continue
            if not entry['future'].done():
                continue
            self.loudness_pending.pop(key, None)
            try:
                ready = self.prepare_rule(entry['rule'], entry['result'], loudness=entry['future'].result())
                ready['_displayOnly'] = entry['display_only']
                if ready.get('_continuous') or ready['durationMs'] > elapsed:
                    if not ready.get('_continuous'):
                        ready['durationMs'] -= elapsed
                    ready['_waveStartMs'] += elapsed
                    self.dispatch_rule(ready, set())
            except Exception as error:
                self.log('响度规则未输出：'+str(error), 'system')

    def handle_event(self, event):
        incoming = event_profile(self.settings, event)
        if incoming is not None and incoming != self.settings['activeProfile']:
            self.incoming_profile = incoming
            warning = (self.settings['activeProfile'], event.get('gameRoot'))
            if warning != getattr(self, 'last_game_warning', None):
                self.last_game_warning = warning
                self.log('来讯游戏与当前配置目录不同。当前：' + self.settings['gameFolder'] +
                         '；来讯：' + str(event.get('gameRoot')) + '（' + str(event.get('game', '')) +
                         '）。可点击“切换到来讯游戏”；若目录不正确，请重新安装插件并重启游戏。', 'system')
            return
        allowed, ended = self.game_sessions.observe(event)
        for session, reason in ended:
            self.finish_game_session(session, reason)
        if not allowed:
            return
        if event.get('source') == 'lifecycle':
            self.handle_lifecycle(event)
            return
        result = self.engine.process(event)
        if result is None:
            return
        result['_outputOrder'] = self.scheduler.reserve_order()
        if result['source'] == 'audio':
            playback=(result['session'],result.get('playbackId'))
            if result.get('audioAction')=='stop':
                for key, waiting in tuple(self.loudness_pending.items()):
                    audio = waiting['result']
                    if (audio['session'], audio['playbackId']) == playback:
                        self.loudness_pending.pop(key)
                channels=self.scheduler.cancel_audio(*playback)
                self.output_overlay.signal.stop(channels)
                if channels:
                    try:self.transport.stop_channels(self.target,channels)
                    except Exception as error:self.log('音频停止指令未送达：'+str(error))
                self.log('音频停止：'+result['text']+('；已释放 '+ '/'.join(channels)+' 通道' if channels else ''),result['category'])
                self.scheduler.resume_channels(channels)
                return
            self.record_audio(result)
            result['_receivedAt'] = time.monotonic()
            index=result.get('loopIndex',0)
            self.log((f'音频循环第 {index+1} 轮：' if index else '音频开始播放：')+result['text'], result['category'])
        else:
            self.append_log(result['text'],result['category'],result['color'],result.get('colorRuns',[]))
        if result['translated']:
            self.log('词典译文：' + result['translated'], result['category'])
        used = set()
        for rule in result['matches']:
            self.log('命中：' + rule['name'] + ' / ' + rule['channel'] + ' 通道 / ' + ('同音频时长' if rule['durationMs']=='s-d' else str(rule['durationMs'])+'ms'), 'hit')
            if self.armed.get() and (self.target_ready() or self.output_overlay.enabled.get()):
                try:
                    if rule.get('waveformId') == LOUDNESS_WAVE:
                        self.request_loudness(rule, result, used)
                    else:
                        self.dispatch_rule(self.prepare_rule(rule,result),used)
                except Exception as error:self.log('规则未输出：'+str(error),'system')
            else:
                self.log('未输出：' + ('等待设备连接' if self.armed.get() else '设备输出已暂停'), 'hit')

    def pump(self):
        self.auto_tick()
        for listener, label in (('ns_audio', 'NScripter'), ('rgss_audio', 'VX Ace'), ('kawagoe_audio', 'Kawagoe')):
            bridge = getattr(self, listener)
            if not bridge:
                continue
            try:
                for event in bridge.poll():
                    self.handle_event(event)
            except (OSError, ValueError) as error:
                self.halt_output()
                self.log(label+' 音频监听暂停：'+str(error))
                setattr(self, listener, None)
        if self.pages.select() == str(self.rpg_page):
            now = time.monotonic()
            if now >= getattr(self, 'rpg_refresh_due', 0):
                self.rpg_refresh_due = now + 0.5
                self.refresh_rpg_page()
        self.transport.check_timeouts()
        for _ in range(50):
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            try:
                if kind == 'event':
                    self.handle_event(value)
                elif kind == 'pair':
                    self.pair_url = value
                    self.connecting = False
                    if value:
                        if self.show_pair_on_ready:
                            self.show_qr()
                    elif getattr(self, 'qr_dialog', None) and self.qr_dialog.winfo_exists():
                        self.qr_dialog.destroy()
                elif kind == 'preview':
                    self.finish_preview(value)
                elif kind == 'audio_export_progress':
                    self.audio_export_status.set(f"已处理 {value['done']}/{value['total']}；成功 {value['exported']}，失败 {value['failed']}")
                elif kind == 'audio_export_done':
                    self.finish_audio_export(value)
                elif kind == 'audio_export_error':
                    self.finish_audio_export(error=value)
                elif kind == 'preview_error':
                    self.log('试听失败：' + value)
                    messagebox.showerror('试听失败', value)
                elif kind == 'ble_scan':
                    self.ble_box['values'] = [d['address'] + ' · ' + d['name'] for d in value]
                    if value:self.direct_search_started=None
                    if value and not self.ble_address.get():
                        self.ble_address.set(value[0]['address'])
                elif kind == 'wave_hotkey':
                    if value=='stop':self.halt_output()
                    elif value in ('increase', 'decrease', 'reset'):self.adjust_intensity_offset(value)
                    else:self.play_selected_wave()
                elif kind == 'hotkey_error':
                    self.log(value)
                elif kind == 'ble_levels':
                    pass
                elif kind == 'devices':
                    self.connecting = False
                    self.devices = value
                    self.device_box['values'] = [d.get('name', '负鼠') + ' · ' +
                        ('蓝牙已连接' if d.get('slotState', {}).get('hasDevice') else '蓝牙未连接') +
                        ' · ' + d['slotId'][:8] for d in value]
                    existing = next((i for i, d in enumerate(value) if (d['clientId'], d['slotId']) == self.target), None)
                    if existing is not None:
                        self.device_box.current(existing)
                        if self.armed.get() and not value[existing].get('slotState', {}).get('hasDevice'):
                            self.halt_output()
                    else:
                        self.halt_output()
                        self.target = None
                        if value:
                            self.device_box.current(0)
                            self.target = (value[0]['clientId'], value[0]['slotId'])
                        else:
                            self.device_box.set('')
                    self.refresh_output_status()
                    if self.target_ready():self.direct_search_started=None
                elif kind == 'status':
                    self.link_status.set(value)
                    self.log(value)
                elif kind in ('error', 'disconnected'):
                    self.connecting = False
                    self.halt_output()
                    self.next_connect_at = max(self.next_connect_at, time.monotonic()+8)
                    self.link_status.set(value)
                    self.refresh_output_status()
                    self.log(value)
            except Exception as error:
                self.halt_output()
                self.log('处理失败：' + str(error))
        for session, reason in self.game_sessions.poll():
            self.finish_game_session(session, reason)
        self.poll_loudness()
        try:
            self.scheduler.tick()
        except Exception as error:
            self.halt_output()
            self.log('输出调度失败：' + str(error))
        self.root.after(50, self.pump)

    def close(self):
        if getattr(self,'export_audio_cancel',None):self.export_audio_cancel.set()
        self.stop()
        self.game_sessions.close()
        self.output_overlay.close()
        self.loudness.close()
        try:
            self.save()
        except Exception as error:
            self.log('配置未保存：' + str(error))
        self.want_connection = False
        if self.hotkey_service:self.hotkey_service.close()
        self._dispose_connection()
        threading.Thread(target=self.http.shutdown, daemon=True).start()
        self.http.server_close()
        self.root.destroy()


def main():
    configure_dpi()
    root = tk.Tk()
    if '--self-test' in sys.argv:
        from selfcheck import run_selfcheck
        try:
            run_selfcheck(root, sys.argv, RESOURCES)
        except Exception:
            raise SystemExit(1) from None  # Self-check details are written to its report.
        return
    try:
        App(root)
    except Exception as error:
        messagebox.showerror('启动失败', str(error) + '\n如果端口被占用，请关闭另一个控制窗口。')
        root.destroy()
        return
    root.mainloop()


if __name__ == '__main__':
    main()
