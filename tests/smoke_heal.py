"""Collect actual Cocos audio events from the isolated Windows game copy."""
import argparse
import json
from pathlib import Path
import queue
import secrets
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'controller'))
from heal import install_heal
from server import start_server


def check(events):
    def clip(name, action):
        return [event for event in events if event['audioName'] == name and event['audioAction'] == action]

    for name, kind in [('se005', 'se'), ('voice001', 'voice')]:
        started = clip(name, 'start')
        assert len(started) == 2, (name, started)
        assert {e['audioKind'] for e in started} == {kind}
        ids = {e['playbackId'] for e in started}
        assert len(ids) == 2 and {e['playbackId'] for e in clip(name, 'stop')} == ids
    rounds = clip('se012', 'start')
    assert len(rounds) >= 3, rounds
    assert [e['loopIndex'] for e in rounds] == list(range(len(rounds)))
    assert len({e['playbackId'] for e in rounds}) == 1
    ended, = clip('se012', 'stop')
    assert ended['playbackId'] == rounds[0]['playbackId']
    old_start, = clip('bgm002', 'start')
    old_stop, = clip('bgm002', 'stop')
    new_start, = clip('bgm003', 'start')
    new_stop, = clip('bgm003', 'stop')
    assert old_start['eventId'] < old_stop['eventId'] < new_start['eventId'] < new_stop['eventId']
    assert old_start['audioKind'] == new_start['audioKind'] == 'bgm'
    assert all(event['durationMs'] > 0 for event in events if event['audioAction'] == 'start')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('game', type=Path)
    parser.add_argument('runtime', type=Path)
    parser.add_argument('report', type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--startup', action='store_true')
    mode.add_argument('--title-loop', action='store_true')
    args = parser.parse_args()
    root = args.game.resolve()
    if not root.name.startswith('DGLAB-Heal-QA-'):
        raise ValueError('This test requires an isolated DGLAB-Heal-QA game folder.')
    token = secrets.token_hex(24)
    incoming = queue.Queue()
    server = start_server(0, token, incoming)
    events = []
    process = None
    try:
        launcher = install_heal(root, args.runtime.resolve(), server.server_port, token)
        process = subprocess.Popen([str(launcher)], cwd=root, startupinfo=subprocess.STARTUPINFO(
            dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=subprocess.SW_HIDE))
        end = time.monotonic() + (155 if args.title_loop else 65)
        first_music = True
        while time.monotonic() < end:
            try:
                event = incoming.get(timeout=.2)[1]
                events.append(event)
                if args.title_loop and first_music and event['audioKind'] == 'bgm':
                    first_music = False
                    print(f'Title music {event["audioName"]} started, duration {event["durationMs"]} ms.', flush=True)
            except queue.Empty:
                pass
            if args.startup and any(e['audioKind'] == 'bgm' for e in events):
                break
            if args.title_loop and any(e['audioKind'] == 'bgm' and e['loopIndex'] > 0 for e in events):
                break
            if process.poll() is not None:
                if process.returncode != 0:
                    raise RuntimeError(f'Game returned Windows status {process.returncode:#x}')
                break
    finally:
        if process and process.poll() is None:
            process.terminate()
            process.wait(5)
        server.shutdown()
        server.server_close()
        while not incoming.empty():
            events.append(incoming.get_nowait()[1])
        args.report.write_text(json.dumps(events, ensure_ascii=False, indent=2), encoding='utf-8')
    if args.title_loop:
        cycle = next(e for e in events if e['audioKind'] == 'bgm' and e['loopIndex'] > 0)
        assert any(e['audioName'] == cycle['audioName'] and e['playbackId'] == cycle['playbackId']
                   and e['loopIndex'] == 0 for e in events[:events.index(cycle)])
    elif args.startup:
        assert any(e['audioKind'] == 'bgm' for e in events), events
    else:
        assert process.returncode == 0, 'Smoke game did not finish'
        check(events)
    print(f'Verified {len(events)} live playback events from the Cocos game.')


if __name__ == '__main__':
    main()
