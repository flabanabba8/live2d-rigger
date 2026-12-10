"""Round trips for closeup.py: crop, enlarge, map back; paint-out; head refit."""
import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
try:
    import numpy as np
    from PIL import Image, ImageDraw
except ImportError:
    np = None

spec = importlib.util.spec_from_file_location('l2d_closeup', ROOT / 'closeup.py')
closeup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(closeup)
SIZE = (200, 300)


def picture():
    image = Image.new('RGBA', SIZE, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((50, 40, 150, 170), fill=(236, 200, 180, 255))
    draw.ellipse((70, 90, 90, 100), fill=(40, 90, 160, 255))
    draw.ellipse((110, 90, 130, 100), fill=(40, 90, 160, 255))
    draw.rectangle((50, 40, 150, 75), fill=(90, 60, 140, 255))
    return image


@unittest.skipIf(np is None, 'NumPy and Pillow are needed')
class Closeup(unittest.TestCase):
    def test_box_covers_the_parts_in_the_asked_shape(self):
        box = closeup.closeup_box([[70, 90, 20, 10], [110, 90, 20, 10]], SIZE, '16:9')
        self.assertLessEqual(box[0], 70)
        self.assertGreaterEqual(box[0] + box[2], 130)
        self.assertAlmostEqual(box[2] / box[3], 16 / 9, delta=0.05)
        with self.assertRaises(ValueError):
            closeup.closeup_box([[0, 0, 5, 5]], SIZE, '2:1')

    def test_crop_enlarge_and_map_back_lands_on_the_same_pixels(self):
        ref = picture()
        box = closeup.closeup_box([[70, 90, 20, 10], [110, 90, 20, 10]], SIZE, '16:9')
        big = closeup.make_closeup(ref, box, 2)
        self.assertEqual(big.size, (box[2] * 2, box[3] * 2))
        eyes = np.asarray(big).copy()
        blue = (eyes[:, :, 2] > 120) & (eyes[:, :, 0] < 70)  # eye blue, not the hair (resampling rings near r=90)
        eyes[~blue] = 0  # "the model" returns only the eyes, same framing
        back = closeup.to_canvas(Image.fromarray(eyes, 'RGBA'), box, SIZE)
        got = np.asarray(back)[:, :, 3] > 128
        want = np.zeros(SIZE[::-1], bool)
        r = np.asarray(ref)
        want[(r[:, :, 2] > 120) & (r[:, :, 0] < 70)] = True
        self.assertLess(int((got ^ want).sum()), 0.5 * int(want.sum()))  # these eyes are 10 px tall: only their soft edge may differ
        ys, xs = np.where(got)
        wy, wx = np.where(want)
        self.assertAlmostEqual(xs.mean(), wx.mean(), delta=0.6)
        self.assertAlmostEqual(ys.mean(), wy.mean(), delta=0.6)

    def test_a_reframed_result_is_refused(self):
        box = [40, 80, 120, 60]
        with self.assertRaises(ValueError):
            closeup.to_canvas(Image.new('RGBA', (256, 256)), box, SIZE)

    def test_crop_outside_the_canvas_is_padded(self):
        big = closeup.make_closeup(picture(), [-20, -10, 80, 60], 1)
        self.assertEqual(big.size, (80, 60))
        self.assertEqual(big.getpixel((5, 5))[3], 0)

    def test_hidden_reference_paints_out_parts_and_shows_skin_under_them(self):
        ref = picture()
        bangs = Image.new('RGBA', SIZE, (0, 0, 0, 0))
        ImageDraw.Draw(bangs).rectangle((50, 40, 150, 75), fill=(90, 60, 140, 255))
        face = Image.new('RGBA', SIZE, (0, 0, 0, 0))
        ImageDraw.Draw(face).ellipse((50, 40, 150, 170), fill=(236, 200, 180, 255))
        plain, key = closeup.hidden_reference(ref, [bangs])
        self.assertEqual(plain.getpixel((100, 60))[:3], key)
        self.assertNotIn(key, [(90, 60, 140), (236, 200, 180)])
        self.assertEqual(plain.getpixel((100, 140)), ref.getpixel((100, 140)))
        with_skin, _ = closeup.hidden_reference(ref, [bangs], under=face)
        self.assertEqual(with_skin.getpixel((100, 60))[:3], (236, 200, 180))
        self.assertEqual(with_skin.getpixel((52, 42))[:3], key)  # corner of the bangs outside the face

    def test_back_hair_far_too_wide_is_refitted_and_a_good_one_is_left(self):
        head = [50, 40, 100, 130]
        wide = Image.new('RGBA', SIZE, (0, 0, 0, 0))
        ImageDraw.Draw(wide).ellipse((5, 30, 195, 220), fill=(90, 60, 140, 255))
        fixed, report = closeup.fit_to_head(wide, head)
        box = fixed.getbbox()
        self.assertTrue(report['refitted'])
        self.assertAlmostEqual((box[2] - box[0]) / 100, 0.98, delta=0.03)
        self.assertAlmostEqual((box[0] + box[2]) / 2, 100, delta=1.5)
        good = Image.new('RGBA', SIZE, (0, 0, 0, 0))
        ImageDraw.Draw(good).ellipse((48, 36, 152, 180), fill=(90, 60, 140, 255))
        same, report = closeup.fit_to_head(good, head)
        self.assertFalse(report['refitted'])
        self.assertIs(same, good)

    def test_wording(self):
        self.assertIn('eye_l', closeup.retry_instruction('eye_l', 'placed 40 px too low'))
        self.assertIn('transparent', closeup.closeup_instruction())


if __name__ == '__main__':
    unittest.main()
