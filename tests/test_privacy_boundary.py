from __future__ import annotations

import json
import sys
import threading
from types import SimpleNamespace

import pytest

from liquidbiopsy_agent.agent.privacy import (
    POLICY_VERSION, PrivacyGateway, artifact_id, aggregate_context,
    summarize_artifact, summarize_table, summary_prompt, workspace_summary,
)
from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
from liquidbiopsy_agent.shell import ShellState


CANARY = "PRIVATE_PATIENT_ALICE_1980"
SEQUENCE = "ACGT" * 40


def test_table_is_locally_aggregated_not_previewed(tmp_path):
    table = tmp_path / f"{CANARY}.csv"
    table.write_text(f"sample_id,{CANARY},estimate,qc_flag\n{CANARY},123,10,quantifiable\n{SEQUENCE},456,20,quantifiable\n")
    result = summarize_table(table)
    wire = json.dumps(result)
    assert all(secret not in wire for secret in (CANARY, SEQUENCE, str(table), "sample_id", "123", "456"))
    assert result["inspected_rows"] == 2
    assert result["metrics"][0]["mean"] == 15
    assert result["qc_flag_counts"] == {"quantifiable": 2}
    assert table.read_text().startswith("sample_id,")


@pytest.mark.parametrize("suffix", [".md", ".txt", ".json", ".png", ".svg"])
def test_no_text_or_image_fallback_for_unsupported_summary(tmp_path, suffix):
    path = tmp_path / ("report" + suffix)
    path.write_text(json.dumps({"records": [CANARY], "content": SEQUENCE, "sample_count": 8}))
    result = summarize_artifact(path)
    assert CANARY not in json.dumps(result) and SEQUENCE not in json.dumps(result)
    if suffix == ".json":
        assert result["summary"] == {"sample_count": 8}
    else:
        assert result["summary_available"] is False


def test_unknown_fields_records_and_extrema_are_not_exported():
    result = aggregate_context({"sample_count": 12, "patient_id": CANARY,
                                "preview": SEQUENCE, "rows": [{"sample_count": 99}],
                                "tasks": [{"key": "assay_qc_123", "notes": CANARY}],
                                "arbitrary_numeric_identifier": 1980})
    assert result == {"sample_count": 12, "tasks": [{"key": "assay_qc_123"}]}


def test_fit_diagnostics_preserve_warning_categories_without_disclosing_logs(tmp_path):
    path = tmp_path / "model_diagnostics.json"
    path.write_text(json.dumps({"model": "PyDESeq2", "design": CANARY,
        "contrast": [CANARY, SEQUENCE], "fitted_features": 100, "finite_adjusted_estimates": 80,
        "warnings": ["The dispersion trend curve fitting did not converge. Switching to a mean-based dispersion trend.",
                     "overflow encountered in matmul", f"Unexpected value {CANARY}"]}))
    result = summarize_artifact(path)
    assert result["summary_available"]
    assert result["summary"]["finite_adjusted_estimates"] == 80
    assert set(result["summary"]["diagnostic_flags"]) == {
        "mean_dispersion_trend_fallback", "floating_point_warning", "other_model_warning_review_locally"}
    assert all(secret not in json.dumps(result) for secret in (CANARY, SEQUENCE, str(path), "matmul"))


def test_same_named_results_keep_opaque_task_association(tmp_path):
    paths = []
    keys = ["assay_de_0123456789abcdef", "assay_de_fedcba9876543210"]
    for key in keys:
        path = tmp_path / CANARY / f"{key}_0123456789" / "differential_expression.csv"
        path.parent.mkdir(parents=True)
        path.touch()
        paths.append(str(path))
    gateway = PrivacyGateway()
    result = gateway.tool_result("run_analysis", {"generated_files": [paths[1]], "completion_status": "completed"}, artifacts=set(paths))
    assert {e["task_key"] for e in result["registered_artifacts"]} == set(keys)
    assert len({e["result_group_id"] for e in result["registered_artifacts"]}) == 2
    assert result["produced_artifact_ids"] == [artifact_id(paths[1])]
    assert CANARY not in json.dumps(result)


def test_workspace_keeps_assay_and_readiness_without_identity():
    result = workspace_summary({"dataset_name": CANARY, "sample_inputs": {"csv": [CANARY]},
        "input_counts": {"assay_tables": 1}, "metadata": {"available": True, "table": CANARY, "label_col": CANARY, "matched_samples": 8},
        "assay_contracts": [{"assay": "cell-free-rna", "status": "declared", "value_kind": "raw_counts", "units": "reads", "independent_samples": True,
                             "contrast": [CANARY, "control"], "inputs": {"table": {"path": CANARY}}}]})
    assert CANARY not in json.dumps(result)
    assert result["assays"][0]["has_declared_contrast"] is True
    assert result["assays"][0]["value_kind"] == "raw_counts"
    assert result["metadata"]["matched_samples"] == 8


def test_run_logs_and_raw_summaries_do_not_pass_through_gateway(tmp_path):
    path = tmp_path / f"{CANARY}.csv"
    path.touch()
    result = PrivacyGateway().tool_result("run_analysis", {
        "completion_status": "completed", "executed_task_count": 1,
        "last_result": CANARY, "stdout": SEQUENCE, "details": {"records": [CANARY]}}, artifacts={str(path)})
    assert result["executed_task_count"] == 1 and result["completion_status"] == "completed"
    assert result["registered_artifacts"][0]["id"] == artifact_id(path)
    assert all(s not in json.dumps(result) for s in (CANARY, SEQUENCE, str(path)))
    with pytest.raises(ValueError, match="no reviewed"):
        PrivacyGateway().tool_result("new_unreviewed_tool", {"content": CANARY}, artifacts=set())


def test_old_result_followup_cannot_reintroduce_file_excerpt(tmp_path):
    gateway = PrivacyGateway()
    path = tmp_path / f"{CANARY}.csv"
    gateway.artifacts = {str(path)}
    message = gateway.message(f"Liquid Agent result follow-up context.\nExplain this result.\nArtifact name: {CANARY}\nArtifact path: {path}\nArtifact excerpt:\n{CANARY} {SEQUENCE}")
    assert "Explain this result" in message and artifact_id(path) in message
    assert CANARY not in message and SEQUENCE not in message


def test_local_handles_keep_commands_functional_without_sending_paths():
    gateway = PrivacyGateway()
    wire = gateway.message("Attach /Volumes/private-cohort. Then inspect counts.csv, do not run yet.")
    assert "/Volumes" not in wire and "counts.csv" not in wire
    assert len(gateway.bindings) == 2
    assert {gateway.resolve(v) for v in gateway.bindings} == {"/Volumes/private-cohort", "counts.csv"}
    assert "do not run yet" in wire


def test_multistep_prose_with_commas_is_not_mistaken_for_pasted_records():
    message = ("Read the prior QC, preserve it, and continue only the incomplete analysis.\n"
               "Publish both tables, both figures, model diagnostics, and an English report.\n"
               "State fitted features, finite estimates, warnings, assumptions, and remaining limitations.")
    assert PrivacyGateway().message(message) == message


@pytest.mark.parametrize("records", [
    f"sample_id,condition,value\n{CANARY},case,2\nB,control,3",
    f'sample_id,condition,note\n{CANARY},case,"one, two"',
    f"sample_id\tvalue\n{CANARY}\t2",
    f"| sample | value |\n| {CANARY} | 2 |",
])
def test_structured_pasted_records_remain_withheld(records):
    result = PrivacyGateway().message("Please analyze this data:\n" + records)
    assert result.startswith("[Pasted records withheld locally.")
    assert CANARY not in result


@pytest.mark.parametrize("quote", ['"', "'", "`"])
def test_quoted_paths_with_spaces_resolve_without_disclosing_names(quote):
    gateway = PrivacyGateway()
    path = f"/Volumes/Research Data/{CANARY}/counts.csv"
    wire = gateway.message(f"Use {quote}{path}{quote} for local QC, not differential expression.")
    assert CANARY not in wire and "Research Data" not in wire
    assert list(gateway.bindings.values()) == [path]
    assert gateway.resolve(next(iter(gateway.bindings))) == path
    assert "not differential expression" in wire


def test_local_document_and_observation_never_use_remote_distillation(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent.skills import ingest_skill_source, remember_professional_observation
    from liquidbiopsy_agent.agent.skill_runtime import skill_catalog

    class NoNetworkClient:
        enabled = True

        def complete(self, _prompt):
            pytest.fail("Local professional source content must not be sent for distillation")

    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "skills"))
    path = tmp_path / "private-note.txt"
    path.write_text(f"cfDNA quality control for {CANARY}; inspect coverage before interpretation.")
    result = ingest_skill_source(path, title="Local QC note", llm_client=NoNetworkClient())
    assert result["used_llm"] is False
    note = remember_professional_observation(f"cfDNA coverage observation: {CANARY}", llm_client=NoNetworkClient())
    assert note["used_llm"] is False
    visible = PrivacyGateway().tool_result("list_skills", {"skills": skill_catalog("cfDNA QC")}, artifacts=set())
    assert CANARY not in json.dumps(visible)
    assert not any(s["source"] == "user" for s in visible["skills"])


def test_legacy_sdk_boundary_rejects_unstructured_data_before_network(monkeypatch, tmp_path):
    from liquidbiopsy_agent.agent.llm import LLMClient
    monkeypatch.setenv("LIQUIDBIOPSY_CONFIG_DIR", str(tmp_path))
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=lambda **kw: pytest.fail("Unexpected network client")))
    client = LLMClient(provider="openai", model="gpt-test", api_key="test-key")
    assert client.complete(CANARY) is None
    assert client.last_error_kind == "privacy_boundary"
    prompt = summary_prompt("Interpret the local counts.", context={"sample_count": 8, "records": [CANARY]}, message="Can I run QC?")
    assert CANARY not in prompt and "8" in prompt and "Can I run QC?" in prompt


def test_raw_table_remains_embedded_in_local_report_not_model_payload(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
    monkeypatch.setenv("LIQUIDBIOPSY_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT", str(tmp_path / "outputs"))
    source = tmp_path / "source"
    source.mkdir()
    with conversation_scope("privacy-report"):
        root = ConversationStore().source_workspace("privacy-report", source)
        table = root / "quantification.csv"
        table.write_text(f"sample_id,estimate\n{CANARY},10\nsecond,20\n")
        tools = ScientificTools(state=ShellState(active_path=str(source)), graph=None,
                                thread_id="privacy-report", emit=lambda e: None, cancel_event=threading.Event(), artifacts=[str(table)])
        gateway = PrivacyGateway()
        result = tools.call("read_artifact", {"path": artifact_id(table)})
        assert CANARY not in json.dumps(gateway.tool_result("read_artifact", result, artifacts=tools.artifacts))
        report = tools.call("publish_report", {"title": "Measured estimates", "findings": ["Two observations have mean estimate 15."],
                            "limitations": ["Research-only; no clinical interpretation."], "artifact_ids": [artifact_id(table)]})
        from pathlib import Path
        assert CANARY in Path(report["report_path"]).read_text()
        wire = gateway.tool_result("publish_report", report, artifacts=tools.artifacts)
        assert CANARY not in json.dumps(wire) and str(root) not in json.dumps(wire)


def test_task_input_titles_match_user_handles_without_disclosing_filenames():
    gateway = PrivacyGateway()
    question = gateway.message('Run QC only for private_intron.csv.')
    payload = gateway.tool_result('inspect_workspace', {'tasks': [
        {'key': 'assay_qc_a', 'title': 'Cell Free Rna: QC · private_intron.csv', 'ready': True},
        {'key': 'assay_qc_b', 'title': 'Cell Free Rna: QC · private_all.csv', 'ready': True},
    ]}, artifacts=[])
    titles = [t['title'] for t in payload['tasks']]
    assert 'private_intron.csv' not in json.dumps(payload)
    assert 'private_all.csv' not in json.dumps(payload)
    assert titles[0] != titles[1]
    assert titles[0].split(' · ')[1] in question


def test_report_retains_selected_results_beyond_six(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
    from pathlib import Path
    monkeypatch.setenv("LIQUIDBIOPSY_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT", str(tmp_path / "outputs"))
    source=tmp_path/"source";source.mkdir()
    with conversation_scope("many-results"):
        root=ConversationStore().source_workspace("many-results",source)
        files=[]
        for i in range(8):
            for suffix,content in [(".csv","count\n1\n"),(".svg",'<svg xmlns="http://www.w3.org/2000/svg"/>')]:
                path=root/f"result_{i}{suffix}";path.write_text(content);files.append(str(path))
        tools=ScientificTools(state=ShellState(active_path=str(source)),graph=None,thread_id="many-results",
            emit=lambda e:None,cancel_event=threading.Event(),artifacts=files)
        report=tools.call("publish_report",{"title":"All selected results","findings":["Eight completed steps."],
            "limitations":["Synthetic report fixture; no scientific inference."],
            "artifact_ids":[artifact_id(Path(p)) for p in files]})
        content=Path(report["report_path"]).read_text()
        assert content.count("### ")==16
        assert "result_7.csv" in content and "result_7.svg" in content


def test_prediction_summary_retains_counts_without_identifiers(tmp_path):
    path = tmp_path/'prediction_study_summary.json'
    path.write_text(json.dumps({'input_features':512,'validation_samples':384,'chosen_model':'rbf_svm',
                                'sample_id':CANARY,'input_sha256':{CANARY:SEQUENCE}}))
    result = summarize_artifact(path)
    assert result['role'] == 'completed prediction study summary'
    assert result['summary']['input_features'] == 512
    assert CANARY not in json.dumps(result) and SEQUENCE not in json.dumps(result)
