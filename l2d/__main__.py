"""Command line, run from your project folder: PYTHONPATH=/path/to/live2d-rigger python -m l2d <command>

  list                         characters that have a character.json
  toolchain [--detect]         show (or detect and save) the offline Kotlin/Umamo toolchain
  build NAME                   build in place and write the build record (overwrites live outputs)
  shadow NAME [--keep]         build a scratch copy and compare its outputs with the live files
  fingerprint NAME             digest of everything a Core render of NAME depends on
  accepted NAME                check the bytes a human accepted are unchanged (not a visual approval)
  inspect NAME                 load NAME in Cubism Core: MOC hash, parts, drawables, parameters
  domains NAME                 evaluate every parameter at min/default/max; fails on non-finite geometry
  render NAME OUT [opts]       motion clip, contact sheet and report (opts go to corebridge: --seconds, --view ...)
"""
from __future__ import annotations
import json
import sys
from . import characters, toolchain
from .hashing import hash_map, combined


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ('-h', '--help'):
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == 'list':
        for name, c in characters.all_characters().items():
            print(f'{name:24} {c.root.relative_to(characters.PROJECT)}')
    elif cmd == 'toolchain':
        tc = toolchain.detect() if '--detect' in rest else toolchain.load()
        if '--detect' in rest:
            toolchain.save(tc)
            print('saved', toolchain.LOCAL.relative_to(characters.PROJECT))
        print('java', tc.java, '\numamo', tc.umamo)
        bad = tc.problems()
        print('OK' if not bad else 'PROBLEMS:\n  ' + '\n  '.join(bad))
        return 1 if bad else 0
    elif cmd == 'build':
        from .build import build, write_record
        c = characters.get(rest[0])
        path = write_record(c, build(c))
        print('built', c.name, '; record', path.relative_to(characters.PROJECT))
    elif cmd == 'shadow':
        from .build import shadow
        result = shadow(characters.get(rest[0]), keep='--keep' in rest)
        from collections import Counter
        for r in result['files']:
            if r['status'] != 'same':
                print(f"{r['status']:6} {r['file']}")
        summary = {k: result[k] for k in ('character', 'identical', 'seconds')}
        summary['counts'] = dict(Counter(r['status'] for r in result['files']))
        print(json.dumps(summary))
        return 0 if result['identical'] else 1
    elif cmd == 'fingerprint':
        c = characters.get(rest[0])
        print(combined(hash_map(c.root, c.glob(c.fingerprint))))
    elif cmd == 'accepted':
        from .core import accepted
        ok, lines = accepted(characters.get(rest[0]))
        print('\n'.join(lines[:1] + ['FAIL: ' + l for l in lines[1:]]))
        print('PASS' if ok else 'FAIL')
        return 0 if ok else 1
    elif cmd == 'inspect':
        from .core import inspect
        d = inspect(characters.get(rest[0]))
        print(json.dumps({'mocSha256': d['mocSha256'], 'coreVersion': d['coreVersion'], 'parts': len(d['parts']),
                          'drawables': len(d['drawables']), 'parameters': len(d['parameters'])}))
    elif cmd == 'domains':
        from .core import domains
        d = domains(characters.get(rest[0]))  # corebridge exits non-zero on any non-finite value
        combos = d.get('combined_extremes_checked')
        print(json.dumps({'mocSha256': d['mocSha256'], 'parametersChecked': len(d['parameters']),
                          'combinationsChecked': len(combos) if isinstance(combos, list) else combos,
                          'result': 'PASS: finite geometry and opacity at every endpoint', 'notice': d['notice']}))
    elif cmd == 'render':
        from pathlib import Path
        from .core import render
        d = render(characters.get(rest[0]), Path(rest[1]), rest[2:])
        print(json.dumps({k: v for k, v in d.items() if not isinstance(v, (list, dict))}))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
