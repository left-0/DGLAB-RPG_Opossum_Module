"""Profiles, rule exchange and bounded output scheduling, independent of Tk."""
import copy
import hashlib
import json
import os
import time
import math
from pathlib import Path

from core import validate_rule
from henten import henten_content, electron_content
from heal import heal_content, cocos_content
from kurea import kurea_content
from yaku_audio import yaku_content
from yaku import il2cpp_content
from unity_audio import is_mg, is_single, unity_content
from nscripter_audio import nscripter_content
from rgss3 import rgss3_content, rgss3_game
from kawagoe import kawagoe_content
from rule_parameters import DEFAULT_KEYS, RULE_FIELD_KEYS, apply_fields

PROFILE_KEYS = ('gameFolder', 'rules', 'translationFile', 'cap', 'logCategories', 'audioUnconfigured', 'ruleDefaults', 'audioRuleWaveform', 'audioUnique', 'audioSort', 'durationFactor', 'rulesSort', 'rpgSkillOverrides')
RULE_DEFAULTS = {'channel': 'AB', 'intensity': 10, 'cooldownMs': 0, 'priority': 0}
WAVE_TIMING_DEFAULTS = {'waveformPeriodFactor': 1.0, 'waveformIntervalMs': 0}
RULE_DEFAULT_FIELDS = DEFAULT_KEYS


def rule_defaults(settings, *, audio=False):
    global_timing = settings.get('waveRuleDefaults', {})
    saved = settings.get('ruleDefaults', {})
    defaults = dict(RULE_DEFAULTS)
    defaults.update({key: global_timing.get(key, fallback) for key, fallback in WAVE_TIMING_DEFAULTS.items()})
    defaults.update({key: saved[key] for key in RULE_DEFAULT_FIELDS if key in saved})
    if audio:
        from waveforms import LOUDNESS_WAVE
        defaults['waveformId'] = settings.get('audioRuleWaveform') or LOUDNESS_WAVE
    validate_rule(dict(defaults, name='默认参数', source='audio', audioName='默认', durationMs=1000))
    return defaults
LOG_CATEGORIES = {'se': 'SE', 'bgs': 'BGS', 'bgm': 'BGM', 'me': 'ME', 'voice': '语音', 'other': '其他音频', 'dialogue': '文字',
                  'battle': '战斗提示', 'popup': '小字提示', 'help': '技能说明', 'scroll': '滚动文字',
                  'hit': '命中', 'system': '系统', 'priority': '优先级'}
DEFAULT_COLORS = {'hit': '#a62d38', 'battle': '#7a3e9d', 'popup': '#945013', 'help': '#315d8a',
                  'dialogue': '#1e5585', 'se': '#27704b', 'priority': '#805200'}


def game_key(folder):
    return hashlib.sha256(os.path.normcase(str(Path(folder).resolve())).replace('\\', '/').casefold().encode()).hexdigest()[:20]


def event_profile(settings, event):
    """Use canonical content roots; titles are labels, never identifiers."""
    root = event.get('gameRoot')
    if not isinstance(root, str) or not root:
        return None
    def canonical(folder):
        p = Path(folder).resolve()
        if p.name.lower() == 'www' and (p / 'data' / 'System.json').is_file():
            p = p.parent
        return os.path.normcase(str(p)).replace('\\', '/').casefold()
    incoming = canonical(root)
    return next((key for key, profile in settings['profiles'].items()
                 if profile.get('gameFolder') and canonical(profile['gameFolder']) == incoming), '')


def game_content(folder):
    root = Path(folder).resolve()
    special = (henten_content(root) or kurea_content(root) or yaku_content(root) or heal_content(root) or unity_content(root)
               or il2cpp_content(root) or cocos_content(root) or electron_content(root) or nscripter_content(root)
               or rgss3_content(root) or kawagoe_content(root))
    if special is not None:
        return special
    content = root / 'www' if (root / 'www' / 'data' / 'System.json').is_file() else root
    if not (content / 'data' / 'System.json').is_file():
        raise ValueError('请选择支持的游戏根目录，或已适配的游戏版本。')
    return content


def profile_name(folder):
    rgss = rgss3_game(folder)
    if rgss:
        return rgss.title
    data = unity_content(folder)
    if is_single(data):
        return 'Single By Choice'
    if is_mg(data):
        return '迷宫都市'
    try:
        data = json.loads((game_content(folder) / 'data' / 'System.json').read_text(encoding='utf-8-sig'))
        return str(data.get('gameTitle') or Path(folder).name)
    except (OSError, ValueError):
        return Path(folder).name or '默认游戏'


def stash_profile(settings):
    key = settings['activeProfile']
    settings['profiles'][key].update({k: copy.deepcopy(settings[k]) for k in PROFILE_KEYS if k in settings})


def migrate_profiles(settings):
    if not isinstance(settings.get('profiles'), dict) or not settings['profiles']:
        key = game_key(settings['gameFolder']) if settings.get('gameFolder') else '__unselected__'
        settings['profiles'] = {key: {'name': profile_name(settings['gameFolder']) if settings.get('gameFolder') else '未选择游戏'}}
        settings['activeProfile'] = key
        stash_profile(settings)
    key = settings.get('activeProfile')
    if key not in settings['profiles']:
        raise ValueError('当前游戏配置不存在')
    profile = settings['profiles'][key]
    for name in PROFILE_KEYS:
        if name in profile:
            settings[name] = copy.deepcopy(profile[name])
    return key


def select_profile(settings, folder=None, key=None):
    stash_profile(settings)
    key = key or game_key(folder)
    if key not in settings['profiles']:
        game_content(folder)
        settings['profiles'][key] = {'name': profile_name(folder), 'gameFolder': str(Path(folder).resolve()),
            'rules': [], 'translationFile': '', 'cap': 20, 'logCategories': list(LOG_CATEGORIES),
            'audioUnconfigured': False, 'ruleDefaults': dict(RULE_DEFAULTS),
            'audioUnique':False,'audioSort':['time',False],'durationFactor':1.0}
    settings['activeProfile'] = key
    profile = settings['profiles'][key]
    for name in PROFILE_KEYS:
        settings[name] = copy.deepcopy(profile.get(name, {'rules': [], 'cap': 20, 'translationFile': '',
            'logCategories': list(LOG_CATEGORIES), 'audioUnconfigured': False,
            'ruleDefaults': dict(RULE_DEFAULTS),'audioUnique':False,'audioSort':['time',False],'durationFactor':1.0}.get(name)))
    return key


def split_audio_rules(rules, limit=5000):
    """One stored rule per audio asset; text keyword groups remain intact."""
    from core import audio_names, normalize_audio_name
    result=[]
    for item in rules:
        rule=validate_rule(copy.deepcopy(item))
        if rule.get('source')=='audio' and isinstance(rule.get('audioName'),list):
            names=audio_names(rule);seen=set()
            for name in names:
                signature=normalize_audio_name(name)
                if signature in seen:continue
                seen.add(signature)
                single=copy.deepcopy(rule)
                single['audioName']=name
                if len(names)>1:single['name']=rule['name']+' · '+name
                result.append(single)
                if limit is not None and len(result)>limit:raise ValueError('拆分后的规则超过 5000 条，请分批导入')
        else:result.append(rule)
        if limit is not None and len(result)>limit:raise ValueError('拆分后的规则超过 5000 条，请分批导入')
    return result


def import_rules(existing, data):
    incoming = data.get('rules') if isinstance(data, dict) else data
    if not isinstance(incoming, list) or len(incoming) > 5000:
        raise ValueError('规则文件应为规则数组或包含 rules 的对象（最多 5000 条）')
    # Validate everything before mutating any user data.
    checked = split_audio_rules(incoming)
    merged = copy.deepcopy(existing)
    def signature(rule):
        if rule.get('source') == 'audio':
            rule = dict(rule)
            rule.pop('audioKind', None)
        return json.dumps(rule, sort_keys=True, ensure_ascii=False)

    seen = {signature(rule) for rule in merged}
    added = 0
    for rule in checked:
        key = signature(rule)
        if key not in seen:
            merged.append(rule)
            seen.add(key)
            added += 1
    return merged, added


def batch_update_rules(rules, indices, changes):
    """Validate every selected update before returning any modified rule list."""
    if not isinstance(changes, dict) or not changes or set(changes) - set(RULE_FIELD_KEYS):
        raise ValueError('请勾选要修改的字段')
    indices = list(indices)
    if not indices or any(type(index) is not int or not 0 <= index < len(rules) for index in indices):
        raise ValueError('请重新选择有效的规则')
    updated = copy.deepcopy(rules)
    count = 0
    for index in set(indices):
        candidate = apply_fields(updated[index], changes)
        if candidate.get('source', 'dialogue') == 'audio':
            if {'keywords', 'textCategory', 'textColor'} & changes.keys():
                raise ValueError('文字匹配参数只适用于文字规则')
        elif 'audioName' in changes:
            raise ValueError('音频名称只适用于音频规则')
        validate_rule(candidate)
        count += candidate != updated[index]
        updated[index] = candidate
    return updated, count


def audio_rows(history, unique=False, sort=('time',False)):
    from core import normalize_audio_name
    rows=[(identity,dict(item,count=1)) for identity,item in history.items()]
    if unique:
        grouped={}
        for identity,item in rows:
            key=(item['audioKind'],normalize_audio_name(item['audioName']))
            count=grouped[key][1]['count']+1 if key in grouped else 1
            grouped[key]=(identity,dict(item,count=count))
        rows=list(grouped.values())
    column,descending=sort
    def value(row):
        identity,item=row
        if column=='time':return int(identity)
        if column=='duration':return item.get('durationMs') or 0
        if column=='count':return item['count']
        return str(item['audioName'] if column=='name' else item['audioKind']).casefold()
    return sorted(rows,key=value,reverse=bool(descending))


class OutputScheduler:
    """Resume still-playing audio at its current position after a preemption."""
    def __init__(self, play, clock=time.monotonic, on_resume=None):
        self.play = play
        self.clock = clock
        self.on_resume = on_resume
        self.active = {}
        self.ongoing_audio = {}
        self.sequence = 0

    def clear(self):
        self.active.clear()
        self.ongoing_audio.clear()

    def reserve_order(self):
        # Reserve at event receipt, before asynchronous decoding. The sequence
        # breaks ties even on Windows clocks with a coarse monotonic tick.
        self.sequence += 1
        return self.clock(), self.sequence

    def cancel_audio(self, session, playback_id):
        channels = []
        for key in list(self.ongoing_audio):
            if key[1:] == (session, playback_id):
                self.ongoing_audio.pop(key)
        for channel, entry in list(self.active.items()):
            if entry['rule'].get('_audioPlayback') == (session, playback_id):
                self.active.pop(channel)
                channels.append(channel)
        return channels

    def cancel_session(self, session):
        for key in list(self.ongoing_audio):
            if key[1] == session:
                self.ongoing_audio.pop(key)
        channels = []
        for channel, entry in list(self.active.items()):
            rule = entry['rule']
            playback = rule.get('_audioPlayback')
            if rule.get('_gameSession') == session or (playback and playback[0] == session):
                self.active.pop(channel)
                channels.append(channel)
        return channels

    def _prune(self, now):
        for key, entry in list(self.ongoing_audio.items()):
            if entry['end'] <= now:
                self.ongoing_audio.pop(key)

    def is_audio_waiting(self, rule):
        playback = rule.get('_audioPlayback')
        entry = self.ongoing_audio.get((rule['channel'], *playback)) if playback else None
        return entry is not None and self.active.get(rule['channel']) is not entry

    def _best(self, channel, now, extra=None):
        candidates = [entry for key, entry in self.ongoing_audio.items() if key[0] == channel and entry['end'] > now]
        current = self.active.get(channel)
        if current and current['end'] > now and not current['rule'].get('_audioPlayback'):
            candidates.append(current)
        if extra is not None and not extra['rule'].get('_audioPlayback'):
            candidates.append(extra)
        return max(candidates, key=lambda entry: (entry['rule'].get('priority', 0), entry['order']), default=None)

    def _activate(self, channel, entry, now, resumed=False):
        self._chunk(entry, now)
        self.active[channel] = entry
        if resumed and self.on_resume:
            self.on_resume(entry['rule'], entry['rule'].get('_waveStartMs', 0)+max(0, round((now-entry['start'])*1000)))

    def resume_channels(self, channels):
        """Call after clearing the stopped device output, so clear cannot kill a resume."""
        now = self.clock()
        self._prune(now)
        for channel in channels:
            if channel in self.active:
                continue
            entry = self._best(channel, now)
            if entry:
                self._activate(channel, entry, now, resumed=True)

    def submit(self, rule):
        if rule['channel'] == 'AB':
            # Expand before scheduling so priorities stay independent per channel.
            outcomes = [self.submit(dict(rule, channel=channel)) for channel in ('A', 'B')]
            return all(outcomes)
        now = self.clock()
        self._prune(now)
        channel = rule['channel']
        current = self.active.get(channel)
        self.sequence += 1
        entry = {'rule': copy.deepcopy(rule), 'start': now, 'end': float('inf') if rule.get('_continuous') else now + rule['durationMs'] / 1000,
                 'next': now, 'order': rule.get('_outputOrder', (rule.get('_audioEventTime', now), self.sequence))}
        playback = rule.get('_audioPlayback')
        if playback:
            self.ongoing_audio[(channel, *playback)] = entry
        best = self._best(channel, now, extra=entry)
        if best is not current:
            self._activate(channel, best, now, resumed=best is not entry)
        return best is entry

    def _chunk(self, entry, now):
        rule = entry['rule']
        limit = 1000 if rule.get('_audioPlayback') else 5000
        duration = limit if math.isinf(entry['end']) else min(limit, max(100, round((entry['end'] - now) * 1000)))
        offset = rule.get('_waveStartMs', 0) + max(0, round((now-entry['start'])*1000))
        packet = dict(rule, durationMs=duration, _waveOffsetMs=offset)
        cycle = rule.get('_audioLoopCycleMs')
        if cycle:
            # Loop RMS samples at the exact audio duration, rather than at the
            # padded 100 ms transport-frame length, including nonzero offsets.
            from waveforms import sample_at
            frames = rule['_waveFrames']
            samples = [sample_at(frames, (offset+index*25) % cycle, 'once', rule['waveformPeriodFactor'])[1]
                       for index in range(((duration+99)//100)*4)]
            packet.update(_waveFrames=[frames[0][:8]+bytes(samples[index:index+4]).hex().upper()
                                       for index in range(0, len(samples), 4)],
                          _waveOffsetMs=0, _audioPositionMs=offset, waveformLoop='once', waveformPeriodFactor=1,
                          waveformIntervalMs=0)
        self.play(packet)
        entry['next'] = now + duration / 1000 - 0.1 if entry['end'] - now > limit/1000 else entry['end']

    def tick(self):
        now = self.clock()
        self._prune(now)
        channels = set(self.active) | {key[0] for key in self.ongoing_audio}
        for channel in sorted(channels):
            current = self.active.get(channel)
            best = self._best(channel, now)
            if best is None:
                self.active.pop(channel, None)
            elif best is not current:
                self._activate(channel, best, now, resumed=True)
            elif now >= best['next']:
                self._chunk(best, now)
