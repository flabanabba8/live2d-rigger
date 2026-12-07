"""Per-character descriptions (character.json) and the files they name.

character.json lives in the character's model root. Fields:
  name            short id used on the command line
  kotlinSources   rig authoring sources, relative to the root
  mainClass       JVM main class; it is passed the model root as its only argument
  javaHeap        -Xmx for the rig run (default 4g)
  inputs          extra input files (relative); configParts adds model-config.json parts[].file
  outputs         files the build must produce (relative); hashed into the build record
  compare         globs compared by a shadow build (defaults to outputs)
  postBuild       commands run in the root after the rig, e.g. [["python", "tools/write_sidecars.py"]]
  shadowCopy      globs copied into a shadow build (default: everything not excluded)
  shadowExclude   names/globs never copied into a shadow build (outputs and evidence)
  nondeterministic globs whose bytes change on every export (shadow reports them as 'varies')
  fingerprint     globs whose content defines what a Core render shows
  model3          runtime model3.json (relative), used by render/inspect/domains
  accepted        where the accepted bytes live: {"root": dir, "base": dir the hashes are relative to}
  record          where the build record is written (default verification/build-record.json)
"""
from __future__ import annotations
import json
from dataclasses import dataclass, field
from pathlib import Path
from . import PROJECT

INDEX = PROJECT / 'characters'


@dataclass
class Character:
    name: str
    root: Path
    kotlin_sources: list[str]
    main_class: str
    outputs: list[str]
    java_heap: str = '4g'
    inputs: list[str] = field(default_factory=list)
    config_parts: bool = False
    compare: list[str] = field(default_factory=list)
    post_build: list[list[str]] = field(default_factory=list)
    shadow_exclude: list[str] = field(default_factory=list)
    fingerprint: list[str] = field(default_factory=list)
    record: str = 'verification/build-record.json'
    nondeterministic: list[str] = field(default_factory=lambda: ['*.cmo3'])
    model3: str = ''
    accepted: dict = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> 'Character':
        d = json.loads(path.read_text())
        return cls(name=d['name'], root=path.parent.resolve(), kotlin_sources=d['kotlinSources'],
                   main_class=d['mainClass'], outputs=d['outputs'], java_heap=d.get('javaHeap', '4g'),
                   inputs=d.get('inputs', []), config_parts=d.get('configParts', False),
                   compare=d.get('compare', d['outputs']), post_build=d.get('postBuild', []),
                   shadow_exclude=d.get('shadowExclude', []), fingerprint=d.get('fingerprint', []),
                   record=d.get('record', 'verification/build-record.json'),
                   nondeterministic=d.get('nondeterministic', ['*.cmo3']),
                   model3=d.get('model3', ''), accepted=d.get('accepted', {}))

    def input_files(self) -> list[Path]:
        files = [self.root / s for s in self.kotlin_sources] + [self.root / s for s in self.inputs]
        if self.config_parts:
            cfg = json.loads((self.root / 'model-config.json').read_text())
            files.append(self.root / 'model-config.json')
            files += [self.root / p['file'] for p in cfg.get('parts', []) if 'file' in p]
        return files

    def glob(self, patterns, root: Path | None = None) -> list[Path]:
        root = root or self.root
        out = []
        for pat in patterns:
            out += [p for p in root.glob(pat) if p.is_file()]
        return sorted(set(out))


def all_characters() -> dict[str, Character]:
    found = {}
    for path in sorted(INDEX.glob('**/character.json')):
        if any(part in ('verification', 'experiments') or part.startswith('archive-') for part in path.parts):
            continue
        c = Character.load(path)
        found[c.name] = c
    return found


def get(name: str) -> Character:
    chars = all_characters()
    if name not in chars:
        raise SystemExit(f'Unknown character {name!r}; known: {", ".join(chars)}')
    return chars[name]
