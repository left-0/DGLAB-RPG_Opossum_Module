"""Decode a selected clip once and turn 25 ms RMS windows into OVC samples."""
from array import array
from bisect import bisect_right
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import math
from pathlib import Path
import subprocess
import tempfile
import time
import wave

from waveforms import (DEFAULT_LOUDNESS_CURVE, DEFAULT_LOUDNESS_CONTRAST, DEFAULT_LOUDNESS_RELEASE_MS,
                       loudness_curve, loudness_min_strength, loudness_response)

def analyse_audio(folder, kind, name, observed):
    from media import read_audio
    data, mime = read_audio(folder, kind, name, observed_duration=observed)
    return analyse_bytes(data, mime)


def analyse_file(path):
    mime = {'.wav':'audio/wav', '.ogg':'audio/ogg', '.m4a':'audio/mp4', '.mp3':'audio/mpeg'}.get(path.suffix.lower())
    if not mime or path.stat().st_size > 128*1024*1024:
        raise ValueError('请选择 128 MB 以内的 WAV、Ogg、M4A 或 MP3 音频')
    return analyse_bytes(path.read_bytes(), mime)


def analyse_bytes(data, mime):
    if mime == 'audio/wav':
        with wave.open(BytesIO(data), 'rb') as clip:
            return measure_rms(clip)
    from runtime_deps import ensure_package
    suffix = {'audio/ogg': '.ogg', 'audio/mp4': '.m4a', 'audio/mpeg': '.mp3'}.get(mime)
    if not suffix:
        raise ValueError('这种音频格式暂不能分析响度')
    with tempfile.TemporaryDirectory(prefix='dglab-rms-') as temp:
        source, pcm = Path(temp)/('source'+suffix), Path(temp)/'pcm.wav'
        source.write_bytes(data)
        decoder = ensure_package('decoder') / 'vgmstream-cli.exe'
        completed = subprocess.run([str(decoder), '-i', '-o', str(pcm), str(source)],
                                   capture_output=True, timeout=45, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if completed.returncode or not pcm.is_file():
            raise ValueError('无法解码这个音频的响度')
        with wave.open(str(pcm), 'rb') as clip:
            return measure_rms(clip)


def measure_rms(clip):
    rate, frames, width = clip.getframerate(), clip.getnframes(), clip.getsampwidth()
    if not frames or rate < 40 or frames > rate*1800:
        raise ValueError('响度分析支持 30 分钟以内的有效音频')
    if width not in (1, 2, 3, 4):
        raise ValueError('不支持这个 PCM 采样格式')
    levels = []
    full_scale = 1 << (width * 8 - 1)
    for index in range((frames*40+rate-1)//rate):
        count = min(frames, (index+1)*rate//40) - index*rate//40
        raw = clip.readframes(count)
        if not raw:
            break
        if width == 2:
            values = array('h', raw)
        elif width == 4:
            values = array('i', raw)
        elif width == 1:
            values = [value-128 for value in raw]
        else:
            values = [int.from_bytes(raw[i:i+3], 'little', signed=True) for i in range(0, len(raw), 3)]
        power = sum(value*value for value in values) / len(values) / (full_scale*full_scale)
        levels.append(10*math.log10(max(1e-12, power)))
    return tuple(levels), round(frames*1000/rate)


def make_loudness_samples(levels, scale, points=None, *, intensity=100, minimum=0,
                          contrast=DEFAULT_LOUDNESS_CONTRAST, release_ms=DEFAULT_LOUDNESS_RELEASE_MS):
    minimum = loudness_min_strength(minimum)
    contrast, release_ms = loudness_response(contrast, release_ms)
    if scale == 'custom':
        points = loudness_curve(points if points is not None else DEFAULT_LOUDNESS_CURVE)
        levels_db, strengths = zip(*points)

        def target_at(level):
            index = bisect_right(levels_db, level)
            if index == 0:
                return strengths[0]/100
            if index == len(points):
                return strengths[-1]/100
            left, right = points[index-1], points[index]
            ratio = (level-left[0])/(right[0]-left[0])
            return (left[1]+ratio*(right[1]-left[1]))/100
    else:
        floor, maximum = (-58, -26) if scale == 'sensitive' else (-48, -20)
        if scale == 'relative':
            ordered = sorted(levels)
            maximum = max(-45, ordered[round((len(ordered)-1)*0.98)])
            floor = max(-75, maximum-30)

        def target_at(level):
            return min(1.0, max(0.0, (level-floor)/(maximum-floor)))
    decay = math.exp(-25/release_ms) if release_ms else 0.0
    envelope = 0.0
    samples = []
    for level in levels:
        target = target_at(level)
        if contrast != 1 and 0 < target < 1:
            strong, weak = target**contrast, (1-target)**contrast
            target = strong/(strong+weak)
        envelope = max(target, envelope*decay)
        samples.append(0 if envelope < 0.025 else round(envelope*100))
    return list(bytes(samples).translate(_strength_gate(intensity, minimum))) if minimum else samples


def _strength_gate(intensity, minimum):
    return bytes(sample if sample*intensity/100 >= minimum else 0 for sample in range(256))


def gate_loudness_frames(frames, intensity, minimum):
    gate = _strength_gate(intensity, minimum)
    return [frame[:8]+bytes.fromhex(frame[8:]).translate(gate).hex().upper() for frame in frames]


def make_loudness_frames(levels, scale, points=None, *, contrast=DEFAULT_LOUDNESS_CONTRAST,
                         release_ms=DEFAULT_LOUDNESS_RELEASE_MS):
    samples = make_loudness_samples(levels, scale, points, contrast=contrast, release_ms=release_ms)
    samples.extend([0] * (-len(samples) % 4))
    return ['0A0A0A0A'+bytes(samples[index:index+4]).hex().upper() for index in range(0, len(samples), 4)]


class LoudnessCache:
    def __init__(self, analyse=analyse_audio):
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='DGLab-RMS')
        self.entries = OrderedDict()
        self.analyse = analyse

    def request(self, folder, result):
        observed = result.get('durationMs')
        # Duplicate clip names in some packed games are resolved with duration.
        key = (folder, result['audioKind'], result['audioName'], round(observed/100) if observed else None)
        return self._request(key, self.analyse, *key[:3], observed)

    def request_file(self, path):
        path = Path(path).resolve()
        stamp = path.stat()
        return self._request(('file', path, stamp.st_mtime_ns, stamp.st_size), analyse_file, path)

    def _request(self, key, analyse, *arguments):
        entry = self.entries.get(key)
        if entry:
            future, since = entry
            if not future.done() or future.exception() is None or time.monotonic()-since < 10:
                self.entries.move_to_end(key)
                return future
            del self.entries[key]
        if sum(not future.done() for future, _ in self.entries.values()) >= 8:
            raise ValueError('正在分析其他音频，请在下一次播放时重试')
        if len(self.entries) >= 24:
            evict = next(key for key, (future, _) in self.entries.items() if future.done())
            del self.entries[evict]
        future = self.executor.submit(analyse, *arguments)
        self.entries[key] = future, time.monotonic()
        return future

    def close(self):
        self.executor.shutdown(wait=False, cancel_futures=True)
