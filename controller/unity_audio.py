"""Recognize and instrument Windows Unity Mono project scripts."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ASSEMBLY = 'Assembly-CSharp.dll'
LIBRARY = 'Dglab.UnityAudio.dll'
CONFIG = 'DGLAB-UnityAudio.config'
STATE = '.dglab-unity-audio'
SINGLE_ASSEMBLY = 'ProjectPS.dll'
SINGLE_HASH = 'b98953957ff8f84b86b397172fd8f4fe60f0906599e9032e044a0906fcf777dc'


def unity_content(folder):
    root = Path(folder).resolve()
    if not (root / 'UnityPlayer.dll').is_file() or (root / 'GameAssembly.dll').is_file():
        return None
    candidates = []
    for data in root.glob('*_Data'):
        managed = data / 'Managed'
        if ((root / (data.name[:-5] + '.exe')).is_file() and not (data / 'il2cpp_data').exists()
                and all((managed / filename).is_file()
                        for filename in (ASSEMBLY, 'UnityEngine.CoreModule.dll', 'UnityEngine.AudioModule.dll'))):
            candidates.append(data)
    return candidates[0] if len(candidates) == 1 else None


def _check_closed(data):
    if sys.platform != 'win32':
        raise ValueError('此适配仅支持 Windows。')
    executable = data.parent / (data.name[:-5] + '.exe')
    command = ("$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
               "Get-Process | Where-Object { $_.Path } | ForEach-Object { $_.Path }")
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
                            capture_output=True, check=True, timeout=12, encoding='utf-8',
                            creationflags=subprocess.CREATE_NO_WINDOW)
    if any(Path(line.strip()).resolve() == executable for line in result.stdout.splitlines() if line.strip()):
        raise ValueError(f'请先保存并完全退出 {executable.name}。')


def _digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _locations(data):
    state = data.parent / STATE
    assembly = SINGLE_ASSEMBLY if is_single(data) else ASSEMBLY
    return data / 'Managed' / assembly, state / assembly, state / 'installed.json'


def unity_installed(folder):
    data = unity_content(folder)
    return bool(data and _locations(data)[2].is_file())


def _verified(game, backup, marker):
    record = json.loads(marker.read_text(encoding='ascii'))
    if _digest(backup) != record['original'] or _digest(game) != record['patched']:
        raise ValueError('程序集已发生变化，请检查游戏补丁和备份。')
    return record['original']


def install_unity(folder, runtime, port, token):
    data = unity_content(folder)
    if data is None:
        raise ValueError('请选择包含游戏 EXE 的 Unity Mono 游戏目录。')
    if type(port) is not int or not 1024 <= port <= 65535 or not isinstance(token, str) or len(token) < 32 or '\n' in token or '\r' in token:
        raise ValueError('本机音频连接配置无效。')
    _check_closed(data)
    game, backup, marker = _locations(data)
    managed = game.parent
    original = marker.is_file()
    if original:
        original_hash = _verified(game, backup, marker)
    else:
        if backup.exists() or any((managed / name).exists() for name in (LIBRARY, CONFIG)):
            raise ValueError('游戏目录已有同名适配文件。')
        original_hash = _digest(game)

    if is_single(data) and original_hash != SINGLE_HASH:
        raise ValueError('《Single By Choice》的程序集版本与已验证版本不同。')
    runtime = Path(runtime).resolve()
    with tempfile.TemporaryDirectory(prefix='dglab-unity-', dir=managed) as temp:
        stage = Path(temp)
        patched = stage / game.name
        process = subprocess.run([str(runtime / 'UnityAudioPatcher.exe'), str(backup if original else game),
                                  str(runtime / LIBRARY), str(patched)], capture_output=True, timeout=45,
                                 cwd=managed,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        if process.returncode or not patched.is_file():
            error = process.stderr.decode('utf-8', 'replace').strip()
            if 'No supported AudioSource' in error:
                raise ValueError('游戏程序集没有可识别的标准 AudioSource 播放调用。')
            raise ValueError('生成 Unity 音频适配失败。' + (f' {error}' if error else ''))
        staged_library, staged_config = stage / LIBRARY, stage / CONFIG
        shutil.copy2(runtime / LIBRARY, staged_library)
        staged_config.write_text(f'{port}\n{token}\n', encoding='utf-8')
        staged_marker = stage / 'installed.json'
        staged_marker.write_text(json.dumps({'original': original_hash, 'patched': _digest(patched)}), encoding='ascii')
        replacements = [(staged_library, managed / LIBRARY), (staged_config, managed / CONFIG), (staged_marker, marker)]
        previous = {target: target.read_bytes() if target.is_file() else None for _, target in replacements}
        try:
            if not original:
                backup.parent.mkdir(exist_ok=True)
                shutil.copy2(game, backup)
                if _digest(backup) != original_hash or _digest(game) != original_hash:
                    raise ValueError('复制期间游戏程序集发生变化。')
            for source, target in replacements:
                source.replace(target)
            patched.replace(game)
        except (ValueError, OSError):
            for target, content in previous.items():
                if content is None:
                    target.unlink(missing_ok=True)
                else:
                    target.write_bytes(content)
            if not original:
                backup.unlink(missing_ok=True)
            raise
    return backup


def restore_unity(folder):
    data = unity_content(folder)
    if data is None:
        raise ValueError('找不到 Unity Mono 游戏。')
    _check_closed(data)
    game, backup, marker = _locations(data)
    _verified(game, backup, marker)
    with tempfile.TemporaryDirectory(prefix='dglab-unity-restore-', dir=game.parent) as temp:
        original = Path(temp) / ASSEMBLY
        shutil.copy2(backup, original)
        original.replace(game)
    for target in (game.parent / LIBRARY, game.parent / CONFIG, marker, backup):
        target.unlink(missing_ok=True)
    return game


def is_mg(data):
    return data is not None and data.name == 'Asylum_Data' and (data / 'sharedassets0.resource').is_file()


def is_single(data):
    return (data is not None and data.name == 'Single By Choice_Data'
            and (data/'Managed'/SINGLE_ASSEMBLY).is_file()
            and (data/'StreamingAssets/ProfessionalSingle').is_dir())
