"""Reversibly add the audio observer to standard VX Ace script data."""
from dataclasses import dataclass
import hashlib
import io
import json
import locale
import os
import re
from pathlib import Path
import shutil
import struct
import tempfile
import zlib

from nscripter_live import running_here

STATE = '.dglab-rgss3'
MANIFEST = 'installed.json'
MAX_SCRIPTS = 32 * 1024 * 1024


@dataclass(frozen=True)
class Game:
    root: Path
    ini: Path
    script: bytes
    title: str
    archive: Path


def _setting(data, name):
    game = re.search(rb'(?im)^\[Game\][ \t]*\r?\n(.*?)(?=^\[|\Z)', data, re.S | re.M)
    return re.search(rb'(?im)^[ \t]*' + name + rb'[ \t]*=[ \t]*([^\r\n]*?)[ \t]*(?=\r?$)', game[1]) if game else None


def _names(raw):
    for encoding in dict.fromkeys(('utf-8-sig', locale.getencoding(), 'cp932', 'gb18030')):
        try:
            yield raw.decode(encoding)
        except UnicodeDecodeError:
            pass


def _local_path(root, raw):
    for name in _names(raw):
        parts = name.replace('\\', '/').split('/')
        if ':' in name or any(part in ('', '.', '..') for part in parts):
            break
        path = (root / Path(*parts)).resolve()
        if path.is_relative_to(root) and path.is_file():
            return path
    return None


def rgss3_game(folder):
    if not folder:
        return None
    root = Path(folder).resolve()
    accepted = []
    for ini in root.glob('*.ini'):
        if not ini.with_suffix('.exe').is_file() or ini.stat().st_size > 65536:
            continue
        data = ini.read_bytes()
        scripts, library = _setting(data, b'Scripts'), _setting(data, b'Library')
        if not scripts or not library or not scripts[1].lower().endswith(b'.rvdata2'):
            continue
        if not re.search(rb'(?:^|[\\/])RGSS3[^\\/]*\.dll$', library[1], re.I) or not _local_path(root, library[1]):
            continue
        archive = ini.with_suffix('.rgss3a')
        if not archive.is_file():
            archive = root/'Game.rgss3a'
        if _local_path(root, scripts[1]) is None and not archive.is_file():
            continue
        title = _setting(data, b'Title')
        name = next(_names(title[1]), root.name) if title and title[1] else root.name
        accepted.append(Game(root, ini, scripts[1], name, archive))
    if len(accepted) == 1:
        return accepted[0]
    return next((game for game in accepted if game.ini.name.casefold() == 'game.ini'), None)


def rgss3_content(folder):
    game = rgss3_game(folder)
    return game.root if game else None


def _exact(stream, size):
    value = stream.read(size)
    if len(value) != size:
        raise ValueError('VX Ace 脚本或归档不完整。')
    return value


def _archive_entry(archive, name):
    wanted = name.replace(b'\\', b'/').lower()
    with archive.open('rb') as stream:
        if _exact(stream, 8) != b'RGSSAD\x00\x03':
            raise ValueError('未识别到标准 VX Ace RGSS3A 归档。')
        key = (struct.unpack('<I', _exact(stream, 4))[0]*9+3) & 0xffffffff
        mask = key.to_bytes(4, 'little')
        size_on_disk = archive.stat().st_size
        for _ in range(160000):
            record = stream.tell()
            offset, size, entry_key, length = (value ^ key for value in struct.unpack('<4I', _exact(stream, 16)))
            if not offset:
                break
            if not 0 < length <= 4096 or offset + size > size_on_disk:
                raise ValueError('VX Ace 归档目录无效。')
            encoded = _exact(stream, length)
            path = bytes(value ^ mask[index % 4] for index, value in enumerate(encoded))
            if path.replace(b'\\', b'/').lower() != wanted:
                continue
            if not 0 < size <= MAX_SCRIPTS or offset < stream.tell():
                raise ValueError('VX Ace 归档中的脚本长度无效。')
            return record, key, offset, size, entry_key
    raise ValueError('VX Ace 归档中找不到 Game.ini 指定的脚本。')


def _transform(payload, key):
    size = len(payload)
    result = bytearray(payload + bytes(-size % 4))
    for index in range(0, size, 4):
        value = struct.unpack_from('<I', result, index)[0]
        struct.pack_into('<I', result, index, value ^ key)
        key = (key*7+3) & 0xffffffff
    return bytes(result[:size])


def _archived_scripts(archive, entry):
    _, _, offset, size, key = entry
    with archive.open('rb') as stream:
        stream.seek(offset)
        return _transform(_exact(stream, size), key)


def _read_long(stream):
    first = int.from_bytes(_exact(stream, 1), 'little', signed=True)
    if not first:
        return 0
    if abs(first) <= 4:
        value = int.from_bytes(_exact(stream, abs(first)), 'little')
        return value if first > 0 else value - (1 << (8 * -first))
    return first-5 if first > 0 else first+5


def _long(value):
    if not value:
        return b'\x00'
    if 0 < value <= 122:
        return bytes([value+5])
    length = (value.bit_length()+7)//8
    return bytes([length]) + value.to_bytes(length, 'little')


def _string(value):
    return b'"' + _long(len(value)) + value


def _add_script(stock, source):
    stream = io.BytesIO(stock)
    if _exact(stream, 3) != b'\x04\x08[':
        raise ValueError('不是标准的 VX Ace 脚本数据。')
    count = _read_long(stream)
    if not 0 < count <= 50000:
        raise ValueError('VX Ace 脚本数量无效。')
    start = stream.tell()
    refs = []
    ids = set()

    def take(depth=0):
        if depth > 16:
            raise ValueError('VX Ace 脚本结构嵌套过深。')
        tag = _exact(stream, 1)
        if tag in (b'"', b':'):
            size = _read_long(stream)
            if not 0 <= size <= len(stock)-stream.tell():
                raise ValueError('VX Ace 脚本字符串长度无效。')
            stream.seek(size, io.SEEK_CUR)
        elif tag in (b'i', b';'):
            return _read_long(stream)
        elif tag == b'@':
            begin = stream.tell()
            link = _read_long(stream)
            if link:
                refs.append((begin, stream.tell(), _long(link+3)))
        elif tag == b'I':
            take(depth+1)
            size = _read_long(stream)
            if not 0 <= size <= 32:
                raise ValueError('VX Ace 脚本编码信息无效。')
            for _ in range(size*2):
                take(depth+1)
        elif tag not in (b'T', b'F', b'0'):
            raise ValueError('VX Ace 脚本使用了非标准的数据结构。')

    for _ in range(count):
        if _exact(stream, 1) != b'[' or _read_long(stream) != 3 or _exact(stream, 1) != b'i':
            raise ValueError('VX Ace 脚本条目结构无效。')
        ids.add(_read_long(stream))
        take()
        take()
    if stream.tell() != len(stock):
        raise ValueError('VX Ace 脚本结尾存在无法识别的数据。')
    script_id = next(value for value in range(count+1) if value not in ids)
    bridge = b'[' + _long(3) + b'i' + _long(script_id) + _string(b'DGLAB RGSS3 Audio') + _string(zlib.compress(source))
    result = bytearray(b'\x04\x08[' + _long(count+1) + bridge)
    for begin, end, replacement in refs:
        result.extend(stock[start:begin])
        result.extend(replacement)
        start = end
    result.extend(stock[start:])
    return bytes(result)


def _replace(path, payload):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        stream.write(payload)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _target(game):
    target = game.archive if game.archive.is_file() else _local_path(game.root, game.script)
    if not target or target.is_symlink() or not target.resolve().is_relative_to(game.root):
        raise ValueError('VX Ace 的脚本或归档不在当前游戏目录。')
    return target


def _digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _state(game):
    state = game.root/STATE
    if state.resolve() != state:
        raise ValueError('VX Ace 适配目录指向其他位置。')
    return state


def _status(game, target):
    marker = _state(game)/MANIFEST
    if not marker.is_file():
        return None
    status = json.loads(marker.read_text(encoding='utf-8'))
    if status['file'] != target.relative_to(game.root).as_posix():
        raise ValueError('VX Ace 的脚本或归档位置已改变。')
    return status


def rgss3_linked(game):
    if game:
        try:
            target = _target(game)
            status = _status(game, target)
            return bool(status and target.stat().st_size == status['size'])
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return False


def _write_patched(original, staged, entry, payload):
    if entry is None:
        staged.write_bytes(payload)
        return
    record, mask, _, _, key = entry
    shutil.copyfile(original, staged)
    with staged.open('r+b') as stream:
        stream.seek(0, io.SEEK_END)
        offset = stream.tell()
        if offset + len(payload) > 0xffffffff:
            raise ValueError('VX Ace 归档已达到 4 GiB，无法追加适配脚本。')
        stream.write(_transform(payload, key))
        stream.seek(record)
        stream.write(struct.pack('<II', offset ^ mask, len(payload) ^ mask))


def install_rgss3(folder, plugin):
    game = rgss3_game(folder)
    if not game:
        raise ValueError('请选择包含原版 RGSS3 运行库和脚本的 VX Ace 游戏目录。')
    if running_here(game.root):
        raise ValueError('请完全退出 VX Ace 游戏后再安装。')
    target = _target(game)
    state = _state(game)
    current = _digest(target)
    before = _status(game, target)
    backup = state/('original'+target.suffix.lower())
    if backup.resolve() != backup:
        raise ValueError('VX Ace 备份目录指向其他文件。')
    if before and current not in (before['stock'], before['patched']):
        raise ValueError('安装后游戏归档或脚本发生变化，请保留当前版本并重新选择原版文件。')
    if backup.exists() and _digest(backup) != (before['stock'] if before else current):
        raise ValueError('VX Ace 现有备份与当前游戏版本不一致。')
    original = backup if backup.is_file() else target
    entry = _archive_entry(original, game.script) if target == game.archive else None
    if not entry and original.stat().st_size > MAX_SCRIPTS:
        raise ValueError('VX Ace 脚本文件过大。')
    stock = _archived_scripts(original, entry) if entry else original.read_bytes()
    patched = _add_script(stock, Path(plugin).read_bytes())
    state.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=state) as tmp:
        staged = Path(tmp)/target.name
        _write_patched(original, staged, entry, patched)
        if _digest(target) != current or running_here(game.root):
            raise ValueError('安装期间游戏已启动或文件发生变化。')
        if not backup.exists():
            try:
                os.link(target, backup)
            except OSError:
                with target.open('rb') as src, backup.open('xb') as dst:
                    shutil.copyfileobj(src, dst)
        if _digest(backup) != (before['stock'] if before else current):
            raise ValueError('VX Ace 原文件备份校验失败。')
        marker = state/MANIFEST
        status = dict(file=target.relative_to(game.root).as_posix(), stock=_digest(backup),
                      patched=_digest(staged), size=staged.stat().st_size)
        _replace(marker, json.dumps(status).encode('utf-8'))
        try:
            staged.replace(target)
        except OSError:
            if before:
                _replace(marker, json.dumps(before).encode('utf-8'))
            else:
                marker.unlink(missing_ok=True)
            raise
    return backup


def restore_rgss3(folder):
    game = rgss3_game(folder)
    if not rgss3_linked(game):
        raise ValueError('当前游戏没有启用 VX Ace 音频适配。')
    if running_here(game.root):
        raise ValueError('请完全退出 VX Ace 游戏后再还原。')
    state = _state(game)
    target = _target(game)
    status = _status(game, target)
    backup = state/('original'+target.suffix.lower())
    if _digest(target) != status['patched'] or _digest(backup) != status['stock']:
        raise ValueError('VX Ace 适配文件或备份已变化，暂不能覆盖。')
    with tempfile.TemporaryDirectory(dir=state) as tmp:
        staged = Path(tmp)/target.name
        shutil.copyfile(backup, staged)
        if running_here(game.root):
            raise ValueError('请完全退出 VX Ace 游戏后再还原。')
        staged.replace(target)
    (state/MANIFEST).unlink()
