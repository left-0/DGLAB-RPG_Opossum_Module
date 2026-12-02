"""Exercise the Unity playback hooks in the disposable Windows game copy."""
import json
import queue
from pathlib import Path
import secrets
import shutil
import subprocess
import sys

WORKSPACE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WORKSPACE / 'controller'))
from server import start_server
from yaku import il2cpp_content
from yaku_audio import yaku_content


def check(events):
    def for_clip(name, action=None):
        return [e for e in events if e['audioName'] == 'DGLAB_Probe_' + name
                and (action is None or e['audioAction'] == action)]

    for name, kind in [('SE', 'se'), ('Voice', 'voice')]:
        starts = for_clip(name, 'start')
        stops = for_clip(name, 'stop')
        assert len(starts) == 2, (name, starts)
        assert {e['audioKind'] for e in starts} == {kind}
        assert len({e['playbackId'] for e in starts}) == 2
        assert {e['playbackId'] for e in starts} == {e['playbackId'] for e in stops}

    loop = for_clip('Loop', 'start')
    replacement = for_clip('Replacement', 'start')
    assert len(loop) >= 3 and len(replacement) == 1, (loop, replacement)
    assert [e['loopIndex'] for e in loop] == list(range(len(loop)))
    assert {e['audioKind'] for e in loop + replacement} == {'bgm'}
    assert len({e['playbackId'] for e in loop}) == 1
    old_stop, = for_clip('Loop', 'stop')
    new_stop, = for_clip('Replacement', 'stop')
    assert old_stop['playbackId'] == loop[0]['playbackId']
    assert new_stop['playbackId'] == replacement[0]['playbackId']
    assert loop[-1]['eventId'] < old_stop['eventId'] < replacement[0]['eventId'] < new_stop['eventId']


def main():
    game, dll, report = (Path(arg).resolve() for arg in sys.argv[1:])
    if not game.name.startswith('DGLAB-Yaku-QA-'):
        raise ValueError('The smoke build requires an isolated DGLAB-Yaku-QA game copy.')
    mods = game / 'Mods'
    mods.mkdir(exist_ok=True)
    shutil.copy2(dll, mods / 'Dglab.Yaku.dll')
    index = mods / 'DGLAB-Yaku-index.json'
    if yaku_content(game):
        shutil.copy2(WORKSPACE / 'plugin/YakuAudio/audio-index.json', index)
    else:
        index.unlink(missing_ok=True)
    token = secrets.token_hex(32)
    received = queue.Queue()
    server = start_server(0, token, received)
    (mods / 'DGLAB-Yaku.config').write_text(f'{server.server_port}\n{token}\n', encoding='utf-8')
    try:
        data = il2cpp_content(game)
        with subprocess.Popen([str(game / (data.name[:-5] + '.exe')), '-screen-fullscreen', '0', '-screen-width', '640',
                               '-screen-height', '400', '-logFile', str(game / 'unity-smoke.log')], cwd=game,
                              startupinfo=subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW,
                                                                 wShowWindow=subprocess.SW_HIDE)) as process:
            try:
                assert process.wait(timeout=40) == 0, process.returncode
            except subprocess.TimeoutExpired:
                process.kill()
                raise
    finally:
        server.shutdown()
        server.server_close()
        events = []
        while not received.empty():
            events.append(received.get_nowait()[1])
        report.write_text(json.dumps(events, ensure_ascii=False, indent=2), encoding='utf-8')
    check(events)
    print(f'Verified live audio starts, replays, loop boundaries, clip switches and stops ({len(events)} events).')


if __name__ == '__main__':
    main()
