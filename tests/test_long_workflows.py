"""Real scientific workers with deterministic orchestration (no network/model)."""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

import pytest

from liquidbiopsy_agent.agent.conversations import conversation_scope
from liquidbiopsy_agent.agent.langgraph_runtime import LiquidAgentGraphRuntime
from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
from liquidbiopsy_agent.shell import ShellState


RAW_TASKS = ["cfdna_raw_signal_analysis", "cfdna_raw_signal_visualization"]


def source(root: Path, offset: int = 0) -> Path:
    root.mkdir()
    for sample in range(3):
        (root / f"sample_{sample}.bedGraph").write_text("".join(
            f"chr1\t{i * 100}\t{(i + 1) * 100}\t{offset + (i % 7) + sample + 1}\n"
            for i in range(80)))
    return root


def fingerprints(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


def test_six_real_jobs_three_sources_and_reports_survive_runtime_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path))
    datasets = [source(tmp_path / name, offset) for name, offset in
                [("low", 0), ("medium", 100), ("high", 200)]]
    before = [fingerprints(p) for p in datasets]
    checkpoint = tmp_path / "graph.sqlite3"
    events = []
    state = ShellState(active_path=str(datasets[0]))
    cancel = threading.Event()
    with conversation_scope("long-real"):
        bridge = ScientificTools(state=state, graph=LiquidAgentGraphRuntime(checkpoint),
            thread_id="long-real", emit=events.append, cancel_event=cancel)
        bridge.call("attach_source", {"path": str(datasets[1])})
        bridge.call("attach_source", {"path": str(datasets[2])})
        for index in range(3):
            catalog = bridge.call("inspect_workspace", {"source_index": index})
            assert set(RAW_TASKS[:2]) <= {t["key"] for t in catalog["tasks"]}
            bridge.call("propose_plan", {"source_index": index, "task_keys": RAW_TASKS[:2],
                "rationale": "Synthetic long-task regression: measured summaries, then plots."})
            for key in RAW_TASKS:
                result = bridge.call("run_analysis", {"source_index": index, "task_key": key})
                assert result["completion_status"] == "completed", json.dumps(events, default=str, indent=2)
                assert result["executed_task_keys"] == [key], result
                assert result["generated_files"]
                assert all(Path(p).exists() for p in result["generated_files"]), result["generated_files"]
                if key == RAW_TASKS[0]:
                    import pandas as pd
                    tables = [p for p in result["generated_files"] if p.endswith("__sample_summary.csv")]
                    assert tables
                    summary = pd.read_csv(tables[0])
                    assert len(summary) == 3, "A folder selection must not silently analyze only one track"
                    assert summary.mean_signal.between(index * 100, index * 100 + 10).all()
                bridge.graph._connection.close()
                bridge.graph = LiquidAgentGraphRuntime(checkpoint)
            entries = [e for e in bridge.artifact_entries()
                       if e["path"] in result["generated_files"]]
            for entry in entries[:2]:
                bridge.call("read_artifact", {"path": entry["id"]})
            report = bridge.call("publish_report", {"source_index": index,
                "title": "Synthetic workflow verification", "findings": ["Two requested computations completed."],
                "limitations": ["Synthetic data; this test does not validate clinical inference."],
                "artifact_ids": [e["id"] for e in entries[:4]]})
            assert Path(report["report_path"]).is_file()
        assert len(bridge.runs) == 6
        assert len(bridge.reports) == 3
        assert sum(e.get("kind") == "task_completed" for e in events) == 6
        # No input file, dataset-local cache, or other generated file may change.
        assert [fingerprints(p) for p in datasets] == before
        # A fresh turn must see completed work and refuse an unrequested rerun.
        bridge.graph._connection.close()
        resumed = ScientificTools(state=state, graph=LiquidAgentGraphRuntime(checkpoint),
            thread_id="long-real", emit=events.append, cancel_event=cancel,
            artifacts=sorted(bridge.artifacts))
        with pytest.raises(ValueError, match="not runnable"):
            resumed.call("run_analysis", {"source_index": 0, "task_key": RAW_TASKS[0]})
        resumed.graph._connection.close()


def test_stop_after_completed_job_resumes_only_unfinished_work(tmp_path, monkeypatch):
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path))
    dataset = source(tmp_path / "coverage")
    before = fingerprints(dataset)
    checkpoint = tmp_path / "resume.sqlite3"
    state = ShellState(active_path=str(dataset))
    cancel = threading.Event()
    events = []
    def stop_at_boundary(event):
        events.append(event)
        if event.get("kind") == "task_completed":
            cancel.set()
    with conversation_scope("stop-resume-real"):
        graph = LiquidAgentGraphRuntime(checkpoint)
        bridge = ScientificTools(state=state, graph=graph, thread_id="stop-resume-real",
            emit=stop_at_boundary, cancel_event=cancel)
        bridge.call("propose_plan", {"task_keys": RAW_TASKS, "rationale": "Stop after QC and resume only plots."})
        first = bridge.call("run_analysis", {"task_key": RAW_TASKS[0]})
        assert first["completion_status"] == "cancelled"
        assert first["completed_task_keys"] == [RAW_TASKS[0]]
        assert state.assistant_plan.workflow_steps[0].status == "completed"
        completed = {p: hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in bridge.artifacts}
        assert completed
        with pytest.raises(InterruptedError):
            bridge.call("run_analysis", {"task_key": RAW_TASKS[1]})
        graph._connection.close()
        cancel.clear()
        graph = LiquidAgentGraphRuntime(checkpoint)
        resumed = ScientificTools(state=state, graph=graph, thread_id="stop-resume-real",
            emit=events.append, cancel_event=cancel, artifacts=sorted(bridge.artifacts))
        with pytest.raises(ValueError, match="not runnable"):
            resumed.call("run_analysis", {"task_key": RAW_TASKS[0]})
        second = resumed.call("run_analysis", {"task_key": RAW_TASKS[1]})
        assert second["completion_status"] == "completed"
        assert second["executed_task_keys"] == [RAW_TASKS[1]]
        assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest() == digest for p, digest in completed.items())
        assert fingerprints(dataset) == before
        graph._connection.close()


def test_silent_worker_reports_liveness_without_inventing_percentage(monkeypatch):
    import queue
    from types import SimpleNamespace
    import liquidbiopsy_agent.agent.langgraph_runtime as module
    clock=[0.0];alive=[True];calls=[0]
    class ResultQueue:
        def get(self,timeout):
            calls[0]+=1;clock[0]+=8
            if calls[0]==1:return {'kind':'progress','payload':{'message':'Reading matrix','completed':2,'total':10}}
            if calls[0]==6:
                alive[0]=False
                return {'kind':'outcome','success':True,'summary':{}}
            raise queue.Empty
        def get_nowait(self):raise queue.Empty
        def close(self):pass
        def join_thread(self):pass
    process=SimpleNamespace(start=lambda:None,is_alive=lambda:alive[0],join=lambda **k:None,terminate=lambda:None)
    context=SimpleNamespace(Queue=ResultQueue,Event=threading.Event,Process=lambda **k:process)
    monkeypatch.setattr(module.multiprocessing,'get_context',lambda _:context)
    monkeypatch.setattr(module.time,'monotonic',lambda:clock[0])
    events=[]
    result=module._execute_task_isolated(task=SimpleNamespace(key='test',title='Matrix analysis'),profile=None,
        shell_state=SimpleNamespace(recovery_history=[]),goal='test',
        runtime=SimpleNamespace(context=SimpleNamespace(extras={},cancelled=lambda:False)),progress_callback=events.append)
    assert result['success']
    heartbeats=[e for e in events if e.get('worker_alive')]
    assert len(heartbeats)==2 and [e['elapsed_seconds'] for e in heartbeats]==[24,40]
    assert all('Reading matrix' in e['message'] for e in heartbeats)
    assert all('percent' not in e and 'completed' not in e for e in heartbeats)
    assert events[0]['completed']==2
