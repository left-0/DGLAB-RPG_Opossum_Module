"""Check a fresh isolated controller and simulated APP; never send device operations."""
import argparse
import json
import sys
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / 'controller'))
from transport import V4Transport

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--url', default='wss://trex.dungeon-lab.cn/v4')
parser.add_argument('--report', type=Path)
args = parser.parse_args()

import websocket
paired = threading.Event()
attached = threading.Event()
notices = []
def notify(kind, value):
    notices.append((kind, value))
    if kind == 'pair' and value:
        paired.set()
    if kind == 'status' and value.startswith('手机 APP 已接入'):
        attached.set()

client = V4Transport(notify)
peer = None
started = time.monotonic()
report = {'endpoint': args.url, 'physicalDeviceAccessed': False, 'deviceOperationsSent': False}
try:
    client.connect(args.url)
    if not paired.wait(8):
        raise RuntimeError('等待中继 hello 超时：' + '; '.join(str(v) for k, v in notices if k == 'error'))
    nested = parse_qs(urlsplit(client.pairing_url).query)['url'][0]
    assert urlsplit(nested).path == urlsplit(args.url).path
    peer = websocket.create_connection(nested, timeout=6)
    frames = [json.loads(peer.recv()), json.loads(peer.recv())]
    assert {f['type'] for f in frames} == {'hello', 'controller_attached'}
    assert attached.wait(3)
    request = json.loads(peer.recv())
    assert request['type'] == 'message' and request['data']['m'] == 'devices.get'
    peer.send(json.dumps({'type': 'message', 'clientId': frames[1]['clientId'],
                         'data': {'t': 'resp', 'reqId': request['data']['reqId'], 'result': {'devices': []}}}))
    report.update(ok=True, controllerHello=True, generatedQRCodeAddressPaired=True,
                  appAttached=True, deviceDiscoveryRequest=True, elapsedSeconds=round(time.monotonic()-started, 2))
except Exception as error:
    report.update(ok=False, error=str(error))
finally:
    if peer:
        peer.close()
    client.disconnect()
    if client.thread:
        client.thread.join(timeout=2)
if args.report:
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(report, ensure_ascii=False))
raise SystemExit(0 if report.get('ok') else 1)
