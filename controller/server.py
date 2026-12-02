import hmac
import json
import queue
import threading
import html
import re
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def start_server(port, token, events, rpg_tools=None):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(2)

        def log_message(self, *args):
            pass

        def reply(self, status, body):
            content = json.dumps(body, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            # Deployed NW.js games can have file:// (null) origins.
            self.send_header('Access-Control-Allow-Origin', '*')
            self.send_header('Content-Length', str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def do_POST(self):
            endpoint = self.path
            if self.headers.get('Host') != f'127.0.0.1:{self.server.server_port}' or endpoint not in ('/event', '/rpg') or (endpoint == '/rpg' and rpg_tools is None):
                self.reply(404, {'error': 'endpoint'})
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= (4*1024*1024 if endpoint == '/rpg' else 131072):
                    self.reply(413, {'error': 'size'})
                    return
                event = json.loads(self.rfile.read(length).decode('utf-8'))
                if not isinstance(event, dict) or not isinstance(event.get('token'), str) or not hmac.compare_digest(event['token'].encode('utf-8'), token.encode('utf-8')):
                    self.reply(403, {'error': 'token'})
                    return
                event.pop('token')
                if endpoint == '/rpg':
                    self.reply(200, rpg_tools.exchange(event))
                else:
                    events.put_nowait(('event', event))
                    self.reply(202, {'accepted': True})
            except queue.Full:
                self.reply(429, {'error': 'busy'})
            except (ValueError, UnicodeError):
                self.reply(400, {'error': 'json'})

        def do_GET(self):
            if self.headers.get('Host') != f'127.0.0.1:{self.server.server_port}':
                self.reply(404, {'error': 'host'})
                return
            preview = self.server.preview
            if not preview:
                self.reply(404, {'error': 'preview'})
                return
            nonce, data, mime, title = preview
            if self.path == '/listen/' + nonce:
                page = ('<!doctype html><meta charset="utf-8"><title>声音试听</title>'
                        '<meta name="referrer" content="no-referrer"><body style="font:18px sans-serif;padding:32px">'
                        '<h2>' + html.escape(title) + '</h2><p>本地试听；点击播放按钮。试听不触发振动。</p>'
                        '<audio controls autoplay src="/media/' + nonce + '" style="width:95%"></audio>').encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'text/html;charset=utf-8')
                self.send_header('Content-Length', str(len(page)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(page)
            elif self.path == '/media/' + nonce:
                start, end = 0, len(data) - 1
                requested = self.headers.get('Range')
                if requested:
                    match = re.fullmatch(r'bytes=(\d+)-(\d*)', requested)
                    if not match:
                        self.reply(416, {'error': 'range'})
                        return
                    start = int(match[1])
                    end = min(end, int(match[2])) if match[2] else end
                    if not 0 <= start <= end:
                        self.reply(416, {'error': 'range'})
                        return
                self.send_response(206 if requested else 200)
                self.send_header('Content-Type', mime)
                self.send_header('Accept-Ranges', 'bytes')
                self.send_header('Content-Length', str(end - start + 1))
                if requested:
                    self.send_header('Content-Range', f'bytes {start}-{end}/{len(data)}')
                self.end_headers()
                try:
                    self.wfile.write(data[start:end+1])
                except (BrokenPipeError, ConnectionResetError):
                    pass
            else:
                self.reply(404, {'error': 'preview'})

    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    server.preview = None
    def preview(data, mime, title):
        nonce = secrets.token_hex(24)
        server.preview = (nonce, data, mime, title)
        return f'http://127.0.0.1:{server.server_port}/listen/{nonce}'
    server.set_preview = preview
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
