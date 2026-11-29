"""Whitelist implemented method contracts within the existing assistant tasks.

This module does not schedule tasks, authorize execution or install resources.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
from typing import Any


def _required_method_files(task_key: str) -> set[str]:
    if task_key.startswith("method_length_own_"):
        # Native validators check the complete operation-specific array/table
        # set; both immutable training and inference publish this report.
        return {"report.md"}
    if task_key.startswith("method_lcms_qc_"):
        from .lcms_qc_postprocessing import REQUIRED_ARTIFACTS
        return set(REQUIRED_ARTIFACTS)
    if task_key.startswith("method_dreams_"):
        from .dreams_task_adapter import BASE_FILES
        return set(BASE_FILES)
    if task_key.startswith("method_exai_"):
        from .exai_task_adapter import REQUIRED_ARTIFACTS
        return set(REQUIRED_ARTIFACTS)
    if task_key.startswith("method_genellm_"):
        from .genellm_task_adapter import BASE_FILES
        return set(BASE_FILES)
    if task_key.startswith("method_cna_"):
        return {"summary.json", "results.json", "monitoring.tsv", "report.md", "execution.json", "provenance.json"}
    if task_key.startswith("method_fragle_"):
        return {"predictions.csv", "fragment_counts.csv", "selected_features.csv", "fragment_length_qc.png", "summary.json", "provenance.json", "report.md"}
    if task_key.startswith("method_ddpcr_"):
        return {"summary.json", "classification.json", "droplet_classification.csv", "well_qc.csv", "review_template.json", "report.md", "provenance.json"}
    if task_key.startswith("method_origin_"):
        return {"summary.json", "origin.json", "cell_ranks.tsv", "gene_intensities.tsv", "report.md", "provenance.json"}
    if task_key.startswith("method_target_"):
        return {"summary.json", "candidate_qc.png", "report.md", "provenance.json"}
    if task_key.startswith("method_multiomics_"):
        return {"summary.json", "latent_components.csv", "loadings.csv", "model_arrays.npz", "pairing_audit.json",
                "preprocessing.json", "evaluation.json", "qc.png", "report.md", "provenance.json"}
    if task_key.startswith("method_peak_"):
        return {"summary.json", "counts.csv", "sample_peaks.csv", "frozen_features.json", "qc.json", "peak_qc.png", "report.md"}
    if task_key.startswith("method_size_"):
        return {"summary.json", "components.csv", "curves.csv", "size_fit.png", "report.md"}
    if task_key.startswith("method_lcms_"):
        return {"summary.json", "feature_table.tsv", "preferred_feature_table.tsv", "mass_grid.csv",
                "sample_qc.csv", "feature_qc.csv", "alignment.json", "tic.csv", "eic.csv",
                "tic.png", "qc.png", "report.md", "provenance.json"}
    if task_key.startswith("method_proteomics_"):
        return {"summary.json", "normalized_features.csv", "protein_summaries.csv", "contrasts.csv",
                "model_fits.json", "plot_run_mapping.csv", "feature_availability_qc.csv", "feature_qc.png", "report.md", "provenance.json"}
    return set()


def _bound_adapter_validator(task_key: str):
    if task_key.startswith("method_length_own_"):
        return lambda marker, manifest, workspace: _independent_length_completion_valid(marker, manifest, workspace, task_key)
    if task_key.startswith("method_lcms_qc_"):
        from .lcms_qc_task_adapter import lcms_qc_completion_valid
        return lcms_qc_completion_valid
    if task_key.startswith("method_dreams_"):
        from .dreams_task_adapter import dreams_completion_valid
        return dreams_completion_valid
    if task_key.startswith(("method_exai_", "method_genellm_")):
        return lambda marker, manifest, workspace: _model_completion_valid(marker, manifest, workspace, task_key)
    if task_key.startswith("method_fragle_"):
        return lambda marker, manifest, workspace: _fragle_completion_valid(marker, manifest, workspace, task_key)
    if task_key.startswith("method_ddpcr_"):
        from .ddpcr_task_adapter import ddpcr_completion_valid
        return ddpcr_completion_valid
    if task_key.startswith("method_origin_"):
        from .fragmentation_origin_task_adapter import origin_completion_valid
        return origin_completion_valid
    if task_key.startswith("method_cna_"):
        from .cna_monitoring_task_adapter import cna_completion_valid
        return cna_completion_valid
    if task_key.startswith("method_peak_"):
        return lambda marker, manifest, workspace: _peak_completion_valid(marker, manifest, workspace, task_key)
    if task_key.startswith(("method_peak_", "method_proteomics_", "method_multiomics_", "method_target_", "method_size_", "method_lcms_")):
        return lambda marker, manifest, workspace: any(
            task.get("ready") and task.get("key") == task_key
            for task in method_task_specs(manifest, workspace)
        )
    return None


def _peak_completion_valid(marker: Path, manifest: Path, workspace: Path, task_key: str) -> bool:
    """Keep v1 reuse semantics; bind explicit v2 to all native artifacts."""
    try:
        tasks = method_task_specs(manifest, workspace)
        if not any(task.get("ready") and task.get("key") == task_key for task in tasks):
            return False
        # A ready v2 task already enforces its 64 KB snapshot cap. Preserve
        # the historical v1 adapter's own (potentially larger) contract limits.
        if manifest.stat().st_size > 64000:
            return True
        body = json.loads(manifest.read_bytes())
        if isinstance(body, dict) and body.get("version") == 2:
            from .cfrna_peak_source_profile import source_peak_completion_valid
            return source_peak_completion_valid(marker, manifest, workspace)
        return True
    except (OSError, ValueError, RuntimeError, TypeError, ImportError):
        return False


def _independent_length_completion_valid(marker: Path, manifest: Path, workspace: Path, task_key: str) -> bool:
    try:
        from .independent_length_task_adapter import independent_length_task_specs, independent_length_completion_valid
        from liquidbiopsy_agent.methods.host_resources import trusted_independent_length_resources
        cap = trusted_independent_length_resources(manifest, workspace)
        if cap is None:
            return False
        tasks = independent_length_task_specs(manifest, workspace, trusted_resources=cap)
        return (any(task.get("ready") and task.get("key") == task_key for task in tasks)
                and independent_length_completion_valid(manifest, marker.parent, workspace, trusted_resources=cap))
    except (OSError, ValueError, RuntimeError, TypeError, ImportError):
        return False


def _model_completion_valid(marker: Path, manifest: Path, workspace: Path, task_key: str) -> bool:
    """Require current host scope as well as the method's frozen-input checks."""
    try:
        if task_key.startswith("method_exai_"):
            from liquidbiopsy_agent.methods.host_resources import trusted_exai_resources
            from .exai_task_adapter import exai_task_specs, verify_exai_outputs
            cap = trusted_exai_resources(manifest, workspace)
            if cap is None:
                return False
            tasks = exai_task_specs(manifest, workspace, trusted_resources=cap)
            if not any(t.get("ready") and t.get("key") == task_key for t in tasks):
                return False
            verify_exai_outputs(marker.parent, manifest, workspace, trusted_resources=cap)
            return True
        from liquidbiopsy_agent.methods.host_resources import trusted_genellm_resources
        from .genellm_task_adapter import genellm_task_specs, genellm_completion_valid
        cap = trusted_genellm_resources(workspace)
        if cap is None:
            return False
        tasks = genellm_task_specs(manifest, workspace, trusted_resources=cap)
        return (any(t.get("ready") and t.get("key") == task_key for t in tasks)
                and genellm_completion_valid(marker, manifest, workspace))
    except (OSError, ValueError, RuntimeError, TypeError, ImportError):
        return False


def _fragle_completion_valid(marker: Path, manifest: Path, workspace: Path, task_key: str) -> bool:
    try:
        from liquidbiopsy_agent.methods.host_resources import trusted_fragle_resources
        from .fragle_task_adapter import fragle_task_specs, verify_fragle_outputs
        cap = trusted_fragle_resources(manifest, workspace)
        if cap is None:
            return False
        tasks = fragle_task_specs(manifest, workspace, trusted_resources=cap)
        if not any(t.get("ready") and t.get("key") == task_key for t in tasks):
            return False
        verify_fragle_outputs(marker.parent, expected_manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest())
        return True
    except (OSError, ValueError, RuntimeError, TypeError):
        return False


def valid_method_sidecar(path: Path, completion: dict, manifest: Path, workspace: Path) -> bool:
    """Permit only a shared receipt bound to this same native completed run.

    Adapter checks still verify the frozen inputs, mandatory per-sample plots,
    artifact hashes and dimensions. This helper only validates the sidecar.
    """
    try:
        from .ddpcr_task_adapter import _safe_path, _regular_file
        path, manifest, workspace = map(_safe_path, (path, manifest, workspace))
        if path.name != "method_completion.json" or not _regular_file(path) or not 0 < path.stat().st_size <= 64000:
            return False
        body = json.loads(path.read_bytes())
        if not isinstance(body, dict) or set(body) != {"task_key", "files", "input_contract"}:
            return False
        binding = body["input_contract"]
        if (not isinstance(binding, dict) or set(binding) != {"path", "sha256"}
                or not manifest.is_relative_to(workspace)
                or binding != {"path": manifest.relative_to(workspace).as_posix(), "sha256": completion.get("manifest_sha256")}):
            return False
        identity = completion.get("task_identity")
        prefix = {"ddpcr_clustering": "method_ddpcr_", "fragmentation_cell_origin": "method_origin_",
                  "tumor_informed_cna_monitoring": "method_cna_", "ctdna_read_error_model": "method_dreams_",
                  "cfrna_exai": "method_exai_", "cfrna_genellm": "method_genellm_",
                  "cfrna_peak_calling_source_profile_v2": "method_peak_",
                  "independent_length_regressor": "method_length_own_"}.get(completion.get("adapter_id"))
        if not isinstance(identity, str) or prefix is None or body["task_key"] != prefix + identity:
            return False
        records = body["files"]
        if not isinstance(records, list) or not 1 <= len(records) <= 64 or not all(isinstance(r, dict) and set(r) == {"name", "bytes", "sha256"} for r in records):
            return False
        if len({r["name"] for r in records}) != len(records) or {r["name"]: r["sha256"] for r in records} != completion.get("artifact_sha256"):
            return False
        return all(Path(r["name"]).name == r["name"] and not r["name"].startswith(".")
                   and not (path.parent / r["name"]).is_symlink()
                   and (path.parent / r["name"]).stat().st_size == r["bytes"] for r in records)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, AttributeError):
        return False


def _complete_artifact_names(root: Path) -> set[str]:
    names = set()
    for path in root.iterdir():
        if path.name in {".complete.json", "method_completion.json"}:
            if path.is_symlink() or not path.is_file():
                raise ValueError("Completion receipts must remain regular local files.")
            continue
        if path.name.startswith("._") and path.is_file() and not path.is_symlink():
            with path.open("rb") as stream:
                if (root / path.name[2:]).is_file() and stream.read(4) == b"\x00\x05\x16\x07":
                    continue
        if path.name.startswith(".") or path.is_symlink() or not path.is_file():
            raise ValueError("Completed scientific outputs require flat regular artifacts.")
        names.add(path.name)
    return names


def _target_tables_complete(task_key: str, root: Path, names: set[str]) -> bool:
    if not task_key.startswith("method_target_"):
        return True
    summary = root / "summary.json"
    if not summary.is_file() or summary.stat().st_size > 64000:
        return False
    body = json.loads(summary.read_text(encoding="utf-8"))
    branches = body.get("candidate_counts") if isinstance(body, dict) else None
    return (isinstance(branches, dict) and bool(branches) and set(branches) <= {"epitope", "fusion"}
            and all({branch + suffix for suffix in ("_read_evidence.tsv", "_nullomer_counts.tsv", "_candidates.tsv")} <= names for branch in branches))


def method_task_specs(path: str | Path, workspace: Path) -> list[dict[str, Any]]:
    """Keep blocked scientific adapters compatible with the established UI task."""
    tasks = _method_task_specs(path, workspace)
    for task in tasks:
        task.setdefault("rationale", "Review scientific prerequisites before execution.")
        task.setdefault("command_preview", "Review the method contract; no analysis was run.")
        task.setdefault("programmatic_api", "liquidbiopsy_agent.analysis.method_dispatch.method_task_specs")
    return tasks


def _method_task_specs(path: str | Path, workspace: Path) -> list[dict[str, Any]]:
    path = Path(path)
    try:
        if path.stat().st_size > 64000:
            raise ValueError("Scientific method contract exceeds the 64 KB limit.")
        body = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(body, dict):
            raise ValueError("Scientific method contract must be an object.")
        if body.get("method_id") == "ctdna_read_error_model":
            from .dreams_task_adapter import dreams_task_specs
            return dreams_task_specs(path, workspace)
        if body.get("method_id") == "lcms_qc_postprocessing":
            from .lcms_qc_task_adapter import lcms_qc_task_specs
            return lcms_qc_task_specs(path, workspace)
        if body.get("method_id") == "cfrna_exai":
            from .exai_task_adapter import exai_task_specs
            from liquidbiopsy_agent.methods.host_resources import trusted_exai_resources
            return exai_task_specs(path, workspace, trusted_resources=trusted_exai_resources(path, workspace))
        if body.get("method_id") == "cfrna_genellm":
            from .genellm_task_adapter import genellm_task_specs
            from liquidbiopsy_agent.methods.host_resources import trusted_genellm_resources
            return genellm_task_specs(path, workspace, trusted_resources=trusted_genellm_resources(workspace))
        if body.get("method_id") == "cfdna_size_deconvolution":
            from .cfdna_size_deconvolution import size_task_specs
            return size_task_specs(path, workspace)
        if body.get("method_id") == "cfrna_target_sequence_detection":
            from .target_sequence_task_adapter import target_task_specs
            return target_task_specs(path, workspace)
        if body.get("method_id") == "ddpcr_clustering":
            from .ddpcr_task_adapter import ddpcr_task_specs
            return ddpcr_task_specs(path, workspace)
        if body.get("method_id") == "tumor_informed_cna_monitoring":
            from .cna_monitoring_task_adapter import cna_task_specs
            return cna_task_specs(path, workspace)
        if body.get("method_id") == "fragment_length_tumor_fraction":
            if body.get("resource_kind") == "project_independent_trained_length_regressor":
                from .independent_length_task_adapter import independent_length_task_specs
                from liquidbiopsy_agent.methods.host_resources import trusted_independent_length_resources
                return independent_length_task_specs(path, workspace,
                    trusted_resources=trusted_independent_length_resources(path, workspace))
            from .fragle_task_adapter import fragle_task_specs
            from liquidbiopsy_agent.methods.host_resources import trusted_fragle_resources
            specs = fragle_task_specs(path, workspace, trusted_resources=trusted_fragle_resources(path, workspace))
            # Detailed readiness stays in the local snapshot receipt; the
            # established AssistantTask schema carries ready/missing_inputs.
            return [{k: v for k, v in spec.items() if k != "material_readiness"} for spec in specs]
        if body.get("method_id") == "fragmentation_cell_origin":
            from .fragmentation_origin_task_adapter import origin_task_specs
            return origin_task_specs(path, workspace)
        if body.get("method_id") == "lcms_feature_extraction":
            from .lcms_task_adapter import lcms_task_specs
            return lcms_task_specs(path, workspace)
        if body.get("method_id") == "proteomics_feature_statistics":
            from .proteomics_task_adapter import proteomics_task_specs
            return proteomics_task_specs(path, workspace)
        if body.get("method_id") == "cfrna_peak_calling":
            from .cfrna_peak_task_adapter import peak_task_specs
            return peak_task_specs(path, workspace)
        if body.get("method_id") == "cfrna_peak_cnn":
            from .cfrna_peak_task_adapter import blocked_peak_cnn_task
            return blocked_peak_cnn_task(path)
        if body.get("method_id") in ("multiomics_factor_model", "multiomics_supervised_integration"):
            from .multiomics_task_adapter import multiomics_task_specs
            return multiomics_task_specs(path, workspace)
        raise ValueError("This scientific method has no implemented contract adapter. Guidance does not establish execution readiness.")
    except (OSError, ValueError) as exc:
        return [{"key": "method_invalid_" + hashlib.sha256(str(path).encode()).hexdigest()[:16],
                 "title": "Review Scientific Method Contract", "rationale": str(exc),
                 "command_preview": "Correct the method contract; no analysis was run.",
                 "programmatic_api": "liquidbiopsy_agent.analysis.method_dispatch.method_task_specs",
                 "ready": False, "missing_inputs": [str(exc)], "parameters": {}, "notes": [path.name]}]


def write_method_completion(task_key: str, result: dict[str, Any], *, manifest_path: str | Path | None = None,
                            workspace: str | Path | None = None) -> None:
    root = Path(result["output_dir"]).resolve()
    if not _required_method_files(task_key):
        raise ValueError("Unknown method completion contract.")
    if not (root / ".complete.json").is_file():
        raise ValueError("Method did not publish a complete output manifest.")
    files = []
    for value in result.get("generated_files", []):
        path = Path(value).resolve()
        if not path.is_relative_to(root) or not path.is_file() or not path.stat().st_size:
            raise ValueError("Method reported an invalid or foreign output artifact.")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        files.append({"name": path.relative_to(root).as_posix(), "bytes": path.stat().st_size,
                      "sha256": digest})
    if not files:
        raise ValueError("Empty output directory does not establish scientific completion.")
    names = {file["name"] for file in files}
    if (not _required_method_files(task_key) <= names or names != _complete_artifact_names(root)
            or not _target_tables_complete(task_key, root, names)):
        raise ValueError("Method is missing required numerical, figure, report or provenance artifacts.")
    receipt = {"task_key": task_key, "files": files}
    validator = _bound_adapter_validator(task_key)
    if validator is not None or manifest_path is not None or workspace is not None:
        if manifest_path is None or workspace is None:
            raise ValueError("Owned input binding is required for this method completion.")
        from .ddpcr_task_adapter import _safe_path
        manifest, owner = _safe_path(manifest_path), _safe_path(workspace)
        if not manifest.is_relative_to(owner) or (validator is not None and not validator(root / ".complete.json", manifest, owner)):
            raise ValueError("Scientific completion no longer matches its owned frozen inputs.")
        digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
        receipt["input_contract"] = {"path": manifest.relative_to(owner).as_posix(), "sha256": digest}
    (root / "method_completion.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


def method_completion_valid(path: str | Path, task_key: str, workspace: str | Path) -> bool:
    """Verify owned artifact integrity before reusing an existing task's result."""
    try:
        from .ddpcr_task_adapter import _safe_path, _regular_file
        path, workspace = _safe_path(path), _safe_path(workspace)
        if not _regular_file(path) or not path.is_relative_to(workspace) or not 0 < path.stat().st_size <= 64000:
            return False
        body = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(body, dict):
            return False
        if not _required_method_files(task_key):
            return False
        files = body.get("files", [])
        if not isinstance(files, list) or not all(isinstance(r, dict) for r in files):
            return False
        if body.get("task_key") != task_key or not 1 <= len(files) <= 64 or not (path.parent / ".complete.json").is_file():
            return False
        if not _required_method_files(task_key) <= {r["name"] for r in files}:
            return False
        names = {r["name"] for r in files}
        if len(names) != len(files) or names != _complete_artifact_names(path.parent) or not _target_tables_complete(task_key, path.parent, names):
            return False
        marker = path.parent / ".complete.json"
        if marker.stat().st_size > 64000:
            return False
        completion = json.loads(marker.read_text(encoding="utf-8"))
        if not isinstance(completion, dict) or completion.get("artifact_sha256") != {r["name"]: r["sha256"] for r in files}:
            return False
        for record in files:
            file = (path.parent / record["name"]).resolve()
            maximum = (256 if task_key.startswith(("method_lcms_", "method_target_")) else 64 if task_key.startswith(("method_exai_", "method_genellm_", "method_dreams_")) else 32) * 1024**2
            if not file.is_relative_to(path.parent) or not file.is_file() or not 0 < file.stat().st_size <= maximum:
                return False
            if file.stat().st_size != record["bytes"]:
                return False
            with file.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != record["sha256"]:
                    return False
        validator = _bound_adapter_validator(task_key)
        if validator is not None or "input_contract" in body:
            from .ddpcr_task_adapter import _safe_path
            binding = body.get("input_contract")
            if not isinstance(binding, dict) or set(binding) != {"path", "sha256"}:
                return False
            relative = Path(binding["path"])
            if relative.is_absolute() or ".." in relative.parts or "\\" in binding["path"]:
                return False
            manifest = _safe_path(workspace / relative)
            if not manifest.is_relative_to(workspace) or not manifest.is_file() or not 0 < manifest.stat().st_size <= 64000:
                return False
            if hashlib.sha256(manifest.read_bytes()).hexdigest() != binding["sha256"]:
                return False
            return validator(marker, manifest, workspace) if validator is not None else True
        return True
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return False
