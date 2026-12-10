"""speech.py on a synthetic recording: silence, a loud tone, silence."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
try:
    import numpy as np
except ImportError:
    np = None
spec = importlib.util.spec_from_file_location('l2d_speech', ROOT / 'speech.py')
speech = importlib.util.module_from_spec(spec)
spec.loader.exec_module(speech)


@unittest.skipIf(np is None, 'NumPy is needed')
class Speech(unittest.TestCase):
    def test_mouth_opens_on_the_voice_and_closes_in_silence(self):
        rate = 16000
        t = np.arange(rate * 3) / rate
        samples = np.where((t > 1) & (t < 2), 0.5 * np.sin(2 * np.pi * 400 * t), 0.0)
        tracks = speech.mouth_tracks(samples, rate, 30)
        value = dict((round(a, 2), b) for a, b in tracks['open'])
        self.assertLess(value[0.5], 0.05)
        self.assertGreater(value[1.5], 0.7)
        self.assertLess(value[2.8], 0.05)
        self.assertEqual(len(tracks['open']), len(tracks['form']))

    def test_blinks_are_spaced_and_shaped(self):
        starts = speech.blink_times(30, seed=3)
        self.assertGreater(len(starts), 4)
        self.assertEqual(starts, speech.blink_times(30, seed=3))
        first = starts[0]
        self.assertEqual(speech.blink_value(first + 0.09, starts), 0.0)  # held shut
        self.assertEqual(speech.blink_value(first - 0.05, starts), 1.0)
        self.assertLess(speech.blink_value(first + 0.04, starts), speech.blink_value(first + 0.2, starts))  # closes faster than it opens


if __name__ == '__main__':
    unittest.main()
