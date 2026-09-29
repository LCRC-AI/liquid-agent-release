import importlib.util
import os
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("cleanup", Path(__file__).resolve().parents[1] / "scripts" / "cleanup_legacy_test_outputs.py")
cleanup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cleanup)


def fixture(tmp_path):
    data = tmp_path / "dataset"
    (data / "suppl").mkdir(parents=True)
    (data / "suppl" / "original.bed.gz").write_bytes(b"keep-original")
    output = data / "analysis" / "cfdna_raw" / "assistant_20200101_120000"
    output.mkdir(parents=True)
    marker = output / "cfdna_raw_signal_analysis_summary.json"
    marker.write_text('{"modules": {}}')
    os.utime(marker, (1, 1))
    return data, marker, tmp_path / "audit.json"


def test_review_and_apply_preserves_inputs(tmp_path):
    data, marker, audit = fixture(tmp_path)
    plan = cleanup.plan(data, audit, "2026-09-01")
    assert marker.exists() and plan["preserved_inputs"]
    result = cleanup.apply(audit)
    assert result["preserved_inventory_unchanged"]
    assert not marker.exists()
    assert (data / "suppl" / "original.bed.gz").read_bytes() == b"keep-original"


@pytest.mark.parametrize("change", ["new-file", "changed-file", "symlink"])
def test_changed_candidate_refuses_entire_cleanup(tmp_path, change):
    data, marker, audit = fixture(tmp_path)
    cleanup.plan(data, audit, "2026-09-01")
    if change == "new-file":
        (marker.parent / "new.csv").write_text("preserve")
    elif change == "changed-file":
        marker.write_text("changed")
    else:
        (marker.parent / "alias").symlink_to(data / "suppl")
    with pytest.raises(ValueError):
        cleanup.apply(audit)
    assert marker.exists()


def test_unknown_or_recent_files_not_deleted(tmp_path):
    data, marker, audit = fixture(tmp_path)
    unknown = marker.parent / "original.csv"
    unknown.write_text("do not delete")
    with pytest.raises(ValueError, match="Unrecognised"):
        cleanup.plan(data, audit, "2026-09-01")
    unknown.unlink()
    os.utime(marker, None)
    with pytest.raises(ValueError, match="Recent"):
        cleanup.plan(data, audit, "2000-01-01")
    assert marker.exists()


def test_appledouble_output_metadata_is_reviewed_and_removed(tmp_path):
    data, marker, audit = fixture(tmp_path)
    sidecar = data / "._analysis"
    sidecar.write_bytes(b"metadata")
    os.utime(sidecar, (1, 1))
    reviewed = cleanup.plan(data, audit, "2026-09-01")
    assert "._analysis" in reviewed["candidates"]["analysis"]
    assert cleanup.apply(audit)["preserved_inventory_unchanged"]
    assert not sidecar.exists()


def test_only_missing_appledouble_errors_are_tolerated():
    cleanup._metadata_disappeared(None, "/output/._file.csv", FileNotFoundError())
    with pytest.raises(FileNotFoundError):
        cleanup._metadata_disappeared(None, "/output/file.csv", FileNotFoundError())
    with pytest.raises(PermissionError):
        cleanup._metadata_disappeared(None, "/output/._file.csv", PermissionError())
