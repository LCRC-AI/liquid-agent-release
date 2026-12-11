"""Controller-owned, bounded experimental ddPCR clustering tasks.

Configuration and readiness read actual amplitudes but never fit a cluster or
grant human review. The adapter publishes unsigned suggestions only. Local
file/snapshot/publication helpers are shared with the owned D9 adapter.
"""
from __future__ import annotations

import csv
import hashlib
from importlib.util import find_spec
import json
from pathlib import Path
import shutil
import time
from typing import Any, Literal
from uuid import uuid4

from pydantic import ConfigDict, Field, model_validator

from .ddpcr_clustering import ClusteringManifest, ClusteringParameters, DropletWell
from liquidbiopsy_agent.methods.contracts import SHA256

ADAPTER_VERSION = 1
METHOD_ID = "ddpcr_clustering"
TASK_PREFIX = "method_ddpcr_"
MAX_MANIFEST_BYTES = 64000
MAX_ARTIFACTS = 64
MAX_ARTIFACT_BYTES = 32*1024**2
MAX_OUTPUT_BYTES = 128*1024**2
SNAPSHOT_RESERVE = 100*1024**2
REQUIRED_FILES = frozenset({"summary.json", "classification.json", "droplet_classification.csv", "well_qc.csv",
                            "review_template.json", "report.md", "provenance.json"})


class StrictClusteringParameters(ClusteringParameters):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class ClusteringConfigurationWell(DropletWell):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    input_sha256: SHA256 | None = None
    specimen_type: Literal["plasma", "serum", "blood", "cell_line", "FFPE"]


class ClusteringConfiguration(ClusteringManifest):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    molecular_material: Literal["cfDNA", "DNA"] | None = None
    platform: Literal["Bio-Rad QX100", "Bio-Rad QX200"] | None = None
    wells: tuple[ClusteringConfigurationWell, ...] = Field(min_length=1, max_length=32)
    parameters: StrictClusteringParameters = Field(default_factory=StrictClusteringParameters)
    max_total_bytes: int = Field(default=64*1024**2, ge=1, le=64*1024**2)
    max_total_events: int = Field(default=40000, ge=3, le=40000)
    max_wall_seconds: float = Field(default=300, gt=0, le=600)

    @model_validator(mode="after")
    def compatible_material(self):
        if self.source_kind == "observed_assay" and any(w.specimen_type not in ("plasma", "serum", "blood") for w in self.wells):
            raise ValueError("Observed product inputs must be liquid-biopsy plasma/serum/blood; FFPE/cell_line are confined to explicit author_reference or synthetic_fixture validation.")
        if self.molecular_material == "cfDNA" and any(w.specimen_type not in ("plasma", "serum") for w in self.wells):
            raise ValueError("cfDNA specimens require explicit plasma/serum; cell/tissue DNA is not relabelled as circulating DNA.")
        return self


def _cancel(event: Any = None) -> None:
    if event is not None and event.is_set():
        raise InterruptedError("Owned scientific task cancelled; no completed output was published.")


class _WallBudget:
    """Cooperative whole-phase deadline, including metadata, hash and preflight."""
    def __init__(self, event=None, seconds=600, started=None):
        self.event = event
        self.seconds = seconds
        self.started = time.monotonic() if started is None else started

    def is_set(self):
        _cancel(self.event)
        if time.monotonic()-self.started > self.seconds:
            raise TimeoutError("Scientific task wall budget exceeded; no completed result was published.")
        return False


def _safe_path(value: str | Path) -> Path:
    """Preserve caller path evidence before canonicalising fixed OS aliases."""
    path = Path(value).absolute()
    for part in (path, *path.parents):
        if part.is_symlink():
            allowed = {Path("/tmp"): Path("/private/tmp"), Path("/var"): Path("/private/var")}
            if part not in allowed or part.resolve() != allowed[part]:
                raise ValueError("Scientific paths may not contain user symlink components, including internal source links.")
    return path.resolve()


def _regular_file(path: Path) -> bool:
    # A hardlink can mutate an apparently owned snapshot through another path.
    return path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1


def _hash(path: Path, event: Any = None) -> str:
    _cancel(event)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024**2), b""):
            _cancel(event); digest.update(block)
    _cancel(event)
    return digest.hexdigest()


def _json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, allow_nan=False)+"\n", encoding="utf-8")


def _role_inputs(root: Path, declarations: dict[str, tuple[str, str | None, int, set[str]]], max_total: int) -> tuple[dict[str, Path], dict[str, str | None]]:
    paths, expected, identities = {}, {}, set()
    total = 0
    for role, (relative, digest, maximum, suffixes) in declarations.items():
        value = Path(relative)
        if value.is_absolute() or ".." in value.parts or any(c in relative for c in (":", "\\", "\x00")):
            raise ValueError("Scientific input paths must be relative within the configured source.")
        path = _safe_path(root/value)
        if not path.is_relative_to(root) or not path.is_file() or path.suffix.lower() not in suffixes:
            raise ValueError("Scientific inputs must be existing files with the declared format inside the source; symlink escapes are forbidden.")
        stat = path.stat(); total += stat.st_size
        if stat.st_nlink != 1:
            raise ValueError("Scientific input hardlink aliases are forbidden, including aliases outside declared roles.")
        if not 0 < stat.st_size <= maximum or total > max_total:
            raise ValueError("Scientific input is empty or exceeds the role/aggregate byte budget.")
        identity = (stat.st_dev, stat.st_ino)
        if path in paths.values() or identity in identities:
            raise ValueError("Distinct scientific roles cannot alias one physical input file.")
        paths[role], expected[role] = path, digest
        identities.add(identity)
    return paths, expected


def _serialized(model: Any) -> bytes:
    payload = model.model_dump_json(indent=2).encode()
    if not 0 < len(payload) <= MAX_MANIFEST_BYTES:
        raise ValueError("Scientific task manifest exceeds the64KB metadata budget.")
    return payload


def _stage_snapshot(source: str | Path, workspace: str | Path, spec: Any, role_reader: Any,
                    freeze: Any, core_builder: Any, adapter_id: str, *, cancel_event: Any = None) -> dict[str, Any]:
    cancel_event = _WallBudget(cancel_event, spec.max_wall_seconds)
    _cancel(cancel_event); _serialized(spec)
    source, workspace = _safe_path(source), _safe_path(workspace)
    if source.is_file():source = source.parent
    if not source.is_dir() or workspace.is_relative_to(source):
        raise ValueError("An owned conversation workspace must be outside the read-only input source.")
    paths, expected = role_reader(source, spec)
    hashes = {k: _hash(p, cancel_event) for k,p in paths.items()}
    if any(expected[k] is not None and expected[k] != hashes[k] for k in paths):
        raise ValueError("Supplied input SHA256 differs from the controller's actual file hash.")
    workspace.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(workspace).free < sum(p.stat().st_size for p in paths.values())+SNAPSHOT_RESERVE:
        raise ValueError("Insufficient free space before copying the owned scientific snapshot.")
    parent = workspace/"method_inputs"
    if not _safe_path(parent).is_relative_to(workspace):
        raise ValueError("Owned method_inputs directory escapes the conversation workspace.")
    root = parent/uuid4().hex
    root.mkdir(parents=True)
    try:
        files = {}
        for role, path in paths.items():
            target = root/(role+path.suffix.lower())
            with path.open("rb") as src, target.open("xb") as dst:
                for block in iter(lambda: src.read(1024**2), b""):
                    _cancel(cancel_event); dst.write(block)
            if _hash(target, cancel_event) != hashes[role]:
                raise ValueError("Scientific input changed while copying its owned snapshot.")
            files[role] = target.name
        staged = freeze(spec, files, hashes)
        payload = _serialized(staged)
        manifest = root/"input.method.json"; manifest.write_bytes(payload)
        native = core_builder(staged, require_ready=False)
        core_hash = None
        if native is not None:
            native_bytes = _serialized(native)
            (root/"native.input.json").write_bytes(native_bytes)
            core_hash = hashlib.sha256(native_bytes).hexdigest()
        _json(root/".snapshot.json", {"adapter_id": adapter_id, "adapter_version": ADAPTER_VERSION,
            "manifest_sha256": hashlib.sha256(payload).hexdigest(), "input_sha256": hashes,
            "files": files, "native_manifest_sha256": core_hash, "original_source_root": str(source)})
        if any(_hash(path, cancel_event) != hashes[k] for k,path in paths.items()):
            raise ValueError("Scientific source changed during configuration; no snapshot was retained.")
        _cancel(cancel_event)
        return {"manifest_path": str(manifest), "input_sha256": hashes, "analysis_started": False,
            "validation_level": "V1", "next": "Inspect the owned experimental contract; configuration does not authorize analysis or human review."}
    except BaseException:
        from .publication import remove_generated_tree
        remove_generated_tree(root); raise


def _read_snapshot(path: Path, model: Any, role_reader: Any, core_builder: Any, adapter_id: str, *, cancel_event: Any = None):
    started = time.monotonic()
    _cancel(cancel_event)
    path = _safe_path(path)
    if not _regular_file(path) or not 0 < path.stat().st_size <= MAX_MANIFEST_BYTES:
        raise ValueError("Scientific task manifest must be a bounded64KB file.")
    payload = path.read_bytes(); spec = model.model_validate_json(payload)
    cancel_event = _WallBudget(cancel_event, spec.max_wall_seconds, started)
    _cancel(cancel_event)
    paths, expected = role_reader(path.parent, spec)
    hashes = {k: _hash(p, cancel_event) for k,p in paths.items()}
    if any(expected[k] is None or hashes[k] != expected[k] for k in paths):
        raise ValueError("Owned input differs from its frozen controller SHA256.")
    marker = _safe_path(path.parent/".snapshot.json")
    if not _regular_file(marker) or not 0 < marker.stat().st_size <= MAX_MANIFEST_BYTES:
        raise ValueError("A controller-owned snapshot receipt is required; model declarations cannot create ownership.")
    receipt = json.loads(marker.read_bytes())
    if not isinstance(receipt, dict) or receipt.get("adapter_id") != adapter_id or receipt.get("adapter_version") != ADAPTER_VERSION or receipt.get("manifest_sha256") != hashlib.sha256(payload).hexdigest() or receipt.get("input_sha256") != hashes or receipt.get("files") != {k:str(p.relative_to(path.parent)) for k,p in paths.items()}:
        raise ValueError("Owned snapshot identity or input SHA256 no longer matches its controller receipt.")
    native = core_builder(spec, require_ready=False)
    core_hash = hashlib.sha256(_serialized(native)).hexdigest() if native is not None else None
    if receipt.get("native_manifest_sha256") != core_hash:
        raise ValueError("Native scientific manifest differs from its controller-derived declaration.")
    native_path = path.parent/"native.input.json"
    if native is not None and (not _regular_file(_safe_path(native_path)) or _hash(native_path, cancel_event) != core_hash):
        raise ValueError("Native scientific manifest was changed or replaced.")
    _cancel(cancel_event)
    return spec, paths, hashes, hashlib.sha256(payload).hexdigest(), native_path


def _identity(path: Path, spec: Any, hashes: dict[str,str], adapter_id: str) -> str:
    return hashlib.sha256(json.dumps([str(path.resolve()),spec.model_dump(mode="json"),hashes,adapter_id,ADAPTER_VERSION],sort_keys=True,allow_nan=False).encode()).hexdigest()[:16]


def _new_staging(output: Path, manifest: Path):
    output, manifest = _safe_path(output), _safe_path(manifest)
    source = json.loads((manifest.parent/".snapshot.json").read_bytes()).get("original_source_root")
    if output.exists() or output.is_relative_to(manifest.parent) or (source and output.is_relative_to(Path(source))):
        raise ValueError("Use a new output outside the read-only source; previous result history is preserved.")
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = output.with_name("."+output.name+".adapter-"+uuid4().hex); staging.mkdir()
    return staging


def _flatten_native(root: Path, native: Path) -> dict[str,Any]:
    completion = json.loads((native/".complete.json").read_bytes())
    for path in native.iterdir():
        if path.name == ".complete.json":continue
        if path.is_symlink() or not path.is_file() or path.name.startswith("."):
            raise ValueError("Native analysis returned an invalid artifact tree.")
        path.rename(root/path.name)
    (native/".complete.json").unlink(); native.rmdir()
    return completion


def _publish(staging: Path, output: Path, required: frozenset[str], completion: dict[str,Any], check: Any):
    files = list(staging.iterdir())
    if not required <= {p.name for p in files} or not 1 <= len(files) <= MAX_ARTIFACTS:
        raise ValueError("Scientific result is missing required artifacts or exceeds the64-file publication budget.")
    if any(not _regular_file(p) or not 0 < p.stat().st_size <= MAX_ARTIFACT_BYTES for p in files) or sum(p.stat().st_size for p in files) > MAX_OUTPUT_BYTES:
        raise ValueError("Scientific output exceeds the32MiB artifact/128MiB aggregate budget.")
    _json(staging/".complete.json",completion)
    from .publication import publish_new_directory
    publish_new_directory(staging,output,check)
    return [str(p) for p in sorted(output.iterdir()) if not p.name.startswith(".")]


def _completion_valid(path: str | Path, manifest: str | Path, workspace: str | Path, reader: Any, adapter_id: str, required: frozenset[str]) -> bool:
    try:
        budget = _WallBudget()
        path = _safe_path(path); workspace = _safe_path(workspace); manifest = _safe_path(manifest)
        if not _regular_file(path) or not path.is_relative_to(workspace) or not manifest.is_relative_to(workspace) or not 0 < path.stat().st_size <= MAX_MANIFEST_BYTES or path.name != ".complete.json":return False
        spec, _, hashes, manifest_hash, _ = reader(manifest, cancel_event=budget)
        budget.seconds = spec.max_wall_seconds
        _cancel(budget)
        if callable(required):required = required(spec)
        body = json.loads(path.read_bytes()); artifacts = body["artifact_sha256"]
        if body.get("adapter_id") != adapter_id or body.get("adapter_version") != ADAPTER_VERSION or body.get("manifest_sha256") != manifest_hash or body.get("input_sha256") != hashes or body.get("task_identity") != _identity(manifest,spec,hashes,adapter_id):return False
        if not isinstance(artifacts,dict) or not required <= set(artifacts) or not 1 <= len(artifacts) <= MAX_ARTIFACTS:return False
        actual = set()
        for entry in path.parent.iterdir():
            _cancel(budget)
            if entry == path:continue
            if entry.name == "method_completion.json":
                from .method_dispatch import valid_method_sidecar
                if valid_method_sidecar(entry, body, manifest, workspace):continue
                return False
            if entry.name.startswith("._") and _regular_file(entry):
                primary = path.parent/entry.name[2:]
                with entry.open("rb") as stream:
                    if primary.name in artifacts and _regular_file(primary) and stream.read(4) == b"\x00\x05\x16\x07":continue
            if entry.name.startswith(".") or not _regular_file(entry):return False
            actual.add(entry.name)
        if actual != set(artifacts):return False
        total = 0
        for name,digest in artifacts.items():
            relative = Path(name)
            if relative.is_absolute() or len(relative.parts)!=1 or name.startswith(".") or "\\" in name:return False
            artifact = path.parent/relative
            if not _regular_file(artifact) or not 0 < artifact.stat().st_size <= MAX_ARTIFACT_BYTES or _hash(artifact,budget)!=digest:return False
            total += artifact.stat().st_size
        return total <= MAX_OUTPUT_BYTES
    except (OSError,ValueError,TypeError,KeyError,RuntimeError):return False


def _ddpcr_resources(root, spec):
    return _role_inputs(root,{f"well_{i}":(w.input,w.input_sha256,16*1024**2,{".csv"}) for i,w in enumerate(spec.wells)},spec.max_total_bytes)


def _freeze_ddpcr(spec,files,hashes):
    value=spec.model_dump(mode="json")
    value["wells"]=[{**w.model_dump(mode="json"),"input":files[f"well_{i}"],"input_sha256":hashes[f"well_{i}"]} for i,w in enumerate(spec.wells)]
    return ClusteringConfiguration.model_validate_json(json.dumps(value))


def _ddpcr_core(spec,*,require_ready=True):
    if spec.platform is None or spec.molecular_material is None:
        if require_ready:raise ValueError("The actual ddPCR platform and molecular material are unknown; configuration does not infer them.")
        return None
    return ClusteringManifest.model_validate_json(json.dumps({k:v for k,v in spec.model_dump(mode="json").items() if k not in ("max_total_bytes","max_total_events","max_wall_seconds")}))


def _ddpcr_required(spec):
    return REQUIRED_FILES | frozenset("well-"+hashlib.sha256(w.well_id.encode()).hexdigest()[:12]+".png" for w in spec.wells if w.role == "sample")


def stage_ddpcr_contract(source,workspace,spec:ClusteringConfiguration,*,cancel_event=None):
    return _stage_snapshot(source,workspace,spec,_ddpcr_resources,_freeze_ddpcr,_ddpcr_core,METHOD_ID,cancel_event=cancel_event)


def read_ddpcr_manifest(path,*,cancel_event=None):
    return _read_snapshot(Path(path),ClusteringConfiguration,_ddpcr_resources,_ddpcr_core,METHOD_ID,cancel_event=cancel_event)


def _preflight_ddpcr(spec,paths,*,cancel_event=None):
    _ddpcr_core(spec)
    missing=[name for name in ("numpy","scipy","matplotlib") if find_spec(name) is None]
    if missing:raise ValueError("Missing local dependencies: "+", ".join(missing))
    from .ddpcr_clustering import read_amplitudes
    counts={}
    for key,path in paths.items():
        _cancel(cancel_event)
        counts[key]=len(read_amplitudes(path,spec.parameters))
    _cancel(cancel_event)
    if sum(counts.values())>spec.max_total_events:raise ValueError("Amplitude records exceed the aggregate event budget; no fitting was performed.")
    return counts


def ddpcr_task_specs(path,workspace:Path):
    supplied_path=Path(path)
    budget=_WallBudget()
    try:
        path=_safe_path(path);workspace=_safe_path(workspace)
        if not path.is_relative_to(workspace):raise ValueError("Task requires a controller snapshot inside this conversation workspace.")
        spec,paths,hashes,_,_=read_ddpcr_manifest(path,cancel_event=budget)
        budget.seconds=spec.max_wall_seconds
        _cancel(budget)
        _preflight_ddpcr(spec,paths,cancel_event=budget)
        identity=_identity(path,spec,hashes,METHOD_ID)
        return [{"key":TASK_PREFIX+identity,"title":"ddPCR Clustering (Experimental, Human Review Pending)",
            "rationale":"Run all three V1 clustering families on actual declared amplitudes; no accepted target counts or Poisson concentration.",
            "command_preview":f"liquid-agent ddpcr-clustering {path.name} --output <new-run-directory>",
            "programmatic_api":"liquidbiopsy_agent.analysis.ddpcr_task_adapter.run_ddpcr_task","ready":True,"missing_inputs":[],
            "parameters":{"manifest_path":str(path),"output_dir":str(workspace/"analysis"/"methods"/f"ddpcr_{identity}_{uuid4().hex[:10]}")},
            "notes":["V1 experimental; expert review is pending and cannot be supplied as a model permission flag.","Missing controls/volumes stay unknown; clustering cannot provide clinical sensitivity or MRD status."]}]
    except (OSError,ValueError,RuntimeError) as exc:
        return [{"key":"method_invalid_"+hashlib.sha256(str(supplied_path).encode()).hexdigest()[:16],"title":"Review ddPCR Contract","rationale":str(exc),
            "command_preview":"Correct the declared contract; no analysis was performed.","ready":False,"missing_inputs":[str(exc)],"parameters":{},"notes":[supplied_path.name]}]


def run_ddpcr_task(manifest_path,output_dir,*,cancel_event=None,progress_callback=None):
    from .ddpcr_clustering import run_ddpcr_clustering
    started=time.monotonic()
    budget=_WallBudget(cancel_event,started=started)
    manifest=_safe_path(manifest_path);spec,paths,hashes,manifest_hash,native=read_ddpcr_manifest(manifest,cancel_event=budget)
    budget.seconds=spec.max_wall_seconds
    _cancel(budget);_preflight_ddpcr(spec,paths,cancel_event=budget)
    output=_safe_path(output_dir);staging=_new_staging(output,manifest)
    def progress(event):
        _cancel(budget)
        if progress_callback:progress_callback(event)
    try:
        run_ddpcr_clustering(native,staging/"native",cancel_event=budget,progress_callback=progress)
        native_completion=_flatten_native(staging,staging/"native")
        classification=json.loads((staging/"classification.json").read_bytes());wells=classification["wells"]
        with (staging/"droplet_classification.csv").open("w",newline="") as stream:
            writer=csv.writer(stream);writer.writerow(["well_id","event_id","channel1_amplitude","channel2_amplitude","suggested_mask","status","human_accepted"])
            for well in wells:
                for event in well["events"]:writer.writerow([well["well"]["well_id"],event["event_id"],*event["amplitude"],event["suggested_mask"],event["status"],False])
        with (staging/"well_qc.csv").open("w",newline="") as stream:
            writer=csv.writer(stream);writer.writerow(["well_id","all_events","core","rain","ambiguous","rejected","unresolved","partition_volume_nl","dilution_factor"])
            for well in wells:writer.writerow([well["well"]["well_id"],well["all_events"],*[well["status_counts"][k] for k in ("core","rain","ambiguous","rejected","unresolved")],well["well"]["partition_volume_nl"],well["well"]["dilution_factor"]])
        _json(staging/"review_template.json",{"version":1,"method_id":METHOD_ID,"classification_sha256":classification["classification_sha256"],
            "review_state":"pending_human","signed_or_authorized":False,"reviewer":None,"reviewed_at":None,
            "instructions":"This unsigned template is not an accepted DropletReview. A separate explicit human review path must preserve the source classification hash; neither the LLM nor an automatic task can accept these events.",
            "well_ids":[w["well"]["well_id"] for w in wells],"event_decisions":[]})
        limitations=list(classification["limits"])+["All target mappings/calibration are unaccepted algorithmic suggestions; no Poisson count/concentration is exported.",
            "Missing partition volumes/dilutions remain unknown, and absent controls do not gain an inferred identity."]
        findings = [
            f"Processed {len(spec.wells)} input wells: {len(wells)} sample and {len(spec.wells) - len(wells)} control. "
            f"Computed three clustering families on {sum(w['all_events'] for w in wells)} sample droplets. "
            "The control wells are used to assess calibration. Human review remains pending."
        ]
        summary=json.loads((staging/"summary.json").read_bytes());summary.update(adapter_version=ADAPTER_VERSION,
            execution_state="clustering_completed_review_pending",scientific_result_available=True,findings=findings,limitations=limitations,
            source_kind=spec.source_kind,synthetic_engineering_only=spec.source_kind=="synthetic_fixture",parameters=spec.model_dump(mode="json"),
            input_sha256=hashes,manifest_sha256=manifest_hash,human_review_state="pending",quantitative_counts_exported=False,wall_seconds=time.monotonic()-started)
        _json(staging/"summary.json",summary)
        _json(staging/"provenance.json",{"method_id":METHOD_ID,"adapter_version":ADAPTER_VERSION,"manifest_sha256":manifest_hash,"input_sha256":hashes,
            "native_completion":native_completion,"source_commit":summary["source_commit"],"implementation_kind":"independent_reimplementation","validation_level":"V1","source_kind":spec.source_kind,"R_runtime_used":False,"human_authorization_granted":False})
        with (staging/"report.md").open("a",encoding="utf-8") as stream:
            stream.write("\n## Owned task results\n\n"+"\n".join(findings)+"\n\nThe droplet_classification.csv table contains suggestions, not accepted target counts. The unsigned review_template.json does not authorize quantification.\n\n"+"\n".join("- "+s for s in limitations)+"\n")
        progress({"stage":"ddpcr_task_publish","message":"Verifying controller hashes and publishing review-pending research artifacts."})
        _,_,final_hashes,final_manifest_hash,_=read_ddpcr_manifest(manifest,cancel_event=budget)
        if final_hashes!=hashes or final_manifest_hash!=manifest_hash:raise ValueError("Owned scientific inputs changed during clustering.")
        generated=_publish(staging,output,_ddpcr_required(spec),{"adapter_id":METHOD_ID,"adapter_version":ADAPTER_VERSION,"method_id":METHOD_ID,
            "manifest_sha256":manifest_hash,"input_sha256":hashes,"task_identity":_identity(manifest,spec,hashes,METHOD_ID),"validation_level":"V1"},lambda:_cancel(budget))
        return {"output_dir":str(output),"report_path":str(output/"report.md"),"generated_files":generated,"findings":findings,
            "limitations":limitations,"validation_level":"V1","execution_state":"clustering_completed_review_pending","scientific_result_available":True}
    except BaseException:
        from .publication import remove_generated_tree
        remove_generated_tree(staging);raise


def ddpcr_completion_valid(path,manifest,workspace):
    return _completion_valid(path,manifest,workspace,read_ddpcr_manifest,METHOD_ID,_ddpcr_required)
