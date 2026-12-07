"""Check that the files a person accepted still have the recorded SHA-256 (not a visual approval)."""
import hashlib
import re
from pathlib import Path


def verify(root, hashes):
    root = Path(root).resolve()
    errors = []
    if not isinstance(hashes, dict) or not hashes:
        return ['missing or empty accepted file inventory']
    for name, expected in hashes.items():
        path = (root / name).resolve()
        if not path.is_relative_to(root) or Path(name).is_absolute():
            errors.append(f'unsafe inventory path: {name}')
        elif not isinstance(expected, str) or not re.fullmatch(r'[0-9a-f]{64}', expected):
            errors.append(f'invalid SHA-256: {name}')
        elif not path.is_file():
            errors.append(f'missing accepted file: {name}')
        else:
            with path.open('rb') as stream:
                actual = hashlib.file_digest(stream, 'sha256').hexdigest()
            if actual != expected:
                errors.append(f'accepted bytes changed: {name}')
    return errors
