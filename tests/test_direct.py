import asyncio
import json
import sys
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'controller'))
from ble import BleTransport, DISPLAY_PREFIX, intensity_packet, pulse_packet
from lan import LanRelay


class PacketTests(unittest.TestCase):
    def test_both_channel_positions_and_range(self):
        packet = pulse_packet(25, 100)
        self.assertEqual(len(packet), 20)
        self.assertEqual(packet[:8], bytes([0xb0])+bytes(7))
        self.assertEqual(packet[8:12], bytes([25])*4)
        self.assertEqual(packet[12:16], bytes(4))
        self.assertEqual(packet[16:20], bytes([100])*4)
        self.assertEqual(intensity_packet(10, 200), bytes.fromhex('b30ac8'))
        self.assertEqual(len(DISPLAY_PREFIX + bytes([10, 20])), 24)
        for a, b in [(101, 0), (0, -1), (True, 0)]:
            with self.assertRaises(ValueError):
                pulse_packet(a, b)
        with self.assertRaises(ValueError):
            intensity_packet(201, 0)


class BleStreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_stop_one_channel_preserves_other_and_does_not_cancel_following_play(self):
        transport=BleTransport.__new__(BleTransport)
        transport.connected=True;transport.address='aa';transport.loop=asyncio.get_running_loop()
        transport.active={'A':(10,time.monotonic()+50),'B':(20,time.monotonic()+50)}
        transport.io_lock=asyncio.Lock();transport.last_levels=None;writes=[]
        async def write(data):writes.append(data)
        transport._write=write;transport.notify=lambda *args:None
        transport.stop_channels(('ble','aa'),['A'])
        await asyncio.sleep(0.02)
        self.assertNotIn('A',transport.active);self.assertIn('B',transport.active)
        self.assertIn(intensity_packet(0,20),writes)
        # A later start must survive even when the stop writer is still pending.
        transport.stop_channels(('ble','aa'),['B'])
        transport.play(('ble','aa'),dict(channel='B',intensity=30,durationMs=5000),40)
        await asyncio.sleep(0.02)
        self.assertEqual(transport.active['B'][0],30)

    async def test_ovc_identity_and_service_validation_before_initialization(self):
        writes = []
        notified = []
        current_name = ['COYOTE']
        valid_service = [True]
        class Scanner:
            @staticmethod
            async def find_device_by_filter(predicate, **kwargs):
                d = SimpleNamespace(address='aa', name=current_name[0])
                return d if predicate(d, SimpleNamespace(local_name=current_name[0])) else None
        class Client:
            def __init__(self, device, **kwargs):
                self.is_connected = False
                self.services = SimpleNamespace(get_service=lambda uuid: object() if valid_service[0] else None,
                    get_characteristic=lambda uuid: SimpleNamespace(properties=['write']))
            async def connect(self): self.is_connected = True
            async def disconnect(self): self.is_connected = False
            async def start_notify(self, characteristic, callback): notified.append(characteristic)
            async def write_gatt_char(self, characteristic, data, response): writes.append(data)
        transport = BleTransport.__new__(BleTransport)
        transport.notify = lambda *args: None
        transport.cancelled = False
        transport.active = {}
        transport.connected = False
        with patch.dict(sys.modules, {'bleak': SimpleNamespace(BleakClient=Client, BleakScanner=Scanner)}):
            with self.assertRaises(ValueError):
                await transport._connect('AA')
            self.assertEqual(writes, [])
            current_name[0] = '47L127000'
            valid_service[0] = False
            with self.assertRaises(ValueError):
                await transport._connect('AA')
            self.assertEqual(writes, [])
            valid_service[0] = True
            await transport._connect('AA')
            self.assertTrue(transport.connected)
            self.assertTrue(notified)
            self.assertEqual(writes[:3], [intensity_packet(0, 0), DISPLAY_PREFIX+bytes(2), pulse_packet(0, 0)])
            await transport._disconnect()
            await asyncio.gather(transport.stream_task, return_exceptions=True)

    async def test_stream_expiry_and_stop_write_zero_for_both_channels(self):
        transport = BleTransport.__new__(BleTransport)
        transport.connected = True
        transport.active = {'A': (10, time.monotonic()+0.12), 'B': (20, time.monotonic()+5)}
        transport.io_lock = asyncio.Lock()
        transport.last_levels = None
        writes = []
        async def write(data):
            writes.append(data)
        transport._write = write
        transport.notify = lambda *args: None
        task = asyncio.create_task(transport._stream())
        await asyncio.sleep(0.24)
        self.assertIn(intensity_packet(10, 20), writes)
        self.assertIn(intensity_packet(0, 20), writes)
        await transport._stop()
        self.assertEqual(transport.active, {})
        self.assertEqual(writes[-1], pulse_packet(0, 0))
        self.assertIn(intensity_packet(0, 0), writes)
        transport.connected = False
        await task

    async def test_stream_uses_selected_wave_samples_on_each_channel(self):
        transport=BleTransport.__new__(BleTransport)
        now=time.monotonic();transport.connected=True
        transport.active={'A':(10,now+1,{'start':now,'offset':0,'frames':['0A0A0A0A01020304'],'mode':'loop'}),
                          'B':(20,now+1,{'start':now,'offset':0,'frames':['0A0A0A0A05060708'],'mode':'loop'})}
        transport.io_lock=asyncio.Lock();transport.last_levels=None;writes=[]
        async def write(data):writes.append(data)
        transport._write=write;transport.notify=lambda *args:None
        task=asyncio.create_task(transport._stream());await asyncio.sleep(0.02)
        transport.connected=False;await task
        self.assertIn(pulse_packet([1,2,3,4],[5,6,7,8]),writes)


class LanTests(unittest.TestCase):
    def test_persistent_identity_routing_and_disconnect(self):
        import websocket
        key = 'persistent-key-' + 'a'*32
        relay = LanRelay(key, 0, '127.0.0.1').start()
        controller = peer = bad = None
        try:
            base = f'ws://127.0.0.1:{relay.port}/v4'
            controller = websocket.create_connection(base, timeout=3, header={'X-DGLAB-Controller-Key': key})
            self.assertEqual(json.loads(controller.recv()), {'type': 'hello', 'clientId': key})
            bad = websocket.create_connection(base+'?tid=wrong', timeout=3)
            self.assertEqual(bad.recv(), '')
            peer = websocket.create_connection(base+'?tid='+key, timeout=3)
            app = json.loads(peer.recv())['clientId']
            self.assertEqual(json.loads(peer.recv())['type'], 'controller_attached')
            self.assertEqual(json.loads(controller.recv()), {'type': 'client_attached', 'clientId': app})
            controller.send(json.dumps({'type': 'message', 'clientId': app, 'data': {'m': 'devices.get'}}))
            self.assertEqual(json.loads(peer.recv()), {'type': 'message', 'clientId': key, 'data': {'m': 'devices.get'}})
            peer.send(json.dumps({'type': 'message', 'clientId': key, 'data': {'ev': 'devices.snapshot', 'devices': []}}))
            self.assertEqual(json.loads(controller.recv())['clientId'], app)
            controller.close()
            self.assertEqual(json.loads(peer.recv())['type'], 'controller_disconnected')
        finally:
            for ws in (peer, bad, controller):
                if ws is not None:
                    ws.shutdown()
            relay.close()
        relay = LanRelay(key, 0, '127.0.0.1').start()
        try:
            controller = websocket.create_connection(f'ws://127.0.0.1:{relay.port}/v4', timeout=3, header={'X-DGLAB-Controller-Key': key})
            self.assertEqual(json.loads(controller.recv())['clientId'], key)
            controller.close()
        finally:
            relay.close()

    def test_unauthenticated_browser_cannot_claim_controller_or_read_pair_key(self):
        import websocket
        key = 'private-key-' + 'b'*32
        relay = LanRelay(key, 0, '127.0.0.1').start()
        base = f'ws://127.0.0.1:{relay.port}/v4'
        try:
            for headers in ({}, {'X-DGLAB-Controller-Key': 'wrong'}):
                client = websocket.create_connection(base, timeout=3, origin='https://example.invalid', header=headers)
                try:
                    self.assertEqual(client.recv(), '')
                    self.assertIsNone(relay.controller)
                finally: client.shutdown()
            controller = websocket.create_connection(base, timeout=3, header={'X-DGLAB-Controller-Key': key})
            try: self.assertEqual(json.loads(controller.recv())['clientId'], key)
            finally: controller.shutdown()
        finally: relay.close()

    def test_normal_transport_authenticates_to_local_relay(self):
        import websocket
        from transport import V4Transport
        key = 'controller-key-' + 'c'*32
        relay = LanRelay(key, 0, '127.0.0.1').start()
        transport = V4Transport(lambda *args: None)
        peer = None
        try:
            base = f'ws://127.0.0.1:{relay.port}/v4'
            transport.connect(base, local_key=key)
            deadline = time.monotonic() + 3
            while not transport.connected and time.monotonic() < deadline: time.sleep(.01)
            self.assertTrue(transport.connected)
            peer = websocket.create_connection(base + '?tid=' + key, timeout=3)
            self.assertEqual(json.loads(peer.recv())['type'], 'hello')
            self.assertEqual(json.loads(peer.recv())['type'], 'controller_attached')
            self.assertEqual(json.loads(peer.recv())['data']['m'], 'devices.get')
        finally:
            if peer: peer.shutdown()
            transport.disconnect()
            if transport.thread: transport.thread.join(timeout=3)
            relay.close()
