"""OVC BLE transport. B0 streams both channels every 100 ms; no offline queue."""
import asyncio
import threading
import time
from waveforms import render_frames

SERVICE = '0000180c-0000-1000-8000-00805f9b34fb'
WRITE = '0000150a-0000-1000-8000-00805f9b34fb'
NOTIFY = '0000150b-0000-1000-8000-00805f9b34fb'
DISPLAY_PREFIX = bytes.fromhex('b2ffff00ffffffffffffffffffffffffffffffff0809')


def pulse_packet(a, b):
    a = [a]*4 if type(a) is int else a
    b = [b]*4 if type(b) is int else b
    if not isinstance(a, (list, tuple)) or not isinstance(b, (list, tuple)) or len(a) != 4 or len(b) != 4 or not all(type(v) is int and 0 <= v <= 100 for v in [*a, *b]):
        raise ValueError('负鼠波形样本应为 0～100')
    return bytes([0xb0]) + bytes(7) + bytes(a) + bytes(4) + bytes(b)


def intensity_packet(a, b):
    if not all(type(v) is int and 0 <= v <= 200 for v in (a, b)):
        raise ValueError('负鼠强度应为 0～200')
    return bytes([0xb3, a, b])


class BleTransport:
    def __init__(self, notify):
        self.notify = notify
        self.connected = False
        self.app_socket_url = ''
        self.client = None
        self.address = ''
        self.active = {}
        self.discovered = {}
        self.cancelled = False
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def _submit(self, coroutine):
        future = asyncio.run_coroutine_threadsafe(coroutine, self.loop)
        def complete(done):
            try:
                done.result()
            except Exception as error:
                self.notify('error', '蓝牙操作失败：' + str(error))
        future.add_done_callback(complete)
        return future

    def scan(self):
        return self._submit(self._scan())

    async def _scan(self):
        from bleak import BleakScanner
        self.notify('status', '正在搜索负鼠蓝牙设备…')
        deadline=time.monotonic()+120
        while time.monotonic()<deadline:
            found=await BleakScanner.discover(timeout=min(6,max(0.1,deadline-time.monotonic())),return_adv=True)
            devices=[]
            for device,adv in found.values():
                name=adv.local_name or device.name or ''
                if name.startswith('47L127'):
                    self.discovered[device.address]=device
                    devices.append({'address':device.address,'name':name})
            if devices:
                self.notify('ble_scan',devices);self.notify('status',f'找到 {len(devices)} 个负鼠；选择后连接');return
        self.notify('ble_scan',[])
        self.notify('status','两分钟内未找到负鼠，已暂停搜索')

    def connect(self, address):
        if not address:
            raise ValueError('请先搜索并选择负鼠蓝牙设备')
        if self.connected:
            raise ValueError('蓝牙已连接，请先断开')
        self.cancelled = False
        return self._submit(self._connect(address))

    async def _connect(self, address):
        from bleak import BleakClient, BleakScanner
        self.notify('status', '正在连接负鼠蓝牙…')
        device = await BleakScanner.find_device_by_filter(
            lambda d, adv: d.address.casefold() == address.casefold() and
            (adv.local_name or d.name or '').startswith('47L127'), timeout=10)
        if self.cancelled:
            return
        if device is None:
            raise ValueError('未找到目标负鼠，请在手机中断开设备，并按开机键 5 次开启可发现模式')
        client = BleakClient(device, timeout=15,
                             disconnected_callback=self._lost)
        self.client = client
        try:
            await client.connect()
            if self.cancelled:
                await client.disconnect()
                return
            # Verify the OVC service and characteristics before allowing any output.
            if client.services.get_service(SERVICE) is None or client.services.get_characteristic(WRITE) is None:
                raise ValueError('该设备没有负鼠服务，不允许输出')
            characteristic = client.services.get_characteristic(WRITE)
            self.write_response = 'write' in characteristic.properties
            self.address = address
            self.active.clear()
            self.io_lock = asyncio.Lock()
            self.last_levels = None
            await client.start_notify(NOTIFY, self._notification)
            await self._levels(0, 0)
            await self._write(pulse_packet(0, 0))
            self.connected = True
            self.notify('devices', self.available())
            self.notify('status', '负鼠蓝牙直连成功，等待游戏事件')
            self.stream_task = asyncio.create_task(self._stream())
        except BaseException:
            await client.disconnect()
            raise

    async def _write(self, data):
        await asyncio.wait_for(self.client.write_gatt_char(WRITE, data, response=self.write_response), timeout=3)

    async def _levels(self, a, b):
        if self.last_levels == (a, b):
            return
        await self._write(intensity_packet(a, b))
        # B2 is the screen update explicitly specified by the official protocol.
        await self._write(DISPLAY_PREFIX + bytes([a, b]))
        self.last_levels = (a, b)

    def _notification(self, sender, data):
        if len(data) >= 3 and data[0] == 0xb3:
            self.notify('ble_levels', (data[1], data[2]))

    def _lost(self, client):
        if client is not self.client:
            return
        self.connected = False
        self.active.clear()
        self.notify('devices', [])
        self.notify('disconnected', '负鼠蓝牙已断开')

    def available(self):
        return [{'clientId': 'ble', 'slotId': self.address, 'type': 'OVC_1', 'name': '负鼠 · PC 蓝牙直连',
                 'slotState': {'hasDevice': True}}] if self.connected else []

    def check_target(self, target):
        if not self.connected or target != ('ble', self.address):
            raise ValueError('负鼠蓝牙尚未连接')

    def play(self, target, rule, cap):
        self.check_target(target)
        if rule['channel'] not in ('A', 'B', 'AB'):
            raise ValueError('未知通道')
        intensity = min(rule['intensity'], max(0, min(200, int(cap))))
        def assign():
            for channel in (('A', 'B') if rule['channel'] == 'AB' else (rule['channel'],)):
                self.active[channel] = (intensity, time.monotonic() + rule['durationMs']/1000,
                    {'start': time.monotonic(), 'offset': rule.get('_waveOffsetMs', 0), 'frames': rule.get('_waveFrames'), 'mode': rule.get('waveformLoop', 'loop'), 'factor': rule.get('waveformPeriodFactor', 1.0), 'interval': rule.get('waveformIntervalMs', 0)})
        self.loop.call_soon_threadsafe(assign)

    async def _stream(self):
        try:
            while self.connected:
                now = time.monotonic()
                async with self.io_lock:
                    self.active = {c: v for c, v in self.active.items() if v[1] > now}
                    a = self.active.get('A', (0, 0))[0]
                    b = self.active.get('B', (0, 0))[0]
                    await self._levels(a, b)
                    def samples(channel, level):
                        entry = self.active.get(channel)
                        if not level or not entry:
                            return [0]*4
                        if len(entry) < 3:
                            return [100]*4
                        info = entry[2]
                        frame = render_frames(info['frames'], info['offset']+(time.monotonic()-info['start'])*1000, 100, info['mode'], info.get('factor', 1.0), info.get('interval', 0))[0]
                        return list(bytes.fromhex(frame)[4:])
                    await self._write(pulse_packet(samples('A', a), samples('B', b)))
                await asyncio.sleep(max(0.01, 0.1 - (time.monotonic()-now)))
        except Exception as error:
            self.active.clear()
            try:
                await self._levels(0, 0)
                await self._write(pulse_packet(0, 0))
            except Exception:
                pass
            self.notify('error', '蓝牙输出中断：' + str(error))
            await self.client.disconnect()

    def stop(self, target=None):
        if self.connected:
            return self._submit(self._stop())

    def stop_channels(self, target, channels):
        if not self.connected:return
        self.check_target(target)
        channels=set(channels)
        if not channels or channels-{'A','B'}:raise ValueError('未知通道')
        def cancel():
            # Queue the mutation before subsequent play assignments on the BLE loop.
            for channel in channels:self.active.pop(channel,None)
            self.loop.create_task(self._write_current_levels())
        self.loop.call_soon_threadsafe(cancel)

    async def _write_current_levels(self):
        try:
            async with self.io_lock:
                a=self.active.get('A',(0,0))[0]
                b=self.active.get('B',(0,0))[0]
                await self._levels(a,b)
                # The regular 100ms stream retains the other channel's waveform.
        except Exception as error:self.notify('error','蓝牙停止指令未送达：'+str(error))

    async def _stop(self):
        async with self.io_lock:
            self.active.clear()
            await self._levels(0, 0)
            await self._write(pulse_packet(0, 0))

    def disconnect(self):
        self.cancelled = True
        return self._submit(self._disconnect())

    async def _disconnect(self):
        if self.client and self.client.is_connected:
            if self.connected:
                await self._stop()
            self.connected = False
            if hasattr(self, 'stream_task'):
                self.stream_task.cancel()
            await self.client.disconnect()
        self.connected = False
        self.notify('devices', [])

    def check_timeouts(self):
        pass

    def shutdown(self):
        try:
            asyncio.run_coroutine_threadsafe(self._shutdown(), self.loop).result(timeout=5)
        except Exception:
            pass
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=1)

    async def _shutdown(self):
        self.cancelled = True
        pending = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        await self._disconnect()
