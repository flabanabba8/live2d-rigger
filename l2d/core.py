"""Core-side commands shared by every character: render, inspect, domain checks and acceptance.

Rendering and inspection use the live2d-rigger plugin's corebridge.py (one implementation for the
published plugin and this workspace) with the shared viewer in tools/live2d/viewer.
Uses the plugin's own corebridge.py. Viewer folder (your Cubism SDK web sample with Core):
LIVE2D_VIEWER_DIR, else <project>/tools/live2d/viewer.
"""
from __future__ import annotations
import json
import os
import subprocess
import sys
from pathlib import Path
from . import PROJECT, PLUGIN
from .characters import Character

VIEWER = Path(os.environ.get('LIVE2D_VIEWER_DIR') or PROJECT / 'tools/live2d/viewer')


def plugin_dir() -> Path:
    return PLUGIN


def corebridge(args: list[str]) -> subprocess.CompletedProcess:
    env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}
    return subprocess.run([sys.executable, str(plugin_dir() / 'corebridge.py'), *args], env=env,
                          capture_output=True, text=True)


def model3(c: Character) -> Path:
    if not c.model3:
        raise SystemExit(f'{c.name}: character.json has no model3')
    return c.root / c.model3


def inspect(c: Character) -> dict:
    r = corebridge(['inspect', str(model3(c)), '--viewer', str(VIEWER)])
    if r.returncode:
        raise SystemExit(r.stderr[-2000:])
    return json.loads(r.stdout)


def domains(c: Character) -> dict:
    r = corebridge(['domains', str(model3(c)), '--viewer', str(VIEWER)])
    if r.returncode:
        raise SystemExit('FAIL: ' + r.stderr[-2000:])
    return json.loads(r.stdout)


def render(c: Character, out: Path, extra: list[str]) -> dict:
    r = corebridge(['render', str(model3(c)), str(out), '--viewer', str(VIEWER), *extra])
    if r.returncode:
        raise SystemExit(r.stderr[-2000:])
    return json.loads((out / 'report.json').read_text())


def accepted(c: Character) -> tuple[bool, list[str]]:
    """Check the bytes a human accepted are still in place. Not a new visual approval."""
    from .accepted_files import verify
    record = c.root / 'accepted-baseline.json'
    if not record.is_file():
        return False, ['no accepted-baseline.json: nothing has been accepted for this character']
    baseline = json.loads(record.read_text())
    base = c.root / c.accepted.get('root', '.') / c.accepted.get('base', '.')
    errors = verify(base, baseline.get('filesSha256'))
    return not errors, [f"{baseline.get('model')} {baseline.get('revision', '')}: "
                        f"{len(baseline.get('filesSha256') or {})} files at {base.relative_to(PROJECT)}"] + errors
