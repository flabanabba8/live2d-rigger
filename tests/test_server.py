import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def declared_tools():
    lines = (ROOT / 'plugin.yaml').read_text().split('provides_tools:', 1)[1].splitlines()
    return {l.strip()[2:] for l in lines if l.strip().startswith('- live2d_')}


class ServerTests(unittest.TestCase):
    def test_stdio_protocol_exposes_the_hermes_tools_without_hermes_or_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {k: v for k, v in os.environ.items() if not any(s in k for s in ('API_KEY', 'TOKEN', 'SECRET', 'HERMES'))}
            env['PYTHONDONTWRITEBYTECODE'] = '1'
            p = subprocess.Popen([sys.executable, str(ROOT / 'server.py'), '--data-dir', tmp], cwd=tmp, env=env, text=True,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

            def rpc(identifier, method, params=None):
                p.stdin.write(json.dumps({'jsonrpc': '2.0', 'id': identifier, 'method': method, 'params': params or {}}) + '\n')
                p.stdin.flush()
                reply = json.loads(p.stdout.readline())
                self.assertEqual(reply['id'], identifier)
                return reply

            try:
                init = rpc(1, 'initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'fixture', 'version': '1'}})['result']
                self.assertEqual(init['protocolVersion'], '2025-06-18')
                self.assertIn('live2d_setup', init['instructions'])
                # A notification must not produce a reply; the next reply must belong to the next request.
                p.stdin.write(json.dumps({'jsonrpc': '2.0', 'method': 'notifications/initialized'}) + '\n')
                listed = rpc(2, 'tools/list')['result']['tools']
                self.assertEqual({t['name'] for t in listed}, declared_tools())
                self.assertTrue(all(t['inputSchema']['type'] == 'object' for t in listed))
                missing = rpc(3, 'tools/call', {'name': 'live2d_check_motion', 'arguments': {'cdi_path': tmp + '/none.cdi3.json', 'motion_path': tmp + '/none.motion3.json'}})['result']
                self.assertTrue(missing['isError'])
                self.assertIn('error', json.loads(missing['content'][0]['text']))
                unknown = rpc(4, 'tools/call', {'name': 'live2d_nope', 'arguments': {}})['result']
                self.assertTrue(unknown['isError'])
                self.assertIn('error', rpc(5, 'no/such/method'))
            finally:
                p.stdin.close()
                p.wait(timeout=20)
                err = p.stderr.read()
                p.stdout.close(); p.stderr.close()
                self.assertEqual(p.returncode, 0, err)

    def test_manifests_agree_on_name_and_version(self):
        version = next(l.split(':', 1)[1].strip().strip('"') for l in (ROOT / 'plugin.yaml').read_text().splitlines() if l.startswith('version:'))
        for rel in ('.claude-plugin/plugin.json', '.codex-plugin/plugin.json', 'plugin.json', 'gemini-extension.json', 'package.json'):
            data = json.loads((ROOT / rel).read_text())
            self.assertEqual((data['name'], data['version']), ('live2d-rigger', version), rel)
        for rel in ('.mcp.json', 'codex.mcp.json', 'mcp.json', 'gemini-extension.json'):
            server = json.loads((ROOT / rel).read_text())['mcpServers']['live2d-rigger']
            self.assertTrue(server['args'][0].endswith('/server.py'), rel)


if __name__ == '__main__':
    unittest.main()
