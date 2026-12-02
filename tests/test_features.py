import copy
import json
import queue
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'controller'))
from core import RuleEngine, validate_rule
from features import OutputScheduler, batch_update_rules, event_profile, import_rules, migrate_profiles, select_profile, stash_profile
from media import HEADER, read_audio
from server import start_server


def rule(**overrides):
    return dict({'name': '声音', 'source': 'audio', 'audioKind': 'se', 'audioName': 'Voice', 'channel': 'A',
                 'intensity': 10, 'durationMs': 2400, 'cooldownMs': 0, 'priority': 0}, **overrides)


class FeatureTests(unittest.TestCase):
    def test_new_audio_defaults_to_loudness_preserving_other_saved_parameters(self):
        from features import rule_defaults
        settings = {'ruleDefaults': {'channel': 'B', 'intensity': 12, 'waveformId': 'CONSTANT',
                                     'waveformPeriodFactor': 1.5, 'waveformIntervalMs': 400}}
        original = copy.deepcopy(settings)
        defaults = rule_defaults(settings, audio=True)
        self.assertEqual(defaults['waveformId'], 'loudness')
        self.assertEqual((defaults['channel'], defaults['intensity']), ('B', 12))
        self.assertEqual(defaults['waveformIntervalMs'], 400)
        self.assertEqual(rule_defaults(settings)['waveformId'], 'CONSTANT')
        self.assertEqual(settings, original)
        settings['audioRuleWaveform'] = 'CONSTANT'
        self.assertEqual(rule_defaults(settings, audio=True)['waveformId'], 'CONSTANT')

    def test_batch_update_preserves_matching_and_unchecked_fields(self):
        text = dict(rule(), source='dialogue', keywords=['发情'], textColor='#ff80ff', durationMs=1000)
        existing = [text, rule(audioName='Voice1', durationMs=2600), rule(audioName='Voice2')]
        original = copy.deepcopy(existing)
        updated, count = batch_update_rules(existing, [0, 1, 1], {'channel': 'AB', 'intensity': 18, 'enabled': False})
        self.assertEqual(count, 2)
        self.assertEqual(existing, original)
        self.assertEqual([r['durationMs'] for r in updated], [1000, 2600, 2400])
        self.assertEqual(updated[0]['keywords'], ['发情'])
        self.assertNotIn('textColor', updated[0])
        self.assertEqual(updated[1]['audioName'], 'Voice1')
        self.assertFalse(updated[0]['enabled'])
        self.assertEqual(updated[2], original[2])
        self.assertEqual(batch_update_rules(updated, [0, 1], {'channel': 'AB'})[1], 0)

    def test_invalid_batch_updates_do_not_modify_any_rules(self):
        existing = [rule(), rule(audioName='Voice2')]
        original = copy.deepcopy(existing)
        for indices, changes in [([0, 1], {'intensity': 201}), ([0, 1], {'durationMs': 0}),
                                 ([0, 2], {'intensity': 20}), ([True], {'intensity': 20}),
                                 ([], {'intensity': 20}), ([0], {}), ([0], {'audioName': ''}),
                                 ([0], {'keywords': ['Other']}),
                                 ([0, 1], {'enabled': 'false'})]:
            with self.assertRaises(ValueError):
                batch_update_rules(existing, indices, changes)
            self.assertEqual(existing, original)

    def test_batch_matching_and_loudness_fields_match_single_editing(self):
        from loudness import make_loudness_frames
        existing = [rule(), rule(audioName='Voice2')]
        points = [[-48, 0], [-30, 40], [-20, 80]]
        updated, count = batch_update_rules(existing, [0, 1], {
            'audioName': 'Other', 'waveformId': 'loudness', 'loudnessScale': 'custom', 'loudnessCurve': points})
        self.assertEqual(count, 2)
        self.assertTrue(all(r['audioName']=='Other' and r['loudnessCurve']==points for r in updated))
        frames = make_loudness_frames([-60, -39, -30, -20], 'custom', points, contrast=1)
        self.assertEqual(bytes.fromhex(frames[0])[4:], bytes([0, 20, 40, 80]))
        for invalid in ([[0, 10], [-20, 20]], [[-48, 0], [-20, 120]], [[-48, 0], [-48, 10]]):
            with self.assertRaises(ValueError):
                batch_update_rules(updated, [1], {'loudnessCurve': invalid})

    def test_loudness_cutoff_uses_capped_strength_and_keeps_equal_samples(self):
        from loudness import gate_loudness_frames, make_loudness_frames, make_loudness_samples
        points = [[-60,0], [-40,20], [-30,50], [-20,100]]
        levels = [-60, -40, -30, -20]
        frames = make_loudness_frames(levels, 'custom', points, contrast=1)
        self.assertEqual(make_loudness_samples(levels, 'custom', points, contrast=1), [0, 20, 50, 100])
        for intensity, threshold, expected in ((10, 5, [0, 0, 50, 100]),
                                               (4, 5, [0, 0, 0, 0]),
                                               (10, 2, [0, 20, 50, 100])):
            preview = make_loudness_samples(levels, 'custom', points, intensity=intensity, minimum=threshold, contrast=1)
            output = gate_loudness_frames(frames, intensity, threshold)[0]
            self.assertEqual(preview, expected)
            self.assertEqual(list(bytes.fromhex(output)[4:]), expected)

    def test_ab_priorities_are_independent_and_long_output_stops_both(self):
        clock = [0.0]
        played = []
        scheduler = OutputScheduler(played.append, lambda: clock[0])
        self.assertTrue(scheduler.submit(rule(channel='AB', durationMs=12000)))
        self.assertEqual([r['channel'] for r in played], ['A', 'B'])
        self.assertEqual(set(scheduler.active), {'A', 'B'})
        scheduler.submit(rule(channel='A', priority=90, durationMs=12000))
        # The next AB rule can replace B but cannot overwrite higher-priority A.
        self.assertFalse(scheduler.submit(rule(channel='AB', priority=20, durationMs=12000)))
        self.assertEqual(scheduler.active['A']['rule']['priority'], 90)
        self.assertEqual(scheduler.active['B']['rule']['priority'], 20)
        clock[0] = 4.91
        scheduler.tick()
        self.assertEqual([r['channel'] for r in played[-2:]], ['A', 'B'])
        scheduler.clear()
        count = len(played)
        clock[0] = 10
        scheduler.tick()
        self.assertEqual(len(played), count)

    def test_removed_color_rules_migrate_without_matching_all_text(self):
        base = dict(name='旧颜色规则', source='dialogue', keywords=[], textColor='#FF80FF',
                    channel='A', intensity=10, durationMs=1000, cooldownMs=0)
        engine = RuleEngine([base, dict(base, name='文字规则', keywords=['目标'])])
        self.assertFalse(engine.rules[0]['enabled'])
        self.assertNotIn('textColor', engine.rules[0])
        event = dict(source='dialogue', session='migration', eventId=1, text='目标',
                     colorRuns=[dict(text='目标', color='#ffffff')])
        self.assertEqual([r['name'] for r in engine.process(event)['matches']], ['文字规则'])
        self.assertEqual(engine.process(dict(event, eventId=2, text='其他'))['matches'], [])

    def test_profile_routing_canonical_root_and_content_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            content = root / 'www' / 'data'
            content.mkdir(parents=True)
            (content / 'System.json').write_text('{}')
            settings = {'profiles': {'saved-id': {'gameFolder': str(root)}}}
            self.assertEqual(event_profile(settings, {'gameRoot': str(root / 'www')}), 'saved-id')
            self.assertEqual(event_profile(settings, {'gameRoot': str(root / 'other')}), '')
            self.assertIsNone(event_profile(settings, {'game': 'same title'}))

    def test_priority_preemption_and_no_deferred_lower_priority(self):
        clock = [0.0]
        played = []
        scheduler = OutputScheduler(played.append, lambda: clock[0])
        self.assertTrue(scheduler.submit(rule(priority=1)))
        self.assertTrue(scheduler.submit(rule(priority=90)))
        self.assertFalse(scheduler.submit(rule(priority=20)))
        self.assertTrue(scheduler.submit(rule(priority=0, channel='B')))
        self.assertEqual(len(played), 3)
        clock[0] = 3
        scheduler.tick()
        self.assertEqual(len(played), 3)
        self.assertTrue(scheduler.submit(rule(priority=0)))

    def test_long_audio_is_streamed_in_bounded_chunks_and_stop_cancels(self):
        clock = [0.0]
        played = []
        scheduler = OutputScheduler(played.append, lambda: clock[0])
        scheduler.submit(rule(durationMs=18000))
        self.assertEqual(played[0]['durationMs'], 5000)
        clock[0] = 4.91
        scheduler.tick()
        self.assertEqual(len(played), 2)
        self.assertTrue(all(r['durationMs'] <= 5000 for r in played))
        scheduler.clear()
        clock[0] = 10
        scheduler.tick()
        self.assertEqual(len(played), 2)

    def test_rule_import_is_atomic_and_deduplicates(self):
        existing = [rule()]
        original = copy.deepcopy(existing)
        without_category = rule()
        del without_category['audioKind']
        merged, count = import_rules(existing, {'rules': [without_category, rule(audioKind='bgs'), rule(audioName='Voice2')]})
        self.assertEqual(count, 1)
        self.assertEqual(len(merged), 2)
        with self.assertRaises(ValueError):
            import_rules(existing, [rule(audioName='Voice3'), rule(priority=101)])
        self.assertEqual(existing, original)

    def test_text_categories_colors_and_priority_order(self):
        base = {'source': 'dialogue', 'keywords': ['提示'], 'name': '普通', 'channel': 'A',
                'intensity': 10, 'durationMs': 1000, 'cooldownMs': 0}
        engine = RuleEngine([base, dict(base, name='高优先', priority=80, textCategory='popup')])
        popup = {'source': 'dialogue', 'session': 's', 'eventId': 1, 'text': '提示',
                 'messageKind': 'popup', 'color': '#ff0000'}
        result = engine.process(popup)
        self.assertEqual(result['category'], 'popup')
        self.assertEqual(result['color'], '#ff0000')
        self.assertEqual([r['name'] for r in result['matches']], ['高优先', '普通'])
        battle = engine.process(dict(popup, eventId=2, messageKind='battle'))
        self.assertEqual(len(battle['matches']), 1)

    def test_profiles_preserve_empty_rules_and_isolate_settings(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ('A', 'B'):
                data = root / name / 'data'
                data.mkdir(parents=True)
                (data / 'System.json').write_text(json.dumps({'gameTitle': name}), encoding='utf-8')
            settings = {'gameFolder': str(root / 'A'), 'rules': [], 'cap': 15, 'translationFile': ''}
            a = migrate_profiles(settings)
            select_profile(settings, folder=root / 'B')
            settings['rules'] = [rule()]
            settings['cap'] = 7
            settings['logCategories'] = ['hit']
            b = settings['activeProfile']
            select_profile(settings, key=a)
            self.assertEqual(settings['rules'], [])
            self.assertEqual(settings['cap'], 15)
            select_profile(settings, key=b)
            self.assertEqual(settings['rules'][0]['audioName'], 'Voice')
            self.assertEqual(settings['cap'], 7)
            self.assertEqual(settings['logCategories'], ['hit'])

    def test_encrypted_audio_preview_and_path_boundary(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'data').mkdir()
            audio = root / 'audio' / 'se'
            audio.mkdir(parents=True)
            key = bytes(range(16))
            (root / 'data' / 'System.json').write_text(json.dumps({'encryptionKey': key.hex()}), encoding='utf-8')
            raw = b'OggS' + b'\x00' * 40
            encrypted = HEADER + bytes(b ^ key[i] for i, b in enumerate(raw[:16])) + raw[16:]
            (audio / 'Voice.rpgmvo').write_bytes(encrypted)
            decoded, mime = read_audio(root, 'se', 'Voice')
            self.assertEqual(decoded, raw)
            self.assertEqual(mime, 'audio/ogg')
            with self.assertRaises(ValueError):
                read_audio(root, 'se', '../Voice')

    def test_preview_http_range_never_emits_game_event(self):
        events = queue.Queue()
        server = start_server(0, 'secret', events)
        try:
            url = server.set_preview(b'OggS123456', 'audio/ogg', '<Voice>')
            with urllib.request.urlopen(url) as response:
                self.assertIn(b'&lt;Voice&gt;', response.read())
            media = url.replace('/listen/', '/media/')
            request = urllib.request.Request(media, headers={'Range': 'bytes=4-6'})
            with urllib.request.urlopen(request) as response:
                self.assertEqual(response.status, 206)
                self.assertEqual(response.read(), b'123')
            self.assertTrue(events.empty())
        finally:
            server.shutdown()
            server.server_close()
