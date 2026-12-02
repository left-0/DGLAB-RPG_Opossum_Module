import json
import queue
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'controller'))
from core import RuleEngine, install_plugin, validate_rule
from audio_export import export_game_audio
from media import _ogg_crc
from server import start_server
from transport import V4Transport


def rule(**kwargs):
    return dict({'name': '心形', 'keywords': ['♡', '♥'], 'channel': 'A',
                 'intensity': 50, 'durationMs': 1000, 'cooldownMs': 1000}, **kwargs)


def event(number=1, text='你好 ♡', session='game'):
    return {'session': session, 'eventId': number, 'source': 'dialogue', 'text': text}


class RulesTests(unittest.TestCase):
    def test_audio_exact_name_across_categories_preserves_text_rules(self):
        audio = rule(source='audio', audioKind='se', audioName='Voice1', cooldownMs=0)
        engine = RuleEngine([rule(keywords=['Voice1']), audio])
        make = lambda n, kind, name: {'source': 'audio', 'session': 'audio-game', 'eventId': n,
                                      'audioKind': kind, 'audioName': name}
        self.assertEqual(engine.process(make(1, 'se', 'Voice10'))['matches'], [])
        self.assertEqual(engine.process(make(2, 'bgm', 'Voice1'))['matches'], [audio])
        result = engine.process(make(3, 'se', 'voice/Voice1.rpgmvo'))
        self.assertEqual(len(result['matches']), 1)
        self.assertEqual(result['matches'][0]['source'], 'audio')
        self.assertIsNone(engine.process(make(3, 'se', 'voice/Voice1.rpgmvo')))
        self.assertEqual(len(engine.process(event(text='Voice1'))['matches']), 1)

    def test_audio_filename_matches_nested_asset_and_explicit_path_limits_directory(self):
        bare = rule(source='audio', audioName='julia_moan_2', cooldownMs=0)
        qualified = dict(bare, audioName=r'voice\julia_moan_2.mp3')
        engine = RuleEngine([bare, qualified])
        base = dict(source='audio', session='game', audioKind='se', durationMs=3000)
        result = engine.process(dict(base, eventId=1, audioName='voice/julia_moan_2'))
        self.assertEqual(result['matches'], [bare, qualified])
        result = engine.process(dict(base, eventId=2, audioName='other/julia_moan_2'))
        self.assertEqual(result['matches'], [bare])
        self.assertEqual(engine.process(dict(base, eventId=3, audioName='voice/julia_moan_20'))['matches'], [])

    def test_audio_cooldown_and_repeat_playback(self):
        now = [0.0]
        engine = RuleEngine([dict(rule(), source='audio', audioKind='se', audioName='folder/Voice1')], clock=lambda: now[0])
        make = lambda n: {'source': 'audio', 'session': 'audio-game', 'eventId': n,
                           'audioKind': 'se', 'audioName': 'folder/Voice1'}
        self.assertEqual(len(engine.process(make(1))['matches']), 1)
        self.assertEqual(engine.process(make(2))['matches'], [])
        now[0] = 1.1
        self.assertEqual(len(engine.process(make(3))['matches']), 1)

    def test_invalid_audio_events_and_rules(self):
        for changes in ({'audioName': ''}, {'audioName': '../Voice'}, {'audioName': 'D:/Voice'}):
            with self.assertRaises(ValueError):
                validate_rule(dict(rule(), source='audio', audioKind='se', audioName='Voice', **{}) | changes)
        with self.assertRaises(ValueError):
            RuleEngine([]).process({'source': 'audio', 'session': 's', 'eventId': 1, 'audioKind': 'se'})
        with self.assertRaises(ValueError):
            RuleEngine([]).process({'source': 'audio', 'session': 's', 'eventId': 1, 'audioKind': 'unknown', 'audioName': 'Voice'})

    def test_duplicates_and_reappearance(self):
        now = [0.0]
        engine = RuleEngine([rule()], clock=lambda: now[0])
        self.assertEqual(len(engine.process(event())['matches']), 1)
        self.assertIsNone(engine.process(event()))
        self.assertEqual(engine.process(event(2))['matches'], [])
        now[0] = 1.1
        self.assertEqual(len(engine.process(event(3))['matches']), 1)

    def test_translation_color_and_icon(self):
        engine = RuleEngine([rule(keywords=['更换伙伴']), rule(name='图标', keywords=['<icon:12>'])])
        engine.set_translations({'仲間を変える': '更换伙伴'})
        result = engine.process(event(text='\\C[2]仲間を変える\n\x1bI[12]'))
        self.assertEqual(len(result['matches']), 2)
        self.assertEqual(result['translated'], '更换伙伴')

    def test_unicode_variants(self):
        engine = RuleEngine([rule()])
        self.assertEqual(len(engine.process(event(text='♥\ufe0f'))['matches']), 1)

    def test_invalid_inputs(self):
        for changes in ({'intensity': 201}, {'durationMs': 0}, {'channel': 'C'}, {'keywords': ['']}, {'intensity': True}):
            with self.assertRaises(ValueError):
                validate_rule(rule(**changes))
        with self.assertRaises(ValueError):
            RuleEngine([rule()]).process({'text': '♡'})


class AudioExportTests(unittest.TestCase):
    def test_audio_format_variants_keep_ogg_fallback_and_distinct_directories(self):
        ogg = bytearray(b'OggS\x00\x02' + bytes(20) + b'\x01\x01\x00')
        ogg[22:26] = _ogg_crc(ogg).to_bytes(4, 'little')
        m4a = b'\x00\x00\x00\x18ftypM4A ' + bytes(12)
        fixtures = {
            'bgm/music.ogg_': ogg, 'bgm/music.m4a_': m4a,
            'se/music.m4a': m4a,
            'se/fallback.rpgmvo': b'corrupt', 'se/fallback.rpgmvm': m4a,
            'se/bad.ogg': b'corrupt', 'se/bad.m4a': b'corrupt',
        }
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'data').mkdir()
            (root / 'data' / 'System.json').write_text('{}', encoding='utf-8')
            for name, data in fixtures.items():
                path = root / 'audio' / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            report = export_game_audio(root)
            output = Path(report['output'])
            self.assertEqual((report['sourceFiles'], report['total'], report['exported'], report['failed']), (7, 4, 3, 1))
            self.assertEqual(report['duplicatesSkipped'], 2)
            self.assertEqual({row['file'] for row in report['files']},
                             {'audio/bgm/music.ogg', 'audio/se/music.m4a', 'audio/se/fallback.m4a'})
            self.assertEqual((output / 'audio/bgm/music.ogg').read_bytes(), ogg)
            self.assertEqual((output / 'audio/se/fallback.m4a').read_bytes(), m4a)
            self.assertEqual((root / 'audio/bgm/music.m4a_').read_bytes(), m4a)


class InstallationTests(unittest.TestCase):
    def test_backup_and_idempotence(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            js = root / 'www' / 'js'
            js.mkdir(parents=True)
            (js / 'rpg_core.js').write_text('// MV', encoding='utf-8')
            original = '// existing\nvar $plugins = [{"name":"Existing","status":true}];\n'
            (js / 'plugins.js').write_text(original, encoding='utf-8')
            plugin = root / 'source.js'
            plugin.write_text('// plugin', encoding='utf-8')
            backup = install_plugin(root, plugin, 17321, 'abc')
            self.assertEqual((backup / 'plugins.js').read_text(encoding='utf-8'), original)
            install_plugin(root, plugin, 17321, 'def')
            text = (js / 'plugins.js').read_text(encoding='utf-8')
            self.assertEqual(text.count('"name": "DungeonTextBridge"'), 1)
            self.assertIn('"Token": "def"', text)
            self.assertIn('"Existing"', text)

    def test_nonstandard_script_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            js = root / 'js'
            js.mkdir()
            (js / 'rmmz_core.js').touch()
            original='var $plugins = generatePlugins();'
            (js / 'plugins.js').write_text(original, encoding='utf-8')
            source=root/'source.js';source.write_text('// bridge')
            backup=install_plugin(root,source,17321,'abc')
            self.assertEqual((backup/'plugins.js').read_text(encoding='utf-8'),original)
            self.assertTrue((js/'plugins.js').read_text(encoding='utf-8').startswith(original))
            install_plugin(root,source,17321,'def')
            self.assertEqual((js/'plugins.js').read_text(encoding='utf-8').count('DGLAB_RPG_RUNTIME_BEGIN'),1)


class FakeSocket:
    def __init__(self):
        self.frames = []

    def send(self, text):
        self.frames.append(json.loads(text))


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.messages = []
        self.client = V4Transport(lambda kind, value: self.messages.append((kind, value)))
        self.client.connected = True
        self.client.ws = FakeSocket()
        self.client.devices = {'app': {'ovc': {'slotId': 'ovc', 'type': 'OVC_1', 'slotState': {'hasDevice': True}}}}

    def test_pulse_and_intensity_are_sent_together_and_limited(self):
        self.client.play(('app', 'ovc'), rule(), 20)
        frames = self.client.ws.frames
        self.assertEqual(len(frames), 2)
        self.assertEqual(frames[0]['data']['data']['v'], 20)
        self.assertEqual(frames[1]['data']['data']['v'], ['0A0A0A0A64646464'] * 10)
        self.assertTrue(frames[1]['data']['data']['im'])

    def test_ab_rule_outputs_identical_values_on_both_channels(self):
        self.client.play(('app', 'ovc'), rule(channel='AB'), 20)
        frames = [frame['data']['data'] for frame in self.client.ws.frames]
        self.assertEqual([frame['c'] for frame in frames], [0, 0, 1, 1])
        self.assertEqual([frame['v'] for frame in frames if frame['t'] == 4], [20, 20])
        self.assertEqual(frames[1]['v'], frames[3]['v'])
        self.assertTrue(all(frame['d'] == 1000 and frame['im'] for frame in frames))

    def test_selected_wave_frames_are_sent_with_chunk_offset(self):
        frames=['0A0A0A0A01020304','0A0A0A0A05060708']
        self.client.play(('app','ovc'),dict(rule(durationMs=300),_waveFrames=frames,_waveOffsetMs=100,waveformLoop='loop'),20)
        payload=self.client.ws.frames[1]['data']['data']
        self.assertEqual(payload['v'],[frames[1],frames[0],frames[1]])
        self.client.ws.frames.clear()
        self.client.play(('app','ovc'),dict(rule(durationMs=300),_waveFrames=frames,_waveOffsetMs=400,waveformPeriodFactor=2,waveformIntervalMs=100),20)
        payload=self.client.ws.frames[1]['data']['data']
        self.assertEqual(payload['v'],['0A0A0A0A00000000','0A0A0A0A01010202','0A0A0A0A03030404'])

    def test_reject_other_devices_and_disconnected_bluetooth(self):
        self.client.devices['app']['ovc']['type'] = 'COYOTE_030'
        with self.assertRaises(ValueError):
            self.client.play(('app', 'ovc'), rule(), 20)
        self.client.devices['app']['ovc']['type'] = 'OVC_1'
        self.client.devices['app']['ovc']['slotState']['hasDevice'] = False
        with self.assertRaises(ValueError):
            self.client.play(('app', 'ovc'), rule(), 20)
        self.assertEqual(self.client.ws.frames, [])

    def test_stop_scoped_to_selected_device(self):
        self.client.stop(('app', 'ovc'))
        frames = self.client.ws.frames
        self.assertEqual(frames[0]['data']['m'], 'device.op.clear')
        self.assertEqual(frames[0]['data']['data'], {'s': 'ovc'})
        self.assertEqual([f['data']['data']['v'] for f in frames[1:]], [0, 0])

    def test_audio_stop_clears_only_requested_channel(self):
        self.client.stop_channels(('app','ovc'),['B'])
        frames=self.client.ws.frames
        self.assertEqual(len(frames),2)
        self.assertEqual(frames[0]['data']['m'],'device.op.clear')
        self.assertEqual(frames[0]['data']['data'],{'s':'ovc','c':1})
        self.assertEqual(frames[1]['data']['data'],{'s':'ovc','c':1,'t':7,'v':0})

    def test_snapshot_patch_response_and_disconnect(self):
        self.client.receive({'type': 'message', 'clientId': 'app', 'data': {'t': 'ev', 'ev': 'slots.patch',
            'slots': [{'slotId': 'ovc', 'slotState': {'hasDevice': False}}]}})
        self.assertFalse(self.client.available()[0]['slotState']['hasDevice'])
        self.client.receive({'type': 'client_disconnected', 'clientId': 'app'})
        self.assertEqual(self.client.available(), [])
        self.assertTrue(any(kind == 'disconnected' for kind, _ in self.messages))

    def test_pair_url_encoding(self):
        from urllib.parse import parse_qs, urlsplit
        for base in ['wss://example.com/v4', 'wss://example.com/custom/', 'ws://127.0.0.1:2000']:
            self.client.receive({'type': 'hello', 'clientId': 'a/b+'}, base)
            pair = [value for kind, value in self.messages if kind == 'pair'][-1]
            nested = parse_qs(urlsplit(pair).query)['url'][0]
            self.assertEqual(urlsplit(nested).path, urlsplit(base).path)
            self.assertEqual(parse_qs(urlsplit(nested).query)['tid'], ['a/b+'])
            self.assertEqual(self.client.app_socket_url, nested)
        self.client.closed(1000, '')
        self.assertEqual(self.client.app_socket_url, '')
        self.assertEqual(self.client.pairing_url, '')
        self.assertIn(('pair', ''), self.messages)


class ServerTests(unittest.TestCase):
    def test_loopback_authentication_and_event_delivery(self):
        events = queue.Queue(maxsize=2)
        server = start_server(0, 'secret', events)
        try:
            url = f'http://127.0.0.1:{server.server_port}/event'
            def post(token):
                body = json.dumps(dict(event(), token=token)).encode()
                return urllib.request.urlopen(urllib.request.Request(url, data=body,
                    headers={'Content-Type': 'text/plain;charset=UTF-8'}), timeout=3)
            for token in ['wrong', '错误']:
                with self.assertRaises(urllib.error.HTTPError) as error:
                    post(token)
                self.assertEqual(error.exception.code, 403)
            with post('secret') as response:
                self.assertEqual(response.status, 202)
            kind, received = events.get(timeout=1)
            self.assertEqual(kind, 'event')
            self.assertNotIn('token', received)
            self.assertEqual(received['text'], '你好 ♡')
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    unittest.main()
