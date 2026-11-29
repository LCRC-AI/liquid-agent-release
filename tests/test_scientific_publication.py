from pathlib import Path
import hashlib
import json

import pytest

from liquidbiopsy_agent.analysis import publication


def stage(root):
    root.mkdir()
    (root / 'result.csv').write_text('feature,value\na,2.5\n')
    (root / '.complete.json').write_text(json.dumps({'engine':'owned_test'}))
    return root


def test_native_existing_empty_run_is_preserved(tmp_path):
    source = stage(tmp_path / 'stage')
    existing = tmp_path / 'existing'; existing.mkdir()
    with pytest.raises(OSError):
        publication.publish_new_directory(source, existing)
    assert source.is_dir() and not list(existing.iterdir())
    target = tmp_path / 'new'
    publication.publish_new_directory(source, target)
    assert not source.exists()
    complete = json.loads((target / '.complete.json').read_text())
    assert complete['artifact_sha256']['result.csv'] == hashlib.sha256((target / 'result.csv').read_bytes()).hexdigest()


@pytest.mark.parametrize('cancel', [False, True])
def test_fallback_completion_last_and_cancellation(tmp_path, monkeypatch, cancel):
    monkeypatch.setattr(publication, '_exclusive_rename', lambda *args: False)
    source = stage(tmp_path / 'stage'); target = tmp_path / 'new'
    observed = []
    def check():
        if target.exists():
            assert not (target / '.complete.json').exists()
            observed.append(True)
            if cancel:
                raise InterruptedError('real cooperative cancellation')
    if cancel:
        with pytest.raises(InterruptedError):
            publication.publish_new_directory(source, target, check)
        assert source.is_dir() and not target.exists()
    else:
        publication.publish_new_directory(source, target, check)
        assert (target / '.complete.json').is_file() and not source.exists()
    assert observed


def test_fallback_preserves_foreign_file_on_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(publication, '_exclusive_rename', lambda *args: False)
    source = stage(tmp_path / 'stage'); target = tmp_path / 'new'
    def check():
        if target.exists():
            (target / 'another-owner.txt').write_text('must remain')
            raise InterruptedError('cancel after exclusive reservation')
    with pytest.raises(InterruptedError):
        publication.publish_new_directory(source, target, check)
    assert (target / 'another-owner.txt').read_text() == 'must remain'
    assert not (target / '.complete.json').exists()


def test_tampered_reviewed_artifact_and_symlink_refused(tmp_path):
    source = stage(tmp_path / 'stage')
    (source / '.complete.json').write_text(json.dumps({'artifact_sha256':{'result.csv':'0'*64}}))
    with pytest.raises(RuntimeError, match='reviewed'):
        publication.publish_new_directory(source, tmp_path / 'new')
    (source / '.complete.json').write_text('{}')
    foreign = tmp_path / 'original.txt'; foreign.write_text('read-only original')
    (source / 'link').symlink_to(foreign)
    with pytest.raises(ValueError, match='regular'):
        publication.publish_new_directory(source, tmp_path / 'new')
    assert foreign.read_text() == 'read-only original'
