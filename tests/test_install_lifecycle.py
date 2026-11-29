"""Removal must stay within the recorded installation, including model storage."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import time
import importlib.util

import pytest

from liquidbiopsy_agent import install_lifecycle as lifecycle
from liquidbiopsy_agent import user_storage


def launcher_path(directory: Path, name: str = 'liquid-agent') -> Path:
    return directory / (f'{name}.cmd' if os.name == 'nt' else name)


def write_launchers(directory: Path) -> None:
    directory.mkdir()
    (directory / 'liquid-agent-launch.mjs').write_text('launch module')
    for name in lifecycle.ALIASES:
        launcher_path(directory, name).write_text(name)


def assert_command_directory_removed(directory: Path) -> None:
    if os.name == 'nt':
        # cmd.exe releases the invoking wrapper only after the installer exits.
        deadline = time.monotonic() + 20
        while directory.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
    assert not directory.exists(), directory


def installation(tmp_path: Path, monkeypatch) -> tuple[Path, Path, dict[str, str], Path]:
    command_dir = tmp_path / 'bin'
    write_launchers(command_dir)
    private = {key: str(tmp_path / key) for key in ('configuration', 'memory', 'skills', 'tasks', 'outputs')}
    for value in private.values():
        Path(value).mkdir()
    monkeypatch.setattr(user_storage, 'initialize', lambda: private)
    monkeypatch.setattr(lifecycle, '_installed_from_expected_root', lambda: False)
    monkeypatch.setattr(lifecycle, '_remove_vault_key', lambda _: None)
    source = tmp_path / 'input-data'
    source.mkdir()
    (source / 'keep.txt').write_text('research input')
    monkeypatch.setenv('LIQUID_BIOPSY_DATA_ROOT', str(source))
    model_dir = tmp_path / 'models'
    (model_dir / 'blobs').mkdir(parents=True)
    (model_dir / 'blobs' / 'weight').write_text('test model')
    lifecycle.record_installation(command_dir, python=Path(os.path.abspath(sys.executable)),
                                  registered_profiles=[], path_registered=False,
                                  model_dir=model_dir, model_dir_created=True)
    return command_dir, model_dir, private, source


def test_dry_run_then_scoped_purge(tmp_path, monkeypatch, capsys):
    command_dir, model_dir, private, source = installation(tmp_path, monkeypatch)
    flags = ['--commands-dir', str(command_dir), '--purge-private', '--purge-models']
    assert lifecycle.uninstall([*flags, '--dry-run']) == 0
    plan = json.loads(capsys.readouterr().out)
    assert [Path(name) for name in plan['models_to_purge']] == [model_dir]
    assert (model_dir / 'blobs' / 'weight').exists()
    assert (command_dir / lifecycle.RECEIPT).exists()
    assert lifecycle.uninstall([*flags, '--yes']) == 0
    assert_command_directory_removed(command_dir)
    assert not model_dir.exists()
    assert all(not Path(value).exists() for value in private.values())
    assert (source / 'keep.txt').read_text() == 'research input'
    assert lifecycle.ROOT.is_dir()


def test_installation_identity_survives_upgrade_but_changes_after_uninstall(tmp_path, monkeypatch):
    command_dir, _, _, _ = installation(tmp_path, monkeypatch)
    python = Path(os.path.abspath(sys.executable))
    monkeypatch.setenv('LIQUID_AGENT_GLOBAL_BIN', str(command_dir))
    first = lifecycle.current_installation_id()
    assert first
    lifecycle.record_installation(command_dir, python=python, registered_profiles=[], path_registered=False)
    assert lifecycle.current_installation_id() == first
    assert lifecycle.uninstall(['--commands-dir', str(command_dir), '--yes']) == 0
    assert_command_directory_removed(command_dir)
    write_launchers(command_dir)
    lifecycle.record_installation(command_dir, python=python, registered_profiles=[], path_registered=False)
    assert lifecycle.current_installation_id() != first


def test_changed_launcher_blocks_uninstall_before_mutation(tmp_path, monkeypatch):
    command_dir, model_dir, private, _ = installation(tmp_path, monkeypatch)
    launcher_path(command_dir).write_text('user replacement')
    assert lifecycle.main(['--commands-dir', str(command_dir), '--yes', '--purge-private', '--purge-models']) == 1
    assert (command_dir / lifecycle.RECEIPT).exists()
    assert model_dir.exists() and Path(private['configuration']).exists()


def test_noop_pip_uninstall_preserves_commands_and_private_data(tmp_path, monkeypatch):
    command_dir, model_dir, private, _ = installation(tmp_path, monkeypatch)
    monkeypatch.setattr(lifecycle, '_installed_from_expected_root', lambda: True)
    calls = []
    monkeypatch.setattr(lifecycle.subprocess, 'run', lambda *args, **kwargs: calls.append((args, kwargs)))
    assert lifecycle.main(['--commands-dir', str(command_dir), '--yes', '--purge-private', '--purge-models']) == 1
    assert calls and calls[0][1]['cwd'] != str(lifecycle.ROOT)
    assert 'PYTHONPATH' not in calls[0][1]['env']
    assert (command_dir / lifecycle.RECEIPT).exists()
    assert model_dir.exists() and Path(private['configuration']).exists()


def test_unrecognized_model_file_blocks_purge_before_mutation(tmp_path, monkeypatch):
    command_dir, model_dir, private, _ = installation(tmp_path, monkeypatch)
    (model_dir / 'user-notes.txt').write_text('keep')
    assert lifecycle.main(['--commands-dir', str(command_dir), '--yes', '--purge-private', '--purge-models']) == 1
    assert (model_dir / 'user-notes.txt').exists()
    assert launcher_path(command_dir).exists()
    assert Path(private['configuration']).exists()


def test_private_purge_preserves_models_in_selected_parent(tmp_path, monkeypatch):
    selected = tmp_path / 'user-data'
    command_dir = tmp_path / 'commands'
    write_launchers(command_dir)
    monkeypatch.setenv('LIQUID_AGENT_USER_DATA_DIR', str(selected))
    monkeypatch.setenv('LIQUID_BIOPSY_DATA_ROOT', str(tmp_path / 'research-input'))
    monkeypatch.setattr(lifecycle, '_installed_from_expected_root', lambda: False)
    monkeypatch.setattr(lifecycle, '_remove_vault_key', lambda _: None)
    user_storage.initialize()
    (selected / 'models' / 'preserved-weight').write_text('model bytes')
    (selected / 'credentials' / 'saved-key').write_text('encrypted fixture')
    lifecycle.record_installation(command_dir, python=Path(os.path.abspath(sys.executable)),
                                  registered_profiles=[], path_registered=False)
    assert lifecycle.uninstall(['--commands-dir', str(command_dir), '--yes', '--purge-private']) == 0
    assert_command_directory_removed(command_dir)
    assert (selected / 'models' / 'preserved-weight').read_text() == 'model bytes'
    assert not (selected / 'credentials').exists()
    assert (selected / lifecycle.USER_DATA_MARKER).exists()


def test_installer_refuses_unreceipted_existing_command(tmp_path):
    command_dir = tmp_path / 'bin'
    command_dir.mkdir()
    launcher_path(command_dir).write_text('unrelated command')
    with pytest.raises(ValueError, match='lack an installation receipt'):
        lifecycle.assert_command_ownership(command_dir, Path(os.path.abspath(sys.executable)))
    assert launcher_path(command_dir).read_text() == 'unrelated command'


def test_failed_local_setup_still_records_model_for_recovery(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location('liquid_test_installer', lifecycle.ROOT / 'scripts/install.py')
    installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installer)
    model_dir = tmp_path / 'user-data' / 'models'
    receipts = []

    def fake_run(command, environment):
        if 'liquidbiopsy_agent.local_setup' in command:
            model_dir.mkdir(parents=True)
            raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(installer, 'run', fake_run)
    monkeypatch.setattr(installer, 'bind_commands', lambda *args, **kwargs: (tmp_path / 'bin', []))
    monkeypatch.setattr(lifecycle, 'record_installation', lambda *args, **kwargs: receipts.append(kwargs))
    monkeypatch.setenv('LIQUID_AGENT_NODE', '/bin/true')
    monkeypatch.setenv('LIQUID_AGENT_NPM', '/bin/true')
    monkeypatch.setenv('LIQUID_AGENT_GLOBAL_BIN', str(tmp_path / 'bin'))
    with pytest.raises(subprocess.CalledProcessError):
        installer.main(['--user-data-dir', str(tmp_path / 'user-data'), 'local',
                        '--model', 'qwen3.5:4b', '--yes'])
    assert len(receipts) == 2
    assert receipts[0]['model_dir'] == model_dir
    assert receipts[0]['model_dir_created'] is True
    assert receipts[1]['model_dir'] == model_dir
    assert receipts[1]['model_dir_created'] is True
