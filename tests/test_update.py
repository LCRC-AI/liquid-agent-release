"""Release checks and the application/data boundary during a version switch."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.error

import pytest
from fastapi.testclient import TestClient

from liquidbiopsy_agent import install_lifecycle as lifecycle
from liquidbiopsy_agent import update
from liquidbiopsy_agent import user_storage
from liquidbiopsy_agent.web.app import create_app


posix_only = pytest.mark.skipif(platform.system() not in {'Darwin', 'Linux'},
                                reason='macOS/Linux updater')


def test_release_check_and_web_notice_only_return_public_version_data(monkeypatch):
    monkeypatch.setattr(update, 'latest_release', lambda: {
        'version': '0.2.0', 'tag': 'v0.2.0',
        'url': 'https://github.com/LCRC-AI/liquid-agent-release/releases/tag/v0.2.0'})
    monkeypatch.setattr(update, 'current_version', lambda: '0.1.0')
    response = TestClient(create_app()).get('/api/system/update')
    assert response.status_code == 200
    assert response.json() == {
        'current_version': '0.1.0', 'latest_version': '0.2.0',
        'available': True, 'release_url': 'https://github.com/LCRC-AI/liquid-agent-release/releases/tag/v0.2.0',
        'status': 'available'}
    assert TestClient(create_app()).get('/api/system/update', headers={
        'Origin': 'https://external.example'}).status_code == 403


def test_release_check_handles_no_release_and_offline(monkeypatch):
    monkeypatch.setattr(update, 'current_version', lambda: '0.1.0')
    monkeypatch.setattr(update, 'latest_release', lambda: None)
    assert update.check_for_update()['status'] == 'no_release'
    def unavailable():
        raise OSError('network unavailable')
    monkeypatch.setattr(update, 'latest_release', unavailable)
    assert update.check_for_update()['status'] == 'unavailable'


def test_private_release_repository_is_not_reported_as_no_release(monkeypatch):
    def hidden(path):
        raise urllib.error.HTTPError(update.API + path, 404, 'Not Found', None, None)
    monkeypatch.setattr(update, '_json_from_github', hidden)
    monkeypatch.setattr(update, 'current_version', lambda: '0.1.0')
    status = update.check_for_update()
    assert status['status'] == 'repository_unavailable'
    assert 'not publicly accessible' in status['error']


def test_archive_extraction_rejects_traversal_and_links(tmp_path):
    archive = tmp_path / 'release.tar.gz'
    for name, kind in [('repo/../outside', 'file'), ('repo/link', 'symlink')]:
        with tarfile.open(archive, 'w:gz') as output:
            root = tarfile.TarInfo('repo')
            root.type = tarfile.DIRTYPE
            output.addfile(root)
            entry = tarfile.TarInfo(name)
            if kind == 'symlink':
                entry.type = tarfile.SYMTYPE
                entry.linkname = '../../outside'
                output.addfile(entry)
            else:
                entry.size = 4
                output.addfile(entry, io.BytesIO(b'evil'))
        with pytest.raises(ValueError):
            update._extract_archive(archive, tmp_path / 'source')
        assert not (tmp_path / 'outside').exists()


def test_platform_specific_managed_paths(monkeypatch, tmp_path):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    if os.name == 'nt':
        assert update._app_root() == tmp_path / 'liquidbiopsy_agent/app'
        assert update._venv_python(tmp_path) == tmp_path / 'Scripts/python.exe'
    else:
        assert update._app_root() == Path.home() / '.local/share/liquid-agent/app'
        assert update._venv_python(tmp_path) == tmp_path / 'bin/python'


def test_upgrade_switches_launcher_and_rollback_keeps_private_data(tmp_path, monkeypatch):
    node = shutil.which('node')
    if not node:
        pytest.skip('Node.js is required for installed-launcher integration')
    commands = tmp_path / 'bin'
    commands.mkdir()
    selected = tmp_path / 'Private Agent Data'
    monkeypatch.setenv('LIQUID_AGENT_GLOBAL_BIN', str(commands))
    monkeypatch.setenv('LIQUID_AGENT_USER_DATA_DIR', str(selected))
    monkeypatch.setenv('LIQUID_AGENT_INSTALLED_USER_DATA', '0')
    user_storage.initialize()
    (selected / 'credentials' / 'encrypted-key-test').write_text('ciphertext')
    (selected / 'memory' / 'preference-test').write_text('Remember this')
    (selected / 'models' / 'blobs').mkdir()
    (selected / 'models' / 'blobs' / 'model-test').write_text('weights')
    launcher = commands / 'liquid-agent-launch.mjs'
    launcher.write_text('process.exit(0);\n')
    for alias in lifecycle.ALIASES:
        path = commands / (alias + ('.cmd' if os.name == 'nt' else ''))
        if os.name == 'nt':
            path.write_text(f'@echo off\n"{node}" "{launcher}" %*\nexit /b %errorlevel%\n')
        else:
            path.write_text(f'#!/bin/sh\nexec "{node}" "{launcher}" "$@"\n')
            path.chmod(0o755)
    lifecycle.record_installation(commands, python=Path(os.path.abspath(sys.executable)),
                                  registered_profiles=[], path_registered=False,
                                  model_dir=selected / 'models', model_dir_created=True)
    first = lifecycle.current_installation_id()
    original_source = update.SOURCE
    bootstrap_source = tmp_path / 'downloaded-updater'
    (bootstrap_source / 'scripts').mkdir(parents=True)
    shutil.copy2(original_source / 'scripts/update_launcher.mjs',
                 bootstrap_source / 'scripts/update_launcher.mjs')
    fake_source = tmp_path / 'app' / 'versions' / 'v0.2.0-aaaaaaaaaaaa' / 'source'
    def build_fixture(target, *_):
        assert target.parent.parent == tmp_path / 'app'
        (fake_source / 'frontend/bin').mkdir(parents=True)
        (fake_source / 'frontend/dist').mkdir(parents=True)
        (fake_source / 'scripts').mkdir()
        shutil.copy2(original_source / 'frontend/bin/liquid-agent.mjs', fake_source / 'frontend/bin/liquid-agent.mjs')
        shutil.copy2(original_source / 'scripts/update_launcher.mjs', fake_source / 'scripts/update_launcher.mjs')
        (fake_source / 'frontend/dist/index.html').write_text('ready')
        return fake_source, Path(sys.executable)
    monkeypatch.setattr(update, 'latest_release', lambda: {
        'version': '0.2.0', 'tag': 'v0.2.0', 'url': 'https://github.com/example/release'})
    monkeypatch.setattr(update, '_release_commit', lambda _: 'a' * 40)
    monkeypatch.setattr(update, '_app_root', lambda: tmp_path / 'app')
    monkeypatch.setattr(update, '_build_version', build_fixture)
    monkeypatch.setattr(update, 'current_version', lambda: '0.1.0')
    monkeypatch.setattr(update, 'SOURCE', bootstrap_source)
    monkeypatch.setenv('LIQUID_AGENT_UPDATE_BOOTSTRAP', '1')

    assert update.update() == 0
    receipt = json.loads((commands / lifecycle.RECEIPT).read_text())
    assert receipt['repo_root'] == str(fake_source)
    assert receipt['installation_id'] == first
    assert receipt['legacy_install'] == {'repo_root': str(original_source), 'python': os.path.abspath(sys.executable)}
    assert receipt['model_dirs'][0]['owner_repo_root'] == str(original_source)
    assert (selected / 'credentials' / 'encrypted-key-test').read_text() == 'ciphertext'
    assert (selected / 'memory' / 'preference-test').read_text() == 'Remember this'
    assert (selected / 'models' / 'blobs' / 'model-test').read_text() == 'weights'
    command = commands / ('liquid-agent.cmd' if os.name == 'nt' else 'liquid-agent')
    launched = subprocess.run([str(command), '--help'],
                              capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=15)
    assert launched.returncode == 0, launched.stderr
    assert 'liquid-agent update' in launched.stdout

    monkeypatch.delenv('LIQUID_AGENT_UPDATE_BOOTSTRAP')
    monkeypatch.setattr(update, 'SOURCE', fake_source)
    monkeypatch.setattr(lifecycle, 'ROOT', fake_source)
    assert update.rollback() == 0
    restored = json.loads((commands / lifecycle.RECEIPT).read_text())
    assert restored['repo_root'] == str(original_source)
    assert restored['installation_id'] == first
    assert (selected / 'models' / 'blobs' / 'model-test').read_text() == 'weights'
    monkeypatch.setattr(lifecycle, 'ROOT', original_source)
    assert restored['model_dirs'][0]['owner_repo_root'] == str(original_source)


@posix_only
def test_managed_uninstall_removes_app_versions_but_preserves_user_data(tmp_path, monkeypatch, capsys):
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: home))
    commands = tmp_path / 'commands'
    commands.mkdir()
    selected = tmp_path / 'user-data'
    monkeypatch.setenv('LIQUID_AGENT_USER_DATA_DIR', str(selected))
    monkeypatch.setenv('LIQUID_AGENT_GLOBAL_BIN', str(commands))
    for name in ('liquid-agent-launch.mjs', *lifecycle.ALIASES):
        (commands / name).write_text(name)
    user_storage.initialize()
    (selected / 'credentials' / 'keep').write_text('encrypted')
    (selected / 'models' / 'blobs').mkdir()
    (selected / 'models' / 'blobs' / 'keep').write_text('weights')
    lifecycle.record_installation(commands, python=Path(os.path.abspath(sys.executable)),
                                  registered_profiles=[], path_registered=False,
                                  model_dir=selected / 'models', model_dir_created=True)
    receipt_path = commands / lifecycle.RECEIPT
    receipt = lifecycle._read_json(receipt_path)
    app_root = home / '.local/share/liquid-agent/app'
    (app_root / 'versions/v0.2.0/source').mkdir(parents=True)
    (app_root / 'versions/v0.2.0/source/app.py').write_text('released code')
    lifecycle._atomic_json(app_root / update.APP_MARKER, {
        'installation_id': receipt['installation_id'], 'command_dir': str(commands)})
    managed_source = app_root / 'versions/v0.2.0/source'
    receipt['repo_root'] = str(managed_source)
    receipt['managed_app_root'] = str(app_root)
    lifecycle._atomic_json(receipt_path, receipt)
    monkeypatch.setattr(lifecycle, '_installed_from_expected_root', lambda: False)
    monkeypatch.setattr(lifecycle, 'ROOT', managed_source)

    assert lifecycle.uninstall(['--commands-dir', str(commands), '--dry-run', '--purge-models']) == 0
    assert str(app_root) in capsys.readouterr().out
    assert lifecycle.uninstall(['--commands-dir', str(commands), '--yes']) == 0
    assert not app_root.exists()
    assert (selected / 'credentials' / 'keep').read_text() == 'encrypted'
    assert (selected / 'models' / 'blobs' / 'keep').read_text() == 'weights'
