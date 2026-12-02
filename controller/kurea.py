"""Backed-up audio instrumentation for the verified Kurea Struggle Unity build."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

EXE='Kurea Struggle.exe'
DATA='Kurea Struggle_Data'
ASSEMBLY='Assembly-CSharp.dll'
LIBRARY='Dglab.Kurea.dll'
CONFIG='DGLAB-Kurea.config'
ORIGINAL_SHA='2bd3c29d4c2c60fc1cdb3cf102c57956ba65f771184254280e682574c487c056'


def kurea_content(folder):
    root=Path(folder).resolve()
    data=root/DATA
    return data if (root/EXE).is_file() and (data/'Managed'/ASSEMBLY).is_file() and (data/'data.unity3d').is_file() else None


def backup_path(root):
    return root/'.dglab-kurea'/ASSEMBLY


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _closed(root):
    if sys.platform!='win32':raise ValueError('此适配仅支持 Windows 版游戏')
    cmd=("$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
         "Get-Process | Where-Object { $_.ProcessName -eq 'Kurea Struggle' } | ForEach-Object { $_.Path }")
    proc=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',cmd],capture_output=True,
                        check=True,timeout=12,encoding='utf-8',creationflags=subprocess.CREATE_NO_WINDOW)
    if any(Path(line.strip()).resolve()==root/EXE for line in proc.stdout.splitlines() if line.strip()):
        raise ValueError('请先保存并完全关闭《Kurea Struggle》。')


def install_kurea(folder,runtime,port,token):
    root=Path(folder).resolve();data=kurea_content(root)
    if data is None:raise ValueError('请选择含有 Kurea Struggle.exe 的游戏根目录')
    if type(port) is not int or not 1024<=port<=65535 or not token or len(token)<32 or '\n' in token or '\r' in token:
        raise ValueError('本机事件端口或连接口令无效')
    _closed(root)
    managed=data/'Managed';game=managed/ASSEMBLY;original=backup_path(root)
    source=original if original.is_file() else game
    current=digest(game)
    marker=original.parent/'installed.sha256'
    if digest(source)!=ORIGINAL_SHA or (current!=ORIGINAL_SHA and (not marker.is_file() or marker.read_text().strip()!=current)):
        raise ValueError('游戏程序集已变化，当前适配不支持此版本。游戏文件未更改。')
    if not marker.is_file() and any((managed/item).exists() for item in (LIBRARY,CONFIG)):
        raise ValueError('游戏目录已有其他音频适配，未覆盖文件。')
    with tempfile.TemporaryDirectory(prefix='dglab-kurea-',dir=managed) as folder:
        stage=Path(folder);staged=stage/ASSEMBLY
        # The verified original may be stored in the backup directory, so resolve other assemblies in Managed.
        proc=subprocess.run([str(runtime/'KureaPatcher.exe'),str(source),str(runtime/LIBRARY),str(staged),'--refs',str(managed)],
                            check=False,capture_output=True,timeout=35,creationflags=subprocess.CREATE_NO_WINDOW)
        if proc.returncode or not staged.is_file():
            raise ValueError('未能生成 Unity 播放补丁，游戏文件未更改。')
        shutil.copy2(runtime/LIBRARY,stage/LIBRARY)
        (stage/CONFIG).write_text(f'{port}\n{token}\n',encoding='utf-8')
        if not original.exists():
            original.parent.mkdir(exist_ok=True);shutil.copy2(game,original)
        if digest(original)!=ORIGINAL_SHA:raise ValueError('原程序集备份校验失败')
        previous={name:(managed/name).read_bytes() if (managed/name).exists() else None for name in (LIBRARY,CONFIG)}
        try:
            for name in (LIBRARY,CONFIG):(stage/name).replace(managed/name)
            new_digest=digest(staged)
            (stage/'installed.sha256').write_text(new_digest,encoding='ascii')
            (stage/'installed.sha256').replace(marker)
            staged.replace(game)
        except OSError:
            if current!=ORIGINAL_SHA:marker.write_text(current,encoding='ascii')
            elif marker.exists():marker.unlink()
            for name,data in previous.items():
                target=managed/name
                if data is not None:target.write_bytes(data)
                else:target.unlink(missing_ok=True)
            raise
    return original


def restore_kurea(folder):
    root=Path(folder).resolve();data=kurea_content(root);original=backup_path(root)
    if data is None or not original.is_file() or digest(original)!=ORIGINAL_SHA:
        raise ValueError('未找到可还原的原游戏程序集。')
    _closed(root)
    managed=data/'Managed';game=managed/ASSEMBLY;marker=original.parent/'installed.sha256'
    if not marker.is_file() or digest(game)!=marker.read_text().strip():
        raise ValueError('当前程序集已被其他更新改动，停止还原。')
    with tempfile.TemporaryDirectory(prefix='dglab-restore-',dir=managed) as folder:
        temp=Path(folder)/ASSEMBLY;shutil.copy2(original,temp);temp.replace(game)
    for item in (LIBRARY,CONFIG):(managed/item).unlink(missing_ok=True)
    marker.unlink(missing_ok=True)
    return game
