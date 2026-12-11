"""Necessary v2 owned configuration/executor boundaries on engineering data."""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import threading

import pytest

from liquidbiopsy_agent.analysis.cfrna_peak_task_adapter import stage_peak_contract, peak_task_specs, run_peak_task
from liquidbiopsy_agent.analysis.cfrna_peak_source_profile import (
    SourcePeakProfileConfiguration, source_peak_completion_valid, read_source_peak_manifest,
)


def fixture(tmp_path,*,clam=False,supervised=False):
    source=tmp_path/"source";source.mkdir()
    (source/"reference.tsv").write_text("transcript_id\tlength_nt\ttranscript_type\nx\t180\tsynthetic_transcript\ny\t180\tsynthetic_transcript\n")
    (source/"reference.fa").write_text(">x\n"+"A"*180+"\n>y\n"+"C"*180+"\n")
    with (source/"reads.tsv").open("w",newline="") as stream:
        writer=csv.writer(stream,delimiter="\t");writer.writerow(["alignment_id","read_id","transcript_id","start","end","strand","is_unique"])
        for i in range(40):
            writer.writerow([f"a{i}",f"r{i}","x",70,100,"+",not clam])
            if clam:writer.writerow([f"b{i}",f"r{i}","y",70,100,"+",False])
    raw={"version":2,"algorithm_profile":"cfpeak_source_core_2525d38_v2",
         "assignment_strategy":"clam_source_window_2525d38_v2" if clam else "already_unit_assigned",
         "candidate_completeness":"complete_declared_candidates" if clam else "not_applicable",
         "assignment_provenance":"Complete caller-classified synthetic engineering candidates" if clam else "Explicit synthetic standalone unit-alignment fixture",
         "molecular_material":"cfRNA","representation":"transcript_aligned_complete_candidates" if clam else "transcript_aligned_fragments",
         "library_strategy":"Synthetic engineering cf-small-RNA schema","assay_protocol":"Synthetic geometry, not a patient assay","specimen_type":"plasma",
         "reference_build":"synthetic_reference","annotation_version":"synthetic_v1","strandness":"forward",
         "alignment_orientation":"transcript_forward_normalized","molecule_unit":"single_end_read","coordinates":"zero_based_half_open","duplicate_policy":"retained",
         "purpose":"supervised_train_discovery" if supervised else "descriptive_all_samples","source_kind":"synthetic_fixture",
         "reference_table":"reference.tsv","fasta":"reference.fa",
         "samples":[{"sample_id":"s1","patient_id":"p1" if supervised else None,"role":"train" if supervised else "descriptive","input":"reads.tsv"}],
         "parameters":{"iterations":3,"min_coverage":2.0,"poisson_p":1.0,"permutation_p":.1,"seed":4}}
    spec=SourcePeakProfileConfiguration.model_validate_json(json.dumps(raw))
    return source,spec,raw


def stage(source,spec,tmp_path,name="conversation"):
    workspace=tmp_path/name
    result=stage_peak_contract(source,workspace,spec)
    return workspace,Path(result["manifest_path"]),result


def test_peak_retry_keeps_explicit_options_and_accepts_next_turn_user_defaults(tmp_path):
    from pydantic import ValidationError
    from liquidbiopsy_agent.agent.conversations import conversation_scope
    from liquidbiopsy_agent.agent.scientific_tools import PeakRetryParametersRequired, ScientificTools
    from liquidbiopsy_agent.shell import ShellState

    source, _, contract = fixture(tmp_path)
    thread = "peak-options-recovery"
    defaults = {key: value for key, value in contract.items() if key != "parameters"}
    invalid_options = {"contract": {**defaults, "parameters": {"bin_size": 5}}}
    arguments = dict(state=ShellState(active_path=str(source)), graph=None, thread_id=thread,
                     emit=lambda _: None, cancel_event=threading.Event())
    with conversation_scope(thread):
        current_turn = ScientificTools(**arguments)
        with pytest.raises(ValidationError):
            current_turn.call("configure_cfrna_peaks", invalid_options)
        with pytest.raises(PeakRetryParametersRequired):
            current_turn.call("configure_cfrna_peaks", {"contract": defaults})
        fixed = current_turn.call("configure_cfrna_peaks", {"contract": contract})
        assert json.loads(Path(fixed["manifest_path"]).read_text())["parameters"]["iterations"] == 3
        with pytest.raises(ValidationError):
            current_turn.call("configure_cfrna_peaks", invalid_options)
        # A new user turn explicitly choosing defaults starts a new tool context.
        chosen = ScientificTools(**arguments).call("configure_cfrna_peaks", {"contract": defaults})
        assert json.loads(Path(chosen["manifest_path"]).read_text())["parameters"]["iterations"] == 100


def test_configuration_and_actual_readiness_never_execute_discovery_or_em(tmp_path,monkeypatch):
    import liquidbiopsy_agent.analysis.cfrna_peak_source_profile as module
    source,spec,_=fixture(tmp_path,clam=True)
    def forbidden(*args,**kwargs):raise AssertionError("Readiness must not fit")
    monkeypatch.setattr(module,"call_source_core",forbidden);monkeypatch.setattr(module,"reassign_clam",forbidden)
    workspace,manifest,result=stage(source,spec,tmp_path)
    tasks=peak_task_specs(manifest,workspace)
    assert result["analysis_started"] is False and tasks[0]["ready"]
    assert not list(workspace.glob("analysis/**/*"))
    read_source_peak_manifest(manifest)


def test_actual_configured_executor_freezes_tables_plots_hashes_and_keeps_source(tmp_path):
    source,spec,_=fixture(tmp_path);before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
    workspace,manifest,_=stage(source,spec,tmp_path)
    tasks=peak_task_specs(manifest,workspace);events=[]
    result=run_peak_task(manifest,workspace/"result",progress_callback=events.append)
    summary=json.loads((workspace/"result/summary.json").read_bytes())
    assert summary["algorithm_profile"]=="cfpeak_source_core_2525d38_v2"
    assert summary["validation_level"]=="V1" and summary["consensus_regions"]>=1
    from liquidbiopsy_agent.agent.privacy import scientific_method_summary
    safe = scientific_method_summary(summary)
    rows = json.loads((workspace/"result/qc.json").read_text()).values()
    assert safe["selected_unit_alignments"] == sum(row["selected_unit_records"] for row in rows)
    assert safe["called_sample_peak_intervals"] == sum(row["discovered_peaks"] for row in rows)
    assert safe["frozen_exact_intervals"] == summary["consensus_regions"]
    assert summary["feature_policy"]=="exact_discovered_intervals_no_author_consensus"
    assert json.loads((workspace/"result/frozen_features.json").read_bytes())["discovery_samples"]==["s1"]
    assert source_peak_completion_valid(workspace/"result/.complete.json",manifest,workspace)
    assert [r for r in events if r["stage"]=="peak_source_publish"]
    assert before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
    assert all(Path(p).is_file() and Path(p).stat().st_size for p in result["generated_files"])
    assert tasks[0]["key"].startswith("method_peak_")


def test_actual_clam_candidate_probabilities_and_selected_unit_counts_are_separate(tmp_path):
    source,spec,_=fixture(tmp_path,clam=True);workspace,manifest,_=stage(source,spec,tmp_path)
    run_peak_task(manifest,workspace/"result")
    qc=json.loads((workspace/"result/qc.json").read_bytes())["s1"]
    assert qc["expected_candidate_mass_total"]==40
    assert qc["zero_selected_reads"]>0 and qc["multiple_selected_reads"]>0
    assert qc["selected_unit_records"]!=40
    with (workspace/"result/assignments.csv").open() as stream:rows=list(csv.DictReader(stream))
    assert len(rows)==80 and all(float(r["probability"])==.5 for r in rows)
    assert sum(r["selected_unit_assignment"]=="True" for r in rows)==qc["selected_unit_records"]


def test_actual_raw_cli_uses_same_configured_v2_cpu_route(tmp_path):
    source,spec,_=fixture(tmp_path);workspace,manifest,_=stage(source,spec,tmp_path)
    result=subprocess.run([sys.executable,"-m","liquidbiopsy_agent","cfrna-peaks",str(manifest),"--output",str(workspace/"cli-result")],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr
    body=json.loads(result.stdout)
    assert body["validation_level"]=="V1" and Path(body["report_path"]).is_file()
    assert source_peak_completion_valid(workspace/"cli-result/.complete.json",manifest,workspace)


def test_separate_conversation_snapshot_identities_and_old_manifest_not_mutated(tmp_path):
    source,spec,_=fixture(tmp_path);w1,m1,_=stage(source,spec,tmp_path,"first");w2,m2,_=stage(source,spec,tmp_path,"second")
    assert m1!=m2 and peak_task_specs(m1,w1)[0]["key"]!=peak_task_specs(m2,w2)[0]["key"]
    assert not peak_task_specs(m1,w2)[0]["ready"]


def test_tampered_frozen_input_revokes_actual_readiness_and_completion(tmp_path):
    source,spec,_=fixture(tmp_path);workspace,manifest,_=stage(source,spec,tmp_path)
    run_peak_task(manifest,workspace/"result")
    frozen=json.loads(manifest.read_bytes());path=manifest.parent/frozen["samples"][0]["input"]
    old=path.read_bytes();path.write_bytes(old+b"\n")
    assert not peak_task_specs(manifest,workspace)[0]["ready"]
    assert not source_peak_completion_valid(workspace/"result/.complete.json",manifest,workspace)
    path.write_bytes(old)
    assert source_peak_completion_valid(workspace/"result/.complete.json",manifest,workspace)


@pytest.mark.parametrize("tamper",["missing_plot","extra_file","forged_complete"])
def test_completion_requires_exact_dynamic_plot_set_and_real_hashes(tmp_path,tamper):
    source,spec,_=fixture(tmp_path);workspace,manifest,_=stage(source,spec,tmp_path)
    run_peak_task(manifest,workspace/"result")
    root=workspace/"result";marker=root/".complete.json";body=json.loads(marker.read_bytes())
    if tamper=="missing_plot":
        name=next(k for k in body["artifact_sha256"] if k.startswith("sample-"));(root/name).unlink();body["artifact_sha256"].pop(name)
    elif tamper=="extra_file":(root/"foreign.txt").write_text("not a generated result")
    else:body["input_sha256"]["sample_0"]="0"*64
    marker.write_text(json.dumps(body))
    assert not source_peak_completion_valid(marker,manifest,workspace)


def test_changed_owned_input_during_run_removes_only_own_partial_and_keeps_history(tmp_path):
    source,spec,_=fixture(tmp_path);workspace,manifest,_=stage(source,spec,tmp_path)
    history=workspace/"history";history.mkdir();(history/"report.md").write_text("historical report")
    frozen=json.loads(manifest.read_bytes());path=manifest.parent/frozen["samples"][0]["input"]
    def mutate(event):
        if event["stage"]=="peak_source_assignment":path.write_bytes(path.read_bytes()+b"\n")
    with pytest.raises(ValueError,match="SHA256"):
        run_peak_task(manifest,workspace/"result",progress_callback=mutate)
    assert not (workspace/"result").exists() and not list(workspace.glob(".result.*"))
    assert (history/"report.md").read_text()=="historical report"


def test_cancelled_task_is_not_an_empty_success_and_preserves_existing_directory(tmp_path):
    source,spec,_=fixture(tmp_path);workspace,manifest,_=stage(source,spec,tmp_path)
    event=threading.Event();event.set()
    with pytest.raises(InterruptedError):run_peak_task(manifest,workspace/"result",cancel_event=event)
    assert not (workspace/"result").exists()
    output=workspace/"existing";output.mkdir()
    with pytest.raises(ValueError,match="new output"):
        run_peak_task(manifest,output)
    assert output.is_dir()


@pytest.mark.parametrize("field,value",[("algorithm_profile","unspecified"),("assignment_strategy","GMM"),("specimen_type","FFPE"),("molecule_unit","paired_molecule")])
def test_incompatible_material_profile_or_assignment_is_not_a_new_ready_task(tmp_path,field,value):
    _,_,raw=fixture(tmp_path);raw[field]=value
    with pytest.raises(ValueError):SourcePeakProfileConfiguration.model_validate_json(json.dumps(raw))


def test_supervised_patient_cross_partition_gate_and_unknown_descriptive_ids(tmp_path):
    _,spec,raw=fixture(tmp_path,supervised=True)
    raw["samples"].append({"sample_id":"s2","patient_id":"p1","role":"test","input":"other.tsv"})
    with pytest.raises(ValueError,match="Patient samples"):SourcePeakProfileConfiguration.model_validate_json(json.dumps(raw))
    assert spec.samples[0].patient_id=="p1"


@pytest.mark.parametrize("kind",["symlink","hardlink","traversal"])
def test_source_aliases_and_traversal_cannot_create_an_owned_snapshot(tmp_path,kind):
    source,spec,raw=fixture(tmp_path)
    if kind=="symlink":(source/"alias.tsv").symlink_to(source/"reads.tsv");raw["samples"][0]["input"]="alias.tsv"
    elif kind=="hardlink":
        import os
        os.link(source/"reads.tsv",source/"alias.tsv");raw["samples"][0]["input"]="alias.tsv"
    else:raw["samples"][0]["input"]="../source/reads.tsv"
    spec=SourcePeakProfileConfiguration.model_validate_json(json.dumps(raw))
    with pytest.raises(ValueError):stage_peak_contract(source,tmp_path/"conversation",spec)


def test_snapshot_configuration_json_accepts_arrays_without_relaxing_bool_types(tmp_path):
    _,spec,raw=fixture(tmp_path)
    assert isinstance(spec.samples,tuple)
    raw["parameters"]["recursive_elimination"]="false"
    with pytest.raises(ValueError):SourcePeakProfileConfiguration.model_validate_json(json.dumps(raw))


def test_real_shared_typed_configuration_plan_worker_cache_and_owner_scope(tmp_path):
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
    from liquidbiopsy_agent.agent.langgraph_runtime import LiquidAgentGraphRuntime
    from liquidbiopsy_agent.analysis.method_dispatch import method_completion_valid
    from liquidbiopsy_agent.shell import ShellState
    source,spec,_=fixture(tmp_path);graph=LiquidAgentGraphRuntime(tmp_path/"graph.sqlite3")
    try:
        with conversation_scope("source-peak-v2-owner"):
            tool=ScientificTools(state=ShellState(active_path=str(source)),graph=graph,thread_id="source-peak-v2-owner",emit=lambda e:None,cancel_event=threading.Event())
            receipt=tool.call("configure_cfrna_peaks",{"contract":spec.model_dump(mode="json")})
            assert receipt["analysis_started"] is False and not tool.runs
            inspected=tool.call("inspect_workspace",{"goal":"Inspect only the explicitly configured synthetic source-profile experiment."})
            task=next(t for t in inspected["tasks"] if t["ready"] and t["key"].startswith("method_peak_"))
            plan=tool.call("propose_plan",{"task_keys":[task["key"]],"goal":"Run the explicit synthetic experiment only.","rationale":"Owned source hashes and compatible declared transcript reference are verified."})
            assert not plan["executed"]
            result=tool.call("run_analysis",{"task_key":task["key"]})
            assert result["completion_status"]=="completed",result
            output=next(Path(p).parent for p in result["generated_files"] if Path(p).name=="summary.json")
            owner=ConversationStore().source_workspace(tool.thread_id,source)
            assert method_completion_valid(output/"method_completion.json",task["key"],owner)
            assert not method_completion_valid(output/"method_completion.json",task["key"],tmp_path/"foreign")
            resumed=ScientificTools(state=ShellState(active_path=str(source)),graph=graph,thread_id=tool.thread_id,emit=lambda e:None,cancel_event=threading.Event())
            with pytest.raises(ValueError,match="not runnable"):resumed.call("run_analysis",{"task_key":task["key"]})
            assert len(tool.runs)==1 and not resumed.runs
    finally:
        graph._connection.close()
