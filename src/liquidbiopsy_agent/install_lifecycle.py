"""Installation receipts and conservative, per-user uninstall.

The checkout, input datasets, shared dependencies and unowned model directories are
never removed. A receipt binds generated commands to the exact Python and source.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import uuid
from contextlib import contextmanager

ALIASES = ('liquid-agent', 'liquid-agt', 'liq', 'liquid-web', 'liquid-portal', 'liquid-client', 'liquidbiopsy-agent')
RECEIPT = '.liquid-agent-install.json'
MODEL_OWNER = '.liquid-agent-models-owner.json'
USER_DATA_MARKER = '.liquid-agent-user-data.json'
MODEL_ENTRIES = {MODEL_OWNER, 'runtime', 'runtime-home', 'blobs', 'manifests', 'metadata',
                 'huggingface', 'liquid-ollama.log', 'liquid-local-install-report.json'}
PRIVATE_DIRECTORIES = {'credentials', 'memory', 'skills', 'tasks', 'conversations', 'codex-runtime', 'langgraph'}
PRIVATE_FILES = {'local_models.json', 'llm_config.json', 'task-storage-location.json'}
PRIVATE_ENTRIES = PRIVATE_DIRECTORIES | PRIVATE_FILES
ROOT = Path(__file__).resolve().parents[2]


def run_pip_install(command: list[str], env: dict[str, str]) -> None:
    # Launch away from the checkout so its egg-info cannot shadow an installed distribution.
    child_env = env.copy()
    child_env.pop('PYTHONPATH', None)
    temp_root = Path(tempfile.gettempdir())
    parent = temp_root
    if sys.platform == 'win32':
        # pip resolves aliases and builds wheels several directories deep.
        # A short physical working path also works with the default Windows path policy.
        home = Path.home()
        if home.is_dir() and len(str(home)) < len(str(temp_root)):
            parent = home
    try:
        workspace = tempfile.TemporaryDirectory(prefix='lq-', dir=parent)
    except PermissionError:
        if parent == temp_root:
            raise
        workspace = tempfile.TemporaryDirectory(prefix='lq-', dir=temp_root)
    with workspace as cwd:
        if sys.platform == 'win32':
            child_env.update(TMPDIR=cwd, TEMP=cwd, TMP=cwd)
        subprocess.run(command, env=child_env, cwd=cwd, check=True)


def broadcast_windows_environment_change() -> None:
    """Tell Explorer to refresh the user PATH for newly opened terminals."""
    if os.name != 'nt':
        return
    import ctypes

    send = ctypes.windll.user32.SendMessageTimeoutW
    send.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t,
                     ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_uint,
                     ctypes.POINTER(ctypes.c_size_t))
    send.restype = ctypes.c_void_p
    result = ctypes.c_size_t()
    send(ctypes.c_void_p(0xFFFF), 0x001A, 0, 'Environment', 0x0002, 5000,
         ctypes.byref(result))


def command_directory() -> Path:
    override = os.getenv('LIQUID_AGENT_COMMAND_DIR') or os.getenv('LIQUID_AGENT_GLOBAL_BIN')
    if override:
        return Path(override).expanduser().absolute()
    if os.name == 'nt':
        return Path(os.getenv('LOCALAPPDATA') or Path.home() / 'AppData/Local') / 'liquidbiopsy_agent/bin'
    return Path.home() / '.local/bin'


@contextmanager
def installation_lock(directory: Path):
    """Serialize POSIX updates and uninstall without creating a lock file."""
    if os.name == 'nt':
        yield
        return
    import fcntl
    descriptor = os.open(directory.parent, os.O_RDONLY)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError('Another Liquid Agent installation action is already running.') from exc
        yield
    finally:
        os.close(descriptor)


def _digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _atomic_json(path: Path, value: dict) -> None:
    fd, name = tempfile.mkstemp(prefix='.liquid-install-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(value, stream, indent=2, ensure_ascii=False)
            stream.write('\n')
        os.chmod(name, 0o600)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def _read_json(path: Path) -> dict:
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise ValueError(f'Invalid installation receipt: {path}')
    return value


def assert_command_ownership(directory: Path, python: Path, *, allow_new_commands: bool = False) -> dict:
    """Reject an unrelated installation before overwriting its launchers."""
    receipt = directory / RECEIPT
    if not receipt.exists():
        names = ['liquid-agent-launch.mjs', *(name + ('.cmd' if os.name == 'nt' else '') for name in ALIASES)]
        conflicts = [name for name in names if (directory / name).exists() or (directory / name).is_symlink()]
        if conflicts and not allow_new_commands:
            raise ValueError(f'Existing commands lack an installation receipt in {directory}: {conflicts}. Move them aside before installing.')
        return {}
    if receipt.is_symlink():
        raise ValueError(f'Refusing symbolic-link installation receipt: {receipt}')
    old = _read_json(receipt)
    if old.get('schema_version') != 1 or old.get('repo_root') != str(ROOT) or old.get('python') != str(python):
        raise ValueError(f'{directory} belongs to another LIQUID-Agent checkout or Python. Choose a new command directory.')
    return old


def record_installation(directory: Path, *, python: Path, registered_profiles: list[Path],
                        path_registered: bool, model_dir: Path | None = None,
                        model_dir_created: bool = False, node: str = "") -> Path:
    from liquidbiopsy_agent.user_storage import initialize

    old = assert_command_ownership(directory, python, allow_new_commands=True)
    names = ['liquid-agent-launch.mjs', *(name + ('.cmd' if os.name == 'nt' else '') for name in ALIASES)]
    commands = {name: _digest(directory / name) for name in names}
    private = initialize()
    user_data_dir = os.getenv('LIQUID_AGENT_USER_DATA_DIR', '')
    if user_data_dir:
        selected = Path(user_data_dir).expanduser().resolve()
        if selected != Path(private['configuration']):
            raise ValueError('Selected user data directory does not match application storage.')
        marker = selected / USER_DATA_MARKER
        expected = {'schema_version': 1, 'path': str(selected)}
        if marker.exists() or marker.is_symlink():
            if marker.is_symlink() or _read_json(marker) != expected:
                raise ValueError('User data directory marker does not match this directory.')
        else:
            _atomic_json(marker, expected)
    model_dirs = list(old.get('model_dirs', []))
    if model_dir and model_dir.is_dir():
        model_dir = model_dir.resolve()
        prior = next((item for item in model_dirs if item.get('path') == str(model_dir)), None)
        owned = bool(model_dir_created or (prior and prior.get('owned')))
        if owned:
            marker = model_dir / MODEL_OWNER
            if marker.exists():
                owner = _read_json(marker)
                expected_root = prior.get('owner_repo_root', str(ROOT)) if prior else str(ROOT)
                expected_python = prior.get('owner_python', str(python)) if prior else str(python)
                if owner.get('repo_root') != expected_root or owner.get('python') != expected_python:
                    raise ValueError('Model directory ownership marker belongs to another installation.')
            else:
                owner = {'repo_root': str(ROOT), 'python': str(python)}
                _atomic_json(marker, owner)
        model_dirs = [item for item in model_dirs if item.get('path') != str(model_dir)]
        entry = {'path': str(model_dir), 'owned': owned}
        if owned:
            entry.update(owner_repo_root=owner['repo_root'], owner_python=owner['python'])
        model_dirs.append(entry)
    receipt = {
        'schema_version': 1,
        'installation_id': old.get('installation_id') or uuid.uuid4().hex,
        'repo_root': str(ROOT),
        'python': str(python),
        'command_dir': str(directory),
        'commands': commands,
        'private_paths': {key: private[key] for key in ('configuration', 'memory', 'skills', 'tasks', 'outputs')},
        'path_registered': bool(path_registered or old.get('path_registered')),
        'registered_profiles': sorted(set([*old.get('registered_profiles', []), *(str(p) for p in registered_profiles)])),
        'model_dirs': model_dirs,
        'user_data_dir': user_data_dir,
        'input_data_root': os.getenv('LIQUID_BIOPSY_DATA_ROOT', ''),
        'node': node,
        'app_version': importlib.metadata.version('liquidbiopsy-agent'),
    }
    for key in ('managed_app_root', 'previous_app', 'legacy_install'):
        if key in old:
            receipt[key] = old[key]
    destination = directory / RECEIPT
    _atomic_json(destination, receipt)
    return destination


def current_installation_id() -> str | None:
    """Identify this install without exposing the receipt or private paths."""
    receipt = command_directory() / RECEIPT
    if not receipt.is_file() or receipt.is_symlink():
        return None
    try:
        value = _read_json(receipt)
    except (OSError, ValueError):
        return None
    if value.get('schema_version') != 1 or value.get('repo_root') != str(ROOT):
        return None
    installation_id = value.get('installation_id')
    return installation_id if isinstance(installation_id, str) and installation_id else None


def _safe_private_path(path: Path, *, repo: Path, python: Path, command_dir: Path,
                       input_data_root: Path | None = None) -> None:
    absolute = path.expanduser().absolute()
    if (not absolute.is_absolute() or absolute.is_symlink() or absolute.resolve() != absolute
            or absolute == Path(absolute.anchor) or len(absolute.parts) < 3):
        raise ValueError(f'Unsafe removal path: {absolute}')
    home = Path.home().resolve()
    if absolute == home or absolute in home.parents:
        raise ValueError(f'Refusing to remove the home directory or an ancestor: {absolute}')
    for protected in (repo.resolve(), python.parent.parent.resolve()):
        if absolute == protected or absolute in protected.parents or protected in absolute.parents:
            raise ValueError(f'Refusing to remove a checkout or Python environment path: {absolute}')
    if input_data_root:
        source = input_data_root.expanduser().resolve()
        if absolute == source or absolute in source.parents or source in absolute.parents:
            raise ValueError(f'Refusing to remove an input-data directory or its ancestor/descendant: {absolute}')


def _private_roots(receipt: dict) -> list[Path]:
    if receipt.get('user_data_dir'):
        root = Path(receipt['user_data_dir'])
        if root != Path(receipt['private_paths']['configuration']):
            raise ValueError('User data directory does not match the installation receipt.')
        marker = root / USER_DATA_MARKER
        if marker.is_symlink() or not marker.is_file() or _read_json(marker) != {'schema_version': 1, 'path': str(root)}:
            raise ValueError('User data directory ownership could not be verified.')
        return [root / name for name in sorted(PRIVATE_ENTRIES) if (root / name).exists() or (root / name).is_symlink()]
    paths = [Path(value) for value in receipt['private_paths'].values()]
    return [path for path in paths if not any(path != other and other in path.parents for other in paths)]


def _managed_app_path(receipt: dict, directory: Path) -> Path | None:
    value = receipt.get('managed_app_root')
    if not value:
        return None
    root = Path(value)
    expected = (Path(os.getenv('LOCALAPPDATA') or Path.home() / 'AppData/Local') / 'liquidbiopsy_agent/app'
                if os.name == 'nt' else Path.home() / '.local/share/liquid-agent/app')
    if (not root.is_absolute() or root != expected or root.is_symlink()
            or not root.is_dir() or any(parent.is_symlink() for parent in root.parents)):
        raise ValueError('The managed application directory is unsafe or unavailable.')
    marker = root / '.liquid-agent-app.json'
    if (marker.is_symlink() or not marker.is_file()
            or _read_json(marker) != {'installation_id': receipt['installation_id'],
                                      'command_dir': str(directory)}):
        raise ValueError('The managed application directory ownership marker does not match.')
    data = Path(receipt['user_data_dir'])
    if data == root or data in root.parents or root in data.parents:
        raise ValueError('The application directory overlaps private user data.')
    return root


def _installed_from_expected_root() -> bool:
    # Running scripts/uninstall.py adds the checkout's src directory to
    # sys.path. Its build egg-info can shadow the actual installed dist-info.
    # Inspect only this interpreter's site-packages for uninstall ownership.
    locations = {sysconfig.get_path('purelib'), sysconfig.get_path('platlib')}
    candidates = [dist for dist in importlib.metadata.distributions(path=list(locations))
                  if (dist.metadata.get('Name') or '').lower().replace('_', '-') == 'liquidbiopsy-agent']
    if not candidates:
        return False
    if len(candidates) != 1 or _read_direct_url(candidates[0].read_text('direct_url.json') or '') != ROOT.as_uri():
        raise ValueError('The selected Python has a LIQUID-Agent package from another source; refusing to uninstall it.')
    return True


def _legacy_python_package(receipt: dict) -> Path | None:
    """Find an editable package left in the pre-update interpreter."""
    legacy = receipt.get('legacy_install')
    if not isinstance(legacy, dict) or not receipt.get('managed_app_root'):
        return None
    previous_python = Path(str(legacy.get('python', '')))
    previous_root = Path(str(legacy.get('repo_root', '')))
    if (not previous_python.is_absolute() or not previous_python.is_file()
            or not previous_root.is_absolute()):
        return None
    if previous_python == Path(receipt['python']):
        return None
    probe = '''import importlib.metadata, json, sysconfig
locations = {sysconfig.get_path("purelib"), sysconfig.get_path("platlib")}
matches = [d for d in importlib.metadata.distributions(path=list(locations))
           if (d.metadata.get("Name") or "").lower().replace("_", "-") == "liquidbiopsy-agent"]
print(json.dumps([json.loads(d.read_text("direct_url.json") or "{}").get("url") for d in matches]))
'''
    clean_env = os.environ.copy()
    clean_env.pop('PYTHONPATH', None)
    with tempfile.TemporaryDirectory(prefix='liquid-legacy-package-check-') as clean_cwd:
        result = subprocess.run([str(previous_python), '-c', probe], cwd=clean_cwd,
                                env=clean_env, capture_output=True, text=True, check=True)
    try:
        locations = json.loads(result.stdout.strip())
    except ValueError as exc:
        raise ValueError('Could not verify the previous Python installation.') from exc
    return previous_python if locations == [previous_root.as_uri()] else None


def _read_direct_url(value: str) -> str | None:
    try:
        return json.loads(value).get('url')
    except (TypeError, ValueError):
        return None


def _remove_path_registration(receipt: dict) -> None:
    if not receipt['path_registered']:
        return
    directory = Path(receipt['command_dir'])
    if os.name == 'nt':
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment', 0,
                           winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
            try:
                old, kind = winreg.QueryValueEx(key, 'Path')
            except FileNotFoundError:
                return
            parts = [part for part in old.split(';') if part.casefold() != str(directory).casefold()]
            if len(parts) != len(old.split(';')):
                winreg.SetValueEx(key, 'Path', 0, kind, ';'.join(parts))
                broadcast_windows_environment_change()
    else:
        import shlex
        line = '\n# LIQUID-Agent commands\nexport PATH=' + shlex.quote(str(directory)) + ':"$PATH"\n'
        for name in receipt['registered_profiles']:
            profile = Path(name)
            if profile.is_symlink():
                raise ValueError(f'Refusing to edit symbolic-link shell profile: {profile}')
            if profile.is_file():
                content = profile.read_text()
                if line in content:
                    profile.write_text(content.replace(line, '', 1))


def _remove_vault_key(config: Path) -> None:
    """Remove the native master key only when the user opted to purge private data."""
    if os.getenv('LIQUID_AGENT_VAULT_KEY'):
        return  # An injected secret manager key is outside this installation.
    if platform.system() == 'Darwin':
        from keyring.backends.macOS import Keyring
    elif platform.system() == 'Windows':
        from keyring.backends.Windows import WinVaultKeyring as Keyring
    else:
        from keyring.backends.SecretService import Keyring
    backend = Keyring()
    if platform.system() == 'Windows':
        backend.persist = 'local machine'
    service = 'liquidbiopsy-agent-vault-' + hashlib.sha256(str(config).encode()).hexdigest()[:24]
    if backend.get_password(service, 'local-master-key'):
        backend.delete_password(service, 'local-master-key')


def _defer_windows_cleanup(directory: Path, commands: list[tuple[Path, str]],
                           managed_app: Path | None, installation_id: str) -> None:
    # cmd.exe still reads its batch file after the Python child exits. A base
    # interpreter survives removal of a managed application's virtualenv.
    base_python = Path(sys.base_prefix) / 'python.exe'
    if not base_python.is_file():
        raise ValueError('The base Python needed for Windows uninstall cleanup is unavailable.')
    payload = json.dumps({
        'directory': str(directory),
        'commands': [(str(path), digest) for path, digest in commands],
        'managed_app': str(managed_app) if managed_app else None,
        'installation_id': installation_id,
    })
    cleanup = '''import hashlib, json, shutil, sys, time
from pathlib import Path
item = json.loads(sys.argv[1])
time.sleep(2)
for name, digest in item['commands']:
    path = Path(name)
    for _ in range(50):
        if not path.exists():
            break
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            break
        try:
            path.unlink()
            break
        except PermissionError:
            time.sleep(0.2)
root = Path(item['managed_app']) if item['managed_app'] else None
if root:
    marker = root / '.liquid-agent-app.json'
    expected = {'installation_id': item['installation_id'], 'command_dir': item['directory']}
    if marker.is_file() and not marker.is_symlink() and json.loads(marker.read_text(encoding='utf-8')) == expected:
        for _ in range(50):
            try:
                shutil.rmtree(root)
                break
            except PermissionError:
                time.sleep(0.2)
try:
    Path(item['directory']).rmdir()
except OSError:
    pass
'''
    subprocess.Popen([str(base_python), '-c', cleanup, payload], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=subprocess.CREATE_NO_WINDOW, close_fds=True)


def uninstall(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Remove this LIQUID-Agent installation without deleting input data.')
    parser.add_argument('--commands-dir', help='Directory containing the installation receipt')
    parser.add_argument('--dry-run', action='store_true', help='Show the exact removal plan without changes')
    parser.add_argument('--yes', action='store_true', help='Execute the reviewed removal plan')
    parser.add_argument('--purge-private', action='store_true', help='Also delete saved settings, conversations, memory and personal skills')
    parser.add_argument('--purge-models', action='store_true', help='Also delete model directories created and marked by this installer')
    args = parser.parse_args(argv)
    directory = Path(args.commands_dir).expanduser().absolute() if args.commands_dir else command_directory()
    with installation_lock(directory):
        return _uninstall_locked(args, directory)


def _uninstall_locked(args: argparse.Namespace, directory: Path) -> int:
    receipt_path = directory / RECEIPT
    if not receipt_path.is_file() or receipt_path.is_symlink():
        raise ValueError(f'No installation receipt at {receipt_path}. Reinstall from this checkout before using safe uninstall.')
    receipt = _read_json(receipt_path)
    python = Path(os.path.abspath(sys.executable))
    if (receipt.get('schema_version') != 1 or receipt.get('repo_root') != str(ROOT)
            or receipt.get('python') != str(python) or receipt.get('command_dir') != str(directory)):
        raise ValueError('The installation receipt does not match this checkout, Python or command directory.')
    expected_names = {'liquid-agent-launch.mjs', *(name + ('.cmd' if os.name == 'nt' else '') for name in ALIASES)}
    commands = receipt.get('commands')
    if not isinstance(commands, dict) or set(commands) != expected_names:
        raise ValueError('The installation receipt has unexpected command paths.')
    for name, digest in commands.items():
        path = directory / name
        if not path.is_file() or path.is_symlink() or _digest(path) != digest:
            raise ValueError(f'Installed command changed or disappeared: {path}. Nothing was removed.')
    installed_package = _installed_from_expected_root()
    legacy_python = _legacy_python_package(receipt)
    private_roots = _private_roots(receipt) if args.purge_private else []
    model_items = [item for item in receipt.get('model_dirs', []) if item.get('owned')] if args.purge_models else []
    model_roots = [Path(item['path']) for item in model_items]
    managed_app = _managed_app_path(receipt, directory)
    if args.purge_models and not model_roots:
        raise ValueError('No installer-owned model directory is recorded; existing model files were preserved.')
    for path in [*private_roots, *model_roots]:
        _safe_private_path(path, repo=ROOT, python=python, command_dir=directory,
                           input_data_root=Path(receipt['input_data_root']) if receipt.get('input_data_root') else None)
    for item, path in zip(model_items, model_roots):
        if path == directory or path in directory.parents or directory in path.parents:
            raise ValueError(f'Model directory overlaps installed commands: {path}. Nothing was removed.')
        marker = path / MODEL_OWNER
        expected_owner = {'repo_root': item.get('owner_repo_root', str(ROOT)),
                          'python': item.get('owner_python', str(python))}
        if marker.is_symlink() or not marker.is_file() or _read_json(marker) != expected_owner:
            raise ValueError(f'Model directory ownership could not be verified: {path}. Nothing was removed.')
        unexpected = {entry.name for entry in path.iterdir()} - MODEL_ENTRIES
        if unexpected:
            raise ValueError(f'Model directory contains unrecognized entries {sorted(unexpected)}: {path}. Nothing was removed.')
    plan = {'python_package': str(python) if installed_package else None,
            'legacy_python_package': str(legacy_python) if legacy_python else None,
            'commands': [str(directory / name) for name in sorted(commands)],
            'app_versions_to_remove': str(managed_app) if managed_app else None,
            'private_to_purge': [str(path) for path in private_roots],
            'models_to_purge': [str(path) for path in model_roots],
            'preserved': ['source checkout', 'original datasets', 'shared Python/Node dependencies', 'unowned model directories']}
    print(json.dumps(plan, indent=2, ensure_ascii=False))
    if args.dry_run:
        return 0
    if not args.yes:
        if not sys.stdin.isatty() or input('Type UNINSTALL to execute this plan: ') != 'UNINSTALL':
            raise ValueError('Uninstall cancelled; nothing was removed.')
    if installed_package:
        # pip can mistake the checkout's src/*.egg-info for the installed
        # distribution when launched from the checkout. In that case it exits
        # successfully without removing the editable package.
        pip_env = os.environ.copy()
        pip_env.pop('PYTHONPATH', None)
        with tempfile.TemporaryDirectory(prefix='liquid-uninstall-') as clean_cwd:
            subprocess.run([str(python), '-m', 'pip', 'uninstall', '-y', 'liquidbiopsy-agent'],
                           cwd=clean_cwd, env=pip_env, check=True)
        if _installed_from_expected_root():
            raise ValueError('Python package is still installed; launch commands and private data were preserved.')
    if legacy_python:
        pip_env = os.environ.copy()
        pip_env.pop('PYTHONPATH', None)
        with tempfile.TemporaryDirectory(prefix='liquid-legacy-uninstall-') as clean_cwd:
            subprocess.run([str(legacy_python), '-m', 'pip', 'uninstall', '-y', 'liquidbiopsy-agent'],
                           cwd=clean_cwd, env=pip_env, check=True)
        if _legacy_python_package(receipt):
            raise ValueError('The previous editable package remains installed; launch commands were preserved.')
    deferred_commands = [(directory / name, digest) for name, digest in commands.items()
                         if os.name == 'nt' and name.endswith('.cmd')]
    for name in commands:
        if os.name != 'nt' or not name.endswith('.cmd'):
            (directory / name).unlink()
    _remove_path_registration(receipt)
    if args.purge_private:
        config = Path(receipt['private_paths']['configuration'])
        try:
            _remove_vault_key(config)
        except Exception as exc:
            print(f'Native credential-store cleanup needs manual review: {exc}', file=sys.stderr)
        for path in private_roots:
            if path.is_dir():
                shutil.rmtree(path)
    for path in model_roots:
        if path.is_dir():
            shutil.rmtree(path)
    if args.purge_private and receipt.get('user_data_dir'):
        root = Path(receipt['user_data_dir'])
        if {item.name for item in root.iterdir()} == {USER_DATA_MARKER}:
            (root / USER_DATA_MARKER).unlink()
            root.rmdir()
    receipt_path.unlink(missing_ok=True)  # Windows private storage may include the command directory.
    if managed_app and os.name != 'nt':
        shutil.rmtree(managed_app)
    if os.name == 'nt':
        _defer_windows_cleanup(directory, deferred_commands, managed_app, receipt['installation_id'])
    try:
        directory.rmdir()
    except OSError:
        pass  # This command directory may contain unrelated user files.
    print('LIQUID-Agent installation removed. QA logs and input data were preserved.')
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        return uninstall(argv)
    except (ValueError, OSError, subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        print(f'Uninstall failed safely: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
