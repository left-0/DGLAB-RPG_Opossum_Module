"""Read-only MV/MZ audio decoding, including omitted keys and MZ extensions."""
import json
import struct
from pathlib import Path
from urllib.parse import unquote
from features import game_content

HEADER = bytes.fromhex('5250474d560000000003010000000000')
SUFFIXES = ('.ogg', '.ogg_', '.rpgmvo', '.m4a', '.m4a_', '.rpgmvm', '.wav', '.mp3', '')
OGG_PAGE_HEADER_SIZE = 27
MAX_OGG_SEGMENTS = 255


def _ogg_crc(page):
    crc = 0
    for value in page:
        crc ^= value << 24
        for _ in range(8):
            crc = ((crc << 1) ^ (0x04c11db7 if crc & 0x80000000 else 0)) & 0xffffffff
    return crc


def _valid_first_page(data):
    if len(data) < 27 or data[:6] != b'OggS\x00\x02':
        return False
    count = data[26]
    if len(data) < 27 + count:
        return False
    length = 27 + count + sum(data[27:27+count])
    if len(data) < length:
        return False
    page = bytearray(data[:length])
    expected = int.from_bytes(page[22:26], 'little')
    page[22:26] = bytes(4)
    return _ogg_crc(page) == expected


def _restore_ogg_header(encrypted):
    # The Ogg stream serial is repeated in subsequent unencrypted page headers.
    # Reconstruct only the encrypted first 16 bytes, and require a valid page CRC.
    pos = encrypted.find(b'OggS', 16)
    for _ in range(32):
        if pos < 0 or pos + 27 > len(encrypted):
            break
        serial = encrypted[pos+14:pos+18]
        head = b'OggS\x00\x02' + bytes(8) + serial[:2]
        result = head + encrypted[16:]
        if result[14:18] == serial and _valid_first_page(result):
            return head
        pos = encrypted.find(b'OggS', pos+4)
    return None


def decode_audio(data, key_hex=''):
    if not data.startswith(HEADER):
        if data.startswith((b'OggS', b'RIFF', b'ID3')) or data[4:8] == b'ftyp' or data[:2] in (b'\xff\xfb', b'\xff\xf3'):
            return data
        raise ValueError('音频文件头无法识别')
    if len(data) < 48:
        raise ValueError('加密音频文件过短')
    encrypted = data[len(HEADER):]
    try:
        key = bytes.fromhex(key_hex)
    except (ValueError, TypeError):
        key = b''
    if len(key) == 16:
        result = bytes(b ^ k for b, k in zip(encrypted[:16], key)) + encrypted[16:]
        if result.startswith(b'OggS') or result[4:8] == b'ftyp':
            return result
    head = _restore_ogg_header(encrypted)
    if head is not None:
        return head + encrypted[16:]
    raise ValueError('无法验证音频密钥或加密格式；原文件未修改')


def read_audio(folder, kind, name, *, observed_duration=None):
    if kind not in ('se', 'bgs', 'bgm', 'me', 'voice', 'other') or not isinstance(name, str):
        raise ValueError('音频类别或名称无效')
    from kawagoe import kawagoe_content
    if kawagoe_content(folder):
        from kawagoe_audio import preview_playback
        return preview_playback(folder, kind, name)
    from rgss3 import rgss3_content
    if rgss3_content(folder):
        from rgss3_audio import preview_playback
        return preview_playback(folder, kind, name)
    from nscripter_audio import nscripter_content, preview_playback as preview_nscripter
    if nscripter_content(folder):
        return preview_nscripter(folder, kind, name)
    from heal import heal_content, cocos_content
    if heal_content(folder) or cocos_content(folder):
        from heal_audio import preview
        return preview(folder, kind, name)
    from kurea import kurea_content
    from unity_audio import is_mg, is_single, unity_content
    unity = unity_content(folder)
    if is_single(unity):
        from single_audio import preview_playback
        return preview_playback(folder, kind, name, observed_duration)
    if kurea_content(folder) or is_mg(unity):
        from kurea_audio import preview
        return preview(folder,kind,name,observed_duration)
    from yaku_audio import yaku_content, preview_playback
    if yaku_content(folder):
        return preview_playback(folder,kind,name,observed_duration)
    from henten import henten_content, electron_content
    if not henten_content(folder) and electron_content(folder):
        from electron_audio import preview
        return preview(folder, kind, name)
    from yaku import il2cpp_content
    if il2cpp_content(folder):
        raise ValueError('这个 Unity IL2CPP 游戏仍需音频资源索引才能试听。')
    content = game_content(folder)
    if kind == 'other':
        roots = [content / 'audio']
    elif kind == 'voice':
        roots = [content / 'audio' / 'voice', content / 'voice']
    else:
        roots = [content / 'audio' / kind]
    for root in roots:
        try: return _read_from_root(content, root.resolve(), name)
        except FileNotFoundError: pass
    raise FileNotFoundError('当前游戏未找到该音频（已检查根目录/www 及 MV/MZ 文件后缀）：'+name)


def _read_from_root(content, root, name):
    candidates = list(dict.fromkeys([name, unquote(name)]))
    for candidate in candidates:
        candidate = candidate.replace('\\', '/')
        if any(part in ('', '.', '..') for part in candidate.split('/')) or ':' in candidate:
            raise ValueError('音频名称不能包含绝对路径或上级目录')
        stem = candidate
        for suffix in SUFFIXES[:-1]:
            if stem.lower().endswith(suffix):
                stem = stem[:-len(suffix)]
                break
        for suffix in SUFFIXES:
            path = (root / (stem+suffix)).resolve()
            if not path.is_relative_to(root):
                raise ValueError('音频路径超出当前游戏目录')
            if not path.is_file():
                continue
            if path.stat().st_size > 128*1024*1024:
                raise ValueError('音频超过 128 MB')
            raw = path.read_bytes()
            data = decode_audio(raw, audio_key(content) if raw.startswith(HEADER) else '')
            mime = 'audio/ogg' if data.startswith(b'OggS') else 'audio/wav' if data.startswith(b'RIFF') else 'audio/mp4' if data[4:8] == b'ftyp' else 'audio/mpeg'
            return data, mime
    raise FileNotFoundError(name)


def audio_key(content, files=None):
    """Read the game audio key or recover it from a CRC-verified Ogg header."""
    try:
        settings = json.loads((content/'data/System.json').read_text(encoding='utf-8-sig'))
        key = settings.get('encryptionKey', '') if isinstance(settings, dict) else ''
        if isinstance(key, str) and len(bytes.fromhex(key)) == 16:
            return key
    except (OSError, ValueError):
        pass  # Some games encrypt the database independently of their audio.

    if files is None:
        files = (file for root in (content/'audio', content/'voice')
                 for file in root.rglob('*') if file.is_file() and file.resolve().is_relative_to(root.resolve()))
    for file in files:
        if file.suffix.lower() not in ('.ogg', '.ogg_', '.rpgmvo', ''):
            continue
        try:
            with file.open('rb') as stream:
                if stream.read(len(HEADER)) != HEADER:
                    continue
                # One maximal Ogg page plus the start of the next page.
                prefix = stream.read(2 * OGG_PAGE_HEADER_SIZE + MAX_OGG_SEGMENTS * (1 + MAX_OGG_SEGMENTS))
        except OSError:
            continue
        head = _restore_ogg_header(prefix)
        if head is not None:
            return bytes(original ^ encrypted for original, encrypted in zip(head, prefix)).hex()
    return ''


def duration_ms(data):
    if data.startswith(b'OggS'):
        vorbis = data.find(b'\x01vorbis')
        opus = data.find(b'OpusHead')
        rate = int.from_bytes(data[vorbis+12:vorbis+16], 'little') if vorbis >= 0 else 48000 if opus >= 0 else 0
        skip = int.from_bytes(data[opus+10:opus+12], 'little') if opus >= 0 else 0
        pos = data.rfind(b'OggS')
        if rate and pos >= 0 and pos+14 <= len(data):
            samples = int.from_bytes(data[pos+6:pos+14], 'little')
            if samples < 2**63:
                return max(100, round((samples-skip)*1000/rate))
    if data.startswith(b'RIFF'):
        import io, wave
        with wave.open(io.BytesIO(data)) as stream:
            return round(stream.getnframes()*1000/stream.getframerate())
    if data[4:8] == b'ftyp':
        pos = data.find(b'mvhd')
        if pos >= 0:
            version = data[pos+4]
            offset = pos + (24 if version else 16)
            scale = int.from_bytes(data[offset:offset+4], 'big')
            length = int.from_bytes(data[offset+4:offset+(12 if version else 8)], 'big')
            if scale:
                return round(length*1000/scale)
    raise ValueError('暂无法读取该音频时长；请填写毫秒时长')


def read_duration(folder, kind, name):
    return duration_ms(read_audio(folder, kind, name)[0])
