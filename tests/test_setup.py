import importlib.util
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'setup.py'


def load_setup():
    spec = importlib.util.spec_from_file_location('setup_module', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(SCRIPT.is_file(), 'setup.py is missing')
        self.setup = load_setup()

    def test_merge_adds_without_touching_others(self):
        existing = {'format_version': 'v1', 'clis': [{'name': 'keep', 'entry_point': ['safe.exe']}], 'custom': True}
        merged, added = self.setup.merge_registry(existing, [{'name': 'new', 'entry_point': ['new.exe']}])
        self.assertEqual(existing['clis'], [{'name': 'keep', 'entry_point': ['safe.exe']}])
        self.assertEqual(merged['clis'][0]['name'], 'keep')
        self.assertTrue(merged['custom'])
        self.assertEqual(added, ['new'])

    def test_existing_entry_with_different_entrypoint_is_preserved(self):
        existing = {'clis': [{'name': 'webcli-local', 'entry_point': ['node', 'other.js']}]}
        merged, added = self.setup.merge_registry(
            existing, [{'name': 'webcli-local', 'entry_point': ['python', 'toolbox.py']}])
        self.assertEqual(merged['clis'][0]['entry_point'], ['node', 'other.js'])
        self.assertEqual(added, [])

    def test_aliases_include_the_toolbox_entry_and_each_provider(self):
        providers = {'webcli': {'kind': 'browser-context', 'guide': 'references/webcli.md'}}
        aliases = self.setup.build_aliases(providers)
        names = [entry['name'] for entry in aliases]
        self.assertIn('browser-toolbox-local', names)
        self.assertIn('webcli-local', names)

    def test_extra_roots_come_from_the_environment(self):
        sentinel = str(Path(tempfile.gettempdir()) / 'btr-sentinel-tools')
        previous = os.environ.get('BROWSER_TOOLBOX_ROOTS')
        os.environ['BROWSER_TOOLBOX_ROOTS'] = sentinel
        try:
            self.assertIn(sentinel, self.setup.default_roots())
        finally:
            if previous is None:
                os.environ.pop('BROWSER_TOOLBOX_ROOTS', None)
            else:
                os.environ['BROWSER_TOOLBOX_ROOTS'] = previous

    def test_setup_writes_a_usable_config(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'runtime.json'
            code = self.setup.main(['--config', str(target), '--no-registry'])
            self.assertEqual(code, 0)
            self.assertTrue(target.is_file())
            config = json.loads(target.read_text(encoding='utf-8'))
            self.assertEqual(config['format_version'], 'browser-task-router/v1')

    def test_setup_refuses_to_overwrite_without_force(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'runtime.json'
            target.write_text('{}', encoding='utf-8')
            with self.assertRaises(FileExistsError):
                self.setup.main(['--config', str(target), '--no-registry'])

    def test_read_only_check_finds_bsk_outside_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            launcher = root / ('bsk.exe' if os.name == 'nt' else 'bsk')
            launcher.touch()
            target, registry = root / 'runtime.json', root / 'registry.json'
            output = io.StringIO()
            toolbox = self.setup.import_toolbox()
            with patch.object(toolbox, 'locate_executable', return_value=None), \
                    patch.object(self.setup, 'run_capture') as probe, redirect_stdout(output):
                self.setup.main(['--check', '--only', 'browser-skill', '--root', str(root),
                                 '--config', str(target), '--registry', str(registry)])
            self.assertEqual(json.loads(output.getvalue())['detected'], ['browser-skill'])
            probe.assert_not_called()
            self.assertFalse(target.exists())
            self.assertFalse(registry.exists())

    def test_version_probe_does_not_become_part_of_the_command(self):
        with tempfile.TemporaryDirectory() as directory:
            launcher = Path(directory) / ('bsk.exe' if os.name == 'nt' else 'bsk')
            launcher.touch()
            toolbox = self.setup.import_toolbox()
            with patch.object(toolbox, 'locate_executable', return_value=None), \
                    patch.object(self.setup, 'run_capture', return_value=(True, 'bsk 0.6.0')) as probe:
                providers = self.setup.build_providers(toolbox, only={'browser-skill'}, roots=[directory])
            command = [str(launcher.resolve())]
            self.assertEqual(providers['browser-skill']['command'], command)
            probe.assert_called_once_with(toolbox, [*command, '--version'])

    def test_npm_entrypoint_is_discovered_from_installed_package(self):
        with tempfile.TemporaryDirectory(prefix='router tools ') as directory:
            root = Path(directory)
            package = root / 'node_modules' / '@playwright' / 'cli'
            package.mkdir(parents=True)
            entry = package / 'cli.js'
            entry.touch()
            (package / 'package.json').write_text(json.dumps({'bin': {'playwright-cli': 'cli.js'}}), encoding='utf-8')
            node = str(root / 'node.exe')
            command = self.setup.npm_command(node, [str(root)], '@playwright/cli', ['playwright-cli'])
            self.assertEqual(command, [node, str(entry.resolve())])

    def test_refresh_repairs_legacy_launcher_and_keeps_user_config(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'runtime.json'
            existing = {
                'browser': {'profile': 'local'},
                'providers': {
                    'browser-skill': {'command': ['bsk', '--version'], 'env': {'BSK_HOME': 'local'}},
                    'custom': {'command': ['local-tool']},
                },
            }
            target.write_text(json.dumps(existing), encoding='utf-8')
            detected = {'browser-skill': {'command': ['bsk'], 'version': '0.6.0'}}
            with patch.object(self.setup, 'build_providers', return_value=detected), redirect_stdout(io.StringIO()):
                self.setup.main(['--force', '--only', 'browser-skill', '--no-registry', '--config', str(target)])
            actual = json.loads(target.read_text(encoding='utf-8'))
            self.assertEqual(actual['browser'], existing['browser'])
            self.assertEqual(actual['providers']['custom'], existing['providers']['custom'])
            self.assertEqual(actual['providers']['browser-skill']['env'], {'BSK_HOME': 'local'})
            self.assertEqual(actual['providers']['browser-skill']['command'], ['bsk'])


if __name__ == '__main__':
    unittest.main()
