import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'toolbox.py'


def load_toolbox():
    spec = importlib.util.spec_from_file_location('toolbox', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ToolboxTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(SCRIPT.is_file(), 'toolbox.py is missing')
        self.toolbox = load_toolbox()

    def test_literal_arguments_and_exit_code_survive(self):
        arguments = ['中文 空格', 'https://example.com/?a=1&b=2', '%TEMP%', 'x > y', '"quoted"']
        provider = {'command': [sys.executable, '-c',
                    'import json,sys; print(json.dumps(sys.argv[1:],ensure_ascii=False)); sys.exit(7)'],
                    'env': {}}
        result = self.toolbox.execute(provider, arguments, capture=True)
        self.assertEqual(result.returncode, 7)
        self.assertEqual(json.loads(result.stdout), arguments)

    def test_shell_entrypoints_are_rejected(self):
        with self.assertRaises(ValueError):
            self.toolbox.execute({'command': ['cmd.exe', '/c', 'echo'], 'env': {}}, ['hello'])

    def test_missing_provider_is_reported_missing(self):
        result = self.toolbox.inspect_provider({'command': ['Z:/not-installed/tool.exe']})
        self.assertEqual(result['installation'], 'missing')
        self.assertIsNone(result['resolved_executable'])

    def test_present_provider_is_reported_installed(self):
        result = self.toolbox.inspect_provider({'command': [sys.executable], 'version': '1'})
        self.assertEqual(result['installation'], 'installed')
        self.assertEqual(result['version'], '1')

    def test_missing_node_entrypoint_is_reported_even_when_node_exists(self):
        with tempfile.TemporaryDirectory() as directory:
            node = Path(directory) / 'node.exe'
            node.touch()
            entry = Path(directory) / 'removed' / 'cli.js'
            result = self.toolbox.inspect_provider({'command': [str(node), str(entry)]})
            self.assertEqual(result['installation'], 'missing')
            self.assertEqual(result['missing_entrypoint'], str(entry))

    def test_eval_url_builds_a_fetch_in_page_context(self):
        request = self.toolbox.build_eval_request('webcli', url='https://example.com/api')
        self.assertEqual(request['command'][:2], ['browser', 'eval'])
        self.assertIn('credentials', request['command'][2])
        self.assertIn('https://example.com/api', request['command'][2])

    def test_eval_request_requires_code_or_url(self):
        with self.assertRaises(ValueError):
            self.toolbox.build_eval_request('webcli')

    def test_dont_write_bytecode_is_set(self):
        self.assertTrue(self.toolbox.sys.dont_write_bytecode)

    def test_upstream_update_preserves_local_edits(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / 'SKILL.md'
            target.write_text('local change', encoding='utf-8')
            result = self.toolbox.sync_file(target, b'new upstream', b'old upstream', root / 'candidates')
            self.assertEqual(result, 'merge_required')
            self.assertEqual(target.read_text(encoding='utf-8'), 'local change')
            self.assertTrue((root / 'candidates' / 'SKILL.md').is_file())

    def test_unmodified_file_can_update(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / 'SKILL.md'
            target.write_bytes(b'old upstream')
            result = self.toolbox.sync_file(target, b'new upstream', b'old upstream', root / 'candidates')
            self.assertEqual(result, 'updated')
            self.assertEqual(target.read_bytes(), b'new upstream')

    def test_local_only_file_is_never_replaced(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / 'custom.md'
            target.write_bytes(b'local only')
            result = self.toolbox.sync_file(target, b'upstream has this name', None, root / 'candidates')
            self.assertEqual(result, 'merge_required')
            self.assertEqual(target.read_bytes(), b'local only')

    def test_config_round_trip_through_explicit_path(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'runtime.json'
            path.write_text(json.dumps({'providers': {'x': {'command': ['a']}}}), encoding='utf-8')
            config = self.toolbox.load_config(path)
            self.assertIn('x', config['providers'])

    def test_missing_config_raises_with_hint(self):
        with patch.object(self.toolbox, 'LEGACY_CONFIG', Path(tempfile.gettempdir()) / 'definitely-absent-legacy.json'):
            with self.assertRaises(FileNotFoundError):
                self.toolbox.load_config(Path(tempfile.gettempdir()) / 'definitely-absent-runtime.json')

    def test_legacy_config_location_is_used_as_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            legacy = Path(directory) / 'runtime.json'
            legacy.write_text(json.dumps({'providers': {}}), encoding='utf-8')
            with patch.object(self.toolbox, 'LEGACY_CONFIG', legacy):
                with patch.object(self.toolbox, 'default_config_path', return_value=Path(directory) / 'absent-primary.json'):
                    config = self.toolbox.load_config()
            self.assertEqual(config, {'providers': {}})

    def test_owned_browser_config_requires_all_keys(self):
        self.assertFalse(self.toolbox.owned_browser_config({'runtime_root': 'x'}))
        self.assertTrue(self.toolbox.owned_browser_config({
            'runtime_root': 'x', 'chromium_executable': 'y', 'bsk_extension': 'z'}))

    def test_bsk_managed_startup_skips_without_bsk_home(self):
        config = {'providers': {'browser-skill': {'command': [sys.executable], 'env': {}}}}
        self.assertIsNone(self.toolbox.ensure_bsk_daemon(config))

    def test_existing_bsk_daemon_is_reused_without_spawning(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {'providers': {'browser-skill': {'command': [sys.executable], 'env': {'BSK_HOME': directory}}}}
            response = subprocess.CompletedProcess([], 0, '{"pid": 123, "sessions": []}', '')
            with patch.object(self.toolbox, 'execute', return_value=response), patch.object(self.toolbox.subprocess, 'Popen') as spawn:
                self.toolbox.ensure_bsk_daemon(config)
                spawn.assert_not_called()

    def test_unresponsive_live_bsk_daemon_is_not_restarted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'daemon.json').write_text('{"pid": 123}', encoding='utf-8')
            config = {'providers': {'browser-skill': {'command': [sys.executable], 'env': {'BSK_HOME': directory}}}}
            response = subprocess.CompletedProcess([], 1, '', 'connection unavailable')
            with patch.object(self.toolbox, 'execute', return_value=response), patch.object(self.toolbox, 'process_alive', return_value=True), patch.object(self.toolbox.subprocess, 'Popen') as spawn:
                with self.assertRaises(RuntimeError):
                    self.toolbox.ensure_bsk_daemon(config)
                spawn.assert_not_called()

    def test_bsk_absence_message_starts_one_managed_daemon(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {'providers': {'browser-skill': {'command': [sys.executable], 'env': {'BSK_HOME': directory}}}}
            absent = subprocess.CompletedProcess([], 2, '{"message":"automatic daemon startup is disabled (BSK_AUTO_START=0)","exit_code":2}', '')
            ready = subprocess.CompletedProcess([], 0, '{"pid":123,"sessions":[]}', '')
            with patch.object(self.toolbox, 'execute', side_effect=[absent, ready]), patch.object(self.toolbox.subprocess, 'Popen') as spawn:
                spawn.return_value.pid = 123
                self.toolbox.ensure_bsk_daemon(config)
                spawn.assert_called_once()
                self.assertEqual(spawn.call_args.args[0][-3:], ['daemon', 'start', '--foreground'])

    def test_compare_versions_orders_numeric_parts(self):
        self.assertGreater(self.toolbox.compare_versions('0.3.3', '0.3.0'), 0)
        self.assertLess(self.toolbox.compare_versions('0.1.9', '0.1.21'), 0)
        self.assertEqual(self.toolbox.compare_versions('1.1.3', '1.1.3.0'), 0)

    def test_detect_version_ignores_an_upgrade_notice(self):
        output = 'Update available for @playwright/cli: 0.1.21 -> 0.1.22\n\n0.1.21\n'
        with patch.object(self.toolbox, 'execute',
                          return_value=subprocess.CompletedProcess([], 0, output, '')):
            self.assertEqual(self.toolbox.detect_version({'command': [sys.executable]}), '0.1.21')

    def test_detect_version_reads_a_prefixed_version(self):
        with patch.object(self.toolbox, 'execute',
                          return_value=subprocess.CompletedProcess([], 0, 'bsk 0.3.3\n', '')):
            self.assertEqual(self.toolbox.detect_version({'command': [sys.executable]}), '0.3.3')

    def test_pip_version_comes_from_dist_info_not_the_cli_banner(self):
        with tempfile.TemporaryDirectory() as directory:
            venv = Path(directory)
            python = venv / ('Scripts' if os.name == 'nt' else 'bin') / (
                'python.exe' if os.name == 'nt' else 'python')
            python.parent.mkdir(parents=True)
            python.write_bytes(b'')
            site = venv / 'Lib' / 'site-packages'
            info = site / 'browser_use-0.13.10.dist-info'
            info.mkdir(parents=True)
            (info / 'METADATA').write_text('Name: browser-use\nVersion: 0.13.10\n',
                                           encoding='utf-8')
            target = {'kind': 'pip', 'package': 'browser-use', 'python': str(python)}
            self.assertEqual(self.toolbox.pip_installed_version(target), '0.13.10')

    def test_update_target_detects_bsk_self_update(self):
        target = self.toolbox.update_target('browser-skill', {'command': ['C:/tools/bsk/bsk.exe']})
        self.assertEqual(target['kind'], 'bsk')

    def test_update_target_reads_scoped_npm_package_and_prefix(self):
        provider = {'command': ['C:/node/node.exe',
                    'D:/tools/node/node_modules/@playwright/cli/playwright-cli.js']}
        target = self.toolbox.update_target('playwright-cli', provider)
        self.assertEqual(target['kind'], 'npm')
        self.assertEqual(target['package'], '@playwright/cli')
        self.assertEqual(target['prefix'], 'D:/tools/node')

    def test_update_target_finds_the_virtualenv_python(self):
        with tempfile.TemporaryDirectory() as directory:
            scripts = Path(directory) / ('Scripts' if os.name == 'nt' else 'bin')
            scripts.mkdir()
            python = scripts / ('python.exe' if os.name == 'nt' else 'python')
            python.write_bytes(b'')
            console = scripts / ('browser-use.exe' if os.name == 'nt' else 'browser-use')
            provider = {'command': [str(console)]}
            target = self.toolbox.update_target('browser-use', provider)
        self.assertEqual(target['kind'], 'pip')
        self.assertEqual(target['package'], 'browser-use')
        self.assertEqual(Path(target['python']).name, python.name)

    def test_update_target_is_none_without_a_package_manager(self):
        self.assertIsNone(self.toolbox.update_target('custom', {'command': ['/opt/custom/tool']}))

    def test_extension_status_reports_a_pending_release(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'manifest.json').write_text(
                json.dumps({'name': 'BrowserSkill', 'version': '0.3.0'}), encoding='utf-8')
            status = self.toolbox.extension_status({'bsk_extension': str(root)}, '0.3.3')
        self.assertEqual(status['action'], 'update_available')
        self.assertIn('ext-v0.3.3', status['download'])

    def test_extension_status_is_quiet_when_current(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'manifest.json').write_text(
                json.dumps({'name': 'BrowserSkill', 'version': '0.3.3'}), encoding='utf-8')
            status = self.toolbox.extension_status({'bsk_extension': str(root)}, '0.3.3')
        self.assertEqual(status['action'], 'up_to_date')
        self.assertNotIn('download', status)

    def test_extension_status_explains_an_unconfigured_directory(self):
        self.assertEqual(self.toolbox.extension_status({}, '0.3.3')['action'], 'not_configured')

    def test_archive_extraction_rejects_parent_escape(self):
        with tempfile.TemporaryDirectory() as directory:
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, 'w') as archive:
                archive.writestr('../escape.txt', 'x')
            with self.assertRaises(RuntimeError):
                self.toolbox.extract_archive(buffer.getvalue(), Path(directory) / 'target')
            self.assertFalse((Path(directory) / 'escape.txt').exists())

    def test_install_extension_swaps_and_keeps_a_backup(self):
        class Response:
            def __init__(self, payload):
                self.payload = payload

            def read(self):
                return self.payload

            def __enter__(self):
                return self

            def __exit__(self, *exception):
                return False

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            extension = root / 'extension'
            extension.mkdir()
            (extension / 'manifest.json').write_text(
                json.dumps({'name': 'BrowserSkill', 'version': '0.3.0'}), encoding='utf-8')
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, 'w') as archive:
                archive.writestr('manifest.json',
                                 json.dumps({'name': 'BrowserSkill', 'version': '0.3.3'}))
            with patch.object(self.toolbox.urllib.request, 'urlopen',
                              return_value=Response(buffer.getvalue())):
                result = self.toolbox.install_extension({'bsk_extension': str(extension)}, '0.3.3')
            self.assertEqual(result['installed'], '0.3.3')
            self.assertTrue(Path(result['backup']).is_dir())
            manifest = json.loads((extension / 'manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(manifest['version'], '0.3.3')

    def test_check_mode_reports_without_writing_the_config(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'runtime.json'
            original = {'providers': {'browser-skill': {
                'command': ['bsk.exe'], 'version': '0.3.0', 'env': {}}}}
            path.write_text(json.dumps(original), encoding='utf-8')
            with patch.object(self.toolbox, 'latest_version', return_value='0.3.3'):
                report = self.toolbox.update_providers(
                    json.loads(path.read_text(encoding='utf-8')), path, check=True)
            self.assertEqual(report[0]['action'], 'update_available')
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')), original)

    def test_apply_refreshes_the_recorded_version(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'runtime.json'
            config = {'providers': {'playwright-cli': {
                'command': [sys.executable, directory + '/node_modules/@playwright/cli/cli.js'],
                'version': '0.1.21', 'env': {}}}}
            path.write_text(json.dumps(config), encoding='utf-8')
            with patch.object(self.toolbox, 'latest_version', return_value='0.1.22'), \
                    patch.object(self.toolbox, 'upgrade_target', return_value={'exit_code': 0}), \
                    patch.object(self.toolbox, 'detect_version', return_value='0.1.22'):
                report = self.toolbox.update_providers(
                    json.loads(path.read_text(encoding='utf-8')), path, check=False)
            self.assertEqual(report[0]['action'], 'updated')
            saved = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(saved['providers']['playwright-cli']['version'], '0.1.22')

    def test_failed_upgrade_is_reported_as_failed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'runtime.json'
            config = {'providers': {'playwright-cli': {
                'command': [sys.executable, directory + '/node_modules/@playwright/cli/cli.js'],
                'version': '0.1.21', 'env': {}}}}
            path.write_text(json.dumps(config), encoding='utf-8')
            with patch.object(self.toolbox, 'latest_version', return_value='0.1.22'), \
                    patch.object(self.toolbox, 'upgrade_target',
                                 return_value={'exit_code': 1, 'output': 'npm ERR! boom'}), \
                    patch.object(self.toolbox, 'detect_version', return_value='0.1.21'):
                report = self.toolbox.update_providers(
                    json.loads(path.read_text(encoding='utf-8')), path, check=False)
            self.assertEqual(report[0]['action'], 'failed')
            self.assertEqual(report[0]['exit_code'], 1)
            self.assertIn('npm ERR!', report[0]['detail'])


if __name__ == '__main__':
    unittest.main()
