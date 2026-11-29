"""Local human review of conversation-owned D6 results, without model calls.

The caller's confirmation and reviewer text are an audit declaration, not an
authenticated identity. Original amplitudes/classifications/history are never
modified. Only completed hash-verified results can enter the existing review
and digital-PCR statistical implementations.
"""
from __future__ import annotations

import csv
from datetime import datetime, timezone
from importlib.util import find_spec
import json
import math
from pathlib import Path
import shutil
import threading
from typing import Any
from urllib.parse import urlencode
from uuid import uuid4

from .schemas import DDPCRReviewRequest

_LOCK = threading.RLock()
_STATUSES = {"core", "rain", "ambiguous", "rejected", "unresolved"}
_REQUIRED = {"review.json", "reviewed_partitions.csv", "review_request.json", "review_summary.json",
             "human_review_report.md", "assay_manifest.json", "quantification.csv", "quantification.png",
             "poisson_provenance.json", "poisson_report.md", "summary.json", "report.md", "provenance.json"}


class ReviewConflict(ValueError):
    """Stale, unavailable, or unsafe review scope; no output is published."""


class ReviewSessionUnavailable(LookupError):
    pass


def _digest(value: Any) -> str:
    from liquidbiopsy_agent.analysis.ddpcr_clustering import _digest as content_digest
    return content_digest(value)


def _json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, allow_nan=False)+"\n", encoding="utf-8")


def _file(path: Path, maximum: int = 32*1024**2) -> Path:
    from liquidbiopsy_agent.analysis.ddpcr_task_adapter import _safe_path, _regular_file
    path = _safe_path(path)
    if not _regular_file(path) or not 0 < path.stat().st_size <= maximum:
        raise ReviewConflict("Review input must be a bounded single-link regular file; aliases are forbidden.")
    return path


def _sha(path: Path, budget: Any = None) -> str:
    from liquidbiopsy_agent.analysis.ddpcr_task_adapter import _hash
    return _hash(path, budget)


class DDPCRReviewService:
    def __init__(self, sessions: Any, jobs: Any, collect_results: Any, resolve_artifact: Any):
        self.sessions, self.jobs = sessions, jobs
        self.collect_results, self.resolve_artifact = collect_results, resolve_artifact

    def _session(self, session_id: str) -> Any:
        sess = self.sessions.get(session_id)
        if sess is None:
            raise ReviewSessionUnavailable("Session not found or its conversation is unavailable.")
        return sess

    def _idle(self, sess: Any) -> None:
        if any(self.jobs.pending_writers(other.session_id) for other in
               self.sessions.for_conversation(sess.conversation_id or sess.session_id)):
            raise ReviewConflict("A task is active in this conversation. Wait for completion before reviewing droplets.")

    def _context(self, sess: Any, reference: str, budget: Any = None) -> dict[str, Any]:
        import re
        from liquidbiopsy_agent.agent.conversations import ConversationStore
        from liquidbiopsy_agent.analysis.ddpcr_task_adapter import _safe_path, _cancel, ddpcr_completion_valid, read_ddpcr_manifest
        from liquidbiopsy_agent.utils.storage import get_data_root
        if not re.fullmatch(r"artifact:[0-9a-f]{16}", reference):
            raise ReviewConflict("Select the exact registered classification artifact ID.")
        record = ConversationStore().read(sess.conversation_id or sess.session_id)
        if not record or record.get("status") != "active":
            raise ReviewConflict("An active conversation owns this review.")
        artifacts = (self.collect_results(sess) or {}).get("artifacts", [])
        matches = [a for a in artifacts if a.get("id") == reference]
        if len(matches) != 1 or matches[0].get("name") != "classification.json":
            raise ReviewConflict("Select this conversation's completed native D6 classification.json result.")
        raw_path = Path(matches[0]["path"])
        raw_path = raw_path if raw_path.is_absolute() else get_data_root()/raw_path
        path = _file(raw_path)
        if path != self.resolve_artifact(matches[0]["path"], path_kind="ddPCR classification"):
            raise ReviewConflict("Classification ownership changed.")
        owners = [s for s in record.get("sources", []) if path.is_relative_to(_safe_path(s["workspace"]))]
        if len(owners) != 1:
            raise ReviewConflict("Classification is outside this conversation's owned source workspace.")
        owner = owners[0]; workspace = _safe_path(owner["workspace"])
        attached = [getattr(sess, "active_path", None), *[s.get("path") for s in sess.data_sources]]
        if not any(p and _safe_path(p) == _safe_path(owner["path"]) for p in attached):
            raise ReviewConflict("The original source must still be explicitly attached to this session.")
        completion_path = _file(path.parent/".complete.json", 64000)
        completion = json.loads(completion_path.read_bytes())
        inputs_root = _safe_path(workspace/"method_inputs")
        candidates = list(inputs_root.iterdir()) if inputs_root.is_dir() else []
        if len(candidates) > 256:
            raise ReviewConflict("Method inventory exceeds the bounded review lookup limit.")
        manifests = []
        for candidate in candidates:
            _cancel(budget)
            candidate = _safe_path(candidate)
            manifest = candidate/"input.method.json"
            if manifest.exists() and _sha(_file(manifest, 64000),budget) == completion.get("manifest_sha256"):
                manifests.append(manifest)
        if len(manifests) != 1 or not ddpcr_completion_valid(completion_path, manifests[0], workspace):
            raise ReviewConflict("D6 classification, frozen inputs, or completion hashes changed; inspect/reconfigure before reviewing.")
        manifest = manifests[0]
        spec, _, hashes, manifest_sha, native = read_ddpcr_manifest(manifest,cancel_event=budget)
        snapshot = json.loads((manifest.parent/".snapshot.json").read_bytes())
        if _safe_path(snapshot["original_source_root"]) != _safe_path(owner["path"]):
            raise ReviewConflict("D6 snapshot does not belong to the attached source.")
        classification = json.loads(path.read_bytes())
        if (classification.get("method_id") != "ddpcr_clustering" or classification.get("version") != 1 or
            classification.get("classification_sha256") != _digest({k:v for k,v in classification.items() if k != "classification_sha256"}) or
            classification.get("manifest_sha256") != _sha(_file(native, 64000),budget)):
            raise ReviewConflict("Classification content/native manifest identity is invalid.")
        if not 1 <= len(classification.get("wells", [])) <= 32:
            raise ReviewConflict("Classification needs one to32 bounded sample wells.")
        total = 0
        for well in classification["wells"]:
            _cancel(budget)
            events = well["events"]; total += len(events)
            if (not events or len(events) > 50000 or [e["event_id"] for e in events] != list(range(1,len(events)+1)) or
                any(e["status"] not in _STATUSES or len(e["amplitude"]) != 2 or
                    any(not isinstance(x,(int,float)) or isinstance(x,bool) or not math.isfinite(x) for x in e["amplitude"]) for e in events)):
                raise ReviewConflict("Native classification has invalid or unbounded event rows.")
        if total > spec.max_total_events:
            raise ReviewConflict("Native classification exceeds its declared aggregate event budget.")
        return dict(path=path,workspace=workspace,manifest=manifest,manifest_sha256=manifest_sha,
                    input_sha256=hashes,classification=classification,file_sha256=_sha(path,budget),
                    artifact_id=reference,task_identity=completion["task_identity"],spec=spec)

    def _history(self, ctx: dict[str, Any], budget: Any = None) -> list[dict[str, Any]]:
        from liquidbiopsy_agent.analysis.ddpcr_task_adapter import _safe_path, _regular_file, _cancel
        root = _safe_path(ctx["workspace"]/"analysis"/"ddpcr_reviews"/ctx["classification"]["classification_sha256"])
        if not root.exists():
            return []
        entries = list(root.iterdir())
        if len(entries) > 200:
            raise ReviewConflict("Review history exceeds the200-revision interactive limit.")
        history = []
        for directory in entries:
            _cancel(budget)
            directory = _safe_path(directory)
            if directory.name.startswith("."):
                # An incomplete earlier submission is not a published revision.
                continue
            if not directory.is_dir():
                raise ReviewConflict("Unexpected review history entry.")
            marker = json.loads(_file(directory/".complete.json",64000).read_bytes())
            hashes = marker.get("artifact_sha256", {})
            if (marker.get("schema") != "liquid_ddpcr_human_review_v1" or
                marker.get("classification_file_sha256") != ctx["file_sha256"] or
                marker.get("manifest_sha256") != ctx["manifest_sha256"] or
                marker.get("task_identity") != ctx["task_identity"] or not _REQUIRED <= set(hashes) or
                not 1 <= len(hashes) <= 64):
                raise ReviewConflict("Published review ownership/completion changed.")
            actual = set(); total = 0
            for file in directory.iterdir():
                if file.name == ".complete.json":
                    continue
                if file.name.startswith("._") and _regular_file(file):
                    primary = directory/file.name[2:]
                    with file.open("rb") as stream:
                        if primary.name in hashes and _regular_file(primary) and stream.read(4) == b"\x00\x05\x16\x07":
                            continue
                file = _file(file)
                if file.name.startswith(".") or file.name not in hashes or _sha(file,budget) != hashes[file.name]:
                    raise ReviewConflict("Published review artifact was changed or replaced.")
                actual.add(file.name); total += file.stat().st_size
            if actual != set(hashes) or total > 128*1024**2:
                raise ReviewConflict("Review artifact inventory/byte budget changed.")
            review_path = _file(directory/"review.json")
            record = json.loads(review_path.read_bytes())
            if (_digest({k:v for k,v in record.items() if k != "review_sha256"}) != record.get("review_sha256") or
                record["classification_file_sha256"] != ctx["file_sha256"] or
                record["review"]["classification_sha256"] != ctx["classification"]["classification_sha256"] or
                marker.get("review_sha256") != record["review_sha256"] or marker.get("revision") != record["review"]["revision"]):
                raise ReviewConflict("Human review content binding changed.")
            history.append(dict(path=review_path,record=record,summary=json.loads((directory/"summary.json").read_bytes())))
        history.sort(key=lambda item:item["record"]["review"]["revision"])
        previous = None
        for index,item in enumerate(history,1):
            review = item["record"]["review"]
            if review["revision"] != index or review["previous_review_sha256"] != previous:
                raise ReviewConflict("Review revisions are not a single consecutive immutable chain.")
            previous = item["record"]["review_sha256"]
        return history

    def get(self, session_id: str, artifact_id: str, *, well_index: int=0, status: str="all", offset: int=0, limit: int=50) -> dict[str, Any]:
        from liquidbiopsy_agent.analysis.ddpcr_task_adapter import _WallBudget
        with _LOCK:
            budget=_WallBudget(seconds=60)
            sess = self._session(session_id); self._idle(sess)
            ctx = self._context(sess,artifact_id,budget); classification = ctx["classification"]
            if status not in _STATUSES|{"all"} or not 0 <= well_index < len(classification["wells"]) or not 0 <= offset <= 50000 or not 1 <= limit <= 200:
                raise ReviewConflict("Choose an existing well and a bounded event page/filter.")
            history = self._history(ctx,budget)
            wells = []
            for index,item in enumerate(classification["wells"]):
                well = item["well"]
                plot = ctx["path"].parent/item["plot"]
                wells.append(dict(index=index,well_id=well["well_id"],sample_id=well["sample_id"],
                    total_events=len(item["events"]),status_counts=item["status_counts"],
                    partition_volume_nl=well["partition_volume_nl"],dilution_factor=well["dilution_factor"],
                    metadata_provenance="Frozen original D6 well declaration; no volume/dilution inferred.",
                    plot_url=f"/api/session/{session_id}/artifact?"+urlencode({"path":str(plot)})))
            selected = classification["wells"][well_index]
            rows = [event for event in selected["events"] if status == "all" or event["status"] == status]
            page = [dict(event_id=e["event_id"],amplitude=e["amplitude"],status=e["status"],suggested_mask=e["suggested_mask"],
                         suggested_targets=[t for i,t in enumerate(classification["targets"]) if e["suggested_mask"] >= 0 and e["suggested_mask"] & (1 << i)]) for e in rows[offset:offset+limit]]
            quantitative_ready = all(w["partition_volume_nl"] is not None and w["dilution_factor"] is not None for w in wells)
            return dict(artifact_id=artifact_id,classification_sha256=classification["classification_sha256"],
                classification_file_sha256=ctx["file_sha256"],task_identity=ctx["task_identity"],
                targets=classification["targets"],calibration=classification["calibration"],wells=wells,
                well_index=well_index,rows=page,filtered_total=len(rows),total_events=len(selected["events"]),offset=offset,limit=limit,
                quantitative_ready=quantitative_ready,quantitative_policy="Known actual partition volume and dilution are required for every sample well. If missing, configure and run a new D6 contract with explicitly supplied actual metadata; originals and prior results are preserved.",
                latest_review=None if not history else {"review_sha256":history[-1]["record"]["review_sha256"],"review":history[-1]["record"]["review"]},
                limits=classification["limits"]+["Reviewer labels are operator declarations, not authenticated identity or clinical truth.","Zero does not prove absence/MRD negativity; saturation is unbounded."])

    def submit(self, session_id: str, body: DDPCRReviewRequest) -> dict[str, Any]:
        from liquidbiopsy_agent.analysis.ddpcr_clustering import DropletReview, apply_ddpcr_review
        from liquidbiopsy_agent.analysis.assay_tables import AssayManifest, run_assay_table
        from liquidbiopsy_agent.analysis.ddpcr_task_adapter import _safe_path, _WallBudget, _cancel
        from liquidbiopsy_agent.analysis.publication import publish_new_directory, remove_generated_tree
        from liquidbiopsy_agent.agent.privacy import artifact_id
        with _LOCK:
            budget=_WallBudget(seconds=60)
            sess = self._session(session_id); self._idle(sess)
            ctx = self._context(sess,body.artifact_id,budget)
            if body.classification_sha256 != ctx["classification"]["classification_sha256"] or body.classification_file_sha256 != ctx["file_sha256"]:
                raise ReviewConflict("Classification changed since this review was opened; reload before submitting.")
            history = self._history(ctx,budget)
            previous = history[-1] if history else None
            if body.revision != len(history)+1 or body.previous_review_sha256 != (previous["record"]["review_sha256"] if previous else None):
                raise ReviewConflict("A newer review exists or predecessor/revision is stale; reload without overwriting history.")
            if body.default_decision == "accept_core_suggestions" and not ctx["classification"]["calibration"]["ready"]:
                raise ReviewConflict("Controls are unresolved. Automatic core labels cannot be accepted; use explicit expert event decisions with evidence.")
            if any(w["well"]["partition_volume_nl"] is None or w["well"]["dilution_factor"] is None for w in ctx["classification"]["wells"]):
                raise ReviewConflict("Known actual partition volume and dilution are required. Configure and run a new D6 contract with explicitly supplied actual metadata; originals are preserved.")
            missing = [name for name in ("numpy","pandas","scipy","statsmodels","matplotlib") if find_spec(name) is None]
            if missing:
                raise ReviewConflict("Local digital-PCR dependencies missing: "+", ".join(missing)+". Install the assay-tables extra; no review was published.")
            review = DropletReview.model_validate({"version":1,"method_id":"ddpcr_clustering",
                "classification_sha256":body.classification_sha256,"reviewer":body.reviewer,
                "reviewed_at":datetime.now(timezone.utc),"revision":body.revision,
                "previous_review_sha256":body.previous_review_sha256,"label_evidence":body.label_evidence,
                "default_decision":body.default_decision,"excluded_partition_policy":"exclude_from_quantitative_denominator",
                "overrides":[e.model_dump() for e in body.overrides]})
            parent = _safe_path(ctx["workspace"]/"analysis"/"ddpcr_reviews"/body.classification_sha256)
            parent.mkdir(parents=True,exist_ok=True)
            if shutil.disk_usage(parent).free < 256*1024**2:
                raise ReviewConflict("At least256MiB free output space is required; no review was published.")
            name = f"review_{body.revision:04d}_{uuid4().hex}"
            staging = parent/("."+name+".partial"); output=parent/name; staging.mkdir()
            job = None
            try:
                job = self.jobs.create_job(session_id=session_id,kind="ddpcr_human_review",exclusive=True)
                job.status = "running"; budget.event=job.cancel_event
                (staging/"request").mkdir()
                request_path=staging/"request"/"review_request.json"
                _json(request_path,review.model_dump(mode="json"))
                applied = apply_ddpcr_review(ctx["path"],request_path,staging/"review",
                    human_review_confirmed=body.confirmed,previous_review_path=previous["path"] if previous else None,cancel_event=budget)
                request_path.rename(staging/"review_request.json")
                remove_generated_tree(staging/"request")
                assay = AssayManifest(assay="digital-pcr",table="reviewed_partitions.csv",value_kind="partitions",
                    units="accepted partitions; known nL partition volume; explicit dilution factor",synthetic=ctx["spec"].source_kind=="synthetic_fixture")
                _json(staging/"review"/"assay_manifest.json",assay.model_dump(mode="json"))
                quantified = run_assay_table(staging/"review"/"assay_manifest.json",staging/"poisson",cancel_event=budget)
                for file in (staging/"review").iterdir():
                    if file.name == ".complete.json":continue
                    target={"report.md":"human_review_report.md","summary.json":"review_summary.json"}.get(file.name,file.name)
                    file.rename(staging/target)
                remove_generated_tree(staging/"review")
                for file in (staging/"poisson").iterdir():
                    if file.name == ".complete.json":continue
                    target={"report.md":"poisson_report.md","provenance.json":"poisson_provenance.json"}.get(file.name,file.name)
                    file.rename(staging/target)
                remove_generated_tree(staging/"poisson")
                record=json.loads((staging/"review.json").read_bytes())
                quantification=[]
                with (staging/"quantification.csv").open(newline="") as stream:
                    for row in csv.DictReader(stream):
                        quantification.append({**row,**{key:float(row[key]) if row[key] else None for key in ("positive_fraction","estimate","lower_95","upper_95")}})
                limits=quantified["limitations"]+["Accepted-only denominator; excluded droplets and volume/control uncertainty are not resolved by this interval.","The submitted reviewer text is not authenticated identity. No clinical probability, LoD, MRD status or automatic target acceptance is inferred."]
                summary={"method_id":"ddpcr_clustering","review_sha256":applied["review_sha256"],"revision":body.revision,
                    "classification_sha256":body.classification_sha256,"human_review_state":"operator_submitted",
                    "quantitative_counts_exported":True,"source_kind":ctx["spec"].source_kind,"validation_level":"V1","limits":limits}
                _json(staging/"summary.json",summary)
                _json(staging/"provenance.json",{**summary,"schema":"liquid_ddpcr_human_review_v1","classification_artifact_id":body.artifact_id,
                    "classification_file_sha256":ctx["file_sha256"],"manifest_sha256":ctx["manifest_sha256"],"input_sha256":ctx["input_sha256"],
                    "previous_review_sha256":body.previous_review_sha256,"human_confirmation":"Explicit local UI confirmation; does not authenticate reviewer identity.",
                    "statistical_engine":"existing assay_tables digital-pcr partitions; exact binomial95% mapped through Poisson occupancy","model_calls":0})
                native_report=(staging/"poisson_report.md").read_text(encoding="utf-8")
                native_heading,separator,native_body=native_report.partition("\n")
                if not separator or not native_heading.startswith("# "):
                    raise ReviewConflict("Existing digital-PCR report has no valid heading; no review was published.")
                native_body=native_body.replace("](quantification.png)",f"]({output/'quantification.png'})")
                def cell(value):
                    return str(value).replace("|","\\|").replace("\n"," ").replace("\r"," ").replace("<","&lt;").replace(">","&gt;")
                count_lines=["## Human-accepted partitions", "", "| Well | Target | Positive | Accepted denominator | Excluded |",
                             "| --- | --- | --- | --- | --- |"]
                count_lines += ["| "+" | ".join(cell(row[key]) for key in
                    ("well_id","target","positive_partitions","total_partitions","excluded_events"))+" |" for row in record["counts"]]
                (staging/"report.md").write_text("# Human-reviewed ddPCR quantification\n\n"+
                    f"Revision {body.revision}. Original classification and previous reviews are retained.\n\n"+
                    "\n".join(count_lines)+"\n\n"+native_body.lstrip()+"\n\n## Human review boundary\n\n"+
                    "\n".join("- "+x for x in limits[-2:])+"\n",encoding="utf-8")
                fresh=self._context(sess,body.artifact_id,budget)
                if any(other_job.job_id != job.job_id for other in self.sessions.for_conversation(sess.conversation_id or sess.session_id)
                       for other_job in self.jobs.pending_writers(other.session_id)):
                    raise ReviewConflict("Another task started in this conversation; no reviewed output was published. Retry after it finishes.")
                if fresh["file_sha256"] != ctx["file_sha256"] or fresh["manifest_sha256"] != ctx["manifest_sha256"] or fresh["input_sha256"] != ctx["input_sha256"]:
                    raise ReviewConflict("Source/classification changed during review; no completed output was published.")
                _cancel(budget)
                files=list(staging.iterdir())
                if not _REQUIRED <= {p.name for p in files} or len(files)>64 or sum(_file(p).stat().st_size for p in files)>128*1024**2:
                    raise ReviewConflict("Review output exceeds its64-artifact/128MiB budget.")
                _json(staging/".complete.json",{"schema":"liquid_ddpcr_human_review_v1","task_identity":ctx["task_identity"],
                    "classification_file_sha256":ctx["file_sha256"],"manifest_sha256":ctx["manifest_sha256"],"revision":body.revision,"review_sha256":applied["review_sha256"]})
                publish_new_directory(staging,output,lambda:_cancel(budget))
                artifacts=[dict(id=artifact_id(p),name=p.name,path=str(p)) for p in sorted(output.iterdir()) if not p.name.startswith(".")]
                result=dict(revision=body.revision,review_sha256=applied["review_sha256"],counts=record["counts"],quantification=quantification,artifacts=artifacts,limits=limits,
                    report_artifact_id=artifact_id(output/"report.md"),review_artifact_id=artifact_id(output/"review.json"),
                    quantification_artifact_id=artifact_id(output/"quantification.csv"),counts_artifact_id=artifact_id(output/"reviewed_partitions.csv"),
                    poisson_report_artifact_id=artifact_id(output/"poisson_report.md"))
                job.status="completed"; job.result={"revision":body.revision,"review_sha256":applied["review_sha256"]}
                with sess.lock:sess.profile_dict=None;sess.plan_dict=None
                return result
            except BaseException:
                if job is not None:job.status="cancelled" if job.cancel_event.is_set() else "failed"
                remove_generated_tree(staging)
                raise
            finally:
                if job is not None:
                    job.finished_at=datetime.now(timezone.utc).isoformat()
                    self.jobs.append_event(job,{"kind":"done","job_status":job.status})
