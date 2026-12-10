"""The fold maths of the Core bridge, on meshes small enough to check by hand."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
try:
    import numpy as np
except ImportError:
    np = None
spec = importlib.util.spec_from_file_location('l2d_corebridge', ROOT / 'corebridge.py')
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)

REST = [0, 0, 10, 0, 10, 10, 0, 10]  # a square as two triangles
TRIANGLES = [0, 1, 2, 0, 2, 3]


@unittest.skipIf(np is None, 'NumPy is needed')
class Folds(unittest.TestCase):
    def test_moving_and_scaling_a_mesh_is_not_a_fold(self):
        moved = [v * 2 + 5 for v in REST]
        share, count, stretch = bridge.fold_measure(REST, moved, TRIANGLES)
        self.assertEqual((share, count), (0.0, 0))
        self.assertAlmostEqual(stretch, 2.0, places=5)

    def test_a_corner_pulled_through_the_mesh_is_a_fold(self):
        folded = [0, 0, 10, 0, 10, 10, 12, 2]  # the fourth corner dragged across the diagonal
        share, count, _ = bridge.fold_measure(REST, folded, TRIANGLES)
        self.assertEqual(count, 1)
        self.assertGreater(share, 0.01)

    def test_a_mirrored_mesh_is_fully_folded_and_a_collapsed_one_is_not(self):
        mirrored = [-v if i % 2 == 0 else v for i, v in enumerate(REST)]
        self.assertAlmostEqual(bridge.fold_measure(REST, mirrored, TRIANGLES)[0], 1.0, places=5)
        flat = [v if i % 2 == 0 else 0 for i, v in enumerate(REST)]  # squashed to a line, as a closed eyelid is
        self.assertEqual(bridge.fold_measure(REST, flat, TRIANGLES)[:2], (0.0, 0))

    def test_camera_box_holds_the_model_without_stretching(self):
        frame = [{'opacity': 1, 'positions': [100, 200, 300, 200, 300, 900, 100, 900]}, {'opacity': 0, 'positions': [-5000, 0, 9000, 0, 0, 0]}]
        x, y, w, h = bridge.auto_view([frame], 720, 1080)
        self.assertAlmostEqual(w / h, 720 / 1080, places=6)
        self.assertLessEqual(x, 100); self.assertGreaterEqual(x + w, 300)
        self.assertLessEqual(y, 200); self.assertGreaterEqual(y + h, 900)
        self.assertLess(w, 1000)  # the invisible drawable is ignored
        with self.assertRaises(RuntimeError):
            bridge.auto_view([[{'opacity': 0, 'positions': [0, 0, 1, 1, 2, 2]}]], 720, 1080)

    def test_head_and_upper_views_follow_the_figure_not_a_fixed_canvas(self):
        for scale in (1, 4):  # the same figure on a canvas four times the size gets the same framing, scaled
            frame = [{'opacity': 1, 'positions': [v * scale for v in (300, 100, 700, 100, 700, 1700, 300, 1700)]}]
            x, y, w, h = bridge.top_view(frame, 720, 1080, bridge.VIEWS['head'])
            self.assertAlmostEqual(w / h, 720 / 1080, places=6)
            self.assertAlmostEqual(x + w / 2, 500 * scale, places=3)
            self.assertLess(y, 100 * scale)
            self.assertAlmostEqual(h, 1600 * scale * 0.36 * 1.1, places=3)
            ux, uy, uw, uh = bridge.top_view(frame, 720, 1080, bridge.VIEWS['upper'])
            self.assertGreater(uh, h)

    def test_head_view_frames_the_named_face_even_on_a_big_headed_figure(self):
        quad = lambda x0, y0, x1, y1: [x0, y0, x1, y0, x1, y1, x0, y1]
        chibi = [{'id': 'body', 'opacity': 1, 'positions': quad(350, 700, 650, 1000)}, {'id': 'hair_back', 'opacity': 1, 'positions': quad(100, 0, 900, 800)},
                 {'id': 'face', 'opacity': 1, 'positions': quad(250, 250, 750, 700)}, {'id': 'RearHeadVolume', 'opacity': 1, 'positions': quad(0, 0, 1000, 1000)}]
        x, y, w, h = bridge.head_view(chibi, 720, 1080)
        self.assertAlmostEqual(w / h, 720 / 1080, places=6)
        self.assertLessEqual(x, 250); self.assertGreaterEqual(x + w, 750)   # the whole face is in view
        self.assertLessEqual(y, 250); self.assertGreaterEqual(y + h, 700)
        tx, ty, tw, th = bridge.top_view(chibi, 720, 1080, bridge.VIEWS['head'])
        self.assertLess(ty + th, 700)  # the share-based view would have cut this face off, which is why the face is used when named
        self.assertIsNone(bridge.head_view([{'id': 'ArtMesh12', 'opacity': 1, 'positions': quad(0, 0, 10, 10)}], 720, 1080))

    def test_pose_set_only_uses_range_ends(self):
        self.assertTrue(all(abs(v) in (0, 0.5, 1) for _name, pose in bridge.POSES for v in pose.values()))

    def test_names_that_count_as_hidden_parts(self):
        flat = lambda name: ''.join(ch for ch in name.lower() if ch.isalnum())
        self.assertTrue(any(w in flat('Eye_White_L') for w in bridge.EYE_INSIDE))
        self.assertTrue(any(w in flat('MouthCavity43') for w in bridge.MOUTH_INSIDE))
        self.assertFalse(any(w in flat('UpperLidL') for w in bridge.EYE_INSIDE))


if __name__ == '__main__':
    unittest.main()
