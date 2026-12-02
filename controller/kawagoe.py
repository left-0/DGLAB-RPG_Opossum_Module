"""Structural detection and reversible Lua 5.1 bridge for Kawagoe games."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

from nscripter_live import running_here

STATE = '.dglab-kawagoe'
ORIGINAL = '_dglab_lua51.dll'


def kawagoe_content(folder):
    if not folder:
        return None
    root = Path(folder).resolve()
    if not (root/'lua5.1.dll').is_file() or not (root/'music').is_dir():
        return None
    for name in ('game.pak', 'sound.pak', 'voice.pak'):
        path = root/name
        if not path.is_file():
            return None
        with path.open('rb') as stream:
            if stream.read(8) != b'PAK\x00\x10\x00\x06\x00':
                return None
    for exe in root.glob('*.exe'):
        if exe.stat().st_size > 64*1024**2:
            continue
        data = exe.read_bytes()
        if all(symbol in data for symbol in (b'_playmusic\x00', b'_playsound\x00', b'_playvoice\x00', b'kawagoe', b'lua5.1.dll')):
            return root
    return None


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def linked(folder):
    return bool(folder and (Path(folder)/STATE/'installed.json').is_file())


def install_kawagoe(folder, runtime):
    root = kawagoe_content(folder)
    if root is None:
        raise ValueError('未检测到支持的 Kawagoe / Lua 5.1 音频接口。')
    if running_here(root):
        raise ValueError('请完全退出游戏和启动器后再安装。')
    state = root/STATE
    if state.resolve() != state or (root/ORIGINAL).resolve() != root/ORIGINAL:
        raise ValueError('适配目录指向其他位置。')
    manifest = state/'installed.json'
    target = root/'lua5.1.dll'
    backup = root/ORIGINAL
    previous = json.loads(manifest.read_text()) if manifest.is_file() else None
    if previous and (digest(target) != previous['bridge'] or digest(backup) != previous['stock']):
        raise ValueError('游戏运行库或备份已变化。')
    if not previous and backup.exists():
        raise ValueError('游戏目录已有同名的备份运行库。')
    state.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=state) as temporary:
        staged = Path(temporary)/'lua5.1.dll'
        shutil.copyfile(Path(runtime)/'lua5.1.dll', staged)
        if not previous:
            shutil.copy2(target, backup)
        status = dict(stock=digest(backup), bridge=digest(staged))
        rollback = Path(temporary)/'previous.dll'
        shutil.copyfile(target, rollback)
        try:
            staged.replace(target)
            manifest.write_text(json.dumps(status), encoding='utf-8')
        except OSError:
            rollback.replace(target)
            if not previous:
                backup.unlink(missing_ok=True)
            raise
    return backup


def restore_kawagoe(folder):
    root = Path(folder).resolve()
    if running_here(root):
        raise ValueError('请先完全退出游戏和启动器。')
    manifest = root/STATE/'installed.json'
    status = json.loads(manifest.read_text())
    target, backup = root/'lua5.1.dll', root/ORIGINAL
    if digest(target) != status['bridge'] or digest(backup) != status['stock']:
        raise ValueError('游戏运行库或备份已变化。')
    with tempfile.TemporaryDirectory(dir=root/STATE) as temporary:
        staged = Path(temporary)/'lua5.1.dll'
        shutil.copyfile(backup, staged)
        staged.replace(target)
    manifest.unlink()
    backup.unlink()


from rgss3_audio import RgssPlayback, _duration


class KawagoePlayback(RgssPlayback):
    def __init__(self, folder, **kwargs):
        super().__init__(folder, **kwargs)
        self.path = self.root/STATE/'audio.tsv'
        self.position = 0
        self.session = b''
        try:
            with self.path.open('rb') as stream:
                self.session = stream.readline(256)
                self.position = stream.seek(0, 2)
        except FileNotFoundError:
            pass

    def command(self, raw, now):
        columns = raw.decode('ascii').rstrip('\r\n').split('\t')
        name = columns[0]
        args = {}
        for field in columns[1:]:
            key, value = field.split(':', 1)
            args[int(key)] = bytes.fromhex(value).decode('utf-8', 'replace')
        kind = 'bgm' if 'music' in name else 'voice' if 'voice' in name else 'se'
        if name.startswith(('_stop', '_fade')):
            return self.end(lambda track: track['kind'] == kind)
        if name not in ('_playmusic', '_playsound', '_playvoice', '_backvoice'):
            return []
        clip = next((value for value in args.values() if value), '')
        if not clip:
            return []
        duration = None
        loop_path = None
        if kind == 'bgm' and clip.isdecimal():
            stem = 'bgm'+clip.zfill(2)
            path = self.root/'music'/(stem+'a.wav')
            loop_path = self.root/'music'/(stem+'b.wav')
            clip = stem+'a'
            duration = _duration(path)
        elif kind in ('voice', 'se'):
            from kawagoe_audio import find_asset, asset_duration
            try:
                asset = find_asset(self.root, kind, clip)
                duration = asset_duration(asset)
                clip = asset.name
            except FileNotFoundError:
                pass
        events = self.end(lambda track: track['kind'] == kind) if kind != 'se' else []
        key = str(self.sequence+1)
        event = dict(audioName=clip, audioKind=kind, durationMs=duration, playbackId=key)
        track = dict(event=event, kind=kind, index=0, fade=None, timer=duration is not None,
                     due=now+duration/1000 if duration else None, loopPath=loop_path, scale=1, duration=duration)
        self.tracks[key] = track
        return events+[self.emit(track,'start')]

    def _loop(self, track, position, now):
        path = track.pop('loopPath', None)
        if path and path.is_file():
            track['event']['audioName'] = path.stem
            track['duration'] = _duration(path) or track['duration']
        return super()._loop(track, position, now)

    def poll(self):
        # Share bounded tailing, session reset and process-exit cancellation.
        return self._poll_kawagoe()

    def _poll_kawagoe(self):
        now = self.clock()
        if now >= self.next_check:
            self.next_check = now+0.5
            self.alive = self.running(self.root)
        if not self.alive:
            return self.end(lambda track: True)
        events = []
        try:
            with self.path.open('rb') as stream:
                header = stream.readline(256)
                if not header.startswith(b'DGLABKAWAGOE\t') or not header.endswith(b'\n'):
                    return events
                if header != self.session:
                    events.extend(self.end(lambda track: True))
                    self.session, self.position = header, stream.tell()
                stream.seek(self.position)
                for _ in range(150):
                    raw = stream.readline(16384)
                    if not raw.endswith(b'\n'):
                        break
                    self.position = stream.tell()
                    try:
                        events.extend(self.command(raw, now))
                    except (ValueError, UnicodeError):
                        continue
        except FileNotFoundError:
            return events
        for key, track in list(self.tracks.items()):
            if track['due'] is not None and now >= track['due']:
                if track['kind'] == 'bgm':
                    events.append(self._loop(track, 0, now))
                else:
                    events.append(self.emit(self.tracks.pop(key), 'stop'))
        return events
