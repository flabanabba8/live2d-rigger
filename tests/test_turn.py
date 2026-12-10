"""The head-turn planner: directions, parallax order, symmetry and the squeeze limit."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('l2d_turn', ROOT / 'turn.py')
turn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(turn)
HEAD = (500.0, 400.0, 150.0, 190.0)


class Turn(unittest.TestCase):
    def test_depths_come_from_whole_words(self):
        self.assertEqual(turn.depth_of('HairBack')[0], -0.35)
        self.assertEqual(turn.depth_of('bangs_center')[0], 0.35)
        self.assertEqual(turn.depth_of('EyeWhiteL')[0], 0.12)
        self.assertEqual(turn.depth_of('FaceBase'), (0.0, False))
        self.assertEqual(turn.depth_of('RearHeadVolume')[0], -0.35)
        self.assertEqual(turn.depth_of('pearl_necklace')[0], None)  # 'ear' inside 'pearl' is not an ear

    def test_turning_right_moves_the_face_right_and_looking_up_moves_it_up(self):
        x, y = turn.move(500, 400, HEAD, 0.0, 30, 0)
        self.assertGreater(x, 500)
        self.assertAlmostEqual(y, 400, places=6)
        x, y = turn.move(500, 400, HEAD, 0.0, 0, 30)
        self.assertLess(y, 400)
        self.assertEqual(turn.move(431, 377, HEAD, 0.12, 0, 0), (431, 377))

    def test_near_parts_move_further_than_far_parts(self):
        shift = lambda depth, hair=False: turn.move(500, 400, HEAD, depth, 30, 0, hair)[0] - 500
        self.assertGreater(shift(0.35, True), shift(0.12))
        self.assertGreater(shift(0.12), shift(0.0))
        self.assertGreater(shift(0.0), shift(-0.35, True))

    def test_left_and_right_turns_mirror_each_other(self):
        right = turn.move(560, 430, HEAD, 0.12, 30, 0)
        left = turn.move(440, 430, HEAD, 0.12, -30, 0)
        self.assertAlmostEqual(right[0] - 560, -(left[0] - 440), places=6)
        self.assertAlmostEqual(right[1], left[1], places=6)

    def test_long_hair_far_from_the_head_stays_put(self):
        x, y = turn.move(500, 1100, HEAD, -0.35, 30, 0, hair=True)
        self.assertAlmostEqual(x, 500, places=6)

    def test_squeeze_limit_reduces_an_exaggerated_turn_and_never_folds(self):
        calm = turn.squeeze(HEAD, 30, 30)
        self.assertFalse(calm['folds'])
        wild = turn.squeeze(HEAD, 30, 30, strength=4.0)
        self.assertLess(wild['smallest_scale'], calm['smallest_scale'])
        limit = turn.safe_strength(HEAD, floor=0.9)  # a strict limit must cut the turn back
        self.assertLess(limit, 1.0)
        self.assertGreaterEqual(turn.squeeze(HEAD, 30, 30, limit)['smallest_scale'], 0.9 - 0.01)

    def test_plan_lists_nine_poses_per_part_and_reports_unknown_parts(self):
        parts = [('face', 'face', (350, 210, 650, 590)), ('iris_l', 'iris', (410, 370, 450, 410)), ('ribbon', 'accessory', (0, 0, 10, 10))]
        result = turn.plan(parts, HEAD, grid=3)
        self.assertEqual(result['not_planned'], ['ribbon'])
        face = result['parts'][0]
        self.assertEqual((len(face['keys']), len(face['points'])), (9, 9))
        rest = next(k for k in face['keys'] if k['angle_x'] == 0 and k['angle_y'] == 0)
        self.assertTrue(all(d == [0, 0] for d in rest['delta']))
        self.assertGreater(result['parts'][1]['centre_shift_at_full_turn'], 0)


if __name__ == '__main__':
    unittest.main()
