"""Install the version-locked audio bridge and its reversible Unity loader."""
from pathlib import Path, PurePosixPath
import hashlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

from yaku_audio import yaku_content

EXE = 'Yakuzarogue.exe'
OWNER = '.dglab-yaku'
PROXY = 'version.dll'
CONFIG = 'DGLAB-Yaku.config'
LOADER_SHA = '5b2b2f3d1cd42b59ec886c5bdc2663edae87a0097a4f4a8f58c0965a99dda416'
GAME_FILES = {
    'GameAssembly.dll': 'dda843c06da5c082a34a099fb8100308e06a2144b097ea9e65e1c8347f4104ea',
    'Yakuzarogue_Data/il2cpp_data/Metadata/global-metadata.dat':
        '5c832074c3b774d096e824f21f8234c9906a4eb84ee9c27bde3180f17c4b8c73',
}


def il2cpp_content(folder):
    root = Path(folder).resolve()
    if not all((root / name).is_file() for name in ('UnityPlayer.dll', 'GameAssembly.dll')):
        return None
    layouts = [data for data in root.glob('*_Data') if (root / (data.name[:-5] + '.exe')).is_file()
               and (data / 'globalgamemanagers').is_file()
               and (data / 'il2cpp_data/Metadata/global-metadata.dat').is_file()]
    return layouts[0] if len(layouts) == 1 else None


def _amd64(file):
    with file.open('rb') as stream:
        header = stream.read(64)
        if len(header) != 64 or header[:2] != b'MZ':
            return False
        stream.seek(struct.unpack_from('<I', header, 60)[0])
        return stream.read(6) == b'PE\0\0\x64\x86'


def _check_il2cpp(data):
    root = data.parent
    with (data / 'globalgamemanagers').open('rb') as stream:
        unity = re.search(rb'\b(20\d\d\.\d+\.\d+[abfp]\d+)\b', stream.read(1024))
    with (data / 'il2cpp_data/Metadata/global-metadata.dat').open('rb') as stream:
        metadata = stream.read(8)
    if not all(_amd64(root / file) for file in (data.name[:-5] + '.exe', 'UnityPlayer.dll', 'GameAssembly.dll')):
        raise ValueError('检测到 Unity IL2CPP，当前适配要求 64 位 Windows 构建。')
    if not unity or not unity[1].startswith(b'2021.3.') or metadata != struct.pack('<II', 0xfab11baf, 31):
        version = unity[1].decode('ascii') if unity else '未知'
        raise ValueError(f'检测到 Unity IL2CPP {version}，当前通用适配支持 2021.3 系列的元数据 31 构建。')


def _digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _closed(root, exe):
    if sys.platform != 'win32':
        raise ValueError('此适配仅支持 Windows。')
    command = ("$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
               "Get-Process | ForEach-Object { $_.Path }")
    proc = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
                          capture_output=True, check=True, timeout=12, encoding='utf-8',
                          creationflags=subprocess.CREATE_NO_WINDOW)
    if any(Path(line.strip()).resolve() == root / exe for line in proc.stdout.splitlines() if line.strip()):
        raise ValueError(f'请先保存并完全退出 {exe}。')


def _owner(root):
    marker = root / OWNER / 'loader.sha256'
    return marker.read_text(encoding='ascii').strip() if marker.is_file() else None


def yaku_installed(folder):
    root = Path(folder).resolve()
    return il2cpp_content(root) and (root / OWNER / 'loader.sha256').is_file() and (root / PROXY).is_file()


def _extract_loader(zip_path, stage):
    if not zip_path.is_file() or _digest(zip_path) != LOADER_SHA:
        raise ValueError('加载器文件不完整，请重新下载 DGLAB-RPG 发布包。')
    with zipfile.ZipFile(zip_path) as package:
        for item in package.infolist():
            name = PurePosixPath(item.filename)
            if name.is_absolute() or '..' in name.parts or '\\' in item.filename or ':' in item.filename:
                raise ValueError('加载器归档中的文件路径无效。')
            if name.parts and name.parts[0] in ('MelonLoader', PROXY):
                package.extract(item, stage)


def install_yaku(folder, runtime, index, port, token):
    root = Path(folder).resolve()
    data = il2cpp_content(root)
    if data is None:
        raise ValueError('请选择包含游戏 EXE 的 Unity IL2CPP 游戏根目录。')
    if not str(root).isascii():
        raise ValueError('当前 Unity IL2CPP 加载器需要英文目录路径。')
    if type(port) is not int or not 1024 <= port <= 65535 or not isinstance(token, str) or len(token) < 32 or '\n' in token or '\r' in token:
        raise ValueError('本机事件端口或连接口令无效。')
    _closed(root, data.name[:-5] + '.exe')
    _check_il2cpp(data)
    known = yaku_content(root) is not None and all(_digest(root / file) == expected for file, expected in GAME_FILES.items())
    owner = _owner(root)
    proxy, parked, loader = root / PROXY, root / OWNER / PROXY, root / 'MelonLoader'
    mods = root / 'Mods'
    index_name = 'DGLAB-Yaku-index.json'
    files = {'Dglab.Yaku.dll': runtime / 'Dglab.Yaku.dll'}
    if known:
        files[index_name] = index
    managed_names = ('Dglab.Yaku.dll', index_name, CONFIG)
    if owner is None and (proxy.exists() or loader.exists() or (root / OWNER).exists() or
                          any((mods / name).exists() for name in managed_names)):
        raise ValueError('游戏目录已有加载器或同名适配文件，请先处理冲突。')
    if owner is not None:
        expected_proxy = proxy if proxy.is_file() else parked
        if not expected_proxy.is_file() or _digest(expected_proxy) != owner or not loader.is_dir():
            raise ValueError('游戏加载器与安装记录不符，请检查加载器文件。')
    with tempfile.TemporaryDirectory(prefix='dglab-yaku-', dir=root) as temp:
        stage = Path(temp)
        if owner is None:
            from runtime_deps import ensure_package
            _extract_loader(ensure_package('loader') / 'MelonLoader.x64.zip', stage)
            (stage / 'loader.sha256').write_text(_digest(stage / PROXY), encoding='ascii')
        for name, source in files.items():
            shutil.copy2(source, stage / name)
        (stage / CONFIG).write_text(f'{port}\n{token}\n', encoding='utf-8')
        mods.mkdir(exist_ok=True)
        previous = {name: (mods / name).read_bytes() for name in managed_names if (mods / name).is_file()}
        moved_loader = False
        marker = root / OWNER / 'loader.sha256'
        try:
            for name in (*files, CONFIG):
                (stage / name).replace(mods / name)
            if not known:
                (mods / index_name).unlink(missing_ok=True)
            if owner is None:
                (root / OWNER).mkdir()
                (stage / 'loader.sha256').replace(marker)
                (stage / 'MelonLoader').replace(loader)
                moved_loader = True
                (stage / PROXY).replace(proxy)
            elif not proxy.exists():
                parked.replace(proxy)
        except OSError:
            if moved_loader:
                loader.replace(stage / 'MelonLoader')
            if owner is None and marker.exists():
                marker.unlink()
            if owner is None and (root / OWNER).is_dir():
                (root / OWNER).rmdir()
            for name in managed_names:
                path = mods / name
                if name in previous:
                    path.write_bytes(previous[name])
                else:
                    path.unlink(missing_ok=True)
            raise


def disable_yaku(folder):
    root = Path(folder).resolve()
    data = il2cpp_content(root)
    if data is None:
        raise ValueError('找不到 Unity IL2CPP 游戏。')
    _closed(root, data.name[:-5] + '.exe')
    owner = _owner(root)
    proxy, parked = root / PROXY, root / OWNER / PROXY
    if not owner or not proxy.is_file() or parked.exists() or _digest(proxy) != owner:
        raise ValueError('当前加载器与安装记录不符，无法停用。')
    proxy.replace(parked)
