"""Read-only access to stored audio in NScripter NS2 archives."""
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
import json
from pathlib import Path, PurePosixPath
import re

MEDIA = {'.ogg': 'audio/ogg', '.wav': 'audio/wav', '.mp3': 'audio/mpeg', '.m4a': 'audio/mp4'}
CATEGORIES = {'se': '音效', 'voice': '语音', 'bgm': '背景音乐', 'bgs': '环境音', 'other': '其他'}
VOICE_DIRS = {'av', 'cv', 'jv', 'lv', 'voice'}


def nscripter_content(folder):
    if not folder:
        return None
    root = Path(folder).resolve()
    if ((root/'nscript.dat').is_file() or (root/'0.txt').is_file()) and (root/'00.ns2').is_file() and (root/'dll/nsogg2.dll').is_file():
        return root
    return None


@dataclass(frozen=True)
class Clip:
    archive: Path
    name: PurePosixPath
    offset: int
    size: int

    @property
    def kind(self):
        first = self.name.parts[0].casefold()
        if first in VOICE_DIRS:
            return 'voice'
        return first if first in CATEGORIES else 'other'

    def read(self):
        if not 0 < self.size <= 128*1024*1024:
            raise ValueError('音频大小超出可读取范围')
        with self.archive.open('rb') as stream:
            stream.seek(self.offset)
            data = stream.read(self.size)
        if len(data) != self.size:
            raise ValueError('NS2 档案已截断')
        from media import decode_audio
        return decode_audio(data), MEDIA[self.name.suffix.casefold()]


@lru_cache(maxsize=12)
def _archive_index(archive, size, stamp):
    with archive.open('rb') as stream:
        offset = int.from_bytes(stream.read(4), 'little')
        if not 5 <= offset <= min(size, 16*1024*1024):
            raise ValueError(f'NS2 档案索引无效：{archive.name}')
        header = stream.read(offset-4)
    entries = []
    cursor = 0
    while cursor < len(header) and header[cursor] == 0x22:
        end = header.find(b'"', cursor+1)
        if end < 0 or end+5 > len(header):
            raise ValueError(f'NS2 档案索引已截断：{archive.name}')
        length = int.from_bytes(header[end+1:end+5], 'little')
        raw_name = header[cursor+1:end]
        cursor = end+5
        if offset+length > size:
            raise ValueError(f'NS2 档案条目越界：{archive.name}')
        if any(raw_name.lower().endswith(extension.encode('ascii')) for extension in MEDIA):
            name = raw_name.decode('cp932', errors='replace').replace('\\', '/')
            parts = name.split('/')
            if all(part and part not in ('.', '..') and not re.search(r'[<>:"|?*\x00-\x1f]', part) for part in parts):
                entries.append(Clip(archive, PurePosixPath(name), offset, length))
        offset += length
    if header[cursor:] != b'e' or offset != size:
        raise ValueError(f'不支持该 NS2 档案的索引结构：{archive.name}')
    return entries


def catalogue(folder):
    root = nscripter_content(folder)
    if root is None:
        raise ValueError('没有找到兼容的 NScripter NS2 游戏目录')
    found = {}
    for archive in sorted(root.glob('[0-9][0-9].ns2')):
        if not archive.resolve().is_relative_to(root):
            continue
        stat = archive.stat()
        for clip in _archive_index(archive, stat.st_size, stat.st_mtime_ns):
            found.setdefault(clip.name.as_posix().casefold(), clip)
    return found


def entries(folder):
    return [dict(id=identity, kind=clip.kind, name=clip.name.stem, source=clip.name.as_posix(), durationMs=None)
            for identity, clip in sorted(catalogue(folder).items())]


def preview(folder, identity):
    try:
        return catalogue(folder)[identity].read()
    except KeyError as error:
        raise FileNotFoundError('NS2 音频不存在') from error


def preview_playback(folder, kind, name):
    from core import normalize_audio_name
    expected = normalize_audio_name(name)
    matches = []
    for clip in catalogue(folder).values():
        normalized = normalize_audio_name(clip.name.as_posix())
        if normalized == expected or (clip.kind == kind and normalized.rsplit('/',1)[-1] == expected):
            matches.append(clip)
    if len(matches) > 1:
        raise ValueError('找到多个同名音频，请从游戏音频库按资源路径选择')
    if not matches:
        raise FileNotFoundError('NS2 音频不存在')
    return matches[0].read()


def export_nscripter(folder, progress=None, cancel=None):
    from media import duration_ms, _valid_first_page
    clips = list(catalogue(folder).values())
    if not clips:
        raise ValueError('NS2 档案中没有可导出的音频')
    root = Path(folder).resolve()
    parent = (root/'DGLAB-RPG_可播放音频').resolve()
    if not parent.is_relative_to(root):
        raise ValueError('导出目录指向游戏目录之外')
    output = parent/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    output.mkdir(parents=True)
    records, failures = [], []
    for index, clip in enumerate(clips, 1):
        if cancel and cancel.is_set():
            break
        record = dict(source=clip.name.as_posix(), kind=clip.kind, archive=clip.archive.name)
        try:
            data, mime = clip.read()
            if mime == 'audio/ogg' and not _valid_first_page(data):
                raise ValueError('Ogg 首页校验失败')
            relative = Path(clip.kind, *clip.name.parts[1:]) if clip.name.parts[0] == clip.kind else Path(clip.kind, *clip.name.parts)
            path = output/relative
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as stream:
                stream.write(data)
            try:
                length = duration_ms(data)
            except (ValueError, OSError):
                length = None
            records.append(dict(record, file=relative.as_posix(), bytes=len(data), durationMs=length))
        except (OSError, ValueError) as error:
            failures.append(dict(record, error=str(error)))
        if progress and (index == 1 or index % 25 == 0 or index == len(clips)):
            progress(dict(done=index, total=len(clips), exported=len(records), failed=len(failures)))
    report = dict(output=str(output), total=len(clips), exported=len(records), failed=len(failures),
                  cancelled=len(records)+len(failures)<len(clips), files=records, errors=failures)
    (output/'导出记录.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return report
