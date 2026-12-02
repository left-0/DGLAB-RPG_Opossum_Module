"""Validated OVC waveforms and deterministic frame rendering for every transport."""
import copy
import json
import re
import math
from pathlib import Path

CONSTANT = {'name': '恒定振动', 'channels': {'A': ['0A0A0A0A64646464'], 'B': ['0A0A0A0A64646464']}}
LOUDNESS_WAVE = 'loudness'
WAVE_LOOPS = {'循环': 'loop', '单次': 'once', '往返循环': 'pingpong'}
LOUDNESS_SCALES = {'统一尺度（−48 至 −20 dBFS）': 'fixed',
                   '按音频归一（RMS 第 98 百分位）': 'relative',
                   '弱声灵敏（−58 至 −26 dBFS）': 'sensitive',
                   '自定义响度映射': 'custom'}
DEFAULT_LOUDNESS_CURVE = [[-48, 0], [-34, 50], [-20, 100]]
DEFAULT_LOUDNESS_CONTRAST = 2.0
DEFAULT_LOUDNESS_RELEASE_MS = 10


def loudness_response(contrast=DEFAULT_LOUDNESS_CONTRAST, release_ms=DEFAULT_LOUDNESS_RELEASE_MS):
    if type(contrast) not in (int, float) or not math.isfinite(contrast) or not 1 <= contrast <= 4:
        raise ValueError('脉冲对比度须在 1～4 之间，1 保持原映射')
    if type(release_ms) is not int or not 0 <= release_ms <= 500:
        raise ValueError('响度回落时间须为 0～500 毫秒的整数，0 立即回落')
    return float(contrast), release_ms


def loudness_min_strength(value):
    if type(value) not in (int, float) or not 0 <= value <= 200:
        raise ValueError('最低振动强度须在 0～200 之间')
    return value


def loudness_curve(points):
    if not isinstance(points, list) or not 2 <= len(points) <= 16:
        raise ValueError('自定义映射需要 2～16 个点')
    result = []
    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise ValueError('映射点应包含 RMS 电平和强度比例')
        level, strength = point
        if type(level) not in (int, float) or not -120 <= level <= 0:
            raise ValueError('RMS 电平应在 −120～0 dBFS 之间')
        if type(strength) not in (int, float) or not 0 <= strength <= 100:
            raise ValueError('强度比例应在 0～100% 之间')
        if result and level <= result[-1][0]:
            raise ValueError('映射点的 RMS 电平须从低到高，且不能重复')
        result.append([level, strength])
    return result


def validate_wave(wave):
    if not isinstance(wave, dict) or not isinstance(wave.get('name'), str) or not wave['name'].strip():
        raise ValueError('波形需要名称')
    channels = wave.get('channels')
    if channels is None and isinstance(wave.get('raw'), list):
        channels = {'A': wave['raw'], 'B': wave['raw']}
    if not isinstance(channels, dict):
        raise ValueError('波形需要 channels.A 和 channels.B 帧数组')
    checked = {}
    for channel in ('A', 'B'):
        frames = channels.get(channel)
        if not isinstance(frames, list) or not 1 <= len(frames) <= 18000:
            raise ValueError('每通道需要 1～18000 帧，每帧 100ms')
        checked[channel] = []
        for frame in frames:
            if not isinstance(frame, str) or not re.fullmatch('[0-9a-fA-F]{16}', frame):
                raise ValueError('每帧需要 16 位十六进制字符')
            if any(value > 100 for value in bytes.fromhex(frame)[4:]):
                raise ValueError('帧的后四个样本必须在 00～64 之间')
            checked[channel].append(frame.upper())
    return {'name': wave['name'].strip()[:100], 'channels': checked}


def read_library(data):
    items = data.get('waveforms') if isinstance(data, dict) else None
    if items is None and isinstance(data, dict) and ('channels' in data or 'raw' in data):
        items = {data.get('id', 'IMPORTED'): data}
    if not isinstance(items, dict) or not 1 <= len(items) <= 500:
        raise ValueError('波形文件应包含 waveforms 对象，或单个 channels/raw 波形')
    result = {}
    for key, value in items.items():
        if not isinstance(key, str) or not key or len(key) > 128 or key in ('auto', 'loudness'):
            raise ValueError('波形 ID 无效或使用了保留名称')
        result[key] = validate_wave(value)
    return result


class WaveLibrary:
    def __init__(self, path, custom=None):
        self.builtins = {'CONSTANT': copy.deepcopy(CONSTANT)}
        if Path(path).is_file():
            self.builtins.update(read_library(json.loads(Path(path).read_text(encoding='utf-8-sig'))))
        self.custom = {key: validate_wave(value) for key, value in (custom or {}).items()}

    def all(self):
        return dict(self.builtins, **self.custom)

    def get(self, key):
        if key not in self.all():
            raise ValueError('没有找到波形：'+str(key))
        return self.all()[key]


def timing_options(factor=1.0, interval_ms=0):
    if type(factor) not in (int, float) or not math.isfinite(factor) or not 0.1 <= factor <= 10:
        raise ValueError('波形周期系数须在 0.1～10 之间')
    if type(interval_ms) is not int or not 0 <= interval_ms <= 60000:
        raise ValueError('波形间隔须为 0～60000 毫秒的整数')
    return float(factor), interval_ms


def cycle_ms(length, mode='loop', factor=1.0, interval_ms=0):
    timing_options(factor, interval_ms)
    count = 2*length-2 if mode == 'pingpong' and length > 1 else length
    return count*100*factor + (interval_ms if mode != 'once' else 0)


def sample_at(frames, time_ms, mode='loop', factor=1.0, interval_ms=0):
    """Return source frame and sample at a wall-clock time, with a silent cycle gap."""
    length = len(frames)
    count = 2*length-2 if mode == 'pingpong' and length > 1 else length
    active_ms = count*100*factor
    phase = max(0, time_ms)
    if mode == 'once' and phase >= active_ms:
        return '0A0A0A0A00000000', 0
    phase %= active_ms + (interval_ms if mode != 'once' else 0)
    if phase >= active_ms:
        return '0A0A0A0A00000000', 0
    slot = min(count*4-1, int(phase/factor/25 + 1e-8))
    index = slot//4
    if mode == 'pingpong' and index >= length:
        index = 2*length-2-index
    frame = frames[index]
    return frame, bytes.fromhex(frame)[4+slot%4]


def render_frames(frames, offset_ms, duration_ms, mode='loop', factor=1.0, interval_ms=0):
    timing_options(factor, interval_ms)
    if not frames:
        frames = CONSTANT['channels']['A']
    if factor != 1 or interval_ms or int(offset_ms // 25) % 4:
        result = []
        for index in range(max(1, (int(duration_ms)+99)//100)):
            samples = [sample_at(frames, offset_ms+index*100+i*25, mode, factor, interval_ms) for i in range(4)]
            result.append(samples[0][0][:8]+bytes(value for _, value in samples).hex().upper())
        return result
    start = max(0, int(offset_ms/100))
    count = max(1, (int(duration_ms)+99)//100)
    result = []
    length = len(frames)
    for index in range(start, start+count):
        if mode == 'once' and index >= length:
            result.append('0A0A0A0A00000000')
        elif mode == 'pingpong' and length > 1:
            phase = index % (2*length-2)
            result.append(frames[phase if phase < length else 2*length-2-phase])
        else:
            result.append(frames[index % length])
    return result


def generate_wave(name, shape='constant', duration_ms=2000, low=0, high=100):
    if shape not in ('constant','up','down','pulse','sine') or type(duration_ms) is not int or not 100<=duration_ms<=60000:
        raise ValueError('生成类型无效，周期须在 100～60000ms')
    if not all(type(value) is int for value in (low,high)) or not 0<=low<=high<=100:
        raise ValueError('振动样本下限/上限须在 0～100，且下限不大于上限')
    count=max(1,(duration_ms+99)//100)*4;samples=[]
    for index in range(count):
        t=index/max(1,count-1)
        scale=1 if shape=='constant' else t if shape=='up' else 1-t if shape=='down' else (1 if t<0.5 else 0) if shape=='pulse' else (1-math.cos(t*2*math.pi))/2
        samples.append(round(low+(high-low)*scale))
    frames=['0A0A0A0A'+bytes(samples[i:i+4]).hex().upper() for i in range(0,count,4)]
    return validate_wave({'name':name,'channels':{'A':frames,'B':list(frames)}})
