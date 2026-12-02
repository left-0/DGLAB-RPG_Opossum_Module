import io
import os
import json
from pathlib import Path
import sys
import tempfile
import threading
import shutil
import unittest
import wave

sys.path.insert(0, str(Path(__file__).resolve().parent.parent/'controller'))
from audio_export import export_game_audio
from core import RuleEngine, validate_rule
from features import batch_update_rules, import_rules, split_audio_rules
from media import HEADER, _ogg_crc, read_audio
from waveforms import render_frames, cycle_ms


class V08Tests(unittest.TestCase):
    def test_audio_import_stores_members_separately_and_preserves_parameters(self):
        grouped=dict(name='一组声音',source='audio',audioKind='se',audioName=['Load2','Decision2'],channel='AB',intensity=23,durationMs='s-d',cooldownMs=5000,priority=30,waveformId='ALARM',waveformPeriodFactor=1.5,waveformIntervalMs=500)
        result,count=import_rules([],{'rules':[grouped]})
        self.assertEqual(count,2)
        self.assertEqual([r['audioName'] for r in result],['Load2','Decision2'])
        self.assertEqual([r['name'] for r in result],['一组声音 · Load2','一组声音 · Decision2'])
        for rule in result:
            for key in ('durationMs','cooldownMs','priority','waveformId','waveformPeriodFactor','waveformIntervalMs','channel','intensity'):
                self.assertEqual(rule[key],grouped[key])
        repeated,added=import_rules(result,{'rules':[grouped]})
        self.assertEqual((repeated,added),(result,0))
        engine=RuleEngine(result,lambda:0.0)
        for index,name in enumerate(('Load2','Decision2'),1):
            matches=engine.process(dict(source='audio',session='separate',eventId=index,audioKind='se',audioName=name))['matches']
            self.assertEqual(len(matches),1)  # Separate sounds no longer share a cooldown.

    def test_audio_split_is_atomic_and_keeps_keyword_groups(self):
        text=dict(name='文字',keywords=['发情','挑逗'],channel='AB',intensity=10,durationMs=1000,cooldownMs=0)
        audio=dict(name='声音',source='audio',audioKind='se',audioName=['Load2','load2.ogg','Decision2'],channel='AB',intensity=10,durationMs='s-d',cooldownMs=0)
        result,count=import_rules([text],[audio])
        self.assertEqual(count,2);self.assertEqual(result[0],text)
        with self.assertRaises(ValueError):import_rules([text],[audio,dict(audio,audioName=['Bad',12])])
        self.assertEqual(text['keywords'],['发情','挑逗'])
        self.assertIsInstance(audio['audioName'],list)
        with self.assertRaises(ValueError):split_audio_rules([audio],limit=1)

    def test_scaled_period_gap_and_chunk_phase(self):
        frames=['0A0A0A0A0A141E28','0A0A0A0A323C4650']
        # Slowing the wave repeats samples without changing sample levels.
        self.assertEqual(render_frames(frames,0,100,'loop',2,100),['0A0A0A0A0A0A1414'])
        self.assertEqual(render_frames(frames,400,100,'loop',2,100),['0A0A0A0A00000000'])
        self.assertEqual(render_frames(frames,500,100,'loop',2,100),['0A0A0A0A0A0A1414'])
        continuous=render_frames(frames,0,1000,'loop',0.5,100)
        self.assertEqual(continuous[:5]+render_frames(frames,500,500,'loop',0.5,100),continuous)
        self.assertEqual(render_frames(frames,200,100,'once',0.5,100),['0A0A0A0A00000000'])
        self.assertEqual(cycle_ms(20,'loop',1.5,500),3500)
        self.assertEqual(cycle_ms(20,'once',1.5,500),3000)

    def test_timing_validation_and_atomic_batch(self):
        rule=dict(name='语音',source='audio',audioKind='voice',audioName='actor01/sample',channel='AB',intensity=10,durationMs='s-d',cooldownMs=0)
        validate_rule(rule)
        result=RuleEngine([rule]).process(dict(source='audio',audioKind='voice',audioName='actor01/sample.ogg',session='voice',eventId=1))
        self.assertEqual(len(result['matches']),1)
        updated,count=batch_update_rules([rule],[0],{'waveformPeriodFactor':2.5,'waveformIntervalMs':750})
        self.assertEqual(count,1);self.assertNotIn('waveformPeriodFactor',rule)
        self.assertEqual(updated[0]['waveformPeriodFactor'],2.5)
        for change in ({'waveformPeriodFactor':float('nan')},{'waveformPeriodFactor':0},{'waveformIntervalMs':-1},{'waveformIntervalMs':1.5}):
            with self.assertRaises(ValueError):validate_rule(dict(rule,**change))

    def test_export_keeps_originals_structure_and_reports_bad_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);content=root/'www'
            (content/'data').mkdir(parents=True)
            (content/'data/System.json').write_text(json.dumps({'encryptionKey':''}))
            buffer=io.BytesIO()
            with wave.open(buffer,'wb') as output:
                output.setnchannels(1);output.setsampwidth(2);output.setframerate(8000);output.writeframes(bytes(1600))
            data=buffer.getvalue()
            for relative in ('audio/se/hit.wav','audio/voice/actor01/line.wav','voice/separate.wav','audio/001/line.wav'):
                path=content/relative;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
            bad=content/'audio/se/bad.rpgmvo';bad.write_bytes(b'bad')
            original={p:p.read_bytes() for p in content.rglob('*') if p.is_file()}
            report=export_game_audio(root)
            self.assertEqual((report['exported'],report['failed']),(4,1))
            output=Path(report['output']);self.assertTrue(output.is_relative_to(root/'DGLAB-RPG_可播放音频'))
            for relative in ('audio/se/hit.wav','audio/voice/actor01/line.wav','voice/separate.wav','audio/001/line.wav'):
                self.assertEqual((output/relative).read_bytes(),data)
            self.assertTrue(all(p.read_bytes()==raw for p,raw in original.items()))
            for kind,name in [('voice','actor01/line'),('voice','separate'),('other','001/line')]:
                self.assertEqual(read_audio(root,kind,name)[0],data)
            cancel=threading.Event();cancel.set()
            cancelled=export_game_audio(root,cancel=cancel)
            self.assertTrue(cancelled['cancelled']);self.assertEqual(cancelled['exported'],0)
            self.assertNotEqual(cancelled['output'],report['output'])
            with self.assertRaises(ValueError):read_audio(root,'voice','../se/hit')

    def test_hidden_mz_database_exports_and_previews_both_audio_formats(self):
        key = bytes(range(16))

        def encrypt(data):
            return HEADER + bytes(value ^ mask for value, mask in zip(data[:16], key)) + data[16:]

        def ogg_page(flag, sequence):
            header = b'OggS\x00' + bytes([flag]) + bytes(8) + bytes.fromhex('01234567')
            page = bytearray(header + sequence.to_bytes(4, 'little') + bytes(4) + b'\x01\x06vorbis')
            page[22:26] = _ogg_crc(page).to_bytes(4, 'little')
            return bytes(page)

        ogg = ogg_page(2, 0) + ogg_page(4, 1)
        m4a = b'\x00\x00\x00\x18ftypM4A \x00\x00\x00\x00isommp42' + bytes(16)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'data').mkdir()
            (root/'data/System.json').write_text('cTNotReadableAsJson==', encoding='utf-8')
            audio = root/'audio/bgm'
            audio.mkdir(parents=True)
            (audio/'first.m4a_').write_bytes(encrypt(m4a))
            (audio/'last.ogg_').write_bytes(encrypt(ogg))
            report = export_game_audio(root)
            self.assertEqual((report['exported'], report['failed']), (2, 0))
            self.assertEqual((Path(report['output'])/'audio/bgm/first.m4a').read_bytes(), m4a)
            self.assertEqual((Path(report['output'])/'audio/bgm/last.ogg').read_bytes(), ogg)
            self.assertEqual(read_audio(root, 'bgm', 'first'), (m4a, 'audio/mp4'))
            self.assertEqual(read_audio(root, 'bgm', 'last'), (ogg, 'audio/ogg'))

    def test_encrypted_real_sample_export_when_present(self):
        fixture=os.environ.get('DGLAB_TEST_ENCRYPTED_GAME')
        if not fixture:self.skipTest('Set DGLAB_TEST_ENCRYPTED_GAME to an owned test fixture')
        original=Path(fixture)
        source=original/'audio/bgs/HDN控えめに喘ぐ2.rpgmvo'
        if not source.is_file():self.skipTest('用户音频不在当前机器')
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'data').mkdir();(root/'audio/bgs').mkdir(parents=True)
            shutil.copy2(original/'data/System.json',root/'data/System.json')
            shutil.copy2(source,root/'audio/bgs/sample.rpgmvo')
            report=export_game_audio(root)
            self.assertEqual((report['exported'],report['failed']),(1,0))
            result=Path(report['output'])/'audio/bgs/sample.ogg'
            self.assertEqual(result.read_bytes(),read_audio(root,'bgs','sample')[0])
            self.assertGreater(report['files'][0]['durationMs'],30000)
