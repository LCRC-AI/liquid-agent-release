from __future__ import annotations

import json
from pathlib import Path

from liquidbiopsy_agent.agent.state import TaskStatus
from liquidbiopsy_agent.agent.dag import DAGExecutor
from liquidbiopsy_agent.agent.task import Task


def test_task_record_serializes_path_values(tmp_path: Path) -> None:
    input_file = tmp_path / "sample.bed"
    input_file.write_text("chr1\t1\t10\n", encoding="utf-8")
    output_dir = tmp_path / "outputs"

    def _run(inputs, config_section, run_dir):
        output_dir.mkdir(parents=True, exist_ok=True)
        return {"input_path": inputs["input"], "run_dir": run_dir}

    task = Task(
        name="path_serialization_smoke",
        inputs={"input": input_file},
        outputs=[output_dir],
        config_section={},
        run_fn=_run,
    )
    record = task.run(tmp_path / "run", "config-hash")

    assert record.status == TaskStatus.SUCCESS
    record_json = tmp_path / "run" / "logs" / "nodes" / "path_serialization_smoke.json"
    payload = json.loads(record_json.read_text(encoding="utf-8"))
    assert payload["inputs"]["input"] == str(input_file)
    assert payload["summary"]["input_path"] == str(input_file)
    assert payload["summary"]["run_dir"] == str(tmp_path / "run")


def test_dag_executor_handles_fan_out_and_join(tmp_path: Path) -> None:
    order: list[str] = []

    def _task(name: str) -> Task:
        def _run(inputs, config_section, run_dir):
            order.append(name)
            return {"name": name}

        return Task(
            name=name,
            inputs={},
            outputs=[],
            config_section={},
            run_fn=_run,
        )

    executor = DAGExecutor(
        tasks={name: _task(name) for name in ("start", "left", "right", "join")},
        edges={
            "start": ["left", "right"],
            "left": ["join"],
            "right": ["join"],
        },
        run_dir=tmp_path / "run",
        config_hash="config-hash",
    )

    records = executor.run()

    assert set(records) == {"start", "left", "right", "join"}
    assert all(record.status == TaskStatus.SUCCESS for record in records.values())
    assert order[0] == "start"
    assert order[-1] == "join"
