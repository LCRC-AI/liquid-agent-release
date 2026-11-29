from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence


SCIENTIFIC_METHOD_IDS = frozenset({
    "ctdna_read_error_model", "lcms_qc_postprocessing", "cfrna_exai", "cfrna_genellm",
    "cfdna_size_deconvolution", "cfrna_target_sequence_detection", "ddpcr_clustering",
    "tumor_informed_cna_monitoring", "fragment_length_tumor_fraction",
    "fragmentation_cell_origin", "lcms_feature_extraction", "proteomics_feature_statistics",
    "cfrna_peak_calling", "cfrna_peak_cnn", "multiomics_factor_model",
    "multiomics_supervised_integration",
})


def _method_diagnostic_code(task: dict[str, Any]) -> str:
    code = task.get("parameters", {}).get("diagnostic_code")
    if code in ("contrast_condition_coverage_mismatch", "multiomics_incomplete_views", "multiomics_unknown_view_ids", "multiomics_duplicate_pairing"):
        return code
    if str(task.get("key", "")).startswith("method_invalid_cnn_"):
        return "unreleased_cnn_execution"
    reason = str(task.get("rationale", "")).lower()
    if "no implemented contract adapter" in reason:
        return "unsupported_execution_route"
    if any(value in reason for value in ("trusted host grant", "trusted host resource", "reviewed resource capability")):
        return "host_resource_review_required"
    return "input_or_resource_validation_required"


def _count(profile: Any, attr: str) -> int:
    value = getattr(profile, attr, None)
    if attr == "metadata_profile":
        return 1 if bool(getattr(value, "available", False)) else 0
    if isinstance(value, dict):
        return len(value)
    if isinstance(value, (list, tuple, set)):
        return len(value)
    return 1 if value else 0


def _sample_paths(profile: Any, attr: str, *, limit: int = 3) -> list[str]:
    values = getattr(profile, attr, None) or []
    if isinstance(values, (str, Path)):
        return [str(values)]
    if not isinstance(values, (list, tuple, set)):
        return []
    return [str(item) for item in list(values)[:limit] if str(item).strip()]


def _blood_candidate_signal_names(profile: Any) -> list[str]:
    signals: list[str] = []
    for candidate in getattr(profile, "blood_candidates", []) or []:
        for item in getattr(candidate, "signal_candidates", []) or []:
            signal = str(item.get("signal") if isinstance(item, dict) else item).strip().lower()
            if signal and signal not in signals:
                signals.append(signal)
        for fmt in getattr(candidate, "format_counts", {}) or {}:
            fmt_text = str(fmt).strip().lower()
            if fmt_text and fmt_text not in signals:
                signals.append(fmt_text)
    return signals


def _assay_contracts(profile: Any) -> list[dict[str, Any]]:
    from liquidbiopsy_agent.analysis.assay_tables import read_manifest
    contracts = []
    for path in list(getattr(profile, "assay_manifests", []) or [])[:32]:
        try:
            spec, inputs = read_manifest(path)
            contracts.append({"manifest": str(path), "status": "declared",
                **spec.model_dump(exclude={"table", "metadata"}),
                "inputs": {key: {"path": str(value), "bytes": value.stat().st_size} for key, value in inputs.items()},
                "validation_scope": "Declaration and file existence validated. Numerical QC has not been inferred from this declaration."})
        except (OSError, ValueError) as exc:
            contracts.append({"manifest": str(path), "status": "invalid", "error": str(exc)})
    return contracts


def _method_contracts(profile: Any) -> list[dict[str, Any]]:
    import json
    from liquidbiopsy_agent.analysis.method_dispatch import method_task_specs
    contracts = []
    for path in list(getattr(profile, "scientific_method_manifests", []) or [])[:32]:
        tasks = method_task_specs(path, Path(profile.dataset_root))
        task = tasks[0]
        invalid = task["key"].startswith("method_invalid_")
        contract = {"manifest": str(path), "status": "invalid" if invalid else "declared",
            "execution_ready": task["ready"], "missing_inputs": task["missing_inputs"],
            "validation_scope": "Validated method input declaration and current gates; no completed numerical analysis inferred."}
        if invalid:
            contract.update(schema="scientific_method_diagnostic.v1", execution_ready=False,
                            diagnostic_code=_method_diagnostic_code(task), error=task["rationale"])
            if contract["diagnostic_code"] == "contrast_condition_coverage_mismatch":
                details = task.get("parameters", {}).get("diagnostic_details", {})
                contract["diagnostic_details"] = {key: details[key] for key in (
                    "declared_condition_count", "contrast_count", "mismatched_contrast_count")
                    if isinstance(details, dict) and type(details.get(key)) is int and 0 <= details[key] <= 250_000}
            # Only a known method identifier is safe capability metadata. The
            # detailed local error and original manifest path stay local.
            try:
                value = Path(path)
                body = json.loads(value.read_bytes()) if value.stat().st_size <= 64000 else {}
                method_id = body.get("method_id") if isinstance(body, dict) else None
                if isinstance(method_id, str) and method_id in SCIENTIFIC_METHOD_IDS:
                    contract["method_id"] = method_id
            except (OSError, ValueError):
                pass
        else:
            contract["task_key"] = task["key"]
        contracts.append(contract)
    return contracts


def _has_direct_input(profile: Any, has_declared_contract: bool) -> bool:
    attrs = (
        "blood_candidates",
        "cfdna_feature_dirs",
        "blood_feature_dirs",
        "frag_dirs",
        "meth_summary_files",
        "cnv_dirs",
        "coverage_inputs",
        "preprocessed_bin_dirs",
        "variant_inputs",
        "region_signal_tables",
        "cnv_matrix_tables",
        "methylation_matrix_tables",
        "signal_matrix_tables",
        "end_motif_tables",
        "browser_track_inputs",
    )
    return has_declared_contract or any(_count(profile, attr) for attr in attrs)


def _signal_families(profile: Any, assay_contracts: list[dict[str, Any]], has_declared_method: bool) -> list[str]:
    families: list[str] = []

    def add(name: str) -> None:
        if name not in families:
            families.append(name)

    candidate_text = " ".join(_blood_candidate_signal_names(profile))
    if has_declared_method:
        add("method:explicit_scientific_contract")
    for contract in assay_contracts:
        if contract["status"] == "declared":
            add("assay:" + contract["assay"])
    if _count(profile, "compressed_archives"):
        add("archive")
    if _count(profile, "frag_dirs") or any(token in candidate_text for token in ("bed", "fragment", "bam", "cram")):
        add("fragmentomics")
    if _count(profile, "cnv_dirs") or _count(profile, "cnv_matrix_tables") or _count(profile, "preprocessed_bin_dirs") or any(
        token in candidate_text for token in ("lpwgs", "ulpwgs", "cnv", "bedgraph", "bigwig")
    ):
        add("copy_number")
    if _count(profile, "meth_summary_files") or _count(profile, "methylation_matrix_tables") or any(
        token in candidate_text for token in ("cfmedip", "medip", "methyl")
    ):
        add("methylation")
    if _count(profile, "variant_inputs") or any(token in candidate_text for token in ("variant", "vcf", "maf")):
        add("variant")
    if _count(profile, "region_signal_tables") or _count(profile, "coverage_inputs"):
        add("region_signal")
    if _count(profile, "browser_track_inputs"):
        add("browser_track")
    if _count(profile, "signal_matrix_tables"):
        add("signal_matrix")
    if _count(profile, "cfdna_feature_dirs") or _count(profile, "blood_feature_dirs"):
        add("encoded_features")
    if bool(getattr(getattr(profile, "metadata_profile", None), "available", False)):
        add("metadata")
    return families


def _output_counts(profile: Any) -> dict[str, int]:
    return {
        "archive_inventory": _count(profile, "archive_manifest_files"),
        "preprocessing": _count(profile, "preprocessing_summary_files"),
        "standard_analysis": _count(profile, "cfdna_analysis_summary_files"),
        "standard_visualization": _count(profile, "visualization_summary_files"),
        "raw_signal_analysis": _count(profile, "cfdna_raw_signal_analysis_summary_files"),
        "raw_signal_visualization": _count(profile, "cfdna_raw_signal_summary_files"),
        "raw_signal_followup": _count(profile, "cfdna_browser_track_comparison_summary_files"),
        "method_advice": _count(profile, "method_advice_files"),
        "assistant_review": _count(profile, "assistant_review_files"),
        "assistant_report": _count(profile, "assistant_report_files"),
        "encoded_feature_stores": _count(profile, "cfdna_feature_dirs") + _count(profile, "blood_feature_dirs"),
        "assay_analysis": _count(profile, "assay_completion_files"),
    }


def _evidence(profile: Any, attrs: Sequence[str], *, limit: int = 5) -> list[str]:
    out: list[str] = []
    for attr in attrs:
        for value in getattr(profile, attr, []) or []:
            text = str(value).strip()
            if text and text not in out:
                out.append(text)
            if len(out) >= limit:
                return out
    return out


def _discover_generated_artifacts(profile: Any, *, limit: int = 500) -> list[Path]:
    dataset_root = Path(getattr(profile, "dataset_root", getattr(profile, "input_path", "."))).expanduser()
    if not dataset_root.exists():
        return []
    roots = [
        dataset_root / "assistant",
        dataset_root / "analysis",
        dataset_root / "visualisation",
        dataset_root / "visualization",
        dataset_root / "preprocessing",
        dataset_root / "runs",
        dataset_root / "features",
    ]
    suffixes = {".json", ".csv", ".tsv", ".txt", ".md", ".png", ".jpg", ".jpeg", ".svg", ".parquet"}
    out: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if len(out) >= limit:
                return sorted(out, key=lambda item: item.stat().st_mtime if item.exists() else 0.0, reverse=True)
            if not path.is_file() or path.name.startswith((".", "._")):
                continue
            if path.suffix.lower() not in suffixes:
                continue
            key = str(path.resolve())
            if key in seen:
                continue
            seen.add(key)
            out.append(path.resolve())
    return sorted(out, key=lambda item: item.stat().st_mtime if item.exists() else 0.0, reverse=True)


def _contract_row(
    *,
    data_situation: str,
    requirements: Sequence[tuple[str, bool, Sequence[str]]],
    blocker: str,
    recommended_task_keys: Sequence[str],
) -> dict[str, Any]:
    required_outputs = [label for label, _satisfied, _evidence_values in requirements]
    missing_outputs = [label for label, satisfied, _evidence_values in requirements if not satisfied]
    evidence_values: list[str] = []
    output_status: list[dict[str, Any]] = []
    for label, satisfied, values in requirements:
        clean_values = [str(value) for value in values if str(value).strip()][:5]
        evidence_values.extend(value for value in clean_values if value not in evidence_values)
        output_status.append(
            {
                "kind": label,
                "satisfied": bool(satisfied),
                "evidence": clean_values,
            }
        )
    return {
        "data_situation": data_situation,
        "required_outputs": required_outputs,
        "output_status": output_status,
        "satisfied": not missing_outputs,
        "missing_outputs": missing_outputs,
        "evidence": evidence_values[:8],
        "blocker": blocker if missing_outputs else "",
        "recommended_task_keys": [str(item) for item in recommended_task_keys if str(item).strip()],
    }


def _minimum_output_contract(profile: Any, signal_families: Sequence[str], artifacts: Sequence[Path] | None,
                             *, has_declared_method: bool, has_declared_assay: bool, has_direct: bool) -> list[dict[str, Any]]:
    """Minimum useful artifacts required before the agent calls a workflow productive."""
    artifact_list = list(artifacts or [])
    artifact_names = {path.name for path in artifact_list}
    artifact_figures = [str(path) for path in artifact_list if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".svg"}][:5]
    artifact_summaries = [
        str(path)
        for path in artifact_list
        if path.suffix.lower() == ".json" and ("summary" in path.name.lower() or "evaluation" in path.name.lower())
    ][:5]
    raw_artifact_summaries = [
        str(path)
        for path in artifact_list
        if path.suffix.lower() == ".json"
        and any(token in path.name.lower() for token in ("raw_signal", "cfdna_raw", "variant", "vaf"))
    ][:5]
    artifact_reports = [str(path) for path in artifact_list if path.suffix.lower() in {".md", ".txt"}][:5]
    contracts: list[dict[str, Any]] = []
    if has_declared_method:
        method_artifacts = [p for p in artifact_list if "/analysis/methods/" in p.as_posix()]
        tables = [str(p) for p in method_artifacts if p.suffix.lower() in {".csv", ".tsv"}]
        figures = [str(p) for p in method_artifacts if p.suffix.lower() == ".png"]
        reports = [str(p) for p in method_artifacts if p.name == "report.md"]
        summaries = [str(p) for p in method_artifacts if p.name == "summary.json"]
        contracts.append(_contract_row(data_situation="explicit scientific method",
            requirements=(("numerical method tables", bool(tables), tables), ("scientific report", bool(reports), reports),
                          ("method figure", bool(figures), figures), ("versioned method summary", bool(summaries), summaries)),
            blocker="Choose a compatible method task after its scientific and runtime gates pass; a contract is not a completed result.",
            recommended_task_keys=()))
    if has_declared_assay:
        tables = [str(p) for p in artifact_list if p.suffix.lower() in {".csv", ".tsv"}][:5]
        contracts.append(_contract_row(
            data_situation="explicit assay table",
            requirements=(("measured table", bool(tables), tables),
                          ("scientific report", bool(artifact_reports), artifact_reports),
                          ("assay visualization", bool(artifact_figures), artifact_figures)),
            blocker="Choose a compatible operation from the assay task catalog; a declaration is not completed numerical QC.",
            recommended_task_keys=()))
    archive_evidence = _evidence(profile, ("archive_manifest_files",))
    archive_run_evidence = sorted(name for name in artifact_names if name.startswith("run_"))[:3]
    if _count(profile, "compressed_archives"):
        archive_inventory_ready = bool(archive_evidence)
        archive_extraction_ready = bool(has_direct or archive_run_evidence)
        contracts.append(
            _contract_row(
                data_situation="compressed archives",
                requirements=(
                    ("archive inventory", archive_inventory_ready, archive_evidence),
                    ("extraction or explicit skipped-member record", archive_extraction_ready, archive_run_evidence),
                ),
                blocker=(
                    "Prepare compressed archives before analysis planning continues."
                    if not has_direct
                    else "Archive preparation record is missing."
                ),
                recommended_task_keys=("prepare_dataset_archives",),
            )
        )

    raw_signal_present = any(
        _count(profile, attr)
        for attr in (
            "frag_dirs",
            "meth_summary_files",
            "cnv_dirs",
            "coverage_inputs",
            "variant_inputs",
            "region_signal_tables",
            "end_motif_tables",
            "browser_track_inputs",
        )
    ) or any(name in signal_families for name in ("fragmentomics", "region_signal", "browser_track"))
    if raw_signal_present:
        analysis_evidence = _evidence(profile, ("cfdna_raw_signal_analysis_summary_files",)) or raw_artifact_summaries
        visual_evidence = _evidence(profile, ("cfdna_raw_signal_summary_files",)) or artifact_figures
        contracts.append(
            _contract_row(
                data_situation="raw or near-raw signal",
                requirements=(
                    ("numeric summary", bool(analysis_evidence), analysis_evidence),
                    ("at least one visualization when drawable", bool(visual_evidence), visual_evidence),
                    ("QC summary", bool(analysis_evidence or visual_evidence), analysis_evidence + visual_evidence),
                ),
                blocker="Run raw-signal numeric analysis and visualization before interpreting signal structure.",
                recommended_task_keys=("cfdna_raw_signal_analysis", "cfdna_raw_signal_visualization"),
            )
        )

    matrix_present = any(_count(profile, attr) for attr in ("cnv_matrix_tables", "methylation_matrix_tables", "signal_matrix_tables"))
    if matrix_present:
        analysis_evidence = _evidence(profile, ("cfdna_analysis_summary_files",)) or artifact_summaries
        visual_evidence = _evidence(profile, ("visualization_summary_files",)) or artifact_figures
        contracts.append(
            _contract_row(
                data_situation="tabular signal matrix",
                requirements=(
                    ("sample/feature summary", bool(analysis_evidence), analysis_evidence),
                    ("heatmap or projection", bool(visual_evidence), visual_evidence),
                    ("QC summary", bool(analysis_evidence or visual_evidence), analysis_evidence + visual_evidence),
                ),
                blocker="Run cfDNA analysis and visualization suites for the matrix inputs.",
                recommended_task_keys=("cfdna_analysis", "cfdna_visualization"),
            )
        )

    if _count(profile, "variant_inputs"):
        analysis_evidence = _evidence(profile, ("cfdna_raw_signal_analysis_summary_files",)) or raw_artifact_summaries
        visual_evidence = _evidence(profile, ("cfdna_raw_signal_summary_files",)) or artifact_figures
        contracts.append(
            _contract_row(
                data_situation="variant table",
                requirements=(
                    ("VAF summary", bool(analysis_evidence), analysis_evidence),
                    ("gene/sample summary", bool(analysis_evidence), analysis_evidence),
                    ("VAF plot", bool(visual_evidence), visual_evidence),
                ),
                blocker="Run variant-aware raw-signal summaries/plots.",
                recommended_task_keys=("cfdna_raw_signal_analysis", "cfdna_raw_signal_visualization"),
            )
        )

    if any(_count(profile, attr) for attr in ("cfdna_feature_dirs", "blood_feature_dirs")):
        analysis_evidence = _evidence(profile, ("cfdna_analysis_summary_files",)) or artifact_summaries
        visual_evidence = _evidence(profile, ("visualization_summary_files",)) or artifact_figures
        review_evidence = _evidence(profile, ("assistant_review_files", "assistant_report_files")) or artifact_reports
        contracts.append(
            _contract_row(
                data_situation="encoded feature store",
                requirements=(
                    ("downstream analysis summary", bool(analysis_evidence), analysis_evidence),
                    ("projection or heatmap", bool(visual_evidence), visual_evidence),
                    ("review report", bool(review_evidence), review_evidence),
                ),
                blocker="Run downstream analysis, visualization, and review from existing feature stores.",
                recommended_task_keys=("cfdna_analysis", "cfdna_visualization", "review_results"),
            )
        )

    if not contracts:
        review_evidence = _evidence(profile, ("assistant_review_files", "assistant_report_files")) or artifact_reports
        contracts.append(
            _contract_row(
                data_situation="no supported analyzable input detected",
                requirements=(("blocker report with concrete missing input", bool(review_evidence or artifacts), review_evidence),),
                blocker="No supported liquid-biopsy input, feature store, or signal matrix is visible yet.",
                recommended_task_keys=("review_results",),
            )
        )
    return contracts


def _minimum_output_gaps(contracts: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    gaps: list[dict[str, Any]] = []
    for row in contracts:
        if not isinstance(row, dict) or row.get("satisfied"):
            continue
        gaps.append(
            {
                "data_situation": row.get("data_situation") or "unknown",
                "missing_outputs": list(row.get("missing_outputs") or []),
                "blocker": row.get("blocker") or "",
                "recommended_task_keys": list(row.get("recommended_task_keys") or []),
            }
        )
    return gaps


def _next_safe_actions(profile: Any, signal_families: Sequence[str], output_counts: dict[str, int], has_direct: bool) -> list[str]:
    actions: list[str] = []

    def add(task_key: str) -> None:
        if task_key not in actions:
            actions.append(task_key)

    if _count(profile, "compressed_archives") and not has_direct:
        add("prepare_dataset_archives")
        return actions
    if _count(profile, "blood_candidates") and output_counts["preprocessing"] == 0:
        add("blood_preprocessing")
    raw_like = any(name in signal_families for name in ("fragmentomics", "copy_number", "variant", "region_signal", "browser_track"))
    matrix_or_feature = any(name in signal_families for name in ("methylation", "copy_number", "signal_matrix", "encoded_features"))
    if any(name.startswith(("assay:", "method:")) for name in signal_families) and not raw_like and not matrix_or_feature:
        return actions  # Exact assay task keys/readiness come from the current task catalog.
    if matrix_or_feature and output_counts["standard_analysis"] == 0:
        add("cfdna_analysis")
    if matrix_or_feature and output_counts["standard_analysis"] and output_counts["standard_visualization"] == 0:
        add("cfdna_visualization")
    if raw_like and output_counts["raw_signal_analysis"] == 0:
        add("cfdna_raw_signal_analysis")
    if raw_like and output_counts["raw_signal_analysis"] and output_counts["raw_signal_visualization"] == 0:
        add("cfdna_raw_signal_visualization")
    if (
        raw_like
        and output_counts["raw_signal_analysis"]
        and output_counts["raw_signal_visualization"]
        and output_counts["raw_signal_followup"] == 0
    ):
        add("cfdna_browser_track_comparison")
    if has_direct and output_counts["method_advice"] == 0:
        add("liquid_biopsy_method_advisor")
    if has_direct and not actions and output_counts["assistant_review"] == 0:
        add("review_results")
    return actions


def build_liquid_biopsy_data_state(profile: Any, *, artifacts: Sequence[Path] | None = None) -> dict[str, Any]:
    """Summarize current liquid-biopsy source state for planner/evaluator use.

    This is intentionally backend-only: it gives the agent a stable state object
    without adding user-facing modes or controls.
    """
    artifact_list = list(artifacts) if artifacts is not None else _discover_generated_artifacts(profile)
    assay_contracts = _assay_contracts(profile)
    method_contracts = _method_contracts(profile)
    has_declared_method = any(contract["status"] == "declared" for contract in method_contracts)
    has_declared_assay = any(contract["status"] == "declared" for contract in assay_contracts)
    has_direct = _has_direct_input(profile, has_declared_method or has_declared_assay)
    signal_families = _signal_families(profile, assay_contracts, has_declared_method)
    output_counts = _output_counts(profile)
    minimum_contract = _minimum_output_contract(profile, signal_families, artifact_list,
                                                has_declared_method=has_declared_method,
                                                has_declared_assay=has_declared_assay, has_direct=has_direct)
    minimum_gaps = _minimum_output_gaps(minimum_contract)
    metadata = getattr(profile, "metadata_profile", None)
    blockers: list[str] = []
    blockers.extend("Invalid assay contract: " + c["error"] for c in assay_contracts if c["status"] == "invalid")
    blockers.extend("Invalid method contract: " + c["error"] for c in method_contracts if c["status"] == "invalid")
    blockers.extend("Method prerequisite: " + gap for c in method_contracts if c["status"] == "declared" for gap in c["missing_inputs"])
    if _count(profile, "compressed_archives") and not has_direct:
        blockers.append("compressed archives are present but supported liquid-biopsy files are not visible until archive preparation")
    if not has_direct and not _count(profile, "compressed_archives"):
        blockers.append("no supported liquid-biopsy raw input, signal matrix, or feature store is visible")
    if _count(profile, "label_tables") and not bool(getattr(metadata, "available", False)):
        blockers.append("metadata-like tables were detected but no reliable categorical sample label was selected")

    artifact_counts = {"total": 0, "tables": 0, "figures": 0, "summaries": 0, "reports": 0}
    artifact_counts["total"] = len(artifact_list)
    for path in artifact_list:
        suffix = path.suffix.lower()
        if suffix in {".csv", ".tsv", ".parquet"}:
            artifact_counts["tables"] += 1
        elif suffix in {".png", ".jpg", ".jpeg", ".svg"}:
            artifact_counts["figures"] += 1
        elif suffix == ".json" and "summary" in path.name.lower():
            artifact_counts["summaries"] += 1
        elif suffix in {".md", ".txt", ".html"}:
            artifact_counts["reports"] += 1

    return {
        "schema": "liquid_biopsy_data_state.v1",
        "dataset_root": str(getattr(profile, "dataset_root", "")),
        "dataset_name": str(getattr(profile, "dataset_name", "")),
        "input_path": str(getattr(profile, "input_path", "")),
        "scanned_file_count": int(getattr(profile, "scanned_file_count", 0) or 0),
        "scan_file_limit_reached": bool(getattr(profile, "scan_file_limit_reached", False)),
        "signal_families": signal_families,
        "assay_contracts": assay_contracts,
        "scientific_method_contracts": method_contracts,
        "scientific_method_contract_limit_reached": _count(profile, "scientific_method_manifests") >= 32,
        "assay_contract_limit_reached": _count(profile, "assay_manifests") > 32,
        "input_counts": {
            "assay_tables": sum(c["status"] == "declared" for c in assay_contracts),
            "compressed_archives": _count(profile, "compressed_archives"),
            "blood_candidates": _count(profile, "blood_candidates"),
            "fragment_dirs": _count(profile, "frag_dirs"),
            "cnv_dirs": _count(profile, "cnv_dirs"),
            "coverage_inputs": _count(profile, "coverage_inputs"),
            "variant_inputs": _count(profile, "variant_inputs"),
            "sample_time_tables": _count(profile, "sample_time_tables"),
            "region_signal_tables": _count(profile, "region_signal_tables"),
            "browser_track_inputs": _count(profile, "browser_track_inputs"),
            "cnv_matrices": _count(profile, "cnv_matrix_tables"),
            "methylation_matrices": _count(profile, "methylation_matrix_tables"),
            "signal_matrices": _count(profile, "signal_matrix_tables"),
            "feature_stores": _count(profile, "cfdna_feature_dirs") + _count(profile, "blood_feature_dirs"),
            "metadata_tables": _count(profile, "label_tables"),
        },
        "sample_inputs": {
            "archives": _sample_paths(profile, "compressed_archives"),
            "variants": _sample_paths(profile, "variant_inputs"),
            "browser_tracks": _sample_paths(profile, "browser_track_inputs"),
            "matrices": (
                _sample_paths(profile, "cnv_matrix_tables")
                + _sample_paths(profile, "methylation_matrix_tables")
                + _sample_paths(profile, "signal_matrix_tables")
            )[:3],
        },
        "metadata": {
            "available": bool(getattr(metadata, "available", False)),
            "table": str(getattr(metadata, "selected_table", "") or ""),
            "label_col": str(getattr(metadata, "label_col", "") or ""),
            "labeled_samples": int(getattr(metadata, "labeled_samples", 0) or 0),
            "matched_samples": int(getattr(metadata, "matched_samples", 0) or 0),
            "coverage": float(getattr(metadata, "coverage", 0.0) or 0.0),
            "supervision_mode": str(getattr(metadata, "supervision_mode", "unsupervised") or "unsupervised"),
        },
        "output_counts": output_counts,
        "artifact_counts": artifact_counts,
        "readiness": {
            "has_visible_liquid_biopsy_input": has_direct,
            "has_hidden_archive_input": bool(_count(profile, "compressed_archives") and not has_direct),
            "has_any_analysis_output": any(value > 0 for key, value in output_counts.items() if key not in {"encoded_feature_stores"}),
            "has_metadata_for_grouping": bool(getattr(metadata, "available", False)),
            "minimum_output_contract_satisfied": all(bool(row.get("satisfied")) for row in minimum_contract),
        },
        "minimum_output_contract": minimum_contract,
        "minimum_output_gaps": minimum_gaps,
        "blockers": blockers,
        "next_safe_actions": _next_safe_actions(profile, signal_families, output_counts, has_direct),
    }


def data_state_plan_notes(data_state: dict[str, Any]) -> list[str]:
    if not data_state:
        return []
    families = [str(item) for item in data_state.get("signal_families") or [] if str(item).strip()]
    outputs = data_state.get("output_counts") if isinstance(data_state.get("output_counts"), dict) else {}
    actions = [str(item) for item in data_state.get("next_safe_actions") or [] if str(item).strip()]
    notes: list[str] = []
    if families:
        notes.append("Data state signals detected: " + ", ".join(families[:8]) + ".")
    completed = [key for key, value in outputs.items() if isinstance(value, int) and value > 0]
    if completed:
        notes.append("Data state completed outputs: " + ", ".join(completed[:8]) + ".")
    if actions:
        notes.append("Data state safe next actions: " + ", ".join(actions[:5]) + ".")
    gaps = [item for item in data_state.get("minimum_output_gaps") or [] if isinstance(item, dict)]
    if gaps:
        gap_bits = []
        for gap in gaps[:2]:
            missing = ", ".join(str(item) for item in gap.get("missing_outputs") or [] if str(item).strip())
            situation = str(gap.get("data_situation") or "current data").strip()
            if missing:
                gap_bits.append(f"{situation}: {missing}")
        if gap_bits:
            notes.append("Minimum output gaps: " + "; ".join(gap_bits) + ".")
    for blocker in data_state.get("blockers") or []:
        text = str(blocker).strip()
        if text:
            notes.append("Data state blocker: " + text + ".")
            break
    return notes
