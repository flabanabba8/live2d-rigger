"""SHA-256 helpers shared by build records, fingerprints and acceptance checks."""
from __future__ import annotations
import hashlib
from pathlib import Path


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def hash_map(root: Path, files) -> dict[str, str]:
    """Map root-relative path -> sha256 for every existing file, sorted."""
    root = root.resolve()
    out = {}
    for p in sorted({Path(f).resolve() for f in files}):
        if p.is_file():
            out[str(p.relative_to(root))] = sha256_file(p)
    return out


def combined(entries: dict[str, str]) -> str:
    """One digest over a path->hash map (order independent of input order)."""
    h = hashlib.sha256()
    for name in sorted(entries):
        h.update(f'{name}:{entries[name]}\n'.encode())
    return h.hexdigest()
