"""Synthetic hash checks only; no model, image, renderer or tracking access."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from l2d.accepted_files import verify  # noqa: E402

class AcceptedTest(unittest.TestCase):
    def test_missing_changed_and_escaping_paths_fail(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/'fixture.moc3';source.write_bytes(b'fixture')
            hashes={'fixture.moc3':hashlib.sha256(source.read_bytes()).hexdigest()}
            self.assertEqual(verify(root,hashes),[])
            source.write_bytes(b'changed');self.assertTrue(verify(root,hashes))
            source.unlink();self.assertTrue(verify(root,hashes))
            self.assertTrue(verify(root,{'../outside':'0'*64}))
            self.assertTrue(verify(root,{}))

    def test_retained_accepted_copy_does_not_require_candidate_approval(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);current=root/'current';accepted=root/'accepted'
            current.mkdir();(accepted/'rig').mkdir(parents=True)
            (accepted/'rig/CoralSquid.moc3').write_bytes(b'accepted runtime')
            (accepted/'CoralSquid.cmo3').write_bytes(b'accepted editable')
            sha=lambda b:hashlib.sha256(b).hexdigest()
            baseline={'mocSha256':sha(b'accepted runtime'),'editableSha256':sha(b'accepted editable'),
                      'filesSha256':{'CoralSquid.moc3':sha(b'accepted runtime')}}
            (current/'accepted-baseline.json').write_text(json.dumps(baseline))
            (current/'candidate-manifest.json').write_text(json.dumps({'mocSha256':'0'*64,'editableSha256':'1'*64}))
            self.assertEqual(verify(accepted / 'rig', baseline['filesSha256']), [])
            (accepted/'rig/CoralSquid.moc3').write_bytes(b'corruption')
            self.assertTrue(verify(accepted / 'rig', baseline['filesSha256']))

if __name__=='__main__':unittest.main()
