"""Offline wire test against a tiny local V4 APP simulator, never real hardware."""
import base64
import hashlib
import importlib.util
import json
import struct
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'controller'))
from transport import V4Transport


@unittest.skipUnless(importlib.util.find_spec('websocket'), 'install websocket-client to test the local wire transport')
class WireTests(unittest.TestCase):
    def test_discovery_output_and_stop_over_real_loopback_websocket(self):
        frames = []
        ready = threading.Event()
        received_stop = threading.Event()
        notifications = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                key = self.headers['Sec-WebSocket-Key']
                accept = base64.b64encode(hashlib.sha1((key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()).decode()
                self.send_response(101)
                self.send_header('Upgrade', 'websocket')
                self.send_header('Connection', 'Upgrade')
                self.send_header('Sec-WebSocket-Accept', accept)
                self.end_headers()
                self.connection.settimeout(4)

                def send(data, opcode=1):
                    body = json.dumps(data).encode() if opcode == 1 else b''
                    prefix = bytes([128 | opcode, len(body)]) if len(body) < 126 else bytes([128 | opcode, 126]) + struct.pack('!H', len(body))
                    self.wfile.write(prefix + body)
                    self.wfile.flush()

                send({'type': 'hello', 'clientId': 'controller'})
                send({'type': 'client_attached', 'clientId': 'phone'})
                while True:
                    prefix = self.rfile.read(2)
                    if not prefix:
                        break
                    opcode = prefix[0] & 15
                    length = prefix[1] & 127
                    if length == 126:
                        length = struct.unpack('!H', self.rfile.read(2))[0]
                    elif length == 127:
                        length = struct.unpack('!Q', self.rfile.read(8))[0]
                    mask = self.rfile.read(4) if prefix[1] & 128 else None
                    body = self.rfile.read(length)
                    if mask:
                        body = bytes(value ^ mask[i % 4] for i, value in enumerate(body))
                    if opcode == 8:
                        send({}, opcode=8)
                        break
                    if opcode != 1:
                        continue
                    frame = json.loads(body)
                    frames.append(frame)
                    request = frame['data']
                    result = {'devices': [{'slotId': 'negative', 'type': 'OVC_1', 'name': '模拟负鼠',
                                'slotState': {'hasDevice': True}}]} if request['m'] == 'devices.get' else {}
                    send({'type': 'message', 'clientId': 'phone', 'data': {'t': 'resp', 'reqId': request['reqId'], 'result': result}})
                    if len(frames) >= 6:
                        received_stop.set()

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        def notify(kind, value):
            notifications.append((kind, value))
            if kind == 'devices' and value:
                ready.set()
        client = V4Transport(notify)
        acknowledged = threading.Event()
        receive = client.receive
        def receive_and_signal(frame, url=''):
            receive(frame, url)
            if len(frames) >= 6 and not client.pending:
                acknowledged.set()
        client.receive = receive_and_signal
        try:
            client.connect(f'ws://127.0.0.1:{server.server_port}/v4')
            self.assertTrue(ready.wait(4), notifications)
            client.play(('phone', 'negative'), {'channel': 'B', 'intensity': 40, 'durationMs': 500}, 15)
            client.stop(('phone', 'negative'))
            self.assertTrue(received_stop.wait(4), notifications)
            # Server sending the final reply precedes the client consuming it.
            self.assertTrue(acknowledged.wait(4), notifications)
            self.assertEqual(frames[1]['data']['data']['v'], 15)
            self.assertEqual(frames[2]['data']['data']['c'], 1)
            self.assertEqual(frames[3]['data']['m'], 'device.op.clear')
            self.assertEqual(len(client.pending), 0)
            self.assertFalse(any(kind == 'error' for kind, _ in notifications), notifications)
        finally:
            client.disconnect()
            if client.thread:
                client.thread.join(timeout=3)
            server.shutdown()
            server.server_close()
