"""Text matching and reversible installation; no UI or device dependencies."""
import json
import re
import shutil
import time
import unicodedata
from collections import OrderedDict
from datetime import datetime
from pathlib import Path


def normalize(text):
    text = unicodedata.normalize('NFKC', str(text)).replace('\ufe0f', '').replace('\ufe0e', '')
    text = re.sub(r'(?:\\|\x1b)I\[(\d+)\]', r'<icon:\1>', text, flags=re.I)
    text = re.sub(r'(?:\\|\x1b)[A-Za-z]+(?:\[[^\]]*\])?', '', text)
    text = re.sub(r'(?:\\|\x1b)[{}.!|^><$]', '', text)
    return text.casefold().strip()


def normalize_audio_name(name):
    if not isinstance(name, str) or not name.strip() or len(name) > 512:
        raise ValueError('音频名称应为 1～512 字符')
    name = unicodedata.normalize('NFC', name).replace('\\', '/').strip()
    for suffix in ('.rpgmvo', '.rpgmvm', '.ogg_', '.m4a_', '.ogg', '.m4a', '.wav', '.mp3'):
        if name.casefold().endswith(suffix):
            name = name[:-len(suffix)]
            break
    if not name or any(part in ('', '.', '..') for part in name.split('/')) or ':' in name:
        raise ValueError('请填写游戏内的音频名称，不要填写绝对路径')
    return name.casefold()


def audio_names(rule):
    names = rule.get('audioName')
    names = names if isinstance(names, list) else [names]
    if not names or len(names) > 5000:
        raise ValueError('请填写至少一个音频名称，最多 5000 个')
    for name in names:
        normalize_audio_name(name)
    return names


def audio_rule_matches(rule, normalized_name):
    filename = normalized_name.rsplit('/', 1)[-1]
    for name in audio_names(rule):
        expected = normalize_audio_name(name)
        if expected == (normalized_name if '/' in expected else filename):
            return True
    return False


def validate_rule(rule):
    if not isinstance(rule, dict):
        raise ValueError('规则必须是对象')
    source = rule.get('source', 'dialogue')
    if source == 'dialogue':
        keywords = rule.get('keywords', [])
        legacy_color = rule.pop('textColor', None)
        if legacy_color and not keywords:
            rule['enabled'] = False
        if not isinstance(keywords, list) or not all(isinstance(k, str) and normalize(k) for k in keywords) or (not keywords and rule.get('enabled', True)):
            raise ValueError('请填写文字关键词')
    elif source == 'audio':
        audio_names(rule)
    else:
        raise ValueError('规则类型应为 dialogue 或 audio')
    if rule.get('channel') not in ('A', 'B', 'AB'):
        raise ValueError('通道应为 A、B 或 AB（双通道同步）')
    for key, low, high in [('intensity', 0, 200), ('durationMs', 100, 1800000), ('cooldownMs', 0, 60000)]:
        value = rule.get(key)
        if key == 'durationMs' and value == 's-d' and source == 'audio':
            continue
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f'{key} 必须在 {low}～{high} 之间')
    if type(rule.get('priority', 0)) is not int or not 0 <= rule.get('priority', 0) <= 100:
        raise ValueError('优先级必须在 0～100 之间，数值越大越优先')
    if rule.get('textCategory', 'all') not in ('all', 'dialogue', 'battle', 'popup', 'help', 'scroll'):
        raise ValueError('未知的文字消息类别')
    if not isinstance(rule.get('name'), str) or not rule['name'].strip():
        raise ValueError('请填写规则名称')
    if type(rule.get('enabled', True)) is not bool:
        raise ValueError('enabled 必须是布尔值')
    if not isinstance(rule.get('waveformId', 'auto'), str) or len(rule.get('waveformId', 'auto')) > 128:
        raise ValueError('波形选择应为波形 ID 字符串')
    if rule.get('waveformLoop', 'loop') not in ('loop', 'once', 'pingpong'):
        raise ValueError('波形循环方式应为 loop、once 或 pingpong')
    from waveforms import (LOUDNESS_SCALES, LOUDNESS_WAVE, DEFAULT_LOUDNESS_CONTRAST, DEFAULT_LOUDNESS_RELEASE_MS,
                           loudness_curve, loudness_min_strength, loudness_response, timing_options)
    if rule.get('waveformId') == LOUDNESS_WAVE:
        if source != 'audio':
            raise ValueError('跟随响度需要音频触发规则')
        if rule.get('loudnessScale', 'fixed') not in LOUDNESS_SCALES.values():
            raise ValueError('未知的响度强度尺度')
    if 'loudnessCurve' in rule:
        loudness_curve(rule['loudnessCurve'])
    if 'loudnessMinStrength' in rule:
        loudness_min_strength(rule['loudnessMinStrength'])
    loudness_response(rule.get('loudnessContrast', DEFAULT_LOUDNESS_CONTRAST),
                      rule.get('loudnessReleaseMs', DEFAULT_LOUDNESS_RELEASE_MS))
    timing_options(rule.get('waveformPeriodFactor', 1.0), rule.get('waveformIntervalMs', 0))
    return rule


class RuleEngine:
    def __init__(self, rules, clock=time.monotonic):
        self.clock = clock
        self.seen = OrderedDict()
        self.audio_ended = OrderedDict()
        self.last = {}
        self.set_rules(rules)
        self.translations = {}

    def set_rules(self, rules):
        self.rules = [validate_rule(dict(r)) for r in rules]
        self.last = {}

    def set_translations(self, data):
        if not isinstance(data, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in data.items()):
            raise ValueError('翻译文件必须是原文:译文的 JSON 对象')
        self.translations = {normalize(k): v for k, v in data.items()}

    def process(self, event):
        if not isinstance(event, dict) or event.get('source') not in ('dialogue', 'audio'):
            raise ValueError('只接受文字或音频播放事件')
        source = event['source']
        if not isinstance(event.get('session'), str) or not event['session'] or len(event['session']) > 128:
            raise ValueError('缺少游戏会话标识')
        if type(event.get('eventId')) is not int or event['eventId'] < 1:
            raise ValueError('缺少有效的事件序号')
        if source == 'dialogue':
            if not isinstance(event.get('text'), str) or not event['text'].strip() or len(event['text']) > 16000:
                raise ValueError('文本应为 1～16000 字符')
            if not isinstance(event.get('raw', ''), str) or len(event.get('raw', '')) > 16000:
                raise ValueError('原文格式错误')
        else:
            if event.get('audioKind') not in ('se', 'bgm', 'bgs', 'me', 'voice', 'other'):
                raise ValueError('未知的音频类别')
            audio_name = normalize_audio_name(event.get('audioName'))
            action = event.get('audioAction', 'start')
            playback_id = event.get('playbackId')
            if action not in ('start','stop'):
                raise ValueError('未知的音频播放事件')
            if (playback_id is not None and (not isinstance(playback_id,str) or not 1<=len(playback_id)<=128)) or (action=='stop' and playback_id is None):
                raise ValueError('音频停止事件需要有效的播放编号')
        key = (event['session'], event['eventId'])
        if key in self.seen:
            return None
        self.seen[key] = True
        if len(self.seen) > 4096:
            self.seen.popitem(last=False)
        if source=='audio' and action=='stop':
            self.audio_ended[(event['session'],playback_id)]=True
            if len(self.audio_ended)>4096:self.audio_ended.popitem(last=False)
            return {'source':'audio','audioAction':'stop','playbackId':playback_id,'session':event['session'],
                'audioKind':event['audioKind'],'audioName':event['audioName'],'category':event['audioKind'],
                'text':event['audioKind']+'/'+event['audioName'],'matches':[],'translated':''}
        if source=='audio' and playback_id and (event['session'],playback_id) in self.audio_ended:
            return None
        texts = [event['text'], event.get('raw', '')] if source == 'dialogue' else []
        translated = []
        for text in texts:
            for part in [text, *text.splitlines()]:
                value = self.translations.get(normalize(part))
                if value and value not in translated:
                    translated.append(value)
        haystack = '\n'.join(normalize(t) for t in texts + translated)
        now = self.clock()
        matches = []
        for index, rule in enumerate(self.rules):
            if not rule.get('enabled', True) or rule.get('source', 'dialogue') != source:
                continue
            if source == 'dialogue' and rule.get('textCategory', 'all') not in ('all', event.get('messageKind', 'dialogue')):
                continue
            if source == 'dialogue':
                matched = any(normalize(k) in haystack for k in rule.get('keywords', []))
            else:
                matched = audio_rule_matches(rule, audio_name)
            if matched:
                last = self.last.get((event['session'], index), float('-inf'))
                if (now - last) * 1000 >= rule['cooldownMs']:
                    self.last[(event['session'], index)] = now
                    matches.append(rule)
        matches.sort(key=lambda rule: -rule.get('priority', 0))
        duration = event.get('durationMs')
        duration = duration if type(duration) in (int, float) and 0 < duration <= 86400000 else None
        category = event.get('messageKind', 'dialogue')
        category = category if category in ('dialogue', 'battle', 'popup', 'help', 'scroll') else 'dialogue'
        color = event.get('color')
        color = color if isinstance(color, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', color) else None
        offset, pitch = event.get('offset'), event.get('pitch')
        return {'source': source, 'text': event['text'] if source == 'dialogue' else event['audioKind'] + '/' + event['audioName'],
                'translated': '\n'.join(translated), 'matches': matches,
                'audioKind': event.get('audioKind'), 'audioName': event.get('audioName'),
                'audioAction':event.get('audioAction','start'), 'playbackId':event.get('playbackId'),'session':event['session'],
                'loopIndex':event['loopIndex'] if source=='audio' and type(event.get('loopIndex')) is int and 0<event['loopIndex']<=1000000000 else 0,
                'loop': source == 'audio' and event.get('loop') is True,
                'durationMs': duration, 'category': event.get('audioKind') if source == 'audio' else category,
                'offsetMs': offset*1000 if type(offset) in (int, float) and 0 < offset <= 86400 else 0,
                'pitch': pitch if type(pitch) in (int, float) and 0.1 <= pitch <= 10 else 1,
                'color': color,
                'colorRuns': event.get('colorRuns', []) if source == 'dialogue' else [],
                'game': str(event.get('game', ''))[:200]}


def install_plugin(game_folder, plugin_source, port, token):
    """Append to standard JSON plugin list. Never evaluate JS or alter game data."""
    root = Path(game_folder).resolve()
    candidates = [root / 'js', root / 'www' / 'js']
    js = next((p for p in candidates if (p / 'plugins.js').is_file() and
               ((p / 'rpg_core.js').is_file() or (p / 'rmmz_core.js').is_file())), None)
    if js is None:
        raise ValueError('没有找到标准 MV/MZ 游戏的 js/plugins.js 和核心脚本；请选游戏根目录')
    listing = js / 'plugins.js'
    original = listing.read_text(encoding='utf-8-sig')
    marker = re.compile(r'\n?/\* DGLAB_RPG_RUNTIME_BEGIN \*/[\s\S]*?/\* DGLAB_RPG_RUNTIME_END \*/\n?')
    base_text = marker.sub('', original)
    match = re.search(r'\$plugins\s*=\s*(\[.*\])\s*;?\s*$', base_text, re.S)
    registration = {'name': 'DungeonTextBridge', 'status': True, 'description': 'DGLAB-RPG 负鼠模块监听',
                    'parameters': {'Port': str(port), 'Token': token, 'GameRoot': str(root)}}
    plugins = None
    if match:
        try:
            plugins = json.loads(match.group(1))
        except ValueError:
            pass
    if plugins is not None:
        if not isinstance(plugins, list) or not all(isinstance(p, dict) for p in plugins):
            raise ValueError('插件清单不是对象列表')
        plugins = [p for p in plugins if p.get('name') != 'DungeonTextBridge'] + [registration]
        new_text = base_text[:match.start(1)] + json.dumps(plugins, ensure_ascii=False, indent=2) + base_text[match.end(1):]
    else:
        # Preserve opaque JavaScript byte-for-byte, never evaluate it in the installer.
        patch = ('\n/* DGLAB_RPG_RUNTIME_BEGIN */\n;(function(){\n'
                 'if(typeof $plugins === "undefined" || !Array.isArray($plugins)) return;\n'
                 'for(var i=$plugins.length-1;i>=0;i--) if($plugins[i] && $plugins[i].name==="DungeonTextBridge") $plugins.splice(i,1);\n'
                 '$plugins.push(' + json.dumps(registration, ensure_ascii=False) + ');\n'
                 '})();\n/* DGLAB_RPG_RUNTIME_END */\n')
        new_text = base_text + patch
    destination = js / 'plugins' / 'DungeonTextBridge.js'
    backup = root / '.dungeon-text-backups' / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    backup.mkdir(parents=True)
    shutil.copy2(listing, backup / 'plugins.js')
    if destination.exists():
        shutil.copy2(destination, backup / 'DungeonTextBridge.js')
    destination.parent.mkdir(exist_ok=True)
    existed = destination.exists()
    try:
        shutil.copy2(plugin_source, destination)
        temp = listing.with_suffix('.js.tmp')
        temp.write_text(new_text, encoding='utf-8')
        temp.replace(listing)
    except Exception:
        shutil.copy2(backup / 'plugins.js', listing)
        if existed:
            shutil.copy2(backup / 'DungeonTextBridge.js', destination)
        elif destination.exists():
            destination.unlink()
        raise
    return backup
