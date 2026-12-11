"""Windows must let the active batch file exit before removing it."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import time

import pytest

from liquidbiopsy_agent import install_lifecycle as lifecycle


@pytest.mark.skipif(os.name != 'nt', reason='Windows batch-file lifecycle')
def test_deferred_cleanup_removes_owned_commands_and_managed_version(tmp_path):
    commands = tmp_path / 'bin'
    commands.mkdir()
    command = commands / 'liquid-agent.cmd'
    command.write_text('@echo off\n')
    digest = hashlib.sha256(command.read_bytes()).hexdigest()
    app = tmp_path / 'app'
    app.mkdir()
    (app / 'owned.txt').write_text('version')
    marker = app / '.liquid-agent-app.json'
    marker.write_text(json.dumps({'installation_id': 'test-install', 'command_dir': str(commands)}))

    lifecycle._defer_windows_cleanup(commands, [(command, digest)], app, 'test-install')
    for _ in range(100):
        if not commands.exists() and not app.exists():
            break
        time.sleep(0.1)
    assert not commands.exists()
    assert not app.exists()
