"""Read the verified Single By Choice AudioClips without a Unity runtime."""
from functools import lru_cache
import hashlib
import json
import lzma
from pathlib import Path
import tempfile

from kurea_audio import assets, decode_payload, export_indexed_audio, find_clip
from unity_audio import is_single, unity_content

CATEGORIES = {'bgm':'背景音乐', 'bgs':'环境音', 'se':'音效', 'voice':'语音', 'other':'其他'}


@lru_cache(maxsize=1)
def _index(path):
    return json.loads(path.read_text(encoding='utf-8'))['clips']


def catalogue(folder):
    root = unity_content(folder)
    if not is_single(root):
        raise ValueError('没有找到《Single By Choice》的游戏目录。')
    return root, _index(assets()[0].parent.parent/'UnityAudio/single-audio-index.json')


def decompress(raw, size, mode):
    if mode == 0:
        output = raw
    elif mode == 1:
        if len(raw)<5:
            raise ValueError('UnityFS LZMA 区块不完整。')
        properties, dictionary = raw[0], int.from_bytes(raw[1:5], 'little')
        pb, remainder = divmod(properties, 45)
        lp, lc = divmod(remainder, 9)
        if not 0<dictionary<=64*1024**2 or pb>4 or lc+lp>4:
            raise ValueError('UnityFS LZMA 参数无效。')
        filters = [{'id':lzma.FILTER_LZMA1,'dict_size':dictionary,'lc':lc,'lp':lp,'pb':pb}]
        output = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filters).decompress(raw[5:], max_length=size+1)
    elif mode in (2, 3):
        import lz4.block
        output = lz4.block.decompress(raw, uncompressed_size=size)
    else:
        raise ValueError('未知的 UnityFS 音频压缩方式。')
    if len(output) != size:
        raise ValueError('UnityFS 音频区块长度不符。')
    return output


def read_payload(root, clip):
    source = (root/clip['source']).resolve()
    if not source.is_relative_to(root):
        raise ValueError('Unity 音频路径超出游戏目录。')
    parts = []
    with source.open('rb') as stream:
        for start, stored, expanded, mode, offset, length in clip['blocks']:
            stream.seek(start)
            raw = stream.read(stored)
            if len(raw) != stored:
                raise ValueError('Unity 音频资源已截断。')
            try:
                block = decompress(raw, expanded, mode)
            except Exception as error:
                raise ValueError('Unity 音频资源与当前索引不符。') from error
            parts.append(block[offset:offset+length])
    payload = b''.join(parts)
    if hashlib.sha256(payload).hexdigest() != clip['sha256']:
        raise ValueError('Unity 音频内容与当前索引不符。')
    return payload


def _decode(root, clip, output, scratch):
    return decode_payload(read_payload(root, clip), clip['durationMs'], output, scratch)


def entries(folder):
    _, clips = catalogue(folder)
    return [dict(clip, kind=clip['kinds'][0]) for clip in clips]


def _preview(root, clip):
    with tempfile.TemporaryDirectory(prefix='dglab-single-audio-') as temp:
        return _decode(root, clip, None, Path(temp)), 'audio/wav'


def preview(folder, identity):
    root, clips = catalogue(folder)
    clip = next((entry for entry in clips if entry['id']==identity), None)
    if clip is None:
        raise FileNotFoundError('未找到所选音频。')
    return _preview(root, clip)


def preview_playback(folder, kind, name, duration_ms=None):
    root, clips = catalogue(folder)
    try:
        clip = find_clip(clips, kind, name, duration_ms)
    except FileNotFoundError:
        matching = [row for row in clips if row['name'].casefold()==name.casefold()]
        if len(matching)!=1:
            raise
        clip = matching[0]
    return _preview(root, clip)


def export_single(folder, progress=None, cancel=None, *, parent=None):
    root, clips = catalogue(folder)
    return export_indexed_audio(folder, clips, lambda clip, output, scratch: _decode(root, clip, output, scratch),
                                progress, cancel, parent=parent)
