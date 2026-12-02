"""Install the audio sidecar for the verified Electron build of 変転の魔女."""
import json
import mmap
from functools import lru_cache
from pathlib import Path, PurePosixPath
import re
import shutil
import struct
import subprocess
import sys
import tempfile


EXE_NAME = '変転の魔女.exe'
ORIGINAL = 'DGLAB-original.asar'
MAIN = 'dglab-main.cjs'
FUSE = b'dL7pKGdnNz796PbbjQWNKmHXBZaB9tsX'
ANCHOR = 'o=SF(e,await e.decodeAudioData(a),t);for(J.cache.set(n,o);'
MARKED = 'o=SF(e,await e.decodeAudioData(a),t);globalThis.__dglabMarkHentenBgm?.(o,t.src);for(J.cache.set(n,o);'


def henten_content(folder):
    root = Path(folder).resolve()
    resources = root/'resources'
    if not (root/EXE_NAME).is_file() or not (root/'dist/index.html').is_file() or not (root/'dist/audio').is_dir():
        return None
    if not any((resources/file).is_file() for file in ('app.asar',ORIGINAL)):return None
    return root/'dist'


@lru_cache(maxsize=32)
def _electron_fuses(path, stamp):
    if stamp[0] < 1024:
        return None
    with path.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as exe:
        offset = exe.find(FUSE)
        if offset >= 0:
            return exe[offset + len(FUSE):offset + len(FUSE) + 12]
    return None


def _fuses(path):
    stat = path.stat()
    return _electron_fuses(path, (stat.st_size, stat.st_mtime_ns))


def electron_executable(folder):
    root = Path(folder).resolve()
    resources = root / 'resources'
    if not (root / 'icudtl.dat').is_file() or not any((resources / f).is_file() for f in ('app.asar', ORIGINAL)):
        return None
    matches = [file for file in root.glob('*.exe') if file.is_file() and _fuses(file) is not None]
    return matches[0] if len(matches) == 1 else None


def electron_content(folder):
    exe = electron_executable(folder)
    if exe is None:
        return None
    dist = exe.parent / 'dist'
    return dist if (dist / 'audio').is_dir() else exe.parent


class Asar:
    def __init__(self, path):
        self.path = path
        with path.open('rb') as stream:
            magic, header, _, length = struct.unpack('<4I',stream.read(16))
            if magic != 4 or not 0<length<=32*1024**2 or header<length+8:
                raise ValueError('游戏归档结构不受支持')
            self.payload = 8+header
            self.files = json.loads(stream.read(length))['files']

    def entry(self, relative):
        node = {'files':self.files}
        for name in relative.split('/'):node=node['files'][name]
        return node

    def read_bytes(self, relative, limit):
        node = self.entry(relative)
        size = node.get('size')
        if type(size) is not int or not 0 <= size <= limit or node.get('unpacked'):
            raise ValueError('归档内文件布局或大小不受支持。')
        offset = int(node['offset'])
        if offset < 0 or self.payload + offset + size > self.path.stat().st_size:
            raise ValueError('归档内文件位置无效。')
        with self.path.open('rb') as stream:
            stream.seek(self.payload + offset)
            data = stream.read(size)
        if len(data) != size:raise ValueError('游戏归档文件不完整')
        return data

    def read(self, relative, limit):
        return self.read_bytes(relative, limit).decode('utf-8')


def sidecar_files(archive, plugin):
    source=Asar(archive)
    package=json.loads(source.read('package.json',65536))
    if package.get('name')!='hentenmajo' or package.get('main')!='electron/main.cjs':
        raise ValueError('找不到《変転の魔女》的 Electron 启动入口')
    index=source.read('dist/index.html',65536)
    modules=list(re.finditer(r'<script\b[^>]*\bsrc="\./assets/(index-[\w-]+\.js)"',index))
    if len(modules)!=1:raise ValueError('游戏前端入口已变化，当前适配不适用')
    module=modules[0]
    bundle=source.read('dist/assets/'+module[1],12*1024**2)
    if bundle.count(ANCHOR)!=1:raise ValueError('游戏的背景音乐加载入口已变化，当前适配不适用')
    renderer=(plugin/'renderer.js').read_text(encoding='utf-8')
    if '</script' in renderer.lower():raise ValueError('音频监听器包含无效内容')
    index=index[:module.start()]+'<script>\n'+renderer+'\n</script>\n'+index[module.start():]
    package['main']=MAIN
    return {'package.json':json.dumps(package,ensure_ascii=False), 'bridge-index.html':index,
            'bridge-bundle.js':bundle.replace(ANCHOR,MARKED),MAIN:(plugin/'main.cjs').read_text(encoding='utf-8')},module[1]


def _require_closed(root, exe):
    if sys.platform!='win32':return
    # A loaded game may continue reading its archive long after startup. Never move it mid-session.
    command=("$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
             "Get-Process | ForEach-Object { $_.Path }")
    result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',command],capture_output=True,
                          encoding='utf-8',check=True,timeout=12,creationflags=subprocess.CREATE_NO_WINDOW)
    if any(Path(line.strip()).resolve()==exe for line in result.stdout.splitlines() if line.strip()):
        raise ValueError(f'请先完全关闭 {exe.name}，再安装或还原音频适配。')


def _generic_sidecar(archive, plugin):
    source = Asar(archive)
    if any(archive.with_name(name).exists() for name in ('app.asar.unpacked', ORIGINAL + '.unpacked')):
        raise ValueError('这个 Electron 游戏依赖独立解包目录，当前通用安装尚未覆盖此布局。')
    try:
        package = json.loads(source.read('package.json', 65536))
        main = PurePosixPath(package.get('main', 'index.js').replace('\\', '/'))
        if (package.get('type') == 'module' or main.is_absolute() or '..' in main.parts
                or str(main) == '.' or ':' in str(main) or main.suffix not in ('.js', '.cjs')
                or not isinstance(source.entry(main.as_posix()).get('size'), int)):
            raise ValueError('当前通用 Electron 适配要求可读取的 CommonJS 启动入口。')
    except (KeyError, AttributeError, TypeError) as error:
        raise ValueError('找不到可读取的 Electron 启动入口。') from error
    renderer = (plugin / 'renderer.js').read_text(encoding='utf-8').rstrip()
    if not renderer.endswith('})();'):
        raise ValueError('Electron 音频监听组件格式有误。')
    preload = ('const {contextBridge, webFrame} = require("electron");\n'
               'if (process.isMainFrame !== false && location.protocol === "file:") {\n'
               'const observe = ' + renderer[:-3] + ';\n'
               'if (!process.contextIsolated) observe(true);\n'
               'else if (typeof contextBridge.executeInMainWorld === "function") {\n'
               '  try { contextBridge.executeInMainWorld({func:observe,args:[true]}); }\n'
               '  catch { webFrame.executeJavaScript("("+observe.toString()+")(true)").catch(()=>{}); }\n'
               '} else webFrame.executeJavaScript("("+observe.toString()+")(true)").catch(()=>{});\n}\n')
    package['main'] = MAIN
    return ({'package.json': json.dumps(package, ensure_ascii=False), MAIN: (plugin / 'main.cjs').read_text(encoding='utf-8'),
             'preload.cjs': preload}, {'generic': True, 'main': main.as_posix(),
                                       'game': str(package.get('productName') or package.get('name') or archive.parent.parent.name)})


def install_henten(folder, plugin, port, token):
    root=Path(folder).resolve();resources=root/'resources'
    if type(port) is not int or not 1024 <= port <= 65535 or not isinstance(token, str) or len(token) < 32:
        raise ValueError('本机事件端口或连接口令无效。')
    exe = root / EXE_NAME if henten_content(root) else electron_executable(root)
    if exe is None:
        raise ValueError('请选择包含 Electron 游戏 EXE 的目录。')
    _require_closed(root, exe)
    fuse = _fuses(exe)
    if not fuse or fuse[:1] != b'\x01' or fuse[6:8] != b'00':
        raise ValueError('当前 Electron 启动器不允许使用独立音频适配入口。')
    app=resources/'app';original=resources/ORIGINAL;archive=resources/'app.asar'
    if app.exists() and not (app/MAIN).is_file():raise ValueError('游戏已有其他 resources/app，未改动文件')
    if original.exists() and archive.exists():raise ValueError('存在两个原游戏归档，请先确认目录状态')
    source=original if original.is_file() else archive
    if henten_content(root):
        files, bundle = sidecar_files(source, Path(plugin))
        options = {'bundle': bundle}
    else:
        files, options = _generic_sidecar(source, Path(plugin))
    files['bridge-config.json'] = json.dumps(dict(options, port=port, token=token))
    with tempfile.TemporaryDirectory(prefix='.dglab-',dir=resources) as temp:
        staged=Path(temp)/'app';staged.mkdir()
        for name, data in files.items():(staged/name).write_text(data,encoding='utf-8',newline='\n')
        old=Path(temp)/'previous';moved=False
        try:
            if app.exists():app.rename(old)
            if source==archive:archive.rename(original);moved=True
            staged.rename(app)
        except OSError:
            if moved:original.rename(archive)
            if old.exists():old.rename(app)
            raise
    return original


def restore_henten(folder):
    root=Path(folder).resolve();resources=root/'resources'
    app=resources/'app';archive=resources/'app.asar';original=resources/ORIGINAL
    exe = root / EXE_NAME if henten_content(root) else electron_executable(root)
    if exe is None:
        raise ValueError('找不到可还原的 Electron 游戏。')
    _require_closed(root, exe)
    if not (app/MAIN).is_file() or not original.is_file() or archive.exists():
        raise ValueError('未找到可还原的《変転の魔女》音频适配')
    original.rename(archive)  # Electron prefers app.asar; the original starts immediately after this rename.
    try:
        with tempfile.TemporaryDirectory(prefix='.dglab-',dir=resources) as temp:
            app.rename(Path(temp)/'app')
    except OSError:
        if app.exists():archive.rename(original)
        raise
    return archive
