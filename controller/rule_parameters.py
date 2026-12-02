"""Shared trigger rule fields and parameter parsing."""
from copy import deepcopy
import re

from waveforms import (DEFAULT_LOUDNESS_CURVE, DEFAULT_LOUDNESS_CONTRAST, DEFAULT_LOUDNESS_RELEASE_MS,
                       loudness_curve, loudness_min_strength, loudness_response)

MATCH_KEYS = ('source', 'name', 'keywords', 'textCategory', 'audioName')
OUTPUT_KEYS = ('channel', 'intensity', 'durationMs', 'cooldownMs', 'priority', 'enabled')
WAVE_KEYS = ('waveformId', 'waveformLoop', 'waveformPeriodFactor', 'waveformIntervalMs',
             'loudnessScale', 'loudnessCurve', 'loudnessMinStrength', 'loudnessContrast', 'loudnessReleaseMs')
DEFAULT_KEYS = ('channel', 'intensity', 'cooldownMs', 'priority', *WAVE_KEYS)
RULE_FIELD_KEYS = (*MATCH_KEYS, *OUTPUT_KEYS, *WAVE_KEYS)
FIELD_DEFAULTS = dict(source='dialogue', name='新规则', keywords=[], textCategory='all', textColor='', audioName=[],
                      channel='AB', intensity=10, durationMs=1000, cooldownMs=0, priority=0, enabled=True,
                      waveformId='auto', waveformLoop=None, waveformPeriodFactor=1.0, waveformIntervalMs=0,
                      loudnessScale='fixed', loudnessCurve=DEFAULT_LOUDNESS_CURVE, loudnessMinStrength=0,
                      loudnessContrast=DEFAULT_LOUDNESS_CONTRAST, loudnessReleaseMs=DEFAULT_LOUDNESS_RELEASE_MS)
GENERATOR_DEFAULTS = dict(name='导入', channel='AB', intensity=7, durationMs='s-d', cooldownMs=0,
                          priority=10, enabled=True, waveformId='auto', waveformLoop='loop')


def curve_text(points):
    def number(value):
        return str(int(value)) if int(value) == value else str(value)
    return ', '.join(f'{number(level)}:{number(amplitude)}' for level, amplitude in points)


def parse_curve(text):
    points = []
    try:
        for item in re.split(r'[,，;\n；]+', text.strip()):
            level, amplitude = re.split(r'[:：]', item)
            points.append([float(level.strip().replace('−', '-')), float(amplitude.strip().rstrip('%'))])
    except ValueError as error:
        raise ValueError('映射请按「电平:比例」输入，例如 -48:0, -34:50, -20:100') from error
    return loudness_curve(points)


def field_text(field, value):
    if field in ('keywords', 'audioName'):
        return ' | '.join([value] if isinstance(value, str) else value)
    if field == 'loudnessCurve':
        return curve_text(value)
    return str(value)


def parse_field(field, text):
    text = text.strip()
    if field in ('keywords', 'audioName'):
        names = [part.strip() for part in text.split('|') if part.strip()]
        return names[0] if field == 'audioName' and len(names) == 1 else names
    if field == 'loudnessCurve':
        return parse_curve(text)
    if field == 'loudnessMinStrength':
        return loudness_min_strength(float(text))
    if field == 'loudnessContrast':
        return loudness_response(float(text))[0]
    if field == 'loudnessReleaseMs':
        return loudness_response(release_ms=int(text))[1]
    if field == 'waveformPeriodFactor':
        return float(text)
    if field in ('intensity', 'durationMs', 'cooldownMs', 'priority', 'waveformIntervalMs'):
        return 's-d' if field == 'durationMs' and text.lower() == 's-d' else int(text)
    return text.lower() if field == 'textColor' else text


def apply_fields(rule, changes):
    updated = {**rule, **deepcopy(changes)}
    if updated.get('waveformLoop') is None:
        updated.pop('waveformLoop', None)
    if 'source' in changes and changes['source'] != rule.get('source', 'dialogue'):
        fields = ('keywords', 'textCategory', 'textColor') if changes['source'] == 'audio' else ('audioName', 'audioKind')
        for field in fields:
            updated.pop(field, None)
    return updated
