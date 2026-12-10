"""Blink plan, hair physics plan and the structured sheet review."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
try:
    import numpy as np
    from PIL import Image, ImageDraw
except ImportError:
    np = None


def load(name):
    spec = importlib.util.spec_from_file_location('l2d_' + name, ROOT / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SIZE = (200, 400)


@unittest.skipIf(np is None, 'NumPy and Pillow are needed')
class Plans(unittest.TestCase):
    def test_closed_lash_line_recovers_a_drawn_curve_despite_a_stray_mark(self):
        eyes = load('eyes')
        image = Image.new('RGBA', SIZE, (236, 200, 180, 255))
        curve = lambda x: 0.01 * (x - 100) ** 2 + 120
        draw = ImageDraw.Draw(image)
        for x in range(60, 141):
            draw.line((x, curve(x) - 1, x, curve(x) + 1), fill=(20, 15, 25, 255))
        draw.rectangle((100, 60, 103, 63), fill=(0, 0, 0, 255))  # a stray dark mark above the lash
        fit = eyes.closed_lash_line(image)
        self.assertAlmostEqual(fit['coefficients'][0], 0.01, delta=0.002)
        self.assertAlmostEqual(np.polyval(fit['coefficients'], 100), 120, delta=1.5)
        self.assertIsNone(eyes.closed_lash_line(Image.new('RGBA', SIZE, (236, 200, 180, 255))))

    def test_lid_travels_from_the_open_edge_to_the_closed_curve(self):
        eyes = load('eyes')
        white = Image.new('RGBA', SIZE, (0, 0, 0, 0))
        ImageDraw.Draw(white).ellipse((60, 100, 140, 140), fill=(250, 250, 255, 255))
        closed = Image.new('RGBA', SIZE, (0, 0, 0, 0))
        for x in range(60, 141):
            y = 0.008 * (x - 100) ** 2 + 128
            ImageDraw.Draw(closed).line((x, y - 1, x, y + 1), fill=(20, 15, 25, 255))
        plan = eyes.lid_plan(white, closed)
        middle = len(plan['x']) // 2
        self.assertIn('closed-eye drawing', plan['source'])
        self.assertAlmostEqual(plan['upper']['1'][middle], 100, delta=2)
        self.assertAlmostEqual(plan['upper']['0'][middle], 128, delta=2)
        steps = [plan['upper'][k][middle] for k in ('0', '0.2', '0.5', '0.7', '1')]
        self.assertEqual(steps, sorted(steps, reverse=True))  # monotone: the lid never jumps back
        self.assertGreater(plan['upper']['0'][0], plan['upper']['0'][middle] - 1)  # corners sit lower on the curve
        plain = eyes.lid_plan(white)
        self.assertIn('eye white', plain['source'])
        self.assertAlmostEqual(plain['upper']['0'][middle], 140, delta=2)

    def test_hair_below_the_chin_swings_and_a_cap_of_hair_does_not(self):
        hairplan = load('hairplan')
        head = [60, 40, 80, 100]
        long = Image.new('RGBA', SIZE, (0, 0, 0, 0))
        ImageDraw.Draw(long).rectangle((50, 30, 150, 330), fill=(90, 60, 140, 255))
        plan = hairplan.hanging(long, head)
        self.assertTrue(plan['swings'])
        self.assertAlmostEqual(plan['hanging_length'], 190, delta=2)
        self.assertGreaterEqual(plan['suggestion']['segments'], 3)
        cap = Image.new('RGBA', SIZE, (0, 0, 0, 0))
        ImageDraw.Draw(cap).ellipse((50, 30, 150, 110), fill=(90, 60, 140, 255))
        self.assertFalse(hairplan.hanging(cap, head)['swings'])
        loose = cap.copy()
        ImageDraw.Draw(loose).rectangle((60, 250, 90, 300), fill=(90, 60, 140, 255))  # a piece not attached to the head
        self.assertGreater(hairplan.hanging(loose, head)['detached_share'], 0.1)

    def test_review_pass_is_decided_from_the_contents(self):
        critic = load('critic')
        good = {'scores': {'fidelity': 9, 'completeness': 8, 'riggability': 8}, 'issues': [], 'summary': 'Reassembly matches; parts are whole.', 'pass': False}
        self.assertTrue(critic.judge(good)['passed'])
        claimed = {'scores': {'fidelity': 9, 'completeness': 9, 'riggability': 9}, 'pass': True, 'summary': 'Looks fine overall.',
                   'issues': [{'severity': 'major', 'category': 'foreign_pixels', 'part': 'bangs', 'description': 'Skin pixels along the lower edge of the bangs.'}]}
        judged = critic.judge(claimed)
        self.assertFalse(judged['passed'])
        self.assertNotIn('pass', judged)
        low = critic.judge({**good, 'scores': {'fidelity': 9, 'completeness': 6, 'riggability': 8}})
        self.assertFalse(low['passed'])
        for bad in ({}, {**good, 'scores': {'fidelity': 11, 'completeness': 8, 'riggability': 8}}, {**good, 'issues': [{'severity': 'huge', 'category': 'seam', 'description': 'a seam across the neck'}]}):
            with self.assertRaises(ValueError):
                critic.judge(bad)
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'misses.jsonl'
            self.assertEqual(critic.log_misses(log, judged, {'model': 'x'}), 1)
            self.assertEqual(critic.log_misses(log, critic.judge(good), {'model': 'x'}), 0)
            row = json.loads(log.read_text().splitlines()[0])
            self.assertEqual((row['part'], row['turned_into_check']), ('bangs', False))


if __name__ == '__main__':
    unittest.main()
