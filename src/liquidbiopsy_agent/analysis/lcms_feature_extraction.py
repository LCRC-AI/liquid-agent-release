"""Strict, cancellable MS1 LC-MS adapter for the original asari 1.18.5 API.

This module does not convert vendor RAW, identify metabolites, correct drift,
or infer sample roles. Optional scientific dependencies are loaded only by a
controlled same-version Python worker. A manifest is an input contract, not
execution authorization.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
from typing import Any, Literal
from uuid import uuid4
import xml.etree.ElementTree as ET

from pydantic import BaseModel, ConfigDict, Field, model_validator

ASARI_VERSION = "1.18.5"
SCHEMA_VERSION = 1
_NS = "{http://psi.hupo.org/ms/mzml}"
_SOURCE = "https://github.com/shuzhao-li/asari"
_ASARI_FEATURE_COLUMNS = ("id_number", "mz", "rtime", "rtime_left_base", "rtime_right_base",
                          "parent_masstrack_id", "peak_area", "cSelectivity",
                          "goodness_fitting", "snr", "detection_counts")


class LCMSParameters(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    mz_tolerance_ppm: float = Field(default=5.0, gt=0, le=50)
    correction_tolerance_ppm: float = Field(default=1.0, gt=0, le=50)
    min_timepoints: int = Field(default=6, ge=3, le=100)
    min_intensity_threshold: float = Field(default=1000.0, ge=0)
    min_peak_height: float = Field(default=100000.0, gt=0)
    min_prominence_threshold: float | None = Field(default=None, gt=0)
    signal_noise_ratio: float = Field(default=2.0, gt=0)
    min_peak_ratio: float = Field(default=0.001, ge=0, le=1)
    wlen: int = Field(default=25, ge=3, le=1001)
    gaussian_shape: float = Field(default=0.5, ge=0, le=1)
    peak_area: Literal["sum", "auc", "gauss"] = "sum"
    rt_align_on: bool = True
    cal_min_peak_height: float = Field(default=100000.0, gt=0)
    peak_number_rt_calibration: int = Field(default=20, ge=3, le=500)
    max_retention_shift: float | None = Field(default=None, gt=0, description="Maximum landmark shift in scan indices, not seconds")
    num_lowess_iterations: int = Field(default=3, ge=1, le=20)
    reference_sample_id: str | None = None
    multicores: int = Field(default=1, ge=1, le=4)

    @model_validator(mode="after")
    def finite_values(self) -> "LCMSParameters":
        if any(isinstance(v, float) and not math.isfinite(v) for v in self.model_dump().values()):
            raise ValueError("LC-MS parameters must be finite.")
        return self


class LCMSLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    max_total_bytes: int = Field(default=2_000_000_000, ge=1, le=20_000_000_000)
    max_scans_total: int = Field(default=200_000, ge=1, le=2_000_000)
    max_points_per_scan: int = Field(default=250_000, ge=1, le=1_000_000)
    max_ms1_points_total: int = Field(default=20_000_000, ge=1, le=200_000_000)
    max_spectral_points_total: int = Field(default=20_000_000, ge=1, le=200_000_000)
    max_mass_tracks_per_run: int = Field(default=50_000, ge=1, le=200_000)
    timeout_seconds: int = Field(default=3600, ge=1, le=43_200)


class LCMSRun(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    sample_id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
    path: str = Field(min_length=1, max_length=1024)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    role: Literal["biological", "pooled_qc", "blank"]
    qc_pool_id: str | None = Field(default=None, min_length=1, max_length=120)
    polarity: Literal["positive", "negative"]
    chromatography_method: str = Field(min_length=1, max_length=160)
    batch: str = Field(min_length=1, max_length=80)
    injection_order: int = Field(ge=1)
    patient_id: str | None = Field(default=None, max_length=120)
    draw_id: str | None = Field(default=None, max_length=120)
    aliquot_id: str | None = Field(default=None, max_length=120)
    technical_replicate: str | None = Field(default=None, max_length=120)


class LCMSManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal[1]
    method_id: Literal["lcms_feature_extraction"] = "lcms_feature_extraction"
    assay: Literal["plasma-metabolomics"]
    representation: Literal["centroid_mzml"]
    specimen_type: Literal["plasma", "serum"]
    molecular_material: Literal["small_molecules"]
    assay_protocol: str = Field(min_length=1, max_length=200)
    value_scale: Literal["raw_detector_intensity"]
    units: Literal["instrument_intensity"]
    synthetic: bool = False
    runs: list[LCMSRun] = Field(min_length=1, max_length=32)
    parameters: LCMSParameters = Field(default_factory=LCMSParameters)
    limits: LCMSLimits = Field(default_factory=LCMSLimits)

    @model_validator(mode="after")
    def compatible_runs(self) -> "LCMSManifest":
        pooled = [r for r in self.runs if r.role == "pooled_qc"]
        if any(r.qc_pool_id is None for r in pooled):
            raise ValueError("Each pooled QC injection needs an explicit qc_pool_id; pool identity must not be inferred from filenames.")
        if len({r.qc_pool_id for r in pooled}) > 1:
            raise ValueError("Different QC pools must be processed separately; their areas cannot be averaged as technical repeats.")
        if any(r.qc_pool_id is not None for r in self.runs if r.role != "pooled_qc"):
            raise ValueError("qc_pool_id applies only to pooled QC injections.")
        for key in ("sample_id", "path", "injection_order"):
            values = [getattr(run, key) for run in self.runs]
            if len(values) != len(set(values)):
                raise ValueError(f"LC-MS runs need unique {key} values.")
        for key in ("polarity", "chromatography_method", "batch"):
            if len({getattr(run, key) for run in self.runs}) != 1:
                raise ValueError(f"Mixed {key} runs must be processed separately; automatic merging is unsupported.")
        reference = self.parameters.reference_sample_id
        if reference is not None and reference not in {run.sample_id for run in self.runs}:
            raise ValueError("reference_sample_id must identify a declared run.")
        return self


def _sha256(path: Path, check: Any = None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            if check:
                check()
            digest.update(chunk)
    return digest.hexdigest()


def read_manifest(path: str | Path) -> tuple[LCMSManifest, dict[str, Path]]:
    """Validate explicit roles, identity, format and non-merging boundaries."""
    path = Path(path).resolve()
    if not path.is_file() or path.stat().st_size > 128_000:
        raise ValueError("LC-MS manifest must be an existing JSON file of at most 128 KB.")
    spec = LCMSManifest.model_validate_json(path.read_text(encoding="utf-8"))
    inputs: dict[str, Path] = {}
    total = 0
    for run in spec.runs:
        relative = Path(run.path)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("mzML input paths must be relative without '..'.")
        source = (path.parent / relative).resolve()
        if not source.is_relative_to(path.parent) or not source.is_file() or not os.access(source, os.R_OK):
            raise ValueError("mzML input must be a readable file inside the manifest source folder.")
        if source.suffix.lower() != ".mzml":
            raise ValueError("Only centroid mzML is supported; vendor RAW conversion is not performed.")
        total += source.stat().st_size
        if source.stat().st_size == 0 or total > spec.limits.max_total_bytes:
            raise ValueError("mzML inputs are empty or exceed max_total_bytes.")
        inputs[run.sample_id] = source
    if len(set(inputs.values())) != len(inputs):
        raise ValueError("Multiple runs must not alias the same source file.")
    return spec, inputs


def _cv(element: ET.Element, groups: dict[str, dict[str, str]]) -> dict[str, str]:
    result = {child.attrib["accession"]: child.attrib.get("value", "")
              for child in element.iter(_NS + "cvParam")}
    for ref in element.iter(_NS + "referenceableParamGroupRef"):
        key = ref.attrib.get("ref")
        if key not in groups:
            raise ValueError("Unknown mzML referenceable parameter group.")
        result.update(groups[key])
    return result


def _inspect_xml(path: Path, run: LCMSRun, spec: LCMSManifest, check: Any,
                 totals: dict[str, int]) -> dict[str, Any]:
    """Streaming CV check before optional packages decode scientific arrays."""
    with path.open("rb") as stream:
        tail = b""
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            check()
            scan = (tail + chunk).upper()
            if b"<!DOCTYPE" in scan or b"<!ENTITY" in scan:
                raise ValueError("mzML DTD/entity declarations are unsupported.")
            tail = scan[-12:]
    groups: dict[str, dict[str, str]] = {}
    previous_rt = -math.inf
    ms1 = scans = points = 0
    ids: set[str] = set()
    polarity_cv = "MS:1000130" if run.polarity == "positive" else "MS:1000129"
    other_cv = "MS:1000129" if run.polarity == "positive" else "MS:1000130"
    try:
        for event, element in ET.iterparse(path, events=("start", "end")):
            if event == "start":
                if element.tag == _NS + "spectrum":
                    size = int(element.attrib.get("defaultArrayLength", "-1"))
                    if not 0 <= size <= spec.limits.max_points_per_scan:
                        raise ValueError("mzML array length exceeds the bounded scan contract.")
                continue
            if element.tag == _NS + "referenceableParamGroup":
                groups[element.attrib["id"]] = _cv(element, groups)
            elif element.tag == _NS + "spectrum":
                check()
                scans += 1
                totals["scans"] += 1
                totals["all_points"] = totals.get("all_points", 0) + int(element.attrib["defaultArrayLength"])
                if totals["all_points"] > spec.limits.max_spectral_points_total:
                    raise ValueError("mzML spectral points exceed max_spectral_points_total.")
                if totals["scans"] > spec.limits.max_scans_total:
                    raise ValueError("mzML scan count exceeds max_scans_total.")
                identity = element.attrib.get("id")
                if not identity or identity in ids:
                    raise ValueError("mzML spectra need unique nonempty scan IDs.")
                ids.add(identity)
                cv = _cv(element, groups)
                if cv.get("MS:1000511") == "1":
                    ms1 += 1
                    if "MS:1000127" not in cv or "MS:1000128" in cv:
                        raise ValueError("Every MS1 spectrum must explicitly be centroid, not profile.")
                    if polarity_cv not in cv or other_cv in cv:
                        raise ValueError("MS1 scan polarity differs from its declared run polarity.")
                    rt_nodes = [c for c in element.iter(_NS + "cvParam") if c.attrib.get("accession") == "MS:1000016"]
                    if len(rt_nodes) != 1:
                        raise ValueError("Every MS1 scan needs one explicit retention time.")
                    rt_node = rt_nodes[0]
                    unit = rt_node.attrib.get("unitAccession")
                    if unit not in {"UO:0000010", "UO:0000031"}:
                        raise ValueError("Retention time units must explicitly be seconds or minutes.")
                    rt = float(rt_node.attrib["value"]) * (60 if unit == "UO:0000031" else 1)
                    if not math.isfinite(rt) or rt < 0 or rt <= previous_rt:
                        raise ValueError("MS1 retention times must be finite, nonnegative and strictly increasing.")
                    previous_rt = rt
                    points += int(element.attrib["defaultArrayLength"])
                    totals["points"] += int(element.attrib["defaultArrayLength"])
                    if totals["points"] > spec.limits.max_ms1_points_total:
                        raise ValueError("mzML points exceed max_ms1_points_total.")
                element.clear()
    except (ET.ParseError, KeyError, TypeError) as exc:
        raise ValueError(f"Invalid mzML structure: {exc}") from exc
    if ms1 < spec.parameters.min_timepoints:
        raise ValueError("Too few MS1 scans for the declared minimum timepoints.")
    return {"sample_id": run.sample_id, "scans": scans, "ms1_scans": ms1,
            "ms1_points": points, "last_rt_seconds": previous_rt}


def _kill_worker(process: subprocess.Popen[Any]) -> None:
    # A crashed leader can leave scientific pool children behind. POSIX process
    # groups belong only to this new-session worker, so terminate its group too.
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    if process.poll() is None:
        if os.name != "posix":
            process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            if os.name == "posix":
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
            process.wait(timeout=3)


def run_lcms_feature_extraction(manifest_path: str | Path, output_dir: str | Path, *,
                                runtime_python: str | Path | None = None,
                                cancel_event: Any = None, progress_callback: Any = None) -> dict[str, Any]:
    """Run a bounded original-asari LC workflow and publish only verified results.

    ``runtime_python`` is an explicit trusted runtime selection, never a manifest
    field or a generated agent command. Default is the current interpreter.
    """
    def check() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("LC-MS analysis cancelled; no completed output was published.")

    def progress(stage: str, message: str) -> None:
        check()
        if progress_callback:
            progress_callback({"stage": stage, "message": message})

    progress("lcms_validation", "Checking the explicit LC-MS manifest and original input hashes")
    manifest_path = Path(manifest_path).resolve()
    spec, inputs = read_manifest(manifest_path)
    manifest_hash = _sha256(manifest_path, check)
    for run in spec.runs:
        if _sha256(inputs[run.sample_id], check) != run.sha256:
            raise ValueError(f"Input SHA256 mismatch for {run.sample_id}; inspect the original source.")
    totals = {"scans": 0, "points": 0}
    inspections = [_inspect_xml(inputs[run.sample_id], run, spec, check, totals) for run in spec.runs]
    out = Path(output_dir).absolute()
    if out.exists() or out.is_symlink():
        raise ValueError("Output directory already exists; use a new run directory to preserve report history.")
    if out.resolve().is_relative_to(manifest_path.parent):
        # Generated output must not change the source inventory or its identity.
        raise ValueError("Use an output directory outside the original input source folder.")
    out.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(out.parent).free < max(20_000_000, sum(p.stat().st_size for p in inputs.values()) * 2):
        raise ValueError("Insufficient free space for bounded LC-MS intermediates and outputs.")
    staging = out.parent / f".partial-{uuid4().hex}"
    staging.mkdir()
    process = None
    try:
        links = staging / "input-links"
        links.mkdir()
        for run in spec.runs:
            (links / (run.sample_id + ".mzML")).symlink_to(inputs[run.sample_id])
        config = {"manifest": spec.model_dump(), "python_version": list(sys.version_info[:2]),
                  "inspections": inspections}
        config_path = staging / "worker-config.json"
        config_path.write_text(json.dumps(config), encoding="utf-8")
        python = str(Path(runtime_python or sys.executable).absolute())
        env = os.environ.copy()
        for key in list(env):
            if key.endswith("API_KEY") or key in {"PYTHONPATH", "PYTHONHOME"}:
                env.pop(key, None)
        env.update({"PYTHONDONTWRITEBYTECODE": "1", "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1",
                    "MKL_NUM_THREADS": "1", "MPLCONFIGDIR": str(staging / "mpl-cache"),
                    "TOKENIZERS_PARALLELISM": "false"})
        progress("lcms_extraction", "Running the original asari MS1 extraction and alignment API")
        start = time.monotonic()
        with (staging / "worker.log").open("w", encoding="utf-8") as log:
            process = subprocess.Popen([python, str(Path(__file__).resolve()), "--worker", str(config_path)],
                                       cwd=staging, env=env, stdout=log, stderr=subprocess.STDOUT,
                                       start_new_session=(os.name == "posix"))
            last_update = start
            while process.poll() is None:
                check()
                now = time.monotonic()
                if now - start > spec.limits.timeout_seconds:
                    raise RuntimeError("LC-MS worker exceeded timeout_seconds; no completed output was published.")
                if now - last_update >= 2:
                    progress("lcms_extraction", "Original asari worker is processing the bounded inputs")
                    last_update = now
                time.sleep(0.05)
        if process.returncode:
            tail = (staging / "worker.log").read_text(encoding="utf-8")[-4000:]
            raise RuntimeError(f"LC-MS worker failed (exit {process.returncode}); no output was published.\n{tail}")
        required = ["summary.json", "feature_table.tsv", "preferred_feature_table.tsv", "mass_grid.csv",
                    "sample_qc.csv", "feature_qc.csv", "alignment.json", "tic.csv", "eic.csv", "tic.png", "qc.png",
                    "report.md", "provenance.json"]
        if any(not (staging / name).is_file() or not (staging / name).stat().st_size for name in required):
            raise RuntimeError("LC-MS worker returned incomplete or empty scientific artifacts.")
        summary = json.loads((staging / "summary.json").read_text())
        if summary.get("feature_count", 0) < 1 or summary.get("sample_count") != len(spec.runs):
            raise RuntimeError("LC-MS worker did not produce a nonempty feature table for every run.")
        progress("lcms_publish", "Verifying unchanged inputs before publishing the scientific report")
        if _sha256(manifest_path, check) != manifest_hash or any(_sha256(inputs[r.sample_id], check) != r.sha256 for r in spec.runs):
            raise ValueError("Original LC-MS inputs changed during processing; no completed output was published.")
        provenance = json.loads((staging / "provenance.json").read_text())
        provenance["input_manifest_sha256"] = manifest_hash
        provenance["inputs"] = [{**r.model_dump(), "bytes": inputs[r.sample_id].stat().st_size} for r in spec.runs]
        provenance["controller_python"] = sys.version
        (staging / "provenance.json").write_text(json.dumps(provenance, indent=2), encoding="utf-8")
        _remove_owned_generated_tree(links)
        shutil.rmtree(staging / "mpl-cache", ignore_errors=True)
        config_path.unlink()
        check()
        (staging / ".complete.json").write_text(json.dumps({"engine": "lcms_feature_extraction", "version": 1,
                                                             "asari_version": ASARI_VERSION}), encoding="utf-8")
        # A new path is essential: never replace an earlier run/report.
        if out.exists() or out.is_symlink():
            raise ValueError("Output directory appeared during analysis; refusing to overwrite it.")
        from .publication import publish_new_directory
        publish_new_directory(staging, out, check)
    except BaseException:
        if process is not None:
            _kill_worker(process)
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return {"output_dir": str(out), "report_path": str(out / "report.md"),
            "summary": summary, "findings": summary["findings"], "limitations": summary["limitations"],
            "generated_files": [str(p) for p in sorted(out.iterdir()) if p.is_file() and not p.name.startswith(".")]}


def _prepare_asari_pickle_cleanup(parameters: dict[str, Any], native: Path) -> int:
    """Remove only generated AppleDouble metadata before original cleanup.

    On ExFAT, deleting a data file can automatically delete its ``._`` sidecar.
    The author's cached directory listing would then try to delete it twice.
    This does not deserialize pickles or touch the input source folder.
    """
    temporary = Path(parameters["tmp_pickle_dir"]).resolve()
    if not temporary.is_relative_to(native.resolve()) or temporary == native.resolve():
        raise ValueError("asari temporary pickle directory escapes the owned native output.")
    removed = 0
    for path in temporary.glob("._*"):
        if path.is_symlink() or not path.is_file():
            raise ValueError("Unexpected non-file metadata in owned asari intermediates.")
        with path.open("rb") as stream:
            if stream.read(4) != b"\x00\x05\x16\x07":
                raise ValueError("Refusing to remove a file that is not AppleDouble metadata.")
        path.unlink()
        removed += 1
    return removed


def _remove_owned_generated_tree(root: Path) -> None:
    def failure(function, path, exc):
        if not isinstance(exc[1], FileNotFoundError):
            raise exc[1]
    shutil.rmtree(root, onerror=failure)


def _plot_acquisition_qc(root: Path, qc: Any, tic_rows: list[dict[str, Any]]) -> None:
    """Use unique compact aliases without truncating source identities in tables."""
    from liquidbiopsy_agent.visualization.figure_export import save_figure
    from liquidbiopsy_agent.visualization.figure_style import PRIMARY, SECONDARY, group_styles, plot_context, style_axes
    with plot_context():
        import matplotlib.pyplot as plt

        labels = dict(zip(qc["sample_id"], qc["display_label"]))
        styles = group_styles(labels.values())
        fig, ax = plt.subplots(figsize=(10, 4.5), layout="constrained")
        for sample, label in labels.items():
            rows = [r for r in tic_rows if r["sample_id"] == sample]
            stride = max(1, len(rows) // 2000)
            style = styles[label]
            ax.plot([r["rt_seconds"] for r in rows[::stride]], [r["tic"] for r in rows[::stride]], label=label,
                    color=style["color"], linestyle=style["linestyle"])
        ax.set(xlabel="Retention time (seconds)", ylabel="TIC (instrument intensity)", title="MS1 total ion chromatograms")
        fig.legend(*ax.get_legend_handles_labels(), fontsize=11, ncols=min(8, len(labels)),
                   loc="outside lower center")
        style_axes(ax, grid="y")
        save_figure(fig, root / "tic.png", dpi=140)
        plt.close(fig)

        ordered = qc.sort_values("injection_order")
        horizontal = len(ordered) > 12
        fig, axes = plt.subplots(1, 2, figsize=(10, max(4.5, len(ordered) * 0.24) if horizontal else 4.5), layout="constrained")
        axes[0].plot(ordered["injection_order"], ordered["median_tic"], "o-", color=PRIMARY, markersize=4)
        axes[0].set(xlabel="Declared injection order", ylabel="Median MS1 TIC", title="Raw acquisition trend")
        if horizontal:
            axes[1].barh(ordered["display_label"], ordered["detected_features_area_gt_1"], color=SECONDARY)
            axes[1].invert_yaxis()
            axes[1].set(xlabel="Features with area > 1", ylabel="Injection", title="Detection by injection")
        else:
            axes[1].bar(ordered["display_label"], ordered["detected_features_area_gt_1"], color=SECONDARY)
            axes[1].set(xlabel="Injection", ylabel="Features with area > 1", title="Detection by injection")
        style_axes(axes[0], grid="y")
        style_axes(axes[1], grid="x" if horizontal else "y")
        save_figure(fig, root / "qc.png", dpi=140)
        plt.close(fig)


def _copy_asari_table_in_manifest_order(source: Path, target: Path,
                                       samples: list[str]) -> dict[str, Any]:
    """Accept only an exact sample permutation, without recomputing values.

    Original asari exports ``all_samples`` order, which can put the reference
    injection first. The owned tables follow the declared manifest order while
    the native tables stay unchanged until the usual generated-file cleanup.
    Validate the raw header before
    pandas can rename duplicate columns; move entire text fields by identity.
    """
    if not samples or len(samples) != len(set(samples)):
        raise RuntimeError("Declared LC-MS sample identities must be nonempty and unique.")
    temporary = target.with_name("." + target.name + "." + uuid4().hex + ".partial")
    try:
        with source.open(encoding="utf-8", newline="") as stream:
            reader = csv.reader(stream, delimiter="\t")
            header = next(reader, [])
            if len(header) != len(set(header)):
                raise RuntimeError("Original asari returned duplicate feature/sample column identities.")
            native_samples = header[len(_ASARI_FEATURE_COLUMNS):]
            if (header[:len(_ASARI_FEATURE_COLUMNS)] != list(_ASARI_FEATURE_COLUMNS)
                    or len(native_samples) != len(samples) or set(native_samples) != set(samples)):
                raise RuntimeError("Original asari changed the feature schema or sample identities.")
            reordered = native_samples != samples
            expected = [*_ASARI_FEATURE_COLUMNS, *samples]
            indices = [header.index(name) for name in expected]
            with temporary.open("x", encoding="utf-8", newline="") as output:
                writer = csv.writer(output, delimiter="\t", lineterminator="\n")
                if reordered:
                    writer.writerow(expected)
                for row in reader:
                    if len(row) != len(header):
                        raise RuntimeError("Original asari returned an inconsistent feature-table row width.")
                    if reordered:
                        writer.writerow([row[i] for i in indices])
        if not reordered:
            # Preserve existing ordered exports byte for byte, including their
            # numeric spelling and newline convention.
            shutil.copyfile(source, temporary)
        os.replace(temporary, target)
        return {"native_sample_order": native_samples, "declared_sample_order": samples,
                "columns_reordered": reordered, "numeric_values_recomputed": False}
    finally:
        temporary.unlink(missing_ok=True)


def _worker(config_path: Path) -> None:
    """Fixed implementation entry point; never accepts arbitrary Python code."""
    worker_started = time.monotonic()
    from copy import deepcopy
    from importlib.metadata import version
    import resource
    import numpy as np
    import pandas as pd
    import pymzml
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    from asari.default_parameters import PARAMETERS
    from asari.workflow import workflow_setup, remove_intermediate_pickles
    from asari.main import update_peak_detection_params
    from types import SimpleNamespace

    config = json.loads(config_path.read_text())
    if list(sys.version_info[:2]) != config["python_version"]:
        raise RuntimeError("The LC-MS worker must use the controller's Python major/minor version.")
    if version("asari-metabolomics") != ASARI_VERSION:
        raise RuntimeError(f"LC-MS requires pinned asari-metabolomics=={ASARI_VERSION}.")
    # No analysis stage is allowed to acquire remote resources or upload inputs.
    def deny_network(event: str, args: Any) -> None:
        if event in {"socket.connect", "socket.getaddrinfo"}:
            raise RuntimeError("Network access is disabled in the LC-MS scientific worker.")
    sys.addaudithook(deny_network)
    spec = LCMSManifest.model_validate(config["manifest"])
    root = config_path.parent
    files = [str(root / "input-links" / (run.sample_id + ".mzML")) for run in spec.runs]
    tic_rows: list[dict[str, Any]] = []
    for run, path in zip(spec.runs, files):
        reader = pymzml.run.Reader(path)
        try:
            for scan in reader:
                if scan.ms_level != 1:
                    continue
                mz = np.asarray(scan.mz, dtype=np.float64)
                intensity = np.asarray(scan.i, dtype=np.float64)
                if len(mz) != len(intensity) or len(mz) != int(scan.element.attrib["defaultArrayLength"]) or len(mz) > spec.limits.max_points_per_scan:
                    raise ValueError("Decoded mzML arrays violate the declared scan length contract.")
                if not np.all(np.isfinite(mz)) or not np.all(np.isfinite(intensity)) or np.any(mz <= 0) or np.any(intensity < 0):
                    raise ValueError("Decoded m/z and intensities must be finite, positive m/z and nonnegative intensity.")
                if np.any(intensity > np.finfo(np.float32).max):
                    raise ValueError("Intensity exceeds original asari float32 track precision.")
                if len(mz) > 1 and np.any(np.diff(mz) < 0):
                    raise ValueError("Decoded centroid m/z arrays must be sorted.")
                total_intensity = float(np.sum(intensity, dtype=np.float64))
                if not math.isfinite(total_intensity):
                    raise ValueError("TIC overflow; no scientific output can be published.")
                tic_rows.append({"sample_id": run.sample_id, "scan_id": str(scan.ID),
                                 "rt_seconds": float(scan.scan_time_in_minutes()) * 60,
                                 "tic": total_intensity, "centroid_points": len(mz)})
        finally:
            reader.close()
    pd.DataFrame(tic_rows).to_csv(root / "tic.csv", index=False)
    parameters = deepcopy(PARAMETERS)
    overrides = spec.parameters.model_dump(exclude={"reference_sample_id"})
    parameters.update(overrides)
    parameters.update({"mode": "pos" if spec.runs[0].polarity == "positive" else "neg",
                       "outdir": str(root / "native"), "project_name": "asari_run_" + uuid4().hex,
                       "database_mode": "ondisk", "workflow": "LC", "anno": False,
                       "keep_intermediates": False, "reuse_intermediates": None,
                       "drop_unaligned_samples": False, "autoheight": False})
    # The release default dict omits this required derived parameter. Use the
    # original CLI helper with explicit overrides, preserving its precedence.
    update_peak_detection_params(parameters, SimpleNamespace(
        min_peak_height=spec.parameters.min_peak_height,
        min_prominence_threshold=spec.parameters.min_prominence_threshold,
        cal_min_peak_height=spec.parameters.cal_min_peak_height,
        min_intensity_threshold=spec.parameters.min_intensity_threshold))
    if spec.parameters.reference_sample_id:
        parameters["reference"] = str(root / "input-links" / (spec.parameters.reference_sample_id + ".mzML"))
    started = time.monotonic()
    experiment = workflow_setup(files, parameters)
    if len(experiment.valid_sample_ids) != len(spec.runs):
        raise RuntimeError("Original asari omitted one or more runs during mass-track extraction.")
    if any(len(v["track_mzs"]) > spec.limits.max_mass_tracks_per_run for v in experiment.sample_registry.values()):
        raise RuntimeError("Original asari mass-track count exceeds the resource contract.")
    experiment.process_all_LC()
    experiment.export_all(anno=False)
    native = Path(parameters["outdir"])
    samples = [run.sample_id for run in spec.runs]
    column_order = {}
    for original, exported in ((native / "export" / "full_Feature_table.tsv", "feature_table.tsv"),
                               (native / "preferred_Feature_table.tsv", "preferred_feature_table.tsv")):
        column_order[exported] = _copy_asari_table_in_manifest_order(original, root / exported, samples)
    full = pd.read_csv(root / "feature_table.tsv", sep="\t")
    mandatory = {"id_number", "mz", "rtime", "rtime_left_base", "rtime_right_base", "parent_masstrack_id",
                 "peak_area", "cSelectivity", "goodness_fitting", "snr", "detection_counts", *samples}
    if full.empty or not mandatory.issubset(full.columns) or full["id_number"].duplicated().any():
        raise RuntimeError("Original asari returned no usable features or an incompatible feature schema.")
    numeric = full[list(mandatory - {"id_number"})].to_numpy(dtype=float)
    if not np.all(np.isfinite(numeric)) or np.any(full[samples].to_numpy(dtype=float) < 0):
        raise RuntimeError("Original asari feature table contains invalid numeric measurements.")
    shutil.copyfile(native / "export" / "_mass_grid_mapping.csv", root / "mass_grid.csv")
    alignment, eic_rows = [], []
    # Representative EICs retain scan/track IDs; thinning affects display only.
    selected_tracks = list(dict.fromkeys(full["parent_masstrack_id"].astype(int)))[:3]
    for sample in experiment.all_samples:
        alignment.append({"sample_id": sample.name, "reference": bool(sample.is_reference),
                          "rt_aligned": bool(sample.is_rt_aligned),
                          "landmark_count": len(sample.rt_landmarks),
                          "mapped_scan_count": len(sample.reverse_rt_cal_dict),
                          "rt_alignment_requested": spec.parameters.rt_align_on})
        tracks = sample.get_masstracks_and_anchors()
        registry = experiment.sample_registry[sample.sample_id]
        rt_times = registry["list_retention_time"]
        for track_id in selected_tracks:
            mapped = experiment.CMAP.MassGrid[sample.name].loc[track_id]
            if pd.isna(mapped):
                continue
            track = tracks[int(mapped)]
            indices = np.unique(np.linspace(0, len(rt_times) - 1, min(len(rt_times), 1000), dtype=int))
            for index in indices:
                eic_rows.append({"sample_id": sample.name, "global_masstrack_id": track_id,
                                 "source_masstrack_id": int(mapped), "mz": float(track["mz"]),
                                 "ms1_scan_index": int(index), "rt_seconds": float(rt_times[index]),
                                 "intensity": float(track["intensity"][index])})
    if not eic_rows:
        raise RuntimeError("Original asari produced features without a traceable representative mass track.")
    pd.DataFrame(eic_rows).to_csv(root / "eic.csv", index=False)
    (root / "alignment.json").write_text(json.dumps(alignment, indent=2))
    qc_rows = []
    warnings = []
    for run, record in zip(spec.runs, config["inspections"]):
        values = full[run.sample_id].to_numpy(dtype=float)
        tic = [r["tic"] for r in tic_rows if r["sample_id"] == run.sample_id]
        state = next(r for r in alignment if r["sample_id"] == run.sample_id)
        qc_rows.append({**record, **run.model_dump(exclude={"path", "sha256"}),
                        "display_label": f"Run {len(qc_rows) + 1}",
                        "mass_tracks": len(experiment.sample_registry[samples.index(run.sample_id)]["track_mzs"]),
                        "detected_features_area_gt_1": int(np.sum(values > 1)),
                        "zero_area_features": int(np.sum(values == 0)),
                        "total_feature_area": float(values.sum()), "median_tic": float(np.median(tic)),
                        "rt_aligned": state["rt_aligned"]})
        if spec.parameters.rt_align_on and not state["rt_aligned"]:
            warnings.append(f"{run.sample_id}: RT alignment failed; the original sample was retained and flagged, never silently dropped.")
    qc = pd.DataFrame(qc_rows)
    qc.to_csv(root / "sample_qc.csv", index=False)
    blanks = [r.sample_id for r in spec.runs if r.role == "blank"]
    pooled = [r.sample_id for r in spec.runs if r.role == "pooled_qc"]
    if not blanks:
        warnings.append("No blank runs supplied: background contamination and carryover cannot be assessed.")
    if not pooled:
        warnings.append("No pooled QC runs supplied: technical variation and acquisition drift cannot be assessed.")
    elif len(pooled) < 2:
        warnings.append("Only one pooled QC run supplied: repeatability and drift are not estimable.")
    qc_features = pd.DataFrame({"feature_id": full["id_number"]})
    if pooled:
        qc_features["pooled_qc_mean_area"] = full[pooled].mean(axis=1)
        qc_features["pooled_qc_cv_percent"] = full[pooled].std(axis=1, ddof=1) / full[pooled].mean(axis=1).replace(0, np.nan) * 100 if len(pooled) > 1 else np.nan
    if blanks:
        qc_features["blank_mean_area"] = full[blanks].mean(axis=1)
    qc_features.to_csv(root / "feature_qc.csv", index=False)
    _plot_acquisition_qc(root, qc, tic_rows)
    area_units = {"sum": "sum of instrument intensity across scans (not concentration)",
                  "auc": "asari size-2 maximum-filtered intensity sum across scan indices (not a time trapezoid or concentration)",
                  "gauss": "asari Gaussian-estimated area in scan-index coordinates (not concentration)"}[spec.parameters.peak_area]
    limitations = [*warnings, "Feature IDs identify MS1 m/z/RT signals, not chemically confirmed metabolites.",
                  "No MS/MS identification, vendor RAW conversion, blank filtering, drift correction or label-guided preprocessing was run.",
                  "Features were discovered jointly across all supplied runs for descriptive extraction; this is not a frozen supervised-validation feature set.",
                  "Zero area is an asari no-extracted-signal value, not proof of biological absence; no imputation was applied.",
                  "The exported full table preserves asari rounding: m/z 4 decimals and RT 2 decimals.",
                  "Real pooled-plasma QC and blank injections have been tested. Biological cohort, cross-platform and clinical performance require separate validation."]
    summary = {"engine": "lcms_feature_extraction", "schema_version": 1, "implementation_kind": "original_adapter",
               "asari_version": ASARI_VERSION, "validation_level": "V1", "supported_scope": "centroid LC-MS MS1, one polarity/method/batch",
               "sample_count": len(samples), "feature_count": len(full), "preferred_feature_count": len(pd.read_csv(root / "preferred_feature_table.tsv", sep="\t")),
               "polarity": spec.runs[0].polarity, "area_definition": area_units, "rt_units": "seconds",
               "annotation_confidence": "unidentified MS1 feature", "blank_count": len(blanks), "pooled_qc_count": len(pooled),
               "qc_pool_id": next((r.qc_pool_id for r in spec.runs if r.role == "pooled_qc"), None),
               "alignment_failed_samples": [r["sample_id"] for r in alignment if spec.parameters.rt_align_on and not r["rt_aligned"]],
               "eic_display_max_points_per_track": 1000, "warnings": warnings,
               "findings": [f"Extracted {len(full)} matched MS1 features from {len(samples)} declared injections.",
                            f"Retained {len(blanks)} blank and {len(pooled)} pooled QC injections without filtering or correction."],
               "limitations": limitations}
    (root / "summary.json").write_text(json.dumps(summary, indent=2))
    import asari
    source_root = Path(asari.__file__).parent
    source_hashes = {name: _sha256(source_root / name) for name in ("workflow.py", "default_parameters.py", "main.py", "chromatograms.py", "constructors.py", "experiment.py", "peaks.py")}
    usage = resource.getrusage(resource.RUSAGE_SELF)
    provenance = {"implementation_kind": "original_adapter", "method_source": _SOURCE,
                  "paper_doi": "10.1038/s41467-023-39889-1", "source_version": ASARI_VERSION,
                  "source_file_sha256": source_hashes, "license_declared": "BSD-3-Clause",
                  "api": ["asari.workflow.workflow_setup", "asari.experiment.ext_Experiment.process_all_LC", "asari.experiment.ext_Experiment.export_all"],
                  "api_relation": "LC stages of asari.workflow.process_project; retained object used only for trace/QC export",
                  "parameters": parameters, "manifest": spec.model_dump(),
                  "sample_column_order": column_order,
                  "python": sys.version, "packages": {p: version(p) for p in ("asari-metabolomics", "pymzml", "numpy", "pandas", "scipy", "statsmodels", "matplotlib")},
                  "resource_use": {"worker_wall_seconds": time.monotonic() - worker_started,
                                   "asari_and_export_seconds": time.monotonic() - started,
                                   "worker_cpu_seconds": usage.ru_utime + usage.ru_stime,
                                   "worker_peak_rss_bytes": usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024),
                                   "note": "Worker RSS excludes multiprocessing children; byte/scan/point/track/CPU-worker/time limits are enforced, not a portable RSS hard limit."},
                  "validation": {"level": "V1", "reference_comparison": "See versioned D4 development evidence; no dataset-level performance claim."}}
    provenance["generated_metadata_cleanup"] = {
        "appledouble_sidecars_removed": _prepare_asari_pickle_cleanup(parameters, native),
        "scope": "Generated native pickle metadata only; ExFAT directory-list cleanup compatibility. Scientific arrays, extraction parameters and source files are unchanged."}
    (root / "provenance.json").write_text(json.dumps(provenance, indent=2))
    lines = ["# LC-MS MS1 feature extraction", "", "**Synthetic engineering fixture, not patient evidence.**" if spec.synthetic else "Research analysis. Metabolite identities have not been confirmed.", "",
             "## Findings", "", *[f"- {s}" for s in summary["findings"]], "", "## Measurement definition", "",
             f"Peak area: {area_units}. Retention time is in seconds. Sample columns retain the manifest injection identities.", "",
             "## Input and acquisition QC", "", "Plot aliases map to full injection identities below and in sample_qc.csv; source IDs have not been shortened.", "",
             "| Plot label | Injection | Role | Order | MS1 scans | Detected features | RT aligned |", "| --- | --- | --- | ---: | ---: | ---: | --- |",
             *[f"| {r['display_label']} | {r['sample_id']} | {r['role']} | {r['injection_order']} | {r['ms1_scans']} | {r['detected_features_area_gt_1']} | {r['rt_aligned']} |" for r in qc_rows], "",
             "![MS1 total ion chromatograms](tic.png)", "", "![Raw acquisition and detection QC](qc.png)", "",
             "## Outputs", "", "- feature_table.tsv: original full feature table; preferred_feature_table.tsv retains the original quality-filtered subset.",
             "- mass_grid.csv and eic.csv trace global features to source mass tracks. EIC display traces select the first three global mass tracks and at most 1,000 evenly spaced MS1 scans per run; extraction/quantification is not thinned.",
             "- tic.csv retains every decoded MS1 scan; sample_qc.csv, feature_qc.csv and alignment.json retain roles, zeros, descriptive QC and alignment failures.",
             "- provenance.json records hashes, source version, all effective parameters and resource observations.", "",
             "## Interpretation limits", "", *[f"- {s}" for s in limitations], "", "No follow-up identification, filtering, correction or prediction was started.", ""]
    (root / "report.md").write_text("\n".join(lines))
    remove_intermediate_pickles(parameters)
    _remove_owned_generated_tree(native)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--worker":
        raise SystemExit("This scientific worker accepts only its fixed --worker input contract.")
    _worker(Path(sys.argv[2]).resolve())
