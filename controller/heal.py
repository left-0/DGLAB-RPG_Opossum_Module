"""Backed-up audio bridge for the verified Agnietta PC build."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


EXE = 'Game.exe'
ENGINE = 'libcocos2d.dll'
BRIDGE = 'dglabcocos.dll'
OPENAL = 'OpenAL32.dll'
ORIGINAL = 'DglabAL.dll'
STATE = '.dglab-heal'
GAME_HASH = '457aec56bb747192ac490b2ec3f86ed100a1983818b4a356bfadefe2e2508f6c'
ENGINE_HASH = '45394c530f533c4cf477b1b6b91fb93cd8ec471b38fff01ec2628fa8927e1d77'
OPENAL_HASH = '623e9bb8434b8791f7b021971a622d4dfbf3941c1cc3995bb21d539ebcda0fb5'


def heal_content(folder):
    root = Path(folder).resolve()
    data = root / 'Resources'
    info = data / 'data/info.json'
    if not ((root / EXE).is_file() and (root / ENGINE).is_file() and info.is_file()
            and (data / 'audio/voice001.ogg').is_file()):
        return None
    try:
        game = json.loads(info.read_text(encoding='utf-8-sig'))
    except (ValueError, OSError):
        return None
    if isinstance(game, dict) and game.get('title') == 'The Agnietta 1.00':
        return data
    return None


def cocos_content(folder):
    root = Path(folder).resolve()
    data = root / 'Resources'
    if all(path.is_file() for path in (root / EXE, root / ENGINE, root / OPENAL,
                                      data / 'data/project.json', data / 'data/info.json',
                                      data / 'script/jsb_audioengine.js')):
        return data
    return None


def _verify_player(root, runtime):
    if _digest(root / ENGINE) != ENGINE_HASH:
        raise ValueError('检测到 Pixel Game Maker MV，当前玩家的 Cocos2d 音频 ABI 尚未验证。')
    if _digest(root / EXE) == GAME_HASH:
        return
    import pefile
    known = json.loads((runtime / 'cocos-imports.json').read_text(encoding='ascii'))
    try:
        with pefile.PE(str(root / EXE), fast_load=True) as image:
            image.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_IMPORT']])
            imports = {item.name.decode('ascii') for directory in getattr(image, 'DIRECTORY_ENTRY_IMPORT', [])
                       if directory.dll.lower() == b'libcocos2d.dll' for item in directory.imports if item.name}
            machine = image.FILE_HEADER.Machine
    except (pefile.PEFormatError, UnicodeError) as error:
        raise ValueError('无法读取 Pixel Game Maker MV 启动器的音频接口。') from error
    if machine != 0x14c or not {known['heal_play'], known['heal_stop']} <= imports or not (
            {known['heal_director'], known['heal_delta']} & imports):
        raise ValueError('检测到 Pixel Game Maker MV，当前版本的音频调用与适配器不兼容。')


def _digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _closed(root):
    if sys.platform != 'win32':
        raise ValueError('此适配仅支持 Windows。')
    command = ("$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
               "Get-Process | Where-Object { $_.ProcessName -eq 'Game' } | ForEach-Object { $_.Path }")
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
                            capture_output=True, check=True, timeout=12, encoding='utf-8',
                            creationflags=subprocess.CREATE_NO_WINDOW)
    if any(Path(line.strip()).resolve() == root / EXE for line in result.stdout.splitlines() if line.strip()):
        raise ValueError('请先保存并完全退出 Pixel Game Maker MV 游戏。')


def installed_heal(folder):
    root = Path(folder).resolve()
    return bool((cocos_content(root) or heal_content(root)) and (root / ORIGINAL).is_file()
                and (root / STATE / 'installed.json').is_file())


def _verified_backup(root):
    marker = root / STATE / 'installed.json'
    manifest = json.loads(marker.read_text(encoding='ascii'))
    original = root / ORIGINAL
    if (_digest(original) != OPENAL_HASH or _digest(root / OPENAL) != manifest.get('bridge')
            or _digest(marker.parent / OPENAL) != OPENAL_HASH):
        raise ValueError('音频加载文件与安装记录不符。')
    return marker.parent / OPENAL


def start_heal(folder):
    root = Path(folder).resolve()
    if not installed_heal(root):
        raise ValueError('请先安装本游戏的音频适配。')
    _closed(root)
    subprocess.Popen([str(root / EXE)], cwd=root)


def restore_heal(folder):
    root = Path(folder).resolve()
    _closed(root)
    original = _verified_backup(root)
    with tempfile.TemporaryDirectory(prefix='dglab-restore-', dir=root) as temp:
        work = Path(temp)
        staging = work / 'stock.dll'
        shutil.copy2(original, staging)
        retired = (root / OPENAL, root / ORIGINAL, original, original.parent / 'installed.json', original.parent / 'event.cfg')
        moved = []
        try:
            for index, path in enumerate(retired):
                if path.is_file():
                    saved = work / str(index)
                    path.replace(saved)
                    moved.append((path, saved))
            staging.replace(root / OPENAL)
        except OSError:
            for path, saved in reversed(moved):
                saved.replace(path)
            raise
    if not any(original.parent.iterdir()):
        original.parent.rmdir()


def install_heal(folder, runtime, port, token):
    root = Path(folder).resolve()
    if not (heal_content(root) or cocos_content(root)):
        raise ValueError('请选择包含 Game.exe 的 Pixel Game Maker MV 游戏根目录。')
    if type(port) is not int or not 1024 <= port <= 65535 or not isinstance(token, str) or not re.fullmatch(r'[a-fA-F0-9]{32,128}', token):
        raise ValueError('本机事件端口或连接口令无效。')
    _closed(root)
    _verify_player(root, runtime)
    if not (runtime / BRIDGE).is_file():
        raise ValueError('发布包中缺少游戏音频适配文件。')
    state = root / STATE
    marker = state / 'installed.json'
    audio = root / OPENAL
    files = (audio, state / 'event.cfg', marker)
    first_install = not marker.is_file()
    if marker.is_file():
        _verified_backup(root)
    elif ((state.exists() and not state.is_dir()) or (root / ORIGINAL).exists()
          or any(path.exists() for path in (files[1], state / OPENAL)) or _digest(audio) != OPENAL_HASH):
        raise ValueError('游戏目录已有同名适配文件。')

    with tempfile.TemporaryDirectory(prefix='dglab-heal-', dir=root) as temp:
        work = Path(temp)
        staged = [work / path.name for path in files]
        shutil.copy2(runtime / BRIDGE, staged[0])
        staged[1].write_text(f'{port}\n{token}\n', encoding='ascii')
        staged[2].write_text(json.dumps({'bridge': _digest(staged[0])}), encoding='ascii')
        backup = work / 'backup'
        backup.mkdir()
        created_state = not state.exists()
        state.mkdir(exist_ok=True)
        replaced = []
        try:
            if first_install:
                for stock in (state / OPENAL, root / ORIGINAL):
                    replaced.append(stock)
                    shutil.copy2(audio, stock)
            for path in files:
                if path.exists():
                    path.replace(backup / path.name)
            for new, path in zip(staged[1:] + staged[:1], files[1:] + files[:1]):
                new.replace(path)
                replaced.append(path)
        except OSError:
            for path in replaced:
                path.unlink(missing_ok=True)
            for path in files:
                if (backup / path.name).is_file():
                    (backup / path.name).replace(path)
            if created_state:
                state.rmdir()
            raise
    return root / EXE
