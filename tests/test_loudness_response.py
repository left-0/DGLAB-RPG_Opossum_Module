from pathlib import Path
from types import SimpleNamespace
from io import BytesIO
import json
import math
import sys
import unittest
import wave

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'controller'))
from core import validate_rule
from features import batch_update_rules, import_rules, rule_defaults
from loudness import make_loudness_frames, make_loudness_samples, gate_loudness_frames, measure_rms
from rule_parameters import DEFAULT_KEYS, FIELD_DEFAULTS, RULE_FIELD_KEYS, parse_field
from wave_ui import WaveMixin
from waveforms import loudness_response


def audio_rule(**changes):
    return dict(dict(name='脉冲',source='audio',audioName='pulse',channel='AB',intensity=10,
                     durationMs='s-d',cooldownMs=0,waveformId='loudness'),**changes)


class LoudnessResponseTests(unittest.TestCase):
    def test_contrast_expands_each_clip_around_its_midpoint_without_moving_time(self):
        levels=[-60,-56,-50,-44,-40]
        curve=[[-60,0],[-40,100]]
        raw=make_loudness_samples(levels,'custom',curve,contrast=1,release_ms=0)
        enhanced=make_loudness_samples(levels,'custom',curve,contrast=1.5,release_ms=0)
        self.assertEqual(raw,[0,20,50,80,100])
        self.assertEqual(enhanced,[0,11,50,89,100])
        self.assertEqual(len(enhanced),len(raw))
        stronger=make_loudness_samples(levels,'custom',curve,contrast=3,release_ms=0)
        self.assertLess(stronger[1],enhanced[1])
        self.assertGreater(stronger[3],enhanced[3])

    def test_contrast_remains_monotonic_symmetric_and_bounded(self):
        for contrast in (1,1.5,2,4):
            samples=make_loudness_samples(range(-120,1),'custom',[[-120,0],[0,100]],contrast=contrast,release_ms=0)
            self.assertEqual(samples,sorted(samples))
            self.assertEqual((samples[0],samples[60],samples[-1]),(0,50,100))
            # The existing sub-2.5-percent silence gate may remove the smallest values.
            self.assertTrue(all(abs(samples[i]+samples[-i-1]-100)<=2 for i in range(3,118) if samples[i] and samples[-i-1]))

    def test_fast_release_separates_short_pulses_and_keeps_attack_positions(self):
        levels=[-20,-120,-120,-120]*4
        quick=make_loudness_samples(levels,'fixed',contrast=1)
        previous=make_loudness_samples(levels,'fixed',contrast=1,release_ms=60)
        instant=make_loudness_samples(levels,'fixed',contrast=1,release_ms=0)
        self.assertEqual(quick[:4],[100,8,0,0])
        self.assertEqual(previous[:4],[100,66,43,29])
        self.assertEqual(instant[:4],[100,0,0,0])
        self.assertEqual([i for i,v in enumerate(quick) if v==100],[0,4,8,12])
        self.assertEqual(len(quick),len(levels))

    def test_measured_pcm_pulses_keep_sample_count_period_and_silent_gaps(self):
        data=BytesIO()
        with wave.open(data,'wb') as writer:
            writer.setparams((1,2,8000,0,'NONE',''))
            writer.writeframes(b''.join((int(16000*math.sin(i*.4)) if i%800<200 else 0).to_bytes(2,'little',signed=True) for i in range(3200)))
        with wave.open(BytesIO(data.getvalue()),'rb') as reader:levels,duration=measure_rms(reader)
        samples=make_loudness_samples(levels,'fixed')
        self.assertEqual((duration,len(levels),len(samples)),(400,16,16))
        self.assertTrue(all(samples[i]>90 for i in (0,4,8,12)))
        self.assertTrue(all(samples[i]==0 for i in (3,7,11,15)))

    def test_preview_and_device_frames_apply_identical_contrast_release_and_gate(self):
        levels=[-60,-56,-50,-44,-40]
        curve=[[-60,0],[-40,100]]
        expected=make_loudness_samples(levels,'custom',curve,contrast=1.5,release_ms=0,intensity=10,minimum=2)
        frames=make_loudness_frames(levels,'custom',curve,contrast=1.5,release_ms=0)
        frames=gate_loudness_frames(frames,10,2)
        actual=[sample for frame in frames for sample in bytes.fromhex(frame)[4:]]
        self.assertEqual(expected,[0,0,50,89,100])
        self.assertEqual(actual[:len(expected)],expected)
        self.assertTrue(all(0<=value<=100 for value in actual))

    def test_rule_timing_loop_and_both_channels_are_unchanged_by_contrast(self):
        app=SimpleNamespace(settings={},duration_factor=SimpleNamespace(get=lambda:'1'))
        rule=audio_rule(loudnessContrast=2,loudnessReleaseMs=0)
        event=dict(source='audio',session='game',playbackId='p1',loop=True,pitch=1,durationMs=125,offsetMs=0)
        levels=(-48,-42.4,-34,-25.6,-20)
        prepared=WaveMixin.prepare_rule(app,rule,event,loudness=(levels,125))
        expected=make_loudness_frames(levels,'fixed',contrast=2,release_ms=0)
        self.assertEqual(prepared['_waveChannels'],{'A':expected,'B':expected})
        self.assertEqual((prepared['durationMs'],prepared['_audioLoopCycleMs']),(125,125))
        self.assertTrue(prepared['_continuous'])

    def test_response_fields_round_trip_through_batch_import_and_defaults(self):
        changes=dict(loudnessContrast=2.2,loudnessReleaseMs=5)
        rules,count=batch_update_rules([audio_rule(),audio_rule(audioName='other')],[0,1],changes)
        self.assertEqual(count,2)
        incoming,count=import_rules([],json.loads(json.dumps(rules)))
        self.assertEqual(count,2)
        self.assertTrue(all(all(r[k]==v for k,v in changes.items()) for r in incoming))
        defaults=rule_defaults({'ruleDefaults':changes},audio=True)
        for key,value in changes.items():
            self.assertIn(key,DEFAULT_KEYS)
            self.assertIn(key,RULE_FIELD_KEYS)
            self.assertEqual(parse_field(key,str(value)),value)
            self.assertEqual(defaults[key],value)
        self.assertEqual((FIELD_DEFAULTS['loudnessContrast'],FIELD_DEFAULTS['loudnessReleaseMs']),(2.0,10))

    def test_invalid_response_values_are_rejected_at_rule_boundary(self):
        for value in (0,-1,4.1,float('nan'),float('inf'),True,'2'):
            with self.subTest(contrast=value),self.assertRaises(ValueError):validate_rule(audio_rule(loudnessContrast=value))
        for value in (-1,501,0.5,float('nan'),True,'20'):
            with self.subTest(release=value),self.assertRaises(ValueError):validate_rule(audio_rule(loudnessReleaseMs=value))
        self.assertEqual(loudness_response(4,0),(4.0,0))
