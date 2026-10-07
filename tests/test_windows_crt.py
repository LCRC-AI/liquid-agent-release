"""Real Windows version/header fixtures; never execute an application binary."""
from pathlib import Path
import copy
import importlib
import json
import os
import shutil
import struct
import sys

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'scripts/release'))
CRT = importlib.import_module('windows_crt')
COMPILER = importlib.import_module('compiler_output')
from fixture_paths import directory_link

_INPUTS = ('LCRC_TEST_WINDOWS_CRT_EVIDENCE', 'LCRC_TEST_WINDOWS_CRT_COMPILER', 'LCRC_TEST_WINDOWS_CRT_NOTICES')
if os.name != 'nt' or not all(os.environ.get(name) for name in _INPUTS):
    pytest.skip('Requires explicit reviewed native Windows CRT test inputs.', allow_module_level=True)
REAL_EVIDENCE = Path(os.environ[_INPUTS[0]])
REAL_PROFILE = json.loads(REAL_EVIDENCE.read_text(encoding='utf-8'))
REAL_CL = Path(os.environ[_INPUTS[1]])
REAL_NOTICES = Path(os.environ[_INPUTS[2]])


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    work = tmp_path / 'work'
    dist = work / 'nuitka/entry.dist'
    build = work / 'nuitka/entry.build'
    metadata = tmp_path / 'metadata'
    resources = tmp_path / 'resources'
    native = resources / 'native'
    notices = tmp_path / 'notices'
    source = tmp_path / 'VS/VC/Redist/MSVC/14.44.35112/x64/Microsoft.VC143.CRT'
    for path in (dist, build, metadata, native, notices, source):
        path.mkdir(parents=True)
    compiler = tmp_path / 'VS/VC/Tools/MSVC/14.44.35207/bin/Hostx64/x64/cl.exe'
    compiler.parent.mkdir(parents=True)
    shutil.copy2(REAL_CL, compiler)
    profile = copy.deepcopy(REAL_PROFILE)
    for row in profile['replacement_candidates']:
        name = Path(row['target_relative_path']).name
        shutil.copy2(Path(row['replacement_original_path']), source / name)
        shutil.copy2(Path(row['resolved_original_source_path']), dist / name)
        shutil.copy2(dist / name, native / name)
        row['replacement_original_path'] = str(source / name)
    license_files = {}
    for row in profile['license_binding']['original_files']:
        shutil.copy2(REAL_NOTICES / row['file'], notices / row['file'])
        license_files[row['file']] = {'sha256': row['sha256']}
    (notices / 'native-runtime-notices.json').write_text(json.dumps({'license_files': license_files}))
    # Explicitly synthetic owned executable and C fixture, never executed.
    data = bytearray(90)
    data[:2] = b'MZ'
    struct.pack_into('<I', data, 60, 64)
    data[64:68] = b'PE\0\0'
    struct.pack_into('<H', data, 68, 0x8664)
    struct.pack_into('<H', data, 88, 0x20B)
    (dist / 'liquid-agent.exe').write_bytes(data)
    (build / 'module.fixture.c').write_text('Synthetic ownership fixture; never compile.\n')
    (metadata / 'compile-command.json').write_text(json.dumps(['synthetic-python', '-m', 'nuitka', '--msvc=latest']))
    (metadata / 'compile-source-fingerprint.json').write_text(json.dumps({'compilation_inputs_sha256': 'f' * 64}))
    dlls = ''.join(f'<included_dll name="{name}" dest_path="{name}" source_path="${{sys.real_prefix}}\\{name}" ignored="no" />' for name in sorted(CRT.SHARED_NAMES))
    (metadata / 'nuitka-report.xml').write_text('<nuitka mode="standalone" completion="yes"><scons_environment c_compiler="MSVC" />' + dlls + '</nuitka>')
    evidence = tmp_path / 'reviewed-test-inputs.json'
    evidence.write_text(json.dumps(profile))
    # Test-specific source paths are independently pinned before mutations;
    # the production allowlist stays the exact separately reviewed receipt.
    monkeypatch.setattr(CRT, 'REVIEWED_INPUT_SHA256', COMPILER.digest(evidence))
    marker = COMPILER.record_compiler_output(work, dist, metadata)
    return {'work': work, 'dist': dist, 'root': resources, 'metadata_dir': metadata, 'native_notices_dir': notices, 'source_dir': source, 'evidence': evidence, 'target': 'windows-x64', 'marker': marker, 'profile': profile}


def run(f):
    return CRT.normalize_windows_shared_crt(**{key: f[key] for key in ('source_dir', 'evidence', 'dist', 'root', 'metadata_dir', 'native_notices_dir', 'target')})


def unchanged(f):
    for row in f['profile']['replacement_candidates']:
        name = Path(row['target_relative_path']).name
        assert COMPILER.digest(f['root'] / 'native' / name) == row['original_sha256']


def test_exact_actual_pe_versions_and_two_copy_only_preservation(fixture):
    f = fixture
    private = f['root'] / 'native/numpy.libs/private-hashed-msvcp140.dll'
    private.parent.mkdir()
    private.write_bytes(b'Private wheel fixture remains byte-identical.\n')
    private_hash = COMPILER.digest(private)
    marker = COMPILER.digest(f['work'] / 'nuitka' / COMPILER.MARKER)
    metadata = {p.name: COMPILER.digest(p) for p in f['metadata_dir'].iterdir()}
    result = run(f)
    assert result['compiler']['file_version'] == '19.44.35229.0'
    assert result['compiler']['minimum_crt_version'] == [14, 44]
    for row in result['replacements']:
        copied = f['root'] / row['runtime_path']
        assert CRT.file_version(copied) == (14, 44, 35211, 0)
        CRT.pe_amd64(copied)
        assert COMPILER.digest(copied) == row['replacement_sha256']
        assert COMPILER.digest(Path(row['old_dist_path'])) == row['old_sha256']
    assert COMPILER.digest(private) == private_hash
    assert COMPILER.digest(f['work'] / 'nuitka' / COMPILER.MARKER) == marker
    assert all(COMPILER.digest(f['metadata_dir'] / name) == value for name, value in metadata.items())
    assert json.loads((f['root'] / 'windows-crt-replacement.json').read_text()) == result
    assert Path(result['external_build_report']).read_bytes() == (f['root'] / 'windows-crt-replacement.json').read_bytes()
    assert not list((f['root'] / 'native').glob('*.crt-staging-*'))
    assert result['accepted_runtime_claimed'] is False


@pytest.mark.parametrize('mutation', ['profile', 'source-hash', 'copied-hash', 'dist-hash', 'metadata', 'missing-notice', 'changed-notice', 'marker'])
def test_all_bad_inputs_refuse_before_any_shared_mutation(fixture, mutation):
    f = fixture
    if mutation == 'profile':
        with f['evidence'].open('a') as stream:
            stream.write('\n')
    elif mutation == 'source-hash':
        with (f['source_dir'] / 'vcruntime140_1.dll').open('ab') as stream:
            stream.write(b'changed')
    elif mutation == 'copied-hash':
        with (f['root'] / 'native/vcruntime140_1.dll').open('ab') as stream:
            stream.write(b'changed')
    elif mutation == 'dist-hash':
        with (f['dist'] / 'vcruntime140_1.dll').open('ab') as stream:
            stream.write(b'changed')
    elif mutation == 'metadata':
        with (f['metadata_dir'] / 'nuitka-report.xml').open('a') as stream:
            stream.write('\n')
    elif mutation == 'missing-notice':
        (f['native_notices_dir'] / 'native-runtime-notices.json').write_text('{"license_files":{}}')
    elif mutation == 'changed-notice':
        with (f['native_notices_dir'] / f['profile']['license_binding']['original_files'][0]['file']).open('a') as stream:
            stream.write('changed')
    elif mutation == 'marker':
        p = f['work'] / 'nuitka' / COMPILER.MARKER
        record = json.loads(p.read_text())
        record['project']['cache_key'] = 'unowned'
        p.write_text(json.dumps(record))
    before = {name: COMPILER.digest(f['root'] / 'native' / name) for name in CRT.SHARED_NAMES}
    with pytest.raises((ValueError, OSError)):
        run(f)
    assert all(COMPILER.digest(f['root'] / 'native' / name) == digest for name, digest in before.items())
    assert not (f['root'] / 'windows-crt-replacement.json').exists()


def test_new_compilation_xml_does_not_need_historical_first_xml_hash(fixture):
    f = fixture
    assert COMPILER.digest(f['metadata_dir'] / 'nuitka-report.xml') != f['profile']['first_build_evidence']['nuitka_report_sha256']
    result = run(f)
    assert result['original_nuitka_report']['sha256'] == COMPILER.digest(f['metadata_dir'] / 'nuitka-report.xml')


def test_newer_actual_compiler_floor_rejects_reviewed_older_crt(fixture, monkeypatch):
    actual = CRT.file_version
    monkeypatch.setattr(CRT, 'file_version', lambda path: (19, 50, 1, 0) if Path(path).name == 'cl.exe' else actual(path))
    with pytest.raises(ValueError, match='does not meet'):
        run(fixture)
    unchanged(fixture)


def test_actual_source_alias_refused_before_read_or_copy(fixture, tmp_path):
    link = tmp_path / 'source-link'
    directory_link(link, fixture['source_dir'])
    fixture['source_dir'] = link
    with pytest.raises(ValueError, match='reparse'):
        run(fixture)
    unchanged(fixture)


def test_wrong_native_target_and_non_pe_source_refused(fixture):
    fixture['target'] = 'windows-arm64'
    with pytest.raises(ValueError, match='Windows x64'):
        run(fixture)
    fixture['target'] = 'windows-x64'
    (fixture['source_dir'] / 'vcruntime140.dll').write_bytes(b'not a native DLL')
    with pytest.raises(ValueError, match='PE image'):
        run(fixture)
    unchanged(fixture)
