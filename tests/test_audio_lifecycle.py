from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'controller'))
from core import RuleEngine
from features import OutputScheduler
from wave_ui import WaveMixin
from types import SimpleNamespace


def audio(number=1,action='start',playback='p1',session='game',**changes):
    return dict(source='audio',session=session,eventId=number,audioAction=action,playbackId=playback,
                audioKind='bgs',audioName='Long',durationMs=50000,**changes)


class AudioLifecycleTests(unittest.TestCase):
    def test_same_clock_tick_preserves_event_order_across_reverse_decode_completion(self):
        sent = []
        scheduler = OutputScheduler(sent.append, lambda: 1.)
        first_order, second_order = scheduler.reserve_order(), scheduler.reserve_order()
        rule = dict(name='new', channel='A', intensity=10, durationMs=5000, priority=10,
                    _audioPlayback=('game', 'new'), _outputOrder=second_order)
        scheduler.submit(rule)
        self.assertFalse(scheduler.submit(dict(rule, name='old', _audioPlayback=('game', 'old'), _outputOrder=first_order)))
        self.assertEqual(len(sent), 1)
        self.assertEqual(scheduler.active['A']['rule']['name'], 'new')

    def test_short_audio_natural_end_resumes_long_audio_at_current_position(self):
        clock, sent = [0.], []
        scheduler = OutputScheduler(sent.append, lambda: clock[0])
        long = dict(name='long', channel='A', intensity=10, durationMs=10000, priority=10,
                    _audioPlayback=('game', 'long'), _waveStartMs=125)
        scheduler.submit(long)
        clock[0] = 1
        scheduler.submit(dict(long, name='short', durationMs=200, _audioPlayback=('game', 'short')))
        clock[0] = 1.25
        scheduler.tick()
        self.assertEqual(sent[-1]['name'], 'long')
        self.assertEqual(sent[-1]['_waveOffsetMs'], 1375)
        self.assertEqual(scheduler.active['A']['end'], 10.)
        clock[0] = 10.1
        scheduler.tick()
        self.assertFalse(scheduler.active)
        self.assertFalse(scheduler.ongoing_audio)

    def test_explicit_stop_defers_resume_until_device_clear_and_keeps_b_independent(self):
        clock, sent = [0.], []
        scheduler = OutputScheduler(sent.append, lambda: clock[0])
        long = dict(name='long', channel='AB', intensity=10, durationMs=10000,
                    _audioPlayback=('game', 'long'))
        scheduler.submit(long)
        original_b = scheduler.active['B']
        clock[0] = .2
        scheduler.submit(dict(long, name='short', channel='A', _audioPlayback=('game', 'short')))
        before = len(sent)
        clock[0] = .5
        channels = scheduler.cancel_audio('game', 'short')
        self.assertEqual(channels, ['A'])
        self.assertEqual(len(sent), before)
        scheduler.resume_channels(channels)
        self.assertEqual(sent[-1]['_audioPlayback'], ('game', 'long'))
        self.assertEqual(sent[-1]['_waveOffsetMs'], 500)
        self.assertIs(scheduler.active['B'], original_b)
        scheduler.clear()
        clock[0] = 1
        scheduler.tick()
        self.assertEqual(len(sent), before+1)

    def test_lower_priority_live_audio_waits_but_stopped_or_expired_audio_never_resumes(self):
        clock, sent = [0.], []
        scheduler = OutputScheduler(sent.append, lambda: clock[0])
        base = dict(name='high', channel='A', intensity=10, durationMs=3000, priority=90,
                    _audioPlayback=('game', 'high'))
        scheduler.submit(base)
        clock[0] = .5
        lower = dict(base, name='lower', priority=1, durationMs=10000, _audioPlayback=('game', 'lower'))
        self.assertFalse(scheduler.submit(lower))
        self.assertTrue(scheduler.is_audio_waiting(lower))
        scheduler.submit(dict(lower, name='ended', durationMs=100, _audioPlayback=('game', 'ended')))
        stopped = dict(lower, name='stopped', _audioPlayback=('game', 'stopped'))
        scheduler.submit(stopped)
        self.assertEqual(scheduler.cancel_audio('game', 'stopped'), [])
        clock[0] = 3.1
        scheduler.tick()
        self.assertEqual(sent[-1]['name'], 'lower')
        self.assertEqual(sent[-1]['_waveOffsetMs'], 2600)
        self.assertFalse(any(entry['rule']['name'] in ('ended', 'stopped') for entry in scheduler.ongoing_audio.values()))

    def test_late_analysis_cannot_preempt_a_newer_sound_and_loop_updates_replace_own_instance(self):
        clock, sent = [1.], []
        scheduler = OutputScheduler(sent.append, lambda: clock[0])
        new = dict(name='new', channel='A', intensity=10, durationMs=10000, priority=10,
                   _audioPlayback=('game', 'new'), _audioEventTime=.5)
        scheduler.submit(new)
        older = dict(new, name='older', _audioPlayback=('game', 'older'), _audioEventTime=.1)
        self.assertFalse(scheduler.submit(older))
        self.assertEqual(sent[-1]['name'], 'new')
        scheduler.submit(dict(older, _audioEventTime=.2))
        self.assertEqual(len(scheduler.ongoing_audio), 2)
        clock[0] = 2
        channels = scheduler.cancel_audio('game', 'new')
        scheduler.resume_channels(channels)
        self.assertEqual(sent[-1]['name'], 'older')
        self.assertEqual(sent[-1]['_waveOffsetMs'], 1000)
        self.assertEqual(len(scheduler.ongoing_audio), 1)

    def test_looping_loudness_follows_the_exact_unpadded_audio_cycle_until_stopped(self):
        rule = dict(name='native loop', source='audio', channel='A', intensity=10, durationMs='s-d',
                    waveformId='loudness')
        result = dict(source='audio', session='loop', playbackId='p1', audioKind='bgs', audioName='loop',
                      durationMs=125, loop=True, _receivedAt=0)
        app = SimpleNamespace(duration_factor=SimpleNamespace(get=lambda: '1'), settings={})
        ready = WaveMixin.prepare_rule(app, rule, result, loudness=((-20., -30., -40., -20., -35.), 125))
        self.assertTrue(ready['_continuous'])
        clock, sent = [0.], []
        scheduler = OutputScheduler(sent.append, lambda: clock[0])
        ready['_waveFrames'] = ready['_waveChannels']['A']
        scheduler.submit(ready)
        samples = [value for frame in sent[-1]['_waveFrames'] for value in bytes.fromhex(frame)[4:]]
        self.assertEqual(samples[:5], samples[5:10])
        self.assertNotEqual(samples[5:8], [0, 0, 0])
        clock[0] = 12.4
        scheduler.tick()
        self.assertTrue(scheduler.active)
        self.assertEqual(sent[-1]['_audioPositionMs'], 12400)
        self.assertEqual(scheduler.cancel_audio('loop', 'p1'), ['A'])
        scheduler.resume_channels(['A'])
        self.assertFalse(scheduler.active)
        engine = RuleEngine([])
        self.assertTrue(engine.process(audio(loop=True))['loop'])

    def test_audio_loop_retriggers_until_stopped_and_same_name_can_replay(self):
        clock=[0.0];sent=[]
        rule=dict(name='音乐循环',source='audio',audioKind='bgs',audioName='Long',channel='A',intensity=10,durationMs=1000,cooldownMs=0)
        engine=RuleEngine([rule],lambda:clock[0]);scheduler=OutputScheduler(sent.append,lambda:clock[0])
        for i in range(3):
            clock[0]=i
            event=engine.process(audio(i+1,loopIndex=i))
            self.assertEqual(event['loopIndex'],i)
            self.assertEqual(len(event['matches']),1)
            scheduler.submit(dict(event['matches'][0],_audioPlayback=(event['session'],event['playbackId'])))
        self.assertEqual(len(sent),3)
        stop=engine.process(audio(4,action='stop'))
        self.assertEqual(scheduler.cancel_audio(stop['session'],stop['playbackId']),['A'])
        self.assertIsNone(engine.process(audio(5,loopIndex=3)))
        self.assertEqual(len(engine.process(audio(6,playback='p2'))['matches']),1)

    def test_stop_does_not_match_rules_or_consume_cooldown_and_reordered_start_is_ignored(self):
        clock=[0.0]
        rule=dict(name='BGS',source='audio',audioKind='bgs',audioName='Long',channel='AB',intensity=10,durationMs='s-d',cooldownMs=1000)
        engine=RuleEngine([rule],lambda:clock[0])
        stopped=engine.process(audio(action='stop'))
        self.assertEqual(stopped['matches'],[])
        self.assertIsNone(engine.process(audio(2)))
        self.assertEqual(len(engine.process(audio(3,playback='p2'))['matches']),1)
        self.assertEqual(engine.process(audio(4,action='stop',playback='p2'))['matches'],[])
        clock[0]=1.1
        self.assertEqual(len(engine.process(audio(5,playback='p3'))['matches']),1)
        self.assertIsNone(engine.process(audio(5,playback='p3')))
        for changes in ({'audioAction':'unknown'},{'playbackId':None},{'playbackId':[]}):
            bad=dict(audio(6,action='stop'),**changes)
            with self.assertRaises(ValueError):engine.process(bad)

    def test_cancel_only_own_instance_never_later_sound_or_manual_channel(self):
        clock=[0.0];sent=[]
        scheduler=OutputScheduler(sent.append,lambda:clock[0])
        rule=dict(name='长音频',channel='AB',intensity=10,durationMs=50000,_audioPlayback=('game','p1'))
        scheduler.submit(rule)
        scheduler.submit(dict(rule,channel='B',_audioPlayback=('game','p2')))
        self.assertEqual(scheduler.cancel_audio('other-game','p1'),[])
        self.assertEqual(scheduler.cancel_audio('game','p1'),['A'])
        self.assertEqual(list(scheduler.active),['B'])
        self.assertEqual(scheduler.cancel_audio('game','p1'),[])
        clock[0]=6;scheduler.tick()
        self.assertEqual(sent[-1]['_audioPlayback'],('game','p2'))
        scheduler.submit(dict(name='手动',channel='B',intensity=10,durationMs=5000,priority=100))
        self.assertEqual(scheduler.cancel_audio('game','p2'),[])
        self.assertEqual(scheduler.active['B']['rule']['name'],'手动')
