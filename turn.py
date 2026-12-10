"""Plan a left/right and up/down head turn from flat parts: where each point of each part should move.

A drawn head is treated as a shallow dome. Each part sits at a depth in front of or behind the face
(bangs in front, back hair behind), the dome is rotated a little, and the points are projected back
to the picture. Near parts move further than far ones, which is what reads as a turn.

This is a planner, not a rig: it returns displacements for a grid of points per part at the nine
key poses (AngleX and AngleY at minimum, zero, maximum), plus a measure of how hard each pose
squeezes the face, so the turn can be limited before anything is built. The dome and the depth
table follow LivLiv (Apache-2.0); the limit test follows the idea of live2d-forge's angle limiter
(MIT). The code is written for this plugin.
"""
import math

# depth in head radii: positive is toward the viewer. First match wins, so order matters.
DEPTHS = (
    (('back', 'rear'), -0.35), (('twintail', 'ponytail', 'tail', 'braid'), -0.25), (('ear',), -0.05),
    (('bang', 'bangs', 'fringe', 'front', 'ahoge'), 0.35), (('glasses',), 0.30), (('side', 'sidelock', 'hat', 'cap', 'headwear'), 0.25),
    (('brow', 'eyebrow'), 0.16), (('mouth', 'lip', 'teeth', 'tongue', 'tusk'), 0.14),
    (('eye', 'iris', 'pupil', 'sclera', 'lash', 'lid', 'white'), 0.12), (('nose', 'blush', 'cheek'), 0.08),
    (('hair',), 0.20), (('face', 'head', 'skin'), 0.0),
)
HAIR = ('back', 'rear', 'twintail', 'ponytail', 'tail', 'braid', 'bang', 'bangs', 'fringe', 'front', 'ahoge', 'side', 'sidelock', 'hair')
BULGE, YAW_AT_30, PITCH_AT_30 = 0.6, 0.27, 0.22


def _words(text):
    import re
    return {w.lower() for w in re.findall(r'[A-Z]+(?![a-z])|[A-Za-z][a-z]*', text or '')}


def depth_of(name, role=''):
    """(depth, is_hair) for a part, from whole words in its name and role. Unknown parts get None."""
    words = _words(name) | _words(role)
    for keys, depth in DEPTHS:
        if words & set(keys):
            return depth, bool(words & set(HAIR))
    return None, False


def move(x, y, head, depth, angle_x, angle_y, hair=False, strength=1.0):
    """Where the point (x, y) of a part at `depth` lands for these head angles (degrees, Cubism signs:
    positive AngleX turns toward the viewer's right, positive AngleY looks up).
    head: (cx, cy, rx, ry), the face ellipse in canvas pixels."""
    cx, cy, rx, ry = head
    u, v = (x - cx) / rx, (y - cy) / ry
    rr = math.hypot(u, v)
    if hair:  # hair turns with the skull near it and hangs free further out
        full, end = (0.55, 1.0) if depth > 0.3 else (0.7, 1.0)
        fade = 1.0 if rr <= full else 0.0 if rr >= end else 1 - (rr - full) / (end - full)
        own = depth * fade
    else:
        own = depth
    follow = 1.0 if rr <= 1.0 else max(0.0, 1 - (rr - 1.0) / 0.6)  # parts outside the head ellipse follow less and less
    z = BULGE * max(0.0, 1 - rr * rr) + own
    yaw = angle_x / 30.0 * YAW_AT_30 * strength
    p = angle_y / 30.0
    pitch = p * (1 - 0.25 * p * p) * PITCH_AT_30 * strength
    u2 = u * math.cos(yaw) + z * math.sin(yaw)
    z2 = -u * math.sin(yaw) + z * math.cos(yaw)
    v2 = v * math.cos(pitch) - z2 * math.sin(pitch)
    du, dv = (u2 - u) + 0.12 * math.sin(yaw), (v2 - v) - 0.08 * math.sin(pitch)
    return x + du * rx * follow, y + dv * ry * follow


def squeeze(head, angle_x, angle_y, strength=1.0, samples=7):
    """How hard this pose compresses and stretches the face surface: the smallest and largest local
    scale over a grid of face points, and whether any spot folds. 1.0 means unchanged."""
    cx, cy, rx, ry = head
    low, high, folded = 1.0, 1.0, False
    step = 1e-3
    for i in range(samples):
        for j in range(samples):
            u, v = -0.85 + 1.7 * i / (samples - 1), -0.85 + 1.7 * j / (samples - 1)
            if math.hypot(u, v) > 0.9:
                continue
            x, y = cx + u * rx, cy + v * ry
            a = move(x, y, head, 0.0, angle_x, angle_y, False, strength)
            b = move(x + step * rx, y, head, 0.0, angle_x, angle_y, False, strength)
            c = move(x, y + step * ry, head, 0.0, angle_x, angle_y, False, strength)
            j00, j10 = (b[0] - a[0]) / (step * rx), (b[1] - a[1]) / (step * rx)
            j01, j11 = (c[0] - a[0]) / (step * ry), (c[1] - a[1]) / (step * ry)
            det = j00 * j11 - j01 * j10
            folded = folded or det <= 0
            total = j00 * j00 + j01 * j01 + j10 * j10 + j11 * j11
            root = math.sqrt(max(0.0, total * total / 4 - det * det))
            low = min(low, math.sqrt(max(0.0, total / 2 - root)))
            high = max(high, math.sqrt(total / 2 + root))
    return {'smallest_scale': round(low, 3), 'largest_scale': round(high, 3), 'folds': folded}


def safe_strength(head, angle_x=30, angle_y=30, floor=0.6, ceiling=1.5):
    """The largest strength (0..1) at which no face point is squeezed below `floor` or stretched past
    `ceiling` at the corner poses. 1.0 means the full default turn is within the limits."""
    def fine(strength):
        for ax, ay in ((angle_x, 0), (0, angle_y), (angle_x, angle_y), (angle_x, -angle_y)):
            s = squeeze(head, ax, ay, strength)
            if s['folds'] or s['smallest_scale'] < floor or s['largest_scale'] > ceiling:
                return False
        return True
    if fine(1.0):
        return 1.0
    lo, hi = 0.0, 1.0
    for _ in range(13):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if fine(mid) else (lo, mid)
    return round(lo, 3)


def plan(parts, head, angle_x=30, angle_y=30, grid=5, strength=None):
    """parts: [(name, role, (x0, y0, x1, y1))]. Returns per part its depth and, for a grid of points
    over its box, the displacement at each of the nine key poses."""
    if grid < 2 or grid > 17:
        raise ValueError('grid 2 to 17 points a side')
    if head[2] <= 0 or head[3] <= 0:
        raise ValueError('The head ellipse needs positive radii')
    limit = safe_strength(head, angle_x, angle_y)
    strength = limit if strength is None else float(strength)
    poses = [(ax, ay) for ay in (-angle_y, 0, angle_y) for ax in (-angle_x, 0, angle_x)]
    out, unknown = [], []
    for name, role, box in parts:
        depth, hair = depth_of(name, role)
        if depth is None:
            unknown.append(name)
            continue
        x0, y0, x1, y1 = box
        points = [(x0 + (x1 - x0) * i / (grid - 1), y0 + (y1 - y0) * j / (grid - 1)) for j in range(grid) for i in range(grid)]
        keys = []
        for ax, ay in poses:
            moved = [move(x, y, head, depth, ax, ay, hair, strength) for x, y in points]
            keys.append({'angle_x': ax, 'angle_y': ay, 'delta': [[round(mx - x, 3), round(my - y, 3)] for (x, y), (mx, my) in zip(points, moved)]})
        centre = move((x0 + x1) / 2, (y0 + y1) / 2, head, depth, angle_x, 0, hair, strength)
        out.append({'name': name, 'depth': depth, 'hair': hair, 'grid': grid, 'points': [[round(x, 3), round(y, 3)] for x, y in points], 'keys': keys,
                    'centre_shift_at_full_turn': round(centre[0] - (x0 + x1) / 2, 2)})
    return {'head': list(head), 'strength': strength, 'safe_strength': limit, 'angle_x': angle_x, 'angle_y': angle_y,
            'face_squeeze_at_corner': squeeze(head, angle_x, angle_y, strength), 'parts': out, 'not_planned': unknown}
