from __future__ import annotations

from pathlib import Path

from liquidbiopsy_agent.agent.assistant import scan_project_profile
from liquidbiopsy_agent.utils import storage
from liquidbiopsy_agent.utils.storage import dataset_root_from_path, get_analysis_root, get_preprocessing_root, get_visualisation_root


def test_scan_nested_geo_accession_stays_inside_selected_dataset(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    accession_a = data_root / "datasets" / "geo" / "GSE111111"
    accession_b = data_root / "datasets" / "geo" / "GSE222222"
    (accession_a / "suppl").mkdir(parents=True)
    (accession_b / "suppl").mkdir(parents=True)
    (accession_a / "suppl" / "A_signal.bigWig").write_text("placeholder\n", encoding="utf-8")
    (accession_b / "suppl" / "B_fragments.bed").write_text("chr1\t10\t90\n", encoding="utf-8")

    profile = scan_project_profile(accession_b / "suppl")

    assert Path(profile.dataset_root) == accession_b.resolve()
    assert profile.dataset_name == "GSE222222"
    assert all("GSE111111" not in item for item in profile.coverage_inputs)
    assert all("GSE111111" not in item for item in profile.browser_track_inputs)
    assert get_analysis_root(accession_b / "suppl", must_exist=False) == accession_b / "analysis"
    assert get_preprocessing_root(accession_b / "suppl", must_exist=False) == accession_b / "preprocessed"
    assert get_visualisation_root(accession_b / "suppl", must_exist=False) == accession_b / "visualisation"


def test_project_accession_raw_subdir_uses_project_as_dataset_root(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    raw_dir = data_root / "datasets" / "project" / "PRJNA755808" / "raw" / "ena_fastq"
    raw_dir.mkdir(parents=True)
    sample_fastq = raw_dir / "sample_1.fastq.gz"
    sample_fastq.write_text("placeholder\n", encoding="utf-8")

    dataset_root = data_root / "datasets" / "project" / "PRJNA755808"

    assert dataset_root_from_path(raw_dir) == dataset_root
    assert dataset_root_from_path(sample_fastq) == dataset_root
    assert get_analysis_root(raw_dir, must_exist=False) == dataset_root / "analysis"


def test_arbitrary_external_dataset_keeps_outputs_next_to_user_folder(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "configured-root"
    external = tmp_path / "external" / "cohort_a"
    external.mkdir(parents=True)
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    assert dataset_root_from_path(external) == external.resolve()
    assert get_analysis_root(external, must_exist=False) == external / "analysis"


def test_default_data_root_never_selects_developer_disk(monkeypatch, tmp_path: Path) -> None:
    demo_root = tmp_path / "US202" / "liquid-agent-data"
    demo_root.mkdir(parents=True)
    monkeypatch.delenv("LIQUID_BIOPSY_DATA_ROOT", raising=False)
    monkeypatch.delenv("LIQUID_BIOPSY_DATA_ROOT_MACOS", raising=False)
    monkeypatch.setattr(storage.platform, "system", lambda: "Darwin")
    assert storage.get_data_root() != demo_root.resolve()
    assert 'US202' not in str(storage.get_data_root())


def test_default_data_root_falls_back_to_user_app_data_when_demo_disk_missing(monkeypatch, tmp_path: Path) -> None:
    home = tmp_path / "home"
    missing_demo_root = tmp_path / "missing-US202" / "liquid-agent-data"
    monkeypatch.delenv("LIQUID_BIOPSY_DATA_ROOT", raising=False)
    monkeypatch.delenv("LIQUID_BIOPSY_DATA_ROOT_MACOS", raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(storage.platform, "system", lambda: "Darwin")

    assert storage.get_data_root() == (
        home / "Library" / "Application Support" / "liquidbiopsy_agent" / "liquid-agent-data"
    ).resolve()
