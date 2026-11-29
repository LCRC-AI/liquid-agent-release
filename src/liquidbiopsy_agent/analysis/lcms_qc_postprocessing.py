"""Independent, QC-only LC-MS postprocessing of an owned completed D4 run.

This is not an asari extraction/alignment step or an exact reproduction of the
Dunn protocol. It uses fixed-span Statsmodels robust LOWESS, positive pooled-QC
signals, linear interpolation only inside their order range, and median-QC
rescaling. No clinical labels, missing-value imputation or cross-batch merging.
Optional scientific packages are imported only on execution.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
import hashlib
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import stat
import sys
import time
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .lcms_feature_extraction import ASARI_VERSION, LCMSManifest
from .publication import publish_new_directory, remove_generated_tree

METHOD_ID = "lcms_qc_postprocessing"
ALGORITHM_VERSION = 1
MAX_BYTES = 512 * 1024**2
NATIVE_ARTIFACTS = frozenset({"summary.json", "feature_table.tsv", "preferred_feature_table.tsv",
    "mass_grid.csv", "sample_qc.csv", "feature_qc.csv", "alignment.json", "tic.csv", "eic.csv",
    "tic.png", "qc.png", "report.md", "provenance.json"})
REQUIRED_ARTIFACTS = frozenset({"summary.json", "feature_diagnostics.tsv", "run_metadata.csv",
    "qc_before_after.png", "report.md", "provenance.json", "configuration.json", "source_binding.json"})
_SOURCE_COLUMNS = ("id_number", "mz", "rtime", "rtime_left_base", "rtime_right_base",
    "parent_masstrack_id", "peak_area", "cSelectivity", "goodness_fitting", "snr", "detection_counts")


class BlankPolicy(BaseModel):
    """An explicit research policy, not a universally validated blank cutoff."""
    model_config = ConfigDict(extra="forbid", strict=True)
    mode: Literal["diagnostic", "filter"] = "diagnostic"
    reference_role: Literal["biological", "pooled_qc"]
    max_blank_to_reference_ratio: float = Field(ge=0, le=1)
    detection_area_threshold: float = Field(ge=0)
    min_reference_detection_fraction: float = Field(gt=0, le=1)
    aggregation: Literal["median_including_zero"] = "median_including_zero"


class LOWESSCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    mode: Literal["none", "qc_lowess_median_rescale"] = "none"
    min_qc_points: int = Field(default=5, ge=5, le=32)
    min_qc_detection_fraction: float = Field(default=0.8, gt=0, le=1)
    frac: float = Field(default=0.75, gt=0, le=1)
    robust_iterations: int = Field(default=3, ge=0, le=5)
    max_qc_gap_fraction: float = Field(default=0.5, gt=0, le=1)
    max_loocv_relative_rmse: float = Field(default=0.3, gt=0, le=1)
    excluded_qc_sample_ids: list[str] = Field(default_factory=list, max_length=32)
    interpolation: Literal["linear_inside_qc_range_only"] = "linear_inside_qc_range_only"
    scale: Literal["raw_area"] = "raw_area"

    @model_validator(mode="after")
    def unique_exclusions(self):
        if len(set(self.excluded_qc_sample_ids)) != len(self.excluded_qc_sample_ids):
            raise ValueError("QC exclusions must be unique explicit injection identities.")
        return self


class LCMSQCLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    max_runs: int = Field(default=32, ge=1, le=32)
    max_features: int = Field(default=50_000, ge=1, le=50_000)
    max_bytes: int = Field(default=MAX_BYTES, ge=1, le=MAX_BYTES)
    timeout_seconds: int = Field(default=600, ge=1, le=600)


class LCMSQCConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal[1] = 1
    method_id: Literal["lcms_qc_postprocessing"] = METHOD_ID
    blank: BlankPolicy
    correction: LOWESSCorrection = Field(default_factory=LOWESSCorrection)
    limits: LCMSQCLimits = Field(default_factory=LCMSQCLimits)

    @model_validator(mode="after")
    def finite(self):
        for model in (self.blank, self.correction):
            if any(isinstance(v, float) and not math.isfinite(v) for v in model.model_dump().values()):
                raise ValueError("LC-MS postprocessing thresholds must be finite.")
        if len(self.model_dump_json().encode()) > 64_000:
            raise ValueError("LC-MS policy exceeds the64KB configuration budget.")
        return self


@dataclass(frozen=True)
class LCMSCompletedExtraction:
    """Controller-only capability: never construct this from model/tool JSON.

    A legacy native marker has no artifact ledger. Inspection creates a frozen
    observed binding; it does not certify a clinical dataset or infer identities.
    """
    directory: Path
    workspace: Path
    artifact_sha256: tuple[tuple[str, str], ...]
    manifest_json: str
    binding_sha256: str


class LCMSCorrectionUnavailable(ValueError):
    def __init__(self, reasons: dict[str, int]):
        self.reasons = reasons
        super().__init__("Requested QC correction has no eligible retained features: " + json.dumps(reasons, sort_keys=True))


class _Budget:
    def __init__(self, seconds=600, event=None):
        self.event = event
        self.deadline = time.monotonic() + seconds

    def check(self):
        if self.event is not None and self.event.is_set():
            raise InterruptedError("LC-MS QC postprocessing cancelled; no completed result published.")
        if time.monotonic() > self.deadline:
            raise TimeoutError("LC-MS QC postprocessing exceeded its cooperative wall budget.")


def _safe_path(value) -> Path:
    raw = Path(os.path.abspath(os.fspath(value)))
    if any(p.is_symlink() for p in (raw, *raw.parents)):
        raise ValueError("LC-MS QC paths must not traverse symlinks.")
    return raw.resolve()


def _hash(path: Path, budget: _Budget | None = None) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024**2), b""):
            if budget: budget.check()
            h.update(chunk)
    return h.hexdigest()


def _json(path: Path, limit=128_000):
    if not 0 < path.stat().st_size <= limit:
        raise ValueError("Scientific metadata is empty or exceeds its bounded JSON contract.")
    body = json.loads(path.read_text(encoding="utf-8"), parse_constant=lambda s: (_ for _ in ()).throw(ValueError("Nonfinite JSON is unsupported.")))
    if not isinstance(body, dict):
        raise ValueError("Scientific metadata must be a bounded JSON object.")
    return body


def _regular(path: Path) -> bool:
    info = path.lstat()
    return not path.is_symlink() and stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size > 0 and os.access(path, os.R_OK)


def _receipt_records(sidecar, files, expected_hashes, prefix):
    records = sidecar.get("files")
    if (set(sidecar) not in ({"task_key", "files"}, {"task_key", "files", "input_contract"})
            or not isinstance(sidecar.get("task_key"), str) or not sidecar["task_key"].startswith(prefix)
            or not isinstance(records, list) or not 1 <= len(records) <= 64
            or not all(isinstance(r, dict) and set(r) == {"name", "sha256", "bytes"} for r in records)
            or any(not isinstance(r["name"], str) or Path(r["name"]).name != r["name"] or r["name"].startswith(".") for r in records)
            or len(records) != len({r["name"] for r in records})
            or {r["name"]: r["sha256"] for r in records} != expected_hashes
            or any(not isinstance(r["bytes"], int) or r["bytes"] != files[r["name"]].stat().st_size for r in records)):
        raise ValueError("Shared completion must record the exact actual native artifact hashes and sizes.")


def _bound_manifest(contract, workspace: Path, budget: _Budget):
    if not isinstance(contract, dict) or set(contract) != {"path", "sha256"} or not isinstance(contract["path"], str):
        raise ValueError("Shared completion requires an owned relative input-contract binding.")
    relative = Path(contract["path"])
    if relative.is_absolute() or ".." in relative.parts or ":" in contract["path"] or "\\" in contract["path"]:
        raise ValueError("A shared input-contract path cannot escape the owned workspace.")
    path = _safe_path(workspace / relative)
    if not path.is_relative_to(workspace / "method_inputs") or not _regular(path) or path.stat().st_size > 64_000 or _hash(path, budget) != contract["sha256"]:
        raise ValueError("Shared input contract is foreign, changed, aliased or exceeds64KB.")
    return path


def _legacy_owned_manifest(workspace: Path, expected_hash: str, spec: LCMSManifest, budget: _Budget):
    """Bounded lookup in the standard owned snapshot directory, never arbitrary JSON paths."""
    base = _safe_path(workspace / "method_inputs")
    if not base.is_dir():
        raise ValueError("Legacy D4 completion needs its unchanged owned method_inputs snapshot.")
    matches = []; count = 0
    for entry in base.iterdir():
        budget.check(); count += 1
        if count > 256:
            raise ValueError("Owned method-input lookup exceeds the bounded256-entry limit.")
        directory = _safe_path(entry)
        if not directory.is_dir(): continue
        path = directory / "input.method.json"
        if not path.exists() and not path.is_symlink(): continue
        path = _safe_path(path)
        if not _regular(path) or path.stat().st_size > 64_000:
            raise ValueError("Legacy owned input contracts must be small regular non-hardlinked files.")
        if _hash(path, budget) == expected_hash:
            parsed = LCMSManifest.model_validate_json(path.read_text(encoding="utf-8"))
            if parsed.model_dump() != spec.model_dump():
                raise ValueError("Legacy owned contract does not preserve actual acquisition metadata.")
            matches.append(path)
    if len(matches) != 1:
        raise ValueError("Legacy D4 completion needs one unique unchanged owned manifest SHA and acquisition contract.")
    return matches[0]


def _native_files(root: Path, max_bytes: int, budget: _Budget):
    names = {}; inodes = set(); metadata_count = 0
    for path in root.iterdir():
        budget.check()
        if path.name.startswith("._") and not path.is_symlink() and path.is_file():
            primary = root / path.name[2:]
            with path.open("rb") as stream:
                if primary.is_file() and not primary.is_symlink() and stream.read(4) == b"\x00\x05\x16\x07":
                    metadata_count += 1
                    continue  # Read-only: verified OS metadata is never deleted here.
        if path.name not in NATIVE_ARTIFACTS | {".complete.json", "worker.log", "method_completion.json"} or not _regular(path):
            raise ValueError("Completed D4 input requires flat, regular, non-hardlinked known native artifacts.")
        inode = (path.stat().st_dev, path.stat().st_ino)
        if inode in inodes:
            raise ValueError("Completed D4 artifacts cannot alias one another.")
        inodes.add(inode); names[path.name] = path
    if not NATIVE_ARTIFACTS | {".complete.json"} <= names.keys() or sum(p.stat().st_size for p in names.values()) > max_bytes:
        raise ValueError("Completed D4 artifacts are incomplete or exceed the512MiB byte contract.")
    return names, metadata_count


def _load_table(path: Path, samples: list[str], max_features: int, budget: _Budget):
    import numpy as np
    import pandas as pd
    columns = None; values = None
    # Stream parsing bounds rows and columns before building scientific arrays.
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.reader(stream, delimiter="\t")
        columns = next(reader, [])
        if len(columns) != len(set(columns)) or columns != [*_SOURCE_COLUMNS, *samples]:
            raise ValueError("Full asari feature table must preserve the exact fixed schema and sample order.")
        values = {name: [] for name in columns}; ids = set()
        for row in reader:
            budget.check()
            if len(values["id_number"]) >= max_features or len(row) != len(columns) or not row[0] or len(row[0]) > 128 or row[0] in ids:
                raise ValueError("Feature count, row shape or unique MS1 identity violates the bounded contract.")
            ids.add(row[0]); values["id_number"].append(row[0])
            for name, value in zip(columns[1:], row[1:]):
                try: number = float(value)
                except ValueError as error: raise ValueError("Native D4 full table requires finite numeric measurements; zero denotes no extracted signal.") from error
                if not math.isfinite(number) or (name in samples and number < 0):
                    raise ValueError("Native D4 full table contains nonfinite or negative sample areas.")
                values[name].append(number)
    if not values["id_number"]:
        raise ValueError("Completed extraction must contain actual MS1 features, not an empty table.")
    table = pd.DataFrame(values)
    if np.any(table.mz.to_numpy() <= 0) or np.any(table.rtime.to_numpy() < 0):
        raise ValueError("MS1 m/z and retention-time coordinates are invalid.")
    return table


def _inspect(root: Path, workspace: Path, limits: LCMSQCLimits, budget: _Budget):
    if not root.is_relative_to(workspace) or root == workspace or not root.is_dir() or not workspace.is_dir():
        raise ValueError("The completed extraction must be an existing owned directory under the controller workspace.")
    files, metadata_count = _native_files(root, limits.max_bytes, budget)
    marker, summary, provenance = (_json(files[name]) for name in (".complete.json", "summary.json", "provenance.json"))
    if (marker.get("engine") != "lcms_feature_extraction" or marker.get("version") != 1 or marker.get("asari_version") != ASARI_VERSION
            or summary.get("engine") != "lcms_feature_extraction" or summary.get("asari_version") != ASARI_VERSION
            or summary.get("implementation_kind") != "original_adapter" or provenance.get("implementation_kind") != "original_adapter"
            or provenance.get("source_version") != ASARI_VERSION):
        raise ValueError("A genuine completed original asari1.18.5 D4 adapter contract is required.")
    spec = LCMSManifest.model_validate(provenance["manifest"])
    if len(spec.runs) > limits.max_runs:
        raise ValueError("Declared run count exceeds the postprocessing budget.")
    if any(r.injection_order > 2**53 for r in spec.runs):
        raise ValueError("Injection orders must be exactly representable in the bounded numerical fit.")
    if not isinstance(provenance.get("input_manifest_sha256"), str) or len(provenance["input_manifest_sha256"]) != 64:
        raise ValueError("D4 provenance must retain its actual input-manifest SHA256.")
    inputs = provenance.get("inputs")
    if not isinstance(inputs, list) or len(inputs) != len(spec.runs):
        raise ValueError("D4 provenance must retain actual source run hashes/roles/order/pool.")
    for run, record in zip(spec.runs, inputs):
        if not isinstance(record, dict) or any(record.get(k) != v for k, v in run.model_dump().items()) or not isinstance(record.get("bytes"), int) or record["bytes"] <= 0:
            raise ValueError("D4 original source receipts disagree with the frozen manifest.")
    samples = [r.sample_id for r in spec.runs]
    table = _load_table(files["feature_table.tsv"], samples, limits.max_features, budget)
    if summary.get("sample_count") != len(samples) or summary.get("feature_count") != len(table):
        raise ValueError("D4 summary dimensions disagree with the actual feature matrix.")
    # Secondary metadata cannot silently relabel injections or combine pools.
    with files["sample_qc.csv"].open(newline="", encoding="utf-8") as stream:
        rows = []
        for row in csv.DictReader(stream):
            budget.check()
            if len(rows) >= limits.max_runs:
                raise ValueError("D4 sample-QC rows exceed the declared run budget.")
            rows.append(row)
    if len(rows) != len(spec.runs):
        raise ValueError("D4 sample-QC row count disagrees with manifest runs.")
    for run, row in zip(spec.runs, rows):
        for name in ("sample_id", "role", "qc_pool_id", "polarity", "batch", "chromatography_method", "injection_order"):
            if row.get(name) != str(getattr(run, name) if getattr(run, name) is not None else ""):
                raise ValueError("D4 sample-QC role/order/pool differs from its manifest.")
    hashes = {name: _hash(path, budget) for name, path in sorted(files.items())}
    if "artifact_sha256" in marker:
        expected = {k: v for k, v in hashes.items() if k not in {".complete.json", "method_completion.json"}}
        if marker["artifact_sha256"] != expected:
            raise ValueError("D4 completion artifact ledger does not match actual native files.")
    if "method_completion.json" in files:
        sidecar = _json(files["method_completion.json"], 64_000)
        _receipt_records(sidecar, files, {k: v for k, v in hashes.items() if k not in {".complete.json", "method_completion.json"}}, "method_lcms_")
        if "input_contract" in sidecar:
            bound = _bound_manifest(sidecar["input_contract"], workspace, budget)
            if sidecar["input_contract"]["sha256"] != provenance["input_manifest_sha256"] or LCMSManifest.model_validate_json(bound.read_text()).model_dump() != spec.model_dump():
                raise ValueError("Shared D4 input contract differs from actual native provenance.")
        else:
            bound = _legacy_owned_manifest(workspace, provenance["input_manifest_sha256"], spec, budget)
        # Match the established D4 native task identity, without re-executing
        # extraction or reading unrelated user data. Input sizes are the actual
        # source receipts observed by its completed worker.
        identity = hashlib.sha256(json.dumps([str(bound), spec.model_dump(mode="json"),
            [(r.sample_id, record["bytes"]) for r, record in zip(spec.runs, inputs)], ASARI_VERSION, 2], sort_keys=True).encode()).hexdigest()[:16]
        if sidecar["task_key"] != "method_lcms_" + identity:
            raise ValueError("Shared D4 task identity differs from its unchanged owned input contract.")
    payload = {"artifact_sha256": hashes, "manifest": spec.model_dump()}
    binding_hash = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return spec, table, hashes, binding_hash, metadata_count


def inspect_lcms_completed_output(completed_directory: str | Path, *, workspace: str | Path,
        limits: LCMSQCLimits | None = None, cancel_event=None) -> LCMSCompletedExtraction:
    """Read actual completion/schema/metadata/bytes/hashes without fitting LOWESS.

    Only the controller passes these paths. Artifact inspection cannot prove
    authenticity against a malicious source administrator; it binds the bytes
    observed in the controller-owned scientific output.
    """
    limits = limits or LCMSQCLimits()
    root, workspace = _safe_path(completed_directory), _safe_path(workspace)
    spec, _, hashes, digest, _ = _inspect(root, workspace, limits, _Budget(limits.timeout_seconds, cancel_event))
    return LCMSCompletedExtraction(root, workspace, tuple(sorted(hashes.items())), spec.model_dump_json(), digest)


def _cv(values):
    import numpy as np
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    if len(values) < 2 or not np.any(values > 0): return None
    # Scale-invariant CV avoids squaring large instrument values in float64.
    normalized = values / np.max(values)
    result = float(normalized.std(ddof=1) / normalized.mean() * 100)
    if not math.isfinite(result): raise ValueError("QC variation is numerically undefined.")
    return result


def _drift(orders, values):
    """Descriptive OLS end-to-end change / mean, percent, not a p-value."""
    import numpy as np
    x, y = np.asarray(orders, float), np.asarray(values, float)
    mask = np.isfinite(y) & (y > 0)
    x, y = x[mask], y[mask]
    if len(x) < 2 or np.ptp(x) <= 0:
        return None
    y = y / np.max(y)
    centered = x - x.mean()
    result = float((centered @ (y - y.mean())) / (centered @ centered) * np.ptp(x) / y.mean() * 100)
    return result if math.isfinite(result) else None


def _lowess_curve(qx, qy, correction: LOWESSCorrection, budget: _Budget):
    import numpy as np
    from statsmodels.nonparametric.smoothers_lowess import lowess
    # A nontrivial local window remains necessary in each held-out fit.
    if math.floor(correction.frac * (len(qx) - 1)) < 3:
        return None, None, "insufficient_lowess_window"
    with np.errstate(all="raise"):
        try:
            fitted = lowess(qy, qx, frac=correction.frac, it=correction.robust_iterations,
                delta=0.0, is_sorted=True, missing="raise", return_sorted=False)
            if not np.all(np.isfinite(fitted)) or np.any(fitted <= 0):
                return None, None, "nonpositive_or_nonfinite_fit"
            errors = []
            for j in range(1, len(qx) - 1):
                budget.check()
                keep = np.arange(len(qx)) != j
                curve = lowess(qy[keep], qx[keep], frac=correction.frac, it=correction.robust_iterations,
                    delta=0.0, is_sorted=True, missing="raise", return_sorted=False)
                if not np.all(np.isfinite(curve)) or np.any(curve <= 0):
                    return None, None, "nonpositive_or_nonfinite_heldout_fit"
                predicted = float(np.interp(qx[j], qx[keep], curve))
                errors.append((predicted - qy[j]) / qy[j])
            score = float(np.sqrt(np.mean(np.square(errors))))
        except (ValueError, FloatingPointError, ZeroDivisionError):
            return None, None, "lowess_numerical_failure"
    if not math.isfinite(score) or score > correction.max_loocv_relative_rmse:
        return None, score if math.isfinite(score) else None, "heldout_qc_error_exceeds_policy"
    return fitted, score, "eligible"


def _process_features(table, spec: LCMSManifest, config: LCMSQCConfiguration, budget: _Budget, progress=None):
    import numpy as np
    import pandas as pd
    samples = [r.sample_id for r in spec.runs]
    values = table[samples].to_numpy(dtype=float)
    orders = np.asarray([r.injection_order for r in spec.runs], float)
    roles = [r.role for r in spec.runs]
    qc_ids = {r.sample_id for r in spec.runs if r.role == "pooled_qc"}
    if not set(config.correction.excluded_qc_sample_ids) <= qc_ids:
        raise ValueError("Every explicit excluded QC identity must name an actual pooled QC injection.")
    qcs = np.array([i for i, r in enumerate(spec.runs) if r.role == "pooled_qc" and r.sample_id not in config.correction.excluded_qc_sample_ids], dtype=int)
    qcs = qcs[np.argsort(orders[qcs])]
    blanks = np.array([i for i, role in enumerate(roles) if role == "blank"], dtype=int)
    refs = np.array([i for i, role in enumerate(roles) if role == config.blank.reference_role], dtype=int)
    blank_mode, enabled = config.blank.mode, config.correction.mode != "none"
    if blank_mode == "filter" and (not len(blanks) or not len(refs)):
        raise ValueError("Explicit blank filtering requires actual blank and declared reference-role injections.")
    corrected = np.full(values.shape, np.nan) if enabled else None
    factors = np.full(values.shape, np.nan) if enabled else None
    statuses = np.full(values.shape, "not_requested", dtype="<U40") if enabled else None
    records = []; kept = []; reasons = {}; eligible_count = 0
    threshold = config.blank.detection_area_threshold
    for i, row in enumerate(values):
        budget.check()
        if progress and i % 1000 == 0:
            progress({"stage": "lcms_qc_features", "message": f"Diagnosing feature {i + 1} of {len(values)}.", "completed_features": i})
        reference = float(np.median(row[refs])) if len(refs) else None
        blank = float(np.median(row[blanks])) if len(blanks) else None
        if any(value is not None and not math.isfinite(value) for value in (reference, blank)):
            raise ValueError("Blank/reference aggregation overflow; no scientific output can be published.")
        detection = float(np.mean(row[refs] > threshold)) if len(refs) else None
        ratio = blank / reference if blank is not None and reference is not None and reference > 0 else None
        if ratio is not None and not math.isfinite(ratio):
            raise ValueError("Blank/reference ratio overflow; explicit finite diagnostics are required.")
        if not len(blanks): blank_reason = "missing_blank_injections"
        elif not len(refs): blank_reason = "missing_reference_role"
        elif reference <= 0: blank_reason = "reference_no_extracted_signal"
        elif detection < config.blank.min_reference_detection_fraction: blank_reason = "reference_detection_below_policy"
        elif ratio > config.blank.max_blank_to_reference_ratio: blank_reason = "blank_ratio_exceeds_policy"
        else: blank_reason = "pass"
        retain = blank_mode != "filter" or blank_reason == "pass"
        kept.append(retain)
        observed = qcs[np.isfinite(row[qcs]) & (row[qcs] > threshold)]
        qx, qy = orders[observed], row[observed]
        cv_before = _cv(qy)
        drift_before = _drift(qx, qy)
        detection_qc = len(observed) / len(qcs) if len(qcs) else None
        reason = "not_requested"; score = None; fitted = None
        if enabled:
            statuses[i, :] = "feature_ineligible"
            if not retain: reason = "excluded_by_blank_policy"
            elif len(qcs) < config.correction.min_qc_points: reason = "insufficient_pooled_qc_injections"
            elif len(observed) < config.correction.min_qc_points: reason = "insufficient_detected_positive_qc"
            elif detection_qc < config.correction.min_qc_detection_fraction: reason = "qc_detection_below_policy"
            elif float(np.max(np.diff(qx)) / np.ptp(qx)) > config.correction.max_qc_gap_fraction: reason = "qc_order_gap_exceeds_policy"
            else:
                fitted, score, reason = _lowess_curve(qx, qy, config.correction, budget)
        else:
            # Eligibility is also meaningful in diagnosis-only mode, without fitting.
            if len(qcs) < config.correction.min_qc_points: reason = "insufficient_pooled_qc_injections"
            elif len(observed) < config.correction.min_qc_points: reason = "insufficient_detected_positive_qc"
            elif detection_qc < config.correction.min_qc_detection_fraction: reason = "qc_detection_below_policy"
            elif float(np.max(np.diff(qx)) / np.ptp(qx)) > config.correction.max_qc_gap_fraction: reason = "qc_order_gap_exceeds_policy"
            elif math.floor(config.correction.frac * (len(qx) - 1)) < 3: reason = "insufficient_lowess_window"
            else: reason = "eligible_design_not_fitted"
        cv_after = drift_after = None; qc_min = float(qx[0]) if len(qx) else None; qc_max = float(qx[-1]) if len(qx) else None
        if reason == "eligible":
            target = float(np.median(qy))
            support = (orders >= qx[0]) & (orders <= qx[-1])
            curve = np.full(len(orders), np.nan)
            curve[support] = np.interp(orders[support], qx, fitted)
            valid = support & (row > threshold) & np.isfinite(row) & np.array([role != "blank" for role in roles])
            factor = target / curve[valid]
            transformed = row[valid] * factor
            if not np.all(np.isfinite(factor)) or np.any(factor <= 0) or not np.all(np.isfinite(transformed)) or np.any(transformed <= 0):
                reason = "nonfinite_or_nonpositive_corrected_area"
            else:
                eligible_count += 1
                statuses[i, :] = "outside_qc_order_range"
                statuses[i, np.array(roles) == "blank"] = "blank_not_corrected"
                statuses[i, ~np.isfinite(row) | (row <= threshold)] = "no_extracted_or_below_threshold"
                statuses[i, valid] = "corrected"
                factors[i, valid] = factor; corrected[i, valid] = transformed
                cv_after = _cv(corrected[i, observed]); drift_after = _drift(qx, corrected[i, observed])
        reasons[reason] = reasons.get(reason, 0) + 1
        records.append({"feature_id": table.iloc[i]["id_number"], "mz": float(table.iloc[i]["mz"]), "rt_seconds": float(table.iloc[i]["rtime"]),
            "blank_reference_role": config.blank.reference_role, "blank_median_area": blank, "reference_median_area": reference,
            "blank_to_reference_ratio": ratio, "reference_detection_fraction": detection, "blank_policy_reason": blank_reason,
            "retained": retain, "qc_count_included": len(qcs), "qc_detected_count": len(observed), "qc_detection_fraction": detection_qc,
            "qc_order_min": qc_min, "qc_order_max": qc_max, "qc_cv_before_percent": cv_before, "qc_cv_after_percent": cv_after,
            "qc_relative_drift_before_percent": drift_before, "qc_relative_drift_after_percent": drift_after,
            "interior_loocv_relative_rmse": score, "correction_reason": reason})
    if blank_mode == "filter" and not any(kept):
        raise ValueError("Blank filtering retained no features; an empty table is not a successful scientific result.")
    if enabled and eligible_count == 0:
        raise LCMSCorrectionUnavailable(reasons)
    return pd.DataFrame(records), np.asarray(kept, bool), corrected, factors, statuses, reasons


def _plot(root: Path, diagnostics, table, spec: LCMSManifest, corrected, config: LCMSQCConfiguration):
    from liquidbiopsy_agent.visualization.figure_export import save_figure
    from liquidbiopsy_agent.visualization.figure_style import PRIMARY, SECONDARY, plot_context, style_axes, wrap_label
    with plot_context():
        import numpy as np
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        figure = Figure(figsize=(12, 8.5), layout="constrained"); FigureCanvasAgg(figure)
        axes = figure.subplots(2, 2)
        matched = diagnostics.correction_reason.eq("eligible") if corrected is not None else np.ones(len(diagnostics), bool)
        before = diagnostics.loc[matched, "qc_cv_before_percent"].dropna().to_numpy(float)
        after = diagnostics.qc_cv_after_percent.dropna().to_numpy(float)
        for data, label, color, linestyle in ((before, "Before: matched eligible features" if corrected is not None else "Before: detected QC", PRIMARY, "-"), (after, "After: same fitted-QC features", SECONDARY, "--")):
            if len(data):
                ordered = np.sort(data); axes[0, 0].plot(ordered, np.arange(1, len(ordered) + 1) / len(ordered), label=label, color=color, linestyle=linestyle)
        axes[0, 0].set(xlabel="QC CV (%)", ylabel="Feature cumulative fraction", title="Descriptive QC repeatability")
        if len(before) or len(after): axes[0, 0].legend(fontsize=11)
        else: axes[0, 0].text(.5, .5, "Insufficient detected QC for CV", ha="center", transform=axes[0, 0].transAxes)
        valid = diagnostics.qc_relative_drift_after_percent.notna()
        if valid.any():
            axes[0, 1].scatter(diagnostics.loc[valid, "qc_relative_drift_before_percent"], diagnostics.loc[valid, "qc_relative_drift_after_percent"], s=12, alpha=.55, color=PRIMARY, linewidths=0)
            axes[0, 1].axhline(0, color="grey", linewidth=.6)
            after_drift = diagnostics.loc[valid, "qc_relative_drift_after_percent"].to_numpy(float)
            padding = max(1.0, float(np.ptp(after_drift)) * .05)
            axes[0, 1].set_ylim(float(min(0, after_drift.min())) - padding, float(max(0, after_drift.max())) + padding)
            axes[0, 1].set(xlabel="Before relative drift (%)", ylabel="After relative drift (%)", title="Fitted-QC drift, not external validation")
        else:
            drift = diagnostics.qc_relative_drift_before_percent.dropna()
            if len(drift): axes[0, 1].hist(drift, bins=min(30, max(1, len(drift))), color=PRIMARY)
            axes[0, 1].set(xlabel="Before relative drift (%)", ylabel="Feature count", title="Correction not applied")
        candidates = diagnostics.index[diagnostics.correction_reason == "eligible"]
        scores = diagnostics.qc_cv_before_percent.to_numpy(dtype=float, na_value=np.nan)
        selected = int(candidates[0]) if len(candidates) else int(np.argmax(np.nan_to_num(scores, nan=-1)))
        qc = [i for i, r in enumerate(spec.runs) if r.role == "pooled_qc" and r.sample_id not in config.correction.excluded_qc_sample_ids]
        order = np.array([spec.runs[i].injection_order for i in qc]); rank = np.argsort(order)
        raw = table[[r.sample_id for r in spec.runs]].to_numpy(float)
        if qc:
            y = raw[selected, qc].astype(float); y[y <= config.blank.detection_area_threshold] = np.nan
            axes[1, 0].plot(order[rank], y[rank], "o-", color=PRIMARY, label="Raw detected QC", markersize=4)
            if corrected is not None and len(candidates): axes[1, 0].plot(order[rank], corrected[selected, qc][rank], "s--", color=SECONDARY, label="Corrected QC", markersize=4)
            axes[1, 0].legend(fontsize=11)
        else: axes[1, 0].text(.5, .5, "No pooled QC injections", ha="center", transform=axes[1, 0].transAxes)
        axes[1, 0].set(xlabel="Declared injection order", ylabel="Peak area (instrument units)", title=f"Illustrative MS1 feature {str(table.iloc[selected].id_number)[:45]}")
        counts = diagnostics.correction_reason.value_counts()
        labels = [wrap_label(str(k).replace("_", " "), width=25) for k in counts.index]
        axes[1, 1].barh(labels, counts.values, color=SECONDARY)
        axes[1, 1].tick_params(axis="y", labelsize=9.5)
        axes[1, 1].set(xlabel="Feature count", title="Correction eligibility / explicit reasons")
        for axis in axes.flat:
            axis.tick_params(labelsize=11)
            style_axes(axis, grid="x" if axis is axes[1, 1] else "y")
        figure.suptitle("Independent LC-MS postprocessing: one method, batch, polarity and QC pool", fontsize=16)
        save_figure(figure, root / "qc_before_after.png", dpi=160)
        figure.clear()


def _write_json(path: Path, body):
    path.write_text(json.dumps(body, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _runtime_identity():
    from importlib.metadata import distribution
    dist = distribution("statsmodels")
    files = [f for f in (dist.files or []) if str(f) == "statsmodels/nonparametric/smoothers_lowess.py"
        or (str(f).startswith("statsmodels/nonparametric/_smoothers_lowess.") and str(f).endswith((".so", ".pyd")))]
    if len(files) != 2:
        raise ImportError("The installed Statsmodels LOWESS Python/native implementation must be identifiable.")
    return {"packages": {p: version(p) for p in ("numpy", "pandas", "statsmodels", "matplotlib")},
        "statsmodels_lowess_file_sha256": {Path(str(f)).name: _hash(Path(dist.locate_file(f))) for f in files},
        "statsmodels_license": "BSD-3-Clause", "algorithm_module_sha256": _hash(Path(__file__))}


def run_lcms_qc_postprocessing(binding: LCMSCompletedExtraction, output_directory: str | Path,
        configuration: LCMSQCConfiguration, *, cancel_event=None, progress_callback=None) -> dict[str, Any]:
    """Execute an explicit policy on immutable observed D4 output, in a new dir.

    The capability and destination are supplied by the owning controller. This
    API neither reads arbitrary source paths from policy JSON nor writes into
    the extraction directory. Missing/no-extracted cells are never imputed.
    """
    if not isinstance(binding, LCMSCompletedExtraction) or not isinstance(configuration, LCMSQCConfiguration):
        raise TypeError("A controller-observed LCMSCompletedExtraction and typed LCMSQCConfiguration are required.")
    started = time.monotonic(); budget = _Budget(configuration.limits.timeout_seconds, cancel_event); budget.check()
    root, workspace, output = map(_safe_path, (binding.directory, binding.workspace, output_directory))
    if (not output.is_relative_to(workspace) or output == workspace or output.is_relative_to(root) or root.is_relative_to(output)
            or output.exists() or output.is_symlink() or not output.parent.is_dir()):
        raise ValueError("QC output must be a new distinct directory under the owned workspace, outside the extraction.")
    spec, table, hashes, digest, metadata_count = _inspect(root, workspace, configuration.limits, budget)
    if tuple(sorted(hashes.items())) != binding.artifact_sha256 or digest != binding.binding_sha256 or spec.model_dump_json() != binding.manifest_json:
        raise ValueError("The completed D4 input changed after controller binding.")
    if progress_callback: progress_callback({"stage": "lcms_qc_validation", "message": "Validated actual completed extraction, immutable areas and explicit run roles/order/pool."})
    diagnostics, kept, corrected, factors, statuses, reasons = _process_features(table, spec, configuration, budget, progress_callback)
    staging = output.parent / (".lcms-qc-staging-" + uuid4().hex)
    staging.mkdir(mode=0o700)
    try:
        _write_json(staging / "configuration.json", configuration.model_dump())
        _write_json(staging / "source_binding.json", {"source_directory": root.relative_to(workspace).as_posix(), "artifact_sha256": hashes,
            "binding_sha256": digest, "input_manifest_sha256": _json(root / "provenance.json")["input_manifest_sha256"],
            "runs": [r.model_dump() for r in spec.runs], "observation": "Controller-owned completed D4 bytes, not an external authenticity or clinical validation attestation."})
        diagnostics.to_csv(staging / "feature_diagnostics.tsv", sep="\t", index=False)
        import pandas as pd
        pd.DataFrame([{**r.model_dump(exclude={"path"}), "display_label": f"Run {i + 1}",
            "qc_excluded_from_fit": r.sample_id in configuration.correction.excluded_qc_sample_ids} for i, r in enumerate(spec.runs)]).to_csv(staging / "run_metadata.csv", index=False)
        artifacts = set(REQUIRED_ARTIFACTS)
        if configuration.blank.mode == "filter":
            table.loc[kept].to_csv(staging / "filtered_feature_table.tsv", sep="\t", index=False)
            artifacts.add("filtered_feature_table.tsv")
        if corrected is not None:
            # Only eligible rows; noncorrectable cells are NA, never raw area
            # presented as corrected area. The source and raw filtered table
            # retain original asari zero/no-extracted values separately.
            eligible = diagnostics.correction_reason.eq("eligible").to_numpy()
            head = table.loc[eligible, ["id_number", "mz", "rtime"]].reset_index(drop=True)
            samples = [r.sample_id for r in spec.runs]
            for name, matrix in (("corrected_feature_table.tsv", corrected), ("correction_factors.tsv", factors), ("correction_cell_status.tsv", statuses)):
                pd.concat([head, pd.DataFrame(matrix[eligible], columns=samples)], axis=1).to_csv(staging / name, sep="\t", index=False)
                artifacts.add(name)
        budget.check(); _plot(staging, diagnostics, table, spec, corrected, configuration); budget.check()
        biological = sum(r.role == "biological" for r in spec.runs)
        limitations = ["Features are unidentified MS1 m/z/RT signals, not chemical identities, concentrations or clinical scores.",
            "This independent fixed-span LOWESS/linear-interpolation variant is not asari and is not exact original Dunn QC-RLSC conformity.",
            "No outcome labels, diagnosis, patient/draw identifiers or biological groups enter fitting or threshold selection.",
            "Original zero denotes no extracted signal; raw tables preserve zero, corrected missing/below-threshold/out-of-range cells are NA and never imputed.",
            "Reported corrected-QC CV and drift reuse fitted QCs and do not establish independent performance; held-out diagnostics exclude endpoints.",
            "Fixed declared policy thresholds require assay-specific validation; no cross-batch normalization or feature alignment is performed.",
            "Actual input/table byte, row/run, wall-time and output-byte limits are enforced;512MiB is not an OS-enforced total-process RSS cap."]
        if not biological: limitations.append("No biological injections: blank/reference diagnostics describe the declared QC pool only, not a study cohort or biological filtering validation.")
        if not sum(r.role == "blank" for r in spec.runs): limitations.append("No blanks: background ratios are unavailable; missing blank values are not zero.")
        if corrected is None: limitations.append("Diagnostic-only correction policy: no corrected table was produced and no drift correction was applied.")
        summary = {"engine": METHOD_ID, "version": 1, "algorithm_version": ALGORITHM_VERSION, "implementation_kind": "independent_algorithm",
            "source_engine": "lcms_feature_extraction", "source_asari_version": ASARI_VERSION, "source_binding_sha256": digest,
            "sample_count": len(spec.runs), "feature_count": len(table), "retained_feature_count": int(kept.sum()),
            "blank_filter_applied": configuration.blank.mode == "filter", "drift_correction_applied": corrected is not None,
            "corrected_feature_count": int(diagnostics.correction_reason.eq("eligible").sum()), "correction_reasons": reasons,
            "role_counts": {role: sum(r.role == role for r in spec.runs) for role in ("biological", "pooled_qc", "blank")},
            "qc_pool_id": next((r.qc_pool_id for r in spec.runs if r.role == "pooled_qc"), None),
            "annotation_confidence": "unidentified MS1 feature", "synthetic": spec.synthetic, "validation_level": "V1",
            "scientific_scope": "Research technical preprocessing; no independent correction/cohort/clinical validation", "limitations": limitations}
        _write_json(staging / "summary.json", summary)
        provenance = {"engine": METHOD_ID, "algorithm_version": ALGORITHM_VERSION, "implementation_kind": "independent_algorithm",
            "source_binding_sha256": digest, "source_artifact_sha256_before": hashes, "source_artifact_sha256_after": hashes,
            "source_manifest": spec.model_dump(), "parameters": configuration.model_dump(), "python": sys.version,
            **_runtime_identity(),
            "formulas": {"blank_ratio": "median(blank raw areas including zero) / median(declared-reference raw areas including zero); undefined if reference <=0 or role absent",
                "detected": "raw area > explicitly declared detection_area_threshold; zeros are no-extracted signal, not biological absence",
                "qc_cv": "100 * sample_std(ddof=1) / mean, detected positive included QC only, undefined with <2 observed QC or mean<=0",
                "drift": "100 * OLS_slope(order,positive_QC_area) * QC_order_span / mean(positive_QC_area), descriptive only",
                "correction": "area_corrected(j)=area_raw(j)*median(positive_QC_area)/linear_interp(order_j,LOWESS(QC_order,QC_area)); only inside included detected-QC order range",
                "validation": "fixed-span LOWESS leave-one-interior-QC-out, linear interpolation within remaining QC support; relative RMSE sqrt(mean(((prediction-observed)/observed)^2)); endpoints not extrapolated"},
            "method_references": ["https://doi.org/10.1038/nprot.2011.335", "https://www.statsmodels.org/stable/generated/statsmodels.nonparametric.smoothers_lowess.lowess.html"],
            "protocol_deviations": ["Fixed predeclared local-linear span; no source-protocol degree/span search.", "Linear interior-only interpolation instead of cubic spline/extrapolation.", "Explicit QC exclusions; no automatic first-eight-QC removal.", "Median-area rescaling preserves instrument area scale; no inter-block integration."],
            "ignored_verified_appledouble_metadata_count": metadata_count,
            "resource_use": {"wall_seconds_before_publish": time.monotonic() - started, "max_runs": configuration.limits.max_runs,
                "max_features": configuration.limits.max_features, "max_input_output_bytes_each": configuration.limits.max_bytes,
                "rss_cap_enforced": False, "wall_limit": "Cooperative checks around bounded≤32point native LOWESS calls and exports."}}
        _write_json(staging / "provenance.json", provenance)
        lines = ["# Independent LC-MS QC postprocessing", "", "Research technical analysis; unidentified MS1 features.", "",
            f"Observed {len(table)} features across {len(spec.runs)} declared injections. Blank filtering: {summary['blank_filter_applied']}; drift correction: {summary['drift_correction_applied']}.", "",
            f"Retained {summary['retained_feature_count']} raw-table features; corrected {summary['corrected_feature_count']} eligible features.", "",
            "## Explicit policy", "", f"Blank reference role: `{configuration.blank.reference_role}`; median blank/reference ratio ≤{configuration.blank.max_blank_to_reference_ratio:g}, area detection >{configuration.blank.detection_area_threshold:g}, reference detection fraction ≥{configuration.blank.min_reference_detection_fraction:g}.", "",
            f"Correction mode: `{configuration.correction.mode}`; at least {configuration.correction.min_qc_points} detected same-pool QC, fixed frac={configuration.correction.frac:g}, robustness iterations={configuration.correction.robust_iterations}, maximum QC-gap/span={configuration.correction.max_qc_gap_fraction:g}, maximum interior held-out relative RMSE={configuration.correction.max_loocv_relative_rmse:g}.", "",
            "## QC evidence", "", "![Descriptive before/after QC and explicit eligibility](qc_before_after.png)", "",
            "When correction is enabled, CV curves compare the same eligible feature subset. The illustrative trace selects the first eligible corrected feature; in diagnostic-only output it selects the largest observed QC CV, not a typical feature. Reported drift is descriptive OLS end-to-end change divided by the mean.", "",
            "Diagnostic-only output has no corrected table. Corrected output includes per-cell status and factors; missing/zero/below-threshold, blank and unsupported-order cells remain NA. Full injection identities and plot aliases remain in run_metadata.csv.", "",
            "## Limits", "", *[f"- {s}" for s in limitations], "",
            "## Method sources", "", "Independent QC-only LOWESS variant informed by [Dunn et al.,2011](https://doi.org/10.1038/nprot.2011.335) and the [Statsmodels LOWESS API](https://www.statsmodels.org/stable/generated/statsmodels.nonparametric.smoothers_lowess.lowess.html). The source protocol uses additional tuning/interpolation choices that this implementation explicitly does not reproduce.", ""]
        (staging / "report.md").write_text("\n".join(lines), encoding="utf-8")
        budget.check()
        current_files, _ = _native_files(root, configuration.limits.max_bytes, budget)
        after = {name: _hash(path, budget) for name, path in sorted(current_files.items())}
        if after != hashes:
            raise ValueError("Original completed D4 artifacts changed during QC postprocessing; publication stopped.")
        if sum(p.stat().st_size for p in staging.iterdir() if not p.name.startswith("._")) > configuration.limits.max_bytes:
            raise ValueError("QC outputs exceed the512MiB bounded artifact budget.")
        artifact_hashes = {name: _hash(staging / name, budget) for name in sorted(artifacts)}
        _write_json(staging / ".complete.json", {"engine": METHOD_ID, "version": 1, "algorithm_version": ALGORITHM_VERSION,
            "source_binding_sha256": digest, "configuration_sha256": _hash(staging / "configuration.json", budget), "artifact_sha256": artifact_hashes})
        if progress_callback: progress_callback({"stage": "lcms_qc_publish", "message": "Publishing a new, separate hash-bound technical QC result; original D4 artifacts stay unchanged."})
        budget.check()
        # Final source recheck follows the callback, which may set cancellation
        # or expose an external mutation. Never cache a stale binding.
        final_files, _ = _native_files(root, configuration.limits.max_bytes, budget)
        if {name: _hash(path, budget) for name, path in sorted(final_files.items())} != hashes:
            raise ValueError("D4 source changed before exclusive publication.")
        publish_new_directory(staging, output, budget.check)
        return {"output_dir": str(output), "report_path": str(output / "report.md"), "summary": summary,
            "files": sorted(artifacts), "generated_files": [str(output / name) for name in sorted(artifacts)],
            "findings": [f"Diagnosed {len(table)} MS1 features in {len(spec.runs)} declared injections.",
                f"Blank filtering applied: {summary['blank_filter_applied']}; drift correction applied: {summary['drift_correction_applied']}."],
            "limitations": limitations, "source_binding_sha256": binding.binding_sha256}
    finally:
        if staging.exists(): remove_generated_tree(staging)


def verify_lcms_qc_outputs(output_directory: str | Path, *, binding: LCMSCompletedExtraction,
        configuration: LCMSQCConfiguration) -> bool:
    """Strict cache boundary: current source/policy + exact artifacts/hashes."""
    try:
        root = _safe_path(output_directory)
        if not root.is_relative_to(_safe_path(binding.workspace)) or root.is_relative_to(_safe_path(binding.directory)):
            return False
        budget = _Budget(configuration.limits.timeout_seconds)
        observed = inspect_lcms_completed_output(binding.directory, workspace=binding.workspace, limits=configuration.limits)
        if observed != binding: return False
        completion = _json(root / ".complete.json", 64_000)
        required = set(REQUIRED_ARTIFACTS)
        if configuration.blank.mode == "filter": required.add("filtered_feature_table.tsv")
        if configuration.correction.mode != "none": required.update({"corrected_feature_table.tsv", "correction_factors.tsv", "correction_cell_status.tsv"})
        actual = set()
        for path in root.iterdir():
            if path.name.startswith("._") and path.is_file() and not path.is_symlink():
                primary = root / path.name[2:]
                with path.open("rb") as stream:
                    if primary.is_file() and not primary.is_symlink() and stream.read(4) == b"\x00\x05\x16\x07": continue
            if not _regular(path): return False
            actual.add(path.name)
        shared = root / "method_completion.json"
        if actual not in (required | {".complete.json"}, required | {".complete.json", "method_completion.json"}): return False
        hashes = {name: _hash(root / name, budget) for name in sorted(required)}
        recorded = _json(root / "provenance.json")
        if any(recorded.get(k) != v for k, v in _runtime_identity().items()): return False
        if shared.exists():
            sidecar = _json(shared, 64_000)
            if set(sidecar) != {"task_key", "files", "input_contract"}: return False
            _receipt_records(sidecar, {name: root / name for name in required}, hashes, "method_lcms_qc_")
            manifest = _bound_manifest(sidecar["input_contract"], _safe_path(binding.workspace), budget)
            payload = _json(manifest, 64_000)
            completed = Path(payload.get("completed_output", "/"))
            if (payload.get("method_id") != METHOD_ID or payload.get("source_binding_sha256") != binding.binding_sha256
                    or LCMSQCConfiguration.model_validate(payload.get("configuration")).model_dump() != configuration.model_dump()
                    or completed.is_absolute() or ".." in completed.parts
                    or _safe_path(binding.workspace / completed) != _safe_path(binding.directory)):
                return False
        return (completion.get("engine") == METHOD_ID and completion.get("version") == 1 and completion.get("algorithm_version") == ALGORITHM_VERSION
            and completion.get("source_binding_sha256") == binding.binding_sha256 and completion.get("artifact_sha256") == hashes
            and completion.get("configuration_sha256") == hashes["configuration.json"]
            and _json(root / "configuration.json", 64_000) == configuration.model_dump())
    except (OSError, ValueError, TypeError, KeyError, AttributeError, TimeoutError):
        return False
