from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'controller'))
from output_overlay import OutputSignal
from heart_overlay import HEART_RATE_HZ, HeartMotion, HeartRenderer, heart_hit


class OutputSignalTests(unittest.TestCase):
    def test_transmitted_samples_include_cap_offset_and_exact_end(self):
        clock = [10.0]
        signal = OutputSignal(clock=lambda: clock[0])
        signal.submit(dict(channel='A', intensity=40, durationMs=100,
                           _waveFrames=['0A0A0A0A00193264']), 30)
        for elapsed, expected in ((0, 0), (0.0251, 7.5), (0.0501, 15), (0.0751, 30), (0.1001, 0)):
            clock[0] = 10+elapsed
            self.assertEqual(signal.value('A'), expected)
        clock[0] = 20
        signal.submit(dict(channel='B', intensity=40, durationMs=100, _waveOffsetMs=25,
                           _waveFrames=['0A0A0A0A00193264']), 30)
        self.assertEqual(signal.value('B'), 7.5)

    def test_stop_preemption_and_channels_remain_independent(self):
        clock = [0.0]
        signal = OutputSignal(clock=lambda: clock[0])
        signal.submit(dict(channel='AB', intensity=12, durationMs=1000), 20)
        self.assertEqual(signal.value('A'), 12)
        self.assertEqual(signal.value('B'), 12)
        signal.submit(dict(channel='A', intensity=7, durationMs=500), 20)
        self.assertEqual(signal.value('A'), 7)
        signal.stop(('A',))
        self.assertEqual(signal.value('A'), 0)
        self.assertEqual(signal.value('B'), 12)
        signal.stop()
        self.assertEqual(signal.value('B'), 0)


class HeartRendererTests(unittest.TestCase):
    def test_heart_edge_hit_testing_excludes_the_rectangular_corners(self):
        renderer = HeartRenderer()
        renderer.render(300, 270, ([], []), ('#266baa', '#5a4cac'), '#ee26e9', zoom=1.2, motion_room=1.315)
        points = renderer.outline
        self.assertIsNone(heart_hit(points, 2, 2))
        self.assertEqual(heart_hit(points, 150, 135), '')
        self.assertEqual(heart_hit(points, *max(points, key=lambda point: point[0])), 'e')
        self.assertEqual(heart_hit(points, *min(points, key=lambda point: point[0])), 'w')
        self.assertEqual(heart_hit(points, *max(points, key=lambda point: point[1])), 's')

    def test_afterimage_keeps_only_one_raw_frame(self):
        renderer = HeartRenderer()
        args = (300, 270, ([], []), ('#266baa', '#5a4cac'), '#ee26e9')
        renderer.render(*args, zoom=1.10, ghost=True)
        second = renderer.render(*args, zoom=1, ghost=True)
        third = renderer.render(*args, zoom=1, ghost=True)
        fourth = renderer.render(*args, zoom=1, ghost=True)
        self.assertNotEqual(second.tobytes(), third.tobytes())
        self.assertEqual(third.tobytes(), fourth.tobytes())
        renderer.clear_trail()
        cleared = renderer.render(*args, zoom=1, ghost=True)
        clean = HeartRenderer().render(*args, zoom=1)
        self.assertEqual(cleared.tobytes(), clean.tobytes())

    def test_glow_has_smooth_alpha_and_a_transparent_background(self):
        renderer = HeartRenderer()
        image = renderer.render(300, 270, ([], []), ('#ffc1dc', '#ff88bf'), '#f28ab6')
        self.assertEqual(image.mode, 'RGBA')
        self.assertEqual(image.getpixel((0, 0))[3], 0)
        self.assertGreater(len(set(image.getchannel('A').tobytes())), 100)
        self.assertEqual(image.getpixel((299, 269))[3], 0)
        self.assertEqual(image.getpixel((150, 145))[3], 255)

    def test_identical_channels_render_as_one_trace(self):
        renderer = HeartRenderer()
        points = [(80, 145), (125, 145), (140, 90), (150, 170), (170, 120), (220, 145)]
        one = renderer.render(300, 270, (points, []), ('#f58cbb', '#f58cbb'), '#f28ab6')
        both = renderer.render(300, 270, (points, points), ('#f58cbb', '#f58cbb'), '#f28ab6')
        self.assertEqual(one.tobytes(), both.tobytes())

    def test_overlapping_trace_uses_the_selected_channel_color(self):
        renderer = HeartRenderer()
        points = [(80, 145), (220, 145)]
        image = renderer.render(300, 270, (points, points), ('#266baa', '#266baa'), '#ff79b5')
        red, green, blue, alpha = image.getpixel((150, 145))
        self.assertGreater(blue, red+50)
        self.assertEqual(alpha, 255)

    def test_body_stays_pink_and_opaque_while_glow_increases(self):
        renderer = HeartRenderer()
        quiet = renderer.render(300, 270, ([], []), ('#266baa', '#5a4cac'), '#ff79b5')
        bright = renderer.render(300, 270, ([], []), ('#266baa', '#5a4cac'), '#ff79b5', glow=1)
        red, green, blue, alpha = quiet.getpixel((150, 145))
        self.assertGreater(red, 200)
        self.assertGreater(green, 60)
        self.assertGreater(blue, green)
        self.assertEqual(alpha, 255)
        self.assertGreater(sum(bright.getchannel('A').tobytes()), sum(quiet.getchannel('A').tobytes()))
        enlarged = renderer.render(300, 270, ([], []), ('#266baa', '#5a4cac'), '#ff79b5', zoom=1.10)
        self.assertGreater(sum(value == 255 for value in enlarged.getchannel('A').tobytes()),
                           sum(value == 255 for value in quiet.getchannel('A').tobytes()))

    def test_independent_channels_remain_visible_and_background_can_be_opaque(self):
        renderer = HeartRenderer()
        a, b = [(80, 100), (220, 100)], [(80, 145), (220, 145)]
        image = renderer.render(300, 270, (a, b), ('#ffc1dc', '#ff88bf'), '#f28ab6', '#1d1023')
        self.assertEqual(image.getpixel((0, 0)), (29, 16, 35, 255))
        self.assertGreater(image.getpixel((150, 100))[0], 200)
        self.assertGreater(image.getpixel((150, 145))[0], 200)

    def test_glow_brightness_zero_and_boost_keep_the_heart_opaque(self):
        renderer = HeartRenderer()
        alphas = []
        for brightness in (0, 3, 15):
            image = renderer.render(300, 270, ([], []), ('#266baa', '#5a4cac'), '#ee26e9',
                                    glow=.6, brightness=brightness)
            self.assertEqual(image.getpixel((150, 145))[3], 255)
            alphas.append(sum(image.getchannel('A').tobytes()))
        self.assertTrue(alphas[0] < alphas[1] < alphas[2])
        image = renderer.render(300, 270, ([], []), ('#266baa', '#5a4cac'), '#ee26e9', '#1d1023',
                                zoom=1, motion_room=2.995)
        self.assertEqual(image.getpixel((0, 0)), (29, 16, 35, 255))


class HeartMotionTests(unittest.TestCase):
    def test_stronger_output_increases_excursion_and_glow_at_the_same_beat(self):
        results = []
        for strength in (0, 10, 60, 200):
            motion = HeartMotion()
            for step in range(41):
                result = motion.update(strength, (2+.16)/HEART_RATE_HZ-(40-step)*.025)
            results.append(result)
        self.assertEqual(results[0], (1., 0.))
        self.assertEqual(results, sorted(results))
        self.assertTrue(all(a[0] < b[0] and a[1] < b[1] for a, b in zip(results, results[1:])))

    def test_toggle_and_end_of_output_return_to_a_still_heart(self):
        motion = HeartMotion()
        self.assertNotEqual(motion.update(200, .16/HEART_RATE_HZ), (1., 0.))
        self.assertEqual(motion.update(200, .3, enabled=False), (1., 0.))
        motion.update(100, .4)
        for step in range(120):
            result = motion.update(0, .4+(step+1)*.025)
        self.assertEqual(result, (1., 0.))

    def test_short_pulses_respond_within_one_sample(self):
        motion = HeartMotion()
        motion.update(0, 0)
        motion.update(100, .025)
        self.assertGreater(motion.level, 65)
        motion.update(0, .125)
        self.assertLess(motion.level, 20)


if __name__ == '__main__':
    unittest.main()
