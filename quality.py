"""Deterministic checks on separated parts before rigging (the source-separation gate).

Each gate measures one named defect on the placed RGBA parts and, when a reference picture is given,
on their reassembly. A gate that fires is evidence to look at, not a verdict: several are heuristics
and say so. Passing every gate does not mean the parts are good; a person still reviews the sheet.

The design (named defects, pixel gates, planted-defect self-tests in tests/test_quality.py, and an
original / reassembled / difference sheet) follows the QA approach of pengx17/live2d-forge (MIT).
The code is written for this plugin; none is copied.
"""
from PIL import Image

HEAVY = ('face', 'skin', 'head', 'body', 'torso', 'neck', 'back')  # roles that must be solid
FULL = ('background', 'bg', 'body', 'torso', 'dress')  # roles allowed to cover most of the canvas


def _numpy():
    try:
        import numpy as np
    except ImportError:
        raise ValueError('Part checks need NumPy in the plugin runtime') from None
    return np


def place(image, row, canvas):
    """Return the layer as a canvas-sized RGBA image at its saved offset or placement."""
    rgba = image.convert('RGBA')
    out = Image.new('RGBA', tuple(canvas), (0, 0, 0, 0))
    placement = row.get('placement')
    if placement:
        size = (max(1, round(rgba.width * placement['scale_x'])), max(1, round(rgba.height * placement['scale_y'])))
        if size != rgba.size:
            rgba = rgba.resize(size, Image.Resampling.LANCZOS)
        position = (round(placement['x']), round(placement['y']))
    else:
        position = tuple(row.get('offset') or (0, 0))
    out.alpha_composite(rgba, position) if _inside(position, rgba.size, canvas) else out.paste(rgba, position, rgba)
    return out


def _inside(position, size, canvas):
    return position[0] >= 0 and position[1] >= 0 and position[0] + size[0] <= canvas[0] and position[1] + size[1] <= canvas[1]


def _small(mask, np, limit=256):
    """Downsample a boolean mask by taking any-true over blocks, so thin gaps stay open."""
    h, w = mask.shape
    step = max(1, -(-max(h, w) // limit))
    if step == 1:
        return mask
    hh, ww = -(-h // step) * step, -(-w // step) * step
    padded = np.zeros((hh, ww), bool)
    padded[:h, :w] = mask
    return padded.reshape(hh // step, step, ww // step, step).any(axis=(1, 3))


def _enclosed_holes(opaque, np):
    """Fraction of the part's filled area that is transparent but walled in by the part."""
    solid = _small(opaque, np)
    if not solid.any():
        return 0.0
    reach = np.zeros_like(solid)
    reach[0, :] = ~solid[0, :]; reach[-1, :] = ~solid[-1, :]
    reach[:, 0] |= ~solid[:, 0]; reach[:, -1] |= ~solid[:, -1]
    for _ in range(solid.size):
        grown = reach.copy()
        grown[1:, :] |= reach[:-1, :]; grown[:-1, :] |= reach[1:, :]
        grown[:, 1:] |= reach[:, :-1]; grown[:, :-1] |= reach[:, 1:]
        grown &= ~solid
        if (grown == reach).all():
            break
        reach = grown
    holes = ~solid & ~reach
    return float(holes.sum()) / float(solid.sum() + holes.sum())


def _edge_band(alpha, np, width=2):
    """Visible pixels within a few pixels of full transparency."""
    clear = alpha < 8
    near = clear.copy()
    for _ in range(width):
        grown = near.copy()
        grown[1:, :] |= near[:-1, :]; grown[:-1, :] |= near[1:, :]
        grown[:, 1:] |= near[:, :-1]; grown[:, :-1] |= near[:, 1:]
        near = grown
    return near & (alpha >= 8)


def _checkerboard(rgb, alpha, np):
    """A painted 'transparency' grid: light grey squares that alternate at a fixed pitch."""
    grey = rgb.mean(axis=2)
    flat = (rgb.max(axis=2).astype(np.int16) - rgb.min(axis=2) < 14) & (grey > 150) & (alpha > 200)
    if flat.mean() < 0.04:
        return 0.0
    best = 0.0
    for pitch in (4, 8, 10, 12, 16, 20, 24, 32):
        if pitch * 2 >= min(grey.shape):
            continue
        both1 = flat[:, :-pitch] & flat[:, pitch:]
        both2 = flat[:, :-2 * pitch] & flat[:, 2 * pitch:]
        if both1.sum() < 200 or both2.sum() < 200:
            continue
        one = float(np.abs(grey[:, :-pitch] - grey[:, pitch:])[both1].mean())
        two = float(np.abs(grey[:, :-2 * pitch] - grey[:, 2 * pitch:])[both2].mean())
        if one > 6 and two < one * 0.35:
            best = max(best, one)
    return best


def check_part(name, role, placed, np=None):
    """Gates that need only one placed part. Returns {'measures': {...}, 'findings': [...]}."""
    np = np or _numpy()
    data = np.asarray(placed.convert('RGBA'))
    rgb, alpha = data[:, :, :3], data[:, :, 3]
    role_l = (name + ' ' + role).lower()
    opaque = alpha > 200
    visible = alpha >= 8
    coverage = float(opaque.mean())
    findings = []

    def finding(gate, message, value):
        findings.append({'gate': gate, 'part': name, 'value': round(float(value), 4), 'message': message})

    if int(visible.sum()) < 8:  # absolute count: a nose or a mouth line is small but real
        finding('empty_part', 'Almost nothing is visible: the part is missing, fully transparent or lost in the cutout.', int(visible.sum()))
    elif coverage > 0.9 and not any(word in role_l for word in FULL):
        finding('no_transparency', 'The part covers nearly the whole canvas: the background was probably not removed.', coverage)

    board = _checkerboard(rgb, alpha, np)
    if board:
        finding('painted_checkerboard', 'A grey checkerboard is painted into the image instead of real transparency.', board)

    band = _edge_band(alpha, np)
    spill = 0.0
    if band.sum() >= 50:
        r, g, b = (rgb[:, :, i].astype(np.int16) for i in range(3))
        green = (g > r + 40) & (g > b + 40)
        magenta = (r > g + 60) & (b > g + 60)
        spill = float(((green | magenta) & band).sum()) / float(band.sum())
        inner = float(((green | magenta) & opaque & ~band).sum()) / float(max(1, (opaque & ~band).sum()))
        if spill > 0.05 and spill > inner * 3:
            finding('key_colour_fringe', 'Green or magenta from the cutout key remains along the edge (heuristic; ignore for a character in those colours).', spill)

    haze = float((visible & (alpha < 48)).sum()) / float(max(1, opaque.sum()))
    if opaque.any() and haze > 0.5:
        finding('faint_haze', 'A large faint veil surrounds the part; it will show as a ghost when the part moves.', haze)

    holes = _enclosed_holes(opaque, np) if opaque.any() else 0.0
    if any(word in role_l for word in HEAVY) and holes > 0.02:
        finding('hollow_part', 'The part has transparent holes where other features were cut out; a complete part is painted solid underneath.', holes)

    return {'measures': {'coverage': round(coverage, 5), 'key_fringe': round(spill, 4), 'haze': round(haze, 4),
                         'enclosed_holes': round(holes, 4), 'checkerboard': round(float(board), 2)}, 'findings': findings}


def check_pairs(parts, np=None):
    """Find the same painted content present in two parts (for example hair generated into two layers)."""
    np = np or _numpy()
    arrays = [(name, np.asarray(image.convert('RGBA'))) for name, _role, image in parts]
    findings = []
    for i, (name_a, a) in enumerate(arrays):
        solid_a = a[:, :, 3] > 200
        for name_b, b in arrays[i + 1:]:
            solid_b = b[:, :, 3] > 200
            both = solid_a & solid_b
            smaller = min(int(solid_a.sum()), int(solid_b.sum()))
            if smaller < 100 or both.sum() < 0.3 * smaller:
                continue
            difference = float(np.abs(a[:, :, :3].astype(np.int16) - b[:, :, :3])[both].mean())
            if difference < 10:
                findings.append({'gate': 'duplicated_content', 'part': name_a, 'other': name_b,
                                 'value': round(float(both.sum()) / smaller, 4),
                                 'message': 'These two parts contain the same painted pixels in the same place; when one moves the picture doubles.'})
    return findings


def check_overlap(parts, np=None):
    """Complete parts are painted underneath their neighbours, so they overlap. Slices of one flat
    picture do not overlap at all, and tear apart as soon as one of them moves."""
    np = np or _numpy()
    if len(parts) < 4:
        return None, []
    total = 0
    union = None
    for _name, _role, image in parts:
        solid = np.asarray(image.convert('RGBA'))[:, :, 3] > 200
        total += int(solid.sum())
        union = solid.copy() if union is None else union | solid
    if not union.any():
        return None, []
    overlap = (total - int(union.sum())) / float(union.sum())
    findings = []
    if overlap < 0.03:
        findings.append({'gate': 'interlocked_slices', 'value': round(overlap, 4),
                         'message': 'The parts barely overlap: they are slices of one flat picture, not complete parts. '
                                    'Paint each part whole, including what its neighbours hide (skin under the bangs, hair behind the face).'})
    return round(overlap, 4), findings


HAIR = {'hair', 'bang', 'fringe', 'tail', 'twintail', 'ponytail', 'bun', 'ahoge', 'lock', 'sidelock', 'braid'}
SKIN = {'face', 'skin', 'neck', 'ear', 'body', 'torso', 'arm', 'hand', 'leg'}
EYE_WHITE = {'sclera', 'eyewhite', 'white'}


def _words(*texts):
    """Whole words of a part name ('RearHeadVolume' -> rear, head, volume), so 'ear' does not match 'rear'."""
    import re
    found = set()
    for text in texts:
        for word in re.findall(r'[A-Z]+(?![a-z])|[A-Za-z][a-z]*', text or ''):
            word = word.lower()
            found.add(word)
            if word.endswith('s') and word[:-1] in HAIR | SKIN:
                found.add(word[:-1])
    return found


def check_shared_pixels(parts, np=None):
    """Skin left on a hair part (or hair on a skin part) is invisible at rest, because the stray pixels
    match the picture exactly. They show as soon as the hair moves. Complete hair and skin parts overlap
    but never hold the same pixels, so identical pixels in both is the sign. Heuristic: it relies on
    part names, and hair close to skin colour can trip it."""
    np = np or _numpy()
    kinds = []
    for name, role, image in parts:
        words = _words(name, role)
        hair = bool(words & HAIR)
        skin = bool(words & SKIN) and not hair
        kinds.append((name, 'hair' if hair else 'skin' if skin else None, np.asarray(image.convert('RGBA'))))
    limit = max(150, int(0.0002 * kinds[0][2].shape[0] * kinds[0][2].shape[1]))
    findings = []
    for i, (name_a, kind_a, a) in enumerate(kinds):
        for name_b, kind_b, b in kinds[i + 1:]:
            if not kind_a or not kind_b or kind_a == kind_b:
                continue
            both = (a[:, :, 3] > 200) & (b[:, :, 3] > 200)
            same = int((both & (np.abs(a[:, :, :3].astype(np.int16) - b[:, :, :3]).max(axis=2) < 8)).sum())
            if same > limit:
                hair_name, skin_name = (name_a, name_b) if kind_a == 'hair' else (name_b, name_a)
                findings.append({'gate': 'hair_skin_shared_pixels', 'part': hair_name, 'other': skin_name, 'value': same,
                                 'message': 'A hair part and a skin part hold the same pixels in the same place: skin was left on the hair part '
                                            '(or hair on the skin part). It looks right at rest and tears when the hair moves.'})
    return findings


def _background(rgb, np):
    corners = np.array([rgb[0, 0], rgb[0, -1], rgb[-1, 0], rgb[-1, -1]], dtype=np.int16)
    return np.median(corners, axis=0)


def check_assembly(parts, reference, np=None):
    """Compare the back-to-front composite of the parts with the approved picture."""
    np = np or _numpy()
    canvas = parts[0][2].size
    composite = Image.new('RGBA', canvas, (0, 0, 0, 0))
    for _name, _role, image in parts:
        composite.alpha_composite(image.convert('RGBA'))
    if reference.size != canvas:
        raise ValueError('Reference size %sx%s differs from the canvas %sx%s' % (*reference.size, *canvas))
    ref_alpha = np.asarray(reference.convert('RGBA'))[:, :, 3]
    backing = Image.new('RGBA', canvas, (255, 255, 255, 255))
    backing.alpha_composite(reference.convert('RGBA'))
    ref_rgb = np.asarray(backing.convert('RGB')).astype(np.int16)
    comp = np.asarray(composite)
    covered = comp[:, :, 3] > 200
    over_white = Image.new('RGBA', canvas, (255, 255, 255, 255))
    over_white.alpha_composite(composite)
    delta = np.abs(np.asarray(over_white.convert('RGB')).astype(np.int16) - ref_rgb).max(axis=2)
    if (ref_alpha < 8).mean() > 0.02:  # a cut-out reference says exactly where the character is
        subject = ref_alpha > 200
    else:
        subject = np.abs(ref_rgb - _background(ref_rgb, np)).max(axis=2) > 35
    either = covered | subject
    changed = float((delta[either] > 40).mean()) if either.any() else 1.0
    uncovered = float((subject & ~covered).sum()) / float(max(1, subject.sum()))
    stray = float((covered & (ref_alpha < 8 if (ref_alpha < 8).mean() > 0.02 else ~subject)).sum()) / float(max(1, covered.sum()))
    findings = []
    if changed > 0.03:
        findings.append({'gate': 'assembly_differs', 'value': round(changed, 4),
                         'message': 'The reassembled parts do not reproduce the approved picture: parts are misplaced, rescaled or repainted.'})
    if uncovered > 0.02:
        findings.append({'gate': 'assembly_gaps', 'value': round(uncovered, 4),
                         'message': 'Part of the character in the approved picture is not covered by any part.'})
    if stray > 0.05:
        findings.append({'gate': 'assembly_overflow', 'value': round(stray, 4),
                         'message': 'Parts extend well outside the character in the approved picture (heuristic unless the picture is a cut-out).'})
    return {'measures': {'changed_pixels': round(changed, 4), 'uncovered': round(uncovered, 4), 'outside': round(stray, 4)},
            'findings': findings, 'composite': composite, 'delta': delta}


def check_ownership(parts, reference, np=None, margin=14):
    """Where two parts overlap, the one drawn in front should be the one that looks like the approved
    picture there. If the part underneath matches the picture clearly better, the front part holds
    pixels that belong to the other (skin left on a hair part), or the two are in the wrong order.
    The pair test and its margin follow live2d-forge's headwear/hair ghost gate, generalised."""
    np = np or _numpy()
    canvas = parts[0][2].size
    backing = Image.new('RGBA', canvas, (255, 255, 255, 255))
    backing.alpha_composite(reference.convert('RGBA'))
    ref = np.asarray(backing.convert('RGB')).astype(np.int16)
    ref_solid = np.asarray(reference.convert('RGBA'))[:, :, 3] > 200
    arrays = [(name, np.asarray(image.convert('RGBA'))) for name, _role, image in parts]
    limit = max(150, int(0.0002 * canvas[0] * canvas[1]))
    top = np.full(canvas[::-1], -1, np.int32)
    for index, (_name, data) in enumerate(arrays):
        top[data[:, :, 3] > 200] = index
    errors = {}

    def error(index):
        if index not in errors:
            errors[index] = np.abs(arrays[index][1][:, :, :3].astype(np.int16) - ref).max(axis=2).astype(np.uint8)
        return errors[index]

    findings = []
    for front in range(len(arrays)):
        shown = (top == front) & ref_solid
        if shown.sum() < limit:
            continue
        shown &= error(front) > 2 * margin  # the front part is visibly off here
        if shown.sum() < limit:
            continue
        for back in range(front):
            under = shown & (arrays[back][1][:, :, 3] > 200)
            if under.sum() < limit:
                continue
            wrong = int((under & (error(back).astype(np.int16) + margin < error(front))).sum())
            if wrong > limit:
                findings.append({'gate': 'wrong_owner', 'part': arrays[front][0], 'other': arrays[back][0], 'value': wrong,
                                 'message': 'Here the part underneath matches the approved picture better than the part drawn over it: '
                                            'the front part contains pixels that belong to the other, or the two are in the wrong order.'})
    findings.sort(key=lambda f: -f['value'])
    return findings[:8]


def check_outside(parts, reference, np=None):
    """Paint where the approved cut-out picture is empty (needs a reference with real transparency)."""
    np = np or _numpy()
    ref_alpha = np.asarray(reference.convert('RGBA'))[:, :, 3]
    if (ref_alpha < 8).mean() <= 0.02:
        return []
    near = ref_alpha >= 15
    for _ in range(3):
        grown = near.copy()
        grown[1:, :] |= near[:-1, :]; grown[:-1, :] |= near[1:, :]
        grown[:, 1:] |= near[:, :-1]; grown[:, :-1] |= near[:, 1:]
        near = grown
    limit = max(40, int(0.00004 * ref_alpha.size))
    findings = []
    for name, _role, image in parts:
        stray = int(((np.asarray(image.convert('RGBA'))[:, :, 3] > 25) & ~near).sum())
        if stray > limit:
            findings.append({'gate': 'paint_outside_character', 'part': name, 'value': stray,
                             'message': 'This part has paint where the approved picture is empty: leftover background, a sliver or a misplaced part.'})
    return findings


def _box(image, np, threshold=64):
    ys, xs = np.where(np.asarray(image.convert('RGBA'))[:, :, 3] > threshold)
    return None if not len(xs) else (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)


def check_structure(parts, np=None, slack=4):
    """Cheap anatomy facts from part names: an iris sits inside its eye white and is drawn above it;
    the mouth is below the eyes. Assertions of this kind come from lobehub-live2d-studio's layer tests."""
    np = np or _numpy()
    findings = []
    names = [_words(name) for name, _r, _i in parts]
    boxes = [_box(image, np) for _n, _r, image in parts]
    for i, name in enumerate(names):
        if 'iris' not in name or boxes[i] is None:
            continue
        stem = name - {'iris', 'eye'}
        for j, other in enumerate(names):
            if j == i or boxes[j] is None or not other & EYE_WHITE:
                continue
            if other - EYE_WHITE - {'eye'} != stem:
                continue
            a, b = boxes[i], boxes[j]
            if a[0] < b[0] - slack or a[1] < b[1] - slack or a[2] > b[2] + slack or a[3] > b[3] + slack:
                findings.append({'gate': 'iris_outside_eye_white', 'part': parts[i][0], 'other': parts[j][0], 'value': 1,
                                 'message': 'The iris extends past its eye white, so clipping will cut it or it will show on the skin. Extend the eye white under the lids.'})
            if i < j:
                findings.append({'gate': 'iris_under_eye_white', 'part': parts[i][0], 'other': parts[j][0], 'value': 1,
                                 'message': 'The iris is ordered behind its eye white and will be hidden.'})
    eyes = [b for n, b in zip(names, boxes) if b and n & {'eye', 'iris', 'sclera', 'pupil'} and not n & {'brow', 'eyebrow', 'mask'}]
    mouths = [b for n, b in zip(names, boxes) if b and 'mouth' in n]
    if eyes and mouths:
        eye_y = sum((b[1] + b[3]) / 2 for b in eyes) / len(eyes)
        mouth_y = sum((b[1] + b[3]) / 2 for b in mouths) / len(mouths)
        if mouth_y <= eye_y:
            findings.append({'gate': 'mouth_above_eyes', 'value': round(eye_y - mouth_y, 1),
                             'message': 'The mouth parts sit above the eye parts: a part is misplaced or misnamed.'})
    return findings


def sheet(reference, composite, delta, np=None, gain=5):
    """Original, reassembled parts, and their difference multiplied by `gain`, side by side."""
    np = np or _numpy()
    w, h = reference.size
    out = Image.new('RGB', (w * 3, h), (255, 255, 255))
    for column, picture in ((0, reference), (1, composite)):
        backing = Image.new('RGBA', (w, h), (255, 255, 255, 255))
        backing.alpha_composite(picture.convert('RGBA'))
        out.paste(backing.convert('RGB'), (w * column, 0))
    heat = np.clip(delta.astype(np.int32) * gain, 0, 255).astype(np.uint8)
    out.paste(Image.fromarray(heat, 'L').convert('RGB'), (w * 2, 0))
    return out


def check_parts(parts, reference=None):
    """parts: [(name, role, canvas-sized RGBA image)] back to front. Returns a JSON-safe report (+ images)."""
    np = _numpy()
    if not parts:
        raise ValueError('No parts to check')
    if len({image.size for _n, _r, image in parts}) != 1:
        raise ValueError('Place every part on the shared canvas before checking')
    report = {'parts': {}, 'findings': []}
    for name, role, image in parts:
        result = check_part(name, role, image, np)
        report['parts'][name] = result['measures']
        report['findings'] += result['findings']
    report['findings'] += check_pairs(parts, np)
    report['findings'] += check_shared_pixels(parts, np)
    report['overlap'], sliced = check_overlap(parts, np)
    report['findings'] += sliced
    report['findings'] += check_structure(parts, np)
    images = {}
    if reference is not None:
        assembly = check_assembly(parts, reference, np)
        report['assembly'] = assembly['measures']
        report['findings'] += assembly['findings']
        report['findings'] += check_ownership(parts, reference, np)
        report['findings'] += check_outside(parts, reference, np)
        images['sheet'] = sheet(reference, assembly['composite'], assembly['delta'], np)
    report['passed'] = not report['findings']
    report['notice'] = ('No gate fired. This is not approval: look at the sheet and each part alone before rigging.'
                        if report['passed'] else 'Fix or explain each finding before rigging; several gates are heuristics.')
    return report, images
