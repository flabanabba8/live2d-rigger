#!/usr/bin/env python3
"""Local MCP (stdio) and CLI adapter for Claude Code, Codex, Pi, Gemini CLI, OpenCode and other MCP clients.

The tool list comes from the plugin's own register() run against a stand-in context, so every harness
sees exactly the tools and schemas Hermes sees. No LLM client and no Hermes install are needed.

Owner settings (never tool arguments): LIVE2D_JAVA, LIVE2D_UMAMO_CLASSPATH_FILE, LIVE2D_RENDER_PYTHON,
LIVE2D_VIEWER_DIR, LIVE2D_AUTHORING_COMMAND, LIVE2D_MOTION_COMMAND, or --settings FILE with the same keys
in lower case without the prefix (java, viewer_dir, ...). Data lives in LIVE2D_DATA_DIR or --data-dir.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import sys
import types

ROOT = Path(__file__).resolve().parent
SERVER_NAME = 'live2d-rigger'


def load_package(data_dir: Path):
    # Hermes provides plugins.plugin_storage; outside Hermes give the plugin its data folder here.
    if 'plugins.plugin_storage' not in sys.modules:
        storage = types.ModuleType('plugins.plugin_storage')
        storage.plugin_data_dir = lambda name: data_dir
        sys.modules.setdefault('plugins', types.ModuleType('plugins'))
        sys.modules['plugins.plugin_storage'] = storage
    spec = importlib.util.spec_from_file_location('live2d_rigger_runtime', ROOT / '__init__.py',
                                                  submodule_search_locations=[str(ROOT)])
    package = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = package
    spec.loader.exec_module(package)
    return package


class Context:
    """Stand-in for the Hermes plugin context: collects tools and serves owner settings."""

    def __init__(self, settings: dict):
        self.settings, self.tools, self.skills = settings, {}, {}

    def get_config(self, key):
        return self.settings.get(key)

    def register_tool(self, name, toolset, schema, handler):
        self.tools[name] = (schema, handler)

    def register_skill(self, name, path, description=''):
        self.skills[name] = {'path': str(path), 'description': description}


def owner_settings(settings_file: Path | None, keys) -> dict:
    settings = json.loads(settings_file.read_text()) if settings_file else {}
    if not isinstance(settings, dict):
        raise SystemExit('Settings must be a JSON object')
    for key in keys:
        value = os.environ.get('LIVE2D_' + key.upper())
        if value:
            settings[key] = value
    return {k: v for k, v in settings.items() if k in keys}


def build(data_dir: Path, settings_file: Path | None):
    data_dir.mkdir(parents=True, exist_ok=True)
    package = load_package(data_dir)
    ctx = Context(owner_settings(settings_file, package.SETTING_KEYS))
    package.register(ctx)
    tools = [{'name': name, 'description': schema['description'], 'inputSchema': schema['parameters']}
             for name, (schema, _h) in ctx.tools.items()]
    return ctx, tools


def call(ctx, name, arguments):
    if name not in ctx.tools:
        return {'error': f'Unknown tool {name}'}
    if not isinstance(arguments, dict):
        return {'error': 'arguments must be an object'}
    return json.loads(ctx.tools[name][1](arguments))


def instructions(ctx) -> str:
    skill = ctx.skills.get('live2d-rigger')
    text = Path(skill['path']).read_text() if skill else ''
    if text.startswith('---'):
        text = text.split('---', 2)[2]
    return ('Live2D rigging tools. Use your current harness model for all reasoning; this server runs no LLM. '
            'Follow the live2d-rigger skill below.\n\n' + text.strip())[:12000]


def serve(ctx, tools):
    def send(value):
        sys.stdout.write(json.dumps(value, ensure_ascii=True) + '\n')
        sys.stdout.flush()
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            send({'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Parse error'}})
            continue
        identifier, method, params = message.get('id'), message.get('method'), message.get('params') or {}
        if identifier is None:
            continue  # notifications (initialized, cancelled) need no reply
        try:
            if method == 'initialize':
                version = params.get('protocolVersion')
                if version not in ('2024-11-05', '2025-03-26', '2025-06-18', '2025-11-25'):
                    version = '2025-03-26'
                result = {'protocolVersion': version, 'capabilities': {'tools': {}},
                          'serverInfo': {'name': SERVER_NAME, 'version': plugin_version()},
                          'instructions': instructions(ctx)}
            elif method == 'ping':
                result = {}
            elif method == 'tools/list':
                result = {'tools': tools}
            elif method == 'tools/call':
                value = call(ctx, params.get('name'), params.get('arguments', {}))
                result = {'content': [{'type': 'text', 'text': json.dumps(value)}],
                          'isError': isinstance(value, dict) and 'error' in value}
            else:
                send({'jsonrpc': '2.0', 'id': identifier, 'error': {'code': -32601, 'message': f'Unknown method {method}'}})
                continue
            send({'jsonrpc': '2.0', 'id': identifier, 'result': result})
        except Exception as exc:  # report, keep serving
            send({'jsonrpc': '2.0', 'id': identifier, 'error': {'code': -32603, 'message': str(exc)}})


def plugin_version() -> str:
    for line in (ROOT / 'plugin.yaml').read_text().splitlines():
        if line.startswith('version:'):
            return line.split(':', 1)[1].strip().strip('"')
    return '0'


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--data-dir', type=Path, default=Path(os.environ.get(
        'LIVE2D_DATA_DIR', str(Path.home() / '.local/share/live2d-rigger'))))
    parser.add_argument('--settings', type=Path, help='JSON file of owner settings (paths only; no secrets)')
    parser.add_argument('--list-tools', action='store_true')
    parser.add_argument('--call', metavar='TOOL')
    parser.add_argument('--arguments-file', type=Path)
    args = parser.parse_args()
    ctx, tools = build(args.data_dir, args.settings)
    if args.list_tools:
        print(json.dumps({'tools': tools}))
    elif args.call:
        arguments = json.loads(args.arguments_file.read_text()) if args.arguments_file else json.load(sys.stdin)
        print(json.dumps(call(ctx, args.call, arguments)))
    else:
        serve(ctx, tools)


if __name__ == '__main__':
    main()
