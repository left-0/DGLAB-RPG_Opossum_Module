"""Offline native Lilitales smoke test using copies of the supplied game."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

base = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(base/'controller'))
from media import duration_ms
from nscripter_audio import catalogue
from nscripter_live import BRIDGE, EXE, SOURCES, XOR, NsPlayback, install_nscripter, restore_nscripter


def launch(folder):
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    return subprocess.Popen([str(folder/EXE)], cwd=folder, startupinfo=info)


def exercise(folder, timeout, wait_until):
    reader = NsPlayback(folder)
    native = launch(folder)
    events = []
    try:
        deadline = time.monotonic()+timeout
        while time.monotonic() < deadline:
            events.extend(reader.poll())
            if wait_until(events):
                return events
            if native.poll() is not None:
                break
            time.sleep(0.035)
        log = folder/BRIDGE/'audio.tsv'
        raise AssertionError((native.poll(), events[-8:], log.read_bytes()[:300] if log.is_file() else None))
    finally:
        if native.poll() is None:
            native.terminate()
            native.wait(timeout=5)


def main(original):
    source_hashes = {name: hashlib.sha256((original/name).read_bytes()).hexdigest() for name in SOURCES}
    root = base/'build'
    plugin = base/'plugin/NscripterAudio.lua'
    with tempfile.TemporaryDirectory(prefix='091-lilitales-', dir=root) as temp:
        work = Path(temp)
        real = work/'real'
        real.mkdir()
        for source in original.iterdir():
            if source.is_file() and source.suffix not in ('.zip', '.txt'):
                shutil.copy2(source, real/source.name)
        shutil.copytree(original/'dll', real/'dll')
        before = [(real/name).read_bytes() for name in SOURCES]
        install_nscripter(real, plugin)
        script_file = real/'nscript.dat'
        patched = script_file.read_bytes()
        assert len(patched) == len(before[0])
        # Bypass the two cold-start click prompts in the isolated copy only.
        boot = b'if %logo_flag   = 0 gosub *logo'.translate(XOR)
        assert patched.count(boot) == 1
        script_file.write_bytes(patched.replace(boot,b';'.translate(XOR)+boot[1:],1))
        try:
            events = exercise(real, 16, lambda events: any(event['audioKind']=='bgm' for event in events))
        finally:
            script_file.write_bytes(patched)
        restore_nscripter(real)
        assert [(real/name).read_bytes() for name in SOURCES] == before

        fixture = work/'commands'
        fixture.mkdir()
        shutil.copy2(real/EXE, fixture/EXE)
        shutil.copytree(real/'dll', fixture/'dll')
        state = fixture/BRIDGE
        state.mkdir()
        available = catalogue(original)
        choices = {}
        for kind, identity in [('bgm','bgm/airi.ogg'), ('voice','av/a101.ogg')]:
            choices[identity] = available[identity].read()[0]
        short, audio = min(((identity, clip.read()[0]) for identity, clip in available.items() if clip.kind=='se'),
                           key=lambda row: duration_ms(row[1]))
        choices[short] = audio
        header = b''.join(b'"'+name.replace('/','\\').encode('ascii')+b'"'+len(data).to_bytes(4,'little')
                          for name,data in choices.items())+b'e'
        (fixture/'00.ns2').write_bytes((len(header)+4).to_bytes(4,'little')+header+b''.join(choices.values()))
        for name, data in choices.items():
            path = fixture/name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
        clip = short.replace('/','\\')
        script = (';mode800\r\n*define\r\ngame\r\n*start\r\nwait 400\r\nglbm "bgm\\airi.ogg"\r\n'
                  'dwave 2,"av\\a101.ogg"\r\n'
                  f'dwaveloop 1,"{clip}"\r\nwait 1400\r\ndwavestop 1\r\n'
                  f'dwave 1,"{clip}"\r\nwait 250\r\nglbmstop\r\nwait 200\r\nend\r\n')
        (fixture/'0.txt').write_bytes(script.encode('ascii'))
        shutil.copy2(plugin, fixture/'system.lua')
        fixture_events = exercise(fixture, 12, lambda rows: (any(row.get('loopIndex') for row in rows) and
                                  any(row['audioAction']=='stop' and row['audioKind']=='bgm' for row in rows)))
        starts = [row for row in fixture_events if row['audioAction']=='start']
        assert {row['audioKind'] for row in starts} == {'se','voice','bgm'}
        assert len({row['playbackId'] for row in starts if row['audioKind']=='se'}) >= 2
        assert any(row['audioAction']=='stop' and row['audioKind']=='se' for row in fixture_events)
        assert source_hashes == {name:hashlib.sha256((original/name).read_bytes()).hexdigest() for name in SOURCES}
        print(json.dumps(dict(realGame=events, fixture=fixture_events), ensure_ascii=False))


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())
