import json
import os
import sys
import tempfile
import unittest
from collections import OrderedDict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'controller'))
from core import RuleEngine,validate_rule
from features import OutputScheduler,audio_rows
from waveforms import WaveLibrary,render_frames,validate_wave,read_library,generate_wave
from wave_ui import WaveMixin
from hotkeys import parse_hotkey
from media import read_audio,read_duration
from connections import ConnectionMixin


def rule(**changes):
    return dict({'name':'多音频','source':'audio','audioKind':'se','audioName':['Load2','Decision2'],
        'channel':'AB','intensity':10,'durationMs':'s-d','cooldownMs':0},**changes)


class UpgradeTests(unittest.TestCase):
    def test_audio_array_without_category_matches_exact_members(self):
        audio = rule()
        del audio['audioKind']
        engine=RuleEngine([audio])
        def event(n,kind,name):return {'source':'audio','session':'group','eventId':n,'audioKind':kind,'audioName':name,'durationMs':n*1000}
        self.assertEqual(len(engine.process(event(1,'se','Load2'))['matches']),1)
        self.assertEqual(len(engine.process(event(2,'se','Decision2.ogg_'))['matches']),1)
        self.assertEqual(engine.process(event(3,'se','Load20'))['matches'],[])
        self.assertEqual(engine.process(event(4,'bgm','Load2'))['matches'],[audio])
        for changes in ({'audioName':[]},{'audioName':['Load2',12]},{'source':'dialogue','keywords':['x']}):
            with self.assertRaises(ValueError):validate_rule(rule(**changes))

    def test_per_event_duration_factor_and_long_audio_loop(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'waves.json';p.write_text(json.dumps({'waveforms':{'ALARM':{'name':'周期','channels':{'A':['0A0A0A0A01020304'],'B':['0A0A0A0A05060708']}}}}))
            fake=SimpleNamespace(settings={'gameFolder':temp,'longAudioWaveform':'ALARM','waveLoop':'once'},
                duration_factor=SimpleNamespace(get=lambda:'1.5'),wave_duration_cache={},waves=WaveLibrary(p))
            small=WaveMixin.prepare_rule(fake,rule(),{'source':'audio','audioKind':'se','durationMs':2000})
            long=WaveMixin.prepare_rule(fake,rule(),{'source':'audio','audioKind':'se','durationMs':8000})
            bgs=WaveMixin.prepare_rule(fake,rule(),{'source':'audio','audioKind':'bgs','durationMs':2000})
            self.assertEqual((small['durationMs'],long['durationMs']),(3000,12000))
            self.assertEqual(long['waveformLoop'],'loop')
            self.assertEqual(bgs['_waveChannels']['A'],['0A0A0A0A01020304'])
            self.assertEqual(small['_waveChannels']['A'],['0A0A0A0A64646464'])

    def test_wave_loop_once_pingpong_and_chunk_phase(self):
        frames=['0A0A0A0A01010101','0A0A0A0A02020202','0A0A0A0A03030303']
        self.assertEqual(render_frames(frames,0,500),frames+frames[:2])
        self.assertEqual(render_frames(frames,0,500,'once')[-2:],['0A0A0A0A00000000']*2)
        self.assertEqual(render_frames(frames,0,500,'pingpong'),frames+[frames[1],frames[0]])
        clock=[0.0];sent=[];scheduler=OutputScheduler(sent.append,lambda:clock[0])
        scheduler.submit(dict(rule(durationMs=12000,channel='A'),_waveFrames=frames))
        clock[0]=4.9;scheduler.tick()
        self.assertEqual(sent[-1]['_waveOffsetMs'],4900)
        self.assertEqual(render_frames(frames,sent[-1]['_waveOffsetMs'],100),[frames[1]])
        scheduler.clear();scheduler.submit(dict(rule(durationMs=1000,channel='A'),_continuous=True))
        clock[0]=100;scheduler.tick();self.assertEqual(sent[-1]['durationMs'],5000)
        scheduler.clear();self.assertEqual(scheduler.active,{})

    def test_wave_validation_and_hotkeys(self):
        good={'name':'波形','channels':{'A':['0A0A0A0A00016432'],'B':['0A0A0A0A64646464']}}
        self.assertEqual(validate_wave(good),good)
        self.assertEqual(read_library({'waveforms':{'CUSTOM':good}})['CUSTOM'],good)
        for frame in ['bad','0A0A0A0A65646464']:
            with self.assertRaises(ValueError):validate_wave(dict(good,channels={'A':[frame],'B':good['channels']['B']}))
        self.assertEqual(parse_hotkey('Ctrl+Alt+F6'),(0x4003,117))
        with self.assertRaises(ValueError):parse_hotkey('F6')
        for shape in ('constant','up','down','pulse','sine'):
            wave=generate_wave('生成',shape,2000,10,70)
            self.assertEqual(len(wave['channels']['A']),20)
            self.assertTrue(all(10<=v<=70 for f in wave['channels']['A'] for v in bytes.fromhex(f)[4:]))
        with self.assertRaises(ValueError):generate_wave('无效','up',2000,70,10)

    def test_sort_and_unique_audio_records(self):
        history=OrderedDict((str(i),{'audioKind':kind,'audioName':name,'durationMs':duration,'time':'12:00:00'})
            for i,(kind,name,duration) in enumerate([('se','Zulu',2000),('se','Alpha',3000),('se','Zulu',2500),('bgm','Zulu',1000)],1))
        rows=audio_rows(history,True,('name',False))
        self.assertEqual(len(rows),3)
        self.assertEqual(rows[0][1]['audioName'],'Alpha')
        self.assertEqual([v['count'] for _,v in rows if v['audioKind']=='se' and v['audioName']=='Zulu'],[2])
        self.assertEqual(audio_rows(history,False,('duration',True))[0][1]['durationMs'],3000)

    def test_direct_search_pauses_after_two_minutes(self):
        calls=[]
        fake=SimpleNamespace(direct_search_started=10,target_ready=lambda:False,direct_search_paused=False,
            disconnect=lambda:calls.append('disconnect'),link_status=SimpleNamespace(set=lambda v:calls.append(v)),log=lambda v:calls.append(v))
        with patch('connections.time.monotonic',return_value=130):ConnectionMixin.auto_tick(fake)
        self.assertTrue(fake.direct_search_paused)
        self.assertEqual(calls[0],'disconnect')

    def test_real_user_game_audio_compatibility_when_present(self):
        fixture=os.environ.get('DGLAB_TEST_AUDIO_CASES')
        if not fixture:self.skipTest('Set DGLAB_TEST_AUDIO_CASES to a local JSON fixture list')
        cases=json.loads(Path(fixture).read_text(encoding='utf-8'))
        for root,kind,name in cases:
            if not Path(root).exists():continue
            data,mime=read_audio(root,kind,name)
            self.assertEqual(mime,'audio/ogg');self.assertTrue(data.startswith(b'OggS'))
            self.assertGreater(read_duration(root,kind,name),5000)
