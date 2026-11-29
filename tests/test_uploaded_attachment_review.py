from __future__ import annotations

import base64
import hashlib
import json
import os
import queue
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from liquidbiopsy_agent.agent import uploaded_attachment_review as review
from liquidbiopsy_agent.agent.conversations import ConversationStore
from liquidbiopsy_agent.agent.privacy import PrivacyGateway
from liquidbiopsy_agent.agent.scientific_tools import Inspect, Plan, Run, ScientificTools, TOOL_MODELS
from liquidbiopsy_agent.shell import ShellState
from liquidbiopsy_agent.web.schemas import ChatRequest
from liquidbiopsy_agent.web.uploads import store_uploads

CSV = ("sample_id,patient_id,gene,chrom,pos,ref,alt,vaf,PRIVATE_HEADER_CANARY\n"
       "S_PRIVATE_1,P_PRIVATE_1,GENE_PRIVATE,chrSECRET,123456789,A,C,0.123456789,ROW_PRIVATE\n"
       "S_PRIVATE_2,P_PRIVATE_1,GENE_PRIVATE,chrSECRET,987654321,G,T,0.987654321,ROW_PRIVATE\n"
       "S_PRIVATE_2,P_PRIVATE_1,GENE_PRIVATE,chrSECRET,123,A,C,0.321,ROW_PRIVATE\n").encode()


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for key, name in {
        "LIQUIDBIOPSY_CONFIG_DIR": "config", "LIQUID_BIOPSY_DATA_ROOT": "data",
        "LIQUID_BIOPSY_TASK_STATE_ROOT": "state", "LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT": "outputs",
        "LIQUID_BIOPSY_SKILLS_ROOT": "skills", "LIQUID_BIOPSY_USER_INFO_ROOT": "user-info",
    }.items():
        monkeypatch.setenv(key, str(tmp_path / name))
    for key in ("LIQUID_AGENT_USER_DATA_DIR", "LIQUIDBIOPSY_LLM_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")
    monkeypatch.setenv("LIQUID_AGENT_DISABLE_PAGE_CLOSE_MONITOR", "1")


def upload(content=CSV, *, thread="owner", name="private-patient-variants.csv", mime="text/csv"):
    return store_uploads(thread, [{"name": name, "type": mime,
        "content_base64": base64.b64encode(content).decode()}])[0]


def bound(item, thread="owner"):
    return review.bind_message_uploads(thread, [item["attachment_id"]])


def tool(capabilities=(), thread="owner", state=None, cancel=None):
    return ScientificTools(state=state or ShellState(), graph=SimpleNamespace(), thread_id=thread,
        emit=lambda e: None, cancel_event=cancel or threading.Event(), message_uploads=capabilities)


def snapshot(root):
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}


def test_single_upload_counts_no_sources_no_jobs_and_no_parent_reads(tmp_path, monkeypatch):
    item = upload()
    sibling = upload(b"PRIVATE_OTHER_FILE_CONTENT\n", name="not-selected.csv")
    capability = bound(item)
    root = Path(item["path"]).parents[1]
    before = snapshot(root)
    reads = []
    native = review._safe_file
    def observed(path, **kwargs):
        reads.append(path)
        return native(path, **kwargs)
    monkeypatch.setattr(review, "_safe_file", observed)
    state = ShellState()
    tools = tool(capability, state=state)
    result = tools.call("inspect_workspace", {"attachment_id": item["attachment_id"]})
    safe = PrivacyGateway().tool_result("inspect_workspace", result, artifacts=set())
    counts = safe["uploaded_attachment_review"]["counts"]
    assert counts == {"row_count": 3, "column_count": 9, "malformed_row_count": 0,
        "sample_count": 2, "patient_count": 1, "timepoint_count": 0,
        "rows_missing_sample": 0, "rows_missing_patient": 0, "rows_missing_timepoint": 3}
    assert safe["uploaded_attachment_review"]["role"] == "variant_table"
    assert safe["tasks"] == [] and not safe["analysis_started"] and not safe["source_registered"]
    assert not tools.runs and not tools.artifacts and not tools.workspace_changed and not tools.plan_changed
    assert state.active_path is None and not state.data_sources and state.assistant_plan is None
    assert Path(sibling["path"]) not in reads
    assert set(reads) == {root / ".owner.json", Path(item["path"]),
        Path(item["path"]).parent / ".receipts" / (item["attachment_id"][7:] + ".json")}
    assert snapshot(root) == before
    wire = json.dumps(safe)
    for secret in ("PRIVATE", "private-patient", "chrSECRET", "123456789", "0.987654321", str(root)):
        assert secret not in wire


def test_receipt_is_persistent_local_and_context_has_no_path_name_or_hash():
    item = upload(name="../../sensitive patient.csv")
    receipt = bound(item)[0].receipt
    assert receipt.name == "sensitive patient.csv"
    assert receipt.sha256 == hashlib.sha256(CSV).hexdigest()
    context = review.upload_context(bound(item))
    assert context == [{"attachment_id": item["attachment_id"], "format": "csv", "size_bytes": len(CSV)}]
    assert "patient" not in json.dumps(context) and receipt.sha256 not in json.dumps(context)


@pytest.mark.parametrize("ids", [["../escape"], ["upload:" + "0" * 32] * 2, ["upload:" + "0" * 32] * 17])
def test_invalid_ids_rejected(ids):
    with pytest.raises((ValueError, OSError)):
        review.bind_message_uploads("owner", ids)


def test_cross_thread_and_unselected_prior_file_rejected():
    item = upload()
    upload(thread="other")
    with pytest.raises((ValueError, OSError)):
        review.bind_message_uploads("other", [item["attachment_id"]])
    with pytest.raises(ValueError, match="current message"):
        tool().call("inspect_workspace", {"attachment_id": item["attachment_id"]})
    # An explicit later selection re-attests the same immutable file.
    assert tool(bound(item)).call("inspect_workspace", {"attachment_id": item["attachment_id"]})["uploaded_attachment_review"]["status"] == "reviewed"


@pytest.mark.parametrize("tamper", ["content", "receipt", "foreign-owner", "path-escape", "extra-key", "bytes"])
def test_tampered_receipts_or_input_never_inspected(tamper):
    item = upload()
    capability = bound(item)
    path = Path(item["path"])
    receipt_path = path.parent / ".receipts" / (item["attachment_id"][7:] + ".json")
    record = json.loads(receipt_path.read_text())
    if tamper == "content":
        path.write_bytes(CSV + b"changed")
    else:
        if tamper == "receipt": record["name"] = "changed.csv"
        if tamper == "foreign-owner": record["thread_id"] = "other"
        if tamper == "path-escape": record["stored_name"] = "../not-selected.csv"
        if tamper == "extra-key": record["permission"] = True
        if tamper == "bytes": record["size_bytes"] += 1
        receipt_path.write_text(json.dumps(record))
    with pytest.raises((ValueError, OSError)):
        tool(capability).call("inspect_workspace", {"attachment_id": item["attachment_id"]})


@pytest.mark.parametrize("target,alias", [("file", "symlink"), ("receipt", "symlink"),
    ("directory", "symlink"), ("file", "hardlink"), ("receipt", "hardlink")])
def test_aliases_refused(tmp_path, target, alias):
    item = upload()
    path = Path(item["path"])
    selected = path if target == "file" else path.parent / ".receipts" / (item["attachment_id"][7:] + ".json") if target == "receipt" else path.parent
    outside = tmp_path / "outside"
    if alias == "hardlink":
        os.link(selected, outside)
    else:
        selected.rename(outside)
        selected.symlink_to(outside, target_is_directory=target == "directory")
    with pytest.raises((ValueError, OSError)):
        bound(item)


@pytest.mark.parametrize("content,name,reason", [
    (b"not a scientific table", "notes.txt", "unsupported_format"),
    (b"sample_id,sample_id\na,b\n", "data.csv", "duplicate_columns"),
    (b"\xff", "data.csv", "unreadable_delimited_table"),
    (b"", "empty.csv", "unreadable_delimited_table"),
])
def test_readable_unsupported_without_any_rows_or_claims(content, name, reason):
    item = upload(content, name=name)
    result = tool(bound(item)).call("inspect_workspace", {"attachment_id": item["attachment_id"]})
    assert result["uploaded_attachment_review"]["reason"] == reason
    assert not result["analysis_started"] and not result["source_registered"]
    assert "counts" not in result["uploaded_attachment_review"]


@pytest.mark.parametrize("limit,value,reason", [("MAX_REVIEW_BYTES", 1, "review_byte_limit"),
    ("MAX_ROWS", 1, "review_row_limit"), ("MAX_COLUMNS", 1, "review_column_limit")])
def test_review_bounds_reject_not_truncated_success(monkeypatch, limit, value, reason):
    item = upload()
    monkeypatch.setattr(review, limit, value)
    result = review.inspect_message_upload("owner", item["attachment_id"], bound(item))
    assert result["reason"] == reason and result["status"] == "unsupported"


def test_sample_metadata_missing_counts_and_malformed_rows():
    item = upload(b"sample_id\tpatient_id\tvisit\nS1\tP1\t0\nS1\tP1\tNA\nS2\t\t2\nbad\n", name="meta.tsv")
    result = review.inspect_message_upload("owner", item["attachment_id"], bound(item))
    assert result["role"] == "sample_metadata"
    assert result["counts"] == {"row_count": 4, "column_count": 3, "malformed_row_count": 1,
        "sample_count": 2, "patient_count": 1, "timepoint_count": 2,
        "rows_missing_sample": 0, "rows_missing_patient": 1, "rows_missing_timepoint": 1}


def test_cancellation_stops_before_tool_or_read(monkeypatch):
    item = upload()
    event = threading.Event(); event.set()
    with pytest.raises(InterruptedError):
        review.bind_message_uploads("owner", [item["attachment_id"]], cancel_event=event)
    with pytest.raises(InterruptedError):
        tool(bound(item), cancel=event).call("inspect_workspace", {"attachment_id": item["attachment_id"]})
    assert not list(Path(item["path"]).parents[1].rglob("*.method.json"))


def test_closed_second_boundary_rejects_upstream_injection():
    value = {"attachment_id": "upload:" + "a" * 32, "status": "reviewed", "role": "variant_table",
        "schema_roles": ["sample", "gene", "PRIVATE_HEADER"],
        "counts": {"row_count": 3, "sample_count": True, "PRIVATE_HEADER": 42, "patient_count": -1},
        "rows": ["PRIVATE_ROW"], "path": "/private/tmp/SECRET", "analysis_started": True}
    safe = review.safe_upload_review(value)
    assert safe["counts"] == {"row_count": 3}
    assert safe["schema_roles"] == ["sample", "gene"]
    assert not safe["analysis_started"] and "PRIVATE" not in json.dumps(safe)
    assert not safe["source_registered"]


def test_all_tools_remain_and_attachment_id_cannot_authorize_plan_or_run():
    # All original workbench tools must remain available as the registry grows.
    original_tools = {
        "analyze_figure_selection", "attach_source", "compare_linked_rna", "compare_prediction_studies",
        "configure_assay", "configure_cfrna_peaks", "configure_cfrna_targets",
        "configure_cna_monitoring", "configure_ddpcr_clustering", "configure_exai_representation",
        "configure_fragment_length_tf", "configure_fragmentation_origin",
        "configure_genellm_representation", "configure_lcms_features", "configure_lcms_qc",
        "configure_metadata", "configure_multiomics", "configure_proteomics_statistics",
        "configure_read_error_model", "configure_size_deconvolution", "inspect_prediction_study",
        "inspect_workspace", "list_results", "list_skills", "load_skill", "lookup_knowledge",
        "propose_plan", "propose_skill_change", "publish_report", "read_artifact", "read_linked_result",
        "read_task_memory", "remember_user", "run_analysis", "run_prediction_study",
        "search_literature", "set_reference", "write_task_memory",
    }
    assert original_tools <= TOOL_MODELS.keys()
    assert TOOL_MODELS["inspect_workspace"][0] is Inspect
    assert TOOL_MODELS["propose_plan"][0] is Plan
    assert TOOL_MODELS["run_analysis"][0] is Run
    Inspect.model_validate({"attachment_id": "upload:" + "a" * 32})
    with pytest.raises(ValidationError):
        Plan.model_validate({"attachment_id": "upload:" + "a" * 32, "task_keys": ["qc"], "rationale": "test"})
    with pytest.raises(ValidationError):
        Run.model_validate({"attachment_id": "upload:" + "a" * 32, "task_key": "qc"})


def test_chat_contract_rejects_paths_permissions_duplicates_and_oversized_list():
    assert ChatRequest(message="inspect", attachment_ids=["upload:" + "a" * 32]).attachment_ids
    for extra in ({"attachment_paths": ["/private/tmp/secret.csv"]}, {"permission": True},
                  {"attachment_ids": ["../escape"]}, {"attachment_ids": ["upload:" + "a" * 32] * 2}):
        with pytest.raises(ValidationError):
            ChatRequest.model_validate({"message": "inspect", **extra})


def test_web_upload_and_both_message_routes_propagate_opaque_ids(monkeypatch):
    from liquidbiopsy_agent.web import assistant_service
    from liquidbiopsy_agent.web.app import create_app
    seen = []
    def handle(sess, message, **kwargs):
        receipts = review.bind_message_uploads(kwargs["thread_id"], kwargs["attachment_ids"])
        seen.append(receipts[0].receipt.attachment_id)
        return {"reply": "Bound single file.", "route": "chat"}
    monkeypatch.setattr(assistant_service, "handle_message", handle)
    with TestClient(create_app()) as client:
        sid = client.post("/api/session", json={"conversation_id": "web-owner"}).json()["session_id"]
        response = client.post(f"/api/session/{sid}/uploads", json={"files": [{"name": "variants.csv", "type": "text/csv", "content_base64": base64.b64encode(CSV).decode()}]})
        item = response.json()["files"][0]
        body = {"message": "Inspect this file only.", "thread_id": "web-owner", "attachment_ids": [item["attachment_id"]]}
        assert client.post(f"/api/session/{sid}/message", json=body).status_code == 200
        result = client.post(f"/api/session/{sid}/message/job", json=body)
        assert result.status_code == 200
        job_id = result.json()["job_id"]
        import time
        for _ in range(100):
            job = client.get(f"/api/jobs/{job_id}").json()
            if job["status"] == "completed": break
            time.sleep(.01)
        assert job["status"] == "completed" and seen == [item["attachment_id"]] * 2
        for bad in ("/outside/file.csv", "upload:" + "a" * 31):
            assert client.post(f"/api/session/{sid}/message/job", json={**body, "attachment_ids": [bad]}).status_code == 422


class WireTransport:
    instances = []
    calls = []
    def __init__(self, **kwargs):
        self.events = queue.Queue(); self.requests = []; self.responses = []
        self.instances.append(self)
    def request(self, method, params, **kwargs):
        self.requests.append((method, params))
        if method in {"thread/start", "thread/resume"}:
            return {"thread": {"id": "wire-thread"}, "model": params["model"]}
        if method == "turn/start":
            for index, arguments in enumerate(self.calls):
                self.events.put({"method": "item/tool/call", "id": index, "params": {
                    "threadId": "wire-thread", "turnId": "turn", "tool": "inspect_workspace", "arguments": arguments}})
            self.events.put({"method": "item/completed", "params": {"threadId": "wire-thread", "turnId": "turn", "item": {"id": "answer", "type": "agentMessage", "phase": "final_answer", "text": "One selected table reviewed."}}})
            self.events.put({"method": "turn/completed", "params": {"threadId": "wire-thread", "turn": {"id": "turn", "status": "completed"}}})
            return {"turn": {"id": "turn"}}
        return {}
    def respond(self, identifier, result): self.responses.append(result)
    def reject(self, identifier): raise AssertionError("unexpected event rejection")
    def close(self): pass


def test_runtime_wire_history_and_explicit_reselection_are_not_broad_authority(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent import codex_runtime as cr
    monkeypatch.setattr(cr, "LLMClient", lambda **kwargs: SimpleNamespace(enabled=True, provider="openai", api_key="sk-ephemeral-test", model="gpt-6-luna"))
    monkeypatch.setattr(WireTransport, "instances", [])
    item = upload()
    monkeypatch.setattr(WireTransport, "calls", [{"attachment_id": item["attachment_id"]}])
    runtime = cr.CodexConversationRuntime(tmp_path / "runtime", transport_factory=WireTransport)
    state = ShellState()
    kwargs = dict(graph=SimpleNamespace(), thread_id="owner", shell_state=state, message="Inspect only the selected file; no analysis.")
    first = runtime.invoke(**kwargs, extras={"attachment_ids": [item["attachment_id"]]})
    assert first["route"] == "chat" and first["execution_results"] == [] and first["artifacts"] == []
    assert state.chat_history[-2]["attachment_ids"] == [item["attachment_id"]]
    transport = WireTransport.instances[-1]
    wire = json.dumps([r for m, r in transport.requests if m == "turn/start"] + transport.responses)
    for private in ("PRIVATE", "private-patient", "chrSECRET", "123456789", item["path"], item["name"]):
        assert private not in wire
    prompt = next(params["input"][0]["text"] for method, params in transport.requests if method == "turn/start")
    assert '"current_message_uploads"' in prompt and item["attachment_id"] in prompt
    runtime.invoke(**kwargs)  # Old local history is retained, but no file is re-authorized.
    response = WireTransport.instances[-1].responses[0]
    assert response["success"] is False
    safe = json.loads(response["contentItems"][0]["text"])
    assert safe["error"] == "ValueError"
    runtime.invoke(**kwargs, extras={"attachment_ids": [item["attachment_id"]]})
    assert WireTransport.instances[-1].responses[0]["success"] is True
    assert state.active_path is None and state.assistant_plan is None and not state.data_sources
    stored = json.loads(runtime._directory("owner").joinpath("state.json").read_text())
    assert stored["history"][-2]["attachment_ids"] == [item["attachment_id"]]
    assert "sk-ephemeral-test" not in json.dumps(stored)


def test_invalid_upload_binding_prevents_any_transport_start(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent import codex_runtime as cr
    monkeypatch.setattr(cr, "LLMClient", lambda **kwargs: SimpleNamespace(enabled=True, provider="openai", api_key="sk-test", model="gpt-6-luna"))
    monkeypatch.setattr(WireTransport, "instances", [])
    item = upload()
    Path(item["path"]).write_bytes(b"changed")
    runtime = cr.CodexConversationRuntime(tmp_path / "runtime", transport_factory=WireTransport)
    with pytest.raises(ValueError, match="receipt"):
        runtime.invoke(graph=SimpleNamespace(), thread_id="owner", shell_state=ShellState(), message="inspect",
            extras={"attachment_ids": [item["attachment_id"]]})
    assert WireTransport.instances == []
