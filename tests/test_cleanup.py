"""Planted-defect tests for cleanup.py: each step must repair its defect and leave the rest alone."""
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


def load():
    spec = importlib.util.spec_from_file_location('l2d_cleanup', ROOT / 'cleanup.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules['l2d_cleanup'] = module
    spec.loader.exec_module(module)
    return module


SIZE = (120, 160)


def picture():
    """A textured reference: skin with a gradient, hair on top."""
    image = Image.new('RGBA', SIZE, (0, 0, 0, 0))
    px = image.load()
    for y in range(30, 130):
        for x in range(25, 95):
            px[x, y] = (200 + (x % 7) * 4, 160 + (y % 5) * 6, 140 + ((x + y) % 3) * 8, 255)
    ImageDraw.Draw(image).rectangle((25, 30, 94, 60), fill=(70, 50, 120, 255))
    return image


@unittest.skipIf(np is None, 'NumPy and Pillow are needed')
class Cleanup(unittest.TestCase):
    def setUp(self):
        self.c = load()
        self.ref = picture()
        skin = self.ref.copy()
        ImageDraw.Draw(skin).rectangle((25, 30, 94, 60), fill=(215, 175, 150, 255))  # invented skin under the hair
        self.skin = skin

    def test_restore_brings_back_drifted_colour_and_keeps_invented_paint(self):
        drifted = np.asarray(self.skin).astype(np.int16)
        drifted[61:130, 25:95, :3] += 18
        part = Image.fromarray(np.clip(drifted, 0, 255).astype(np.uint8), 'RGBA')
        visible = np.zeros(SIZE[::-1], bool)
        visible[61:130, 25:95] = True
        fixed, report = self.c.restore_original(part, self.ref, visible)
        a, r = np.asarray(fixed).astype(int), np.asarray(self.ref).astype(int)
        self.assertLess(np.abs(a[61:130, 25:95, :3] - r[61:130, 25:95, :3]).mean(), 3)
        self.assertTrue((a[30:61, 25:95] == np.asarray(part)[30:61, 25:95]).all())  # hidden paint untouched
        self.assertGreater(report['restored_pixels'], 4000)

    def test_restore_without_mask_does_not_paint_hair_onto_hidden_skin(self):
        fixed, _ = self.c.restore_original(self.skin, self.ref)
        self.assertTrue((np.asarray(fixed)[35:55, 30:90, :3] == np.asarray(self.skin)[35:55, 30:90, :3]).all())

    def test_restore_is_a_no_op_on_parts_that_already_match_including_soft_edges(self):
        soft = Image.new('RGBA', SIZE, (0, 0, 0, 0))
        ImageDraw.Draw(soft).ellipse((40, 80, 80, 110), fill=(255, 120, 140, 110))  # a half-transparent blush
        parts = [('skin', 'face', self.skin), ('blush', 'blush', soft)]
        whole = Image.new('RGBA', SIZE, (0, 0, 0, 0))
        for _n, _r, image in parts:
            whole.alpha_composite(image)
        for index, (_n, _r, image) in enumerate(parts):
            fixed, _ = self.c.restore_original(image, whole, self.c.visible_mask(parts, index, 1))
            self.assertEqual(np.abs(np.asarray(fixed).astype(int) - np.asarray(image)).max(), 0)

    def test_nudge_finds_a_planted_shift_and_refuses_when_aligned(self):
        moved = Image.new('RGBA', SIZE, (0, 0, 0, 0))
        moved.paste(self.ref, (3, -2))
        fixed, report = self.c.nudge(moved, self.ref)
        self.assertEqual((report['dx'], report['dy'], report['applied']), (-3, 2, True))
        self.assertEqual(np.abs(np.asarray(fixed).astype(int) - np.asarray(self.ref))[40:120, 35:85].max(), 0)
        same, report = self.c.nudge(self.ref, self.ref)
        self.assertFalse(report['applied'])
        self.assertIs(same, self.ref)

    def test_bleed_colours_only_transparent_pixels(self):
        out, report = self.c.bleed_colour(self.ref)
        a, r = np.asarray(out), np.asarray(self.ref)
        self.assertTrue((a[:, :, 3] == r[:, :, 3]).all())
        self.assertTrue((a[r[:, :, 3] > 0] == r[r[:, :, 3] > 0]).all())
        self.assertGreater(a[80, 23, :3].sum(), 300)  # just outside the left edge now carries skin colour
        self.assertGreater(report['coloured_transparent_pixels'], 0)

    def test_fringe_halo_is_pulled_back_and_specks_removed(self):
        part = Image.new('RGBA', SIZE, (0, 0, 0, 0))
        draw = ImageDraw.Draw(part)
        draw.rectangle((30, 40, 90, 120), fill=(250, 250, 250, 255))  # white halo ring
        draw.rectangle((32, 42, 88, 118), fill=(70, 50, 120, 255))
        part.putpixel((5, 5), (255, 255, 255, 6))
        out, report = self.c.clean_fringe(part)
        a = np.asarray(out)
        self.assertEqual(a[5, 5, 3], 0)
        self.assertLess(int(a[40, 60, 0]), 110)  # halo is no longer white
        self.assertTrue((a[80, 60] == (70, 50, 120, 255)).all())
        self.assertGreater(report['halo_pixels'], 100)

    def test_eye_white_is_extended_under_the_iris(self):
        white, iris = Image.new('RGBA', SIZE, (0, 0, 0, 0)), Image.new('RGBA', SIZE, (0, 0, 0, 0))
        ImageDraw.Draw(white).ellipse((40, 70, 80, 82), fill=(250, 250, 255, 255))
        ImageDraw.Draw(iris).ellipse((52, 62, 68, 90), fill=(40, 90, 160, 255))
        out, report = self.c.cover_iris(white, iris)
        a = np.asarray(out)[:, :, 3]
        self.assertTrue((a[np.asarray(iris)[:, :, 3] > 200] > 200).all())
        self.assertGreater(report['extended_pixels'], 50)

    def test_double_cover_is_removed(self):
        side, front = Image.new('RGBA', SIZE, (0, 0, 0, 0)), Image.new('RGBA', SIZE, (0, 0, 0, 0))
        ImageDraw.Draw(side).rectangle((20, 30, 60, 120), fill=(70, 50, 120, 255))
        ImageDraw.Draw(front).rectangle((40, 30, 100, 70), fill=(70, 50, 120, 255))
        out, report = self.c.remove_double_cover(side, front)
        a = np.asarray(out)[:, :, 3]
        self.assertEqual(a[50, 50], 0)
        self.assertEqual(a[100, 30], 255)
        self.assertGreater(report['removed_pixels'], 500)

    def test_ring_colour_match_removes_a_pale_patch_border(self):
        under = Image.new('RGBA', SIZE, (230, 190, 170, 255))
        patch = Image.new('RGBA', SIZE, (0, 0, 0, 0))
        ImageDraw.Draw(patch).rectangle((30, 50, 90, 110), fill=(250, 207, 185, 255))  # same skin, about 9% too bright
        out, report = self.c.match_ring_colour(patch, under)
        self.assertTrue(report['applied'])
        self.assertLess(np.abs(np.asarray(out)[55, 35, :3].astype(int) - (230, 190, 170)).max(), 4)

    def test_skin_match_moves_a_face_base_to_the_picture(self):
        face = np.asarray(self.skin).astype(np.int16)
        face[:, :, :3] = np.clip(face[:, :, :3] - 14, 0, 255)
        face = Image.fromarray(face.astype(np.uint8), 'RGBA')
        hair = Image.new('RGBA', SIZE, (0, 0, 0, 0))
        ImageDraw.Draw(hair).rectangle((25, 30, 94, 60), fill=(70, 50, 120, 255))
        out, report = self.c.match_skin(face, self.ref, [hair])
        self.assertTrue(report['applied'])
        a, r = np.asarray(out).astype(int), np.asarray(self.ref).astype(int)
        self.assertLess(np.abs(a[80:120, 30:90, :3] - r[80:120, 30:90, :3]).mean(), 3)


if __name__ == '__main__':
    unittest.main()
