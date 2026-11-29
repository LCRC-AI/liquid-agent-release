"""Actual completed-QC discovery/plots and source/cache ownership regressions."""
from pathlib import Path
import hashlib
import json
import threading

import pandas as pd
import pytest


def prepared(tmp_path, *, fully_missing=False, partial_missing=False):
    from liquidbiopsy_agent.analysis.assay_tables import AssayManifest, stage_assay_contract
    from liquidbiopsy_agent.agent.assistant import scan_project_profile, plan_assistant_tasks, execute_assistant_task
    from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
    source=tmp_path/"source";source.mkdir()
    pd.DataFrame({"feature_id":["geneA","geneB","geneC"],"sampleA":[2,0,6],
                  "sampleB":[None,None,None] if fully_missing else [4,None,None] if partial_missing else [4,5,9],
                  "sampleC":[0,0,0] if fully_missing or partial_missing else [1,0,5]}).to_csv(source/"counts.csv",index=False)
    spec=AssayManifest(assay="cell-free-rna",table="counts.csv",
                      value_kind="abundance" if fully_missing or partial_missing else "raw_counts",
                      units="relative abundance" if fully_missing or partial_missing else "counts",synthetic=True)
    with conversation_scope("qc-followup-owner"):
        owner=ConversationStore().source_workspace("qc-followup-owner",source)
        manifest=Path(stage_assay_contract(source,owner,spec)["manifest_path"])
        before=plan_assistant_tasks(scan_project_profile(source),goal="Inspect QC and its compatible follow-up plots.").tasks
        assert not any(t.key.startswith("assay_qc_plot_") for t in before)
        task=next(t for t in before if t.ready and t.key.startswith("assay_qc_"))
        result=execute_assistant_task(task,profile=scan_project_profile(source))
    return source,owner,manifest,Path(result["output_dir"])


def test_completed_qc_unlocks_verified_followup_without_refit_and_preserves_source(tmp_path):
    from liquidbiopsy_agent.analysis.assay_qc_followup import qc_followup_completion_valid
    from liquidbiopsy_agent.agent.assistant import scan_project_profile, plan_assistant_tasks, execute_assistant_task, _workflow_completion_status
    from liquidbiopsy_agent.agent.conversations import conversation_scope
    from liquidbiopsy_agent.agent.toolcards import verify_task_outputs
    source,owner,manifest,parent=prepared(tmp_path)
    before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in parent.iterdir() if p.is_file()}
    source_sha=hashlib.sha256((source/"counts.csv").read_bytes()).hexdigest()
    with conversation_scope("qc-followup-owner"):
        profile=scan_project_profile(source)
        task=next(t for t in plan_assistant_tasks(profile,goal="Plot the completed QC without rerunning it.").tasks if t.key.startswith("assay_qc_plot_"))
        result=execute_assistant_task(task,profile=profile)
        output=Path(result["output_dir"])
        assert result["parent_refitted"] is False and verify_task_outputs(task.key,result)["status"]=="pass"
        assert qc_followup_completion_valid(output/"assay_completion.json",task.key,owner)
        assert _workflow_completion_status(scan_project_profile(source),task.key)=="complete"
        table=pd.read_csv(output/"sample_qc_overview.csv")
        assert table.observed_sum.tolist()==[8,18,6] and table.missing_fraction.tolist()==[0,0,0]
        assert all((output/name).stat().st_size>0 for name in ("sample_qc_overview.png","report.md","summary.json"))
        assert before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in parent.iterdir() if p.is_file()}
        assert hashlib.sha256((source/"counts.csv").read_bytes()).hexdigest()==source_sha
        frozen=manifest.parent/"table.csv";frozen.write_text(frozen.read_text()+"\n")
        assert not qc_followup_completion_valid(output/"assay_completion.json",task.key,owner)
    with conversation_scope("another-qc-owner"):
        assert not any(t.key.startswith("assay_qc_plot_") for t in plan_assistant_tasks(scan_project_profile(source),goal="Plot QC").tasks)


def test_changed_parent_or_cancelled_followup_cannot_publish_or_use_a_foreign_parent(tmp_path):
    from liquidbiopsy_agent.analysis.assay_qc_followup import qc_followup_task_specs,run_qc_followup
    source,owner,manifest,parent=prepared(tmp_path)
    task=qc_followup_task_specs([manifest],owner,[parent/"assay_completion.json"])[0]
    event=threading.Event();event.set()
    with pytest.raises(InterruptedError):run_qc_followup(**task["parameters"],cancel_event=event)
    assert not Path(task["parameters"]["output_dir"]).exists()
    assert not qc_followup_task_specs([manifest],tmp_path/"foreign",[parent/"assay_completion.json"])
    (parent/"sample_qc.csv").write_text("sample_id,observed_sum\nchanged,999\n")
    assert not qc_followup_task_specs([manifest],owner,[parent/"assay_completion.json"])
    with pytest.raises(ValueError):run_qc_followup(**task["parameters"])
    assert not Path(task["parameters"]["output_dir"]).exists()


def test_missing_measurements_remain_distinct_from_observed_zero(tmp_path):
    from liquidbiopsy_agent.analysis.assay_qc_followup import qc_followup_task_specs, run_qc_followup
    _, owner, manifest, parent = prepared(tmp_path, partial_missing=True)
    task = qc_followup_task_specs([manifest], owner, [parent / "assay_completion.json"])[0]
    result = run_qc_followup(**task["parameters"])
    output = Path(result["output_dir"])
    table = pd.read_csv(output / "sample_qc_overview.csv").set_index("sample_id")
    assert table.loc["sampleB", "observed_sum"] == 4
    assert table.loc["sampleB", "measurement_status"] == "observed"
    assert table.loc["sampleB", "missing_fraction"] == pytest.approx(2/3)
    assert table.loc["sampleC", "observed_sum"] == 0
    assert table.loc["sampleC", "measurement_status"] == "observed"
    assert table.loc["sampleC", "missing_fraction"] == 0
    assert json.loads((output / "summary.json").read_text())["entirely_missing_samples"] == 0


def test_entirely_missing_sample_is_rejected_by_parent_qc_without_false_zero_result(tmp_path):
    with pytest.raises(ValueError, match="Every sample must contain at least one observed measurement"):
        prepared(tmp_path, fully_missing=True)
    assert not list(tmp_path.rglob("assay_completion.json"))
    assert not list(tmp_path.rglob("sample_qc_overview.png"))
