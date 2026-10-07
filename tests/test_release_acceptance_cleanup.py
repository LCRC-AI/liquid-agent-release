"""Native Windows cleanup fixtures only; no application or model is launched."""
from pathlib import Path
import importlib.util
import json
import os
import stat
import subprocess
import sys
from types import SimpleNamespace

import pytest

CANDIDATE = Path(__file__).resolve().parents[1] / 'scripts/release_acceptance.py'


@pytest.fixture
def acceptance():
    spec = importlib.util.spec_from_file_location('external_acceptance_cleanup_candidate', CANDIDATE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def owned_root(tmp_path, suffix='owned'):
    root = tmp_path / (('lra-' if os.name == 'nt' else 'liquid-release-acceptance-') + suffix)
    root.mkdir()
    return root


def junction(path, target):
    script = "New-Item -ItemType Junction -Path '" + str(path).replace("'", "''") + "' -Target '" + str(target).replace("'", "''") + "' -ErrorAction Stop | Out-Null"
    system = Path(os.environ['SYSTEMROOT']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    subprocess.run([str(system), '-NoProfile', '-NonInteractive', '-Command', script], check=True, capture_output=True)
    assert path.is_junction()


@pytest.mark.parametrize(('path', 'expected'), [
    ('D:\\owned\\file', '\\\\?\\D:\\owned\\file'),
    ('\\\\server\\share\\owned', '\\\\?\\UNC\\server\\share\\owned'),
    ('\\\\?\\D:\\owned\\file', '\\\\?\\D:\\owned\\file'),
])
def test_extended_path_keeps_native_absolute_identity(acceptance, path, expected):
    assert acceptance._windows_extended_cleanup_path(path) == expected


@pytest.mark.skipif(os.name != 'nt', reason='Native Windows long-path fixture')
def test_real_long_native_file_is_removed_using_extended_io_only(acceptance, tmp_path):
    root = owned_root(tmp_path)
    outside = tmp_path / 'protected-outside.txt'
    outside.write_bytes(b'outside original is protected')
    event = root / ('event-' + 'a' * 95) / ('memory-' + 'b' * 95) / ('c' * 64 + '.json')
    assert len(str(event)) > 300
    native = '\\\\?\\' + str(event)
    os.makedirs(os.path.dirname(native))
    with open(native, 'xb') as stream:
        stream.write(b'{"synthetic":true}')
    assert os.stat(native).st_size == 18
    try:
        os.stat(event)
    except FileNotFoundError as error:
        assert error.winerror == 3
    acceptance.remove_acceptance_temporary_data(root)
    assert not root.exists()
    assert outside.read_bytes() == b'outside original is protected'


@pytest.mark.skipif(os.name != 'nt', reason='Native Windows root verification')
def test_empty_owned_native_root_removed(acceptance, tmp_path):
    assert acceptance.acceptance_temporary_prefix() == 'lra-'
    root = owned_root(tmp_path)
    acceptance.remove_acceptance_temporary_data(root)
    assert not root.exists()
    for prefix in ('liquid-release-acceptance-', 'lra-', 'lwa-'):
        explicit = tmp_path / (prefix + 'explicit')
        explicit.mkdir()
        (explicit / 'synthetic.txt').write_bytes(b'original owned synthetic fixture')
        acceptance.remove_acceptance_temporary_data(explicit, expected_prefix=prefix)
        assert not explicit.exists()
    unknown = tmp_path / 'unknown-owned'
    unknown.mkdir()
    marker = unknown / 'original.txt'
    marker.write_bytes(b'unknown prefix root must remain')
    for prefix in ('unknown-', '', 'lra', 'lwa-child-'):
        with pytest.raises(AssertionError, match='fixed acceptance prefix'):
            acceptance.remove_acceptance_temporary_data(unknown, expected_prefix=prefix)
        assert marker.read_bytes() == b'unknown prefix root must remain'


@pytest.mark.skipif(os.name != 'nt', reason='Native Windows junction fixture')
def test_unknown_descendant_junction_refuses_before_any_deletion(acceptance, tmp_path):
    root = owned_root(tmp_path)
    ordinary = root / 'ordinary.txt'
    ordinary.write_bytes(b'original inside')
    protected = tmp_path / 'protected-target'
    protected.mkdir()
    original = protected / 'target.txt'
    original.write_bytes(b'target must survive')
    junction(root / 'unknown-descendant', protected)
    with pytest.raises(AssertionError, match='unknown reparse'):
        acceptance.remove_acceptance_temporary_data(root)
    assert ordinary.read_bytes() == b'original inside'
    assert original.read_bytes() == b'target must survive'
    assert (root / 'unknown-descendant').is_junction()


@pytest.mark.skipif(os.name != 'nt', reason='Native Windows root junction fixture')
def test_root_junction_preserves_original_target(acceptance, tmp_path):
    protected = tmp_path / 'protected-target'
    protected.mkdir()
    original = protected / 'original.txt'
    original.write_bytes(b'root target remains')
    root = tmp_path / 'lra-root-alias'
    junction(root, protected)
    with pytest.raises(AssertionError, match='reparse ancestor'):
        acceptance.remove_acceptance_temporary_data(root)
    assert root.is_junction() and original.read_bytes() == b'root target remains'


@pytest.mark.skipif(os.name != 'nt', reason='Native Windows ancestor junction fixture')
def test_ancestor_junction_preserves_actual_owned_root(acceptance, tmp_path):
    protected = tmp_path / 'protected-target'
    protected.mkdir()
    actual = owned_root(protected)
    marker = actual / 'original.txt'
    marker.write_bytes(b'ancestor alias target remains')
    alias = tmp_path / 'ancestor-alias'
    junction(alias, protected)
    with pytest.raises(AssertionError, match='reparse ancestor'):
        acceptance.remove_acceptance_temporary_data(alias / actual.name)
    assert marker.read_bytes() == b'ancestor alias target remains'


@pytest.mark.skipif(os.name != 'nt', reason='Native Windows deletion boundary fixture')
@pytest.mark.parametrize('kind', ['relative', 'drive-root', 'wrong-prefix', 'file', 'missing'])
def test_nonowned_or_nonordinary_target_is_never_removed(acceptance, tmp_path, kind):
    sentinel = tmp_path / 'original.txt'
    sentinel.write_bytes(b'protected nearby original')
    if kind == 'relative':
        target = Path('lra-relative')
    elif kind == 'drive-root':
        target = Path(tmp_path.anchor)
    elif kind == 'wrong-prefix':
        target = tmp_path / 'not-acceptance-data'
        target.mkdir()
    elif kind == 'file':
        target = tmp_path / 'lra-file'
        target.write_bytes(b'ordinary file must stay')
    else:
        target = tmp_path / 'lra-missing'
    with pytest.raises((AssertionError, FileNotFoundError)):
        acceptance.remove_acceptance_temporary_data(target)
    assert sentinel.read_bytes() == b'protected nearby original'
    if kind in {'wrong-prefix', 'file'}:
        assert target.exists()


@pytest.mark.skipif(os.name != 'nt', reason='Native Windows readonly file failure')
def test_real_readonly_removal_failure_makes_passed_report_failed(acceptance, tmp_path):
    root = owned_root(tmp_path)
    target = root / 'read-only.txt'
    target.write_bytes(b'must not be ignored')
    target.chmod(stat.S_IREAD)
    report = {'status': 'passed'}
    acceptance.finish_acceptance_cleanup(report, None, root)
    assert report['status'] == 'failed'
    assert report['temporary_data_removed'] is False
    assert report['agent_owned_services_stopped'] is True
    assert 'PermissionError' in report['cleanup_error']
    assert target.read_bytes() == b'must not be ignored'
    target.chmod(stat.S_IREAD | stat.S_IWRITE)


@pytest.mark.skipif(os.name != 'nt', reason='Native Windows root-presence final check')
def test_rmtree_return_without_removal_is_not_passed(acceptance, tmp_path, monkeypatch):
    root = owned_root(tmp_path)
    monkeypatch.setattr(acceptance.shutil, 'rmtree', lambda path: None)
    report = {'status': 'passed'}
    acceptance.finish_acceptance_cleanup(report, None, root)
    assert root.exists()
    assert report['status'] == 'failed' and report['temporary_data_removed'] is False
    assert 'still exists' in report['cleanup_error']


def test_service_stop_failure_preserves_scratch_and_cannot_pass(acceptance, tmp_path, monkeypatch):
    root = owned_root(tmp_path)
    marker = root / 'original.txt'
    marker.write_bytes(b'owned original remains')
    def failure(process):
        raise OSError('synthetic service stop failure')
    monkeypatch.setattr(acceptance, 'stop_process', failure)
    report = {'status': 'passed'}
    acceptance.finish_acceptance_cleanup(report, object(), root)
    assert report['status'] == 'failed'
    assert report['temporary_data_removed'] is False and report['agent_owned_services_stopped'] is False
    assert marker.read_bytes() == b'owned original remains'


def test_file_not_found_error_in_removal_is_not_ignored(acceptance, tmp_path, monkeypatch):
    root = owned_root(tmp_path)
    def failure(path):
        raise FileNotFoundError(3, 'synthetic native file-removal failure')
    monkeypatch.setattr(acceptance, 'remove_acceptance_temporary_data', failure)
    report = {'status': 'passed'}
    acceptance.finish_acceptance_cleanup(report, None, root)
    assert root.exists() and report['status'] == 'failed'
    assert report['temporary_data_removed'] is False and 'FileNotFoundError' in report['cleanup_error']


def test_main_cleanup_failure_writes_fresh_failed_report(acceptance, tmp_path, monkeypatch):
    root = owned_root(tmp_path)
    report_path = tmp_path / 'fresh-report.json'
    report_path.write_text('{"status":"passed","temporary_data_removed":true}')
    created = []
    def create(**kwargs):
        created.append(kwargs['prefix'])
        return str(root)
    monkeypatch.setattr(acceptance.tempfile, 'mkdtemp', create)
    def inspection_failure(binary, resources):
        raise AssertionError('synthetic no-runtime inspection failure')
    monkeypatch.setattr(acceptance, 'inspect_resources', inspection_failure)
    def cleanup_failure(path):
        raise PermissionError('synthetic owned cleanup failure')
    monkeypatch.setattr(acceptance, 'remove_acceptance_temporary_data', cleanup_failure)
    monkeypatch.setattr(sys, 'argv', ['release_acceptance.py', '--binary', str(tmp_path / 'no-execution.exe'), '--resources', str(tmp_path), '--report', str(report_path)])
    assert acceptance.main() == 1
    assert created == ['lra-' if os.name == 'nt' else 'liquid-release-acceptance-']
    report = json.loads(report_path.read_text())
    assert report['status'] == 'failed' and report['temporary_data_removed'] is False
    assert 'synthetic owned cleanup failure' in report['cleanup_error']
    assert 'synthetic no-runtime inspection failure' in report['error']
    assert report['model_generation_requests_sent'] == 0 and root.exists()


def test_posix_branch_passes_original_path_to_original_rmtree(acceptance, tmp_path, monkeypatch):
    root = owned_root(tmp_path)
    calls = []
    monkeypatch.setattr(acceptance, 'os', SimpleNamespace(name='posix'))
    assert acceptance.acceptance_temporary_prefix() == 'liquid-release-acceptance-'
    monkeypatch.setattr(acceptance.shutil, 'rmtree', lambda path: calls.append(path))
    acceptance.remove_acceptance_temporary_data(root)
    assert calls == [root] and calls[0] is root


def test_successful_cleanup_report_matches_actual_removed_root(acceptance, tmp_path):
    root = owned_root(tmp_path)
    (root / 'synthetic.json').write_bytes(b'{"synthetic":true}')
    report = {'status': 'passed'}
    acceptance.finish_acceptance_cleanup(report, None, root)
    assert not root.exists() and report == {'status': 'passed', 'temporary_data_removed': True, 'agent_owned_services_stopped': True}
