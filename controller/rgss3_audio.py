"""Play events and local media for games using the standard VX Ace Audio API."""
import hashlib
import os
from pathlib import Path
import re
import time
import wave

from rgss3 import STATE, _names
from nscripter_live import running_here

CATEGORIES = {'se': 'SE', 'voice': '语音', 'bgm': 'BGM', 'bgs': 'BGS', 'me': 'ME'}
TYPES = {'.ogg': 'audio/ogg', '.wav': 'audio/wav', '.mp3': 'audio/mpeg', '.wma': 'audio/x-ms-wma',
         '.mid': 'audio/midi', '.midi': 'audio/midi'}
LOOPING = {'bgm', 'bgs'}
VOICE = re.compile(r'^(?:voices?|vo|ボイス|音声|语音|語音)(?:[ _\-0-9]|$)', re.I)


def _kind(parts, default):
    if default == 'se' and any(VOICE.search(part) for part in parts):
        return 'voice'
    return default


def _source(root, name):
    parts = name.replace('\\', '/').split('/')
    if ':' in name or any(part in ('', '.', '..') for part in parts):
        return None
    if parts[0].casefold() not in ('audio', 'voice'):
        return None
    path = root.joinpath(*parts).resolve()
    if path.is_relative_to(root):
        if path.is_file() and path.suffix.casefold() in TYPES:
            return path
        for suffix in TYPES:
            candidate = Path(str(path)+suffix)
            if candidate.is_file() and candidate.resolve().is_relative_to(root):
                return candidate
    return None


def _duration(path):
    if path is None:
        return None
    from media import duration_ms
    try:
        with path.open('rb') as stream:
            head = stream.read(65536)
            if head.startswith(b'RIFF'):
                stream.seek(0)
                with wave.open(stream, 'rb') as wav:
                    return round(wav.getnframes()*1000/wav.getframerate())
            if head.startswith(b'OggS'):
                size = path.stat().st_size
                if size > len(head):
                    stream.seek(max(len(head), size-65536))
                    head += stream.read(65536)
                return duration_ms(head)
            if path.suffix.casefold() == '.mp3':
                return _mp3_duration(stream, head, path.stat().st_size)
    except (OSError, ValueError, EOFError, wave.Error):
        pass
    return None


def _mp3_duration(stream, head, size):
    start = 0
    if head.startswith(b'ID3') and len(head) >= 10 and max(head[6:10]) < 128:
        start = 10
        for byte in head[6:10]:
            start = 10+(start-10)*128+byte
        if head[5] & 16:
            start += 10
    stream.seek(start)
    frames = stream.read(4096)
    for index in range(len(frames)-4):
        a, b, c, d = frames[index:index+4]
        version, layer = (b>>3)&3, (b>>1)&3
        bitrate, rate_code = c>>4, (c>>2)&3
        if a != 255 or b&224 != 224 or version == 1 or layer != 1 or not 0 < bitrate < 15 or rate_code == 3:
            continue
        if version == 3:
            rates = (44100, 48000, 32000)
            speeds = (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)
        else:
            rates = (22050, 24000, 16000) if version == 2 else (11025, 12000, 8000)
            speeds = (8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160)
        sample_rate, samples = rates[rate_code], 1152 if version == 3 else 576
        mono = d>>6 == 3
        side = (17 if mono else 32) if version == 3 else (9 if mono else 17)
        xing = index+4+side+(0 if b&1 else 2)
        if frames[xing:xing+4] in (b'Xing', b'Info') and frames[xing+7:xing+8] and frames[xing+7]&1:
            count = int.from_bytes(frames[xing+8:xing+12], 'big')
            return round(count*samples*1000/sample_rate) if count else None
        if frames[index+36:index+40] == b'VBRI':
            count = int.from_bytes(frames[index+50:index+54], 'big')
            return round(count*samples*1000/sample_rate) if count else None
        return round((size-start-index)*8/speeds[bitrate-1])
    return None


def preview(folder, name):
    path = _source(Path(folder).resolve(), name)
    if path is None:
        raise FileNotFoundError('当前游戏目录找不到该音频，可能来自外部 RTP。')
    if path.stat().st_size > 128*1024**2:
        raise ValueError('音频超过 128 MB。')
    return path.read_bytes(), TYPES[path.suffix.casefold()]


def preview_playback(folder, kind, name):
    if name.replace('\\', '/').lower().startswith(('audio/', 'voice/')):
        return preview(folder, name)
    kinds = ('voice', 'se') if kind == 'voice' else (kind,)
    for category in kinds:
        try:
            return preview(folder, f'Audio/{category}/{name}')
        except FileNotFoundError:
            continue
    raise FileNotFoundError('当前游戏目录找不到该音频，可能来自外部 RTP。')


def entries(folder):
    root = Path(folder).resolve()
    clips = []
    for directory in (root/'Audio', root/'Voice'):
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob('*')):
            if path.suffix.casefold() not in TYPES or not path.is_file() or not path.resolve().is_relative_to(root):
                continue
            relative = path.relative_to(root)
            parts = relative.parts
            category = 'voice' if parts[0].casefold() == 'voice' else parts[1].casefold()
            base = 1 if parts[0].casefold() == 'voice' else 2
            if category not in CATEGORIES or len(parts) <= base:
                continue
            display = Path(*parts[base:])
            clips.append(dict(id=relative.as_posix(), name=display.with_suffix('').as_posix(),
                              kind=_kind(parts[2:], category), source=relative.as_posix(), durationMs=_duration(path)))
    return clips


class RgssPlayback:
    def __init__(self, folder, *, clock=time.monotonic, running=running_here):
        self.root = Path(folder).resolve()
        self.path = self.root/STATE/'audio.tsv'
        self.clock, self.running = clock, running
        self.next_check = 0
        self.alive = False
        self.session = b''
        self.position = self.sequence = 0
        self.tracks = {}
        self.assets = {}
        try:
            with self.path.open('rb') as stream:
                header = stream.readline(256)
                if header.startswith(b'DGLABRGSS3\t') and header.endswith(b'\n'):
                    self.session = header
                    self.position = stream.seek(0, os.SEEK_END)
        except FileNotFoundError:
            pass

    def emit(self, track, action, **fields):
        self.sequence += 1
        return dict(track['event'], source='audio', audioAction=action, eventId=self.sequence,
                    gameRoot=str(self.root), session='rgss3-'+hashlib.sha256(self.session).hexdigest()[:20], **fields)

    def end(self, predicate):
        events = []
        for key, track in list(self.tracks.items()):
            if predicate(track):
                events.append(self.emit(self.tracks.pop(key), 'stop'))
        return events

    def _clip(self, raw, kind):
        signature = (kind, raw)
        if signature not in self.assets:
            names = list(_names(bytes.fromhex(raw)))
            if not names:
                raise ValueError('音频名称无法解码')
            name, path = names[0], None
            for candidate in names:
                path = _source(self.root, candidate)
                if path:
                    name = path.relative_to(self.root).as_posix()
                    break
            name = name.replace('\\', '/')
            suffix = path.suffix.casefold() if path else Path(name).suffix.casefold()
            if suffix in TYPES:
                name = name[:-len(suffix)]
            parts = name.split('/')
            sounds = parts[2:] if len(parts)>2 and parts[0].casefold()=='audio' else parts
            self.assets[signature] = (_kind(sounds, kind), '/'.join(sounds), _duration(path), suffix)
        return self.assets[signature]

    def _loop(self, track, position, now):
        track['index'] += 1
        event = track['event']
        duration = track['duration']
        event['offset'] = position/(1000*track['scale'])
        event['durationMs'] = max(1, duration-position) if duration else None
        track['due'] = now + event['durationMs']/1000 if duration else None
        return self.emit(track, 'start', loopIndex=track['index'])

    def command(self, raw, now):
        args = raw.decode('ascii').rstrip('\r\n').split('\t')
        if args == ['quit']:
            return self.end(lambda track: True)
        if len(args) < 2 or args[1] not in ('bgm', 'bgs', 'me', 'se'):
            return []
        action, kind = args[:2]
        if action == 'stop' and len(args) == 2:
            return self.end(lambda track: track['kind'] == kind)
        if action == 'fade' and len(args) == 3:
            deadline = now + max(0, int(args[2]))/1000
            if deadline <= now:
                return self.end(lambda track: track['kind'] == kind)
            for track in self.tracks.values():
                if track['kind'] == kind:
                    track['fade'] = deadline
            return []
        if action == 'pos' and len(args) == 4:
            track = self.tracks.get(args[2])
            if not track or track['kind'] != kind or track['timer']:
                return []
            previous, position = track['last'], int(args[3])
            if position <= 0:
                return []  # RGSS3 also reports zero for an unavailable or temporarily paused position.
            track['last'] = position
            if previous is not None and position+25 < previous:
                return [self._loop(track, round(position*track['scale']), now)]
            return []
        if action != 'play' or len(args) != 6 or not args[2].isdecimal():
            return []
        key, raw_name, pitch, initial = args[2:]
        actual_kind, name, length, suffix = self._clip(raw_name, kind)
        scale = 100/max(50, min(150, int(pitch)))
        duration = max(1, round(length*scale)) if length else None
        start = round(max(0, int(initial))*scale) if kind in LOOPING else 0
        events = self.end(lambda track: track['kind'] == kind) if kind != 'se' else []
        if not name.strip():
            return events
        remaining = max(1, duration-start) if duration else None
        event = dict(audioName=name, audioKind=actual_kind, durationMs=remaining, offset=start/(1000*scale),
                     pitch=1/scale, playbackId=key)
        track = dict(event=event, kind=kind, last=None, index=0, scale=scale, duration=duration,
                     timer=kind not in LOOPING or (bool(suffix) and suffix not in ('.ogg','.wav')),
                     due=now+remaining/1000 if remaining else None, fade=None)
        self.tracks[key] = track
        return events+[self.emit(track,'start')]

    def poll(self):
        now = self.clock()
        if now >= self.next_check:
            self.next_check = now+0.45
            self.alive = self.running(self.root)
        if not self.alive:
            return self.end(lambda track: True)
        events = []
        try:
            with self.path.open('rb') as stream:
                header = stream.readline(256)
                if not header.startswith(b'DGLABRGSS3\t') or not header.endswith(b'\n'):
                    return self.end(lambda track: True)
                if self.session != header:
                    events.extend(self.end(lambda track: True))
                    self.session, self.position = header, stream.tell()
                stream.seek(self.position)
                for _ in range(150):
                    raw = stream.readline(8192)
                    if not raw.endswith(b'\n'):
                        break
                    self.position = stream.tell()
                    try:
                        events.extend(self.command(raw, now))
                    except (UnicodeError, ValueError):
                        continue
        except FileNotFoundError:
            return self.end(lambda track: True)
        events.extend(self.end(lambda track: track['fade'] is not None and now >= track['fade']))
        for key, track in list(self.tracks.items()):
            if not track['timer'] or track['due'] is None or now < track['due']:
                continue
            if track['kind'] in LOOPING:
                events.append(self._loop(track, 0, now))
            else:
                events.append(self.emit(self.tracks.pop(key), 'stop'))
        return events
