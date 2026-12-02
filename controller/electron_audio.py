"""Preview and export ordinary local media from a supported Electron package."""
from datetime import datetime
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
import wave

from henten import Asar, ORIGINAL, electron_content
from kurea_audio import assets

MEDIA = {'.wav':'audio/wav', '.mp3':'audio/mpeg', '.ogg':'audio/ogg', '.opus':'audio/ogg',
         '.flac':'audio/flac', '.m4a':'audio/mp4', '.aac':'audio/aac', '.webm':'audio/webm'}
GROUPS = {'se':'se', 'sfx':'se', 'effects':'se', 'fx':'se', 'voice':'voice', 'voices':'voice', 'dialogue':'voice',
          'bgm':'bgm', 'music':'bgm', 'bgs':'bgs', 'ambience':'bgs', 'me':'me'}
LIMIT = 128 * 1024 * 1024


def _kind(path):
    for part in reversed(path.parts[:-1]):
        if part.casefold() in GROUPS:
            return GROUPS[part.casefold()]
    found = re.match(r'^(voice|dialogue|bgm|music|bgs|sfx|se)[0-9_ -]', path.stem, re.I)
    return GROUPS[found[1].casefold()] if found else 'other'


def _entries(files, base=PurePosixPath('.')):
    for name, item in files.items():
        if not name or name != name.rstrip(' .') or any(c in name for c in '/\\:<>"|?*\x00'):
            continue
        path = base / name
        if isinstance(item.get('files'), dict):
            yield from _entries(item['files'], path)
        elif path.suffix.casefold() in MEDIA and 'offset' in item and not item.get('unpacked'):
            yield path


def _catalog(folder):
    root = Path(folder).resolve()
    if not electron_content(root):
        raise ValueError('请选择 Electron 游戏目录。')
    archive = root / 'resources' / ORIGINAL
    package = Asar(archive if archive.is_file() else root / 'resources/app.asar')
    entries = [(path, package) for path in _entries(package.files)]
    for directory in (root / 'audio', root / 'dist/audio', root / 'resources/app.asar.unpacked'):
        if directory.is_dir() and directory.resolve().is_relative_to(root):
            entries.extend((PurePosixPath(file.relative_to(root).as_posix()), file) for file in directory.rglob('*')
                           if file.suffix.casefold() in MEDIA and file.is_file() and file.resolve().is_relative_to(root))
    return entries


def _read(path, source):
    if isinstance(source, Asar):
        return source.read_bytes(str(path), LIMIT)
    if source.stat().st_size > LIMIT:
        raise ValueError('音频超过 128 MB。')
    return source.read_bytes()


def preview(folder, kind, name):
    hits = [(path, source) for path, source in _catalog(folder) if path.stem.casefold() == name.casefold()]
    labelled = [(path, source) for path, source in hits if _kind(path) == kind]
    hits = labelled or hits
    if not hits:
        raise FileNotFoundError(f'本地音频资源中未找到 {name}。')
    if len(hits) > 1:
        raise ValueError('找到多个同名音频，可导出后按原路径试听。')
    path, source = hits[0]
    return _read(path, source), MEDIA[path.suffix.casefold()]


def export_electron(folder, progress=None, cancel=None):
    entries = _catalog(folder)
    if not entries:
        raise ValueError('未找到可读取的本地音频资源。')
    root = Path(folder).resolve()
    parent = (root / 'DGLAB-RPG_可播放音频').resolve()
    if not parent.is_relative_to(root):
        raise ValueError('导出目录指向游戏目录之外。')
    parent.mkdir(exist_ok=True)
    output = parent / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    output.mkdir()
    good, bad = [], []
    _, decoder = assets()
    with tempfile.TemporaryDirectory(dir=output, prefix='.wav-') as temp:
        work = Path(temp)
        for index, (path, source) in enumerate(entries, 1):
            if cancel and cancel.is_set():
                break
            kind = _kind(path)
            item = {'name':path.stem, 'kind':kind, 'source':str(path)}
            staged = work / 'clip.wav'
            staged.unlink(missing_ok=True)
            try:
                audio = _read(path, source)
                if audio.startswith(b'RIFF') and audio[8:12] == b'WAVE':
                    staged.write_bytes(audio)
                else:
                    from runtime_deps import ensure_package
                    decoder = ensure_package('decoder') / 'vgmstream-cli.exe'
                    original = work / ('input' + path.suffix)
                    original.write_bytes(audio)
                    proc = subprocess.run([str(decoder), '-i', '-o', str(staged), str(original)], capture_output=True,
                                          timeout=90, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                    original.unlink(missing_ok=True)
                    if proc.returncode:
                        raise ValueError('无法将此媒体格式转换为 WAV。')
                with wave.open(str(staged), 'rb') as clip:
                    if not clip.getnframes():
                        raise ValueError('转换后的音频为空。')
                    duration = round(clip.getnframes() * 1000 / clip.getframerate())
                target = output / kind / str(path.with_suffix('.wav'))
                target.parent.mkdir(parents=True, exist_ok=True)
                number = 2
                while target.exists():
                    target = target.with_name(f'{path.stem}-{number}.wav')
                    number += 1
                staged.replace(target)
                good.append(dict(item, file=target.relative_to(output).as_posix(), bytes=target.stat().st_size, durationMs=duration))
            except (OSError, ValueError, EOFError, wave.Error, subprocess.TimeoutExpired) as error:
                bad.append(dict(item, error=str(error)))
            if progress and (index == 1 or index % 10 == 0 or index == len(entries)):
                progress({'done':index, 'total':len(entries), 'exported':len(good), 'failed':len(bad)})
    report = {'output':str(output), 'total':len(entries), 'exported':len(good), 'failed':len(bad),
              'cancelled':len(good)+len(bad)<len(entries), 'files':good, 'errors':bad}
    (output / '导出记录.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return report
