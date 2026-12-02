"""Exercise generic audio in a real Electron runtime with a disposable app.asar."""
import hashlib
import io
import json
from pathlib import Path
import queue
import secrets
import struct
import subprocess
import sys
import wave

WORKSPACE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WORKSPACE / 'controller'))
from henten import install_henten, restore_henten, electron_executable
from server import start_server


def wav():
    content = io.BytesIO()
    with wave.open(content, 'wb') as writer:
        writer.setparams((1, 2, 22050, 0, 'NONE', ''))
        writer.writeframes(b'\x00\x00' * 13230)
    return content.getvalue()


def fixture(root):
    main = b'''const {app, BrowserWindow} = require('electron');
const path = require('node:path');
const fs = require('node:fs');
const log = message => fs.appendFileSync(path.join(process.resourcesPath,'audio-qa.log'),String(message)+'\\n');
app.commandLine.appendSwitch('autoplay-policy','no-user-gesture-required');
app.whenReady().then(() => {
  const win = new BrowserWindow({show:false,webPreferences:{backgroundThrottling:false}});
  log(process.versions.electron + ' ' + __dirname);
  win.webContents.on('console-message', (...args) => log(JSON.stringify(args.slice(0,4))));
  win.webContents.on('preload-error', (_event, script, error) => log(script+' '+error.stack));
  win.loadFile(path.join(__dirname,'index.html')).then(() => log('loaded '+win.webContents.getURL()), log);
  setTimeout(() => app.quit(), 6500);
});'''
    html = b'''<!doctype html><meta charset="utf-8"><script>
console.log('Audio fixture page');
const se = new Audio('audio/se/tap.wav');
se.muted = true;
se.loop = true;
se.play();
setTimeout(() => { se.pause(); se.currentTime = 0; se.loop = false; se.play(); }, 2000);
const ctx = new AudioContext();
const silent = ctx.createGain(); silent.gain.value = 0; silent.connect(ctx.destination);
function file(url) {
    return new Promise((resolve,reject) => {
        const xhr = new XMLHttpRequest(); xhr.open('GET',url); xhr.responseType='arraybuffer';
        xhr.onload = () => resolve(xhr.response); xhr.onerror = reject; xhr.send();
    });
}
async function start(url) {
    const node = ctx.createBufferSource(); node.loop = true;
    node.buffer = await ctx.decodeAudioData(await file(url));
    node.connect(silent); node.start(); return node;
}
(async () => {
    const first = await start('audio/voice/greeting.wav');
    setTimeout(async () => {
        first.stop(); const second = await start('audio/bgm/theme.wav');
        setTimeout(() => second.stop(), 1800);
    }, 1900);
})().catch(error => console.log(String(error)));
</script>'''
    files = {'package.json': b'{"name":"dglab-audio-demo","main":"main.cjs"}', 'main.cjs': main,
             'index.html': html, **{f'audio/{kind}/{name}.wav': wav() for kind, name in
                                   [('se','tap'), ('voice','greeting'), ('bgm','theme')]}}
    archive = root / 'resources/app.asar'
    archive.parent.mkdir(exist_ok=True)
    tree, offset = {}, 0
    for file, contents in files.items():
        *parts, name = file.split('/')
        node = tree
        for part in parts:
            node = node.setdefault(part, {'files': {}})['files']
        node[name] = {'size': len(contents), 'offset': str(offset)}
        offset += len(contents)
    metadata = json.dumps({'files': tree}, separators=(',', ':')).encode()
    padding = b'\0' * (-len(metadata) % 4)
    archive.write_bytes(struct.pack('<IIII', 4, 8 + len(metadata) + len(padding), 4 + len(metadata) + len(padding), len(metadata))
                        + metadata + padding + b''.join(files.values()))
    return archive


def main():
    root, report = (Path(path).resolve() for path in sys.argv[1:])
    assert root.name.startswith('DGLAB-Electron-QA-')
    exe = electron_executable(root) if (root / 'resources/app.asar').exists() else None
    if exe is None:
        source = next(file for file in root.glob('*.exe') if '変転' in file.name or file.name == 'ElectronAudioSample.exe')
        exe = root / 'ElectronAudioSample.exe'
        if source != exe:
            source.rename(exe)
    archive = fixture(root)
    digest = hashlib.sha256(archive.read_bytes()).digest()
    assert electron_executable(root) == exe
    received = queue.Queue()
    token = secrets.token_hex(24)
    server = start_server(0, token, received)
    try:
        install_henten(root, WORKSPACE / 'plugin/HentenAudio', server.server_port, token)
        subprocess.run([str(exe), f'--user-data-dir={root / "qa-user-data"}'], cwd=root, timeout=20, check=True,
                       startupinfo=subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW,
                                                          wShowWindow=subprocess.SW_HIDE))
    finally:
        server.shutdown()
        server.server_close()
        events = []
        while not received.empty():
            events.append(received.get_nowait()[1])
        report.write_text(json.dumps(events, ensure_ascii=False, indent=2), encoding='utf-8')
        restore_henten(root)
        assert hashlib.sha256(archive.read_bytes()).digest() == digest
    for kind in ('se','voice','bgm'):
        starts = [e for e in events if e['audioKind'] == kind and e['audioAction'] == 'start']
        assert len(starts) >= 2 and any(e['loopIndex'] > 0 for e in starts), (kind, starts)
        assert {e['playbackId'] for e in starts} == {e['playbackId'] for e in events if e['audioKind'] == kind and e['audioAction'] == 'stop'}
    assert len({e['playbackId'] for e in events if e['audioKind'] == 'se'}) == 2
    from media import read_audio
    from audio_export import export_game_audio
    assert read_audio(root, 'voice', 'greeting') == (wav(), 'audio/wav')
    export = export_game_audio(root)
    assert export['exported'] == 3 and {item['kind'] for item in export['files']} == {'se','voice','bgm'}
    print(f'Generic Electron audio played, looped, replayed and stopped across three categories ({len(events)} events).')


if __name__ == '__main__':
    main()
