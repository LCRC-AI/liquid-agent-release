from pathlib import Path
import json

import pytest
from fastapi.testclient import TestClient

from liquidbiopsy_agent.agent.assistant import scan_project_profile
from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
from liquidbiopsy_agent.web.app import create_app


def test_new_conversation_ignores_legacy_and_other_chat_outputs(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "sample.bed").write_text("chr1\t10\t30\n")
    legacy = source / "assistant" / "reports"
    legacy.mkdir(parents=True)
    (legacy / "old.md").write_text("# Old dataset-wide report")
    store = ConversationStore()
    first = store.source_workspace("first", source)
    folder = first / "assistant" / "reports"
    folder.mkdir(parents=True)
    report = folder / "autopilot_report_first.md"
    report.write_text("# First chat")
    with conversation_scope("first"):
        original = scan_project_profile(source)
    with conversation_scope("second"):
        fresh = scan_project_profile(source)
    assert Path(original.dataset_root) == first
    assert str(report) in original.assistant_report_files
    assert fresh.assistant_report_files == []
    assert fresh.dataset_root != original.dataset_root
    assert (source / "sample.bed").read_text() == "chr1\t10\t30\n"
    assert Path(fresh.input_path) == source


def test_trash_restore_purge_leave_inputs_and_other_chat_untouched(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    raw = source / "sample.bed"
    raw.write_text("chr1\t10\t30\n")
    store = ConversationStore()
    first = store.source_workspace("first", source)
    second = store.source_workspace("second", source)
    (first / "intermediate.txt").write_text("partial")
    (second / "intermediate.txt").write_text("other")
    store.trash("first", {"id": "first", "messages": [{"body": "A prior result"}]})
    with pytest.raises(ValueError, match="Trash"):
        store.source_workspace("first", source)
    assert store.for_source(source) == ["second"]
    assert store.restore("first")["snapshot"]["messages"]
    assert (first / "intermediate.txt").exists()
    store.trash("first")
    store.purge("first")
    assert not first.exists()
    assert raw.exists() and (second / "intermediate.txt").exists()
    with pytest.raises(ValueError):
        store.ensure("first")


def test_web_conversation_owned_results_and_recycle_lifecycle(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "sample.bed").write_text("chr1\t10\t30\n")
    client = TestClient(create_app())
    store = ConversationStore()
    sessions = {}
    for key in ["one", "two"]:
        sid = client.post("/api/session", json={"conversation_id": key}).json()["session_id"]
        sessions[key] = sid
        assert client.post(f"/api/session/{sid}/sources", json={"path": str(source)}).status_code == 200
    owned = store.source_workspace("one", source)
    folder = owned / "assistant" / "reports"
    folder.mkdir(parents=True)
    report = folder / "autopilot_report_test.md"
    report.write_text("# Scientific result")
    assert client.get(f"/api/session/{sessions['one']}/results").json()["artifacts"]
    assert not client.get(f"/api/session/{sessions['two']}/results").json()["artifacts"]
    assert client.request("DELETE", "/api/agent/threads/one", json={"snapshot": {"id": "one", "title": "My results", "messages": []}}).status_code == 200
    assert not report.exists()
    trashed = store.read("one")
    assert (Path(trashed["trash_output_root"]) / report.relative_to(Path(trashed["output_root"]))).read_text() == "# Scientific result"
    assert client.get(f"/api/session/{sessions['one']}/results").status_code == 404
    assert client.post("/api/conversations/one/restore").status_code == 200
    assert client.get(f"/api/session/{sessions['one']}/results").json()["artifacts"]
    assert client.delete("/api/agent/threads/one").status_code == 200
    assert client.delete("/api/conversations/one/purge").status_code == 200
    assert not report.exists() and source.exists()
    assert client.get(f"/api/session/{sessions['two']}/results").status_code == 200


def test_source_removal_trashes_related_conversations_without_deleting_inputs(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    store = ConversationStore()
    for thread in ["a", "b"]:
        store.source_workspace(thread, source)
    client = TestClient(create_app())
    store.ensure("unrelated")
    response = client.post("/api/conversations/trash", json={
        "source_paths": [str(source)],
        "snapshot_cache": [{"id": "b", "messages": [{"body": "Secondary source chat"}]}, {"id": "unrelated"}],
    })
    assert response.status_code == 200
    assert {r["id"] for r in response.json()["conversations"]} == {"a", "b"}
    assert store.for_source(source) == []
    assert source.exists()
    assert store.read("b")["snapshot"]["messages"][0]["body"] == "Secondary source chat"
    assert store.read("unrelated")["status"] == "active"


def test_bound_session_cannot_redirect_execution_to_another_conversation(tmp_path):
    from liquidbiopsy_agent.web.assistant_service import _conversation_thread
    from liquidbiopsy_agent.web.session_service import WebSession
    session = WebSession(session_id="s", active_path=str(tmp_path), conversation_id="owner")
    assert _conversation_thread(session, None) == "owner"
    with pytest.raises(ValueError, match="different conversation"):
        _conversation_thread(session, "different-chat")


def test_uploaded_attachments_follow_conversation_trash_and_purge():
    import base64
    client = TestClient(create_app())
    sid = client.post("/api/session", json={"conversation_id": "uploads"}).json()["session_id"]
    response = client.post(f"/api/session/{sid}/uploads", json={"files": [{
        "name": "assay-notes.txt", "content_base64": base64.b64encode(b"Assay notes").decode(),
    }]})
    assert response.status_code == 200
    path = Path(response.json()["files"][0]["path"])
    assert path.is_relative_to(ConversationStore().output_root("uploads"))
    assert client.delete("/api/agent/threads/uploads").status_code == 200
    assert not path.exists()
    assert client.post("/api/conversations/uploads/restore").status_code == 200
    assert path.read_text() == "Assay notes"
    client.delete("/api/agent/threads/uploads")
    assert client.delete("/api/conversations/uploads/purge").status_code == 200
    assert not path.exists()


def test_restored_plan_replays_its_own_completions_without_rewriting_history(tmp_path):
    import json
    from liquidbiopsy_agent.agent.ledger import PlanLedger
    from liquidbiopsy_agent.web.assistant_service import _latest_ledger_plan_payload
    ledger = PlanLedger(tmp_path)
    ledger.root.mkdir(parents=True, exist_ok=True)
    plan = {"plan_id": "plan_001", "recommended_task_key": "qc", "tasks": [
        {"task_key": "qc", "ready": True}, {"task_key": "plot", "ready": True}],
        "workflow_steps": [{"task_key": "qc", "status": "next", "ready": True},
                           {"task_key": "plot", "status": "ready", "ready": True}]}
    path = ledger.root / "plan_001.json"
    path.write_text(json.dumps(plan))
    before = path.read_bytes()
    ledger.write_run(plan_id="plan_001", task_key="qc", title="QC", status="completed")
    ledger.write_run(plan_id="other-plan", task_key="plot", title="Plot", status="completed")
    restored, _ = _latest_ledger_plan_payload(tmp_path)
    assert not restored["tasks"][0]["ready"]
    assert restored["workflow_steps"][0]["status"] == "completed"
    assert restored["tasks"][1]["ready"]
    assert restored["recommended_task_key"] == "plot"
    assert path.read_bytes() == before


def test_cancelled_status_does_not_hide_a_still_draining_writer():
    import threading
    from liquidbiopsy_agent.web.job_manager import JobManager
    manager = JobManager()
    job = manager.create_job(session_id="s", kind="task")
    finish = threading.Event()
    job.thread = threading.Thread(target=finish.wait)
    job.thread.start()
    try:
        job.status = "cancelled"
        assert manager.active_jobs(session_id="s") == []
        assert manager.pending_writers("s") == [job]
    finally:
        finish.set()
        job.thread.join()
    assert manager.pending_writers("s") == []


def test_indices_move_on_data_disk_and_purge_keeps_only_an_opaque_guard(tmp_path, monkeypatch):
    import json
    from liquidbiopsy_agent.agent.conversations import identity
    monkeypatch.delenv("LIQUID_BIOPSY_TASK_STATE_ROOT")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path / "data-disk"))
    store = ConversationStore()
    workspace = store.source_workspace("disk-chat", tmp_path / "inputs")
    report = workspace / "report.md"
    report.write_text("A local result")
    assert store.root.is_relative_to(tmp_path / "data-disk")
    index = identity("disk-chat") + ".json"
    assert (store.root / "active" / index).exists()
    snapshot = {"id": "disk-chat", "messages": [{"body": "A private note"}], "runState": {"plans": [1]}}
    store.trash("disk-chat", snapshot)
    assert not (store.root / "active" / index).exists()
    assert (store.root / "trash" / index).exists()
    record = store.read("disk-chat")
    assert not report.exists()
    assert (Path(record["trash_output_root"]) / report.relative_to(Path(record["output_root"]))).read_text() == "A local result"
    assert store.restore("disk-chat")["snapshot"] == snapshot
    assert not (store.root / "trash" / index).exists()
    store.trash("disk-chat")
    store.purge("disk-chat")
    assert not (store.root / "trash" / index).exists()
    assert not (store.root / "active" / index).exists()
    assert not report.exists()
    assert json.loads((store.root / "deleted" / index).read_text()) == {"status": "deleted"}


def test_legacy_indices_migrate_without_recreating_deleted_conversations(tmp_path):
    import json
    from liquidbiopsy_agent.agent.conversations import identity
    store = ConversationStore()
    legacy = store.legacy_root / (identity("old-chat") + ".json")
    legacy.parent.mkdir(parents=True)
    record = {"id": "old-chat", "status": "trashed", "sources": [],
              "snapshot": {"id": "old-chat", "messages": [{"body": "Existing history"}]},
              "output_root": str(tmp_path / "missing-outputs")}
    legacy.write_text(json.dumps(record))
    assert store.list(status="trashed") == [record]
    assert not legacy.exists()
    store.purge("old-chat")
    legacy.write_text(json.dumps({**record, "status": "active"}))
    assert store.read("old-chat")["status"] == "deleted"
    assert not legacy.exists()
    assert store.list() == []


def test_runtime_storage_migrates_once_and_does_not_move_credentials(tmp_path):
    from liquidbiopsy_agent.agent.llm import get_user_config_dir
    from liquidbiopsy_agent.agent.task_storage import runtime_state_dir, task_state_root
    config = get_user_config_dir()
    config.mkdir(parents=True, exist_ok=True)
    credential = config / "llm-settings.json"
    credential.write_text("credential-fixture")
    for name in ("codex-runtime", "langgraph"):
        legacy = config / name
        legacy.mkdir()
        (legacy / "state.txt").write_text("old state")
        target = runtime_state_dir(name)
        assert target == task_state_root() / name
        assert (target / "state.txt").read_text() == "old state"
        assert not legacy.exists()
        assert runtime_state_dir(name) == target
    assert credential.read_text() == "credential-fixture"


def test_external_disk_appledouble_files_are_not_conversation_indices():
    from liquidbiopsy_agent.agent.conversations import identity
    store = ConversationStore()
    store.ensure("external-disk")
    store.trash("external-disk")
    name = "._" + identity("external-disk") + ".json"
    (store.root / "trash" / name).write_bytes(b"\x00\x05\xff\x00")
    store.legacy_root.mkdir(parents=True, exist_ok=True)
    (store.legacy_root / name).write_bytes(b"\x00\x05\xff\x00")
    assert [record["id"] for record in store.list(status="trashed")] == ["external-disk"]


def test_disconnected_disk_does_not_silently_create_a_different_task_store(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent import task_storage
    monkeypatch.delenv("LIQUID_BIOPSY_TASK_STATE_ROOT")
    for name in ("LIQUID_BIOPSY_DATA_ROOT", "LIQUID_BIOPSY_DATA_ROOT_MACOS",
                 "LIQUID_BIOPSY_DATA_ROOT_WINDOWS", "LIQUID_BIOPSY_DATA_ROOT_UBUNTU"):
        monkeypatch.delenv(name, raising=False)
    disk = tmp_path / "mounted-disk"
    disk.mkdir()
    location = task_storage.get_user_config_dir() / "task-storage-location.json"
    location.parent.mkdir(parents=True, exist_ok=True)
    location.write_text(json.dumps({"data_root": str(disk)}))
    monkeypatch.setattr(task_storage, "get_data_root", lambda: disk)
    assert task_storage.task_state_root() == disk / ".liquid-agent"
    disk.rename(tmp_path / "disconnected-disk")
    monkeypatch.setattr(task_storage, "get_data_root", lambda: tmp_path / "fallback")
    with pytest.raises(FileNotFoundError, match="Reconnect"):
        task_storage.task_state_root()
    assert not (tmp_path / "fallback").exists()


def test_failed_runtime_migration_keeps_legacy_state_and_no_partial_destination(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent import task_storage
    from liquidbiopsy_agent.agent.llm import get_user_config_dir
    legacy = get_user_config_dir() / "codex-runtime"
    legacy.mkdir(parents=True)
    (legacy / "record.json").write_text("{}")
    def interrupted(*args, **kwargs):
        raise OSError("Disconnected disk")
    monkeypatch.setattr(task_storage.shutil, "copytree", interrupted)
    with pytest.raises(OSError, match="Disconnected"):
        task_storage.runtime_state_dir("codex-runtime")
    assert (legacy / "record.json").is_file()
    assert not (task_storage.task_state_root() / "codex-runtime").exists()


def test_trash_moves_complete_owned_tree_and_drains_before_move(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent import codex_runtime
    store = ConversationStore()
    source = tmp_path / "input"
    source.mkdir()
    (source / "original.csv").write_text("original")
    workspace = store.source_workspace("physical-trash", source)
    owned = Path(store.read("physical-trash")["output_root"])
    for name in ["reports/result.md", "preprocessed/intermediate.csv", "visualisation/plot.png"]:
        path = workspace / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)
    (owned / "uploads").mkdir()
    (owned / "uploads/attachment.txt").write_text("attachment")
    class Runtime:
        def pause_thread(self, thread_id):
            assert store.read(thread_id)["status"] == "trashed"
            assert owned.is_dir(), "Writers must be drained before moving their files"
    monkeypatch.setattr(codex_runtime, "get_codex_runtime", lambda: Runtime())
    client = TestClient(create_app())
    response = client.delete("/api/agent/threads/physical-trash")
    assert response.status_code == 200
    target = Path(response.json()["trash_output_root"])
    assert "trash" in target.parts and not owned.exists()
    assert (target / "uploads/attachment.txt").read_text() == "attachment"
    assert (target / workspace.relative_to(owned) / "preprocessed/intermediate.csv").is_file()
    assert store.restore("physical-trash")["output_root"] == str(owned)
    assert not target.exists() and (owned / "uploads/attachment.txt").is_file()
    assert (source / "original.csv").read_text() == "original"


def test_interrupted_trash_move_can_retry_and_restore_never_overwrites(tmp_path, monkeypatch):
    store = ConversationStore()
    owned = store.output_root("move-retry")
    (owned / "result.txt").write_text("keep")
    rename = Path.rename
    def disconnected(path, target):
        if path == owned:
            raise OSError("disk disconnected during move")
        return rename(path, target)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", disconnected)
        with pytest.raises(OSError, match="disconnected"):
            store.trash("move-retry")
    assert store.read("move-retry")["status"] == "trashed"
    assert (owned / "result.txt").read_text() == "keep"
    record = store.trash("move-retry")
    target = Path(record["trash_output_root"])
    assert not owned.exists() and (target / "result.txt").is_file()
    owned.mkdir()
    (owned / "unrelated.txt").write_text("do not overwrite")
    with pytest.raises(ValueError, match="Both original"):
        store.restore("move-retry")
    assert (owned / "unrelated.txt").read_text() == "do not overwrite"
    assert (target / "result.txt").read_text() == "keep"


def test_interrupted_purge_keeps_owner_and_can_resume(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent import conversations
    store = ConversationStore()
    owned = store.output_root("purge-retry")
    (owned / "intermediates").mkdir()
    (owned / "intermediates/result.txt").write_text("partial")
    target = Path(store.trash("purge-retry")["trash_output_root"])
    with monkeypatch.context() as patch:
        def disconnected(*args, **kwargs):
            raise OSError("disk disconnected during purge")
        patch.setattr(conversations.shutil, "rmtree", disconnected)
        with pytest.raises(OSError, match="disconnected"):
            store.purge("purge-retry")
    assert (target / ".owner.json").is_file()
    with pytest.raises(ValueError, match="Permanent deletion"):
        store.restore("purge-retry")
    store.purge("purge-retry")
    assert not owned.exists() and not target.exists()
    assert store.read("purge-retry")["status"] == "deleted"


def test_trash_refuses_symlink_and_preserves_external_payload(tmp_path):
    store = ConversationStore()
    owned = store.output_root("symlink")
    external = tmp_path / "external"
    owned.rename(external)
    owned.symlink_to(external, target_is_directory=True)
    with pytest.raises(ValueError, match="unowned"):
        store.trash("symlink")
    assert (external / ".owner.json").is_file()


@pytest.mark.parametrize("method,url", [
    ("GET", "/api/conversations/trash"),
    ("DELETE", "/api/agent/threads/offline"),
    ("POST", "/api/conversations/offline/restore"),
    ("DELETE", "/api/conversations/offline/purge"),
    ("POST", "/api/conversations/status"),
])
def test_offline_disk_returns_retryable_json_not_server_traceback(tmp_path, monkeypatch, method, url):
    import json
    from liquidbiopsy_agent.agent.llm import get_user_config_dir
    config = get_user_config_dir()
    config.mkdir(parents=True)
    (config / "task-storage-location.json").write_text(json.dumps({"data_root": str(tmp_path / "offline-disk")}))
    for name in ["LIQUID_BIOPSY_TASK_STATE_ROOT", "LIQUID_BIOPSY_DATA_ROOT", "LIQUID_BIOPSY_DATA_ROOT_MACOS",
                 "LIQUID_BIOPSY_DATA_ROOT_WINDOWS", "LIQUID_BIOPSY_DATA_ROOT_UBUNTU"]:
        monkeypatch.delenv(name, raising=False)
    response = TestClient(create_app()).request(method, url, json={"ids": ["offline"]})
    assert response.status_code == 503
    assert response.json()["code"] == "storage_unavailable"
    assert "Reconnect" in response.json()["detail"]
    assert "Traceback" not in response.text
    assert not (tmp_path / "offline-disk").exists()


def test_status_reconciles_deleted_cached_ids_without_creating_unknown_chats():
    store = ConversationStore()
    store.ensure("active")
    store.trash("trash")
    store.trash("deleted")
    store.purge("deleted")
    response = TestClient(create_app()).post("/api/conversations/status", json={"ids": ["active", "trash", "deleted", "unknown"]})
    assert response.json()["conversations"] == [
        {"id": "active", "status": "active"}, {"id": "trash", "status": "trashed"},
        {"id": "deleted", "status": "deleted"}, {"id": "unknown", "status": "unknown"},
    ]
    assert store.read("unknown") is None


def test_runtime_deletion_failure_is_reported_and_retry_removes_history(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent import codex_runtime
    runtime = codex_runtime.CodexConversationRuntime(root=tmp_path / "runtime")
    directory = runtime._directory("history")
    directory.mkdir(parents=True)
    (directory / "transcript.json").write_text("private history")
    with monkeypatch.context() as patch:
        def denied(*args, **kwargs):
            raise PermissionError("runtime file locked")
        patch.setattr(codex_runtime.shutil, "rmtree", denied)
        with pytest.raises(PermissionError, match="locked"):
            runtime.delete_thread("history")
    assert (directory / "transcript.json").exists()
    runtime.delete_thread("history")
    assert not directory.exists()


def test_web_partial_runtime_purge_cannot_be_restored_and_can_retry(monkeypatch):
    from liquidbiopsy_agent.agent import langgraph_runtime
    store = ConversationStore()
    owned = store.output_root("partial-runtime")
    (owned / "output.txt").write_text("fixture")
    store.trash("partial-runtime")
    class Runtime:
        fail = True
        def delete_thread(self, thread_id):
            if self.fail:
                raise PermissionError("runtime history is locked")
    runtime = Runtime()
    monkeypatch.setattr(langgraph_runtime, "get_liquid_agent_runtime", lambda: runtime)
    client = TestClient(create_app())
    response = client.delete("/api/conversations/partial-runtime/purge")
    assert response.status_code == 503
    record = store.read("partial-runtime")
    assert record["status"] == "trashed" and record["purge_started"]
    assert Path(record["trash_output_root"]).is_dir()
    assert client.post("/api/conversations/partial-runtime/restore").status_code == 409
    runtime.fail = False
    assert client.delete("/api/conversations/partial-runtime/purge").status_code == 200
    assert not Path(record["trash_output_root"]).exists()


def test_turn_waiting_for_runtime_lock_cannot_restart_a_trashed_task(tmp_path, monkeypatch):
    import threading
    from liquidbiopsy_agent.agent.codex_runtime import CodexConversationRuntime
    store = ConversationStore()
    store.ensure("waiting-turn")
    runtime = CodexConversationRuntime(root=tmp_path / "runtime")
    lock = runtime._lock("waiting-turn")
    waiting = threading.Event()
    errors = []
    invoked = []
    def get_lock(thread_id):
        waiting.set()
        return lock
    monkeypatch.setattr(runtime, "_lock", get_lock)
    monkeypatch.setattr(runtime, "_invoke", lambda **kwargs: invoked.append(True))
    def invoke():
        try:
            runtime.invoke(graph=None, thread_id="waiting-turn", shell_state=None, message="queued")
        except ValueError as exc:
            errors.append(str(exc))
    with lock:
        worker = threading.Thread(target=invoke)
        worker.start()
        assert waiting.wait(timeout=3)
        store.trash("waiting-turn")
    worker.join(timeout=3)
    assert not worker.is_alive() and errors and not invoked


def test_purge_tolerates_disappearing_exfat_sidecars(tmp_path,monkeypatch):
    from liquidbiopsy_agent.agent import conversations
    store=ConversationStore();root=store.output_root('sidecars')
    (root/'memory').mkdir();(root/'memory'/'data.json').write_text('{}')
    (root/'._memory').write_bytes(b'macOS metadata')
    target=Path(store.trash('sidecars')['trash_output_root'])
    original=conversations.remove_generated_tree
    def remove_and_drop_sidecar(path):
        original(path)
        (target/'._memory').unlink(missing_ok=True)
    monkeypatch.setattr(conversations,'remove_generated_tree',remove_and_drop_sidecar)
    store.purge('sidecars')
    assert store.read('sidecars')['status']=='deleted'
    assert not target.exists()


def test_remove_tree_does_not_hide_permission_errors(tmp_path,monkeypatch):
    from liquidbiopsy_agent.agent import conversations
    def denied(path,*,onerror):
        error=PermissionError('locked')
        onerror(None,str(path),(PermissionError,error,None))
    monkeypatch.setattr(conversations.shutil,'rmtree',denied)
    with pytest.raises(PermissionError):conversations.remove_generated_tree(tmp_path/'owned')


def test_late_ledger_read_does_not_recreate_purged_workspace(tmp_path):
    from liquidbiopsy_agent.agent.ledger import PlanLedger
    source = tmp_path / 'source'
    source.mkdir()
    store = ConversationStore()
    workspace = store.source_workspace('late-ledger-read', source)
    output = store.output_root('late-ledger-read')
    store.trash('late-ledger-read')
    store.purge('late-ledger-read')
    assert not output.exists()
    # A previously started results request may still hold this old path.
    ledger = PlanLedger(workspace)
    assert ledger.summary()['plan_count'] == 0
    assert ledger.latest_plan() is None
    assert not output.exists()
