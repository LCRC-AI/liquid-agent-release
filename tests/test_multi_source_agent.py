from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock, patch

from liquidbiopsy_agent.shell import (
    ShellState,
    _add_data_source,
    _dispatch_plain_text,
    _handle_sources_command,
    _remove_data_source,
    _run_autopilot,
    _set_active_path,
)
from liquidbiopsy_agent.agent.assistant import run_liquidbiopsy_assistant
from liquidbiopsy_agent.agent.sources import DatasetSource, discover_dataset_sources, joint_workspace_root


def _write_bed_dataset(root: Path, name: str) -> Path:
    dataset = root / name
    dataset.mkdir(parents=True, exist_ok=True)
    (dataset / f"{name}_sample.bed").write_text("chr1\t10\t80\nchr1\t120\t180\n", encoding="utf-8")
    return dataset


def test_active_path_auto_detects_multiple_child_sources(tmp_path: Path, monkeypatch) -> None:
    data_root = tmp_path / "data"
    data_root.mkdir()
    _write_bed_dataset(data_root, "cohort_a")
    _write_bed_dataset(data_root, "cohort_b")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    state = ShellState(llm_provider="none")
    resolved = _set_active_path(state, str(data_root))

    assert resolved == str(data_root.resolve())
    assert len(state.data_sources) == 2
    assert {source["name"] for source in state.data_sources} == {"cohort_a", "cohort_b"}
    assert {source["origin"] for source in state.data_sources} == {"auto_child"}


def test_set_active_path_accepts_path_objects(tmp_path: Path, monkeypatch) -> None:
    data_root = tmp_path / "data"
    data_root.mkdir()
    dataset = _write_bed_dataset(data_root, "cohort_a")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    state = ShellState(llm_provider="none")
    resolved = _set_active_path(state, dataset)

    assert resolved == str(dataset.resolve())
    assert state.active_path == str(dataset.resolve())


def test_source_remove_detaches_without_deleting_files(tmp_path: Path, monkeypatch) -> None:
    data_root = tmp_path / "data"
    data_root.mkdir()
    ds1 = _write_bed_dataset(data_root, "cohort_a")
    ds2 = _write_bed_dataset(data_root, "cohort_b")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    state = ShellState(llm_provider="none")
    _set_active_path(state, str(data_root))
    removed = _remove_data_source(state, "1")

    assert removed is not None
    assert len(state.data_sources) == 1
    assert ds1.exists()
    assert ds2.exists()


def test_sources_add_promotes_active_path_to_joint_workspace(tmp_path: Path, monkeypatch) -> None:
    data_root = tmp_path / "data"
    data_root.mkdir()
    ds1 = _write_bed_dataset(data_root, "cohort_a")
    ds2 = _write_bed_dataset(data_root, "cohort_b")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    state = ShellState(llm_provider="none")
    _set_active_path(state, str(ds1))
    _add_data_source(state, str(ds2))

    assert len(state.data_sources) == 2
    assert state.active_path == str(data_root.resolve())


def test_joint_workspace_avoids_overbroad_temporary_parent(tmp_path: Path, monkeypatch) -> None:
    ds1 = _write_bed_dataset(tmp_path, "cohort_a")
    ds2 = _write_bed_dataset(tmp_path, "cohort_b")
    monkeypatch.setattr("liquidbiopsy_agent.agent.sources.tempfile.gettempdir", lambda: str(tmp_path))
    sources = [
        DatasetSource(source_id="cohort_a", name="cohort_a", path=str(ds1)),
        DatasetSource(source_id="cohort_b", name="cohort_b", path=str(ds2)),
    ]

    assert joint_workspace_root(sources) == ds1.resolve()


def test_sources_add_first_source_sets_that_dataset_active(tmp_path: Path, monkeypatch) -> None:
    data_root = tmp_path / "data"
    data_root.mkdir()
    ds1 = _write_bed_dataset(data_root, "cohort_a")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    state = ShellState(llm_provider="none")
    _add_data_source(state, str(ds1))

    assert len(state.data_sources) == 1
    assert state.active_path == str(ds1.resolve())


def test_sources_add_first_source_ignores_stale_missing_active_path(tmp_path: Path, monkeypatch) -> None:
    data_root = tmp_path / "data"
    data_root.mkdir()
    ds1 = _write_bed_dataset(data_root, "cohort_a")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    state = ShellState(active_path=str(tmp_path / "missing_previous_dataset"), llm_provider="none")
    _add_data_source(state, str(ds1))

    assert len(state.data_sources) == 1
    assert state.data_sources[0]["path"] == str(ds1.resolve())
    assert state.active_path == str(ds1.resolve())


def test_discover_geo_accession_keeps_standard_internal_dirs_as_one_source(tmp_path: Path, monkeypatch) -> None:
    data_root = tmp_path / "liquid-agent-data"
    accession = data_root / "datasets" / "geo" / "GSE186575"
    for name in ("landing_pages", "matrix", "metadata", "soft", "suppl"):
        (accession / name).mkdir(parents=True)
    (accession / "landing_pages" / "GEO_GSE186575.html").write_text("<html></html>\n", encoding="utf-8")
    (accession / "matrix" / "GSE186575_series_matrix.txt.gz").write_text("placeholder\n", encoding="utf-8")
    (accession / "metadata" / "catalog_record.json").write_text("{}\n", encoding="utf-8")
    (accession / "soft" / "GSE186575_family.soft.gz").write_text("placeholder\n", encoding="utf-8")
    (accession / "suppl" / "GSE186575_DNA-Met_CPM_matrix_promoter.txt.gz").write_text("placeholder\n", encoding="utf-8")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    sources = discover_dataset_sources(accession)

    assert len(sources) == 1
    assert sources[0].path == str(accession.resolve())
    assert sources[0].origin == "manual"


def test_sources_command_accepts_unquoted_paths_with_spaces(tmp_path: Path, monkeypatch) -> None:
    data_root = tmp_path / "data root"
    data_root.mkdir()
    ds1 = _write_bed_dataset(data_root, "cohort with space")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    state = ShellState(llm_provider="none")
    _handle_sources_command(Mock(), state, f"/sources add {ds1}")

    assert len(state.data_sources) == 1
    assert state.data_sources[0]["path"] == str(ds1.resolve())
    assert state.active_path == str(ds1.resolve())


def test_joint_autopilot_runs_each_source_and_writes_joint_report(tmp_path: Path, monkeypatch) -> None:
    data_root = tmp_path / "data"
    data_root.mkdir()
    _write_bed_dataset(data_root, "cohort_a")
    _write_bed_dataset(data_root, "cohort_b")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    state = ShellState(llm_provider="none")
    _set_active_path(state, str(data_root))
    console = Mock()

    def fake_single_autopilot(_console, child_state, **_kwargs):
        return {
            "completion_status": "completed",
            "executed_task_keys": ["cfdna_analysis"],
            "executed_task_count": 1,
            "failed_task_keys": [],
            "failed_task_count": 0,
            "report_path": str(Path(child_state.active_path) / "assistant" / "reports" / "autopilot_report.md"),
        }

    with (
        patch("liquidbiopsy_agent.shell._run_single_source_autopilot", side_effect=fake_single_autopilot) as mocked_single,
        patch("liquidbiopsy_agent.shell._print_json_block"),
        patch("liquidbiopsy_agent.shell._print_info"),
        patch("liquidbiopsy_agent.shell._show_autopilot_trace"),
    ):
        payload = _run_autopilot(console, state)

    assert mocked_single.call_count == 2
    assert payload["source_count"] == 2
    assert payload["executed_task_count"] == 2
    assert payload["failed_task_count"] == 0
    assert payload["artifact_counts"]["reports"] >= 3
    assert payload["artifact_counts"]["tables"] >= 1
    assert len(payload["source_summaries"]) == 2
    assert payload["top_findings"]
    assert payload["next_actions"]
    assert Path(payload["report_path"]).exists()
    assert Path(payload["source_inventory_csv"]).exists()
    report_text = Path(payload["report_path"]).read_text(encoding="utf-8")
    assert "## Joint Output Summary" in report_text
    assert "Source-level tasks completed: 2" in report_text
    assert state.last_completed_task_key == "joint_autopilot"


def test_natural_language_can_start_joint_source_task(tmp_path: Path, monkeypatch) -> None:
    data_root = tmp_path / "data"
    data_root.mkdir()
    ds1 = _write_bed_dataset(data_root, "cohort_a")
    ds2 = _write_bed_dataset(data_root, "cohort_b")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    state = ShellState(llm_provider="none")
    console = Mock()
    with patch("liquidbiopsy_agent.shell._show_joint_medical_planning_brief") as mocked_brief:
        _dispatch_plain_text(console, state, f"Use {ds1} and {ds2} together for a joint analysis.", session=None)

    assert len(state.data_sources) == 2
    mocked_brief.assert_called_once()


def test_direct_assistant_cli_prints_joint_plan_for_source_container(tmp_path: Path, monkeypatch, capsys) -> None:
    data_root = tmp_path / "data"
    data_root.mkdir()
    _write_bed_dataset(data_root, "cohort_a")
    _write_bed_dataset(data_root, "cohort_b")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    code = run_liquidbiopsy_assistant(input_path=str(data_root), print_only=True, llm_provider="none")

    captured = capsys.readouterr().out
    assert code == 0
    assert "Joint source profile:" in captured
    assert "Joint task plan:" in captured
    assert "cohort_a" in captured
    assert "cohort_b" in captured
