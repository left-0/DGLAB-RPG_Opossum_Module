"""Bounded, read-only Debonosu PAK audio access.

Format reference: GARbro ArcFormats/Debonosu/ArcPAK.cs by morkt.
The independent parser below follows its documented raw-DEFLATE directory layout.
"""
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
import io
import json
from pathlib import Path, PurePosixPath
import struct
import zlib

CATEGORIES = {'se': 'SE', 'voice': '语音', 'bgm': 'BGM'}
MAX_CLIP = 128 * 1024 * 1024


def _inflate(raw, size):
    if not 0 <= size <= MAX_CLIP:
        raise ValueError('PAK 条目长度超出限制。')
    decoder = zlib.decompressobj(-15)
    result = decoder.decompress(raw, size+1)
    if len(result) != size or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
        raise ValueError('PAK 解压长度或压缩流校验失败。')
    return result


@dataclass(frozen=True)
class Asset:
    archive: Path
    source: str
    kind: str
    offset: int
    packed: int
    size: int
    signature: tuple

    @property
    def name(self):
        return PurePosixPath(self.source).stem

    def read(self):
        if _signature(self.archive) != self.signature:
            raise ValueError('PAK 文件在扫描后发生变化，请重新打开音频库。')
        if self.packed > MAX_CLIP:
            raise ValueError('PAK 音频过大。')
        with self.archive.open('rb') as stream:
            stream.seek(self.offset)
            data = stream.read(self.packed)
        if len(data) != self.packed:
            raise ValueError('PAK 音频不完整。')
        return _inflate(data, self.size)


def _signature(path):
    stat = path.stat()
    return str(path.resolve()), stat.st_size, stat.st_mtime_ns


@lru_cache(maxsize=24)
def _index(signature, kind):
    filename, length, _ = signature
    archive = Path(filename)
    with archive.open('rb') as stream:
        header = stream.read(40)
        if len(header) != 40 or header[:4] != b'PAK\x00' or header[10:12] != b'\x00\x00':
            raise ValueError('未识别的 PAK 文件头。')
        start = struct.unpack_from('<H', header, 4)[0]
        if not 12 <= start <= length-24:
            raise ValueError('PAK 索引位置无效。')
        stream.seek(start)
        info, count, size, packed = struct.unpack('<I4xIII', stream.read(20))
        if not 20 <= info <= 4096 or not 0 < count <= 100000 or not 0 < packed <= 16*1024**2 or size > 32*1024**2:
            raise ValueError('PAK 索引信息超出限制。')
        base = start+info+packed
        if base > length:
            raise ValueError('PAK 索引已截断。')
        stream.seek(start+info)
        directory = io.BytesIO(_inflate(stream.read(packed), size))
    assets = []
    seen = set()

    def read_exact(size):
        value = directory.read(size)
        if len(value) != size:
            raise ValueError('PAK 目录不完整。')
        return value

    def walk(count, parent=(), depth=0):
        if depth > 16 or count > 100000 or len(assets)+count > 100000:
            raise ValueError('PAK 目录层级或条目数量过多。')
        for _ in range(count):
            offset, unpacked, stored, flags = struct.unpack('<QQQI', read_exact(28))
            read_exact(24)
            name = bytearray()
            while True:
                byte = read_exact(1)
                if byte == b'\x00':
                    break
                name.extend(byte)
                if len(name) > 4096:
                    raise ValueError('PAK 文件名过长。')
            decoded = name.decode('cp932').replace('\\', '/')
            parts = tuple(decoded.split('/'))
            if ':' in decoded or any(part in ('', '.', '..') for part in parts):
                raise ValueError('PAK 文件名包含非法路径。')
            path = (*parent, *parts)
            if flags & 16:
                walk(unpacked, path, depth+1)
                continue
            if unpacked > MAX_CLIP or stored > MAX_CLIP or base+offset+stored > length:
                raise ValueError('PAK 音频边界无效。')
            source = '/'.join(path)
            if source.casefold() in seen:
                raise ValueError('PAK 目录包含重复文件名。')
            seen.add(source.casefold())
            if PurePosixPath(source).suffix.casefold() in ('.ogg', '.wav', '.mp3'):
                assets.append(Asset(archive, source, kind, base+offset, stored, unpacked, signature))
    walk(count)
    if directory.tell() != size:
        raise ValueError('PAK 索引结尾包含未识别内容。')
    return tuple(assets)


def assets(folder):
    root = Path(folder).resolve()
    return (*_index(_signature(root/'sound.pak'), 'se'), *_index(_signature(root/'voice.pak'), 'voice'))


@lru_cache(maxsize=8)
def _lookup(sound_signature, voice_signature):
    result = {}
    for asset in (*_index(sound_signature, 'se'), *_index(voice_signature, 'voice')):
        key = (asset.kind, asset.name.casefold())
        if key in result:
            raise ValueError('PAK 中有多个同名音频，无法唯一匹配。')
        result[key] = asset
    return result


def find_asset(folder, kind, name):
    root = Path(folder).resolve()
    index = _lookup(_signature(root/'sound.pak'), _signature(root/'voice.pak'))
    stem = PurePosixPath(name.replace('\\', '/')).stem.casefold()
    candidates = [stem]
    if kind == 'se' and stem.isdecimal():
        candidates = [f'se{int(stem):03}']
    found = [index[(kind, key)] for key in candidates if (kind, key) in index]
    if len(set(found)) != 1:
        raise FileNotFoundError('PAK 中未找到唯一的音频 '+kind+'/'+name)
    return found[0]


@lru_cache(maxsize=8192)
def _asset_duration(asset, signature):
    from media import duration_ms
    data = asset.read()
    if data.startswith(b'OggS'):
        vorbis = data.find(b'\x01vorbis')
        last = data.rfind(b'OggS')
        if vorbis >= 0 and last >= 0:
            rate = int.from_bytes(data[vorbis+12:vorbis+16], 'little')
            samples = int.from_bytes(data[last+6:last+14], 'little')
            if rate and 0 < samples < 2**63:
                return max(1, round(samples*1000/rate))
    return duration_ms(data)


def asset_duration(asset):
    return _asset_duration(asset, _signature(asset.archive))


def preview_playback(folder, kind, name):
    if kind == 'bgm':
        from media import _read_from_root
        root = Path(folder).resolve()
        return _read_from_root(root, root/'music', name)
    asset = find_asset(folder, kind, name)
    data = asset.read()
    return data, 'audio/ogg' if data.startswith(b'OggS') else 'audio/wav' if data.startswith(b'RIFF') else 'audio/mpeg'


def entries(folder):
    root = Path(folder).resolve()
    rows = [dict(id=asset.kind+'/'+asset.source, kind=asset.kind, name=asset.name,
                 source=asset.source, durationMs=asset_duration(asset)) for asset in assets(root)]
    from rgss3_audio import _duration
    for path in sorted((root/'music').glob('*.wav')):
        if path.resolve().is_relative_to(root):
            rows.append(dict(id='bgm/'+path.name, kind='bgm', name=path.stem,
                             source='music/'+path.name, durationMs=_duration(path)))
    return rows


def preview(folder, identity):
    kind, name = identity.split('/', 1)
    return preview_playback(folder, kind, name)


def export_kawagoe(folder, progress=None, cancel=None, *, parent=None):
    root = Path(folder).resolve()
    if parent is None:
        parent = root/'DGLAB-RPG_可播放音频'
        if not parent.resolve().is_relative_to(root):
            raise ValueError('导出目录指向游戏目录之外。')
    parent = Path(parent)
    parent.mkdir(exist_ok=True)
    output = parent/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    output.mkdir()
    clips = entries(root)
    files, errors = [], []
    cancelled = False
    for count, clip in enumerate(clips, 1):
        if cancel and cancel.is_set():
            cancelled = True
            break
        try:
            data, mime = preview(root, clip['id'])
            suffix = '.ogg' if mime=='audio/ogg' else '.wav' if mime=='audio/wav' else '.mp3'
            target = output/clip['kind']/(clip['name']+suffix)
            if not target.resolve().is_relative_to(output.resolve()):
                raise ValueError('音频名称超出导出目录。')
            target.parent.mkdir(exist_ok=True)
            with target.open('xb') as stream:
                stream.write(data)
            files.append(dict(file=target.relative_to(output).as_posix(), durationMs=clip['durationMs'], source=clip['source']))
        except (OSError, ValueError, zlib.error) as error:
            errors.append(dict(source=clip['source'], error=str(error)))
        if progress and (count==1 or count%25==0 or count==len(clips)):
            progress(dict(done=count,total=len(clips),exported=len(files),failed=len(errors)))
    report = dict(output=str(output),total=len(clips),exported=len(files),failed=len(errors),cancelled=cancelled,files=files,errors=errors)
    (output/'导出记录.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return report
