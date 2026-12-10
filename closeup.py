"""Helpers for asking an image model for one part: close-up crops, a picture with parts painted out,
and the wording for a retry.

Small parts (eyes, mouth) come back better when generated from an enlarged crop and mapped back to
the canvas. Back hair comes back solid when the model is shown the picture with the bangs already
removed. Both practices, and the retry wording, were collected in December 2026 from
lobehub-live2d-studio, Live2D-Parts-Splitter and KomaRig (all MIT); the code is written for this
plugin. Nothing here calls a model.
"""
from PIL import Image, ImageFilter

ASPECTS = {'16:9': 16 / 9, '3:4': 3 / 4, '1:1': 1.0, '4:3': 4 / 3}
KEYS = ((0, 255, 0), (255, 0, 255), (0, 0, 255), (0, 255, 255))


def closeup_box(boxes, canvas, aspect='16:9', widen=0.25, heighten=1.2):
    """One crop box [x, y, w, h] around all the given [x, y, w, h] boxes, grown and shaped to the aspect.
    The box may reach outside the canvas; the crop is padded with transparency there."""
    if aspect not in ASPECTS:
        raise ValueError('aspect must be one of %s' % sorted(ASPECTS))
    if not boxes:
        raise ValueError('Give at least one box to frame')
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[0] + b[2] for b in boxes), max(b[1] + b[3] for b in boxes)
    w, h = (x1 - x0) * (1 + widen), (y1 - y0) * (1 + heighten)
    ratio = ASPECTS[aspect]
    if w / h < ratio:
        w = h * ratio
    else:
        h = w / ratio
    limit = 2 * max(canvas)
    w, h = min(w, limit), min(h, limit)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return [round(cx - w / 2), round(cy - h / 2), max(8, round(w)), max(8, round(h))]


def make_closeup(reference, box, scale=2):
    """Crop the box out of the picture and enlarge it. Returns the enlarged crop."""
    x, y, w, h = box
    crop = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    crop.paste(reference.convert('RGBA'), (-x, -y))
    scale = max(1, min(8, float(scale)))
    side = max(w, h) * scale
    if side > 4096:
        scale *= 4096 / side
    return crop.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.LANCZOS)


def to_canvas(result, box, canvas):
    """Put a part generated from a close-up back on the full canvas at the crop's place and size."""
    x, y, w, h = box
    rgba = result.convert('RGBA')
    drift = abs(rgba.width / rgba.height - w / h) / (w / h)
    if drift > 0.03:
        raise ValueError('The generated image has a different shape than the close-up it came from '
                         '(%dx%d against %dx%d): the model reframed it. Generate again keeping the exact framing.' % (*rgba.size, w, h))
    out = Image.new('RGBA', tuple(canvas), (0, 0, 0, 0))
    out.paste(rgba.resize((w, h), Image.Resampling.LANCZOS), (x, y))
    return out


def _key_colour(reference):
    """The candidate key colour least present in the picture."""
    small = reference.convert('RGB').resize((64, 64))
    pixels = list(small.getdata()) if not hasattr(small, 'get_flattened_data') else list(small.get_flattened_data())
    def nearest(key):
        return min(max(abs(p[0] - key[0]), abs(p[1] - key[1]), abs(p[2] - key[2])) for p in pixels)
    return max(KEYS, key=nearest)


def hidden_reference(reference, hide, under=None, grow=4):
    """The approved picture with some parts painted out, to show the model what is behind them.

    hide: images of the parts to remove (bangs, side hair, accessories), canvas-sized.
    under: an optional canvas-sized image (the face base) whose pixels fill the removed area where it
    has any; the rest is filled with a flat key colour that the picture does not use.
    Returns (image, key colour).
    """
    picture = reference.convert('RGBA')
    mask = Image.new('L', picture.size, 0)
    for image in hide:
        if image.size != picture.size:
            raise ValueError('Parts to hide must be on the same canvas as the picture')
        mask = Image.composite(Image.new('L', picture.size, 255), mask, image.convert('RGBA').getchannel('A').point(lambda v: 255 if v > 15 else 0))
    if grow:
        mask = mask.filter(ImageFilter.MaxFilter(2 * grow + 1))
    key = _key_colour(picture)
    out = picture.copy()
    out.paste(Image.new('RGBA', picture.size, key + (255,)), (0, 0), mask)
    if under is not None:
        skin = under.convert('RGBA')
        solid = skin.getchannel('A').point(lambda v: 255 if v > 200 else 0)
        out.paste(skin, (0, 0), Image.composite(solid, Image.new('L', picture.size, 0), mask))
    return out, key


def fit_to_head(part, head_box, wide=1.15, narrow=0.75, off=0.15, target=0.98):
    """Back hair generated behind a head often comes back too wide, too narrow or off centre. If it
    is outside these limits, rescale it to the head width and centre it on the head.
    head_box: [x, y, w, h] of the head (face plus bangs). Returns (image, report)."""
    rgba = part.convert('RGBA')
    box = rgba.getbbox()
    if not box:
        raise ValueError('The part has no visible pixels')
    width, centre = box[2] - box[0], (box[0] + box[2]) / 2
    head_w, head_c = head_box[2], head_box[0] + head_box[2] / 2
    report = {'width_ratio': round(width / head_w, 3), 'centre_offset': round((centre - head_c) / head_w, 3), 'refitted': False}
    if narrow <= width / head_w <= wide and abs(centre - head_c) <= off * head_w:
        return part, report
    scale = target * head_w / width
    crop = rgba.crop(box)
    crop = crop.resize((max(1, round(crop.width * scale)), max(1, round(crop.height * scale))), Image.Resampling.LANCZOS)
    out = Image.new('RGBA', rgba.size, (0, 0, 0, 0))
    top = round(head_box[1] + 0.03 * crop.height)
    out.alpha_composite(crop, (max(0, round(head_c - crop.width / 2)), max(0, top))) if crop.width <= rgba.width and top + crop.height <= rgba.height else out.paste(crop, (round(head_c - crop.width / 2), top), crop)
    return out, {**report, 'refitted': True, 'scale': round(scale, 4)}


def closeup_instruction(key=None):
    return ('This image is an enlarged crop of the approved picture. Keep exactly this framing, size and position: '
            'do not zoom, recentre or crop. Return only the named part' +
            (' on a flat background of RGB %s.' % (list(key),) if key else ' on a transparent background, same pixel size.') +
            ' Say "viewer\'s left" or "viewer\'s right" for sides.')


def retry_instruction(part, reason):
    """Wording for one retry after a part failed a placement or part check. Keep the retry only if it
    passes or scores better than the first attempt; do not loop."""
    return ('CORRECTION for %s: the previous attempt failed a check (%s). Do not zoom in, enlarge the part or move it to the '
            'centre. Keep only the pixels of this exact part at their identical position, scale and framing from the input '
            'image, and leave everything else fully transparent.' % (part, reason))
