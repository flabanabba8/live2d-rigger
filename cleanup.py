"""Deterministic clean-up of separated parts against the approved picture.

Image models repaint what they were only asked to cut out: colours drift, a part lands a few pixels
off, bright fringes appear. These steps pull a part back toward the approved picture where the two
agree, and leave invented hidden areas alone. Every function takes and returns canvas-sized RGBA
images and reports what it changed; none calls a model.

Ideas collected in December 2026 from other open tools, reimplemented here (no code copied):
restoring matching pixels, the small offset search with an accept rule and the eye-white cover from
nano-live2d-studio's post-processor; the ring colour match from lobehub-live2d-studio (MIT); fringe
clean-up and colour bleed from live2d-forge (MIT).
"""
from PIL import Image, ImageFilter


def _numpy():
    try:
        import numpy as np
    except ImportError:
        raise ValueError('Part clean-up needs NumPy in the plugin runtime') from None
    return np


def _arrays(*images):
    np = _numpy()
    out = [np.asarray(image.convert('RGBA')).astype(np.int16) for image in images]
    if len({a.shape for a in out}) != 1:
        raise ValueError('Images must share one canvas size')
    return [np] + out


def _image(array, np):
    return Image.fromarray(np.clip(array, 0, 255).astype(np.uint8), 'RGBA')


def visible_mask(parts, index, cover=128):
    """Where part `index` of [(name, role, image)] (back to front) is the part you actually see.
    A later part hides a pixel when its alpha reaches `cover`; pass a low value to demand that
    nothing at all is painted over the pixel."""
    np = _numpy()
    mask = np.asarray(parts[index][2].convert('RGBA'))[:, :, 3] > 16
    for _name, _role, image in parts[index + 1:]:
        mask &= np.asarray(image.convert('RGBA'))[:, :, 3] < cover
    return mask


def restore_original(part, reference, visible=None, tolerance=72, strength=0.9):
    """Blend the part toward the approved picture wherever the two nearly agree.

    Visible areas get the approved painting back; areas that differ (invented hidden paint) are
    kept. Pass `visible` (visible_mask with a low cover value) so paint under another part, even a
    soft shadow or blush, is never touched.
    """
    np, p, r = _arrays(part, reference)
    diff = np.abs(p[:, :, :3] - r[:, :, :3]).mean(axis=2)
    # only fully opaque pixels: a soft edge shows a blend with what lies under it, which is not the part's colour
    where = (p[:, :, 3] == 255) & (r[:, :, 3] >= 180) & (diff < tolerance)
    if visible is not None:
        where &= visible
    weight = np.clip((tolerance - diff) / (tolerance * 0.55), 0, 1) * strength * where
    out = p.astype(np.float32)
    out[:, :, :3] = p[:, :, :3] * (1 - weight[:, :, None]) + r[:, :, :3] * weight[:, :, None]
    painted = int((p[:, :, 3] >= 16).sum())
    before = float(diff[where].mean()) if where.any() else 0.0
    return _image(np.rint(out), np), {'restored_pixels': int(where.sum()), 'part_pixels': painted,
                                      'mean_difference_before': round(before, 2)}


def nudge(part, reference, visible=None, reach=4, accept=0.86):
    """Find the whole-pixel shift (within `reach`) that best matches the picture; keep it only if it
    is clearly better than no shift. Returns the shifted part, or the part unchanged."""
    np, p, r = _arrays(part, reference)
    solid = p[:, :, 3] >= 120
    if visible is not None:
        solid &= visible
    ys, xs = np.where(solid)
    if len(xs) < 40:
        return part, {'dx': 0, 'dy': 0, 'applied': False, 'reason': 'too few opaque pixels to judge'}
    step = max(1, len(xs) // 4000)
    ys, xs = ys[::step], xs[::step]
    colours = p[ys, xs, :3]
    h, w = solid.shape

    def score(dx, dy):
        sy, sx = np.clip(ys + dy, 0, h - 1), np.clip(xs + dx, 0, w - 1)
        target = r[sy, sx]
        return float((np.abs(colours - target[:, :3]).mean(axis=1) + 140 * (target[:, 3] < 40)).mean())

    zero = score(0, 0)
    best, shift = zero, (0, 0)
    for dy in range(-reach, reach + 1):
        for dx in range(-reach, reach + 1):
            value = score(dx, dy)
            if value < best:
                best, shift = value, (dx, dy)
    report = {'dx': shift[0], 'dy': shift[1], 'score_unshifted': round(zero, 2), 'score_best': round(best, 2)}
    if shift == (0, 0) or best >= accept * zero:
        return part, {**report, 'applied': False, 'reason': 'no shift is clearly better'}
    moved = Image.new('RGBA', part.size, (0, 0, 0, 0))
    moved.paste(part.convert('RGBA'), shift)
    return moved, {**report, 'applied': True}


def bleed_colour(part, passes=4):
    """Spread edge colour into fully transparent pixels (alpha stays 0), so texture filtering and
    mesh edges do not pull in black. Changes no visible pixel."""
    np, p = _arrays(part)
    rgb, alpha = p[:, :, :3].astype(np.float32), p[:, :, 3]
    known = alpha > 0
    start = int(known.sum())
    for _ in range(passes):
        total = np.zeros_like(rgb)
        count = np.zeros(known.shape, np.float32)
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            total += np.roll(rgb * known[:, :, None], (dy, dx), (0, 1))
            count += np.roll(known, (dy, dx), (0, 1))
        new = ~known & (count > 0)
        rgb[new] = total[new] / count[new][:, None]
        known = known | new
    out = np.dstack([np.rint(rgb), alpha])
    return _image(out, np), {'coloured_transparent_pixels': int(known.sum()) - start}


def clean_fringe(part, cut=12, core=232, margin=14, depth=3):
    """Remove faint specks and pull a bright halo at the edge (up to `depth` pixels wide) back to the
    colour just inside it. Parts thinner than twice the depth have no inside and are left as they are."""
    np, p = _arrays(part)
    alpha = p[:, :, 3].copy()
    specks = int(((alpha > 0) & (alpha < cut)).sum())
    alpha[alpha < cut] = 0
    solid = Image.fromarray(((alpha >= core) * 255).astype(np.uint8))
    inner = np.asarray(solid.filter(ImageFilter.MinFilter(2 * depth + 1))) > 127
    if not inner.any():
        return _image(np.dstack([p[:, :, :3], alpha]), np), {'specks_removed': specks, 'halo_pixels': 0}
    # colour of the nearest inner pixel, by spreading inner colours outward a few pixels
    rgb, known = p[:, :, :3].astype(np.float32).copy(), inner.copy()
    for _ in range(depth + 4):
        total = np.zeros_like(rgb)
        count = np.zeros(known.shape, np.float32)
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            total += np.roll(rgb * known[:, :, None], (dy, dx), (0, 1))
            count += np.roll(known, (dy, dx), (0, 1))
        new = ~known & (count > 0)
        rgb[new] = total[new] / count[new][:, None]
        known = known | new
    luma = lambda a: a[:, :, 0] * 0.299 + a[:, :, 1] * 0.587 + a[:, :, 2] * 0.114
    brighter = luma(p[:, :, :3].astype(np.float32)) - luma(rgb)
    rim = (alpha > 0) & ~inner & known & (brighter > margin)
    weight = np.clip((brighter - 12) / 30, 0, 0.88) * rim
    out = p[:, :, :3] * (1 - weight[:, :, None]) + rgb * weight[:, :, None]
    return _image(np.dstack([np.rint(out), alpha]), np), {'specks_removed': specks, 'halo_pixels': int(rim.sum())}


def cover_iris(eye_white, iris, colour=(236, 240, 248)):
    """Extend the eye white under the whole iris, so using it as a clipping mask never flattens the
    iris at the lids. Only columns the eye white already spans are extended."""
    np, w, i = _arrays(eye_white, iris)
    cols = np.where((w[:, :, 3] > 32).any(axis=0))[0]
    if not len(cols):
        raise ValueError('The eye white has no visible pixels')
    span = np.zeros(w.shape[:2], bool)
    span[:, max(0, cols[0] - 2):cols[-1] + 3] = True
    need = span & (i[:, :, 3] >= 32) & (i[:, :, 3] > w[:, :, 3])
    out = w.copy()
    out[need, 0], out[need, 1], out[need, 2] = colour
    out[:, :, 3] = np.where(need, i[:, :, 3], w[:, :, 3])
    return _image(out, np), {'extended_pixels': int(need.sum())}


def remove_double_cover(part, front, gain=1.25, floor=42):
    """Cut out of `part` what `front` already paints (side hair that repeats the bangs)."""
    np, p, f = _arrays(part, front)
    alpha = p[:, :, 3] * np.clip(1 - gain * f[:, :, 3] / 255.0, 0, 1)
    alpha[alpha < floor] = 0
    removed = int(((p[:, :, 3] >= floor) & (alpha < floor)).sum())
    return _image(np.dstack([p[:, :, :3], np.rint(alpha)]), np), {'removed_pixels': removed}


def match_ring_colour(patch, under, low=0.8, high=1.12):
    """Scale a patch's colour so its bright border matches what lies under it (removes the pale or
    dark halo around an eye or mouth patch pasted onto a face)."""
    np, p, u = _arrays(patch, under)
    ys, xs = np.where(p[:, :, 3] > 40)
    if not len(xs):
        raise ValueError('The patch has no visible pixels')
    ring_width = max(10, int(0.2 * min(xs.max() - xs.min() + 1, ys.max() - ys.min() + 1)))
    solid = Image.fromarray(((p[:, :, 3] > 40) * 255).astype(np.uint8))
    inner = np.asarray(solid.filter(ImageFilter.MinFilter(2 * ring_width + 1))) > 127
    ring = (p[:, :, 3] > 40) & ~inner & (u[:, :, 3] > 240)
    luma = lambda a: a[:, :, 0] * 0.299 + a[:, :, 1] * 0.587 + a[:, :, 2] * 0.114
    bright = ring & (luma(p) > 160) & (luma(u) > 160)
    if bright.sum() < 20:
        return patch, {'applied': False, 'reason': 'not enough bright border pixels to compare'}
    gain = np.clip(u[bright][:, :3].mean(axis=0) / np.maximum(1, p[bright][:, :3].mean(axis=0)), low, high)
    out = p.astype(np.float32)
    out[:, :, :3] *= gain
    return _image(np.rint(out), np), {'applied': True, 'gain': [round(float(g), 3) for g in gain]}


def match_skin(face, reference, features=()):
    """Shift a regenerated face base's skin to the mean and spread of the approved picture's skin,
    measured on bright skin away from the features (eyes, mouth, hair passed as images)."""
    np, f, r = _arrays(face, reference)
    blocked = np.zeros(f.shape[:2], bool)
    for image in features:
        blocked |= np.asarray(image.convert('RGBA'))[:, :, 3] > 32
    blocked = np.asarray(Image.fromarray((blocked * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(13))) > 127
    luma = lambda a: a[:, :, 0] * 0.299 + a[:, :, 1] * 0.587 + a[:, :, 2] * 0.114
    clean = (f[:, :, 3] > 200) & (r[:, :, 3] > 200) & ~blocked & (luma(f) > 150) & (luma(r) > 150)
    if clean.sum() < 350:
        return face, {'applied': False, 'reason': 'not enough clean bright skin to compare'}
    out = f.astype(np.float32)
    shifts = []
    for c in range(3):
        mine, theirs = f[:, :, c][clean].astype(np.float32), r[:, :, c][clean].astype(np.float32)
        ratio = float(np.clip(theirs.std() / max(1e-3, mine.std()), 0.8, 1.25))
        out[:, :, c] = (f[:, :, c] - mine.mean()) * ratio + theirs.mean()
        shifts.append(round(float(theirs.mean() - mine.mean()), 2))
    return _image(np.rint(out), np), {'applied': True, 'mean_shift': shifts, 'sampled_pixels': int(clean.sum())}


STEPS = {'restore_original': restore_original, 'nudge': nudge, 'clean_fringe': clean_fringe, 'bleed_colour': bleed_colour}
