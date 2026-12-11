"""Shared installer, run by the selected Python with explicit user storage."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
ALIASES = ('liquid-agent', 'liquid-agt', 'liq', 'liquid-web', 'liquid-portal', 'liquid-client', 'liquidbiopsy-agent')


def arguments(argv=None):
    from liquidbiopsy_agent.install_lifecycle import PRIVATE_DIRECTORIES, PRIVATE_FILES, USER_DATA_MARKER

    p = argparse.ArgumentParser(description='Install LIQUID-Agent into the Python environment you selected.')
    p.add_argument('--user-data-dir', required=True,
                   help='Absolute private parent for credentials, memory, tasks, skills and models')
    p.add_argument('mode', nargs='?', choices=['local'])
    p.add_argument('model_path', nargs='?', help='Optional legacy model path; must equal USER_DATA_DIR/models')
    p.add_argument('--with-local-models', action='store_true')
    p.add_argument('--models-dir')
    p.add_argument('--model', action='append')
    p.add_argument('--models-list')
    p.add_argument('--yes', action='store_true')
    p.add_argument('--dry-run', action='store_true', help='Model plan only; dependencies and commands are still installed')
    p.add_argument('--port', type=int, default=11435)
    p.add_argument('--skip-dependencies', action='store_true')
    a = p.parse_args(argv)
    a.local = a.mode == 'local' or a.with_local_models
    requested = Path(a.user_data_dir).expanduser()
    if not requested.is_absolute() or requested.is_symlink():
        p.error('--user-data-dir must be an absolute, non-symlink directory.')
    root = requested.resolve()
    minimum_parts = 2 if os.name == 'nt' else 3
    if (root == ROOT or root.is_relative_to(ROOT) or ROOT.is_relative_to(root)
            or root == Path.home().resolve() or len(root.parts) < minimum_parts
            or root == Path(root.anchor)):
        p.error('Choose a dedicated user data directory outside the checkout and home root.')
    if root.parts[:2] == ('/', 'Volumes') and (len(root.parts) < 3 or not Path(*root.parts[:3]).is_mount()):
        p.error('The selected user data volume is not mounted.')
    if root.exists() and not root.is_dir():
        p.error('The user data path must be a directory, not a file.')
    data_dirs = PRIVATE_DIRECTORIES | {'models', 'behavior-learning'}
    data_files = PRIVATE_FILES | {'shell_history.txt', 'local_model_downloads.json', USER_DATA_MARKER, '.DS_Store'}
    if root.is_dir():
        for item in root.iterdir():
            if item.name not in data_dirs and item.name not in data_files:
                p.error(f'Choose a dedicated user data directory; unexpected entry: {item.name}')
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                p.error(f'User data entries must not be links: {item.name}')
            if item.name in data_dirs and not stat.S_ISDIR(info.st_mode):
                p.error(f'User data entry must be a directory: {item.name}')
            if item.name in data_files and not stat.S_ISREG(info.st_mode):
                p.error(f'User data entry must be a regular file: {item.name}')
    marker = root / USER_DATA_MARKER
    if marker.exists() or marker.is_symlink():
        try:
            owner = json.loads(marker.read_text(encoding='utf-8')) if not marker.is_symlink() else None
        except (OSError, ValueError):
            owner = None
        if owner != {'schema_version': 1, 'path': str(root)}:
            p.error('The user data directory has a conflicting ownership marker.')
    a.user_data_dir = str(root)
    if a.model_path and a.models_dir:
        p.error('Specify the model directory only once.')
    models = root / 'models'
    if a.model_path or a.models_dir:
        if Path(a.model_path or a.models_dir).expanduser().resolve() != models:
            p.error('Local models must use USER_DATA_DIR/models.')
    a.directory = str(models) if a.local else None
    if not a.local and (a.model_path or a.models_dir or a.model or a.models_list or a.yes or a.dry_run):
        p.error('Model options require local mode.')
    return a


def run(args, env):
    # Invoke npm through Node directly on Windows. cmd.exe would reinterpret
    # percent/ampersand characters in a user's checkout or environment path.
    if os.name == 'nt' and str(args[0]).lower().endswith('.cmd'):
        npm_cli = Path(args[0]).parent / 'node_modules/npm/bin/npm-cli.js'
        if not npm_cli.is_file():
            raise ValueError('Cannot locate npm-cli.js next to npm.cmd. Repair the Node.js installation.')
        args = [env['LIQUID_AGENT_NODE'], str(npm_cli), *args[1:]]
    command = [str(x) for x in args]
    if len(command) >= 3 and command[1:3] == ['-m', 'pip']:
        from liquidbiopsy_agent.install_lifecycle import run_pip_install
        run_pip_install(command, env)
    else:
        subprocess.run(command, env=env, check=True)


def bind_commands(node, env, *, announce=True):
    from liquidbiopsy_agent.install_lifecycle import (
        assert_command_ownership, broadcast_windows_environment_change,
    )
    default = (Path(os.getenv('LOCALAPPDATA') or Path.home() / 'AppData/Local') / 'liquidbiopsy_agent/bin'
               if os.name == 'nt' else Path.home() / '.local/bin')
    directory = Path(os.getenv('LIQUID_AGENT_GLOBAL_BIN') or default).expanduser().absolute()
    assert_command_ownership(directory, Path(os.path.abspath(sys.executable)))
    directory.mkdir(parents=True, exist_ok=True)
    python = os.path.abspath(sys.executable)  # Do not resolve venv symlinks into system Python.
    prefix = os.getenv('CONDA_PREFIX', '')
    conda = os.getenv('CONDA_EXE') or shutil.which('conda') or ''
    bound_conda = bool(prefix and conda and Path(prefix).resolve() == Path(sys.prefix).resolve())
    config = {'python': python, 'node': str(node), 'launcher': str(ROOT / 'frontend/bin/liquid-agent.mjs'),
              'command_dir': str(directory),
              'user_data_dir': env['LIQUID_AGENT_USER_DATA_DIR'],
              'conda': conda if bound_conda else '', 'prefix': prefix if bound_conda else '',
              'venv': str(sys.prefix) if sys.prefix != sys.base_prefix and not bound_conda else ''}
    launcher = directory / 'liquid-agent-launch.mjs'
    launcher.write_text('''import {spawn} from 'node:child_process';
import {dirname, delimiter} from 'node:path';
const config = CONFIG;
const env = {...process.env, LIQUID_AGENT_PYTHON: config.python, LIQUID_AGENT_ALREADY_IN_ENV: '1', LIQUID_AGENT_COMMAND_DIR: config.command_dir, LIQUID_AGENT_USER_DATA_DIR: config.user_data_dir, LIQUID_AGENT_INSTALLED_USER_DATA: '1'};
if (config.venv) env.VIRTUAL_ENV = config.venv;
const inheritedPath = Object.entries(env).find(([name]) => name.toLowerCase() === 'path')?.[1] || '';
for (const name of Object.keys(env)) if (name.toLowerCase() === 'path') delete env[name];
env.PATH = [dirname(config.node), dirname(config.python), inheritedPath].filter(Boolean).join(delimiter);
if (env.OPENAI_API_KEY !== undefined) env.LIQUID_AGENT_INHERITED_OPENAI_API_KEY = env.OPENAI_API_KEY;
const args = [config.launcher, ...process.argv.slice(2)];
const command = config.conda || config.node;
const child = spawn(command, config.conda ? ['run', '--no-capture-output', '--prefix', config.prefix, config.node, ...args] : args,
  {env, stdio: 'inherit'});
child.on('error', () => {console.error('The installation environment is unavailable. Restore it or rerun the installer.'); process.exit(1);});
for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => child.kill(signal));
child.on('exit', code => process.exit(code ?? 1));
'''.replace('CONFIG', json.dumps(config)), encoding='utf-8')
    # These outer commands survive an in-app update of the JavaScript launcher.
    managed_codex = env.get('LIQUID_AGENT_MANAGED_CODEX')
    for name in ALIASES:
        if os.name == 'nt':
            # No delayed expansion; percent signs in static filesystem paths are escaped.
            quoted_node = str(node).replace('%', '%%')
            quoted_launcher = str(launcher).replace('%', '%%')
            codex_default = ''
            if managed_codex:
                quoted_codex = managed_codex.replace('%', '%%')
                codex_default = f'if not defined LIQUID_AGENT_CODEX_BIN set "LIQUID_AGENT_CODEX_BIN={quoted_codex}"\r\n'
            (directory / (name + '.cmd')).write_text(
                f'@echo off\r\nchcp 65001 >nul\r\nsetlocal DisableDelayedExpansion\r\nset "LIQUID_AGENT_INVOKED_AS={name}"\r\n{codex_default}"{quoted_node}" "{quoted_launcher}" %*\r\nexit /b %errorlevel%\r\n', encoding='utf-8', newline='')
        else:
            import shlex
            target = directory / name
            codex_default = ''
            if managed_codex:
                codex_default = f'export LIQUID_AGENT_CODEX_BIN=${{LIQUID_AGENT_CODEX_BIN:-{shlex.quote(managed_codex)}}}\n'
            target.write_text(f'#!/bin/sh\nexport LIQUID_AGENT_INVOKED_AS={shlex.quote(name)}\n{codex_default}exec {shlex.quote(str(node))} {shlex.quote(str(launcher))} "$@"\n', encoding='utf-8')
            target.chmod(0o755)
    # QA override never changes the user's shell or Windows registry.
    registered_profiles = []
    if not os.getenv('LIQUID_AGENT_GLOBAL_BIN'):
        if os.name == 'nt':
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment', 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
                try:
                    old, _ = winreg.QueryValueEx(key, 'Path')
                except FileNotFoundError:
                    old = ''
                if str(directory).casefold() not in [x.casefold() for x in old.split(';')]:
                    winreg.SetValueEx(key, 'Path', 0, winreg.REG_EXPAND_SZ, str(directory) + ';' + old)
            broadcast_windows_environment_change()
        else:
            import shlex
            line = '\n# LIQUID-Agent commands\nexport PATH=' + shlex.quote(str(directory)) + ':"$PATH"\n'
            if Path(os.getenv('SHELL', '')).name == 'zsh':
                profiles = ['.zshrc', '.zprofile']
            else:
                # Creating .bash_profile would hide an existing .profile.
                login = next((p for p in ('.bash_profile', '.bash_login', '.profile')
                              if (Path.home() / p).is_file()), '.bash_profile')
                profiles = ['.bashrc', login]
            for name in profiles:
                profile = Path.home() / name
                old = profile.read_text() if profile.exists() else ''
                if line.strip() not in old:
                    with profile.open('a') as stream:
                        stream.write(line)
                registered_profiles.append(profile)
    if announce:
        print(f'Commands: {directory}\nPython: {python}\nEnvironment: {prefix if bound_conda else sys.prefix}')
        print('Open a new terminal and run liquid-agent (Web), or liquid-agent cli.')
    return directory, registered_profiles


def _install(a):
    from liquidbiopsy_agent.install_lifecycle import assert_command_ownership, command_directory
    previous = assert_command_ownership(command_directory(), Path(os.path.abspath(sys.executable)))
    if previous and previous.get('private_paths', {}).get('configuration') != a.user_data_dir:
        raise ValueError('Existing installation uses a different user data directory. Migrate it before reinstalling.')
    selected_models = Path(a.user_data_dir) / 'models'
    model_dir_created = not selected_models.exists()
    if sys.version_info < (3, 11):
        raise ValueError('Python 3.11+ is required (3.12 recommended). Install Python first.')
    node = os.getenv('LIQUID_AGENT_NODE') or shutil.which('node')
    npm = os.getenv('LIQUID_AGENT_NPM') or shutil.which('npm.cmd' if os.name == 'nt' else 'npm')
    if not node or not npm:
        raise ValueError('Node.js and npm are required. Install Node.js first, then rerun this command.')
    env = {**os.environ, 'LIQUID_AGENT_PYTHON': sys.executable, 'PYTHON': sys.executable, 'LIQUID_AGENT_NODE': str(node),
           'LIQUID_AGENT_INSTALLED_USER_DATA': '0',
           'PATH': os.pathsep.join([str(Path(node).parent), str(Path(sys.executable).parent), os.environ.get('PATH', '')]),
           'PYTHONPATH': os.pathsep.join([str(ROOT / 'src'), os.environ.get('PYTHONPATH', '')])}
    skip = a.skip_dependencies or os.getenv('LIQUID_AGENT_SKIP_DEPENDENCY_INSTALL') == '1'
    if skip:
        print('Skipping dependency installation (test harness only).')
    else:
        extras = 'web,docs,ml,assay-tables,tools,skills'
        if a.local or env.get('LIQUID_AGENT_MANAGED_CODEX'):
            extras += ',local'  # Support later local setup without downloading any models.
        run([sys.executable, '-m', 'pip', 'install', '-e', f'{ROOT}[{extras}]'], env)
        run([npm, '--prefix', ROOT / 'frontend', 'ci'], env)
        run([npm, '--prefix', ROOT / 'frontend', 'run', 'build'], env)
    run([sys.executable, '-m', 'liquidbiopsy_agent.user_storage'], env)
    directory, profiles = bind_commands(node, env, announce=False)
    from liquidbiopsy_agent.install_lifecycle import record_installation
    receipt_args = {'python': Path(os.path.abspath(sys.executable)),
                    'node': str(node), 'registered_profiles': profiles,
                    'path_registered': not bool(os.getenv('LIQUID_AGENT_GLOBAL_BIN'))}
    # Keep a recovery receipt even when a local download or probe fails.
    record_installation(directory, **receipt_args, model_dir=selected_models,
                        model_dir_created=model_dir_created)
    if a.local:
        command = [sys.executable, '-m', 'liquidbiopsy_agent.local_setup', 'setup', '--models-dir', a.directory,
                   '--install-runtime', '--port', str(a.port)]
        if a.model:
            for model in a.model:
                command.extend(['--model', model])
        elif a.models_list:
            command.extend(['--models-list', a.models_list])
        elif not a.dry_run:
            command.append('--interactive')
        if a.yes:
            command.append('--yes')
        if a.dry_run:
            command.append('--dry-run')
        try:
            run(command, env)
        finally:
            if not a.dry_run and Path(a.directory).is_dir():
                record_installation(directory, **receipt_args, model_dir=Path(a.directory),
                                    model_dir_created=model_dir_created)
    print(f'Commands: {directory}\nPython: {os.path.abspath(sys.executable)}\nEnvironment: {sys.prefix}')
    print('Open a new terminal and run liquid-agent (Web), or liquid-agent cli.')
    return 0


def main(argv=None):
    a = arguments(argv)  # Fail malformed local commands before any installation writes.
    previous = os.environ.get('LIQUID_AGENT_USER_DATA_DIR')
    previous_installed = os.environ.get('LIQUID_AGENT_INSTALLED_USER_DATA')
    os.environ['LIQUID_AGENT_USER_DATA_DIR'] = a.user_data_dir
    os.environ['LIQUID_AGENT_INSTALLED_USER_DATA'] = '0'
    try:
        return _install(a)
    finally:
        if previous is None:
            os.environ.pop('LIQUID_AGENT_USER_DATA_DIR', None)
        else:
            os.environ['LIQUID_AGENT_USER_DATA_DIR'] = previous
        if previous_installed is None:
            os.environ.pop('LIQUID_AGENT_INSTALLED_USER_DATA', None)
        else:
            os.environ['LIQUID_AGENT_INSTALLED_USER_DATA'] = previous_installed


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f'Installation failed: {exc}', file=sys.stderr)
        raise SystemExit(1)
