"""One build command for every character: compile the Kotlin rig, run it, run post-build
steps, and write a build record of input and output hashes.

`shadow` builds a scratch copy instead and compares its outputs with the live files, so a
toolchain or tooling change can be proven byte-identical without touching accepted models.
"""
from __future__ import annotations
import fnmatch
import json
import shutil
import sys
import time
from pathlib import Path
from . import STATE, toolchain
from .characters import Character
from .hashing import hash_map, sha256_file

SCRATCH = STATE / 'scratch'


def _commands(c: Character, root: Path):
    for cmd in c.post_build:
        yield [sys.executable if part == 'python' else part for part in cmd]


def build(c: Character, root: Path | None = None, log_path: Path | None = None) -> dict:
    """Build c (or a copy of it at root). Returns the build record."""
    import subprocess
    root = (root or c.root).resolve()
    tc = toolchain.require()
    rel = lambda files: [root / Path(f).relative_to(c.root) for f in files]
    inputs_before = hash_map(root, rel(c.input_files()))
    (root / 'verification').mkdir(exist_ok=True)  # rigs write their samples here
    classes = SCRATCH / 'classes' / c.name
    shutil.rmtree(classes, ignore_errors=True)
    log_path = log_path or SCRATCH / 'logs' / f'{c.name}-build.log'
    log_path.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    with open(log_path, 'w') as log:
        toolchain.compile_kotlin(tc, [root / s for s in c.kotlin_sources], classes, log)
        toolchain.run_main(tc, classes, c.main_class, [str(root)], c.java_heap, log)
        for cmd in _commands(c, root):
            subprocess.run(cmd, cwd=root, check=True, stdout=log, stderr=log)
    shutil.rmtree(classes, ignore_errors=True)
    if hash_map(root, rel(c.input_files())) != inputs_before:
        raise SystemExit('Authoring inputs changed during the build')
    missing = [o for o in c.outputs if not (root / o).is_file()]
    if missing:
        raise SystemExit(f'Build did not produce: {missing} (log: {log_path})')
    return {'character': c.name, 'seconds': round(time.time() - t0, 1),
            'toolchain': {'java': tc.java, 'umamoCommit': toolchain.umamo_head(Path(tc.umamo)),
                          'compiler': [Path(p).name for p in tc.compiler]},
            'inputs': inputs_before, 'outputs': hash_map(root, [root / o for o in c.outputs]), 'log': str(log_path)}


def write_record(c: Character, record: dict) -> Path:
    path = c.root / c.record
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2) + '\n')
    return path


def _ignored(rel: str, patterns) -> bool:
    parts = rel.split('/')
    return any(fnmatch.fnmatch(rel, p) or any(fnmatch.fnmatch(x, p) for x in parts) for p in patterns)


def shadow(c: Character, keep: bool = False) -> dict:
    """Build a scratch copy and compare every `compare` file with the live model."""
    dest = SCRATCH / 'shadow' / c.name
    shutil.rmtree(dest, ignore_errors=True)
    exclude = set(c.shadow_exclude) | set(c.outputs)
    for src in c.root.rglob('*'):
        rel = src.relative_to(c.root).as_posix()
        if src.is_file() and not _ignored(rel, exclude):
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest / rel)
    try:
        record = build(c, dest, SCRATCH / 'logs' / f'{c.name}-shadow.log')
        rows = []
        live_files = {p.relative_to(c.root).as_posix() for p in c.glob(c.compare)}
        new_files = {p.relative_to(dest).as_posix() for p in c.glob(c.compare, dest)}
        for rel in sorted(live_files | new_files):
            a, b = c.root / rel, dest / rel
            rows.append({'file': rel, 'live': sha256_file(a) if a.is_file() else None,
                         'shadow': sha256_file(b) if b.is_file() else None})
        for r in rows:
            if r['live'] == r['shadow']:
                r['status'] = 'same'
            elif r['shadow'] is None:
                r['status'] = 'extra'      # in the live model but not written by the build (hand-made or leftover)
            elif any(fnmatch.fnmatch(r['file'], p) for p in c.nondeterministic):
                r['status'] = 'varies'     # format embeds fresh ids/timestamps on every export
            else:
                r['status'] = 'DIFF'
        return {'character': c.name, 'identical': not any(r['status'] == 'DIFF' for r in rows), 'files': rows,
                'seconds': record['seconds'], 'toolchain': record['toolchain'], 'log': record['log']}
    finally:
        if not keep:
            shutil.rmtree(dest, ignore_errors=True)
