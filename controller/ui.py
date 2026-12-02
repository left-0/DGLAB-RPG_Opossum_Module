"""Main window layout and workspace tabs."""
import tkinter as tk
from tkinter import ttk
from rule_generator import AudioRuleGenerator
from rule_views import RuleViewsMixin
from branding import WINDOW_TITLE, apply_window_icon

MODES = {'公网中继': 'relay', '局域网直连': 'lan', 'PC 蓝牙直连': 'ble'}


class UiMixin(RuleViewsMixin):
    def build_ui(self):
        root = self.root
        root.title(WINDOW_TITLE)
        apply_window_icon(root)
        width = min(1280, root.winfo_screenwidth()-60)
        height = min(940, root.winfo_screenheight()-80)
        root.geometry(f'{width}x{height}+20+20')
        root.minsize(min(1060, width), min(760, height))
        from theme import apply_theme
        apply_theme(root)
        shell = ttk.Frame(root, padding=12)
        shell.pack(fill='both', expand=True)
        top = ttk.Frame(shell)
        top.pack(fill='x', pady=(0, 9))
        ttk.Label(top, text='DGLAB-RPG / 负鼠模块', font=('Microsoft YaHei UI', 18, 'bold')).pack(side='left')
        ttk.Label(top, text='强度上限').pack(side='left', padx=(16, 0))
        ttk.Spinbox(top, from_=0, to=200, textvariable=self.cap, width=5, command=self.cap_changed).pack(side='left', padx=8)
        self.intensity_offset = tk.StringVar(value=str(self.settings.get('intensityOffset', 0)))
        ttk.Label(top, text='额外强度 ±').pack(side='left', padx=(14, 0))
        ttk.Spinbox(top, from_=-200, to=200, increment=1, textvariable=self.intensity_offset, width=5,
                    command=lambda: self.adjust_intensity_offset('apply')).pack(side='left', padx=6)
        output = ttk.Frame(top)
        output.pack(side='right')
        self.output_button = tk.Button(output, text='停止输出', command=self.toggle_output,
                                       bg='#b83848', activebackground='#972b38', fg='white',
                                       activeforeground='white', relief='raised', borderwidth=2, padx=18, pady=5)
        self.output_button.pack(side='right', padx=(12,0))
        ttk.Label(output, textvariable=self.status, foreground='#164e58', wraplength=235).pack(side='right')

        from workspace_tabs import WorkspaceTabs
        self.pages = WorkspaceTabs(shell)
        self.pages.pack(fill='both', expand=True)
        self.rule_views = []
        self.rule_sort = tuple(self.settings.get('rulesSort') or ('index', False))
        self.rule_name_search = tk.StringVar()
        self.rule_search_match = tk.StringVar(value='全部词')
        self.rule_selection_status = tk.StringVar(value='已选 0 条')
        self.gameplay_page = ttk.Frame(self.pages, padding=9)
        self.config_page = ttk.Frame(self.pages, padding=18)
        self.pages.add(self.gameplay_page, text='游戏联动')
        self.pages.add(self.config_page, text='连接与配置')
        self.build_gameplay()
        self.build_configuration()
        self.build_wave_page()
        self.rule_generator = AudioRuleGenerator(self)
        self.pages.add(self.rule_generator, text='音频规则生成器')
        self.build_rpg_page()
        self.build_rule_page()
        self.output_overlay.build_page(self.pages)
        self.refresh_rules()
        self.refresh_profiles()

    @staticmethod
    def table(parent, columns, height=5):
        frame = ttk.Frame(parent)
        frame.pack(fill='both', expand=True)
        tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show='headings', height=height, selectmode='extended')
        for key, label, width in columns:
            tree.heading(key, text=label)
            tree.column(key, width=width, minwidth=40)
        scroll = ttk.Scrollbar(frame, command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        tree.pack(fill='both', expand=True)
        return tree

    def build_gameplay(self):
        page=self.gameplay_page
        ttk.Label(page,textvariable=self.game_label,font=('Microsoft YaHei UI',10,'bold')).pack(anchor='w',pady=(0,5))
        split=ttk.Panedwindow(page,orient='vertical');split.pack(fill='both',expand=True)
        rules=ttk.LabelFrame(split,text='触发规则',padding=6);self.rule_tab=rules;split.add(rules,weight=3)
        self.rule_table = self.build_rule_panel(rules, 7)
        bottom=ttk.Panedwindow(split,orient='horizontal');split.add(bottom,weight=6)
        def balance(event):
            if event.width>300 and not getattr(bottom,'balanced',False):
                bottom.balanced=True;bottom.sashpos(0,event.width//2)
        bottom.bind('<Configure>',balance)
        logs=ttk.LabelFrame(bottom,text='运行日志',padding=6);bottom.add(logs,weight=1)
        bar=ttk.Frame(logs);bar.pack(fill='x',pady=(0,4))
        ttk.Button(bar,text='显示类别',command=self.log_options,style='Compact.TButton').pack(side='left')
        self.logs=tk.Text(logs,wrap='word',bg='white',fg='#253247',relief='flat',height=15,state='disabled',padx=8,pady=6)
        scroll=ttk.Scrollbar(logs,command=self.logs.yview);self.logs.configure(yscrollcommand=scroll.set);scroll.pack(side='right',fill='y');self.logs.pack(fill='both',expand=True)
        self.logs.bind('<Button-3>',self.log_context)
        audio=ttk.LabelFrame(bottom,text='音频播放日志',padding=6);self.audio_tab=audio;bottom.add(audio,weight=1)
        self.audio_filter=tk.StringVar(value='全部');self.audio_search=tk.StringVar()
        self.audio_unconfigured=tk.BooleanVar(value=bool(self.settings.get('audioUnconfigured',False)))
        self.audio_unique=tk.BooleanVar(value=bool(self.settings.get('audioUnique',False)))
        self.audio_sort=tuple(self.settings.get('audioSort') or ['time',False])
        row=ttk.Frame(audio);row.pack(fill='x',pady=(0,4))
        ttk.Combobox(row,textvariable=self.audio_filter,values=['全部','se','bgm','bgs','me','voice','other'],state='readonly',width=6).pack(side='left')
        ttk.Entry(row,textvariable=self.audio_search,width=15).pack(side='left',fill='x',expand=True,padx=5)
        ttk.Checkbutton(row,text='仅未配置',variable=self.audio_unconfigured,command=self.save_audio_display).pack(side='left')
        ttk.Checkbutton(row,text='重复仅一次',variable=self.audio_unique,command=self.save_audio_display).pack(side='left')
        self.audio_table=self.table(audio,[('time','时间',70),('kind','类别',40),('name','音频名称',220),('duration','时长 ms',80),('count','次数',45)],15)
        for column in ('time','kind','name','duration','count'):self.audio_table.heading(column,command=lambda c=column:self.sort_audio(c))
        self.audio_table.bind('<Double-1>',lambda e:self.add_audio_rule())
        self.audio_filter.trace_add('write',lambda *args:self.refresh_audio_log());self.audio_search.trace_add('write',lambda *args:self.refresh_audio_log())
        row=ttk.Frame(audio);row.pack(fill='x',side='bottom',before=self.audio_table.master,pady=(4,0))
        def export_from_log():
            self.pages.select(self.config_page)
            self.export_game_audio()
        self.audio_library_button=ttk.Button(row,text='游戏音频库',command=self.open_audio_library,style='Compact.TButton')
        for label,command in [('选中音频添加规则',self.add_audio_rule),('试听',self.preview_audio),('导出全部音频',export_from_log),('清空',self.clear_audio_log)]:
            ttk.Button(row,text=label,command=command,style='Compact.TButton').pack(side='left',padx=(0,5))
        self.refresh_rules()

    def build_configuration(self):
        page = self.config_page
        profiles = ttk.LabelFrame(page, text='按游戏保存配置', padding=12)
        profiles.pack(fill='x', pady=(0, 16))
        self.build_profiles(profiles)
        row = ttk.Frame(profiles)
        row.pack(fill='x')
        for label, command in [('安装 / 更新游戏插件', self.install), ('删除当前游戏配置', self.delete_profile),
                                ('导入翻译 JSON', self.choose_translation), ('清除翻译词典', self.clear_translation)]:
            ttk.Button(row, text=label, command=command).pack(side='left', padx=(0, 8))
        self.export_audio_button=ttk.Button(row,text='一键导出可播放音频',command=self.export_game_audio)
        self.export_audio_button.pack(side='left')
        self.henten_restore_button=ttk.Button(row,text='还原 Electron 游戏',command=self.restore_henten_game)
        self.kurea_restore_button=ttk.Button(row,text='还原 Kurea',command=self.restore_kurea_game)
        self.yaku_disable_button=ttk.Button(row,text='停用 IL2CPP 适配',command=self.disable_yaku_game)
        self.heal_launch_button=ttk.Button(row,text='启动治愈使联动版',command=self.start_heal_game)
        self.heal_restore_button=ttk.Button(row,text='停用 PGMMV 适配',command=self.restore_heal_game)
        self.ns_restore_button=ttk.Button(row,text='还原 NScripter 游戏',command=self.restore_nscripter_game)
        self.rgss_restore_button=ttk.Button(row,text='停用 VX Ace 适配',command=self.restore_rgss3_game)
        self.kawagoe_restore_button=ttk.Button(row,text='停用 Kawagoe 适配',command=self.restore_kawagoe_game)
        export_row=ttk.Frame(profiles);export_row.pack(fill='x',pady=(10,0))
        self.audio_export_status=tk.StringVar(value='将解密/复制到游戏内 DGLAB-RPG_可播放音频 新文件夹，保留原音频。')
        ttk.Label(export_row,textvariable=self.audio_export_status,wraplength=760).pack(side='left',fill='x',expand=True)
        self.export_cancel_button=ttk.Button(export_row,text='取消导出',state='disabled',command=lambda:self.export_audio_cancel.set())
        self.export_cancel_button.pack(side='right')
        self.export_open_button=ttk.Button(export_row,text='打开导出目录',state='disabled',command=lambda:__import__('os').startfile(self.last_audio_export))
        self.export_open_button.pack(side='right',padx=8)
        self.translation_label = ttk.Label(profiles, text='未加载翻译词典')
        self.translation_label.pack(anchor='w', pady=(9, 0))
        connection = ttk.LabelFrame(page, text='连接负鼠', padding=14)
        connection.pack(fill='x')
        row = ttk.Frame(connection)
        row.pack(fill='x', pady=(0, 10))
        ttk.Label(row, text='连接方式').pack(side='left')
        box = ttk.Combobox(row, textvariable=self.mode_var, values=list(MODES), state='readonly', width=18)
        box.pack(side='left', padx=8)
        box.bind('<<ComboboxSelected>>', self.change_mode)
        ttk.Checkbutton(row, text='启动自动连接 / 断线重连', variable=self.auto_connect, command=self.save).pack(side='left', padx=12)
        self.relay_frame = ttk.Frame(connection)
        self.relay_frame.pack(fill='x')
        ttk.Label(self.relay_frame, text='中继地址').pack(side='left')
        ttk.Entry(self.relay_frame, textvariable=self.server_url).pack(side='left', fill='x', expand=True, padx=8)
        self.lan_frame = ttk.Frame(connection)
        self.lan_frame.pack(fill='x')
        ttk.Label(self.lan_frame, text='PC 局域网 IPv4').pack(side='left')
        from lan import local_addresses
        ttk.Combobox(self.lan_frame, textvariable=self.lan_address, values=local_addresses(), width=20).pack(side='left', padx=8)
        ttk.Label(self.lan_frame, text='端口').pack(side='left')
        ttk.Entry(self.lan_frame, textvariable=self.lan_port, width=7).pack(side='left', padx=8)
        ttk.Label(self.lan_frame, text='手机与 PC 连接同一局域网').pack(side='left')
        self.ble_frame = ttk.Frame(connection)
        self.ble_frame.pack(fill='x')
        ttk.Label(self.ble_frame, text='蓝牙设备').pack(side='left')
        self.ble_box = ttk.Combobox(self.ble_frame, textvariable=self.ble_address, width=36)
        self.ble_box.pack(side='left', fill='x', expand=True, padx=8)
        ttk.Button(self.ble_frame, text='搜索负鼠', command=self.scan_ble).pack(side='left')
        controls = ttk.Frame(connection)
        self.connection_controls = controls
        controls.pack(fill='x', pady=12)
        ttk.Button(controls, text='连接', command=self.connect).pack(side='left')
        ttk.Button(controls, text='断开', command=self.disconnect).pack(side='left', padx=8)
        ttk.Button(controls, text='手机配对二维码', command=self.show_qr).pack(side='left')
        row = ttk.Frame(connection)
        row.pack(fill='x')
        ttk.Label(row, text='当前设备').pack(side='left')
        self.device_box = ttk.Combobox(row, state='readonly')
        self.device_box.pack(side='left', fill='x', expand=True, padx=8)
        self.device_box.bind('<<ComboboxSelected>>', self.select_device)
        ttk.Label(connection, textvariable=self.link_status, foreground='#185a90', wraplength=950).pack(anchor='w', pady=(12, 0))
        ttk.Label(page, text='公网：PC 自动连接保存的地址，手机在 PC 重启后可能需要重新扫码。\n'
                  '局域网：使用固定端口和保存的配对口令；IP 不变时手机连接地址不变。\n'
                  '蓝牙：先在 DG-LAB 4 中断开负鼠，PC 搜索连接；找不到时按设备开机键 5 次开启可发现模式。',
                  wraplength=1000, justify='left').pack(anchor='w', pady=18)
        self.update_mode_frames()
