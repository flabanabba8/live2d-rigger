"""Planted-defect self-tests: a clean synthetic character passes, and each planted defect trips its gate."""
import sys
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import quality  # noqa: E402

try:
    import numpy  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

SIZE = (240, 320)
SKIN, HAIR, EYE, BG = (236, 200, 180), (90, 60, 140), (40, 90, 160), (250, 250, 250)


def layer(draw_fn):
    image = Image.new('RGBA', SIZE, (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(image))
    return image


def clean_parts():
    back = layer(lambda d: d.ellipse((50, 30, 190, 230), fill=HAIR + (255,)))
    face = layer(lambda d: d.ellipse((70, 70, 170, 210), fill=SKIN + (255,)))
    eye = layer(lambda d: d.ellipse((90, 120, 110, 136), fill=EYE + (255,)))
    bangs = layer(lambda d: d.pieslice((62, 40, 178, 150), 180, 360, fill=(110, 80, 170, 255)))
    return [('back_hair', 'back hair', back), ('face', 'face skin', face), ('eye_l', 'eye', eye), ('bangs', 'front hair', bangs)]


def reference_of(parts):
    picture = Image.new('RGBA', SIZE, BG + (255,))
    for _n, _r, image in parts:
        picture.alpha_composite(image)
    return picture.convert('RGB')


def gates(report):
    return {f['gate'] for f in report['findings']}


@unittest.skipUnless(HAVE_NUMPY, 'NumPy is not installed in this Python')
class PlantedDefects(unittest.TestCase):
    def setUp(self):
        self.parts = clean_parts()
        self.reference = reference_of(self.parts)

    def replace(self, name, image):
        return [(n, r, image if n == name else im) for n, r, im in self.parts]

    def test_clean_character_passes_and_makes_a_sheet(self):
        report, images = quality.check_parts(self.parts, self.reference)
        self.assertEqual(report['findings'], [])
        self.assertTrue(report['passed'])
        self.assertEqual(images['sheet'].size, (SIZE[0] * 3, SIZE[1]))
        self.assertIn('not approval', report['notice'])

    def test_face_with_eye_holes_is_hollow(self):
        face = self.parts[1][2].copy()
        ImageDraw.Draw(face).ellipse((88, 118, 112, 138), fill=(0, 0, 0, 0))
        ImageDraw.Draw(face).ellipse((130, 118, 154, 138), fill=(0, 0, 0, 0))
        report, _ = quality.check_parts(self.replace('face', face))
        self.assertIn('hollow_part', gates(report))

    def test_painted_checkerboard_is_caught(self):
        eye = Image.new('RGBA', SIZE, (0, 0, 0, 0))
        board = ImageDraw.Draw(eye)
        for y in range(0, SIZE[1], 8):
            for x in range(0, SIZE[0], 8):
                shade = 255 if (x // 8 + y // 8) % 2 else 204
                board.rectangle((x, y, x + 7, y + 7), fill=(shade, shade, shade, 255))
        board.ellipse((90, 120, 110, 136), fill=EYE + (255,))
        report, _ = quality.check_parts(self.replace('eye_l', eye))
        self.assertIn('painted_checkerboard', gates(report))
        self.assertIn('no_transparency', gates(report))

    def test_green_key_fringe_is_caught(self):
        eye = layer(lambda d: (d.ellipse((86, 116, 114, 140), fill=(0, 255, 0, 255)), d.ellipse((89, 119, 111, 137), fill=EYE + (255,))))
        report, _ = quality.check_parts(self.replace('eye_l', eye))
        self.assertIn('key_colour_fringe', gates(report))

    def test_faint_haze_is_caught(self):
        eye = Image.new('RGBA', SIZE, (255, 255, 255, 20))
        ImageDraw.Draw(eye).ellipse((90, 120, 110, 136), fill=EYE + (255,))
        report, _ = quality.check_parts(self.replace('eye_l', eye))
        self.assertIn('faint_haze', gates(report))

    def test_empty_part_is_caught(self):
        report, _ = quality.check_parts(self.replace('eye_l', Image.new('RGBA', SIZE, (0, 0, 0, 0))))
        self.assertIn('empty_part', gates(report))

    def test_hair_duplicated_into_a_second_layer_is_caught(self):
        parts = self.parts + [('side_hair', 'side hair', self.parts[0][2].crop((0, 0, *SIZE)).copy())]
        report, _ = quality.check_parts(parts)
        found = [f for f in report['findings'] if f['gate'] == 'duplicated_content']
        self.assertTrue(found and {found[0]['part'], found[0]['other']} == {'back_hair', 'side_hair'})

    def test_slices_of_one_flat_picture_are_caught(self):
        flat = self.reference.convert('RGBA')
        boxes = [(0, 0, 240, 80), (0, 80, 240, 160), (0, 160, 120, 320), (120, 160, 240, 320)]
        slices = []
        for i, box in enumerate(boxes):
            piece = Image.new('RGBA', SIZE, (0, 0, 0, 0))
            piece.paste(flat.crop(box), box[:2])
            slices.append(('slice%d' % i, 'hair', piece))
        report, _ = quality.check_parts(slices, self.reference)
        self.assertIn('interlocked_slices', gates(report))
        self.assertEqual(report['assembly']['changed_pixels'], 0.0)  # it reassembles perfectly and is still wrong

    def test_skin_left_on_a_hair_part_is_caught(self):
        bangs = self.parts[3][2].copy()
        ImageDraw.Draw(bangs).rectangle((90, 150, 150, 200), fill=SKIN + (255,))  # skin pixels on the hair part
        report, _ = quality.check_parts(self.replace('bangs', bangs), self.reference)
        found = [f for f in report['findings'] if f['gate'] == 'hair_skin_shared_pixels']
        self.assertTrue(found, report['findings'])
        self.assertEqual((found[0]['part'], found[0]['other']), ('bangs', 'face'))
        self.assertNotIn('assembly_differs', gates(report))  # the picture still looks right, which is why it hides

    def test_parts_in_the_wrong_order_are_caught(self):
        swapped = [self.parts[0], self.parts[3], self.parts[1], self.parts[2]]  # bangs behind the face
        report, _ = quality.check_parts(swapped, self.reference)
        self.assertIn('wrong_owner', gates(report))

    def test_paint_outside_a_cut_out_reference_is_caught(self):
        cut_out = Image.new('RGBA', SIZE, (0, 0, 0, 0))
        for _n, _r, image in self.parts:
            cut_out.alpha_composite(image)
        clean, _ = quality.check_parts(self.parts, cut_out)
        self.assertEqual(clean['findings'], [])
        eye = self.parts[2][2].copy()
        ImageDraw.Draw(eye).rectangle((5, 280, 25, 300), fill=EYE + (255,))
        report, _ = quality.check_parts(self.replace('eye_l', eye), cut_out)
        self.assertIn('paint_outside_character', gates(report))

    def test_iris_past_its_eye_white_and_mouth_above_eyes(self):
        sclera = layer(lambda d: d.ellipse((90, 120, 110, 136), fill=(250, 250, 255, 255)))
        iris = layer(lambda d: d.ellipse((96, 110, 108, 134), fill=EYE + (255,)))
        mouth = layer(lambda d: d.ellipse((110, 90, 130, 96), fill=(180, 60, 70, 255)))
        parts = self.parts[:2] + [('sclera_l', 'eye white', sclera), ('iris_l', 'iris', iris), ('mouth', 'mouth', mouth)]
        found = gates(quality.check_parts(parts)[0])
        self.assertIn('iris_outside_eye_white', found)
        self.assertIn('mouth_above_eyes', found)
        self.assertNotIn('iris_under_eye_white', found)

    def test_part_names_match_by_whole_word(self):
        self.assertNotIn('ear', quality._words('RearHeadVolume'))
        self.assertIn('ear', quality._words('ear_l'))
        self.assertNotIn('eye', quality._words('eyebrow_left'))
        self.assertIn('bang', quality._words('005_bangs_center'))
        rear = ('RearHeadVolume', 'rear-head', self.parts[1][2])  # same pixels as the face, but not a skin part by name
        found = gates(quality.check_parts(self.parts + [rear])[0])
        self.assertNotIn('hair_skin_shared_pixels', found)

    def test_soft_part_over_others_is_not_an_ownership_error(self):
        blush = layer(lambda d: d.ellipse((90, 150, 150, 200), fill=(255, 120, 140, 120)))  # half-transparent, on top
        parts = self.parts + [('blush', 'blush', blush)]
        reference = Image.new('RGBA', SIZE, (0, 0, 0, 0))
        for _n, _r, image in parts:
            reference.alpha_composite(image)
        report, _ = quality.check_parts(parts, reference)
        self.assertEqual(report['findings'], [])

    def test_notch_in_the_chin_is_caught(self):
        face = self.parts[1][2].copy()
        box = face.getbbox()
        middle = (box[0] + box[2]) // 2
        ImageDraw.Draw(face).rectangle((middle - 1, box[3] - 9, middle + 1, box[3]), fill=(0, 0, 0, 0))
        report, _ = quality.check_parts(self.replace('face', face))
        self.assertIn('face_notch', gates(report))

    def test_back_hair_with_a_head_shaped_hole_is_caught(self):
        back = self.parts[0][2].copy()
        box = self.parts[1][2].getbbox()
        ImageDraw.Draw(back).ellipse((box[0] + 4, box[1] + 30, box[2] - 4, box[3] - 4), fill=(0, 0, 0, 0))
        report, _ = quality.check_parts(self.replace(self.parts[0][0], back))
        self.assertIn('back_hair_hole', gates(report))

    def test_lash_taller_than_the_eye_and_missing_parts_are_reported(self):
        white = layer(lambda d: d.ellipse((90, 120, 120, 132), fill=(250, 250, 255, 255)))
        lash = layer(lambda d: d.rectangle((90, 100, 120, 126), fill=(20, 20, 30, 255)))
        parts = self.parts + [('sclera_l', 'eye white', white), ('lash_upper_l', 'lash', lash)]
        self.assertIn('lash_taller_than_eye', gates(quality.check_parts(parts)[0]))
        plain = quality.check_parts(self.parts)[0]
        self.assertTrue(any(line.startswith('lash_taller_than_eye') for line in plain['not_checked']))
        self.assertTrue(any('approved picture' in line for line in plain['not_checked']))

    def test_local_patch_and_hole_in_the_assembly_are_caught(self):
        face = self.parts[1][2].copy()
        ImageDraw.Draw(face).rectangle((100, 160, 118, 178), fill=(60, 200, 90, 255))  # small repaint: under 3% of the picture
        report, _ = quality.check_parts(self.replace('face', face), self.reference)
        self.assertIn('assembly_patch', gates(report))
        self.assertNotIn('assembly_differs', gates(report))

    def test_part_made_up_outside_the_character_is_caught(self):
        cut_out = Image.new('RGBA', SIZE, (0, 0, 0, 0))
        for _n, _r, image in self.parts:
            cut_out.alpha_composite(image)
        extra = layer(lambda d: d.rectangle((2, 2, 30, 30), fill=(200, 30, 200, 255)))
        report, _ = quality.check_parts(self.parts + [('ribbon', 'accessory', extra)], cut_out)
        self.assertIn('part_not_in_picture', gates(report))

    def test_shifted_part_changes_the_assembly(self):
        face = Image.new('RGBA', SIZE, (0, 0, 0, 0))
        face.alpha_composite(self.parts[1][2].crop((0, 0, SIZE[0] - 30, SIZE[1])), (30, 0))
        report, images = quality.check_parts(self.replace('face', face), self.reference)
        self.assertIn('assembly_differs', gates(report))
        self.assertIn('sheet', images)

    def test_missing_part_leaves_a_gap(self):
        report, _ = quality.check_parts([p for p in self.parts if p[0] != 'back_hair'], self.reference)
        self.assertIn('assembly_gaps', gates(report))

    def test_parts_must_share_the_canvas(self):
        with self.assertRaises(ValueError):
            quality.check_parts(self.parts + [('extra', 'accessory', Image.new('RGBA', (10, 10)))])

    def test_place_applies_offset_and_scale(self):
        small = Image.new('RGBA', (10, 10), (255, 0, 0, 255))
        placed = quality.place(small, {'offset': [5, 7]}, SIZE)
        self.assertEqual(placed.getchannel('A').getbbox(), (5, 7, 15, 17))
        placed = quality.place(small, {'placement': {'x': 20, 'y': 30, 'scale_x': 2, 'scale_y': 3}}, SIZE)
        self.assertEqual(placed.getchannel('A').getbbox(), (20, 30, 40, 60))


@unittest.skipUnless(HAVE_NUMPY, 'NumPy is not installed in this Python')
class ThroughTheModelStore(unittest.TestCase):
    def test_tool_reads_placed_layers_and_saves_report_and_sheet(self):
        import json
        import tempfile
        import importlib.util
        root_dir = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location('quality_fixture', root_dir / '__init__.py', submodule_search_locations=[str(root_dir)])
        package = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = package
        spec.loader.exec_module(package)
        from quality_fixture.production import Production, TOOLS
        self.assertEqual(TOOLS['live2d_check_parts'][3], 'check_parts')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = Production(root / 'store')
            ident = app.begin('Fixture', 'Synthetic')['model_id']
            app.set_canvas(ident, *SIZE)
            parts = clean_parts()
            reference_of(parts).save(root / 'reference.png')
            for name, role, image in parts:
                image.save(root / (name + '.png'))
                app.layer(ident, name, role, str(root / (name + '.png')), 'reviewed', complete_part=True, aligned_to_reference=True)
            report = app.check_parts(ident, str(root / 'reference.png'))
            self.assertTrue(report['passed'], report['findings'])
            self.assertTrue(Path(report['sheet']).is_file())
            folder, data = app.load(ident)
            self.assertEqual(json.loads((folder / 'checks/parts-report.json').read_text())['passed'], True)
            self.assertEqual(data['parts_check']['findings'], 0)
            # clean-up tool: shift the eye by 3 px, then let the tool find and undo it
            name = parts[2][0]
            moved = Image.new('RGBA', SIZE, (0, 0, 0, 0))
            moved.paste(parts[2][2], (3, 0))
            moved.save(root / 'moved.png')
            app.remove_layer(ident, name)
            app.layer(ident, name, parts[2][1], str(root / 'moved.png'), 'reviewed', complete_part=True, aligned_to_reference=True)
            self.assertFalse(app.check_parts(ident, str(root / 'reference.png'))['passed'])
            dry = app.clean_part(ident, name, str(root / 'reference.png'), ['nudge'])
            self.assertEqual((dry['steps'][0]['dx'], dry['applied']), (-3, False))
            self.assertTrue(Path(dry['preview']).is_file())
            done = app.clean_part(ident, name, str(root / 'reference.png'), apply=True)
            self.assertTrue(done['applied'])
            folder, data = app.load(ident)
            row = next(l for l in data['layers'] if l['name'] == name)
            self.assertTrue((folder / row['before_clean']['path']).is_file())
            self.assertNotIn('parts_check', data)
            self.assertTrue(app.check_parts(ident, str(root / 'reference.png'))['passed'])
            with self.assertRaises(ValueError):
                app.clean_part(ident, name, str(root / 'reference.png'), ['sharpen'])
            # close-up round trip through the store
            shot = app.make_closeup(ident, str(root / 'reference.png'), names=[name], aspect='1:1', scale=3)
            with Image.open(shot['path']) as big:
                self.assertEqual(big.size, (shot['box'][2] * 3, shot['box'][3] * 3))
                only_eye = big.convert('RGBA')
                only_eye.putdata([px if abs(px[0] - EYE[0]) < 30 and abs(px[2] - EYE[2]) < 30 else (0, 0, 0, 0) for px in only_eye.getdata()])
                only_eye.save(root / 'generated.png')
            with Image.open(shot['path']) as opaque:  # the untouched crop still has the face behind the eye
                opaque.save(root / 'opaque.png')
            with self.assertRaises(ValueError):
                app.closeup_to_canvas(ident, shot['closeup_id'], str(root / 'opaque.png'))
            back = app.closeup_to_canvas(ident, shot['closeup_id'], str(root / 'generated.png'))
            with Image.open(back['path']) as placed:
                self.assertEqual(placed.size, SIZE)
            Image.new('RGBA', (64, 64), (0, 0, 0, 0)).save(root / 'wrong.png')
            with self.assertRaises(ValueError):
                app.closeup_to_canvas(ident, shot['closeup_id'], str(root / 'wrong.png'))
            hidden = app.hidden_reference(ident, str(root / 'reference.png'), ['bangs'], under='face')
            self.assertTrue(Path(hidden['path']).is_file())
            with self.assertRaisesRegex(ValueError, 'exactly one other'):
                app.clean_part(ident, 'bangs', str(root / 'reference.png'), steps=['remove_double_cover'])
            with self.assertRaisesRegex(ValueError, 'other names placed layers'):
                app.clean_part(ident, 'bangs', str(root / 'reference.png'), steps=['remove_double_cover'], other='nope')
            cut = app.clean_part(ident, parts[0][0], str(root / 'reference.png'), steps=['remove_double_cover'], other='bangs')
            self.assertEqual((cut['steps'][0]['other'], cut['applied']), ('bangs', False))
            self.assertGreater(cut['steps'][0]['removed_pixels'], 0)  # the back hair lies under the bangs in the fixture
            skin = app.clean_part(ident, 'face', str(root / 'reference.png'), steps=['match_skin'], other=['bangs'])
            self.assertIn('applied', skin['steps'][0])
            fit = app.fit_back_hair(ident, parts[0][0], ['face', 'bangs'])
            self.assertIn('width_ratio', fit)
            turn_plan = app.plan_head_turn(ident)
            self.assertEqual(turn_plan['face'], 'face')
            saved = json.loads(Path(turn_plan['plan']).read_text())
            self.assertEqual(len(saved['parts'][0]['keys']), 9)
            hair_plan = app.plan_hair_physics(ident)
            self.assertTrue(all('swings' in row for row in hair_plan['hair']))
            blink = app.plan_blink(ident, name)
            self.assertEqual(blink['keys'], ['0', '0.2', '0.5', '0.7', '1'])
            verdict = app.record_sheet_review(ident, {'scores': {'fidelity': 9, 'completeness': 8, 'riggability': 5}, 'summary': 'Synthetic fixture; riggability scored low on purpose.',
                                                      'issues': [{'severity': 'major', 'category': 'seam', 'part': 'face', 'description': 'A seam is visible across the chin.'}]})
            self.assertFalse(verdict['passed'])
            self.assertEqual(verdict['misses_logged'], 1)
            from quality_fixture import turn as turn_module
            bangs = next(q for q in saved['parts'] if q['name'] == 'bangs')
            right = next(k for k in bangs['keys'] if k['angle_x'] == 30 and k['angle_y'] == 0)
            extra = [d[0] - (turn_module.move(x, y, saved['head'], 0.0, 30, 0, False, saved['strength'])[0] - x) for (x, y), d in zip(bangs['points'], right['delta'])]
            self.assertGreater(max(extra), 1.0)  # somewhere on the bangs the plan moves them further than the face surface under them
            self.assertGreaterEqual(min(extra), -0.01)  # and nowhere less


if __name__ == '__main__':
    unittest.main()
