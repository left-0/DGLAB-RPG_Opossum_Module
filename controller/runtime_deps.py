"""Fetch optional upstream tools only when requested; never distribute their DLLs.

Versions and SHA-256 values are pinned to official upstream release assets.
Cache contents are local runtime data, excluded from source/release packages.
"""
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile

PACKAGES = {
    'decoder': {
        'version': 'r2168',
        'url': 'https://github.com/vgmstream/vgmstream/releases/download/r2168/vgmstream-win64.zip',
        'sha256': '692d45070852a35c1fa42726aa3c9de528e44eec925d37d99b1074256b99a229',
        'maxBytes': 8 * 1024**2,
        'files': ('avcodec-vgmstream-63.dll', 'avformat-vgmstream-63.dll', 'avutil-vgmstream-61.dll', 'COPYING', 'libcelt-0061.dll', 'libcelt-0110.dll', 'libmpg123-0.dll', 'libspeex-1.dll', 'libvorbis.dll', 'README.md', 'swresample-vgmstream-7.dll', 'USAGE.md', 'vgmstream-cli.exe'),
        'fileHashes': {
            "avcodec-vgmstream-63.dll": "047342e36b7f50c9d64e72a9b4b1b18df86e2fc32d6095a189ca361699df166f",
            "avformat-vgmstream-63.dll": "6011518f5614582f14fc412fbf2d5192317b0586bcb8adfe1995320cb7227a0b",
            "avutil-vgmstream-61.dll": "216ccd7ed4dbe224219420eff7d05f62adf1e94105eeaf3b2b6df8a63085caa0",
            "COPYING": "fcc26d35c4c4365e31f21734f846e4ee362ff0b57ba696085605a7b4768d8763",
            "libcelt-0061.dll": "542254723d9100f91cbf18e41c4aff80287c22a9859e9e545c413d984df440ad",
            "libcelt-0110.dll": "bfcc51d865bb3b6a2793381bf535f23ec423feb722b46333fa8556ccdcafa61a",
            "libmpg123-0.dll": "018e6833088b3fc7d9a97c3f45abb5f9f947f7c46de4f17fddf423f430fa70fa",
            "libspeex-1.dll": "04dbc85fcec6c54671535bf39937a70f2dd040a81ad670a0b84de6ca17b39bff",
            "libvorbis.dll": "5f330a20b19b3c70dc43eedcc95891e65940fca04a77155c573efcdd4c2ca665",
            "README.md": "1357f0d7f92461a094177e4686a90f42d64a05bec9ca0abb12bc08c181a1b7b8",
            "swresample-vgmstream-7.dll": "6de31a1b0caf676a6ebffceb9f540232db312773e97108cd93967e8a280da96e",
            "USAGE.md": "29ea201b4d9f709e33e89ea52b8331794f1bc86a79426870d343ce65138ae368",
            "vgmstream-cli.exe": "10fb0691538d3133f0115a071f89775fc99f32210b7e5991cfc3c2869247e4b2"
},
    },
    'loader': {
        'version': '0.7.3',
        'url': 'https://github.com/LavaGang/MelonLoader/releases/download/v0.7.3/MelonLoader.x64.zip',
        'sha256': '5b2b2f3d1cd42b59ec886c5bdc2663edae87a0097a4f4a8f58c0965a99dda416',
        'maxBytes': 25 * 1024**2,
        'files': None,
    },
}
_LOCK = threading.Lock()


def cache_root():
    base = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[1]
    return base / '第三方组件'


def package_path(kind):
    package = PACKAGES[kind]
    return cache_root() / (kind + '-' + package['version'])


def _download(package):
    request = urllib.request.Request(package['url'], headers={'User-Agent': 'DGLAB-RPG/1.0'})
    started, chunks, size = time.monotonic(), [], 0
    with urllib.request.urlopen(request, timeout=15) as response:
        if not response.geturl().startswith('https://'):
            raise ValueError('拒绝非 HTTPS 下载地址')
        while chunk := response.read(256 * 1024):
            size += len(chunk)
            if size > package['maxBytes'] or time.monotonic() - started > 60:
                raise ValueError('第三方组件下载超出大小或时间限制')
            chunks.append(chunk)
    payload = b''.join(chunks)
    if hashlib.sha256(payload).hexdigest() != package['sha256']:
        raise ValueError('第三方组件 SHA-256 校验失败，文件未使用')
    return payload


def _valid(folder, package):
    try:
        # Trust only hashes shipped with the program, never a manifest in the cache.
        expected = package.get('fileHashes') or {'MelonLoader.x64.zip': package['sha256']}
        return all(hashlib.sha256((folder / name).read_bytes()).hexdigest() == digest
                   for name, digest in expected.items())
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def ensure_package(kind):
    package, folder = PACKAGES[kind], package_path(kind)
    with _LOCK:
        if _valid(folder, package):
            return folder
        try:
            payload = _download(package)
            folder.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix='download-', dir=folder.parent) as temporary:
                stage = Path(temporary)
                if package['files'] is None:
                    (stage / 'MelonLoader.x64.zip').write_bytes(payload)
                    names = ('MelonLoader.x64.zip',)
                else:
                    names = package['files']
                    # Only named flat files are extracted, never archive paths.
                    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                        for name in names:
                            entry = archive.getinfo(name)
                            if entry.file_size > 16 * 1024**2:
                                raise ValueError('第三方组件解压大小异常')
                            (stage / name).write_bytes(archive.read(entry))
                manifest = {name: hashlib.sha256((stage / name).read_bytes()).hexdigest() for name in names}
                expected = package.get('fileHashes') or {'MelonLoader.x64.zip': package['sha256']}
                if manifest != expected:
                    raise ValueError('第三方组件逐文件 SHA-256 校验失败')
                if folder.exists():
                    # Remove only these fixed package filenames, preserve unrelated user files.
                    for name in (*names, 'verified.json'):
                        (folder / name).unlink(missing_ok=True)
                folder.mkdir(exist_ok=True)
                for name in names:
                    os.replace(stage / name, folder / name)
                (folder / 'verified.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
            return folder
        except Exception as error:
            raise ValueError('无法取得官方第三方组件。请联网重试，或按 docs/DEPENDENCIES.md 离线准备：' + str(error)) from error
