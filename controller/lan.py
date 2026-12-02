"""Small V4-compatible LAN relay with a persistent, unguessable pairing key."""
import json
import hmac
import socket
import threading
import uuid
from urllib.parse import parse_qs, urlsplit


def local_addresses():
    addresses = set()
    try:
        addresses.update(info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except OSError:
        pass
    return sorted(ip for ip in addresses if not ip.startswith('127.') and not ip.startswith('169.254.'))


class LanRelay:
    def __init__(self, key, port=17322, host='0.0.0.0'):
        if not isinstance(key, str) or len(key) < 32:
            raise ValueError('局域网配对口令至少 32 字符')
        self.key, self.port, self.host = key, port, host
        self.lock = threading.RLock()
        self.controller = None
        self.peers = {}
        self.server = None

    def start(self):
        from websockets.sync.server import serve
        self.server = serve(self.handle, self.host, self.port, max_size=262144,
                            open_timeout=5, close_timeout=1, ping_interval=20, ping_timeout=10)
        self.port = self.server.socket.getsockname()[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    @staticmethod
    def send(ws, frame):
        ws.send(json.dumps(frame, ensure_ascii=False))

    def handle(self, ws):
        from websockets.exceptions import ConnectionClosed
        parts = urlsplit(ws.request.path)
        query = parse_qs(parts.query)
        controller = not query.get('tid') and ws.remote_address[0] in ('127.0.0.1', '::1')
        identity = self.key if controller else uuid.uuid4().hex
        registered = False
        try:
            with self.lock:
                if parts.path != '/v4':
                    ws.close(1008, 'V4 endpoint required')
                    return
                if controller:
                    keys = ws.request.headers.get_all('X-DGLAB-Controller-Key')
                    if len(keys) != 1 or not hmac.compare_digest(keys[0].encode('utf-8'), self.key.encode('utf-8')):
                        ws.close(1008, 'controller authentication required')
                        return
                    if self.controller is not None:
                        ws.close(1008, 'controller already connected')
                        return
                    self.controller = ws
                    registered = True
                    self.send(ws, {'type': 'hello', 'clientId': self.key})
                else:
                    if query.get('tid') != [self.key] or self.controller is None:
                        ws.close(1008, 'invalid pairing key or controller offline')
                        return
                    self.peers[identity] = ws
                    registered = True
                    self.send(ws, {'type': 'hello', 'clientId': identity})
                    self.send(ws, {'type': 'controller_attached', 'clientId': self.key})
                    self.send(self.controller, {'type': 'client_attached', 'clientId': identity})
            for raw in ws:
                frame = json.loads(raw)
                if not isinstance(frame, dict):
                    continue
                with self.lock:
                    if frame.get('type') == 'ping':
                        self.send(ws, {'type': 'pong', 'ts': frame.get('ts')})
                    elif frame.get('type') == 'message':
                        target = self.peers.get(frame.get('clientId')) if controller else self.controller
                        if target is not None and (controller or frame.get('clientId') == self.key):
                            self.send(target, {'type': 'message', 'clientId': self.key if controller else identity,
                                               'data': frame.get('data')})
        except (ConnectionClosed, ValueError, OSError):
            pass
        finally:
            # Close outside the lock: peer close handlers may need the same lock.
            peers = []
            with self.lock:
                if registered and controller and self.controller is ws:
                    self.controller = None
                    peers = list(self.peers.values())
                    self.peers.clear()
                elif registered and not controller:
                    self.peers.pop(identity, None)
                    if self.controller:
                        try:
                            self.send(self.controller, {'type': 'client_disconnected', 'clientId': identity})
                        except ConnectionClosed:
                            pass
            for peer in peers:
                try:
                    self.send(peer, {'type': 'controller_disconnected', 'clientId': self.key})
                    peer.close()
                except ConnectionClosed:
                    pass

    def close(self):
        if self.server:
            self.server.shutdown()
            with self.lock:
                sockets = list(self.peers.values()) + ([self.controller] if self.controller else [])
            for ws in sockets:
                try:
                    ws.close()
                except Exception:
                    pass
            self.server = None
