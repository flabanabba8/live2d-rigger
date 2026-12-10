"""Portable Core motion renderer and inspector. Runs on the user's own machine with the user's own Cubism SDK viewer.

The viewer directory (never bundled here: Cubism Core is Live2D's proprietary library) must hold an index.html that
loads core.min.js and viewer.js, plus framework/Shaders/WebGL, and expose window.rig with frame(params, advance, dt),
draw(params, advance, dt), camera([x, y, w, h]), resetPhysics(), core, hash, coreVersion and parameters, and set
window.ready=true. It must read ?model=, ?width= and ?height= from its address.

usage:
  python corebridge.py render MODEL3_JSON OUTPUT_DIR --viewer DIR [--seconds 8] [--fps 30] [--view full|upper|head] [--width 720] [--height 1080] [--motion standard|rest|FILE.motion3.json]
  python corebridge.py inspect MODEL3_JSON --viewer DIR
Needs Playwright for Python and any Chromium it can launch; ffmpeg for render.
"""
import argparse, functools, glob, hashlib, http.server, json, math, os, shutil, subprocess, sys, tempfile, threading
from pathlib import Path

VIEWS = {'full': 1.0, 'upper': 0.62, 'head': 0.36}  # the share of the figure's height, from the top, that each view shows


def _clean_env():
    """No provider keys or other secrets from the host for the ffmpeg calls. Defined before main() runs when the file is started as a script."""
    return {k: v for k, v in os.environ.items() if k in ('PATH', 'HOME', 'LANG', 'LC_ALL', 'TMPDIR')}


def ease(t, a, b):
    u = min(1.0, max(0.0, (t-a)/(b-a)))
    return u*u*(3-2*u)


def standard_pose(t, seconds):
    """Head turns left, right, back to centre with holds (so loose hair follows through), blinks and a small body sway.
    Deterministic and loops cleanly: before/after renders of one model use exactly the same motion."""
    t = t/(seconds/8.0)
    turn = -ease(t, .4, 1.2) + 2*ease(t, 2.6, 3.6) - ease(t, 5.4, 6.4)
    a = t/8*math.tau
    blink = min(1.0, math.exp(-(((t % 4.0 - 2.1)/.07)**2)) + math.exp(-(((t % 8.0 - 6.9)/.07)**2)))
    return dict(ParamAngleX=26*turn, ParamAngleY=4*math.sin(2*a), ParamAngleZ=5*turn, ParamBodyAngleZ=5*math.sin(2*a),
                ParamBodyAngleX=4*turn, ParamBreath=.5-.5*math.cos(t*1.5), ParamEyeLOpen=1-blink, ParamEyeROpen=1-blink,
                ParamEyeBallX=.5*turn)


def motion_pose(motion, t):
    """Parameter values of a motion3.json document at time t (looped when the motion says so). Handles linear, Bezier, stepped and inverse-stepped segments."""
    meta = motion['Meta']; dur = float(meta['Duration'])
    if meta.get('Loop', True) and dur > 0:
        t = t % dur
    out = {}
    for curve in motion['Curves']:
        if curve.get('Target') != 'Parameter':
            continue
        raw = curve['Segments']; start = (raw[0], raw[1]); i = 2; value = raw[1]
        while i < len(raw):
            kind = int(raw[i])
            n = 3 if kind == 1 else 1
            pts = [start] + [(raw[i+1+2*k], raw[i+2+2*k]) for k in range(n)]
            end = pts[-1]
            if t <= end[0] or i + 1 + 2*n >= len(raw):
                span = (end[0]-start[0]) or 1e-9; u = min(1.0, max(0.0, (t-start[0])/span))
                if kind == 0: value = start[1] + (end[1]-start[1])*u
                elif kind == 1:
                    v = [p[1] for p in pts]
                    while len(v) > 1: v = [(1-u)*a+u*b for a, b in zip(v, v[1:])]
                    value = v[0]
                elif kind == 2: value = start[1]
                else: value = end[1]
                break
            start = end; i += 1 + 2*n
        out[curve['Id']] = value
    return out


def measure(frames, fps):
    """Summarize evaluated Core parameters; these values do not prove visible motion."""
    def rng(*ids):
        vals = [f[i] for f in frames for i in ids if i in f]
        return [round(min(vals), 2), round(max(vals), 2)] if vals else None
    def swing(*ids):
        vals = [abs(f[i]) for f in frames for i in ids if i in f]
        return round(max(vals), 2) if vals else None
    eye = [min(f.get('ParamEyeLOpen', 1), f.get('ParamEyeROpen', 1)) for f in frames if 'ParamEyeLOpen' in f or 'ParamEyeROpen' in f]
    blinks = sum(1 for a, b in zip(eye, eye[1:]) if a >= .5 > b) if eye else None
    keep = {'seconds': round(len(frames)/fps, 1), 'head_turn_left_right_degrees': rng('ParamAngleX'), 'head_nod_degrees': rng('ParamAngleY'), 'head_tilt_degrees': rng('ParamAngleZ'),
            'body_sway_degrees': rng('ParamBodyAngleZ', 'ParamBodyAngleX'), 'breathing_0_to_1': rng('ParamBreath'), 'eyes_look_left_right': rng('ParamEyeBallX'), 'eye_close_parameter_crossings': blinks,
            'hair_swing_strength_0_to_1': swing('ParamHairBack', 'ParamHairL1', 'ParamHairL2', 'ParamHairL3', 'ParamHairR1', 'ParamHairR2', 'ParamHairR3', 'ParamHairFront'), 'skirt_swing_0_to_1': swing('ParamSkirt')}
    return {k: v for k, v in keep.items() if v is not None}


def find_chromium():
    for name in ('chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable'):
        if shutil.which(name):
            return shutil.which(name)
    hits = sorted(glob.glob(str(Path.home()/'.cache/ms-playwright/chromium-*/chrome-linux*/chrome')))
    return hits[-1] if hits else None


class Session:
    """Loopback server over viewer + model, headless Chromium, ready viewer page."""
    def __init__(self, model, viewer, width, height):
        self.model, self.viewer = Path(model).resolve(), Path(viewer).resolve()
        for need in ('index.html', 'viewer.js', 'core.min.js'):
            if not (self.viewer/need).is_file():
                raise RuntimeError(f'Viewer directory lacks {need}')
        if not self.model.is_file():
            raise RuntimeError('Model file not found')
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root/'viewer').symlink_to(self.viewer, target_is_directory=True)
        (root/'model').symlink_to(self.model.parent, target_is_directory=True)

        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a, **k):
                pass
        self.srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(root)))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        exe = find_chromium()
        self.browser = self.pw.chromium.launch(**({'executable_path': exe} if exe else {}), args=['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'])
        self.page = self.browser.new_page(viewport={'width': width, 'height': height})
        # A common viewer assumes a Physics sidecar even for a static model. Adapt
        # this known pattern in memory only; do not change or bundle user SDK files.
        if not json.loads(self.model.read_text()).get('FileReferences',{}).get('Physics'):
            source=(self.viewer/'viewer.js').read_text()
            initial='const pb = await (await fetch(new URL(refs.Physics, manifestUrl))).arrayBuffer();\n    let physics = CubismPhysics.create(pb, pb.byteLength);'
            reset='physics = CubismPhysics.create(pb, pb.byteLength);'
            if initial in source and reset in source:
                source=source.replace(initial,'let physics = {evaluate() {}};',1).replace(reset,'physics = {evaluate() {}};')
                self.page.route('**/viewer.js',lambda route:route.fulfill(status=200,content_type='application/javascript',body=source))
        self.page.goto(f'http://127.0.0.1:{self.srv.server_port}/viewer/index.html?model=/model/{self.model.name}&width={width}&height={height}&test=1')
        self.page.wait_for_function('window.ready===true', timeout=120000)
        self.page.add_style_tag(content=f'aside{{display:none!important}}main{{display:block!important}}canvas{{width:{width}px!important;height:{height}px!important;max-height:none!important}}')
        moc = self.model.parent/json.loads(self.model.read_text())['FileReferences']['Moc']
        self.moc_sha256 = hashlib.sha256(moc.read_bytes()).hexdigest()
        if self.page.evaluate('rig.hash') != self.moc_sha256:
            raise RuntimeError('The viewer loaded a different MOC than the one requested')

    def close(self):
        self.browser.close(); self.pw.stop(); self.srv.shutdown(); self.tmp.cleanup()


def inspect(model, viewer):
    s = Session(model, viewer, 540, 810)
    try:
        info = s.page.evaluate('''()=>({coreVersion:rig.coreVersion,parts:Array.from(rig.core.parts.ids),drawables:Array.from(rig.core.drawables.ids),parameters:rig.parameters})''')
        return {'mocSha256': s.moc_sha256, **info}
    finally:
        s.close()


def domains(model, viewer):
    """Evaluate every parameter endpoint and default against the loaded Core model."""
    s=Session(model,viewer,540,810)
    try:
        parameters=s.page.evaluate('rig.parameters')
        baseline=s.page.evaluate('()=>rig.frame({})')
        result=[]
        for param in parameters:
            ident=param['id'];cases=[]
            for value in (param['min'],param['default'],param['max']):
                frames=s.page.evaluate('p=>rig.frame(p)',{ident:value})
                coords=[v for mesh in frames for v in mesh['positions']]
                if not all(math.isfinite(v) for v in coords) or not all(math.isfinite(mesh['opacity']) for mesh in frames):raise RuntimeError('Non-finite Core geometry or opacity: '+ident)
                displacement=max((abs(x-y) for a,b in zip(baseline,frames) for x,y in zip(a['positions'],b['positions'])),default=0)
                cases.append({'value':value,'max_coordinate_displacement':round(displacement,4)})
            result.append({'id':ident,'min':param['min'],'default':param['default'],'max':param['max'],'cases':cases})
        by_id={p['id']:p for p in parameters};combinations=[]
        for x,y in (('ParamAngleX','ParamAngleY'),('ParamEyeBallX','ParamEyeBallY')):
            if x not in by_id or y not in by_id:continue
            for xv in (by_id[x]['min'],by_id[x]['max']):
                for yv in (by_id[y]['min'],by_id[y]['max']):
                    pose={x:xv,y:yv};frames=s.page.evaluate('p=>rig.frame(p)',pose)
                    if not all(math.isfinite(v) for mesh in frames for v in mesh['positions']) or not all(math.isfinite(mesh['opacity']) for mesh in frames):raise RuntimeError('Non-finite Core geometry or opacity in combined pose')
                    combinations.append(pose)
        return {'mocSha256':s.moc_sha256,'parameters':result,'combined_extremes_checked':combinations,'notice':'Core endpoint and available XY diagonal checks only; other combinations, appearance and motion still need review.'}
    finally:s.close()


EYE_INSIDE = ('iris', 'pupil', 'eyewhite', 'sclera', 'eyeball', 'highlight')
MOUTH_INSIDE = ('mouthinside', 'cavity', 'teeth', 'tooth', 'tongue')
_DRAW_HIDDEN = """([pose,hide])=>{rig.frame(pose);const c=rig.core;for(const id of hide){const i=c.drawables.ids.indexOf(id);if(i<0)throw Error('Unknown drawable '+id);c.drawables.vertexPositions[i].fill(1e6);}
const cv=document.querySelector('canvas'),gl=rig.renderer.gl;gl.bindFramebuffer(gl.FRAMEBUFFER,null);gl.viewport(0,0,cv.width,cv.height);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
rig.renderer.setRenderState(null,[0,0,cv.width,cv.height]);rig.renderer.drawModel();return gl.getError()}"""


def _showing(session, pose, watch):
    """Pixels of the watched drawables that are actually visible at this pose: the Core render with
    and without them, compared. Hiding moves their vertices off screen for one draw only."""
    import io
    from PIL import Image, ImageChops
    shots = []
    for hide in ([], watch):
        if session.page.evaluate(_DRAW_HIDDEN, [pose, hide]):
            raise RuntimeError('WebGL error while drawing')
        shots.append(Image.open(io.BytesIO(session.page.locator('canvas').screenshot())).convert('RGBA'))
    delta = ImageChops.difference(shots[0], shots[1]).convert('RGB')
    r, g, b = delta.split()
    strongest = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v > 24 else 0)
    return strongest.histogram()[255]


def showthrough(model, viewer):
    """What should be hidden and is not: eye parts that still show with the eyes closed, and mouth
    interior that shows with the mouth closed. Drawables are picked by name; a group with no match,
    or whose parameter is missing, is reported as not checked."""
    s = Session(model, viewer, 720, 1080)
    try:
        canvas = s.page.evaluate('()=>({w:rig.core.canvasinfo.CanvasWidth,h:rig.core.canvasinfo.CanvasHeight})')
        s.page.evaluate('v=>rig.camera(v)', [0, 0, canvas['w'], canvas['h']])
        ids = s.page.evaluate('()=>Array.from(rig.core.drawables.ids)')
        params = {p['id']: p for p in s.page.evaluate('rig.parameters')}
        flat = lambda name: ''.join(ch for ch in name.lower() if ch.isalnum())
        groups = [('eyes_closed', EYE_INSIDE, ('ParamEyeLOpen', 'ParamEyeROpen'), 'min'),
                  ('mouth_closed', MOUTH_INSIDE, ('ParamMouthOpenY',), 'min')]
        checks, not_checked = [], []
        for label, words, wanted, end in groups:
            watch = [i for i in ids if any(w in flat(i) for w in words)]
            have = [p for p in wanted if p in params]
            if not watch or not have:
                not_checked.append('%s: needs drawables named like %s and parameter %s' % (label, '/'.join(words[:3]), ' or '.join(wanted)))
                continue
            hidden_pose = {p: params[p][end] for p in have}
            shown_pose = {p: params[p]['max'] for p in have}
            when_shown, when_hidden = _showing(s, shown_pose, watch), _showing(s, hidden_pose, watch)
            checks.append({'check': label, 'drawables': watch, 'pose': hidden_pose, 'pixels_when_open': when_shown, 'pixels_showing': when_hidden,
                           'passed': when_shown > 0 and when_hidden <= max(4, 0.01 * when_shown)})
        return {'mocSha256': s.moc_sha256, 'render_size': [720, 1080], 'checks': checks, 'not_checked': not_checked,
                'notice': 'Pixel counts from the Core render at one closed pose each. A pass does not show the blink or mouth looks right in between.'}
    finally:
        s.close()


def fold_measure(rest, posed, triangles):
    """rest, posed: N x 2 vertex arrays; triangles: M x 3 indices. Returns (share of the rest area that
    is turned inside out, count of flipped triangles, largest stretch of any triangle)."""
    import numpy as np
    rest, posed, tri = np.asarray(rest, float).reshape(-1, 2), np.asarray(posed, float).reshape(-1, 2), np.asarray(triangles, int).reshape(-1, 3)
    if not len(tri):
        return 0.0, 0, 1.0
    edges = lambda pts: (pts[tri[:, 1]] - pts[tri[:, 0]], pts[tri[:, 2]] - pts[tri[:, 0]])
    a0, b0 = edges(rest)
    a1, b1 = edges(posed)
    area0 = a0[:, 0] * b0[:, 1] - a0[:, 1] * b0[:, 0]
    area1 = a1[:, 0] * b1[:, 1] - a1[:, 1] * b1[:, 0]
    real = np.abs(area0) > 1e-6
    if not real.any():
        return 0.0, 0, 1.0
    flipped = real & (np.sign(area1) != np.sign(area0)) & (np.abs(area1) > 0.02 * np.abs(area0))
    share = float(np.abs(area1[flipped]).sum() / np.abs(area0[real]).sum())
    jacobian = np.stack([a1, b1], axis=2)[real] @ np.linalg.inv(np.stack([a0, b0], axis=2)[real])
    return share, int(flipped.sum()), float(np.linalg.svd(jacobian, compute_uv=False)[:, 0].max())


def folds(model, viewer):
    """Mesh triangles that turn inside out. A drawable whose triangles flip at a parameter end or an
    angle corner is drawn folded over itself there. Also reports the strongest stretch per pose."""
    s = Session(model, viewer, 540, 810)
    try:
        import numpy as np
        indices = s.page.evaluate('()=>rig.core.drawables.indices.map(a=>Array.from(a))')
        params = s.page.evaluate('rig.parameters')
        by_id = {p['id']: p for p in params}

        base_frames = s.page.evaluate('()=>rig.frame({})')
        poses = [{p['id']: p[end]} for p in params for end in ('min', 'max') if p[end] != p['default']]
        for x, y in (('ParamAngleX', 'ParamAngleY'), ('ParamEyeBallX', 'ParamEyeBallY')):
            if x in by_id and y in by_id:
                poses += [{x: by_id[x][a], y: by_id[y][b]} for a in ('min', 'max') for b in ('min', 'max')]
        findings, worst = [], []
        for pose in poses:
            frames = s.page.evaluate('p=>rig.frame(p)', pose)
            stretch = 1.0
            for mesh, rest, index in zip(frames, base_frames, indices):
                if mesh['opacity'] < 0.02:
                    continue
                share, count, top = fold_measure(rest['positions'], mesh['positions'], index)
                stretch = max(stretch, top)
                if share > 0.01:
                    findings.append({'gate': 'folded_mesh', 'drawable': mesh['id'], 'pose': pose, 'value': round(share, 4), 'triangles': count,
                                     'message': 'Part of this mesh is turned inside out at this pose and is drawn folded over itself.'})
            worst.append({'pose': pose, 'largest_stretch': round(stretch, 3)})
        if findings:  # how much of each folded drawable can be seen at that pose
            canvas = s.page.evaluate('()=>({w:rig.core.canvasinfo.CanvasWidth,h:rig.core.canvasinfo.CanvasHeight})')
            s.page.evaluate('v=>rig.camera(v)', [0, 0, canvas['w'], canvas['h']])
            for finding in findings[:12]:
                finding['visible_pixels'] = _showing(s, finding['pose'], [finding['drawable']])
        worst.sort(key=lambda w: -w['largest_stretch'])
        return {'mocSha256': s.moc_sha256, 'poses_checked': len(poses), 'findings': findings, 'largest_stretch': worst[:5],
                'notice': 'Checked each parameter end and the angle and eye corners only. Stretch is a measure, not a verdict: lids and mouths stretch on purpose.'}
    finally:
        s.close()


POSES = [('neutral', {}), ('blink', {'ParamEyeLOpen': 0, 'ParamEyeROpen': 0}), ('half-blink', {'ParamEyeLOpen': .5, 'ParamEyeROpen': .5}),
         ('mouth-open', {'ParamMouthOpenY': 1}), ('smile', {'ParamMouthForm': 1}), ('frown', {'ParamMouthForm': -1}),
         ('gaze-left', {'ParamEyeBallX': -1}), ('gaze-right', {'ParamEyeBallX': 1}),
         ('turn-left', {'ParamAngleX': -1}), ('turn-right', {'ParamAngleX': 1}), ('look-up', {'ParamAngleY': 1}), ('look-down', {'ParamAngleY': -1}),
         ('up-left', {'ParamAngleX': -1, 'ParamAngleY': 1}), ('down-right', {'ParamAngleX': 1, 'ParamAngleY': -1}),
         ('tilt-left', {'ParamAngleZ': -1}), ('tilt-right', {'ParamAngleZ': 1}), ('body-left', {'ParamBodyAngleX': -1}), ('body-right', {'ParamBodyAngleX': 1})]


def auto_view(frames, width, height, margin=0.04):
    """A camera box [x, y, w, h] that holds every visible drawable in the given frames, shaped like the
    output so nothing is stretched."""
    xs, ys = [], []
    for frame in frames:
        for mesh in frame:
            if mesh['opacity'] > 0.01 and mesh.get('visible', True):
                xs += mesh['positions'][::2]; ys += mesh['positions'][1::2]
    if not xs or not all(math.isfinite(v) for v in xs + ys):
        raise RuntimeError('The model has no visible, finite geometry to frame')
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    w, h = (x1 - x0) * (1 + 2 * margin), (y1 - y0) * (1 + 2 * margin)
    if w / h < width / height: w = h * width / height
    else: h = w * height / width
    return [(x0 + x1) / 2 - w / 2, (y0 + y1) / 2 - h / 2, w, h]


def top_view(frame, width, height, share, margin=0.05):
    """A camera box showing the top `share` of the figure at rest (its head for a small share),
    shaped like the output and centred on the figure, whatever the canvas size."""
    xs, ys = [], []
    for mesh in frame:
        if mesh['opacity'] > 0.01 and mesh.get('visible', True):
            xs += mesh['positions'][::2]; ys += mesh['positions'][1::2]
    if not xs or not all(math.isfinite(v) for v in xs + ys):
        raise RuntimeError('The model has no visible, finite geometry to frame')
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    h = (y1 - y0) * share * (1 + 2 * margin)
    w = h * width / height
    if share >= 1 and w < (x1 - x0) * (1 + 2 * margin):
        w = (x1 - x0) * (1 + 2 * margin); h = w * height / width
    return [(x0 + x1) / 2 - w / 2, y0 - (y1 - y0) * share * margin, w, h]


def head_view(frame, width, height):
    """A camera box around the head, found from the drawable named as the face (whole words 'face',
    else 'head'), with room for hair and chin. Returns None when no drawable is named that way."""
    import re
    words = lambda text: {w.lower() for w in re.findall(r'[A-Z]+(?![a-z])|[A-Za-z][a-z]*', text or '')}
    shown = [m for m in frame if m['opacity'] > 0.01 and m.get('visible', True) and len(m['positions']) >= 6]
    for key in ('face', 'head'):
        named = [m for m in shown if key in words(m['id']) and not words(m['id']) & {'back', 'rear', 'shadow', 'volume', 'hair'}]
        if named:
            break
    else:
        return None
    area = lambda m: (max(m['positions'][::2]) - min(m['positions'][::2])) * (max(m['positions'][1::2]) - min(m['positions'][1::2]))
    face = max(named, key=area)
    x0, x1, y0, y1 = min(face['positions'][::2]), max(face['positions'][::2]), min(face['positions'][1::2]), max(face['positions'][1::2])
    if x1 - x0 <= 0 or y1 - y0 <= 0:
        return None
    h = (y1 - y0) * 1.9; w = h * width / height
    if w < (x1 - x0) * 1.9:
        w = (x1 - x0) * 1.9; h = w * height / width
    return [(x0 + x1) / 2 - w / 2, (y0 + y1) / 2 - h * 0.55, w, h]


def poses(model, output, viewer, baseline=None, width=720, height=1080):
    """Render a fixed set of still poses (those whose parameters the model has, at the ends of their
    real ranges) and hash their pixels and Core geometry. With a baseline folder, list the poses that
    changed and write side-by-side images of them; without one, the output is a new baseline."""
    from PIL import Image
    out = Path(output).resolve()
    if out.exists() and any(out.iterdir()):
        raise RuntimeError('Choose a new or empty output directory')
    out.mkdir(parents=True, exist_ok=True)
    old = json.loads((Path(baseline)/'manifest.json').read_text()) if baseline else None
    s = Session(model, viewer, width, height)
    try:
        ranges = {p['id']: p for p in s.page.evaluate('rig.parameters')}
        cases = []
        for name, pose in POSES:
            if all(k in ranges for k in pose):
                cases.append((name, {k: (ranges[k]['max'] if v > 0 else ranges[k]['min'] if v < 0 else ranges[k]['min']) if abs(v) in (0, 1) else ranges[k]['min'] + (ranges[k]['max'] - ranges[k]['min']) * v for k, v in pose.items()}))
        frames = [s.page.evaluate('p=>rig.frame(p)', pose) for _name, pose in cases]
        view = old['view'] if old else auto_view(frames, width, height)
        s.page.evaluate('v=>rig.camera(v)', view)
        report = {'formatVersion': 1, 'mocSha256': s.moc_sha256, 'view': view, 'size': [width, height], 'poses': {}}
        for (name, pose), frame in zip(cases, frames):
            if s.page.evaluate('p=>rig.draw(p).glError', pose):
                raise RuntimeError('WebGL error while drawing')
            path = out/(name + '.png'); s.page.locator('canvas').screenshot(path=str(path))
            with Image.open(path) as image:
                pixels = hashlib.sha256(image.convert('RGBA').tobytes()).hexdigest()
            geometry = hashlib.sha256(json.dumps([[m['id'], round(m['opacity'], 4), [round(v, 3) for v in m['positions']]] for m in frame]).encode()).hexdigest()
            report['poses'][name] = {'parameters': pose, 'file': path.name, 'pixels': pixels, 'geometry': geometry}
    finally:
        s.close()
    if old:
        changed, missing = [], [n for n in old['poses'] if n not in report['poses']]
        for name, item in report['poses'].items():
            before = old['poses'].get(name)
            if before is None:
                changed.append({'pose': name, 'what': 'new pose (not in the baseline)'}); continue
            what = [k for k in ('geometry', 'pixels') if item[k] != before[k]]
            if not what:
                continue
            with Image.open(Path(baseline)/before['file']) as a, Image.open(out/item['file']) as b:
                a, b = a.convert('RGB'), b.convert('RGB')
                from PIL import ImageChops
                delta = ImageChops.difference(a, b).convert('L').point(lambda v: 255 if v > 24 else 0)
                sheet = Image.new('RGB', (a.width * 3, a.height), (38, 52, 58))
                sheet.paste(a, (0, 0)); sheet.paste(b, (a.width, 0)); sheet.paste(Image.merge('RGB', (delta, delta.point(lambda v: v // 4), delta.point(lambda v: v // 4))), (a.width * 2, 0))
                sheet.save(out/(name + '-compare.png'))
                changed.append({'pose': name, 'what': ' and '.join(what), 'changed_pixels': delta.histogram()[255], 'compare': name + '-compare.png'})
        report.update(status='changed' if changed or missing else 'same', changed=changed, missing_poses=missing, baseline_moc=old['mocSha256'])
    else:
        report['status'] = 'recorded'
    (out/'manifest.json').write_text(json.dumps(report, indent=2))
    return report


def render(model, output, viewer, seconds=8.0, fps=30, view='full', width=720, height=1080, motion='standard', box=None):
    out = Path(output).resolve()
    if out.exists() and any(out.iterdir()):
        raise RuntimeError('Choose a new or empty output directory')
    if not shutil.which('ffmpeg'):
        raise RuntimeError('ffmpeg is required')
    frames = out/'frames'; frames.mkdir(parents=True, exist_ok=True)
    if motion == 'standard': pose_at = lambda t: standard_pose(t, seconds)
    elif motion == 'rest': pose_at = lambda t: {}
    else:
        doc = json.loads(Path(motion).read_text()); pose_at = lambda t: motion_pose(doc, t)
    s = Session(model, viewer, width, height)
    try:
        if box:
            bounds=[box[0],box[1],box[2],box[2]*height/width];basis='the box you gave (height set from the output shape)'
        elif view=='full':
            canvas=s.page.evaluate('()=>({width:rig.core.canvasinfo.CanvasWidth,height:rig.core.canvasinfo.CanvasHeight})')
            w,h=canvas['width'],canvas['height'];bounds=[-.03*w,-.03*h,1.06*w,1.06*h];basis='the whole canvas'
        else:
            rest=s.page.evaluate('()=>rig.frame({})');bounds=(head_view(rest,width,height) if view=='head' else None);basis='the drawable named as the face' if bounds else 'the top %d%% of the figure'%round(VIEWS[view]*100)
            bounds=bounds or top_view(rest,width,height,VIEWS[view])
        s.page.evaluate('v=>rig.camera(v)', bounds)
        s.page.evaluate('rig.resetPhysics()')
        known=set(s.page.evaluate('()=>rig.parameters.map(p=>p.id)'))
        hair = []; allvals = []
        for i in range(int(seconds*fps)):
            pose=pose_at(i/fps)
            if motion=='standard':pose={k:v for k,v in pose.items() if k in known}
            elif set(pose)-known:raise RuntimeError('Motion references unknown model parameters: '+', '.join(sorted(set(pose)-known)))
            r = s.page.evaluate('([p,dt])=>rig.draw(p,true,dt)', [pose, 1/fps])
            if r['glError']:
                raise RuntimeError('WebGL error while drawing')
            allvals.append(r['values'])
            hair.append({k: v for k, v in r['values'].items() if k.startswith('ParamHair')})
            s.page.locator('canvas').screenshot(path=str(frames/f'{i:04}.png'))
        info = dict(motion=Path(motion).name if motion not in ('standard', 'rest') else motion, coreVersion=s.page.evaluate('rig.coreVersion'), mocSha256=s.moc_sha256, frames=len(hair), fps=fps, view=view, view_basis=basis,
                    hair_parameter_range={k: [round(min(h[k] for h in hair), 3), round(max(h[k] for h in hair), 3)] for k in (hair[0] if hair else {})})
        info['measured'] = measure(allvals, fps)
        info['measurement_notice'] = 'Evaluated parameter values, not proof of visible movement. Eye-close crossings can occur without a visible blink; inspect the frames.'
    finally:
        s.close()
    subprocess.run(['ffmpeg', '-v', 'error', '-framerate', str(fps), '-i', str(frames/'%04d.png'), '-vf', 'pad=ceil(iw/2)*2:ceil(ih/2)*2:color=0x26343a,format=yuv420p',
                    '-c:v', 'libx264', '-crf', '18', str(out/'motion.mp4')], check=True, env=_clean_env())
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(out/'motion.mp4'), '-vf', f'fps={6/seconds:.5f},scale=360:-2,tile=6x1', '-frames:v', '1', str(out/'contact-sheet.png')], check=False, env=_clean_env())
    (out/'report.json').write_text(json.dumps(info, indent=2))
    shutil.rmtree(frames)
    return info


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('mode', choices=['render', 'inspect', 'domains', 'showthrough', 'folds', 'poses']); ap.add_argument('--baseline'); ap.add_argument('model'); ap.add_argument('output', nargs='?')
    ap.add_argument('--viewer', required=True); ap.add_argument('--seconds', type=float, default=8); ap.add_argument('--fps', type=int, default=30)
    ap.add_argument('--motion', default='standard', help='standard, rest, or a motion3.json file'); ap.add_argument('--view', choices=list(VIEWS), default='full'); ap.add_argument('--box', help='x,y,width in canvas units: an explicit camera box'); ap.add_argument('--width', type=int, default=720); ap.add_argument('--height', type=int, default=1080)
    a = ap.parse_args()
    if a.mode == 'inspect':
        print(json.dumps(inspect(a.model, a.viewer)))
    elif a.mode == 'domains':
        print(json.dumps(domains(a.model, a.viewer)))
    elif a.mode == 'poses':
        if not a.output:
            ap.error('poses needs an output directory')
        print(json.dumps(poses(a.model, a.output, a.viewer, a.baseline)))
    elif a.mode in ('showthrough', 'folds'):
        print(json.dumps({'showthrough': showthrough, 'folds': folds}[a.mode](a.model, a.viewer)))
    else:
        if not a.output:
            ap.error('render needs an output directory')
        print(json.dumps(render(a.model, a.output, a.viewer, a.seconds, a.fps, a.view, a.width, a.height, a.motion, [float(v) for v in a.box.split(',')] if a.box else None)))


if __name__ == '__main__':
    main()

