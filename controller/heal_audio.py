"""Read and decode Agnietta audio without starting the game."""
import base64
import ctypes
from datetime import datetime
from functools import cache
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import wave

from heal import heal_content, cocos_content
from kurea_audio import assets
from media import _valid_first_page


# PGMMV resource format from pgmm_decrypt, copyright (c) 2022 blluv, MIT.
# The notice is included in plugin/HealAudio/third_party.
_IV = bytes.fromhex('A047E93D230A4C62A744B1A4EE857FBA')


def _game_data(folder):
    data = heal_content(folder) or cocos_content(folder)
    if data is None or not data.resolve().is_relative_to(Path(folder).resolve()):
        raise ValueError('请选择 Pixel Game Maker MV 游戏目录。')
    return data


def _project_key(data):
    project = json.loads((data / 'data/info.json').read_text(encoding='utf-8-sig'))
    if not project.get('key'):
        return None
    try:
        encrypted = base64.b64decode(project['key'], validate=True)
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError('游戏音频密钥格式无效。') from error
    if len(encrypted) != 16:
        raise ValueError('此版游戏的音频封装密钥长度应为 16 字节。')
    a, b, c, d = (encrypted[offset:offset + 4] for offset in range(0, 16, 4))
    rotated = c[-1:] + c[:3] + d[1:] + d[:1] + a[-1:] + a[:3] + b[1:] + b[:1]
    return bytes(value ^ mask for value, mask in zip(rotated, _IV))


@cache
def _cipher():
    base = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]))
    folder = base / ('plugin/HealAudio/audio-runtime' if getattr(sys, 'frozen', False) else 'vendor/heal-audio-runtime')
    try:
        module = ctypes.CDLL(str(folder / 'dglab-heal-audio.dll'))
    except OSError as error:
        raise ValueError('无法加载音频解析组件，请使用完整的发布目录。') from error
    decrypt = module.dglab_decrypt_audio
    decrypt.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p]
    decrypt.restype = ctypes.c_int
    return decrypt


def _read_ogg(path, key):
    if path.stat().st_size > 128 * 1024 * 1024:
        raise ValueError('音频文件超过 128 MB。')
    data = path.read_bytes()
    if data.startswith(b'enc'):
        if key is None:
            raise ValueError('此 Ogg 文件需要游戏音频密钥。')
        if len(data) < 20 or (len(data) - 4) % 16 or data[3] > 15:
            raise ValueError('音频封装头无效。')
        payload = data[4:]
        length = len(payload) - data[3]
        length_bytes = length.to_bytes(8, 'little').rstrip(b'\0')
        subkey = bytes((left ^ right) or 1 for left, right in zip(key, length_bytes)) + key[len(length_bytes):]
        output = ctypes.create_string_buffer(len(payload))
        if not _cipher()(payload, output, len(payload), subkey, len(subkey), _IV):
            raise ValueError('音频封装解析失败。')
        data = output[:length]
    if not _valid_first_page(data):
        raise ValueError('解封装后的 Ogg 音频校验失败。')
    return data


def _vorbis_format(data):
    first_packet = 27 + data[26]
    header = data[first_packet:first_packet + 30]
    if len(header) != 30 or header[:7] != b'\x01vorbis':
        raise ValueError('音频缺少 Vorbis 标识头。')
    channels = header[11]
    rate = int.from_bytes(header[12:16], 'little')
    if not 1 <= channels <= 8 or not 8000 <= rate <= 192000:
        raise ValueError('音频的采样率或声道数无效。')
    stream = data[14:18]
    position = 0
    while position + 27 <= len(data) and data[position:position + 5] == b'OggS\0':
        start = position + 27
        end = start + data[position + 26]
        end += sum(data[start:end])
        if data[position + 5] & 4 and end == len(data) and data[position + 14:position + 18] == stream:
            frames = int.from_bytes(data[position + 6:position + 14], 'little')
            if 0 < frames <= rate * 86400:
                return channels, rate, frames
        position = end
    raise ValueError('音频缺少有效的 Ogg 结束页。')


def _decoder():
    from runtime_deps import ensure_package
    return ensure_package('decoder') / 'vgmstream-cli.exe'


def _decode_wav(source, key, decoder, work):
    data = _read_ogg(source, key)
    channels, rate, frames = _vorbis_format(data)
    if shutil.disk_usage(work).free < channels * frames * 2 + len(data) + 65536:
        raise ValueError('磁盘空间不足，无法写入此 WAV。')
    ogg = work / 'clip.ogg'
    wav = work / 'clip.wav'
    wav.unlink(missing_ok=True)
    ogg.write_bytes(data)
    process = subprocess.run([str(decoder), '-i', '-o', str(wav), str(ogg)], capture_output=True, timeout=90,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if process.returncode or not wav.is_file():
        raise ValueError('无法将 Vorbis 音频转换为 WAV。')
    with wave.open(str(wav), 'rb') as clip:
        if (clip.getnchannels() != channels or clip.getframerate() != rate or clip.getsampwidth() != 2
                or not clip.getnframes() or abs(clip.getnframes() - frames) > rate / 10):
            raise ValueError('转换后的 WAV 参数与原音频不符。')
        duration = round(clip.getnframes() * 1000 / rate)
    return wav, duration


def _audio_folder(data):
    audio = (data / 'audio').resolve()
    if not audio.is_relative_to(data.resolve()) or not audio.is_dir():
        raise ValueError('游戏的音频目录无效。')
    return audio


def _category(path):
    groups = (('voice', ('voice','dialogue')), ('bgm', ('bgm','music')), ('se', ('se','sfx','effect')))
    for part in (*reversed(path.parts[:-1]), path.stem):
        name = part.casefold()
        for kind, prefixes in groups:
            if name.startswith(prefixes):
                return kind
    return 'other'


def _sources(audio):
    return [file for file in sorted(audio.rglob('*.ogg')) if file.is_file() and file.resolve().is_relative_to(audio)]


def preview(folder, kind, name):
    data = _game_data(folder)
    stem = name[:-4] if name.casefold().endswith('.ogg') else name
    audio = _audio_folder(data)
    hits = [file for file in _sources(audio) if file.stem.casefold() == stem.casefold()]
    matching = [file for file in hits if _category(file.relative_to(audio)) == kind]
    hits = matching or hits
    if not hits:
        raise FileNotFoundError(f'当前游戏未找到 {kind}/{name}。')
    if len(hits) > 1:
        raise ValueError('有多个同名音频，请从导出后的目录按原路径试听。')
    with tempfile.TemporaryDirectory(prefix='dglab-heal-preview-') as temp:
        wav, _ = _decode_wav(hits[0], _project_key(data), _decoder(), Path(temp))
        return wav.read_bytes(), 'audio/wav'


def export_heal(folder, progress=None, cancel=None, *, parent=None):
    data = _game_data(folder)
    audio = _audio_folder(data)
    key = _project_key(data)
    decoder = _decoder()
    clips = [(path, _category(path.relative_to(audio))) for path in _sources(audio)]
    if not clips:
        raise ValueError('未找到可导出的游戏音频。')

    game = Path(folder).resolve()
    if parent is None:
        parent = (game / 'DGLAB-RPG_可播放音频').resolve()
        if not parent.is_relative_to(game):
            raise ValueError('导出目录指向游戏目录之外。')
    parent = Path(parent)
    parent.mkdir(exist_ok=True)
    output = parent / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    output.mkdir()
    for kind in dict.fromkeys(kind for _, kind in clips):
        (output / kind).mkdir()

    records, failures = [], []
    with tempfile.TemporaryDirectory(prefix='.convert-', dir=output) as temp:
        work = Path(temp)
        for index, (source, kind) in enumerate(clips, 1):
            if cancel and cancel.is_set():
                break
            item = {'name': source.stem, 'kind': kind, 'source': source.relative_to(game).as_posix()}
            target = output / kind / source.relative_to(audio).with_suffix('.wav')
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                wav, duration = _decode_wav(source, key, decoder, work)
                wav.replace(target)
                records.append(dict(item, file=target.relative_to(output).as_posix(), durationMs=duration,
                                    bytes=target.stat().st_size))
            except (OSError, ValueError, EOFError, wave.Error, subprocess.TimeoutExpired) as error:
                failures.append(dict(item, error=str(error)))
            if progress and (index == 1 or index % 10 == 0 or index == len(clips)):
                progress({'done': index, 'total': len(clips), 'exported': len(records), 'failed': len(failures)})
    report = {'output': str(output), 'total': len(clips), 'exported': len(records), 'failed': len(failures),
              'cancelled': len(records) + len(failures) < len(clips), 'files': records, 'errors': failures}
    (output / '导出记录.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return report
