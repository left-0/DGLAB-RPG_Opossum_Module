"""Minimal documented DG-LAB V4 client. Only OVC_1 devices can receive output."""
import copy
import json
import math
import threading
import time
import uuid
from waveforms import render_frames
from urllib.parse import quote, urlsplit


class V4Transport:
    def __init__(self, notify):
        self.notify = notify
        self.ws = None
        self.thread = None
        self.devices = {}
        self.pending = {}
        self.lock = threading.RLock()
        self.connected = False
        self.app_socket_url = ''
        self.pairing_url = ''
        self.pair_base_url = ''

    def connect(self, url, pair_base_url=None, local_key=None):
        import websocket
        parts = urlsplit(url)
        if parts.scheme not in ('ws', 'wss') or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError('请输入不带查询参数的 ws:// 或 wss:// 中继地址')
        if self.thread and self.thread.is_alive():
            raise ValueError('已有连接，请先断开后再连接')
        self.devices.clear()
        self.pending.clear()
        self.connected = False
        self.app_socket_url = ''
        self.pairing_url = ''
        self.pair_base_url = pair_base_url or url
        headers = {'header': {'X-DGLAB-Controller-Key': local_key}} if local_key else {}
        self.ws = websocket.WebSocketApp(url,
            on_message=lambda ws, text: self.receive(json.loads(text), url),
            on_error=lambda ws, error: self.notify('error', str(error)),
            on_close=lambda ws, code, reason: self.closed(code, reason), **headers)
        self.thread = threading.Thread(target=self.ws.run_forever,
                                       kwargs={'ping_interval': 20, 'ping_timeout': 5}, daemon=True)
        self.thread.start()
        self.notify('status', '正在连接中继…')

    def closed(self, code, reason):
        with self.lock:
            self.connected = False
            self.devices.clear()
            self.pending.clear()
            self.app_socket_url = ''
            self.pairing_url = ''
        self.notify('pair', '')
        self.notify('devices', [])
        self.notify('disconnected', f'中继已断开：{code or ""} {reason or ""}')

    def disconnect(self):
        if self.ws:
            self.ws.close()

    def request(self, client, method, data=None, duration=0):
        if not self.connected or not self.ws:
            raise ValueError('中继尚未连接')
        request_id = uuid.uuid4().hex
        body = {'t': 'req', 'reqId': request_id, 'm': method}
        if data is not None:
            body['data'] = data
        # device.op replies after task completion, not when enqueued.
        with self.lock:
            self.pending[request_id] = (client, method, time.monotonic() + duration / 1000 + 8)
        try:
            self.ws.send(json.dumps({'type': 'message', 'clientId': client, 'data': body}))
        except Exception:
            with self.lock:
                self.pending.pop(request_id, None)
            raise
        return request_id

    def receive(self, frame, url=''):
        kind = frame.get('type')
        if kind == 'hello':
            self.connected = True
            target = frame['clientId']
            # Preserve the controller's path exactly: the official /v4/ route
            # returns 404 even though /v4 works. Do not append a slash here.
            self.app_socket_url = (self.pair_base_url or url) + '?tid=' + quote(target, safe='')
            self.pairing_url = 'https://dungeon-lab.cn/s/?v=1&action=socket&url=' + quote(self.app_socket_url, safe='')
            self.notify('pair', self.pairing_url)
            self.notify('status', 'PC 已连接中继，等待 DG-LAB 4 扫码接入')
        elif kind == 'client_attached':
            self.notify('status', '手机 APP 已接入，正在获取负鼠设备')
            self.request(frame['clientId'], 'devices.get')
        elif kind == 'client_disconnected':
            client = frame['clientId']
            with self.lock:
                self.devices.pop(client, None)
                self.pending = {k: v for k, v in self.pending.items() if v[0] != client}
            self.publish_devices()
            self.notify('disconnected', '手机 APP 已断开，已停止自动触发')
        elif kind in ('error', 'idle_timeout'):
            self.notify('error', json.dumps(frame, ensure_ascii=False))
        elif kind == 'message':
            client, data = frame['clientId'], frame.get('data', {})
            if data.get('t') == 'resp':
                with self.lock:
                    pending = self.pending.get(data.get('reqId'))
                    if not pending or pending[0] != client:
                        return
                    self.pending.pop(data['reqId'])
                if 'error' in data:
                    self.notify('error', f'{pending[1]}：{data["error"]}')
                elif pending[1] == 'devices.get':
                    with self.lock:
                        self.devices[client] = {d['slotId']: d for d in data.get('result', {}).get('devices', [])}
                    self.publish_devices()
            elif data.get('t') == 'ev':
                with self.lock:
                    current = self.devices.setdefault(client, {})
                    if data.get('ev') == 'devices.snapshot':
                        self.devices[client] = {d['slotId']: d for d in data.get('devices', [])}
                    elif data.get('ev') == 'devices.patch':
                        for slot in data.get('removed', []):
                            current.pop(slot, None)
                        for device in data.get('added', []):
                            current[device['slotId']] = device
                    elif data.get('ev') == 'slots.patch':
                        for patch in data.get('slots', []):
                            device = current.get(patch['slotId'])
                            if device:
                                for field in ('props', 'slotState'):
                                    device.setdefault(field, {}).update(patch.get(field, {}))
                self.publish_devices()

    def available(self):
        with self.lock:
            return [dict(copy.deepcopy(d), clientId=client) for client, devices in self.devices.items()
                    for d in devices.values() if d.get('type') == 'OVC_1']

    def publish_devices(self):
        self.notify('devices', self.available())

    def check_target(self, target):
        with self.lock:
            device = self.devices.get(target[0], {}).get(target[1])
            if not self.connected or not device or device.get('type') != 'OVC_1':
                raise ValueError('请先选择一个已连接的负鼠设备')
            if not device.get('slotState', {}).get('hasDevice', False):
                raise ValueError('APP 中的负鼠蓝牙尚未连接')

    def play(self, target, rule, cap):
        self.check_target(target)
        if rule['channel'] == 'AB':
            try:
                for channel in ('A', 'B'):
                    self.play(target, dict(rule, channel=channel), cap)
            except Exception:
                self.stop(target)
                raise
            return
        if rule['channel'] not in ('A', 'B'):
            raise ValueError('通道应为 A、B 或 AB')
        client, slot = target
        channel = 0 if rule['channel'] == 'A' else 1
        duration = rule['durationMs']
        intensity = min(rule['intensity'], max(0, min(200, int(cap))))
        common = {'s': slot, 'c': channel, 'p': 1, 'd': duration, 'im': True}
        # Send these together. Awaiting the intensity RPC would wait for its entire duration.
        self.request(client, 'device.op', dict(common, t=4, v=intensity), duration)
        try:
            # V3-formatted OVC frames: first four compatibility bytes, last four vibration samples.
            frames = render_frames(rule.get('_waveFrames'), rule.get('_waveOffsetMs', 0), duration, rule.get('waveformLoop', 'loop'), rule.get('waveformPeriodFactor', 1.0), rule.get('waveformIntervalMs', 0))
            self.request(client, 'device.op', dict(common, t=0, ver=3, v=frames), duration)
        except Exception:
            self.stop(target)
            raise

    def stop(self, target):
        if not target or not self.connected:
            return
        client, slot = target
        # Clear tasks and reset both base intensities; never target other devices.
        self.request(client, 'device.op.clear', {'s': slot})
        for channel in (0, 1):
            self.request(client, 'device.op', {'s': slot, 'c': channel, 't': 7, 'v': 0})

    def stop_channels(self, target, channels):
        if not target or not self.connected:return
        channels=set(channels)
        if not channels or channels-{'A','B'}:raise ValueError('未知通道')
        client,slot=target
        for name in sorted(channels):
            channel=0 if name=='A' else 1
            self.request(client,'device.op.clear',{'s':slot,'c':channel})
            self.request(client,'device.op',{'s':slot,'c':channel,'t':7,'v':0})

    def check_timeouts(self):
        now = time.monotonic()
        with self.lock:
            expired = [(k, v) for k, v in self.pending.items() if v[2] < now]
            for key, _ in expired:
                self.pending.pop(key)
        for _, (_, method, _) in expired:
            self.notify('error', f'{method} 响应超时，请检查手机连接')
