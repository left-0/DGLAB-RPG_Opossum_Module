"""Connection lifecycle; output enabled is independent of device readiness."""
import ipaddress
import time
from tkinter import messagebox
from transport import V4Transport
from ui import MODES


class ConnectionMixin:
    def update_mode_frames(self):
        for mode, frame in [('relay', self.relay_frame), ('lan', self.lan_frame), ('ble', self.ble_frame)]:
            if MODES[self.mode_var.get()] == mode:
                frame.pack(fill='x', before=self.connection_controls) if hasattr(self, 'connection_controls') else frame.pack(fill='x')
            else:
                frame.pack_forget()

    def change_mode(self, event=None):
        self.disconnect()
        self.update_mode_frames()
        self.save()

    def _dispose_connection(self):
        self.halt_output()
        self.connection_epoch += 1
        if hasattr(self.transport, 'shutdown'):
            self.transport.shutdown()
        else:
            self.transport.disconnect()
        if self.lan_relay:
            self.lan_relay.close()
            self.lan_relay = None
        self.target = None
        self.devices = []
        self.device_box['values'] = []
        self.device_box.set('')
        self.pair_url = ''
        if getattr(self, 'qr_dialog', None) and self.qr_dialog.winfo_exists():
            self.qr_dialog.destroy()

    def _notifier(self):
        epoch = self.connection_epoch
        return lambda kind, value: self.notify(kind, value) if self.connection_epoch == epoch else None

    def connect(self, automatic=False):
        mode=MODES[self.mode_var.get()]
        if not automatic:
            self.direct_search_paused=False
            self.direct_search_started=time.monotonic() if mode in ('ble','lan') else None
        elif mode in ('ble','lan') and self.direct_search_started is None:
            self.direct_search_started=time.monotonic()
        if self.connecting:
            return
        if self.transport.connected:
            if not automatic and self.pair_url:
                self.show_qr()
            return
        try:
            self._dispose_connection()
            self.connecting = True
            self.want_connection = True
            self.show_pair_on_ready = not automatic
            self.next_connect_at = time.monotonic()+15
            self.save()
            mode = MODES[self.mode_var.get()]
            if mode == 'ble':
                from ble import BleTransport
                self.transport = BleTransport(self._notifier())
                address = self.ble_address.get().split(' · ')[0].strip()
                self.transport.connect(address)
            else:
                self.transport = V4Transport(self._notifier())
                if mode == 'lan':
                    from lan import LanRelay
                    address = str(ipaddress.IPv4Address(self.lan_address.get().strip()))
                    if address in ('0.0.0.0', '127.0.0.1'):
                        raise ValueError('请选择手机能访问的 PC 局域网 IPv4 地址')
                    port = int(self.lan_port.get())
                    if not 1024 <= port <= 65535:
                        raise ValueError('局域网端口须在 1024～65535 之间')
                    self.lan_relay = LanRelay(self.settings['lanKey'], port).start()
                    self.transport.connect(f'ws://127.0.0.1:{port}/v4', pair_base_url=f'ws://{address}:{port}/v4', local_key=self.settings['lanKey'])
                else:
                    self.transport.connect(self.server_url.get().strip())
        except Exception as error:
            self.connecting = False
            self.link_status.set('连接失败：'+str(error))
            self.log('连接失败：'+str(error))
            if not automatic:
                messagebox.showerror('连接失败', str(error))

    def disconnect(self):
        self.want_connection = False
        self.direct_search_started=None
        self.connecting = False
        self._dispose_connection()
        self.transport = V4Transport(self._notifier())
        self.link_status.set('连接已断开')
        self.refresh_output_status()

    def scan_ble(self):
        from ble import BleTransport
        if self.transport.connected:
            self.link_status.set('设备已经连接；需要搜索其他设备时请先断开')
            return
        if not isinstance(self.transport, BleTransport):
            self._dispose_connection()
            self.transport = BleTransport(self._notifier())
        self.want_connection = False
        self.direct_search_started=time.monotonic()
        self.direct_search_paused=False
        self.transport.scan()

    def auto_tick(self):
        if self.direct_search_started is not None and not self.target_ready() and time.monotonic()-self.direct_search_started>=120:
            self.disconnect()
            self.direct_search_paused=True
            self.link_status.set('两分钟内未找到负鼠，已暂停寻找；点击连接或搜索可重新开始')
            self.log('两分钟内未找到负鼠，直连寻找已暂停')
            return
        if self.startup and self.want_connection and self.auto_connect.get() and not self.transport.connected and not self.connecting and time.monotonic() >= self.next_connect_at:
            self.connect(automatic=True)

    def select_device(self, event=None):
        self.halt_output()
        index = self.device_box.current()
        self.target = (self.devices[index]['clientId'], self.devices[index]['slotId']) if index >= 0 else None
        self.refresh_output_status()

    def target_ready(self):
        try:
            self.transport.check_target(self.target or ('', ''))
            return True
        except ValueError:
            return False

    def toggle_output(self):
        self.armed.set(not self.armed.get())
        self.arm()

    def refresh_output_status(self):
        if hasattr(self, 'output_button'):
            self.output_button.configure(text='停止输出' if self.armed.get() else '开始输出',
                                         bg='#b83848' if self.armed.get() else '#096b63')
        if not self.armed.get():
            self.status.set('设备输出已暂停')
        elif self.target_ready():
            self.status.set('设备输出已启用 · 游戏规则命中后立即响应')
        else:
            self.status.set('设备输出已启用 · 等待负鼠连接')

    def arm(self):
        self.halt_output()
        self.refresh_output_status()

    def halt_output(self):
        self.loudness_pending.clear()
        self.scheduler.clear()
        self.output_overlay.signal.stop()
        try:
            self.transport.stop(self.target)
        except Exception as error:
            self.log('停止指令未送达：'+str(error))

    def stop(self):
        self.armed.set(False)
        self.halt_output()
        self.refresh_output_status()

    def cap_changed(self):
        self.halt_output()
        self.save()
