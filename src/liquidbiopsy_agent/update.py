"""Explicit, per-user upgrades from stable GitHub releases."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
import urllib.error
import urllib.request
from typing import Any

from . import install_lifecycle as lifecycle

REPOSITORY = 'LCRC-AI/liquid-agent-release'
API = f'https://api.github.com/repos/{REPOSITORY}'
SOURCE = Path(__file__).resolve().parents[2]
MAX_ARCHIVE_BYTES = 150 * 1024 * 1024
MAX_EXTRACTED_BYTES = 600 * 1024 * 1024
VERSION_TAG = re.compile(r'v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)\Z')
COMMIT_SHA = re.compile(r'[0-9a-f]{40}\Z')
APP_MARKER = '.liquid-agent-app.json'
VERSION_MARKER = '.liquid-agent-version.json'


class ReleaseRepositoryUnavailable(ValueError):
    """The configured release repository cannot be read anonymously."""


def _version(value: str) -> tuple[int, int, int]:
    match = VERSION_TAG.fullmatch(value)
    if not match:
        raise ValueError(f'Unsupported stable release version: {value!r}')
    return tuple(int(part) for part in match.groups())


def _json_from_github(path: str) -> dict[str, Any]:
    request = urllib.request.Request(API + path, headers={
        'Accept': 'application/vnd.github+json',
        'User-Agent': 'Liquid-Agent-Updater',
        'X-GitHub-Api-Version': '2022-11-28',
    })
    with urllib.request.urlopen(request, timeout=8) as response:
        data = response.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        raise ValueError('GitHub release metadata is too large.')
    result = json.loads(data)
    if not isinstance(result, dict):
        raise ValueError('Invalid GitHub release metadata.')
    return result


def latest_release() -> dict[str, str] | None:
    try:
        release = _json_from_github('/releases/latest')
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            try:
                _json_from_github('')
            except urllib.error.HTTPError as repository_error:
                if repository_error.code == 404:
                    raise ReleaseRepositoryUnavailable('The GitHub release repository is not publicly accessible.') from exc
                raise
            return None
        raise
    tag = release.get('tag_name')
    if not isinstance(tag, str):
        raise ValueError('GitHub release has no version tag.')
    _version(tag)
    if release.get('draft') or release.get('prerelease'):
        raise ValueError('The latest release is not stable.')
    return {'version': tag.removeprefix('v'), 'tag': tag,
            'url': f'https://github.com/{REPOSITORY}/releases/tag/{tag}'}


def current_version() -> str:
    return importlib.metadata.version('liquidbiopsy-agent')


def check_for_update() -> dict[str, Any]:
    current = current_version()
    result: dict[str, Any] = {'current_version': current, 'latest_version': None,
                              'available': False, 'release_url': None, 'status': 'current'}
    if platform.system() not in {'Darwin', 'Linux', 'Windows'}:
        result['status'] = 'unsupported'
        return result
    try:
        release = latest_release()
        if release is None:
            result['status'] = 'no_release'
        else:
            result.update(latest_version=release['version'], release_url=release['url'])
            result['available'] = _version(release['version']) > _version(current)
            result['status'] = 'available' if result['available'] else 'current'
    except ReleaseRepositoryUnavailable as exc:
        result['status'] = 'repository_unavailable'
        result['error'] = str(exc)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        result['status'] = 'unavailable'
        result['error'] = str(exc)
    return result


def _release_commit(tag: str) -> str:
    from urllib.parse import quote
    ref = _json_from_github('/git/ref/tags/' + quote(tag, safe=''))
    obj = ref.get('object')
    if not isinstance(obj, dict):
        raise ValueError('The release tag has no Git object.')
    for _ in range(2):
        kind, sha = obj.get('type'), obj.get('sha')
        if not isinstance(sha, str) or not COMMIT_SHA.fullmatch(sha):
            raise ValueError('The release tag has an invalid Git object.')
        if kind == 'commit':
            return sha
        if kind != 'tag':
            raise ValueError('The release tag does not point to a commit.')
        obj = _json_from_github('/git/tags/' + sha).get('object')
        if not isinstance(obj, dict):
            raise ValueError('The annotated release tag is invalid.')
    raise ValueError('The release tag has too many levels of indirection.')


def _app_root() -> Path:
    if os.name == 'nt':
        return Path(os.getenv('LOCALAPPDATA') or Path.home() / 'AppData/Local') / 'liquidbiopsy_agent/app'
    return Path.home() / '.local/share/liquid-agent/app'


def _venv_python(environment: Path) -> Path:
    return environment / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def _owned_receipt() -> tuple[Path, dict[str, Any]]:
    directory = lifecycle.command_directory()
    bootstrap = os.getenv('LIQUID_AGENT_UPDATE_BOOTSTRAP') == '1'
    if bootstrap:
        receipt_path = directory / lifecycle.RECEIPT
        if receipt_path.is_symlink() or not receipt_path.is_file():
            raise ValueError('No owned Liquid Agent installation was found. Install it first.')
        receipt = lifecycle._read_json(receipt_path)
        if (receipt.get('schema_version') != 1 or receipt.get('command_dir') != str(directory)
                or receipt.get('python') != os.path.abspath(sys.executable)):
            raise ValueError('The installation receipt does not match this Python or command directory.')
    else:
        receipt = lifecycle.assert_command_ownership(directory, Path(os.path.abspath(sys.executable)))
    if not receipt or not isinstance(receipt.get('installation_id'), str):
        raise ValueError('No owned Liquid Agent installation was found. Install it first.')
    installed_source = Path(str(receipt.get('repo_root', '')))
    if (not installed_source.is_absolute() or installed_source.is_symlink()
            or not installed_source.is_dir()):
        raise ValueError('The installed application source is unavailable.')
    if not bootstrap and receipt.get('repo_root') != str(SOURCE):
        raise ValueError('The running source does not match the installed application.')
    commands = receipt.get('commands')
    if not isinstance(commands, dict) or not commands:
        raise ValueError('The installation receipt has no command inventory.')
    for name, digest in commands.items():
        path = directory / name
        if (not isinstance(name, str) or Path(name).name != name or not isinstance(digest, str)
                or path.is_symlink() or not path.is_file() or lifecycle._digest(path) != digest):
            raise ValueError(f'Installed command changed or disappeared: {path}.')
    data = receipt.get('user_data_dir')
    if not isinstance(data, str) or not Path(data).is_absolute():
        raise ValueError('This installation has no selected user data directory. Reinstall once with --user-data-dir before updating.')
    selected = Path(data)
    marker = selected / lifecycle.USER_DATA_MARKER
    if (selected.is_symlink() or not selected.is_dir() or marker.is_symlink() or not marker.is_file()
            or lifecycle._read_json(marker) != {'schema_version': 1, 'path': str(selected)}):
        raise ValueError('The installed user data directory is unavailable or has changed.')
    if selected.parts[:2] == ('/', 'Volumes') and not Path(*selected.parts[:3]).is_mount():
        raise ValueError('The selected user data volume is not mounted.')
    return directory, receipt


def _ensure_app_root(app_root: Path, receipt: dict[str, Any], directory: Path) -> None:
    data = Path(receipt['user_data_dir']).resolve()
    root = app_root.expanduser().absolute()
    if (root.is_symlink() or any(parent.is_symlink() for parent in root.parents)
            or data == root or data in root.parents or root in data.parents):
        raise ValueError('Application versions must be outside the user data directory.')
    if root.exists() and not root.is_dir():
        raise ValueError('The application version path is not a directory.')
    marker = root / APP_MARKER
    expected = {'installation_id': receipt['installation_id'], 'command_dir': str(directory)}
    if root.exists():
        if marker.is_symlink() or (marker.exists() and lifecycle._read_json(marker) != expected):
            raise ValueError('The application version directory belongs to another installation.')
        if not marker.exists() and any(root.iterdir()):
            raise ValueError('The application version directory contains unowned files.')
    else:
        root.mkdir(parents=True, mode=0o700)
    root.chmod(0o700)
    if not marker.exists():
        lifecycle._atomic_json(marker, expected)
    versions = root / 'versions'
    if versions.is_symlink() or (versions.exists() and not versions.is_dir()):
        raise ValueError('The application versions path is unsafe.')
    versions.mkdir(mode=0o700, exist_ok=True)


def _download_archive(sha: str, destination: Path) -> None:
    url = f'https://codeload.github.com/{REPOSITORY}/tar.gz/{sha}'
    request = urllib.request.Request(url, headers={'User-Agent': 'Liquid-Agent-Updater'})
    size = 0
    with urllib.request.urlopen(request, timeout=30) as response, destination.open('wb') as output:
        while block := response.read(1024 * 1024):
            size += len(block)
            if size > MAX_ARCHIVE_BYTES:
                raise ValueError('Release archive exceeds the allowed size.')
            output.write(block)


def _extract_archive(archive: Path, destination: Path) -> None:
    total = 0
    prefix: str | None = None
    with tarfile.open(archive, mode='r:gz') as source:
        for member in source:
            path = PurePosixPath(member.name)
            parts = path.parts
            if not parts or path.is_absolute() or any(part in {'..', '.', ''} for part in parts):
                raise ValueError('Release archive contains an unsafe path.')
            if prefix is None:
                prefix = parts[0]
            if parts[0] != prefix:
                raise ValueError('Release archive has multiple top-level directories.')
            if len(parts) == 1:
                if not member.isdir():
                    raise ValueError('Release archive has an invalid root.')
                continue
            target = destination.joinpath(*parts[1:])
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                total += member.size
                if total > MAX_EXTRACTED_BYTES:
                    raise ValueError('Release archive expands beyond the allowed size.')
                target.parent.mkdir(parents=True, exist_ok=True)
                stream = source.extractfile(member)
                if stream is None:
                    raise ValueError('Release archive contains an unreadable file.')
                with stream, target.open('xb') as output:
                    shutil.copyfileobj(stream, output)
                target.chmod(0o755 if member.mode & 0o111 else 0o644)
            else:
                raise ValueError('Release archive contains a link or special file.')
    if not (destination / 'pyproject.toml').is_file():
        raise ValueError('Release archive does not contain the application project.')


def _run(command: list[str], *, env: dict[str, str] | None = None) -> None:
    subprocess.run(command, env=env, check=True)


def _verify_version(source: Path, expected: str) -> None:
    try:
        with (source / 'pyproject.toml').open('rb') as stream:
            value = tomllib.load(stream)['project']['version']
        frontend_version = json.loads((source / 'frontend/package.json').read_text(encoding='utf-8'))['version']
    except (KeyError, OSError, ValueError, UnicodeError) as exc:
        raise ValueError('Release version metadata is missing or invalid.') from exc
    if value != expected:
        raise ValueError(f'Release tag {expected} does not match pyproject.toml version {value}.')
    if frontend_version != expected:
        raise ValueError(f'Release tag {expected} does not match frontend/package.json version {frontend_version}.')
    if not (source / 'scripts/update_launcher.mjs').is_file():
        raise ValueError('Release is missing the stable update launcher.')


def _build_version(target: Path, release: dict[str, str], sha: str, receipt: dict[str, Any]) -> tuple[Path, Path]:
    source = target / 'source'
    environment = target / 'env'
    marker = target / VERSION_MARKER
    if target.exists():
        expected = {'version': release['version'], 'commit': sha,
                    'installation_id': receipt['installation_id']}
        if marker.is_symlink() or not marker.is_file() or lifecycle._read_json(marker) != expected:
            raise ValueError(f'An unverified version directory already exists: {target}')
        python = _venv_python(environment)
        if not (source / 'frontend/dist/index.html').is_file() or not python.is_file():
            raise ValueError(f'The installed version is incomplete: {target}')
        _verify_version(source, release['version'])
        return source, python
    target.mkdir(mode=0o700)
    try:
        archive = target / 'source.tar.gz'
        _download_archive(sha, archive)
        source.mkdir()
        _extract_archive(archive, source)
        archive.unlink()
        _verify_version(source, release['version'])
        _run([sys.executable, '-m', 'venv', str(environment)])
        python = _venv_python(environment)
        clean_env = os.environ.copy()
        clean_env.pop('PYTHONPATH', None)
        clean_env.pop('VIRTUAL_ENV', None)
        clean_env.pop('CONDA_PREFIX', None)
        clean_env['LIQUID_AGENT_PYTHON'] = str(python)
        clean_env['PYTHON'] = str(python)
        # A standalone update script can run in a new shell with no global Node.js.
        paths = [str(python.parent)]
        if receipt.get('node') and Path(receipt['node']).is_absolute():
            paths.append(str(Path(receipt['node']).parent))
        clean_env['PATH'] = os.pathsep.join([*paths, clean_env.get('PATH', '')])
        extras = 'web,docs,ml,assay-tables,tools,skills,local'
        lifecycle.run_pip_install([str(python), '-m', 'pip', 'install', '--disable-pip-version-check', '-e',
                                   f'{source}[{extras}]'], clean_env)
        npm = shutil.which('npm.cmd' if os.name == 'nt' else 'npm', path=clean_env['PATH'])
        node = shutil.which('node', path=clean_env['PATH'])
        if not npm or not node:
            raise ValueError('Node.js and npm are required to build the release.')
        npm_command = [npm]
        if os.name == 'nt':
            npm_cli = Path(npm).parent / 'node_modules/npm/bin/npm-cli.js'
            if not npm_cli.is_file():
                raise ValueError('Cannot locate npm-cli.js next to npm.cmd.')
            npm_command = [node, str(npm_cli)]
        _run([*npm_command, '--prefix', str(source / 'frontend'), 'ci'], env=clean_env)
        _run([*npm_command, '--prefix', str(source / 'frontend'), 'run', 'build'], env=clean_env)
        shutil.rmtree(source / 'frontend/node_modules')
        _run([node, '--check', str(source / 'frontend/bin/liquid-agent.mjs')], env=clean_env)
        _run([str(python), '-c',
              'import importlib.metadata; from liquidbiopsy_agent.web.app import create_app; '
              f'assert importlib.metadata.version("liquidbiopsy-agent") == {release["version"]!r}; '
              'assert create_app().version == importlib.metadata.version("liquidbiopsy-agent")'],
             env=clean_env)
        if not (source / 'frontend/dist/index.html').is_file():
            raise ValueError('The release Web interface was not built.')
        lifecycle._atomic_json(marker, {'version': release['version'], 'commit': sha,
                                        'installation_id': receipt['installation_id']})
        return source, python
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)
        raise


def _switch_version(directory: Path, receipt: dict[str, Any], source: Path, python: Path,
                    version: str, app_root: Path) -> None:
    launch_path = directory / 'liquid-agent-launch.mjs'
    if launch_path.is_symlink() or not launch_path.is_file():
        raise ValueError('Installed launcher is unavailable.')
    previous_launcher = launch_path.read_bytes()
    stable_launcher = (SOURCE / 'scripts/update_launcher.mjs').read_bytes()
    model_dirs = []
    for item in receipt.get('model_dirs', []):
        row = dict(item)
        if row.get('owned') and not row.get('owner_repo_root'):
            owner = lifecycle._read_json(Path(row['path']) / lifecycle.MODEL_OWNER)
            if owner != {'repo_root': receipt['repo_root'], 'python': receipt['python']}:
                raise ValueError('A model ownership marker does not match the current installation.')
            row.update(owner_repo_root=owner['repo_root'], owner_python=owner['python'])
        model_dirs.append(row)
    new = dict(receipt)
    new.update(repo_root=str(source), python=str(python), app_version=version,
               managed_app_root=str(app_root), model_dirs=model_dirs,
               previous_app={'repo_root': receipt['repo_root'], 'python': receipt['python'],
                             'version': receipt.get('app_version') or current_version()})
    if receipt.get('managed_app_root'):
        if receipt.get('legacy_install'):
            new['legacy_install'] = receipt['legacy_install']
    else:
        new['legacy_install'] = {'repo_root': receipt['repo_root'], 'python': receipt['python']}
    new['commands'] = dict(receipt['commands'])
    new['commands']['liquid-agent-launch.mjs'] = hashlib.sha256(stable_launcher).hexdigest()
    try:
        temporary = directory / '.liquid-agent-launch-new.mjs'
        temporary.write_bytes(stable_launcher)
        temporary.chmod(0o600)
        os.replace(temporary, launch_path)
        lifecycle._atomic_json(directory / lifecycle.RECEIPT, new)
    except BaseException:
        temporary.unlink(missing_ok=True)
        launch_path.write_bytes(previous_launcher)
        launch_path.chmod(0o600)
        raise


def update() -> int:
    with lifecycle.installation_lock(lifecycle.command_directory()):
        return _update_locked()


def _update_locked() -> int:
    directory, receipt = _owned_receipt()
    release = latest_release()
    if release is None:
        print('No stable GitHub release has been published yet.')
        return 0
    if _version(release['version']) <= _version(current_version()):
        print(f'Liquid Agent {current_version()} is already current.')
        return 0
    sha = _release_commit(release['tag'])
    app_root = _app_root()
    _ensure_app_root(app_root, receipt, directory)
    target = app_root / 'versions' / f"v{release['version']}-{sha[:12]}"
    print(f"Preparing Liquid Agent {release['version']} from {release['url']}.", flush=True)
    source, python = _build_version(target, release, sha, receipt)
    _switch_version(directory, receipt, source, python, release['version'], app_root)
    print(f"Updated to Liquid Agent {release['version']}. Restart the Web workspace to use it.")
    return 0


def rollback() -> int:
    with lifecycle.installation_lock(lifecycle.command_directory()):
        return _rollback_locked()


def _rollback_locked() -> int:
    directory, receipt = _owned_receipt()
    previous = receipt.get('previous_app')
    if not isinstance(previous, dict):
        raise ValueError('No previous application version is recorded.')
    source = Path(str(previous.get('repo_root', '')))
    python = Path(str(previous.get('python', '')))
    version = str(previous.get('version', ''))
    if not source.is_dir() or not python.is_file() or not (source / 'frontend/dist/index.html').is_file():
        raise ValueError('The previous application version is unavailable.')
    _version(version)
    app_root = Path(str(receipt.get('managed_app_root', '')))
    _ensure_app_root(app_root, receipt, directory)
    _switch_version(directory, receipt, source, python, version, app_root)
    print(f'Rolled back to Liquid Agent {version}. Restart the Web workspace to use it.')
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Check or install stable Liquid Agent updates.')
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--check', action='store_true', help='Check GitHub without changing the installation')
    selection.add_argument('--rollback', action='store_true', help='Return to the previously installed version')
    args = parser.parse_args(argv)
    if platform.system() not in {'Darwin', 'Linux', 'Windows'}:
        print('This operating system is not supported by the updater.', file=sys.stderr)
        return 2
    try:
        if args.check:
            status = check_for_update()
            print(json.dumps(status, indent=2))
            return 0 if status['status'] not in {'unavailable', 'repository_unavailable'} else 1
        if args.rollback:
            return rollback()
        return update()
    except (OSError, ValueError, subprocess.CalledProcessError, tarfile.TarError,
            urllib.error.URLError, json.JSONDecodeError) as exc:
        print(f'Update failed; the active version was preserved: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
