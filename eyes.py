"""Plan a blink from the eye art: the line the lashes close onto and the lid's shape at each key.

Squashing an eye toward a straight line looks like a shutter. A drawn closed eye follows a curve,
so the open lid should travel to that curve. This module fits the curve from a closed-eye drawing
(or falls back to the bottom of the eye white) and returns, per column, where the upper lid edge
sits at each key value of the eye-open parameter. A planner only: nothing is rigged.

The closed-lash fit follows LivLiv (Apache-2.0); the keyed lid curves follow live2d-forge (MIT).
"""
KEYS = (0.0, 0.2, 0.5, 0.7, 1.0)


def _numpy():
    try:
        import numpy as np
    except ImportError:
        raise ValueError('Blink planning needs NumPy in the plugin runtime') from None
    return np


def closed_lash_line(closed_eye):
    """Fit y = a*x^2 + b*x + c through the darkest opaque pixel of each column of a closed-eye
    drawing. Returns {'coefficients', 'x_range', 'columns_used'} or None when too little is dark."""
    np = _numpy()
    data = np.asarray(closed_eye.convert('RGBA')).astype(np.float32)
    luma = data[:, :, 0] * 0.299 + data[:, :, 1] * 0.587 + data[:, :, 2] * 0.114
    usable = (data[:, :, 3] >= 200) & (luma < 110)
    cols = np.where(data[:, :, 3].max(axis=0) > 32)[0]
    if not len(cols):
        return None
    xs, ys = [], []
    for x in range(cols[0], cols[-1] + 1):
        rows = np.where(usable[:, x])[0]
        if len(rows):
            xs.append(x)
            ys.append(int(rows[np.argmin(luma[rows, x])]))
    if len(xs) < max(5, 0.2 * (cols[-1] - cols[0] + 1)):
        return None
    xs, ys = np.asarray(xs, float), np.asarray(ys, float)
    fit = np.polyfit(xs, ys, 2)
    residual = np.abs(np.polyval(fit, xs) - ys)
    keep = residual <= max(1.5, 2.5 * float(np.median(residual)))
    if keep.sum() >= 0.6 * len(xs) and keep.sum() >= 5 and not keep.all():
        xs, ys = xs[keep], ys[keep]
        fit = np.polyfit(xs, ys, 2)
    return {'coefficients': [float(v) for v in fit], 'x_range': [int(xs.min()), int(xs.max())], 'columns_used': int(len(xs))}


def _smooth(values, np, width=5):
    kernel = np.ones(width) / width
    padded = np.pad(values, width // 2, mode='edge')
    return np.convolve(padded, kernel, mode='valid')


def lid_plan(eye_white, closed_eye=None, keys=KEYS, columns=17):
    """Where the upper lid edge sits at each key of the eye-open parameter.

    eye_white: the eye white on the canvas (its top edge is the open lid, its bottom the lower lid).
    closed_eye: an optional closed-eye drawing on the same canvas; the lid closes onto its lash
    curve. Without it the lid closes onto the lower edge of the eye white.
    Returns {'x', 'upper': {key: [y...]}, 'lower': [y...], 'closed_line', 'source'}.
    """
    np = _numpy()
    alpha = np.asarray(eye_white.convert('RGBA'))[:, :, 3] > 30
    cols = np.where(alpha.sum(axis=0) >= 2)[0]
    if len(cols) < 5:
        raise ValueError('The eye white is too small to plan a blink from')
    top = np.array([np.where(alpha[:, x])[0][0] for x in cols], float)
    bottom = np.array([np.where(alpha[:, x])[0][-1] for x in cols], float)
    top, bottom = _smooth(top, np), _smooth(bottom, np)
    line, source = None, 'lower edge of the eye white'
    if closed_eye is not None:
        if closed_eye.size != eye_white.size:
            raise ValueError('The closed-eye drawing must be on the same canvas as the eye white')
        fit = closed_lash_line(closed_eye)
        if fit:
            clamped = np.clip(cols, fit['x_range'][0], fit['x_range'][1])
            line, source = np.polyval(fit['coefficients'], clamped), 'lash curve of the closed-eye drawing'
    if line is None:
        line = bottom.copy()
    line = np.maximum(line, top)  # the closed line can never sit above the open lid
    pick = np.linspace(0, len(cols) - 1, min(columns, len(cols))).round().astype(int)
    upper = {}
    for key in keys:
        if not 0 <= key <= 1:
            raise ValueError('keys lie between 0 (closed) and 1 (open)')
        edge = line + (top - line) * key
        upper['%g' % key] = [round(float(v), 2) for v in edge[pick]]
    lower = np.maximum(bottom, line)
    return {'x': [int(v) for v in cols[pick]], 'upper': upper, 'lower': [round(float(v), 2) for v in lower[pick]],
            'closed_line': [round(float(v), 2) for v in line[pick]], 'source': source,
            'opening_pixels': round(float((line - top).max()), 2)}
