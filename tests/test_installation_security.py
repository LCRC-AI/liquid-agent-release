import base64
import importlib.util
import json
import os
import re
import subprocess
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from liquidbiopsy_agent.agent import llm, local_models
from liquidbiopsy_agent import hf_gguf, local_setup, user_storage


def installer():
    spec = importlib.util.spec_from_file_location('install', Path(__file__).parents[1] / 'scripts/install.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_install_requires_explicit_user_data_directory_before_any_changes(tmp_path):
    with pytest.raises(SystemExit) as error:
        installer().arguments(['local'])
    assert error.value.code == 2
    selected = tmp_path / 'user data with spaces'
    args = installer().arguments(['--user-data-dir', str(selected), 'local'])
    assert args.local and args.directory == str(selected / 'models')
    assert not installer().arguments(['--user-data-dir', str(selected)]).local
    with pytest.raises(SystemExit):
        installer().arguments(['--user-data-dir', str(selected), 'local', str(tmp_path / 'other models')])


def test_selected_user_data_layout_keeps_credentials_memory_and_models_together(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent import task_memory, skills
    from liquidbiopsy_agent.agent.task_storage import task_state_root
    selected = tmp_path / 'Private Agent Data'
    monkeypatch.setenv('LIQUID_AGENT_USER_DATA_DIR', str(selected))
    paths = user_storage.initialize()
    assert {Path(value).relative_to(selected).parts[0] for key, value in paths.items()
            if key != 'configuration'} == {'credentials', 'memory', 'skills', 'tasks', 'models', 'behavior-learning'}
    assert llm.get_saved_llm_config_path() == selected / 'credentials' / 'llm_config.json'
    assert local_models.config_path() == selected / 'local_models.json'
    assert task_memory.user_memory_root() == selected / 'memory'
    assert skills.get_user_skill_root() == selected / 'skills'
    assert task_state_root() == selected / 'tasks'
    for name in ('credentials', 'memory', 'skills', 'tasks', 'models'):
        with pytest.raises(ValueError, match='Private'):
            user_storage.reject_private_source(selected / name)
    task_memory.remember_user('report-language', '可用中文回答', '可用中文回答', '可用中文回答')
    assert task_memory.user_memories()[0]['value'] == '可用中文回答'


def test_conflicting_user_data_marker_blocks_install_before_mutation(tmp_path):
    selected = tmp_path / 'user-data'
    selected.mkdir()
    (selected / '.liquid-agent-user-data.json').write_text('{"schema_version": 1, "path": "/another/user"}')
    with pytest.raises(SystemExit) as error:
        installer().arguments(['--user-data-dir', str(selected)])
    assert error.value.code == 2


def test_model_storage_symlink_is_rejected_before_install(tmp_path):
    selected = tmp_path / 'user-data'
    selected.mkdir()
    outside = tmp_path / 'outside'
    outside.mkdir()
    (selected / 'models').symlink_to(outside, target_is_directory=True)
    with pytest.raises(SystemExit) as error:
        installer().arguments(['--user-data-dir', str(selected), 'local'])
    assert error.value.code == 2


def test_installed_launcher_refuses_missing_user_data_directory(tmp_path, monkeypatch):
    selected = tmp_path / 'private-data'
    monkeypatch.setenv('LIQUID_AGENT_USER_DATA_DIR', str(selected))
    monkeypatch.setenv('LIQUID_AGENT_INSTALLED_USER_DATA', '1')
    with pytest.raises(FileNotFoundError, match='unavailable'):
        user_storage.config_root()
    selected.mkdir()
    (selected / '.liquid-agent-user-data.json').write_text(json.dumps({'schema_version': 1, 'path': str(selected)}))
    assert user_storage.config_root() == selected
    (selected / '.liquid-agent-user-data.json').unlink()
    with pytest.raises(FileNotFoundError, match='unavailable'):
        user_storage.config_root()


@pytest.mark.skipif(os.name != 'nt', reason='Windows drive-root path parsing')
def test_windows_direct_child_of_drive_is_dedicated_user_data_directory():
    args = installer().arguments(['--user-data-dir', r'D:\Liquid Agent Data'])
    assert args.user_data_dir == r'D:\Liquid Agent Data'


def test_installer_runs_pip_outside_checkout_without_source_pythonpath(monkeypatch):
    module = installer()
    calls = []
    monkeypatch.setattr(module.subprocess, 'run', lambda *args, **kwargs: calls.append((args, kwargs)))
    module.run(['/selected/python', '-m', 'pip', 'install', '-e', str(module.ROOT)],
               {'PYTHONPATH': str(module.ROOT / 'src'), 'PATH': '/selected/bin'})
    assert calls[0][1]['cwd'] != str(module.ROOT)
    assert 'PYTHONPATH' not in calls[0][1]['env']
    assert calls[0][1]['env']['PATH'] == '/selected/bin'


@pytest.mark.parametrize('fail', [False, True])
def test_windows_pip_uses_short_private_temp_and_cleans_it(tmp_path, monkeypatch, fail):
    from liquidbiopsy_agent import install_lifecycle as lifecycle
    profile = tmp_path / 'Account'
    long_temp = profile / 'AppData/Local/Temp'
    long_temp.mkdir(parents=True)
    monkeypatch.setattr(lifecycle.sys, 'platform', 'win32')
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: profile))
    monkeypatch.setattr(lifecycle.tempfile, 'gettempdir', lambda: str(long_temp))
    original = {'TEMP': str(long_temp), 'PYTHONPATH': 'old checkout'}
    def pip(args, *, env, cwd, check):
        path = Path(cwd)
        assert path.is_dir() and path.parent == profile
        assert env['TMP'] == env['TEMP'] == env['TMPDIR'] == cwd
        assert 'PYTHONPATH' not in env and check
        (path / 'wheel-in-progress').write_bytes(b'fixture')
        if fail:
            raise subprocess.CalledProcessError(1, args)
    monkeypatch.setattr(lifecycle.subprocess, 'run', pip)
    command = ['python', '-m', 'pip', 'install', '-e', 'project']
    if fail:
        with pytest.raises(subprocess.CalledProcessError):
            lifecycle.run_pip_install(command, original)
    else:
        lifecycle.run_pip_install(command, original)
    assert list(profile.iterdir()) == [profile / 'AppData']
    assert original == {'TEMP': str(long_temp), 'PYTHONPATH': 'old checkout'}


def assert_private_permissions(path: Path) -> None:
    if os.name != 'nt':
        assert path.stat().st_mode & 0o077 == 0
        assert path.parent.stat().st_mode & 0o077 == 0
        return

    # Request only the DACL on each object, including the actual credential file.
    script = """
$ErrorActionPreference = 'Stop'
$access = [System.Security.AccessControl.AccessControlSections]::Access
$filePath = $env:LIQUID_TEST_CONFIG_FILE
$dirPath = [System.IO.Path]::GetDirectoryName($filePath)
$dirAcl = [System.IO.Directory]::GetAccessControl($dirPath, $access)
$fileAcl = [System.IO.File]::GetAccessControl($filePath, $access)
[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$dirAcl.GetSecurityDescriptorSddlForm($access)
$fileAcl.GetSecurityDescriptorSddlForm($access)
"""
    encoded = base64.b64encode(script.encode('utf-16le')).decode('ascii')
    result = subprocess.run(
        ['powershell.exe', '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded],
        env={**os.environ, 'LIQUID_TEST_CONFIG_FILE': str(path)},
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    current_sid, directory_sddl, file_sddl = result.stdout.strip().splitlines()
    assert current_sid.startswith('S-1-'), current_sid
    assert 'P' in directory_sddl.split('(', 1)[0], directory_sddl
    for descriptor in (directory_sddl, file_sddl):
        assert descriptor.startswith('D:'), descriptor
        principals = set()
        for entry in re.findall(r'\(([^()]*)\)', descriptor):
            kind, _inheritance, rights, object_guid, inherited_guid, sid = entry.split(';')
            assert (kind, object_guid, inherited_guid) == ('A', '', ''), entry
            # FA is the SDDL abbreviation for FILE_ALL_ACCESS (0x1f01ff).
            assert rights.lower() in ('fa', '0x1f01ff'), entry
            if sid == 'SY':
                sid = 'S-1-5-18'
            elif sid == 'LA' and current_sid.endswith('-500'):
                sid = current_sid
            principals.add(sid)
        assert principals == {current_sid, 'S-1-5-18'}, descriptor


def test_cloud_and_local_keys_encrypted_and_switchable(tmp_path):
    llm.save_llm_settings({'provider': 'openai', 'model': 'auto', 'api_key': 'private-cloud-value'})
    local_models.save_profile({'id': 'private', 'model': 'test', 'api_key': 'private-local-value'})
    llm.save_llm_settings({'provider': 'local', 'model': 'private'})
    assert llm.get_saved_provider_settings('openai')['api_key'] == 'private-cloud-value'
    assert local_models.get_profile('private')['api_key'] == 'private-local-value'
    for path in (llm.get_saved_llm_config_path(), local_models.config_path()):
        assert 'private-cloud-value' not in path.read_text()
        assert 'private-local-value' not in path.read_text()
        assert 'api_key_encrypted' in path.read_text()
        assert_private_permissions(path)
    llm.save_llm_settings({'provider': 'openai', 'model': 'auto'})
    assert llm.load_saved_llm_settings()['active_provider'] == 'openai'


def test_wrong_vault_key_fails_closed_preserving_ciphertext(monkeypatch):
    llm.save_llm_settings({'provider': 'openai', 'api_key': 'secret-value'})
    before = llm.get_saved_llm_config_path().read_bytes()
    monkeypatch.setenv('LIQUID_AGENT_VAULT_KEY', Fernet.generate_key().decode())
    with pytest.raises(ValueError, match='cannot be decrypted'):
        llm.load_saved_llm_settings()
    assert llm.get_saved_llm_config_path().read_bytes() == before


def test_credential_subfolder_migrates_previous_saved_key_without_plaintext():
    path = llm.get_saved_llm_config_path()
    assert path.parent.name == 'credentials'
    llm.save_llm_settings({'provider': 'openai', 'model': 'auto', 'api_key': 'migration-secret'})
    ciphertext = path.read_bytes()
    legacy = path.parent.parent / path.name
    path.replace(legacy)

    loaded = llm.load_saved_llm_settings()

    assert loaded['providers']['openai']['api_key'] == 'migration-secret'
    assert path.is_file() and not legacy.exists()
    assert b'migration-secret' not in path.read_bytes()
    assert b'api_key_encrypted' in ciphertext
    assert_private_permissions(path)


def test_corrupt_legacy_credential_file_is_preserved():
    path = llm.get_saved_llm_config_path()
    legacy = path.parent.parent / path.name
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text('{broken', encoding='utf-8')
    with pytest.raises(ValueError, match='unreadable'):
        llm.load_saved_llm_settings()
    assert legacy.read_text(encoding='utf-8') == '{broken'
    assert not path.exists()


def test_plaintext_migration_keeps_provider_pins():
    path = llm.get_saved_llm_config_path()
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({'schema_version': 3, 'active_provider': 'openai',
                                'providers': {'openai': {'provider': 'openai', 'model': 'auto', 'api_key': 'legacy-secret'}}}))
    assert llm.get_saved_provider_settings('openai')['api_key'] == 'legacy-secret'
    assert 'legacy-secret' not in path.read_text()


def test_initialization_and_sources_keep_private_stores_outside_dataset(tmp_path):
    paths = user_storage.initialize()
    assert all(Path(p).is_dir() for p in paths.values())
    assert not (Path(paths['configuration']) / 'task-storage-location.json').exists()
    for key in ('memory', 'skills', 'credentials', 'configuration'):
        with pytest.raises(ValueError, match='Private'):
            user_storage.reject_private_source(Path(paths[key]))
    user_storage.reject_private_source(tmp_path / 'cohort')


def test_menu_selection_checks_capacity_and_does_not_guess():
    answers = iter(['', '999', '4'])
    selected = hf_gguf.choose(input_fn=lambda _: next(answers), output=lambda _: None)
    assert selected['model'] == local_setup.MUSE_MODEL
    assert selected['vision'] and selected['context_tokens'] >= 65536
    assert hf_gguf.catalog() == []  # Retired text-only GGUF entries.
    hw = {'memory_gib': 8, 'available_gib': 5, 'runtime_supported': True, 'gpus': []}
    row = local_setup.make_plan(hw, [selected], disk_free_gib=100)['models'][0]
    assert not row['eligible']
    with pytest.raises(ValueError, match='reviewed'):
        local_setup.model_spec({**selected, 'hf_file': '../../escape'})


def test_download_checksum_mismatch_leaves_no_importable_model(tmp_path, monkeypatch):
    import httpx
    original = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda **kwargs: original(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=b'bad')), **kwargs))
    with pytest.raises(ValueError, match='checksum'):
        hf_gguf.download({'hf_repo':'Test/Fixture','revision':'a'*40,'hf_file':'test.gguf', 'download_bytes':4, 'sha256':'0'*64}, tmp_path, progress=lambda _: None)
    assert not list(tmp_path.rglob('*.gguf')) and not list(tmp_path.rglob('*.partial'))


def test_default_model_context_excludes_private_global_memory(monkeypatch):
    from liquidbiopsy_agent.agent import task_memory, skills
    monkeypatch.setattr(task_memory, 'task_memory', lambda _: {})
    monkeypatch.setattr(task_memory, 'link_manifest', lambda _: {})
    monkeypatch.setattr(task_memory, 'user_memories', lambda **_: [{
        'key':'format','value':'PRIVATE_PREFERENCE_SENTINEL','kind':'workflow','scope':'global',
        'retention':'durable','updated_at':'2026-09-24','last_confirmed_at':'2026-09-24'}])
    assert 'PRIVATE_PREFERENCE_SENTINEL' not in json.dumps(task_memory.memory_context('test'))
    assert 'PRIVATE_PREFERENCE_SENTINEL' in json.dumps(task_memory.memory_context('test', include_user=True))
    skills.remember_user_preference('PRIVATE_SKILL_SENTINEL')
    assert 'PRIVATE_SKILL_SENTINEL' not in skills.get_skill_context(query='PRIVATE_SKILL_SENTINEL')
    assert 'PRIVATE_SKILL_SENTINEL' in skills.get_skill_context(query='PRIVATE_SKILL_SENTINEL', include_user=True)


def test_hf_runtime_installs_into_selected_python(monkeypatch, tmp_path):
    import sys
    from types import SimpleNamespace
    from liquidbiopsy_agent import hf_local
    commands = []
    def run(args, **kwargs):
        commands.append(args)
        return SimpleNamespace(returncode=0, stdout=hf_local.TRANSFORMERS_VERSION)
    monkeypatch.setattr(hf_local.subprocess, 'run', run)
    assert hf_local.prepare_runtime(tmp_path, install=True) == Path(sys.executable).absolute()
    assert commands[0][:4] == [str(Path(sys.executable).absolute()), '-m', 'pip', 'install']
    assert not (tmp_path / 'runtime').exists()


def test_fresh_web_and_dataset_intake_without_optional_torch():
    import subprocess
    import sys
    from liquidbiopsy_agent.demo_readiness import _WEB_SMOKE_JOB_TIMEOUT_SECONDS

    script = '''
import sys, importlib.abc, json
class NoOptionalModels(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'torch', 'transformers'}:
            raise ModuleNotFoundError('Optional model dependency is not installed: ' + fullname)
sys.meta_path.insert(0, NoOptionalModels())
from liquidbiopsy_agent.demo_readiness import _web_backend_smoke_report
report = _web_backend_smoke_report()
print(json.dumps(report))
assert report['status'] == 'ok', report
'''
    # The worker has its own full timeout after imports, session setup and scanning.
    # Allow the remaining API checks and shutdown to finish and report their results.
    timeout = _WEB_SMOKE_JOB_TIMEOUT_SECONDS + 120
    result = subprocess.run([sys.executable, '-c', script], capture_output=True, text=True, timeout=timeout)
    assert result.returncode == 0, result.stdout + result.stderr


def test_web_task_disk_does_not_change_other_tasks_or_global_storage(tmp_path):
    from liquidbiopsy_agent.web.session_service import SessionService
    from liquidbiopsy_agent.agent.task_storage import task_state_root
    sessions = SessionService()
    initial_root = os.environ['LIQUID_BIOPSY_DATA_ROOT']
    storage = task_state_root()
    first = sessions.create(data_root=str(tmp_path / 'disk-one'))
    second = sessions.create(data_root=str(tmp_path / 'disk-two'))
    third = sessions.create(data_root=None)
    assert sessions.to_response_dict(first)['data_root'].endswith('disk-one')
    assert sessions.to_response_dict(second)['data_root'].endswith('disk-two')
    assert third.data_root == initial_root
    assert os.environ['LIQUID_BIOPSY_DATA_ROOT'] == initial_root
    assert task_state_root() == storage
    assert not first.data_sources and not second.data_sources and not third.data_sources


def test_corrupt_provider_config_is_preserved_on_save():
    path = llm.get_saved_llm_config_path()
    path.parent.mkdir(parents=True)
    path.write_text('{broken json')
    with pytest.raises(ValueError, match='preserved'):
        llm.save_llm_settings({'provider': 'openai', 'api_key': 'new-secret'})
    assert path.read_text() == '{broken json'
