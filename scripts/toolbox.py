#!/usr/bin/env python3
"""Cross-platform launcher for the browser + interface automation toolbox.

Four deliberately small jobs:

1. status    - which configured executables exist, and their versions.
2. run       - launch a configured executable with literal arguments and the
               child exit code intact. No shell string building.
3. eval-url  - ask the configured provider to fetch a URL or run JavaScript
               inside a real page context.
4. update    - compare the configured tools with their upstream releases and,
               unless --check is given, install the newer version.

Configuration is read from BROWSER_TOOLBOX_CONFIG or, by default, from
<config dir>/browser-task-router/runtime.json. Generate it with
python scripts/setup.py.

There is no policy layer here on purpose: no approval gate, no verb allowlist,
no forced write protocol. This file only makes sure arguments survive, output
is not silently lost, and the exit code is truthful.
"""

import argparse
import copy
import ctypes
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

sys.dont_write_bytecode = True

CONFIG_ENV = 'BROWSER_TOOLBOX_CONFIG'
CONFIG_RELATIVE = Path('browser-task-router') / 'runtime.json'
LEGACY_CONFIG = Path.home() / '.config' / 'browser-task-router' / 'runtime.json'
SHELL_NAMES = {'cmd', 'cmd.exe', 'powershell', 'powershell.exe', 'pwsh', 'pwsh.exe',
               'bash', 'sh', 'zsh', 'fish', 'wsl', 'wsl.exe'}
SHELL_SUFFIXES = {'.cmd', '.bat', '.ps1'}


def default_config_path():
    override = os.environ.get(CONFIG_ENV)
    if override:
        return Path(override).expanduser()
    if os.name == 'nt':
        base = Path(os.environ.get('APPDATA') or (Path.home() / 'AppData' / 'Roaming'))
    else:
        base = Path(os.environ.get('XDG_CONFIG_HOME') or (Path.home() / '.config'))
    return base / CONFIG_RELATIVE


def load_config(path=None):
    target = config_file(path)
    if not target.is_file():
        raise FileNotFoundError(
            'No toolbox config at ' + str(target)
            + '. Run "python scripts/setup.py" or set ' + CONFIG_ENV + '.'
        )
    return json.loads(target.read_text(encoding='utf-8-sig'))


def config_file(path=None):
    """Resolve the runtime.json actually in use, including the legacy fallback."""
    target = Path(path).expanduser() if path else default_config_path()
    if not target.is_file() and LEGACY_CONFIG.is_file():
        target = LEGACY_CONFIG
    return target


def save_config(path, config):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding='utf-8')


def resolve_command(provider):
    command = provider.get('command')
    if not command:
        raise ValueError('Provider has no command')
    command = [str(item) for item in command]
    name = Path(command[0]).name.lower()
    if name in SHELL_NAMES:
        raise ValueError(
            'A native executable entrypoint is required; shell commands are not supported: '
            + command[0]
        )
    if Path(command[0]).suffix.lower() in SHELL_SUFFIXES:
        raise ValueError(
            'Use the underlying native executable instead of a shell shim: ' + command[0]
        )
    return command


def execute(provider, arguments, capture=False, timeout=None):
    command = resolve_command(provider)
    environment = os.environ.copy()
    environment.pop('NODE_OPTIONS', None)
    environment.update({str(k): str(v) for k, v in (provider.get('env') or {}).items()})
    environment.setdefault('PYTHONUTF8', '1')
    environment.setdefault('PYTHONIOENCODING', 'utf-8')
    options = {'env': environment, 'shell': False}
    if timeout is not None:
        options['timeout'] = timeout
    if os.name == 'nt' and hasattr(subprocess, 'CREATE_NO_WINDOW'):
        options['creationflags'] = subprocess.CREATE_NO_WINDOW
    if capture:
        options.update(capture_output=True, text=True, encoding='utf-8', errors='replace')
    else:
        options.update(stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr)
    return subprocess.run([*command, *arguments], **options)


def locate_executable(executable):
    if not executable:
        return None
    candidate = Path(str(executable)).expanduser()
    if candidate.is_file():
        return str(candidate)
    return shutil.which(str(executable))


def inspect_provider(provider):
    try:
        command = resolve_command(provider)
    except ValueError:
        command = []
    located = locate_executable(command[0]) if command else None
    report = {
        'installation': 'installed' if located else 'missing',
        'resolved_executable': located,
        'version': provider.get('version'),
        'connection': 'not_probed',
    }
    if located and Path(located).stem.lower() == 'node' and len(command) > 1:
        entry = Path(command[1])
        if entry.is_absolute() and entry.suffix.lower() in {'.js', '.cjs', '.mjs'} and not entry.is_file():
            report.update(installation='missing', missing_entrypoint=str(entry))
    return report


PIP_PACKAGES = {
    'browser-use': 'browser-use',
    'browser-act': 'browser-act-cli',
}
BSK_REPO = 'Tencent/BrowserSkill'
MANUAL_UPDATE_HINT = (
    'No package manager is detectable for this provider; update it with its own '
    'installer and re-run scripts/setup.py --force.'
)


def compare_versions(left, right):
    """Compare two dotted versions; missing or unparsable parts count as zero."""
    def numbers(value):
        result = []
        current = ''
        for character in str(value or ''):
            if character.isdigit():
                current += character
            elif current:
                result.append(int(current))
                current = ''
        if current:
            result.append(int(current))
        return result

    first, second = numbers(left), numbers(right)
    width = max(len(first), len(second))
    first.extend([0] * (width - len(first)))
    second.extend([0] * (width - len(second)))
    return (first > second) - (first < second)


def run_capture(command, timeout=60, cwd=None):
    environment = os.environ.copy()
    environment.setdefault('PYTHONUTF8', '1')
    environment.setdefault('PYTHONIOENCODING', 'utf-8')
    options = {'env': environment, 'capture_output': True, 'text': True,
               'encoding': 'utf-8', 'errors': 'replace', 'timeout': timeout,
               'shell': False}
    if cwd and Path(str(cwd)).expanduser().is_dir():
        options['cwd'] = str(cwd)
    if os.name == 'nt' and hasattr(subprocess, 'CREATE_NO_WINDOW'):
        options['creationflags'] = subprocess.CREATE_NO_WINDOW
    return subprocess.run([str(item) for item in command], **options)


def npm_cli_script(node_executable):
    """Find npm-cli.js next to the node executable used by a provider."""
    node = Path(str(node_executable)).expanduser()
    for candidate in (
        node.parent / 'node_modules' / 'npm' / 'bin' / 'npm-cli.js',
        node.parent.parent / 'lib' / 'node_modules' / 'npm' / 'bin' / 'npm-cli.js',
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def venv_python(executable):
    """Return the python of the virtualenv that owns this console script."""
    script = Path(str(executable)).expanduser()
    if script.parent.name == 'Scripts':
        candidate = script.parent / 'python.exe'
    elif script.parent.name == 'bin':
        candidate = script.parent / 'python'
    else:
        return None
    return str(candidate) if candidate.is_file() else None


def update_target(name, provider):
    """Describe how a provider is upgraded: bsk self-update, npm or pip."""
    command = [str(item) for item in provider.get('command') or []]
    if not command:
        return None
    if name == 'browser-skill' or Path(command[0]).name.lower().startswith('bsk'):
        return {'kind': 'bsk', 'package': 'browser-skill'}
    for item in command[1:]:
        normalized = str(item).replace('\\', '/')
        if '/node_modules/' not in normalized:
            continue
        prefix, relative = normalized.split('/node_modules/', 1)
        segments = [segment for segment in relative.split('/') if segment]
        if not segments:
            continue
        package = '/'.join(segments[:2]) if segments[0].startswith('@') else segments[0]
        return {'kind': 'npm', 'package': package, 'prefix': prefix or None, 'node': command[0]}
    python = venv_python(command[0])
    if python and name in PIP_PACKAGES:
        return {'kind': 'pip', 'package': PIP_PACKAGES[name], 'python': python}
    return None


def latest_npm_version(target):
    npm = npm_cli_script(target['node'])
    if not npm:
        return None
    result = run_capture([target['node'], npm, 'view', target['package'], 'version'],
                         timeout=90, cwd=target.get('prefix'))
    if result.returncode != 0:
        return None
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    return lines[-1] if lines else None


def latest_pip_version(target):
    url = 'https://pypi.org/pypi/' + target['package'] + '/json'
    try:
        with urllib.request.urlopen(url, timeout=15) as response:
            version = json.load(response).get('info', {}).get('version')
        if version:
            return version
    except (OSError, ValueError):
        pass
    result = run_capture([target['python'], '-m', 'pip', 'index', 'versions', target['package']],
                         timeout=120)
    for line in result.stdout.splitlines():
        if line.strip().lower().startswith('available versions:'):
            versions = line.split(':', 1)[1].strip()
            return versions.split(',')[0].strip() or None
    return None


def latest_version(target, provider):
    """Ask the upstream channel for the newest version it publishes."""
    if target['kind'] == 'bsk':
        result = execute(provider, ['update', '--check', '--json'], capture=True, timeout=90)
        output = (result.stdout or '') + (result.stderr or '')
        try:
            return json.loads(result.stdout.strip() or '{}').get('latest_version')
        except ValueError:
            pass
        match = re.search(r'"latest_version"\s*:\s*"([^"]+)"', output)
        return match.group(1) if match else None
    if target['kind'] == 'npm':
        return latest_npm_version(target)
    if target['kind'] == 'pip':
        return latest_pip_version(target)
    return None


def detect_version(provider):
    """Ask an installed tool for its own version; None when it cannot answer.

    Some CLIs print an upgrade notice before the version, so a line that is
    nothing but a version wins over the last number anywhere in the output.
    """
    for probe in (['--version'], ['version']):
        try:
            result = execute(provider, probe, capture=True, timeout=45)
        except (OSError, subprocess.SubprocessError):
            return None
        output = (result.stdout or '') + (result.stderr or '')
        for line in reversed(output.splitlines()):
            if re.match(r'^v?\d+\.\d+(?:\.\d+)?$', line.strip(), re.IGNORECASE):
                return line.strip()
        matches = re.findall(r'\d+\.\d+(?:\.\d+)?', output)
        if matches:
            return matches[-1]
    return None


def venv_site_packages(python_path):
    """Locate site-packages for a virtualenv python, on either platform."""
    base = Path(str(python_path)).expanduser().parent.parent
    candidates = [base / 'Lib' / 'site-packages']
    lib = base / 'lib'
    if lib.is_dir():
        candidates.extend(sorted(lib.glob('python*/site-packages')))
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return None


def pip_installed_version(target):
    """Read the installed version from dist-info, not from a CLI banner."""
    root = venv_site_packages(target['python'])
    if root is None:
        return None
    prefix = target['package'].lower().replace('-', '_')
    for info in sorted(root.glob(prefix + '-*.dist-info')):
        metadata = info / 'METADATA'
        if not metadata.is_file():
            continue
        for line in metadata.read_text(encoding='utf-8', errors='replace').splitlines():
            if line.startswith('Version:'):
                return line.split(':', 1)[1].strip()
    return None


def pip_available(target):
    """True when the virtualenv has pip, adding it with ensurepip when missing."""
    if run_capture([target['python'], '-c', 'import pip'], timeout=60).returncode == 0:
        return True
    bootstrap = run_capture([target['python'], '-m', 'ensurepip', '--upgrade',
                             '--default-pip'], timeout=300)
    return bootstrap.returncode == 0


def upgrade_target(target, provider):
    """Install the newest release for one provider.

    Returns the exit code plus a bounded output tail, so a failure can be
    explained instead of just reported as "failed".
    """
    if target['kind'] == 'bsk':
        return {'exit_code': execute(provider, ['update', '--yes', '--json'], timeout=900).returncode}
    if target['kind'] == 'npm':
        npm = npm_cli_script(target['node'])
        if not npm:
            raise RuntimeError('Cannot find npm next to ' + str(target['node']))
        command = [target['node'], npm, 'install', '--prefix', target['prefix'] or '.',
                   target['package'] + '@latest', '--no-audit', '--no-fund',
                   '--loglevel', 'error']
        result = run_capture(command, timeout=1200, cwd=target.get('prefix'))
        return {'exit_code': result.returncode,
                'output': (result.stdout or '') + (result.stderr or '')}
    if target['kind'] == 'pip':
        if not pip_available(target):
            raise RuntimeError('The virtualenv at ' + str(Path(target['python']).parent.parent)
                               + ' has no pip and ensurepip failed; install pip or uv there first')
        result = run_capture([target['python'], '-m', 'pip', 'install', '--upgrade',
                              target['package']], timeout=1800)
        return {'exit_code': result.returncode,
                'output': (result.stdout or '') + (result.stderr or '')}
    raise RuntimeError('No updater for ' + str(target.get('kind')))


def extension_directory(config):
    value = config.get('bsk_extension')
    return Path(value).expanduser() if value else None


def extension_version(config):
    directory = extension_directory(config)
    if directory is None:
        return None
    manifest = directory / 'manifest.json'
    if not manifest.is_file():
        return None
    try:
        return json.loads(manifest.read_text(encoding='utf-8-sig')).get('version')
    except (OSError, ValueError):
        return None


def extension_asset_url(version):
    version = str(version).lstrip('v')
    tag = 'ext-v' + version
    name = 'browser-skill-extension-v' + version + '-chrome.zip'
    return 'https://github.com/' + BSK_REPO + '/releases/download/' + tag + '/' + name


def extension_status(config, cli_version):
    """Compare the unpacked extension with the release that ships beside the CLI."""
    directory = extension_directory(config)
    if directory is None:
        return {'installed': None, 'latest': cli_version, 'action': 'not_configured',
                'hint': 'Set bsk_extension in runtime.json to manage the unpacked extension.'}
    installed = extension_version(config)
    if installed is None:
        return {'installed': None, 'latest': cli_version, 'action': 'not_found',
                'hint': 'No readable manifest.json in ' + str(directory)}
    if not cli_version:
        return {'installed': installed, 'latest': None, 'action': 'unknown'}
    action = 'update_available' if compare_versions(cli_version, installed) > 0 else 'up_to_date'
    status = {'installed': installed, 'latest': cli_version, 'action': action,
              'note': 'The extension ships with the bsk release; reload it in the browser '
                      'before the next session.'}
    if action == 'update_available':
        status['download'] = extension_asset_url(cli_version)
    return status


def extract_archive(payload, destination):
    """Extract a release zip, refusing absolute or parent-escaping members."""
    root = Path(destination).resolve()
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        for member in archive.infolist():
            target = (root / member.filename).resolve()
            if target != root and root not in target.parents:
                raise RuntimeError('Refusing unsafe path in extension archive: ' + member.filename)
        archive.extractall(root)
    return root


def install_extension(config, version, timeout=180):
    """Download one extension release and swap it in, keeping the previous copy."""
    directory = extension_directory(config)
    if directory is None:
        raise RuntimeError('This config has no bsk_extension to update')
    with urllib.request.urlopen(extension_asset_url(version), timeout=timeout) as response:
        payload = response.read()
    if not payload.startswith(b'PK'):
        raise RuntimeError('Extension download did not return a zip archive')
    staging = Path(tempfile.mkdtemp(prefix='bsk-extension-'))
    try:
        root = extract_archive(payload, staging)
        if not (root / 'manifest.json').is_file():
            children = [child for child in root.iterdir() if child.is_dir()]
            if len(children) == 1 and (children[0] / 'manifest.json').is_file():
                root = children[0]
            else:
                raise RuntimeError('Extension archive layout is not recognised')
        manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8-sig'))
        if manifest.get('name') != 'BrowserSkill':
            raise RuntimeError('Downloaded archive is not the BrowserSkill extension')
        staged = directory.with_name(directory.name + '.incoming')
        try:
            if staged.exists():
                shutil.rmtree(staged)
            shutil.copytree(root, staged)
            backup = None
            if directory.exists():
                backup = directory.with_name(
                    directory.name + '.backup-' + time.strftime('%Y%m%d-%H%M%S'))
                directory.rename(backup)
            staged.rename(directory)
        except OSError:
            shutil.rmtree(staged, ignore_errors=True)
            raise
        return {'installed': manifest.get('version'),
                'backup': str(backup) if backup else None}
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def update_providers(config, config_path=None, only=None, check=True):
    """Report or install upstream updates for every configured provider."""
    providers = config.get('providers', {})
    if only:
        unknown = [name for name in only if name not in providers]
        if unknown:
            raise KeyError('Unknown provider: ' + ', '.join(unknown))
        names = [name for name in providers if name in only]
    else:
        names = list(providers)
    reports = []
    changed = False
    for name in names:
        provider = providers[name]
        target = update_target(name, provider)
        installed = provider.get('version')
        if target and target['kind'] == 'pip':
            installed = pip_installed_version(target) or installed
        report = {'provider': name,
                  'installation': inspect_provider(provider)['installation'],
                  'installed': installed}
        if target is None:
            report.update({'kind': 'manual', 'action': 'manual', 'hint': MANUAL_UPDATE_HINT})
            reports.append(report)
            continue
        report['kind'] = target['kind']
        report['package'] = target['package']
        latest = latest_version(target, provider)
        report['latest'] = latest
        if latest is None:
            report['action'] = 'unknown'
        elif compare_versions(latest, report['installed']) > 0:
            report['action'] = 'update_available'
        else:
            report['action'] = 'up_to_date'
        if name == 'browser-skill':
            report['extension'] = extension_status(config, latest)
        if report['action'] == 'update_available' and not check:
            try:
                outcome = upgrade_target(target, provider)
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                report.update({'action': 'failed', 'error': str(error)})
            else:
                code = outcome.get('exit_code', 1)
                if target['kind'] == 'pip':
                    detected = pip_installed_version(target) or detect_version(provider) or latest
                else:
                    detected = detect_version(provider) or latest
                report['installed_after'] = detected
                if code == 0 or compare_versions(detected, latest) >= 0:
                    report['action'] = 'updated'
                    if provider.get('version') != detected:
                        provider['version'] = detected
                        changed = True
                else:
                    report.update({'action': 'failed', 'exit_code': code})
                    detail = (outcome.get('output') or '').strip()
                    if detail:
                        report['detail'] = detail[-800:]
        extension = report.get('extension')
        if not check and extension and extension.get('action') == 'update_available':
            try:
                extension.update(install_extension(config, extension['latest']))
            except (OSError, RuntimeError, ValueError, zipfile.BadZipFile) as error:
                extension.update({'action': 'failed', 'error': str(error)})
            else:
                extension['action'] = 'updated'
        reports.append(report)
    if changed:
        save_config(config_file(config_path), config)
    return reports


def owned_browser_config(config):
    """True when the config describes an owned, extension-loaded Chromium."""
    return all(key in config for key in ('runtime_root', 'chromium_executable', 'bsk_extension'))


def process_alive(process_id):
    if os.name != 'nt':
        try:
            os.kill(process_id, 0)
            return True
        except ProcessLookupError:
            return False
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(0x1000, False, process_id)
    if not handle:
        return ctypes.get_last_error() == 5
    try:
        exit_code = ctypes.c_ulong()
        if not kernel.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
            raise RuntimeError('Cannot verify owned browser process')
        return exit_code.value == 259
    finally:
        kernel.CloseHandle(handle)


def ensure_bsk_daemon(config):
    """Start the BrowserSkill daemon exactly once, or reuse the live one.

    Returns daemon status on success, or None when this install has no
    BSK_HOME to manage and the caller should simply pass through.
    """
    provider = copy.deepcopy(config['providers']['browser-skill'])
    env = provider.setdefault('env', {})
    if 'BSK_HOME' not in env:
        return None
    env['BSK_AUTO_START'] = '0'
    result = execute(provider, ['status', '--json'], capture=True, timeout=8)
    if result.returncode == 0:
        return json.loads(result.stdout)
    daemon_home = Path(env['BSK_HOME']).resolve()
    info = daemon_home / 'daemon.json'
    if info.exists():
        metadata = json.loads(info.read_text(encoding='utf-8'))
        if process_alive(metadata['pid']):
            raise RuntimeError('BrowserSkill daemon is alive but its status failed; no automatic restart')
    elif 'automatic daemon startup is disabled' not in result.stdout + result.stderr:
        raise RuntimeError('BrowserSkill status did not prove daemon absence; inspect the error before starting')
    daemon_home.mkdir(parents=True, exist_ok=True)
    lock = daemon_home / 'toolbox-start.lock'
    try:
        with lock.open('x', encoding='utf-8') as stream:
            stream.write(str(os.getpid()))
    except FileExistsError:
        raise RuntimeError('BrowserSkill startup already pending; do not start another daemon')
    try:
        environment = os.environ.copy()
        environment.update(env)
        options = {'env': environment, 'stdin': subprocess.DEVNULL,
                   'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL}
        if os.name == 'nt' and hasattr(subprocess, 'CREATE_NO_WINDOW'):
            options['creationflags'] = subprocess.CREATE_NO_WINDOW
        process = subprocess.Popen([*provider['command'], 'daemon', 'start', '--foreground'], **options)
        (daemon_home / 'toolbox-process.json').write_text(json.dumps({'pid': process.pid}), encoding='utf-8')
        for attempt in range(15):
            result = execute(provider, ['status', '--json'], capture=True, timeout=8)
            if result.returncode == 0:
                return json.loads(result.stdout)
            if process.poll() is not None:
                raise RuntimeError('Owned BrowserSkill daemon exited during startup; inspect bsk logs')
            time.sleep(0.3)
        raise RuntimeError('Owned BrowserSkill daemon is still starting; inspect its PID instead of repeating startup')
    finally:
        lock.unlink(missing_ok=True)


def browser_endpoint(profile):
    active_port = profile / 'DevToolsActivePort'
    if not active_port.is_file():
        return None
    lines = active_port.read_text(encoding='utf-8').splitlines()
    if len(lines) < 2 or not lines[0].isdigit() or not lines[1].startswith('/devtools/browser/'):
        return None
    endpoint = 'http://127.0.0.1:' + lines[0]
    try:
        with urllib.request.urlopen(endpoint + '/json/version', timeout=2) as response:
            metadata = json.load(response)
        if metadata.get('webSocketDebuggerUrl', '').endswith(lines[1]):
            return endpoint
    except (OSError, ValueError):
        return None
    return None


def ensure_browser(config):
    """Start or reuse one owned headless Chromium and return its CDP endpoint."""
    if not owned_browser_config(config):
        raise ValueError('browser-endpoint requires runtime_root, chromium_executable and bsk_extension in the config')
    root = Path(config['runtime_root']).resolve()
    profile = root / 'state' / 'chromium-profile'
    profile.mkdir(parents=True, exist_ok=True)
    endpoint = browser_endpoint(profile)
    if endpoint:
        return endpoint
    receipt_path = root / 'state' / 'browser-process.json'
    if receipt_path.exists():
        receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
        if process_alive(receipt['pid']):
            raise RuntimeError('Owned browser is still running but CDP is unavailable; do not restart or attach a working browser')
    lock = root / 'state' / 'browser-start.lock'
    try:
        with lock.open('x', encoding='utf-8') as stream:
            stream.write(str(os.getpid()))
    except FileExistsError:
        for attempt in range(15):
            endpoint = browser_endpoint(profile)
            if endpoint:
                return endpoint
            time.sleep(0.5)
        raise RuntimeError('Another browser start is pending; inspect its process before retrying')
    try:
        executable = Path(config['chromium_executable'])
        extension = Path(config['bsk_extension'])
        if not executable.is_file() or not (extension / 'manifest.json').is_file():
            raise RuntimeError('Chromium or BrowserSkill extension is missing')
        command = [str(executable), '--headless=new', '--no-first-run', '--no-default-browser-check',
                   '--remote-debugging-port=0', '--remote-debugging-address=127.0.0.1',
                   '--user-data-dir=' + str(profile),
                   '--disable-extensions-except=' + str(extension),
                   '--load-extension=' + str(extension), 'about:blank']
        options = {'stdin': subprocess.DEVNULL, 'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL}
        if os.name == 'nt' and hasattr(subprocess, 'CREATE_NO_WINDOW'):
            options['creationflags'] = subprocess.CREATE_NO_WINDOW
        process = subprocess.Popen(command, **options)
        receipt_path.write_text(json.dumps({'pid': process.pid, 'profile': str(profile), 'executable': str(executable)}), encoding='utf-8')
        for attempt in range(30):
            endpoint = browser_endpoint(profile)
            if endpoint:
                return endpoint
            if process.poll() is not None:
                raise RuntimeError('Owned Chromium exited before its CDP endpoint became available')
            time.sleep(0.5)
        raise RuntimeError('Owned Chromium is still starting; inspect it before starting another process')
    finally:
        lock.unlink(missing_ok=True)


def build_eval_request(tool, code=None, url=None):
    """Translate a neutral request into the chosen provider's own invocation."""
    if not code and not url:
        raise ValueError('provide --code or --url')
    script = code
    if url:
        script = (
            'const r = await fetch(' + json.dumps(url) + ', {credentials: "include"});'
            ' const t = await r.text();'
            ' return {status: r.status, url: r.url, body: t};'
        )
    if tool == 'webcli':
        return {'command': ['browser', 'eval', script],
                'note': 'runs in the active WebCLI page context'}
    if tool == 'browser-use':
        return {'command': ['python', '-'],
                'stdin': 'print(evaluate(' + json.dumps(script) + '))',
                'note': 'browser-use evaluates through its Python helper'}
    return {'command': [],
            'stdin': script,
            'note': 'hand the snippet to the provider CLI; see references/' + tool + '.md'}


def sync_file(target, incoming, baseline, candidates):
    """Non-destructive three-way merge helper.

    Updates only when the local file is absent or still matches the baseline.
    Otherwise the incoming bytes are staged as a candidate and nothing changes.
    """
    target = Path(target)
    if target.exists():
        current = target.read_bytes()
        if current == incoming:
            return 'unchanged'
        if baseline is None or current != baseline:
            candidate = Path(candidates) / target.name
            candidate.parent.mkdir(parents=True, exist_ok=True)
            candidate.write_bytes(incoming)
            return 'merge_required'
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + '.incoming')
    temporary.write_bytes(incoming)
    temporary.replace(target)
    return 'updated'


def build_parser():
    parser = argparse.ArgumentParser(
        description='Launch configured browser/interface tools without losing arguments or output.'
    )
    parser.add_argument('--config', help='Path to runtime.json (defaults to the config dir)')
    subparsers = parser.add_subparsers(dest='operation', required=True)

    status_parser = subparsers.add_parser('status', help='Report installed/missing providers')
    status_parser.add_argument('provider', nargs='?', help='Limit the report to one provider')

    run_parser = subparsers.add_parser('run', help='Launch a provider with literal arguments')
    run_parser.add_argument('provider')
    run_parser.add_argument('arguments', nargs=argparse.REMAINDER)

    subparsers.add_parser('browser-endpoint', help='Start or reuse the owned headless Chromium and print its CDP endpoint')

    update_parser = subparsers.add_parser('update', help='Check or install upstream tool updates')
    update_parser.add_argument('--check', action='store_true', help='Only report; change nothing')
    update_parser.add_argument('--only', action='append', nargs='+',
                               help='Restrict to these providers (space separated, repeatable)')

    eval_parser = subparsers.add_parser('eval-url', help='Read a URL or run JavaScript in a page context')
    eval_parser.add_argument('--with', dest='tool', required=True, help='Provider name to use')
    eval_parser.add_argument('--url', help='Fetch this URL from inside the page context')
    eval_parser.add_argument('--code', help='JavaScript to evaluate in the page context')

    merge_parser = subparsers.add_parser('sync-file', help='Non-destructive three-way file sync')
    merge_parser.add_argument('--target', required=True)
    merge_parser.add_argument('--incoming', required=True)
    merge_parser.add_argument('--baseline')
    merge_parser.add_argument('--candidates', required=True)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)

    if args.operation == 'sync-file':
        baseline = Path(args.baseline).read_bytes() if args.baseline else None
        result = sync_file(Path(args.target), Path(args.incoming).read_bytes(), baseline, Path(args.candidates))
        print(json.dumps({'status': result}))
        return 3 if result == 'merge_required' else 0

    config = load_config(args.config)
    providers = config.get('providers', {})

    if args.operation == 'update':
        only = [name for group in (args.only or []) for name in group]
        report = update_providers(config, args.config, only=only or None, check=args.check)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        failed = [item for item in report
                  if item.get('action') == 'failed'
                  or (item.get('extension') or {}).get('action') == 'failed']
        return 1 if failed else 0

    if args.operation == 'status':
        if args.provider:
            if args.provider not in providers:
                raise KeyError('Unknown provider: ' + args.provider)
            report = {args.provider: inspect_provider(providers[args.provider])}
        else:
            report = {name: inspect_provider(provider) for name, provider in providers.items()}
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    if args.operation == 'eval-url':
        request = build_eval_request(args.tool, code=args.code, url=args.url)
        print(json.dumps({'provider': args.tool, **request}, ensure_ascii=False))
        return 0

    if args.operation == 'browser-endpoint':
        print(ensure_browser(config))
        return 0

    if args.provider not in providers:
        raise KeyError('Unknown provider: ' + args.provider)
    arguments = args.arguments[1:] if args.arguments[:1] == ['--'] else args.arguments
    provider = copy.deepcopy(providers[args.provider])
    if args.provider == 'browser-skill' and owned_browser_config(config):
        env = provider.setdefault('env', {})
        if 'BSK_HOME' in env:
            env['BSK_AUTO_START'] = '0'
        if arguments[:2] == ['session', 'start']:
            if 'BSK_HOME' in env:
                ensure_bsk_daemon(config)
            ensure_browser(config)
            if '--no-focus' not in arguments:
                arguments = [*arguments, '--no-focus']
    if args.provider == 'browser-use' and owned_browser_config(config) and not any(
        value in {'--help', '-h', '--version', 'skill', 'telemetry', 'auth'} for value in arguments
    ):
        provider.setdefault('env', {})['BU_CDP_URL'] = ensure_browser(config)
    return execute(provider, arguments).returncode


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, RuntimeError, FileNotFoundError) as error:
        print(json.dumps({'ok': False, 'error': str(error)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
