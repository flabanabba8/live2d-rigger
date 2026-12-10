"""Which hair should swing, and how: a plan for hair physics from the placed parts.

Hair lying on the skull must turn with the head and not swing; only hair that hangs below it
should be given physics, and more the further down it reaches. This finds the hanging part of
each hair layer and suggests spring settings. The hanging-hair selection and the starting
frequencies follow LivLiv (Apache-2.0). A planner only: no physics file is written.
"""


def _numpy():
    try:
        import numpy as np
    except ImportError:
        raise ValueError('Hair planning needs NumPy in the plugin runtime') from None
    return np


def hanging(hair, head_box, front=False):
    """hair: canvas-sized RGBA. head_box: [x, y, w, h] of the face. Returns how much of the layer
    hangs below the head, how far, and a suggested pendulum."""
    np = _numpy()
    alpha = np.asarray(hair.convert('RGBA'))[:, :, 3] > 64
    total = int(alpha.sum())
    if total < 50:
        raise ValueError('The hair layer has too few visible pixels')
    x, y, w, h = head_box
    start = y + h  # the chin line: hair below it is free of the skull
    ys = np.where(alpha.any(axis=1))[0]
    below = alpha.copy()
    below[:int(start)] = False
    # only hair connected to hair above the chin line hangs from the head (a detached piece is something else)
    step = max(1, max(alpha.shape) // 256)
    small = alpha[::step, ::step]
    reach = np.zeros_like(small)
    reach[:max(1, int(start) // step)] = small[:max(1, int(start) // step)]
    for _ in range(small.size):
        grown = reach.copy()
        grown[1:, :] |= reach[:-1, :]; grown[:-1, :] |= reach[1:, :]
        grown[:, 1:] |= reach[:, :-1]; grown[:, :-1] |= reach[:, 1:]
        grown &= small
        if (grown == reach).all():
            break
        reach = grown
    connected = np.kron(reach, np.ones((step, step), bool))[:alpha.shape[0], :alpha.shape[1]]
    hangs = below & connected
    length = float(ys[-1] - start) if hangs.any() else 0.0
    share = float(hangs.sum()) / total
    swings = share > 0.08 and length > 0.25 * h
    plan = {'hanging_share': round(share, 3), 'hanging_length': round(max(0.0, length), 1), 'length_in_head_heights': round(max(0.0, length) / h, 2),
            'detached_share': round(float((below & ~connected).sum()) / total, 3), 'swings': bool(swings)}
    if swings:
        long = length > 1.2 * h
        plan['suggestion'] = {'frequency_hz': 1.9 if front else 1.1, 'damping': 0.45 if front else 0.38,
                              'segments': 2 if not long else min(5, 2 + int(length / h)),
                              'weight': 'zero at the chin line, rising with distance below it (power 1.3), reduced where the body covers the hair',
                              'pivot': [round(x + w / 2, 1), round(float(start), 1)]}
    else:
        plan['suggestion'] = None
    return plan
