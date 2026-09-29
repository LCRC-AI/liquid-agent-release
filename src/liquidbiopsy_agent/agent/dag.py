from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, TypedDict

from langgraph.graph import END, START, StateGraph

from .state import TaskStatus
from .task import Task, TaskRecord
from .cache import compute_fingerprint
from liquidbiopsy_agent.utils.io import write_json


class GraphState(TypedDict):
    records: Dict[str, TaskRecord]
    resume_failed_only: bool


class DAGExecutor:
    def __init__(
        self,
        tasks: Dict[str, Task],
        edges: Dict[str, List[str]],
        run_dir: Path,
        config_hash: str,
        decisions=None,
    ):
        self.tasks = tasks
        self.edges = edges
        self.run_dir = run_dir
        self.config_hash = config_hash
        self.state_path = run_dir / "logs" / "state.json"
        self.decisions = decisions
        self.deps = self._build_deps()

    def _build_deps(self) -> Dict[str, List[str]]:
        rev = defaultdict(list)
        for src, dsts in self.edges.items():
            for d in dsts:
                rev[d].append(src)
        return dict(rev)

    def _roots(self) -> List[str]:
        all_nodes = set(self.tasks)
        non_roots = set()
        for _, dsts in self.edges.items():
            non_roots.update(dsts)
        return sorted(all_nodes - non_roots)

    def _leaves(self) -> List[str]:
        all_nodes = set(self.tasks)
        non_leaves = set(self.edges.keys())
        return sorted(all_nodes - non_leaves)

    def _topological_order(self) -> List[str]:
        """Return a deterministic execution order for the task DAG."""
        indegree = {name: 0 for name in self.tasks}
        for src, dsts in self.edges.items():
            if src not in indegree:
                continue
            for dst in dsts:
                if dst in indegree:
                    indegree[dst] += 1
        ready = sorted(name for name, degree in indegree.items() if degree == 0)
        order: List[str] = []
        while ready:
            name = ready.pop(0)
            order.append(name)
            for dst in sorted(self.edges.get(name, [])):
                if dst not in indegree:
                    continue
                indegree[dst] -= 1
                if indegree[dst] == 0:
                    ready.append(dst)
                    ready.sort()
        if len(order) != len(self.tasks):
            missing = sorted(set(self.tasks) - set(order))
            raise RuntimeError(f"Task graph contains a cycle or unreachable tasks: {missing}")
        return order

    def save_state(self, records: Dict[str, TaskRecord]) -> None:
        payload = {name: rec.__dict__ for name, rec in records.items()}
        write_json(self.state_path, payload)

    def load_state(self) -> Dict[str, TaskRecord]:
        if not self.state_path.exists():
            return {}
        with open(self.state_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        out: Dict[str, TaskRecord] = {}
        for name, rec in data.items():
            out[name] = TaskRecord(**rec)
        return out

    def _node_runner(self, name: str):
        def _run(state: GraphState) -> GraphState:
            records = state["records"]
            blocked_by = []
            for dep_name in self.deps.get(name, []):
                dep = records.get(dep_name)
                if dep is None or dep.status == TaskStatus.FAILED or (dep.status == TaskStatus.SKIPPED and dep.error):
                    blocked_by.append(dep_name)
            if blocked_by:
                task = self.tasks[name]
                records[name] = TaskRecord(
                    name=name,
                    status=TaskStatus.SKIPPED,
                    started=None,
                    ended=None,
                    inputs=task.inputs,
                    outputs=[str(path) for path in task.outputs],
                    fingerprint=compute_fingerprint(task.inputs, task.config_section),
                    config_hash=self.config_hash,
                    summary={"blocked_by": blocked_by},
                    error=f"Skipped because dependencies were unavailable or failed: {blocked_by}",
                )
                self.save_state(records)
                return {"records": records, "resume_failed_only": state["resume_failed_only"]}
            if state["resume_failed_only"] and name in records and records[name].status != TaskStatus.FAILED:
                return state
            task = self.tasks[name]
            rec = task.run(self.run_dir, self.config_hash)
            records[name] = rec
            self.save_state(records)
            return {"records": records, "resume_failed_only": state["resume_failed_only"]}

        return _run

    def _build_graph(self) -> StateGraph:
        """Build a deterministic executable graph for the scientific DAG.

        LangGraph can fan out independent nodes, but these tasks update a
        shared on-disk run record. A stable topological chain avoids races
        while retaining graph checkpoints and node-level execution semantics.
        Dependency guards inside each node preserve the original DAG behavior.
        """

        graph = StateGraph(GraphState)
        order = self._topological_order()
        for name in order:
            graph.add_node(name, self._node_runner(name))
        if not order:
            graph.add_node("empty", lambda state: state)
            graph.add_edge(START, "empty")
            graph.add_edge("empty", END)
            return graph
        graph.add_edge(START, order[0])
        for current, following in zip(order, order[1:]):
            graph.add_edge(current, following)
        graph.add_edge(order[-1], END)
        return graph

    def run(self, resume_failed_only: bool = False) -> Dict[str, TaskRecord]:
        records: Dict[str, TaskRecord] = self.load_state()
        compiled = self._build_graph().compile(name="liquid-agent-scientific-dag")
        result = compiled.invoke({"records": records, "resume_failed_only": resume_failed_only})
        records = result["records"]
        failed_errors = [r.error for r in records.values() if r.status == TaskStatus.FAILED and r.error]
        if failed_errors and self.decisions:
            self.decisions.failure_plan(failed_errors)
        return records
