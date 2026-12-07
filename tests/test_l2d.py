"""l2d toolkit on a throwaway project: discovery, hashing, toolchain settings. No Java, browser or model."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]


def run_l2d(project, *args, env=None):
    e = {**os.environ, 'PYTHONPATH': str(PLUGIN), 'LIVE2D_PROJECT': str(project), 'PYTHONDONTWRITEBYTECODE': '1', **(env or {})}
    return subprocess.run([sys.executable, '-m', 'l2d', *args], cwd=project, env=e, capture_output=True, text=True)


class Toolkit(unittest.TestCase):
    def make_project(self, tmp):
        root = Path(tmp) / 'demo'
        (root / 'rig').mkdir(parents=True)
        (root / 'DemoRig.kt').write_text('fun main() {}\n')
        (root / 'rig/Demo.model3.json').write_text('{}')
        (root / 'character.json').write_text(json.dumps({
            'name': 'demo', 'kotlinSources': ['DemoRig.kt'], 'mainClass': 'DemoRigKt',
            'outputs': ['rig/Demo.moc3'], 'model3': 'rig/Demo.model3.json'}))
        hidden = Path(tmp) / 'demo/verification/old'
        hidden.mkdir(parents=True)
        (hidden / 'character.json').write_text('{"name": "stale"}')
        return Path(tmp)

    def test_lists_characters_and_skips_verification_copies(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = self.make_project(tmp)
            (project / 'characters').mkdir()
            (project / 'demo').rename(project / 'characters/demo')
            r = run_l2d(project, 'list')
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn('demo', r.stdout)
            self.assertNotIn('stale', r.stdout)

    def test_unknown_character_is_a_clean_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = run_l2d(Path(tmp), 'shadow', 'nobody')
            self.assertNotEqual(r.returncode, 0)
            self.assertNotIn('Traceback', r.stderr)

    def test_environment_overrides_toolchain_and_reports_problems(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = run_l2d(Path(tmp), 'toolchain', env={'LIVE2D_JAVA': '/opt/fake/java'})
            self.assertIn('/opt/fake/java', r.stdout + r.stderr)

    def test_hashing_and_version_order(self):
        sys.path.insert(0, str(PLUGIN))
        from l2d.hashing import combined, hash_map
        from l2d.toolchain import _version_key
        self.assertGreater(_version_key('2.10.0'), _version_key('2.9.9'))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'a').write_text('1'); (root / 'b').write_text('2')
            first = hash_map(root, [root / 'b', root / 'a'])
            self.assertEqual(list(first), ['a', 'b'])
            (root / 'b').write_text('3')
            self.assertNotEqual(combined(first), combined(hash_map(root, [root / 'a', root / 'b'])))


if __name__ == '__main__':
    unittest.main()
