"""Validated scientific capabilities shared by the Codex controller and clients.

The model chooses tools and their order. This module, not generated code, owns
input validation, runnable prerequisites, execution limits and artifact access.
"""
from __future__ import annotations

import json
import hashlib
import re
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, Literal
from datetime import datetime
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from liquidbiopsy_agent.analysis.assay_tables import AssayManifest


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Inspect(Arguments):
    goal: str = Field(default="", max_length=3000)
    source_index: int = Field(default=0, ge=0)


class ReadMemory(Arguments):
    source_id: str = Field(default="", max_length=256, description="Empty for this task; otherwise an exact explicitly linked source_id.")
    offset: int = Field(default=0, ge=0)
    checkpoint_id: str = Field(default="", max_length=64, description="Optional checkpoint ID from the memory inventory, for older context beyond the recent conversation. Historical evidence, not current instructions.")


class MemorySummary(Arguments):
    goal: str = Field(max_length=1600)
    findings: list[str] = Field(default_factory=list, max_length=12)
    decisions: list[str] = Field(default_factory=list, max_length=12)
    completed_steps: list[str] = Field(default_factory=list, max_length=12)
    failed_or_interrupted_steps: list[str] = Field(default_factory=list, max_length=12)
    unresolved_questions: list[str] = Field(default_factory=list, max_length=12)
    user_corrections: list[str] = Field(default_factory=list, max_length=12)
    limitations: list[str] = Field(default_factory=list, max_length=12)
    next_steps: list[str] = Field(default_factory=list, max_length=12)


class WriteMemory(Arguments):
    source_id: str = Field(default="", max_length=256)
    summary: MemorySummary
    complete_link: bool = Field(default=False, description="True only after every source handoff is written and this summary integrates their evidence, conflicts and limits.")


class UserMemory(Arguments):
    key: str = Field(max_length=64)
    value: str = Field(default="", max_length=1000)
    evidence: str = Field(min_length=1, max_length=1000, description="Exact quote from the CURRENT user's own durable preference or forget instruction.")
    forget: bool = False
    kind: Literal["background", "expertise", "language", "reporting", "workflow"] = "workflow"
    scope: Literal["global"] = "global"
    disclosure: Literal["local_only", "remote_allowed"] = "remote_allowed"
    retention: Literal["durable", "adaptive"] = "durable"


class LinkedResult(Arguments):
    source_id: str = Field(max_length=256)
    artifact_id: str = Field(max_length=100)


class LinkedRNAComparison(Arguments):
    left: LinkedResult
    right: LinkedResult
    mode: Literal["matrix", "de", "both"] = "both"
    source_index: int = Field(default=0, ge=0, description="Attached source workspace in which to save this task's new comparison outputs.")


class Plan(Inspect):
    task_keys: list[str] = Field(min_length=1, max_length=12)
    rationale: str = Field(max_length=3000)


class Run(Inspect):
    task_key: str = Field(min_length=1, max_length=100)
    rerun: bool = False


class ConfigureAssay(Arguments):
    source_index: int = Field(default=0, ge=0)
    contract: AssayManifest


class PredictionRequest(Arguments):
    source_index: int = Field(default=0, ge=0)
    manifest: str = Field(default="study.prediction.json", max_length=240,
                         description="Relative path to an existing explicit prediction-study contract. Do not invent labels, patient IDs or split provenance.")


class CompletedPrediction(PredictionRequest):
    summary_artifact: str = Field(max_length=100, description="Registered prediction_study_summary.json artifact ID.")


class PredictionComparison(Arguments):
    studies: list[CompletedPrediction] = Field(min_length=2, max_length=6)


class FigureSelection(Arguments):
    selection_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    execute: bool = Field(default=False, description="False inspects exact selection without creating files. True creates a new local subset, descriptive statistics and report, only when user requests analysis. No hypothesis tests or full-cohort rerun.")


class ReadArtifact(Arguments):
    path: str = Field(min_length=1, max_length=4096, description="Prefer an artifact ID returned by list_results; an exact registered path also works.")


class Knowledge(Arguments):
    query: str = Field(min_length=1, max_length=1000)


class SkillSelection(Arguments):
    key: str = Field(min_length=1, max_length=160)
    reference: str | None = Field(default=None, max_length=240)


class SkillSearch(Arguments):
    query: str = Field(default="", max_length=1000)


class LiteratureSearch(Arguments):
    query: str = Field(min_length=1, max_length=500, description="Public biomedical terms only; never patient identifiers, paths or sequence data.")
    since: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    limit: int = Field(default=5, ge=1, le=8)


class Attach(Arguments):
    path: str = Field(min_length=1, max_length=4096)


class Reference(Arguments):
    path: str | None = Field(default=None, max_length=4096)


class Metadata(Arguments):
    mode: Literal["ignore", "auto", "use"]
    table: str | None = Field(default=None, max_length=4096)
    sample_column: str = Field(default="sample_id", max_length=160)
    label_column: str | None = Field(default=None, max_length=160)


class Report(Inspect):
    figures_before_tables: bool = Field(default=False, description="Put result figures before detailed result tables when the user requests this report order or accepted reporting guidance specifies it.")
    title: str = Field(min_length=1, max_length=160)
    findings: list[str] = Field(min_length=1, max_length=12)
    limitations: list[str] = Field(min_length=1, max_length=12)
    next_steps: list[str] = Field(default_factory=list, max_length=8)
    artifact_paths: list[str] = Field(default_factory=list, max_length=24)
    artifact_ids: list[str] = Field(default_factory=list, max_length=24, description="Preferred: short IDs copied from registered_artifacts/list_results; do not reconstruct long paths.")
    artifact_labels: dict[str, str] = Field(default_factory=dict, max_length=24, description="Optional readable table/figure captions keyed by selected artifact ID, to distinguish multiple matrices or analyses. Do not invent input identities.")


class SkillChange(BaseModel):
    key: str
    before: str = Field(max_length=12000, description="One exact passage from load_skill; empty string to append.")
    after: str = Field(max_length=12000, description="Replacement guidance, or new guidance to append.")
    reason: str = Field(min_length=1, max_length=1000)
    evidence: str = Field(min_length=1, max_length=2000)


TOOL_MODELS = {
    "compare_prediction_studies": (PredictionComparison, "Compare the training-selected models of two to six completed prediction studies across feature sets. Supply each existing contract and its registered summary ID. Checks unchanged inputs, frozen predictions, identical training metadata and validation samples/outcomes. Computes paired bootstrap AUROC differences and new figures without refitting or validation-based selection. Intervals are exploratory, not multiplicity adjusted."),
    "inspect_prediction_study": (PredictionRequest, "Validate an attached liquid-biopsy prediction contract and summarize its sample/feature counts and limitations without fitting. The contract declares fixed train/validation inputs and binary labels; no silent patient overlap or feature mismatch is permitted."),
    "run_prediction_study": (PredictionRequest, "Execute an authorized frozen train/validation liquid-biopsy prediction study from an existing contract. Fits imputation, feature selection and scaling within training CV, compares declared logistic/SVM/forest candidates, fixes thresholds from training OOF, freezes validation predictions, computes paired bootstrap uncertainty, ROC/PR/calibration figures and a research report. Do not use validation scores to retune or claim universal SOTA. This is a new computation; inputs stay unchanged."),
    "read_task_memory": (ReadMemory, "Read this task's memory or an explicitly linked task's immutable context, plan and result inventory. Follow next_offset to read all pages before writing its handoff."),
    "write_task_memory": (WriteMemory, "Save a concise task memory or a separate source handoff. Preserve evidence, uncertainty, decisions and unfinished work. complete_link requires every handoff, then an integrated summary. Never store secrets or raw patient records."),
    "remember_user": (UserMemory, "Maintain a structured, user-stated background fact or preference, update a superseded value, or forget it when asked. Quote the CURRENT user. Save when explicitly requested or when the user's own words clearly describe useful cross-task context; vague, inferred and one-off details stay task-local. Use adaptive retention for contextual habits that fade gradually and durable only for explicit ongoing preferences. Never store biological findings, pasted documents, secrets or inferred sensitive traits. This does not edit skills or bypass skill review."),
    "read_linked_result": (LinkedResult, "Read verified numeric aggregates of a registered artifact from an explicitly linked task. Use read_task_memory's source_id and artifact id. Checks original ownership and snapshot freshness; does not rerun or modify analysis."),
    "compare_linked_rna": (LinkedRNAComparison, "Run a user-requested matched comparison of completed RNA analyses from TWO linked tasks. Select each parent's registered differential-expression TABLE id from read_task_memory. Validates immutable snapshots, identical sample IDs, metadata and contrast. Computes matrix concordance and/or effect-direction/FDR overlap with NEW figures and tables owned by this task. Never refits parent models, pools cohorts or claims independent replication. Results are registered for publish_report."),
    "analyze_figure_selection": (FigureSelection, "Inspect or descriptively analyze a user-attached figure selection by its exact selection_id. Load result-region-followup first. Exact mapped data only: never infer rows from pixels. Each selection is separate; never silently union multiple selections. Returns aggregates and new registered outputs; originals stay unchanged."),
    "propose_skill_change": (SkillChange, "Draft a private change to a loaded skill based on a reusable preference in the current user instruction. Quote that instruction in evidence. Each edit replaces one exact before passage, or appends after when before is empty. Never applies changes; the user reviews each addition/deletion. Avoid transient task settings, raw data, secrets and changes to scientific safeguards."),
    "attach_source": (Attach, "Attach the dataset path explicitly supplied by the user. The displayed source stays one user-selected root; internal analysis can inspect its subsets. Never guess a private path. This does not run analysis."),
    "set_reference": (Reference, "Set the reference FASTA path explicitly supplied by the user, or clear it with null. Does not download a genome or run encoding."),
    "configure_metadata": (Metadata, "Apply the user's explicit metadata choice: ignore labels, auto-detect, or use an existing table with named sample/label columns. Never invent sample labels."),
    "configure_assay": (ConfigureAssay, "Prepare a conversation-owned assay-table contract from an attached source. The user must establish assay type, units and value semantics; never guess raw counts, independent replicates, groups or a contrast. Paths are relative to the selected source. This copies bounded CSV/TSV inputs for provenance; it does not execute analysis. Inspect the workspace afterwards to see separate QC/contrast capabilities."),
    "inspect_workspace": (Inspect, "Read attached-source evidence and the full available scientific tool catalog, independent of the displayed plan. No analysis is executed. Select source_index for multi-source work."),
    "propose_plan": (Plan, "Publish a focused plan of task_keys selected from inspect_workspace. Preserve older plans. Planning is not permission to execute. Use the results and user's goal, not a fixed full pipeline."),
    "run_analysis": (Run, "Execute one specifically requested scientific task through an isolated, cancellable worker and return actual results. Only after the user authorizes execution, never for a capability question. Not restricted to the old plan's recommendation. Rerun requires explicit user permission."),
    "read_artifact": (ReadArtifact, "Ask a local tool to summarize a registered result. Returns numeric aggregates, never rows, report text, sequences or images. Full tables/figures stay in the local report viewer and can be embedded with publish_report using their IDs."),
    "list_results": (Arguments, "List only the artifacts produced in this conversation, not another conversation's cached results."),
    "lookup_knowledge": (Knowledge, "Retrieve relevant local liquid-biopsy skills and workflow knowledge to ground personalized advice."),
    "list_skills": (SkillSearch, "Discover the hierarchical skill catalog: orchestration, shared methods and assay-specific guidance. Query ranks metadata only; it does not select a task or authorize execution."),
    "load_skill": (SkillSelection, "Load a selected skill and its ancestors in full, or one listed reference. Use the most relevant professional guidance before scientific planning, interpretation or execution. Skills do not add executable capabilities or override user intent."),
    "search_literature": (LiteratureSearch, "Search Europe PMC for public biomedical literature and read returned abstracts with dated identifiers/citations. Does not read full text, validate clinical claims or update skills. No private data may be included in the query."),
    "publish_report": (Report, "Publish a new scientific Markdown report containing your evidence-grounded findings, limitations, and registered result tables/figures. Read actual outputs first. Previous reports remain unchanged; only this conversation's registered artifacts may be embedded."),
}


def tool_specs() -> list[dict[str, Any]]:
    return [{"type": "function", "name": name, "description": description,
             "inputSchema": model.model_json_schema()}
            for name, (model, description) in TOOL_MODELS.items()]


class ScientificTools:
    def __init__(self, *, state: Any, graph: Any, thread_id: str, emit: Any,
                 cancel_event: Any, register_worker: Any = None,
                 artifacts: list[str] | None = None) -> None:
        self.state, self.graph, self.thread_id = state, graph, thread_id
        self.emit, self.cancel_event = emit, cancel_event
        self.register_worker = register_worker
        self.artifacts = set(artifacts or [])
        self.plan_changed = False
        self.workspace_changed = False
        self.finalizing = False
        self.reports: list[str] = []
        self.runs: list[dict[str, Any]] = []
        self.skill_usage: list[dict[str, Any]] = []
        self._executed: set[tuple[int, str]] = set()

    def _source_state(self, index: int) -> Any:
        from liquidbiopsy_agent.agent.sources import active_sources_from_state
        sources = active_sources_from_state(self.state.active_path, self.state.data_sources)
        if index >= len(sources):
            raise ValueError("Attach a dataset first, or select a valid attached source_index.")
        return replace(self.state, active_path=str(sources[index].path), data_sources=[],
                       assistant_profile=None, assistant_plan=None)

    def artifact_entries(self) -> list[dict[str, str]]:
        return [{"id": "artifact:" + hashlib.sha256(path.encode()).hexdigest()[:16],
                 "name": Path(path).name, "path": path} for path in sorted(self.artifacts)]

    def _artifact_path(self, reference: str) -> Path:
        if reference.startswith("artifact:"):
            # Accept only a sufficiently long, unique prefix of a registered ID.
            # This tolerates a dropped trailing hex digit without fuzzy matching,
            # guessing a different artifact, or weakening conversation ownership.
            matches = [item["path"] for item in self.artifact_entries()
                       if re.fullmatch(r"artifact:[a-f0-9]{12,16}", reference)
                       and item["id"].startswith(reference)]
            if len(matches) > 1:
                raise ValueError("Ambiguous artifact ID prefix. Use the complete registered ID.")
            reference = matches[0] if matches else ""
        if not reference:
            raise ValueError("Unknown artifact ID. Use list_results and select a registered artifact ID.")
        path = Path(reference).expanduser().resolve()
        if str(path) not in self.artifacts or not path.is_file():
            raise ValueError("Artifacts must belong to this conversation. The reference is unregistered or missing; use list_results and select an artifact ID rather than reconstructing a path.")
        return path

    def _catalog(self, args: Inspect) -> tuple[Any, Any]:
        from liquidbiopsy_agent.agent.assistant import scan_project_profile, plan_assistant_tasks
        from liquidbiopsy_agent.shell import _apply_metadata_state_to_profile
        source = self._source_state(args.source_index)
        profile = _apply_metadata_state_to_profile(source, scan_project_profile(source.active_path, fasta_path=source.fasta_path))
        # Deterministic capability/prerequisite inventory, not a second LLM planner.
        goal = args.goal or self.state.assistant_goal
        if isinstance(args, Run) and args.rerun:
            goal += f" Explicitly rerun {args.task_key}"
        # An explicit registered selection is stronger evidence of review intent
        # than keyword matching its free-form (possibly translated) description.
        # Keep prerequisite checks: this hint cannot create reviewable outputs.
        review_selected = (
            isinstance(args, Plan) and "review_results" in args.task_keys
        ) or (isinstance(args, Run) and args.task_key == "review_results")
        catalog_goal = f"{goal} Review existing results." if review_selected else goal
        plan = plan_assistant_tasks(profile, goal=catalog_goal, llm_client=None)
        plan.goal = goal
        return profile, plan

    def call(self, name: str, arguments: Any) -> dict[str, Any]:
        if self.cancel_event.is_set():
            raise InterruptedError("The user stopped this turn.")
        if name not in TOOL_MODELS:
            raise ValueError("Unknown scientific tool.")
        args = TOOL_MODELS[name][0].model_validate(arguments)
        if self.finalizing and name in {"run_analysis", "run_prediction_study", "compare_prediction_studies", "compare_linked_rna", "attach_source", "set_reference", "configure_metadata", "configure_assay"}:
            raise ValueError("Analysis is finished. This completion pass may only inspect results and publish the scientific report/next plan.")
        if name in {"run_prediction_study", "compare_prediction_studies"} and len(self.runs) >= 6:
            raise ValueError("Six scientific jobs per turn is the safety limit. Review the results before continuing.")
        self.emit({"kind": "agent_step", "message": name.replace("_", " ").capitalize(), "tool": name})
        prediction_studies = []
        if name == "inspect_workspace":
            # Explicit prediction contracts take precedence over legacy filename
            # heuristics, which can mistake sample metadata for CNV inputs.
            from liquidbiopsy_agent.analysis.prediction_study import PredictionStudy, load_study, input_issue
            source = Path(self._source_state(args.source_index).active_path).resolve()
            if not source.is_dir(): source = source.parent
            studies = []
            for manifest in sorted(source.glob("*.json"))[:32]:
                if manifest.name.startswith(".") or manifest.is_symlink() or manifest.stat().st_size > 256000:
                    continue
                try:
                    spec = PredictionStudy.model_validate_json(manifest.read_text())
                except (ValueError, OSError):
                    continue
                entry = {"manifest":manifest.name, "assay":spec.assay, "value_kind":spec.value_kind}
                try:
                    _, _, x, xv, m, mv = load_study(manifest)
                    entry.update(validated=True, train_samples=len(x), validation_samples=len(xv),
                                 input_features=x.shape[1], train_positive=int(m[spec.label_column].sum()),
                                 validation_positive=int(mv[spec.label_column].sum()))
                except (ValueError, OSError) as error:
                    entry.update(validated=False, validation_issue=input_issue(error))
                studies.append(entry)
            if studies:
                prediction_studies = studies
                # Prediction tables must not trigger legacy filename guesses,
                # but a co-located explicit assay keeps its existing plan/tools.
                if not any(source.rglob("*.assay.json")):
                    return {"source_index":args.source_index,
                        "evidence":{"schema":"prediction-studies-v1", "prediction_studies":studies},
                        "tasks":[], "prediction_tools_available":True}
        if name == "compare_prediction_studies":
            from liquidbiopsy_agent.analysis.prediction_study import compare_prediction_studies, load_study, digest
            from .conversations import ConversationStore
            manifests, summaries, issues = [], [], []
            for index, entry in enumerate(args.studies, 1):
                source = Path(self._source_state(entry.source_index).active_path).resolve()
                if not source.is_dir(): source = source.parent
                manifest = (source / entry.manifest).resolve()
                if Path(entry.manifest).is_absolute() or not manifest.is_relative_to(source):
                    raise ValueError("Select contracts inside their attached sources.")
                summary = self._artifact_path(entry.summary_artifact)
                if summary.name != "prediction_study_summary.json":
                    raise ValueError("Select the registered completed prediction summary.")
                _, paths, x, _, _, _ = load_study(manifest)
                saved = json.loads(summary.read_text())
                expected = {k:digest(p) for k,p in {"manifest":manifest, **paths}.items()}
                if saved.get("input_sha256") != expected:
                    issues.append({"study_index":index, "issue":"contract_result_mismatch_or_changed_input",
                                   "contract_input_features":x.shape[1], "result_input_features":saved.get("input_features")})
                manifests.append(manifest); summaries.append(summary)
            if issues:
                return {"completion_status":"input_correction_required", "summary":{"validation_issues":issues},
                        "generated_files":[]}
            source = Path(self._source_state(args.studies[0].source_index).active_path).resolve()
            if not source.is_dir(): source = source.parent
            root = ConversationStore().source_workspace(self.thread_id, source)
            result = compare_prediction_studies(manifests, summaries,
                root / "analysis" / ("prediction_comparison_" + uuid4().hex[:12]), cancel_event=self.cancel_event)
            self.artifacts.update(result["generated_files"]); self.runs.append(result)
            self.emit({"kind":"scientific_result", "result":result})
            return result
        if name in {"inspect_prediction_study", "run_prediction_study"}:
            from liquidbiopsy_agent.analysis.prediction_study import load_study, run_prediction_study, digest, input_issue
            from .conversations import ConversationStore
            source = Path(self._source_state(args.source_index).active_path).resolve()
            if not source.is_dir():
                source = source.parent
            manifest = (source / args.manifest).resolve()
            if Path(args.manifest).is_absolute() or not manifest.is_relative_to(source):
                raise ValueError("Select an existing prediction contract inside the attached source.")
            try:
                spec, _, x, xv, m, mv = load_study(manifest)
            except (ValueError, OSError) as error:
                return {"completion_status": "input_correction_required", "validated": False,
                        "analysis_started": False, "validation_issue": input_issue(error),
                        "generated_files": []}
            if name == "inspect_prediction_study":
                return {"validated": True, "assay": spec.assay, "value_kind": spec.value_kind,
                        "train_samples": len(x), "validation_samples": len(xv), "input_features": x.shape[1],
                        "train_positive": int(m[spec.label_column].sum()), "validation_positive": int(mv[spec.label_column].sum()),
                        "models": spec.models, "specificity_target": spec.specificity_target,
                        "independent_patients_confirmed": spec.independent_patients_confirmed,
                        "limitations": spec.limitations, "analysis_started": False}
            identity = (args.source_index, "prediction:" + digest(manifest))
            if identity in self._executed:
                raise ValueError("This frozen study was already attempted in this turn; inspect its results before continuing.")
            self._executed.add(identity)
            root = ConversationStore().source_workspace(self.thread_id, source)
            result = run_prediction_study(manifest, root / "analysis" / ("prediction_" + uuid4().hex[:12]),
                                          cancel_event=self.cancel_event,
                                          progress_callback=lambda e: self.emit({"kind":"agent_step", **e}))
            self.artifacts.update(result["generated_files"])
            self.runs.append(result)
            self.emit({"kind":"scientific_result", "result":result})
            return result
        if name in {"read_task_memory", "write_task_memory", "remember_user", "read_linked_result"}:
            from . import task_memory as memory
            if name == "read_task_memory":
                result = memory.read_memory(self.thread_id, source_id=args.source_id, offset=args.offset, checkpoint_id=args.checkpoint_id)
                if not hasattr(self, "memory_pages"):
                    self.memory_pages = {}
                if not args.checkpoint_id:
                    self.memory_pages.setdefault(args.source_id, set()).add(args.offset)
                return result
            if name == "write_task_memory":
                summary = args.summary.model_dump()
                if any(len(s) > 2000 for v in summary.values() if isinstance(v,list) for s in v):
                    raise ValueError("Keep each memory statement below 2000 characters.")
                if args.source_id:
                    inventory = memory.read_memory(self.thread_id, source_id=args.source_id)
                    pages = set(range(0, max(1,inventory["context_count"],inventory["artifact_count"],inventory["checkpoint_count"]),24))
                    if not pages.issubset(getattr(self,"memory_pages",{}).get(args.source_id,set())):
                        raise ValueError("Read all pages of this source's handoff context and artifact inventory first.")
                return memory.write_summary(self.thread_id, summary, source_id=args.source_id, complete_link=args.complete_link)
            if name == "remember_user":
                return memory.remember_user(
                    args.key, args.value, args.evidence, getattr(self,"user_message", ""),
                    forget=args.forget, kind=args.kind, scope=args.scope,
                    disclosure=args.disclosure, retention=args.retention,
                    source_task_id=self.thread_id,
                )
            return memory.linked_artifact(self.thread_id,args.source_id,args.artifact_id)
        if name == "configure_assay":
            from .conversations import ConversationStore
            from liquidbiopsy_agent.analysis.assay_tables import stage_assay_contract
            source = self._source_state(args.source_index)
            root = ConversationStore().source_workspace(self.thread_id, source.active_path)
            payload = stage_assay_contract(source.active_path, root, args.contract, cancel_event=self.cancel_event)
            self.state.assistant_profile = self.state.assistant_plan = None
            self.workspace_changed = self.plan_changed = True
            return payload
        if name in {"attach_source", "set_reference", "configure_metadata"}:
            from liquidbiopsy_agent.utils.storage import resolve_data_path
            if name == "attach_source":
                from .sources import active_sources_from_state, source_from_path, source_to_dict, dedupe_sources, joint_workspace_root
                path = resolve_data_path(args.path, path_kind="user-selected data source", must_exist=True)
                sources = dedupe_sources([*active_sources_from_state(self.state.active_path, self.state.data_sources), source_from_path(path)])
                self.state.data_sources = [source_to_dict(source) for source in sources]
                self.state.active_path = str(sources[0].path if len(sources) == 1 else joint_workspace_root(sources))
            elif name == "set_reference":
                self.state.fasta_path = str(resolve_data_path(args.path, path_kind="reference FASTA", must_exist=True)) if args.path else None
            else:
                override = {}
                if args.mode == "use":
                    if not args.table or not args.label_column:
                        raise ValueError("Specify an existing metadata table and label column.")
                    from .assistant import _read_project_table
                    table = resolve_data_path(args.table, path_kind="metadata table", must_exist=True)
                    frame = _read_project_table(table)
                    if frame is None or any(c not in frame.columns for c in (args.sample_column, args.label_column)):
                        raise ValueError("The requested sample/label columns do not exist in that metadata table.")
                    override = {"labels_table": str(table), "labels_sample_col": args.sample_column, "labels_label_col": args.label_column}
                self.state.metadata_ignored = args.mode == "ignore"
                self.state.metadata_override = override
            self.state.assistant_profile = self.state.assistant_plan = None
            self.workspace_changed = self.plan_changed = True
            return {"active_path": self.state.active_path, "sources": self.state.data_sources,
                    "fasta_path": self.state.fasta_path, "metadata_ignored": self.state.metadata_ignored,
                    "metadata_override": self.state.metadata_override, "plan_invalidated": True}
        if name == "lookup_knowledge":
            from .skill_runtime import skill_catalog
            return {"matches": skill_catalog(args.query)[:8], "next": "Use load_skill with a matching key to read full guidance and references."}
        if name == "list_skills":
            from .skill_runtime import skill_catalog
            return {"skills": skill_catalog(args.query)}
        if name == "propose_skill_change":
            from .skill_reviews import propose
            item = propose(self.thread_id, args.key, [{"before":args.before,"after":args.after}], args.reason,
                           args.evidence, getattr(self, "user_message", ""))
            self.emit({"kind":"skill_change_proposed", "proposal_id":item["id"], "key":item["key"]})
            return {"proposal_id":item["id"], "key":item["key"], "status":"pending_user_review", "applied":False}
        if name == "load_skill":
            from .skill_runtime import load_skill
            payload = load_skill(args.key, reference=args.reference)
            self.skill_usage.extend({"key": s["key"], "sha256": s["sha256"]} for s in payload.get("skills", []))
            if args.reference:
                self.skill_usage.append({"key": payload["key"], "reference": args.reference, "sha256": payload["sha256"]})
            self.emit({"kind": "skill_loaded", "key": args.key, "reference": args.reference,
                       "versions": [{"key": s["key"], "sha256": s["sha256"]} for s in payload.get("skills", [])]})
            return payload
        if name == "search_literature":
            from .literature import search_literature
            return search_literature(args.query, since=args.since, limit=args.limit)
        if name == "list_results":
            return {"artifacts": sorted(self.artifacts), "registered_artifacts": self.artifact_entries()}
        if name == "analyze_figure_selection":
            from .figure_selections import inspect
            if args.selection_id not in getattr(self, "selection_ids", set()):
                raise ValueError("Select a figure region in this conversation before using its data.")
            result = inspect(self.thread_id,args.selection_id,execute=args.execute)
            self.artifacts.update(result.get("generated_files",[]))
            return result
        if name == "read_artifact":
            path = self._artifact_path(args.path)
            from .privacy import summarize_artifact
            return summarize_artifact(path)
        if name == "compare_linked_rna":
            from .conversations import ConversationStore
            from .linked_analysis import compare_rna
            from .ledger import PlanLedger
            if len(self.runs) >= 6:
                raise ValueError("Six scientific jobs per turn is the safety limit. Review the results before continuing.")
            identity = (-1, hashlib.sha256(args.model_dump_json().encode()).hexdigest())
            if identity in self._executed:
                raise ValueError("This comparison was already attempted in this turn. Inspect the results before retrying.")
            self._executed.add(identity)
            source = self._source_state(args.source_index)
            root = ConversationStore().source_workspace(self.thread_id, source.active_path)
            result = compare_rna(self.thread_id, args.left.source_id, args.left.artifact_id,
                                 args.right.source_id, args.right.artifact_id, args.mode, root,
                                 cancel_event=self.cancel_event,
                                 progress_callback=lambda event: self.emit({"kind": "agent_step", **event}))
            self.artifacts.update(result["generated_files"])
            self.runs.append(result)
            PlanLedger(root).write_run(plan_id=None, task_key="linked_rna_" + identity[1][:16],
                title="Matched RNA evidence across linked tasks", status="completed",
                summary={"mode": args.mode, "parent_models_refitted": False},
                generated_files=result["generated_files"])
            self.emit({"kind": "scientific_result", "result": result})
            return result
        if name == "publish_report":
            from liquidbiopsy_agent.shell import _result_figure_sections, _result_table_sections
            from liquidbiopsy_agent.utils.storage import dataset_root_from_path
            source = self._source_state(args.source_index)
            from .conversations import ConversationStore, current_conversation
            root = (ConversationStore().source_workspace(self.thread_id, source.active_path)
                    if current_conversation() else dataset_root_from_path(source.active_path)).resolve()
            if len(args.artifact_paths) + len(args.artifact_ids) > 24:
                raise ValueError("Select at most 24 artifacts for one report.")
            selected = list(dict.fromkeys(str(self._artifact_path(ref)) for ref in [*args.artifact_ids, *args.artifact_paths]))
            labels = {}
            for reference, label in args.artifact_labels.items():
                target = str(self._artifact_path(reference))
                if target not in selected or not label.strip() or len(label) > 160:
                    raise ValueError("Each caption must name a selected artifact and contain 1 to 160 characters.")
                labels[target] = re.sub(r"[\r\n\[\]<>]", " ", label).strip()
            if any(not Path(p).is_relative_to(root) for p in selected):
                raise ValueError("Report artifacts must belong to this conversation and selected source.")
            # The model sees opaque handles, not the image. Bind known prediction
            # figure captions locally so a guessed label cannot swap ROC and calibration.
            from .privacy import prediction_figure_caption
            for target in selected:
                caption = prediction_figure_caption(target)
                if caption:
                    labels[target] = caption
            if any(len(s) > 3000 for s in [*args.findings, *args.limitations, *args.next_steps]):
                raise ValueError("Keep each scientific report statement below 3000 characters.")
            folder = root / "assistant" / "reports"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"autopilot_report_{datetime.now():%Y%m%d_%H%M%S}_{uuid4().hex[:8]}_scientific.md"
            lines = ["# " + args.title.replace("\n", " "), "", "## Findings", ""]
            lines.extend("- " + s for s in args.findings)
            # Execution manifests remain downloadable evidence, not scientific tables.
            table_paths = [p for p in selected if Path(p).suffix.lower() in {".csv", ".tsv", ".parquet", ".xlsx"}
                           and "manifest" not in Path(p).stem.lower()]
            tables = _result_table_sections(table_paths, dataset_root=root, limit=24, labels=labels)
            figures = _result_figure_sections(selected, dataset_root=root, limit=24, labels=labels)
            sections = [("Result tables", tables), ("Result figures", figures)]
            if args.figures_before_tables:
                sections.reverse()
            for heading, content in sections:
                if content:
                    lines.extend(["", "## " + heading, "", *content])
            lines.extend(["", "## Limitations", "", *("- " + s for s in args.limitations)])
            if args.next_steps:
                lines.extend(["", "## Next questions", "", *("- " + s for s in args.next_steps)])
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            self.artifacts.add(str(path))
            self.reports.append(str(path))
            self.state.last_result_excerpt = "\n".join(args.findings)[:2400]
            self.emit({"kind": "scientific_report", "path": str(path)})
            return {"report_path": str(path), "embedded_artifacts": selected}
        profile, plan = self._catalog(args)
        self.state.assistant_profile = profile
        if name == "inspect_workspace":
            from liquidbiopsy_agent.agent.assistant import build_liquid_biopsy_data_state
            evidence = build_liquid_biopsy_data_state(profile)
            if prediction_studies:
                evidence["prediction_studies"] = prediction_studies
            if getattr(profile, "assay_manifests", []):
                evidence["next_safe_actions"] = [t.key for t in plan.tasks if t.ready]
            return {"source_index": args.source_index, "dataset": profile.dataset_name,
                    "prediction_tools_available": bool(prediction_studies),
                    "evidence": evidence,
                    "tasks": [{"key": t.key, "title": t.title, "ready": t.ready,
                               "missing_inputs": t.missing_inputs, "rationale": t.rationale,
                               "notes": [*t.notes, *t.parameters.get("encoding_plan", {}).get("notes", [])]} for t in plan.tasks],
                    "previous_plan": getattr(self.state.assistant_plan, "plan_id", None)}
        if name == "propose_plan":
            from liquidbiopsy_agent.agent.assistant import AssistantWorkflowStep
            from liquidbiopsy_agent.shell import _attach_plan_ledger
            catalog = {t.key: t for t in plan.tasks}
            outputs = {s.task_key: s.expected_output for s in plan.workflow_steps}
            if len(set(args.task_keys)) != len(args.task_keys) or any(k not in catalog for k in args.task_keys):
                raise ValueError("Plan must contain distinct task keys from the available catalog.")
            plan.tasks = [replace(catalog[k], recommended=i == 0) for i, k in enumerate(args.task_keys)]
            plan.recommended_task_key = next((t.key for t in plan.tasks if t.ready), None)
            plan.workflow_steps = [AssistantWorkflowStep(
                index=i + 1, task_key=t.key, title=t.title,
                status="next" if t.key == plan.recommended_task_key else "ready" if t.ready else "blocked",
                rationale=t.rationale, expected_output=outputs.get(t.key, t.title), ready=t.ready,
                missing_inputs=t.missing_inputs) for i, t in enumerate(plan.tasks)]
            plan.why_this_plan_is_new = args.rationale
            plan.notes = [note for note in plan.notes if not note.lower().startswith("result-driven next step:")]
            if args.rationale:
                plan.notes.append(f"Result-driven next step: {args.rationale}")
            _attach_plan_ledger(profile, plan, why_this_plan_is_new=args.rationale)
            self.state.assistant_plan = plan
            self.state.assistant_goal = args.goal or self.state.assistant_goal
            self.plan_changed = True
            self.emit({"kind": "workflow_plan", "plan_id": plan.plan_id, "workflow_steps": asdict(plan)["workflow_steps"]})
            return {"plan": asdict(plan), "executed": False}
        if name == "run_analysis":
            if len(self.runs) >= 6:
                raise ValueError("Six scientific jobs per turn is the safety limit. Review the results before continuing.")
            identity = (args.source_index, args.task_key)
            if identity in self._executed:
                raise ValueError("This task was already attempted in this turn. Inspect its result; do not repeat it.")
            task = next((t for t in plan.tasks if t.key == args.task_key), None)
            if task is None:
                raise ValueError("Unknown task for this source. Inspect the workspace first.")
            if not task.ready and not args.rerun:
                raise ValueError(f"Task not runnable: {task.missing_inputs or task.notes}. Explain the prerequisite or ask whether a rerun is intended.")
            self._executed.add(identity)
            source = self._source_state(args.source_index)
            source.assistant_goal = args.goal or self.state.assistant_goal
            if args.rerun:
                source.assistant_goal += " Explicitly rerun " + args.task_key
            result = self.graph.run_analysis(
                thread_id=self.thread_id, shell_state=source, task_selector=args.task_key,
                execution_mode="single", max_steps=1, emit=self.emit,
                cancel_event=self.cancel_event, interface="web", isolate_tools=True,
                controller_managed=True,
                register_worker_process=self.register_worker)
            self.runs.append(result)
            self.state.assistant_profile = source.assistant_profile
            # Keep a user-authored plan until the controller explicitly proposes its successor.
            current_plan = self.state.assistant_plan
            completed = task.key in (result.get("completed_task_keys") or []) or result.get("completion_status") == "completed"
            if current_plan and completed:
                planned = any(t.key == task.key for t in current_plan.tasks)
                if planned:
                    current_plan.tasks = [replace(t, ready=False, recommended=False) if t.key == task.key else t
                                          for t in current_plan.tasks]
                    current_plan.workflow_steps = [replace(s, status="completed", ready=False) if s.task_key == task.key else s
                                                   for s in current_plan.workflow_steps]
                    current_plan.recommended_task_key = next((t.key for t in current_plan.tasks if t.ready), None)
                    self.plan_changed = True
            self.state.last_result_excerpt = source.last_result_excerpt
            details = result.get("details") or result
            for value in details.get("generated_files", []):
                path = Path(value).expanduser().resolve()
                if path.is_file() and path.is_relative_to(Path(profile.dataset_root).resolve()):
                    self.artifacts.add(str(path))
            from .ledger import PlanLedger
            PlanLedger(profile.dataset_root).write_run(
                plan_id=getattr(self.state.assistant_plan, "plan_id", None),
                task_key=task.key, title=task.title,
                status=str(result.get("completion_status") or "unknown"),
                summary=result.get("last_result") or {},
                generated_files=details.get("generated_files", []))
            self.emit({"kind": "scientific_result", "result": result})
            return {**result, "registered_artifacts": self.artifact_entries()}
        raise ValueError("Unsupported scientific tool.")
