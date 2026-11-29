"""Restricted MSstats-derived Python feature statistics, with explicit V1 limits.

Method scope: docs/reference/upgrade-method-contracts.md.
Mathematical implementation informed by MSstats 4.0.1 (afa9e582440e4f400953e760d8e7a1e6e0cd7435)
and MSstatsConvert 1.2.2 (324da64a3c25423a892068e81b3e34c51c96e206), Artistic-2.0.
Authors: Meena Choi, Mateusz Staniak, Tsung-Heng Tsai, Ting Huang, Olga Vitek.
The listed revisions identify the reference implementations and their licenses.

No R runtime is used. Python censoring/AFT, independent and repeated-design
branches have explicit V1 mathematical tests. A fixed original-version
stagewise numerical oracle is still required for V2.
"""
# SPDX-License-Identifier: Artistic-2.0
from __future__ import annotations

from dataclasses import dataclass, field
import re
import time
from typing import Any, Literal, Mapping

import numpy as np
import pandas as pd
from scipy import linalg, optimize, special, stats

METHOD_ID = "proteomics_feature_statistics"
IMPLEMENTATION_VERSION = 4
VALIDATION_LEVEL = "V1"
MSSTATS_VERSION = "4.0.1"
MSSTATS_COMMIT = "afa9e582440e4f400953e760d8e7a1e6e0cd7435"
CONVERTER_VERSION = "1.2.2"
CONVERTER_COMMIT = "324da64a3c25423a892068e81b3e34c51c96e206"
MAX_BALANCED_CELLS = 2_000_000
CANONICAL_COLUMNS = (
    "ProteinName", "PeptideSequence", "PrecursorCharge", "FragmentIon",
    "ProductCharge", "IsotopeLabelType", "Condition", "BioReplicate", "Run", "Intensity",
)
FEATURE_COLUMNS = ("PeptideSequence", "PrecursorCharge", "FragmentIon", "ProductCharge")
BRANCH_STATUS = {
    "independent_no_technical_repeats": "Submitted assays V1, not reference-compared; scoped original-default complete-grid GROUP-only model correspondence passed",
    "independent_balanced_technical_repeats": "Submitted assays V1, not reference-compared; scoped original-default balanced technical-repeat Gaussian REML correspondence passed",
    "censoring_gaussian_aft": "Submitted assays V1, not reference-compared; scoped original-default Gaussian left-censored AFT and TMP correspondence passed",
    "paired": "Submitted assays V1, not reference-compared; scoped original-default no-technical-repeat and separately declared sharper-control balanced technical-repeat model correspondence passed; original-default strict p/q failures retained",
    "time_course": "Submitted assays V1, not reference-compared; scoped categorical condition model preserving subject/time matches the same original model under separately declared sharper controls; original-default strict p/q failures retained",
    "unbalanced_technical_repeats": "Submitted assays V1, not reference-compared; profiled Gaussian REML; complete unequal-repeat original pipeline/model correspondence remains unverified",
    "controlled_mixture_validation": "Submitted mixtures V1, not reference-compared; scoped original-default GROUP-only model correspondence passed; technical mixture inference, not biological generalization",
}


class UnsupportedProteomicsDesign(ValueError):
    """A requested design lies outside the declared mathematical subset."""


class PendingProteomicsBranch(UnsupportedProteomicsDesign):
    """A retained branch is not enabled by the current validation evidence."""


@dataclass(frozen=True)
class ProteomicsStatisticsOptions:
    profile: Literal["dda_maxquant", "dia_spectronaut", "dia_openswath"]
    normalization: Literal["equalizeMedians", "none"] = "equalizeMedians"
    intensity_scale: Literal["linear"] = "linear"
    missing_policy: Literal["complete_only", "censored_aft", "observed_only"] = "complete_only"
    design: Literal["independent", "paired", "time_course"] = "independent"
    sample_scope: Literal["biological_research", "controlled_mixture_validation"] = "biological_research"
    censored_symbol: Literal["NA", "0"] = "NA"
    max_censor_quantile: float | None = 0.999
    time_unit: str | None = None
    max_model_runs: int = 256
    max_design_cells: int = 2_000_000
    confidence_level: float = 0.95

    def __post_init__(self) -> None:
        if self.profile not in {"dda_maxquant", "dia_spectronaut", "dia_openswath"}:
            raise UnsupportedProteomicsDesign("Choose the declared MaxQuant DDA, Spectronaut DIA or OpenSWATH transition profile.")
        if self.normalization not in {"equalizeMedians", "none"}:
            raise UnsupportedProteomicsDesign("Only equalizeMedians or no normalization is implemented.")
        if self.intensity_scale != "linear":
            raise UnsupportedProteomicsDesign("Input must be explicitly declared linear intensity, not log abundance.")
        if self.missing_policy not in {"complete_only", "censored_aft", "observed_only"}:
            raise PendingProteomicsBranch("Choose complete_only, censored_aft or observed_only explicitly.")
        if self.design not in {"independent", "paired", "time_course"}:
            raise UnsupportedProteomicsDesign("Choose independent, paired or time_course explicitly.")
        if self.sample_scope not in {"biological_research", "controlled_mixture_validation"}:
            raise ValueError("Sample scope must be explicitly biological_research or controlled_mixture_validation.")
        if self.sample_scope == "controlled_mixture_validation" and self.design != "independent":
            raise UnsupportedProteomicsDesign("The controlled-mixture subset uses independent technical injections, not paired biological inference.")
        if self.censored_symbol not in {"NA", "0"}:
            raise ValueError("Censored symbol must be explicitly NA or 0.")
        if self.max_censor_quantile is not None and not 0.75 < self.max_censor_quantile <= 1:
            raise ValueError("Censor quantile must exceed 0.75 and be at most one.")
        if self.design == "time_course" and (not self.time_unit or not self.time_unit.strip()):
            raise ValueError("Time-course input requires an explicit time_unit.")
        if self.design != "time_course" and self.time_unit is not None:
            raise ValueError("A time unit is only meaningful in the time_course branch.")
        if isinstance(self.max_model_runs, bool) or not isinstance(self.max_model_runs, int) or not 4 <= self.max_model_runs <= 1024:
            raise ValueError("Model run budget must be an integer between 4 and 1024.")
        if isinstance(self.max_design_cells, bool) or not isinstance(self.max_design_cells, int) or not 16 <= self.max_design_cells <= 8_000_000:
            raise ValueError("Design-cell budget must be an integer between 16 and eight million.")
        if not 0 < self.confidence_level < 1:
            raise ValueError("Confidence level must be strictly between zero and one.")


@dataclass
class FeatureConversionResult:
    table: pd.DataFrame
    diagnostics: dict[str, Any]


@dataclass
class MedianPolishResult:
    run_abundance: np.ndarray
    residuals: np.ndarray
    row_effects: np.ndarray
    feature_effects: np.ndarray
    overall_effect: float
    iterations: int
    converged: bool


@dataclass
class GaussianAFTCandidate:
    coefficients: np.ndarray
    scale: float
    predicted: np.ndarray
    negative_log_likelihood: float
    iterations: int
    score_max: float = 0.0
    observed_information: np.ndarray | None = None
    covariance: np.ndarray | None = None
    refinement_iterations: int = 0
    validation_level: str = "V1"
    execution_scope: str = "candidate_only; original survival solver oracle pending"


@dataclass
class ProteomicsStatisticsResult:
    normalized_features: pd.DataFrame
    protein_summaries: pd.DataFrame
    contrasts: pd.DataFrame
    model_fits: dict[str, dict[str, Any]]
    diagnostics: dict[str, Any] = field(default_factory=dict)


def _cancel(event: Any) -> None:
    if event is not None and event.is_set():
        raise InterruptedError("Proteomics statistics cancelled; no completed analysis returned.")


class _ExecutionGuard:
    """Cooperative checks, including within optimizer evaluations; no hard RSS claim."""
    def __init__(self, event: Any, timeout: float) -> None:
        if not np.isfinite(timeout) or not 0 < timeout <= 7200:
            raise ValueError("Timeout must be finite, positive and at most 7200 seconds.")
        self.event, self.deadline = event, time.monotonic() + timeout

    def is_set(self) -> bool:
        if time.monotonic() >= self.deadline:
            raise TimeoutError("Proteomics statistics timed out; no completed analysis returned.")
        return self.event is not None and self.event.is_set()


def _require_columns(table: pd.DataFrame, columns: tuple[str, ...] | list[str], name: str) -> None:
    missing = set(columns).difference(table.columns)
    if missing:
        raise ValueError(f"{name} is missing required columns: {', '.join(sorted(missing))}.")
    if table.columns.duplicated().any():
        raise ValueError(f"{name} has duplicate column names.")


def _clean_name(value: str) -> str:
    value = value.replace(" ", ".")
    value = re.sub(r"[\[\]%]", ".", value)
    value = value.replace("/", "").replace("+", "").replace("#", "X.")
    return re.sub(r"\.+", "", value)


def _standardize_columns(table: pd.DataFrame) -> pd.DataFrame:
    names = [_clean_name(str(name)) for name in table.columns]
    if len(set(names)) != len(names):
        raise ValueError("Source column names collide under the selected converter cleanup.")
    output = table.copy(deep=True)
    output.columns = names
    return output


def _reject_extended_export(table: pd.DataFrame) -> None:
    if any(str(name).startswith("Reporterintensity") for name in table.columns):
        raise UnsupportedProteomicsDesign("Reporter/TMT measurements are outside the label-free profiles.")
    if any(name in table and table[name].notna().any() for name in
           ("Channel", "Mixture", "TechRepMixture", "Batch", "RBatch")):
        raise PendingProteomicsBranch("Batch or multiplexed metadata require a separate supported branch.")


def _clean_run_names(table: pd.DataFrame) -> pd.DataFrame:
    output = table.copy(deep=True)
    if output["Run"].isna().any():
        raise ValueError("Run identity cannot be missing.")
    original = output["Run"].astype(str)
    pairs = pd.DataFrame({"original": original, "clean": original.map(_clean_name)}).drop_duplicates()
    if pairs["clean"].duplicated().any() or (pairs["clean"] == "").any():
        raise ValueError("Run names collide or become empty under converter cleanup.")
    output["OriginalRun"] = original
    output["Run"] = original.map(_clean_name)
    return output


def _merge_annotation(table: pd.DataFrame, annotation: pd.DataFrame | None) -> pd.DataFrame:
    output = _clean_run_names(table)
    if annotation is None:
        _require_columns(output, ["Condition", "BioReplicate"], "Embedded annotation")
        annotation_rows = output[["Run", "Condition", "BioReplicate"]].drop_duplicates()
    else:
        annotation_rows = _standardize_columns(annotation)
        _require_columns(annotation_rows, ["Run", "Condition", "BioReplicate"], "Run annotation")
        allowed = {"Run", "Condition", "BioReplicate", "Fraction", "TechReplicate", "Time", "Timepoint", "PairID"}
        extra = set(annotation_rows).difference(allowed)
        if extra:
            raise UnsupportedProteomicsDesign("Run annotation has unsupported covariate fields; they will not be discarded: " + ", ".join(sorted(extra)))
        annotation_rows = _clean_run_names(annotation_rows)
        # Run identity must also agree before lossy cleanup, across both sources.
        combined = pd.concat([output[["Run", "OriginalRun"]], annotation_rows[["Run", "OriginalRun"]]])
        if combined.drop_duplicates().groupby("Run")["OriginalRun"].nunique().gt(1).any():
            raise ValueError("Annotation and source run identities collide under converter cleanup.")
        metadata = [x for x in annotation_rows.columns if x not in {"Run", "OriginalRun"}]
        output = output.drop(columns=[x for x in metadata if x in output])
        if annotation_rows["Run"].duplicated().any():
            raise ValueError("Each run must have exactly one annotation row.")
        output = output.merge(annotation_rows.drop(columns="OriginalRun"), on="Run", how="left", validate="many_to_one")
    if annotation_rows["Run"].duplicated().any():
        raise ValueError("One run cannot have multiple conditions or biological subjects.")
    if output[["Condition", "BioReplicate"]].isna().any().any():
        raise ValueError("Every measured run needs matched condition and biological subject annotation.")
    for name in ("Run", "Condition", "BioReplicate"):
        output[name] = output[name].astype(str)
        if output[name].str.strip().eq("").any():
            raise ValueError(f"{name} cannot be empty.")
    return output


def _intensities(values: pd.Series | list[str | None]) -> pd.Series | np.ndarray:
    numeric = pd.to_numeric(values, errors="raise").astype(float)
    array = np.asarray(numeric)
    if np.isinf(array).any() or (array < 0).any():
        raise ValueError("Linear intensities must be finite and nonnegative; missing cells may be NA.")
    return numeric


def _require_light_channel(table: pd.DataFrame) -> None:
    for name in ("IsotopeLabelType", "LABEL"):
        if name in table and not table[name].eq("L").all():
            raise UnsupportedProteomicsDesign("The selected stage supports only the declared single light channel.")


def _converter_finish(table: pd.DataFrame, annotation: pd.DataFrame | None,
                      features: list[str], diagnostics: dict[str, Any]) -> FeatureConversionResult:
    """Frozen label-free preprocessing order; no arbitrary protein-matrix input."""
    table = table.copy()
    source_runs = sorted(table["Run"].dropna().astype(str).unique())
    table["Intensity"] = _intensities(table["Intensity"])
    before = len(table)
    group_maximum = table.groupby(features, dropna=False)["Intensity"].transform("max")
    table = table.loc[group_maximum > 1].copy()
    diagnostics["all_missing_feature_rows_removed"] = before - len(table)
    pairs = table[["ProteinName", "PeptideSequence"]].drop_duplicates()
    shared = pairs.groupby("PeptideSequence", dropna=False)["ProteinName"].nunique()
    before = len(table)
    table = table.loc[table["PeptideSequence"].isin(shared[shared == 1].index)].copy()
    diagnostics["shared_peptide_rows_removed"] = before - len(table)
    before = len(table)
    # A peptide retained by the shared gate belongs to one ProteinName group.
    identity = ["ProteinName", *features, "Run"]
    info = table[[*identity, *[x for x in ("Condition", "BioReplicate", "Fraction", "TechReplicate", "Time", "Timepoint", "PairID") if x in table]]].drop_duplicates()
    if info.duplicated(identity).any():
        raise ValueError("Feature/run metadata are inconsistent before duplicate aggregation.")
    table = table.groupby(identity, dropna=False, as_index=False)["Intensity"].max().merge(info, on=identity, validate="one_to_one")
    diagnostics["duplicate_measurements_aggregated"] = before - len(table)
    positive = table["Intensity"] > 0
    count = positive.groupby([table[name] for name in features], dropna=False).transform("sum")
    before = len(table)
    table = table.loc[count > 2].copy()
    diagnostics["few_measurement_rows_removed"] = before - len(table)
    if table.empty:
        raise ValueError("No features remain after the frozen converter measurement filters.")
    table = _merge_annotation(table, annotation)
    for column in ("FragmentIon", "ProductCharge"):
        if column not in table:
            table[column] = None
    table["IsotopeLabelType"] = "L"
    table.loc[(table["Intensity"] > 0) & (table["Intensity"] <= 1), "Intensity"] = 0.0
    if "Fraction" in table and table["Fraction"].nunique(dropna=False) != 1:
        raise PendingProteomicsBranch("The selected converters do not enable unvalidated fraction merging.")
    run_columns = [x for x in ("Run", "Condition", "BioReplicate", "OriginalRun", "Fraction", "TechReplicate", "Time", "Timepoint", "PairID") if x in table]
    run_metadata = table[run_columns].drop_duplicates()
    if run_metadata["Run"].duplicated().any():
        raise ValueError("Converted run metadata are inconsistent.")
    feature_identity = ["ProteinName", *FEATURE_COLUMNS]
    all_features = table[feature_identity].drop_duplicates()
    if len(all_features) * len(run_metadata) > MAX_BALANCED_CELLS:
        raise ValueError("Converted balanced grid exceeds the two-million-cell budget.")
    grid = all_features.merge(run_metadata, how="cross")
    key = [*feature_identity, "Run"]
    measurements = table[[*key, "Intensity"]]
    grid = grid.merge(measurements, on=key, how="left", validate="one_to_one", indicator=True)
    diagnostics["balanced_grid_cells_added"] = int(grid["_merge"].eq("left_only").sum())
    grid["MeasurementOrigin"] = np.where(grid["_merge"].eq("left_only"), "balanced_missing", "measured_or_score_filtered")
    table = grid.drop(columns="_merge")
    table["IsotopeLabelType"] = "L"
    diagnostics["source_runs"] = source_runs
    diagnostics["retained_runs"] = sorted(table["OriginalRun"].unique())
    diagnostics["excluded_runs"] = sorted(set(source_runs).difference(diagnostics["retained_runs"]))
    diagnostics.update(converter_version=CONVERTER_VERSION, converter_commit=CONVERTER_COMMIT,
                       validation_level="V1", original_converter_oracle="pending")
    return FeatureConversionResult(table.reset_index(drop=True), diagnostics)


def convert_maxquant(evidence: pd.DataFrame, protein_groups: pd.DataFrame,
                     annotation: pd.DataFrame) -> FeatureConversionResult:
    """Selected MaxQuant evidence/proteinGroups profile; default unique/max/few gates."""
    evidence, proteins = _standardize_columns(evidence), _standardize_columns(protein_groups)
    _reject_extended_export(evidence)
    _require_columns(evidence, ["ProteingroupIDs", "Modifiedsequence", "Charge", "Rawfile", "Intensity"], "MaxQuant evidence")
    _require_columns(proteins, ["id", "ProteinIDs"], "MaxQuant proteinGroups")
    diag: dict[str, Any] = {"profile": "dda_maxquant", "input_rows": len(evidence)}
    for name, frame in (("evidence", evidence), ("protein_groups", proteins)):
        keep = pd.Series(True, index=frame.index)
        for column in ("Contaminant", "Potentialcontaminant", "Reverse", "Onlyidentifiedbysite"):
            if column in frame:
                keep &= frame[column].ne("+").fillna(True)
        diag[name + "_excluded_rows"] = int((~keep).sum())
        if name == "evidence":
            evidence = frame.loc[keep].copy()
        else:
            proteins = frame.loc[keep].copy()
    for frame, column in ((evidence, "ProteingroupIDs"), (proteins, "id")):
        values = pd.to_numeric(frame[column], errors="raise")
        if values.isna().any() or (values != np.floor(values)).any():
            raise ValueError("This MaxQuant profile requires unambiguous integer protein-group IDs.")
        frame[column] = values.astype(np.int64)
    groups = proteins[["id", "ProteinIDs"]].drop_duplicates()
    if groups["id"].duplicated().any():
        raise ValueError("Protein-group IDs map to several inconsistent protein identities.")
    evidence = evidence.merge(groups, left_on="ProteingroupIDs", right_on="id", how="inner", validate="many_to_one")
    evidence = evidence.rename(columns={"ProteinIDs": "ProteinName", "Modifiedsequence": "PeptideSequence", "Charge": "PrecursorCharge", "Rawfile": "Run"})
    if evidence[["ProteinName", "PeptideSequence"]].isna().any().any():
        raise ValueError("MaxQuant protein and peptide identities cannot be missing.")
    evidence["PeptideSequence"] = evidence["PeptideSequence"].astype(str).str.replace("_", "", regex=False)
    evidence["Intensity"] = _intensities(evidence["Intensity"])
    diag["initial_NA_rows_removed"] = int(evidence["Intensity"].isna().sum())
    evidence = evidence.loc[evidence["Intensity"].notna()].drop_duplicates()
    return _converter_finish(evidence, annotation, ["PeptideSequence", "PrecursorCharge"], diag)


def convert_spectronaut(export: pd.DataFrame, annotation: pd.DataFrame | None = None) -> FeatureConversionResult:
    """Selected fragment-level raw PeakArea profile, including exact Q-value fill rules."""
    table = _standardize_columns(export)
    _reject_extended_export(table)
    charge = "FCharge" if "FCharge" in table else "FFrgZ"
    columns = ["PGProteinGroups", "EGModifiedSequence", "FGCharge", "FFrgIon", charge,
               "RFileName", "FPeakArea", "EGQvalue", "PGQvalue", "FFrgLossType", "FExcludedFromQuantification"]
    _require_columns(table, columns, "Spectronaut fragment export")
    excluded = table["FExcludedFromQuantification"]
    if not excluded.dropna().isin([False, True, "False", "True"]).all():
        raise ValueError("Spectronaut exclusion flags must be explicit True/False values.")
    keep = table["FFrgLossType"].eq("noloss") & excluded.isin([False, "False"])
    diag = {"profile": "dia_spectronaut", "input_rows": len(table), "excluded_rows": int((~keep).sum())}
    table = table.loc[keep].copy()
    table["FPeakArea"] = _intensities(table["FPeakArea"])
    for score, fill in (("PGQvalue", np.nan), ("EGQvalue", 0.0)):
        numeric = pd.to_numeric(table[score], errors="raise")
        if not numeric.dropna().between(0, 1).all():
            raise ValueError("Spectronaut Q-values must be between zero and one or NA.")
        fail = numeric.notna() & numeric.gt(0.01)
        table.loc[fail, "FPeakArea"] = fill
        diag[score + "_failed_rows"] = int(fail.sum())
    table = table.rename(columns={"PGProteinGroups": "ProteinName", "EGModifiedSequence": "PeptideSequence",
        "FGCharge": "PrecursorCharge", "FFrgIon": "FragmentIon", charge: "ProductCharge", "RFileName": "Run",
        "FPeakArea": "Intensity", "RCondition": "Condition", "RReplicate": "BioReplicate",
        "RTime": "Time", "RTimepoint": "Timepoint", "RPairID": "PairID"})
    if table.columns.duplicated().any():
        raise ValueError("Embedded canonical and vendor metadata aliases collide; choose an explicit annotation.")
    return _converter_finish(table, annotation, list(FEATURE_COLUMNS), diag)


def convert_openswath(export: pd.DataFrame, annotation: pd.DataFrame) -> FeatureConversionResult:
    """Bounded label-free OpenSWATH transition-area export, not precursor intensity.

    Field meanings follow MSstatsConvert 1.2.2 ``clean_OpenSWATH.R`` and
    MSstats 4.0.1 ``OpenSWATHtoMSstatsFormat`` (Artistic-2.0). Source transition
    IDs are the feature identities; product-ion charge is unavailable and is
    explicitly left NA, as in that converter. No TraML identity is invented.
    This V1 subset retains score-filtered/missing cells as NA, rather than the
    original final na_to_zero policy. It has no original-converter V2 claim.
    """
    table = _standardize_columns(export)
    _reject_extended_export(table)
    _require_light_channel(table)
    columns = ["ProteinName", "FullPeptideName", "Charge", "filename",
               "aggr_Fragment_Annotation", "aggr_Peak_Area", "m_score", "decoy"]
    _require_columns(table, columns, "OpenSWATH transition export")
    if table.empty or len(table) > 250_000:
        raise ValueError("OpenSWATH source is empty or exceeds the 250,000-row product budget.")
    if annotation is None:
        raise ValueError("OpenSWATH requires explicit physical-run condition/subject annotation.")
    # Embedded experimental declarations must never be silently replaced by a
    # different annotation. This native-export subset uses a separate design.
    if any(name in table and table[name].notna().any() for name in
           ("Condition", "BioReplicate", "Fraction", "TechReplicate", "Time", "Timepoint", "PairID")):
        raise UnsupportedProteomicsDesign("OpenSWATH native exports require experimental metadata in the explicit annotation only.")
    for name in ("ProteinName", "FullPeptideName", "filename"):
        if table[name].isna().any() or table[name].astype(str).str.strip().eq("").any():
            raise ValueError("OpenSWATH protein, modified-peptide and physical-run identities cannot be missing.")
    charge = pd.to_numeric(table["Charge"], errors="raise")
    if charge.isna().any() or not np.isfinite(charge).all() or charge.lt(1).any() or charge.ne(np.floor(charge)).any():
        raise ValueError("OpenSWATH precursor charge must be an explicit positive integer.")
    decoy = pd.to_numeric(table["decoy"], errors="raise")
    if decoy.isna().any() or not decoy.isin([0, 1]).all():
        raise ValueError("OpenSWATH decoy flags must explicitly be zero or one.")
    score = pd.to_numeric(table["m_score"], errors="raise")
    # Legacy TRIC requantified rows use 2 as a missing-confidence sentinel, not
    # a valid q-value. NA and the sentinel are withheld, never treated as zero.
    known = score.dropna()
    if not np.isfinite(known).all() or not (known.between(0, 1) | known.eq(2)).all():
        raise ValueError("OpenSWATH m_score must be a q-value, NA or the legacy requantification sentinel 2.")
    ann = _standardize_columns(annotation)
    _require_columns(ann, ["Run", "Condition", "BioReplicate"], "OpenSWATH run annotation")
    raw_runs = set(table["filename"].astype(str))
    if ann["Run"].isna().any() or ann["Run"].astype(str).duplicated().any() or set(ann["Run"].astype(str)) != raw_runs:
        raise ValueError("OpenSWATH annotation must map every exact physical filename once, without extra runs or basename guessing.")
    records = []
    expanded = 0
    failed_rows = 0
    rows = table[columns].to_dict(orient="records")
    for row, is_decoy, q_value, precursor_charge in zip(rows, decoy, score, charge, strict=True):
        ions, areas = row["aggr_Fragment_Annotation"], row["aggr_Peak_Area"]
        if not isinstance(ions, str) or not isinstance(areas, str):
            raise ValueError("OpenSWATH needs the original paired semicolon-delimited transition IDs and areas.")
        ions, areas = ions.split(";"), areas.split(";")
        if (len(ions) != len(areas) or not ions or len(ions) > 1024
                or any(not value.strip() or value != value.strip() for value in ions)
                or len(set(ions)) != len(ions)):
            raise ValueError("OpenSWATH transition ID/area vectors must match, remain nonempty, bounded and unique within a peak group.")
        expanded += len(ions)
        if expanded > MAX_BALANCED_CELLS:
            raise ValueError("OpenSWATH transition expansion exceeds the two-million-cell product budget.")
        # Validate all vectors before dropping decoys or failed scores. Use the
        # same numeric parser without allocating a pandas Series for every row.
        values = _intensities([None if token in {"NA", "NaN", ""} else token for token in areas])
        if is_decoy == 1:
            continue
        passes = pd.notna(q_value) and q_value <= 0.01
        failed_rows += int(not passes)
        for ion, value in zip(ions, values, strict=True):
            records.append({"ProteinName": str(row["ProteinName"]), "PeptideSequence": str(row["FullPeptideName"]),
                            "PrecursorCharge": int(precursor_charge), "FragmentIon": ion, "ProductCharge": None,
                            "Run": str(row["filename"]), "Intensity": float(value) if passes and value > 1 else np.nan})
    if not records:
        raise ValueError("No non-decoy OpenSWATH transitions remain.")
    transitions = pd.DataFrame.from_records(records)
    # The opaque transition identity must be stable across runs. Reusing one
    # ID for distinct precursor identities would silently join different ions.
    identities = transitions[["FragmentIon", "PeptideSequence", "PrecursorCharge"]].drop_duplicates()
    if identities["FragmentIon"].duplicated().any():
        raise ValueError("OpenSWATH transition IDs disagree on modified peptide or precursor charge across runs.")
    diagnostics = {"profile": "dia_openswath", "profile_revision": 1, "input_rows": len(table),
                   "decoy_rows_removed": int(decoy.eq(1).sum()), "score_filtered_peak_groups": failed_rows,
                   "m_score_cutoff": 0.01, "expanded_transition_rows_before_target_filter": expanded,
                   "quantification": "aggr_Peak_Area; precursor Intensity is not used",
                   "fragment_identity": "unchanged opaque source transition ID; not an inferred b/y assignment",
                   "product_charge": "not supplied by this export; explicit NA, not guessed",
                   "small_area_policy": "areas at or below 1 are unavailable under this bounded feature-statistics subset",
                   "quality_filtered_values": "NA; no zero fill or score-based intensity replacement",
                   "original_converter_equivalence": False}
    result = _converter_finish(transitions, ann, ["PeptideSequence", "PrecursorCharge", "FragmentIon"], diagnostics)
    if set(result.table["OriginalRun"]) != raw_runs:
        raise ValueError("OpenSWATH filtering removed every eligible feature of a declared run; no run may be silently discarded.")
    return result


def _feature_tuples(table: pd.DataFrame) -> pd.Series:
    return pd.Series(list(zip(*(table[x].map(lambda v: None if pd.isna(v) else str(v)) for x in FEATURE_COLUMNS))), index=table.index)


def _validate_feature_table(table: pd.DataFrame, options: ProteomicsStatisticsOptions) -> pd.DataFrame:
    _require_columns(table, list(CANONICAL_COLUMNS), "Canonical feature long table")
    if table.empty or len(table) > MAX_BALANCED_CELLS:
        raise ValueError("Feature input is empty or exceeds the bounded two-million-cell budget.")
    output = table.copy(deep=True)
    if any(x in output and output[x].notna().any() for x in ("Channel", "Mixture", "TechRepMixture", "Batch")):
        raise PendingProteomicsBranch("TMT or batch designs need a separate branch; metadata will not be discarded.")
    if options.design == "independent" and any(x in output and output[x].notna().any() for x in ("Time", "Timepoint", "PairID")):
        raise PendingProteomicsBranch("Explicit time/pair metadata require the matching design; metadata will not be discarded.")
    for column in ("ProteinName", "PeptideSequence", "Condition", "BioReplicate", "Run"):
        if output[column].isna().any() or output[column].astype(str).str.strip().eq("").any():
            raise ValueError(f"Feature input has a missing {column} identity.")
        output[column] = output[column].astype(str)
    if not output["IsotopeLabelType"].eq("L").all():
        raise UnsupportedProteomicsDesign("Only a single light, label-free channel is supported.")
    if "Fraction" in output and (output["Fraction"].isna().any() or output["Fraction"].nunique() != 1):
        raise PendingProteomicsBranch("Fractionated proteomics is outside this validated subset.")
    for charge in ("PrecursorCharge", "ProductCharge"):
        if charge == "ProductCharge" and options.profile == "dda_maxquant":
            if output[charge].notna().any() or output["FragmentIon"].notna().any():
                raise ValueError("DDA precursor profile requires explicitly absent fragment fields.")
            continue
        if charge == "ProductCharge" and options.profile == "dia_openswath":
            if output[charge].notna().any():
                raise ValueError("OpenSWATH transition-ID profile retains unavailable product charge explicitly as NA.")
            continue
        numeric = pd.to_numeric(output[charge], errors="raise")
        if numeric.isna().any() or not np.isfinite(numeric).all() or (numeric < 1).any() or (numeric != np.floor(numeric)).any():
            raise ValueError("Feature charge must be an explicit positive integer.")
        output[charge] = numeric.astype(np.int64)
    if options.profile in {"dia_spectronaut", "dia_openswath"} and (output["FragmentIon"].isna().any() or output["FragmentIon"].astype(str).str.strip().eq("").any()):
        raise ValueError("DIA fragment profile requires real fragment identities.")
    if options.profile == "dia_openswath":
        identities = output[["FragmentIon", "PeptideSequence", "PrecursorCharge"]].drop_duplicates()
        if identities["FragmentIon"].duplicated().any():
            raise ValueError("OpenSWATH transition IDs disagree on modified peptide or precursor charge across runs.")
    output["Intensity"] = _intensities(output["Intensity"])
    output["FeatureIdentity"] = _feature_tuples(output)
    if output.duplicated(["ProteinName", "FeatureIdentity", "Run"]).any():
        raise ValueError("Canonical feature/run cells are duplicated; declare the original converter instead of guessing aggregation.")
    if output[["Run", "Condition", "BioReplicate"]].drop_duplicates()["Run"].duplicated().any():
        raise ValueError("Each run must map to exactly one condition and biological subject.")
    for metadata in ("Time", "Timepoint", "PairID", "TechReplicate"):
        if metadata in output and output[["Run", metadata]].drop_duplicates()["Run"].duplicated().any():
            raise ValueError(f"Each run must have one consistent {metadata} value.")
    return output.sort_values(["Condition", "BioReplicate", "Run", "ProteinName", "PeptideSequence", "PrecursorCharge"], kind="stable").reset_index(drop=True)


def _validate_independent_annotation(table: pd.DataFrame) -> tuple[pd.DataFrame, str, int]:
    annotation = table[["Run", "Condition", "BioReplicate"]].drop_duplicates()
    if annotation.groupby("BioReplicate")["Condition"].nunique().gt(1).any():
        raise PendingProteomicsBranch("Repeated biological subjects across conditions require the retained paired/time-course branch.")
    subject_groups = annotation[["Condition", "BioReplicate"]].drop_duplicates()
    if subject_groups["Condition"].nunique() < 2 or subject_groups.groupby("Condition").size().lt(2).any():
        raise UnsupportedProteomicsDesign("Independent comparisons require at least two biological subjects per condition.")
    counts = annotation.groupby(["Condition", "BioReplicate"]).size()
    if counts.eq(1).all():
        return annotation, "independent_no_technical_repeats", 1
    if counts.min() < 2:
        raise PendingProteomicsBranch("Mixed singleton/repeated technical counts are explicitly unsupported; the original all(count!=1) detector would discard their repeat structure.")
    if counts.nunique() != 1:
        return annotation, "unbalanced_technical_repeats", 0
    return annotation, "independent_balanced_technical_repeats", int(counts.iloc[0])


def _validate_annotation(table: pd.DataFrame, options: ProteomicsStatisticsOptions) -> tuple[pd.DataFrame, str, int]:
    columns = [x for x in ("Run", "Condition", "BioReplicate", "OriginalRun", "TechReplicate", "PairID", "Time", "Timepoint") if x in table]
    annotation = table[columns].drop_duplicates().sort_values("Run", kind="stable").reset_index(drop=True)
    if annotation.Run.duplicated().any():
        raise ValueError("Each physical run requires a single complete metadata mapping.")
    if options.sample_scope == "controlled_mixture_validation":
        groups = annotation.groupby("Condition").BioReplicate.nunique()
        if len(groups) < 2 or not groups.eq(1).all():
            raise UnsupportedProteomicsDesign("Controlled-mixture validation requires exactly one distinct source per condition; no invented biological replication.")
        counts = annotation.groupby("Condition").size()
        if counts.lt(2).any():
            raise UnsupportedProteomicsDesign("Controlled-mixture validation requires at least two physical injections per condition.")
        return annotation, "controlled_mixture_validation", int(counts.iloc[0]) if counts.nunique() == 1 else 0
    if options.design == "independent":
        _, branch, repeats = _validate_independent_annotation(annotation)
        return annotation, branch, repeats
    groups = sorted(annotation.Condition.unique())
    subjects = annotation.BioReplicate.unique()
    if len(groups) < 2 or len(subjects) < 2 or annotation.groupby("Condition").BioReplicate.nunique().lt(2).any():
        raise UnsupportedProteomicsDesign("Repeated designs require at least two biological subjects in each condition.")
    coverage = annotation.groupby("BioReplicate").Condition.nunique()
    if coverage.lt(2).any():
        raise UnsupportedProteomicsDesign("Every declared paired/time-course subject must have observations in at least two conditions; do not invent pairs.")
    edges = annotation.groupby("BioReplicate").Condition.apply(set)
    connected = {groups[0]}
    while True:
        expanded = connected.union(*(edge for edge in edges if edge & connected))
        if expanded == connected:
            break
        connected = expanded
    if connected != set(groups):
        raise UnsupportedProteomicsDesign("Repeated-condition graph is disconnected; paired contrasts are confounded.")
    if "PairID" in annotation:
        if annotation.PairID.isna().any() or annotation.PairID.astype(str).str.strip().eq("").any():
            raise ValueError("Declared pair IDs cannot be missing.")
        pairs = annotation[["PairID", "BioReplicate"]].drop_duplicates()
        if pairs.PairID.duplicated().any() or pairs.BioReplicate.duplicated().any():
            raise ValueError("PairID and biological-subject identity must have a one-to-one mapping.")
    if options.design == "time_course":
        if "Time" not in annotation:
            raise ValueError("Time-course input requires numeric Time for every physical run.")
        values = pd.to_numeric(annotation.Time, errors="raise")
        if not np.isfinite(values).all():
            raise ValueError("Time values must be finite and explicitly declared.")
        annotation["Time"] = values.astype(float)
        mapping = annotation[["Condition", "Time"]].drop_duplicates()
        if mapping.Condition.duplicated().any() or mapping.Time.duplicated().any():
            raise UnsupportedProteomicsDesign("This categorical time-course branch requires one time per condition and one condition per time; treatment-by-time interactions need a separate model.")
    elif any(x in annotation and annotation[x].notna().any() for x in ("Time", "Timepoint")):
        raise UnsupportedProteomicsDesign("Explicit time metadata require the time_course branch and units.")
    counts = annotation.groupby(["Condition", "BioReplicate"]).size()
    if counts.gt(1).any() and counts.eq(1).any():
        raise PendingProteomicsBranch("Mixed singleton/repeated cells are not classified as independent observations; original technical-repeat detector is ambiguous for this design.")
    return annotation, options.design, 1 if counts.eq(1).all() else (int(counts.iloc[0]) if counts.nunique() == 1 else 0)


def median_polish(matrix: np.ndarray, *, eps: float = 0.01, maxiter: int = 10, cancel_event: Any = None) -> MedianPolishResult:
    """Source-ordered row/column median polish; rows are runs, columns features."""
    values = np.asarray(matrix, dtype=float)
    if values.ndim != 2 or min(values.shape, default=0) == 0 or np.isinf(values).any():
        raise ValueError("Median polish requires a nonempty finite-or-NA run by feature matrix.")
    if np.isnan(values).all(axis=0).any() or np.isnan(values).all(axis=1).any():
        raise ValueError("Whole missing rows/features are not identifiable median-polish inputs.")
    if eps <= 0 or maxiter < 1:
        raise ValueError("Median-polish tolerance and iteration cap must be positive.")
    residual = values.copy()
    row_effects, col_effects = np.zeros(values.shape[0]), np.zeros(values.shape[1])
    overall = old_sum = 0.0
    converged = False
    for iteration in range(1, maxiter + 1):
        _cancel(cancel_event)
        row_change = np.nanmedian(residual, axis=1)
        residual -= row_change[:, None]
        row_effects += row_change
        change = float(np.median(col_effects))
        col_effects -= change
        overall += change
        col_change = np.nanmedian(residual, axis=0)
        residual -= col_change[None, :]
        col_effects += col_change
        change = float(np.median(row_effects))
        row_effects -= change
        overall += change
        new_sum = float(np.nansum(np.abs(residual)))
        if new_sum == 0 or abs(new_sum - old_sum) < eps * new_sum:
            converged = True
            break
        old_sum = new_sum
    return MedianPolishResult(overall + row_effects, residual, row_effects, col_effects, overall, iteration, converged)


def prepare_log_abundances(table: pd.DataFrame, *, normalization: Literal["equalizeMedians", "none"] = "equalizeMedians") -> pd.DataFrame:
    """Version-mapped log/median/single-fraction clip stage, including missing masks.

    The integrated path selects its missing policy explicitly; this primitive
    preserves missing values and never imputes them.
    """
    _require_columns(table, ["Run", "Intensity"], "Feature intensity table")
    _require_light_channel(table)
    if normalization not in {"equalizeMedians", "none"}:
        raise UnsupportedProteomicsDesign("Only median or no normalization is implemented.")
    if "Fraction" in table and table["Fraction"].nunique(dropna=False) != 1:
        raise PendingProteomicsBranch("Multi-fraction normalization and merging remain outside this stage subset.")
    output = table.copy(deep=True)
    output["OriginalIntensity"] = _intensities(output["Intensity"])
    output["Intensity"] = output["OriginalIntensity"].mask(output["OriginalIntensity"].lt(1), 1)
    output["Log2Intensity"] = np.log2(output["Intensity"])
    output["ABUNDANCE"] = output["Log2Intensity"]
    if normalization == "equalizeMedians":
        medians = output.groupby("Run")["ABUNDANCE"].median()
        row_medians = output["Run"].map(medians)
        pool = row_medians.dropna().to_numpy()
        if not len(pool):
            raise ValueError("No observed run median is available for normalization.")
        center = float(np.median(pool))
        output["NormalizationOffset"] = output["Run"].map(center - medians)
        output["ABUNDANCE"] += output["NormalizationOffset"]
    else:
        output["NormalizationOffset"] = 0.0
    output["ABUNDANCE"] = output["ABUNDANCE"].clip(lower=0)
    output.loc[output["Intensity"].eq(1), "ABUNDANCE"] = 0.0
    return output


def prepare_censored_features(table: pd.DataFrame, *, censored_symbol: Literal["NA", "0"] = "NA",
                              max_quantile: float | None = 0.999) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Version-mapped 4.0.1 censor eligibility/bounds; solver evidence remains V1."""
    _require_columns(table, ["ProteinName", "FeatureIdentity", "Run", "Intensity", "ABUNDANCE"], "Prepared feature table")
    _require_light_channel(table)
    if censored_symbol not in {"NA", "0"}:
        raise ValueError("Censored symbol must be explicitly NA or 0.")
    output = table.copy(deep=True)
    abundance = pd.to_numeric(output["ABUNDANCE"], errors="raise").astype(float)
    intensity = _intensities(output["Intensity"])
    if np.isinf(abundance.dropna()).any():
        raise ValueError("Prepared log abundance must be finite or NA.")
    if max_quantile is not None:
        if not 0.75 < max_quantile <= 1:
            raise ValueError("Censor quantile must exceed 0.75 and be at most one.")
        pool = abundance.loc[intensity.notna() & intensity.gt(1)].dropna().to_numpy()
        if not len(pool):
            raise ValueError("Cannot derive a censor cutoff from an empty observed-intensity pool.")
        quantiles = np.quantile(pool, [0.01, 0.25, 0.5, 0.75, max_quantile], method="linear")
        iqr = float(quantiles[3] - quantiles[1])
        if iqr <= 0:
            raise ValueError("Zero-IQR censor cutoff is undefined in the selected original operation order.")
        cutoff = float(quantiles[1] - (quantiles[4] - quantiles[3]) / iqr * iqr)
        censored = intensity.notna() & abundance.lt(cutoff)
        if censored_symbol == "NA":
            censored |= intensity.isna()
        elif cutoff <= 0:
            censored |= abundance.notna() & abundance.le(0)
    else:
        cutoff, quantiles = None, None
        censored = abundance.isna() if censored_symbol == "NA" else intensity.notna() & (intensity.eq(1) | abundance.le(0))
    output["censored"] = censored
    output["cen"] = (~censored).astype(int)
    output["newABUNDANCE"] = abundance.mask(censored, np.nan if censored_symbol == "NA" else 0.0)
    nonmissing = output["newABUNDANCE"].notna()
    if censored_symbol == "0":
        nonmissing &= output["newABUNDANCE"].ne(0)
    feature_keys = ["ProteinName", "FeatureIdentity"]
    output["nonmissing"] = nonmissing
    output["n_obs"] = output.groupby(feature_keys, dropna=False)["nonmissing"].transform("sum")
    output["nonmissing"] &= output["n_obs"].gt(1)
    output["n_obs_run"] = output.groupby(["ProteinName", "Run"])["nonmissing"].transform("sum")
    output["total_features"] = output.groupby("ProteinName")["FeatureIdentity"].transform("nunique")
    output["prop_features"] = output["n_obs_run"] / output["total_features"]
    output["ABUNDANCE_cut"] = np.nan
    eligible = output["n_obs"].gt(1) & output["n_obs_run"].gt(0)
    for _, group in output.loc[eligible].groupby(feature_keys, sort=False, dropna=False):
        observed = group.loc[group["nonmissing"], "newABUNDANCE"]
        if len(observed):
            output.loc[group.index, "ABUNDANCE_cut"] = 0.99 * float(observed.min())
    replace = censored & eligible & output["ABUNDANCE_cut"].notna()
    if censored_symbol == "0":
        replace &= output["newABUNDANCE"].eq(0)
    output.loc[replace, "newABUNDANCE"] = output.loc[replace, "ABUNDANCE_cut"]
    return output, {"cutoff": cutoff, "quantiles": None if quantiles is None else quantiles.tolist(),
                    "validation_level": "V1", "execution_scope": "candidate_only", "bound_scale": "log2 abundance"}


def gaussian_left_censored_objective(parameters: np.ndarray, design: np.ndarray, values: np.ndarray,
                                      observed: np.ndarray) -> tuple[float, np.ndarray]:
    """Gaussian left-censored negative log likelihood and analytic gradient."""
    beta, log_scale = parameters[:-1], float(parameters[-1])
    scale = np.exp(log_scale)
    z = (values - design @ beta) / scale
    likelihood = np.empty(len(values))
    likelihood[observed] = -0.5 * z[observed] ** 2 - log_scale - 0.5 * np.log(2 * np.pi)
    likelihood[~observed] = special.log_ndtr(z[~observed])
    location_gradient = -z[observed] / scale @ design[observed]
    scale_gradient = np.sum(1 - z[observed] ** 2)
    if (~observed).any():
        censored_z = z[~observed]
        mills = np.exp(-0.5 * censored_z ** 2 - 0.5 * np.log(2 * np.pi) - special.log_ndtr(censored_z))
        location_gradient += (mills / scale) @ design[~observed]
        scale_gradient += np.sum(mills * censored_z)
    return -float(likelihood.sum()), np.r_[location_gradient, scale_gradient]


def gaussian_left_censored_information(parameters: np.ndarray, design: np.ndarray,
                                        values: np.ndarray, observed: np.ndarray) -> np.ndarray:
    """Observed beta/log-scale information, the Hessian of the same Gaussian NLL.

    The cross terms include differentiation of the censoring Mills ratio. This
    is observed information, rather than Fisher information or an optimizer's
    approximate inverse Hessian.
    """
    scale = np.exp(parameters[-1])
    z = (values - design @ parameters[:-1]) / scale
    weights, cross, last = np.zeros(len(values)), np.zeros(len(values)), np.zeros(len(values))
    weights[observed] = 1 / scale**2
    cross[observed] = 2 * z[observed] / scale
    last[observed] = 2 * z[observed]**2
    censored_z = z[~observed]
    mills = np.exp(-0.5 * censored_z**2 - 0.5 * np.log(2 * np.pi) - special.log_ndtr(censored_z))
    weights[~observed] = mills * (censored_z + mills) / scale**2
    cross[~observed] = mills * (censored_z * (censored_z + mills) - 1) / scale
    last[~observed] = mills * censored_z * (censored_z * (censored_z + mills) - 1)
    information = np.zeros((design.shape[1] + 1, design.shape[1] + 1))
    information[:-1, :-1] = design.T @ (weights[:, None] * design)
    information[:-1, -1] = design.T @ cross
    information[-1, :-1] = information[:-1, -1]
    information[-1, -1] = last.sum()
    return information


def fit_gaussian_left_censored_candidate(values: np.ndarray, observed: np.ndarray,
                                         design: np.ndarray, *, cancel_event: Any = None,
                                         max_design_cells: int = 2_000_000) -> GaussianAFTCandidate:
    """Develop the AFT likelihood without claiming survival::survreg equivalence."""
    _cancel(cancel_event)
    original_mask = np.asarray(observed)
    if not np.isin(original_mask, [False, True, 0, 1]).all():
        raise ValueError("AFT observed flags must be explicit boolean or zero/one values.")
    y, x, mask = np.asarray(values, dtype=float), np.asarray(design, dtype=float), original_mask.astype(bool)
    if y.ndim != 1 or mask.shape != y.shape or x.ndim != 2 or x.shape[0] != len(y) or not np.isfinite(y).all() or not np.isfinite(x).all():
        raise ValueError("AFT requires matching finite values/censor bounds, observation flags and an explicit design.")
    if x.size > max_design_cells or x.shape[1] > 256:
        raise ValueError("AFT factor design exceeds the declared 256-parameter/design-cell resource budget.")
    if x.shape[1] == 0 or mask.sum() <= x.shape[1] or np.linalg.matrix_rank(x[mask]) != x.shape[1]:
        raise ValueError("The observed AFT design is rank deficient or lacks residual scale information.")
    initial_beta = np.linalg.lstsq(x[mask], y[mask], rcond=None)[0]
    initial_scale = float(np.sqrt(np.mean((y[mask] - x[mask] @ initial_beta) ** 2)))
    if initial_scale < 1e-8:
        raise ValueError("Observed AFT scale is zero; the candidate cannot certify this fit.")
    def objective(parameters: np.ndarray) -> tuple[float, np.ndarray]:
        _cancel(cancel_event)
        return gaussian_left_censored_objective(parameters, x, y, mask)
    fit = optimize.minimize(objective, np.r_[initial_beta, np.log(initial_scale)], jac=True,
        method="L-BFGS-B", bounds=[(None, None)] * x.shape[1] + [(-20, 20)],
        options={"ftol": 1e-13, "gtol": 1e-8, "maxiter": 2000})
    _cancel(cancel_event)
    if not fit.success or not np.isfinite(fit.fun) or not np.isfinite(fit.x).all() or abs(fit.x[-1]) >= 19.999:
        raise ValueError("Gaussian AFT candidate did not achieve an interior converged fit; no imputation fallback.")
    # Relative objective reduction can stop L-BFGS-B before stationarity in
    # multi-factor fits. Refine its interior candidate using the exact observed
    # information and monotone backtracking, without changing the likelihood.
    parameters = fit.x.copy()
    refinements = 0
    for _ in range(25):
        _cancel(cancel_event)
        loss, score = objective(parameters)
        if not np.isfinite(score).all() or not np.isfinite(loss):
            raise ValueError("Gaussian AFT score is nonfinite; no imputation fallback.")
        if np.max(np.abs(score)) <= 1e-8:
            break
        information = gaussian_left_censored_information(parameters, x, y, mask)
        try:
            factor = linalg.cho_factor(information, lower=True, check_finite=True)
            direction = linalg.cho_solve(factor, score)
        except (linalg.LinAlgError, ValueError) as error:
            raise ValueError("Gaussian AFT observed information is not positive finite; no imputation fallback.") from error
        accepted = False
        for halving in range(32):
            _cancel(cancel_event)
            candidate = parameters - direction * 2.0**(-halving)
            if np.isfinite(candidate).all() and abs(candidate[-1]) < 19.999:
                candidate_loss, _ = objective(candidate)
                if np.isfinite(candidate_loss) and candidate_loss <= loss:
                    parameters = candidate
                    refinements += 1
                    accepted = True
                    break
        if not accepted:
            raise ValueError("Gaussian AFT refinement has no monotone interior step; no imputation fallback.")
    loss, score = objective(parameters)
    if not np.isfinite(loss) or not np.isfinite(score).all() or np.max(np.abs(score)) > 1e-8 or abs(parameters[-1]) >= 19.999:
        raise ValueError("Gaussian AFT candidate did not achieve an interior stationary fit; no imputation fallback.")
    information = gaussian_left_censored_information(parameters, x, y, mask)
    try:
        factor = linalg.cho_factor(information, lower=True, check_finite=True)
        covariance = linalg.cho_solve(factor, np.eye(len(parameters)))
        linalg.cholesky(covariance, lower=True, check_finite=True)
    except (linalg.LinAlgError, ValueError) as error:
        raise ValueError("Gaussian AFT observed information/covariance is not positive finite; no imputation fallback.") from error
    return GaussianAFTCandidate(parameters[:-1].copy(), float(np.exp(parameters[-1])), x @ parameters[:-1],
        float(loss), int(fit.nit) + refinements, float(np.max(np.abs(score))), information, covariance, refinements)


def benjamini_hochberg(pvalues: np.ndarray) -> np.ndarray:
    """R-compatible BH family length includes NA entries, preserving their mask."""
    p = np.asarray(pvalues, dtype=float)
    if p.ndim != 1 or np.isinf(p).any() or ((p[np.isfinite(p)] < 0) | (p[np.isfinite(p)] > 1)).any():
        raise ValueError("P-values must be a one-dimensional zero-to-one or NA family.")
    result = np.full(p.shape, np.nan)
    valid = np.flatnonzero(np.isfinite(p))
    order = valid[np.argsort(p[valid], kind="stable")]
    if len(order):
        adjusted = p[order] * len(p) / np.arange(1, len(order) + 1)
        result[order] = np.minimum(1, np.minimum.accumulate(adjusted[::-1])[::-1])
    return result


def _contrasts(contrasts: Mapping[str, Mapping[str, float]], groups: list[str]) -> dict[str, np.ndarray]:
    if not contrasts:
        raise ValueError("At least one explicitly named contrast is required.")
    output = {}
    for label, weights in contrasts.items():
        if not isinstance(label, str) or not label.strip() or set(weights) != set(groups):
            raise ValueError("Each named contrast must map every declared condition exactly once.")
        values = np.array([weights[x] for x in groups], dtype=float)
        if not np.isfinite(values).all() or not np.any(values) or abs(float(values.sum())) > 1e-12:
            raise UnsupportedProteomicsDesign("Only finite nonzero zero-sum group contrasts are supported.")
        output[label] = values
    return output


def gaussian_reml_objective(ratios: np.ndarray, design: np.ndarray, values: np.ndarray,
                            kernels: list[np.ndarray]) -> tuple[float, np.ndarray]:
    """Profile sigma_e^2 out of the restricted Gaussian log likelihood.

    W=I+sum(theta_k Z_k Z_k'), sigma_e^2=y'Py/(N-rank(X)).
    This is the explicit source random-intercept model, not default MixedLM
    inference. Omitting log|X'W^-1X| would instead optimize ordinary ML.
    """
    x, y = np.asarray(design, float), np.asarray(values, float)
    if x.ndim != 2 or y.ndim != 1 or len(y) != len(x) or not np.isfinite(x).all() or not np.isfinite(y).all():
        raise ValueError("REML objective requires matching finite explicit design and values.")
    theta = np.asarray(ratios, float)
    if theta.shape != (len(kernels),) or not np.isfinite(theta).all() or (theta < 0).any():
        raise ValueError("Variance ratios must be finite nonnegative values for every declared kernel.")
    w = np.eye(len(y))
    for ratio, kernel in zip(theta, kernels):
        w += ratio * kernel
    cw = linalg.cho_factor(w, lower=True, check_finite=False)
    wx = linalg.cho_solve(cw, x, check_finite=False)
    wy = linalg.cho_solve(cw, y, check_finite=False)
    info = x.T @ wx
    ci = linalg.cho_factor(info, lower=True, check_finite=False)
    covariance = linalg.cho_solve(ci, np.eye(x.shape[1]), check_finite=False)
    beta = covariance @ (x.T @ wy)
    wr = wy - wx @ beta
    q = float((y - x @ beta) @ wr)
    df = len(y) - x.shape[1]
    if q <= np.finfo(float).eps * max(1., float(y @ y)) or df <= 0:
        raise ValueError("Gaussian REML lacks positive residual scale information.")
    determinant = 2 * (np.log(np.diag(cw[0])).sum() + np.log(np.diag(ci[0])).sum())
    objective = float(determinant + df * (np.log(q / df) + 1 + np.log(2 * np.pi))) / 2
    wi = linalg.cho_solve(cw, np.eye(len(y)), check_finite=False)
    projection = wi - wx @ covariance @ wx.T
    gradient = np.array([(np.einsum("ij,ji->", projection, k) - df * (wr @ k @ wr) / q) / 2 for k in kernels])
    return objective, gradient


def fit_gaussian_reml(design: np.ndarray, values: np.ndarray, kernels: list[np.ndarray], *,
                      cancel_event: Any = None, max_runs: int = 256) -> dict[str, Any]:
    """Bounded, multistart/variance-face profiled REML; explicit convergence.

    Boundary models are fitted as separate zero-variance faces, including the
    residual-only face. Fixed-effect covariance is always refitted on that face.
    """
    _cancel(cancel_event)
    if not isinstance(max_runs, int) or isinstance(max_runs, bool) or not 4 <= max_runs <= 1024:
        raise ValueError("REML run budget must be an integer between 4 and 1024.")
    x, y = np.asarray(design, float), np.asarray(values, float)
    if x.ndim != 2 or y.ndim != 1 or len(y) != len(x) or not 2 <= len(y) <= max_runs or not 1 <= len(kernels) <= 2:
        raise ValueError("REML requires a bounded declared design with one or two random-intercept terms.")
    if not np.isfinite(x).all() or not np.isfinite(y).all() or np.linalg.matrix_rank(x) != x.shape[1] or len(y) <= x.shape[1]:
        raise ValueError("REML fixed design is rank deficient or has no residual degrees of freedom.")
    for kernel in kernels:
        if kernel.shape != (len(y), len(y)) or not np.isfinite(kernel).all() or not np.allclose(kernel, kernel.T):
            raise ValueError("Random-intercept kernels must be finite symmetric run-by-run matrices.")
        if np.linalg.eigvalsh(kernel).min() < -1e-8:
            raise ValueError("Random-intercept covariance kernels must be positive semidefinite.")
    ols_beta = np.linalg.lstsq(x, y, rcond=None)[0]
    # Centering leaves the REML objective/variance estimates invariant and avoids
    # cancellation between large baseline log abundances and their fitted means.
    centered = y - x @ ols_beta
    if centered @ centered <= np.finfo(float).eps * max(1., float(y @ y)):
        raise ValueError("Gaussian REML has zero residual variation; this protein is non-estimable.")
    residual_projection = np.eye(len(y)) - x @ np.linalg.pinv(x)
    projected = np.column_stack([(residual_projection @ k @ residual_projection).ravel() for k in kernels])
    if np.linalg.matrix_rank(np.column_stack([projected, residual_projection.ravel()])) != len(kernels) + 1:
        raise ValueError("Random variance components are not identifiable in the declared observed design.")
    attempts, candidates = [], []
    k = len(kernels)
    for face in range(1 << k):
        active = [j for j in range(k) if face & (1 << j)]
        def objective(parameters: np.ndarray) -> tuple[float, np.ndarray]:
            _cancel(cancel_event)
            theta = np.zeros(k)
            theta[active] = parameters
            value, gradient = gaussian_reml_objective(theta, x, centered, kernels)
            return value, gradient[active]
        if not active:
            value, gradient = gaussian_reml_objective(np.zeros(k), x, centered, kernels)
            attempts.append({"face": face, "success": True, "iterations": 0})
            candidates.append((value, np.zeros(k), gradient, 0))
            continue
        for initial in (0.1, 1., 10.):
            fit = optimize.minimize(objective, np.full(len(active), initial), jac=True, method="L-BFGS-B",
                bounds=[(0., 1e10)] * len(active), options={"ftol": 1e-13, "gtol": 1e-8, "maxiter": 1000})
            theta = np.zeros(k)
            theta[active] = fit.x
            value, score = gaussian_reml_objective(theta, x, centered, kernels)
            projected_score = np.where(theta <= 1e-8, np.minimum(score, 0), score)
            valid = bool(fit.success and np.isfinite(value) and np.max(np.abs(projected_score)) <= 2e-5 and (theta < 9.999e9).all())
            attempts.append({"face": face, "success": valid, "iterations": int(fit.nit), "message": str(fit.message)})
            if valid:
                candidates.append((value, theta, score, int(fit.nit)))
    # The zero face is a valid optimum only if inward variance derivatives are
    # nonnegative; never use it as a generic optimizer-failure fallback.
    candidates = [c for c in candidates if np.max(np.abs(np.where(c[1] <= 1e-8, np.minimum(c[2], 0), c[2]))) <= 2e-5]
    if not candidates:
        raise ValueError("Profiled Gaussian REML did not converge; no OLS or variance-truncation fallback.")
    value, theta, score, iterations = min(candidates, key=lambda c: c[0])
    _cancel(cancel_event)
    w = np.eye(len(y)) + sum((ratio * kernel for ratio, kernel in zip(theta, kernels)), start=np.zeros((len(y), len(y))))
    cw = linalg.cho_factor(w, lower=True, check_finite=False)
    wx = linalg.cho_solve(cw, x, check_finite=False)
    info_inverse = np.linalg.inv(x.T @ wx)
    beta = info_inverse @ (wx.T @ centered)
    residual = centered - x @ beta
    scale = float(residual @ linalg.cho_solve(cw, residual, check_finite=False) / (len(y) - x.shape[1]))
    return {"coefficients": beta + ols_beta, "covariance": scale * info_inverse,
            "residual_variance": scale, "random_variances": scale * theta, "variance_ratios": theta,
            "boundary": theta <= 1e-8, "converged": True, "iterations": iterations,
            "negative_restricted_log_likelihood": value, "projected_score_max": float(np.max(np.abs(np.where(theta <= 1e-8, np.minimum(score, 0), score)))),
            "optimizer_attempts": attempts, "fixed_rank": x.shape[1], "fit_method": "profiled Gaussian REML; scipy L-BFGS-B and explicit variance faces"}


def fit_protein_model(summaries: pd.DataFrame, groups: list[str], *, design: str = "independent",
                       has_technical_repeats: bool = False, cancel_event: Any = None,
                       max_model_runs: int = 256, sample_scope: str = "biological_research") -> dict[str, Any]:
    """Fit the explicitly selected original model without redetecting missing runs."""
    _require_columns(summaries, ["Run", "Condition", "BioReplicate", "LogIntensities"], "Protein summaries")
    if len(groups) < 2 or len(set(groups)) != len(groups) or design not in {"independent", "paired", "time_course"}:
        raise ValueError("A model requires unique conditions and an explicit supported design.")
    if summaries.Run.duplicated().any() or summaries.empty or len(summaries) > max_model_runs:
        raise ValueError("Protein run summaries must be nonempty, unique and within the model run budget.")
    if set(summaries.Condition) != set(groups):
        raise ValueError("A contrast condition has no measured protein summary; no invented group effect.")
    y = summaries.LogIntensities.to_numpy(float)
    if not np.isfinite(y).all():
        raise ValueError("Non-finite summaries cannot enter an observed-data model.")
    if sample_scope not in {"biological_research", "controlled_mixture_validation"}:
        raise ValueError("Choose an explicit supported sample scope.")
    mixture = sample_scope == "controlled_mixture_validation"
    if mixture and (design != "independent" or not summaries.groupby("Condition").BioReplicate.nunique().eq(1).all()
                    or summaries.groupby("Condition").size().lt(2).any()):
        raise ValueError("Controlled-mixture summaries require one distinct source and at least two injections per condition.")
    if not mixture and summaries.groupby("Condition").BioReplicate.nunique().lt(2).any():
        raise ValueError("Observed summaries lack two biological subjects per condition.")
    if design != "independent":
        edges = summaries.groupby("BioReplicate").Condition.apply(set)
        connected = {groups[0]}
        while True:
            expanded = connected.union(*(edge for edge in edges if edge & connected))
            if expanded == connected:
                break
            connected = expanded
        if connected != set(groups):
            raise ValueError("Observed paired-condition graph is disconnected; no subject-dropping model fallback.")
    x = np.column_stack([summaries.Condition.eq(g).to_numpy(float) for g in groups])
    subject = summaries.BioReplicate.to_numpy()
    z = np.column_stack([subject == s for s in sorted(set(subject))]).astype(float)
    source_df_design = x
    kernels, names = [], []
    if not mixture and (design != "independent" or has_technical_repeats):
        kernels.append(z @ z.T)
        names.append("subject")
        source_df_design = np.column_stack([x, z])
    if design != "independent" and has_technical_repeats:
        cells = list(zip(summaries.Condition, summaries.BioReplicate))
        levels = sorted(set(cells))
        cell = np.column_stack([[value == level for value in cells] for level in levels]).astype(float)
        kernels.append(cell @ cell.T)
        names.append("group_subject")
        source_df_design = np.column_stack([x, z, cell])
    df_rank = int(np.linalg.matrix_rank(source_df_design))
    df = len(y) - df_rank
    if df <= 0:
        raise ValueError("The original fixed GROUP/SUBJECT design has no positive contrast residual DF.")
    if kernels:
        result = fit_gaussian_reml(x, y, kernels, cancel_event=cancel_event, max_runs=max_model_runs)
        beta, covariance = result.pop("coefficients"), result.pop("covariance")
        random = dict(zip(names, result["random_variances"]))
        formula = "ABUNDANCE ~ GROUP + (1|SUBJECT)" + (" + (1|GROUP:SUBJECT)" if len(names) == 2 else "")
    else:
        _cancel(cancel_event)
        beta = np.linalg.lstsq(x, y, rcond=None)[0]
        residual = y - x @ beta
        variance = float(residual @ residual / df)
        covariance = variance * np.linalg.inv(x.T @ x)
        random, formula = {}, "ABUNDANCE ~ GROUP"
        result = {"residual_variance": variance, "converged": True, "fixed_rank": len(groups), "fit_method": "OLS"}
    result.update({"formula": formula, "group_order": groups, "group_means": beta,
        "group_mean_covariance": covariance, "random_variance_components": random,
        "subject_variance": float(random.get("subject", 0.)), "group_subject_variance": float(random.get("group_subject", 0.)),
        "subject_variance_boundary": float(random.get("subject", 0.)) == 0,
        "DF": df, "DF_design_rank": df_rank, "DF_rule": "N - rank(lm GROUP" + (" + SUBJECT" if kernels else "") + (" + GROUP:SUBJECT" if len(kernels) == 2 else "") + ")",
        "biological_subjects": None if mixture else len(set(subject)),
        "source_label_count": len(set(subject)),
        "controlled_mixtures": len(groups) if mixture else None,
        "runs": len(y), "design": design,
        "has_technical_repeats": has_technical_repeats, "sample_scope": sample_scope,
        "inference_scope": "technical controlled mixture only" if mixture else "declared biological study",
        "validation_level": "V1", "original_model_oracle": "pending"})
    return result


def fit_independent_protein(summaries: pd.DataFrame, groups: list[str], *, repeats: int) -> dict[str, Any]:
    """Group means and declared independent LM/balanced subject-REML covariance."""
    _require_columns(summaries, ["Condition", "BioReplicate", "Run", "LogIntensities"], "Protein summaries")
    if len(groups) < 2 or len(set(groups)) != len(groups):
        raise ValueError("Group identities must be unique and describe at least two conditions.")
    _, branch, inferred = _validate_independent_annotation(summaries)
    if inferred != repeats or set(summaries["Condition"]) != set(groups):
        raise ValueError("A protein cannot change the declared subject/run design or condition family.")
    if repeats == 0:
        result = fit_protein_model(summaries, groups, has_technical_repeats=True)
        result.update({"branch": branch, "technical_repeats": "unbalanced"})
        return result
    if summaries["Run"].duplicated().any():
        raise ValueError("One protein summary is required per physical run.")
    values = summaries["LogIntensities"].to_numpy(dtype=float)
    if not np.isfinite(values).all():
        raise PendingProteomicsBranch("Missing run summaries cannot silently change the protein model.")
    means = summaries.groupby("Condition")["LogIntensities"].mean().reindex(groups)
    subject_counts = summaries[["Condition", "BioReplicate"]].drop_duplicates().groupby("Condition").size().reindex(groups)
    n, b, g = len(summaries), int(subject_counts.sum()), len(groups)
    if repeats == 1:
        residual = values - summaries["Condition"].map(means).to_numpy()
        df = n - g
        residual_var = float(residual @ residual / df)
        subject_var = 0.0
        boundary = False
        model = "ABUNDANCE ~ GROUP"
    else:
        subject_means = summaries.groupby(["Condition", "BioReplicate"])["LogIntensities"].mean()
        keys = list(zip(summaries["Condition"], summaries["BioReplicate"]))
        within = values - np.array([subject_means[x] for x in keys])
        ss_w = float(within @ within)
        between = np.array([value - means[condition] for (condition, _), value in subject_means.items()])
        ss_b = float(repeats * (between @ between))
        residual_var = ss_w / (b * (repeats - 1))
        subject_var = (ss_b / (b - g) - residual_var) / repeats
        boundary = subject_var <= 0
        if boundary:
            subject_var = 0.0
            residual_var = (ss_w + ss_b) / (n - g)
        df = n - b  # Selected MSstats lm(GROUP + SUBJECT) residual DF.
        model = "ABUNDANCE ~ GROUP + (1|SUBJECT)"
    variance_mean = (subject_var + residual_var / repeats) / subject_counts.to_numpy(dtype=float)
    if df <= 0 or not np.isfinite(variance_mean).all():
        raise ValueError("The declared independent model lacks a finite residual variance/DF.")
    return {"branch": branch, "formula": model, "group_order": groups, "group_means": means.to_numpy(),
            "group_mean_covariance": np.diag(variance_mean), "residual_variance": residual_var,
            "subject_variance": subject_var, "subject_variance_boundary": boundary, "DF": df,
            "biological_subjects": b, "technical_repeats": repeats, "runs": n,
            "validation_level": "V1", "original_model_oracle": "pending",
            "fit_method": "OLS" if repeats == 1 else "derived balanced Gaussian REML"}


def _balance_feature_family(features: pd.DataFrame, annotation: pd.DataFrame) -> pd.DataFrame:
    """Add unmeasured cells as NA with explicit provenance, never as zeros."""
    identities = features[["ProteinName", *FEATURE_COLUMNS, "FeatureIdentity", "IsotopeLabelType"]].drop_duplicates()
    if len(identities) * len(annotation) > MAX_BALANCED_CELLS:
        raise ValueError("Balancing the feature/run family exceeds the two-million-cell budget.")
    grid = identities.merge(annotation, how="cross")
    key = ["ProteinName", "FeatureIdentity", "Run"]
    measured = [x for x in features if x not in grid or x in key]
    grid = grid.merge(features[measured], on=key, how="left", validate="one_to_one", indicator=True)
    if "MeasurementOrigin" not in grid:
        grid["MeasurementOrigin"] = "declared_measurement"
    grid.loc[grid._merge.eq("left_only"), "MeasurementOrigin"] = "balanced_missing"
    return grid.drop(columns="_merge")


def _prepare_observed_features(features: pd.DataFrame) -> pd.DataFrame:
    output = features.copy()
    output["newABUNDANCE"] = output.ABUNDANCE
    output["censored"] = False
    output["cen"] = 1
    output["nonmissing"] = output.newABUNDANCE.notna() & output.newABUNDANCE.ne(0)
    output["n_obs"] = output.groupby(["ProteinName", "FeatureIdentity"], dropna=False).nonmissing.transform("sum")
    output["nonmissing"] &= output.n_obs.gt(1)
    output["n_obs_run"] = output.groupby(["ProteinName", "Run"]).nonmissing.transform("sum")
    output["total_features"] = output.groupby("ProteinName").FeatureIdentity.transform("nunique")
    output["prop_features"] = output.n_obs_run / output.total_features
    return output


def _aft_design(block: pd.DataFrame, options: ProteomicsStatisticsOptions) -> tuple[np.ndarray, list[str], str]:
    """R treatment coding: intercept, FEATURE then RUN, or RUN fallback."""
    finite = np.isfinite(block.newABUNDANCE.to_numpy(float))
    runs = sorted(block.loc[finite, "Run"].unique())
    features = sorted(block.loc[finite, "FeatureIdentity"].unique(), key=repr)
    if not runs or not features:
        raise ValueError("AFT has no finite observed values/censor bounds.")
    include_features = len(features) > 1 and finite.sum() >= len(features) + len(runs) - 1
    parameter_count = len(runs) + (len(features) - 1 if include_features else 0)
    if parameter_count > 256 or len(block) * parameter_count > options.max_design_cells:
        raise ValueError("AFT factor design exceeds the declared 256-parameter/design-cell resource budget.")
    columns, names = [np.ones(len(block))], ["Intercept"]
    if include_features:
        for value in features[1:]:
            columns.append(block.FeatureIdentity.map(lambda x: x == value).to_numpy(float))
            names.append("FEATURE:" + repr(value))
    for run in runs[1:]:
        columns.append(block.Run.eq(run).to_numpy(float))
        names.append("RUN:" + run)
    return np.column_stack(columns), names, "FEATURE + RUN" if include_features else "RUN"


def _summarize_missing_protein(block: pd.DataFrame, annotation: pd.DataFrame,
                                options: ProteomicsStatisticsOptions, guard: Any) -> tuple[list[dict[str, Any]], dict[str, Any], pd.DataFrame]:
    """Eligibility -> author AFT response predictions -> TMP; no whole-run fill."""
    eligible = block.n_obs.gt(1) & block.n_obs_run.gt(0)
    selected = block.loc[eligible].copy()
    diagnostics: dict[str, Any] = {"single_feature": False, "eligible_cells": len(selected), "total_cells": len(block),
        "removed_features": [repr(v) for v in block.loc[block.n_obs.le(1), "FeatureIdentity"].drop_duplicates()],
        "wholly_unmeasured_runs": sorted(block.loc[block.n_obs_run.eq(0), "Run"].unique()),
        "AFT": None, "validation_level": "V1"}
    block = block.copy()
    block["predicted"] = np.nan
    block["Imputed"] = False
    if selected.empty:
        diagnostics["failure"] = "no_eligible_feature_or_run"
        return [], diagnostics, block
    if options.missing_policy == "censored_aft" and selected.censored.any():
        x, names, formula = _aft_design(selected, options)
        finite = np.isfinite(selected.newABUNDANCE.to_numpy(float))
        fit = fit_gaussian_left_censored_candidate(selected.loc[finite, "newABUNDANCE"].to_numpy(float),
            selected.loc[finite, "cen"].to_numpy(int), x[finite], cancel_event=guard,
            max_design_cells=options.max_design_cells)
        predicted = x @ fit.coefficients
        replace = selected.censored.to_numpy(bool)
        selected.loc[replace, "newABUNDANCE"] = predicted[replace]
        block.loc[selected.index[replace], "predicted"] = predicted[replace]
        block.loc[selected.index[replace], "Imputed"] = True
        block.loc[selected.index, "newABUNDANCE"] = selected.newABUNDANCE
        diagnostics["AFT"] = {"formula": formula, "coefficient_names": names, "coefficients": fit.coefficients.tolist(),
            "scale": fit.scale, "negative_log_likelihood": fit.negative_log_likelihood, "iterations": fit.iterations,
            "score_max": fit.score_max, "refinement_iterations": fit.refinement_iterations,
            "stationary_score_tolerance": 1e-8, "converged": True, "finite_likelihood_rows": int(finite.sum()),
            "observed_rows": int(selected.loc[finite, "cen"].sum()), "censored_rows": int((selected.loc[finite, "cen"] == 0).sum()),
            "prediction_kind": "Gaussian location (survreg response), not truncated mean or sampled value",
            "original_survival_solver_oracle": "pending"}
    selected = selected.loc[selected.newABUNDANCE.notna()]
    if selected.empty:
        diagnostics["failure"] = "no_finite_summary_values"
        return [], diagnostics, block
    identities = sorted(selected.FeatureIdentity.unique(), key=repr)
    runs = sorted(selected.Run.unique())
    diagnostics["single_feature"] = len(identities) == 1
    if len(identities) == 1:
        abundance = selected.set_index("Run").loc[runs, "newABUNDANCE"].to_numpy(float)
        diagnostics.update({"iterations": 0, "converged": True})
    else:
        values = {(row.Run, row.FeatureIdentity): row.newABUNDANCE for row in selected.itertuples()}
        matrix = np.array([[values.get((run, identity), np.nan) for identity in identities] for run in runs])
        fit = median_polish(matrix, cancel_event=guard)
        abundance = fit.run_abundance
        diagnostics.update({"iterations": fit.iterations, "converged": fit.converged})
    rows = []
    for run, value in zip(runs, abundance):
        metadata = annotation.loc[annotation.Run.eq(run)].iloc[0].to_dict()
        run_block = block.loc[block.Run.eq(run)]
        measured = int((run_block.newABUNDANCE.notna() & ~run_block.censored & run_block.n_obs.gt(1) & run_block.n_obs_run.gt(0)).sum())
        total = int(run_block.total_features.iloc[0])
        rows.append({"ProteinName": str(block.ProteinName.iloc[0]), **metadata, "LogIntensities": float(value),
            "NumMeasuredFeature": measured, "NumImputedFeature": int(run_block.Imputed.sum()),
            "TotalFeature": total, "MissingPercentage": 1 - measured / total, "more50missing": measured / total <= 0.5})
    return rows, diagnostics, block


def analyze_feature_table(table: pd.DataFrame, contrasts: Mapping[str, Mapping[str, float]],
                          options: ProteomicsStatisticsOptions, *, cancel_event: Any = None,
                          progress_callback: Any = None, timeout_seconds: float = 600) -> ProteomicsStatisticsResult:
    """Source-mapped V1 pipeline; preserve missing cells and the declared design.

    Mathematical/analytic evidence is separate from original stagewise V2.
    Protein-local non-identifiability is reported without fabricated fill or
    discoveries; cancellation/resource failures abort the whole operation.
    """
    guard = _ExecutionGuard(cancel_event, timeout_seconds)
    _cancel(guard)
    def progress(stage: str, completed: int, total: int) -> None:
        _cancel(guard)
        if progress_callback is not None:
            progress_callback({"stage": stage, "completed": completed, "total": total})
        _cancel(guard)
    features = _validate_feature_table(table, options)
    annotation, branch, repeats = _validate_annotation(features, options)
    runs = list(annotation["Run"])
    if len(runs) > options.max_model_runs:
        raise ValueError("Physical run count exceeds the declared model run resource budget.")
    groups = sorted(annotation["Condition"].unique())
    comparison = _contrasts(contrasts, groups)
    counts = features.groupby("ProteinName")["FeatureIdentity"].nunique()
    expected = int(counts.sum()) * len(runs)
    if expected > MAX_BALANCED_CELLS:
        raise ValueError("Balancing the feature/run family exceeds the two-million-cell budget.")
    if options.missing_policy == "complete_only" and (len(features) != expected or features["Intensity"].isna().any() or features["Intensity"].le(1).any()):
        raise PendingProteomicsBranch("Missing, zero/one, or incomplete feature/run grids require the explicitly selected censoring/AFT or observed_only branch.")
    if options.missing_policy != "complete_only":
        features = _balance_feature_family(features, annotation)
    features = prepare_log_abundances(features, normalization=options.normalization)
    if options.missing_policy == "complete_only" and features["ABUNDANCE"].eq(0).any():
        raise PendingProteomicsBranch("Normalized zero-abundance cells are not eligible for the complete-grid subset.")
    censor_diagnostics = None
    if options.missing_policy == "censored_aft":
        features, censor_diagnostics = prepare_censored_features(features, censored_symbol=options.censored_symbol,
            max_quantile=options.max_censor_quantile)
        censor_diagnostics = {**censor_diagnostics, "execution_scope": "integrated V1; original survival oracle pending"}
    elif options.missing_policy == "observed_only":
        features = _prepare_observed_features(features)
    rows: list[dict[str, Any]] = []
    polish: dict[str, Any] = {}
    failures: dict[str, str] = {}
    processed = []
    blocks = list(features.groupby("ProteinName", sort=True))
    progress("summarization", 0, len(blocks))
    for index, (protein, block) in enumerate(blocks):
        _cancel(guard)
        if options.missing_policy != "complete_only":
            try:
                protein_rows, diagnostics, processed_block = _summarize_missing_protein(block, annotation, options, guard)
                rows.extend(protein_rows)
                polish[protein] = diagnostics
                if diagnostics.get("failure"):
                    failures[protein] = diagnostics["failure"]
                processed.append(processed_block)
            except (InterruptedError, TimeoutError):
                raise
            except ValueError as error:
                if "resource budget" in str(error):
                    raise
                failures[protein] = str(error)
                polish[protein] = {"failure": str(error), "validation_level": "V1", "no_imputation_fallback": True}
                processed.append(block)
        else:
            identities = list(block["FeatureIdentity"].drop_duplicates())
            if len(identities) == 1:
                abundance = block.set_index("Run").loc[runs, "ABUNDANCE"].to_numpy(dtype=float)
                polish[protein] = {"single_feature": True, "iterations": 0, "converged": True}
            else:
                keyed = {(row.Run, row.FeatureIdentity): row.ABUNDANCE for row in block.itertuples()}
                matrix = np.array([[keyed[(run, identity)] for identity in identities] for run in runs])
                fit = median_polish(matrix, cancel_event=guard)
                abundance = fit.run_abundance
                polish[protein] = {"single_feature": False, "iterations": fit.iterations, "converged": fit.converged}
            for metadata, value in zip(annotation.to_dict("records"), abundance):
                rows.append({"ProteinName": protein, **metadata, "LogIntensities": value,
                             "NumMeasuredFeature": len(identities), "NumImputedFeature": 0,
                             "TotalFeature": len(identities), "MissingPercentage": 0., "more50missing": False})
        progress("summarization", index + 1, len(blocks))
    if processed:
        features = pd.concat(processed).sort_index()
    summaries = pd.DataFrame(rows, columns=["ProteinName", *annotation.columns, "LogIntensities", "NumMeasuredFeature", "NumImputedFeature", "TotalFeature", "MissingPercentage", "more50missing"])
    fits: dict[str, dict[str, Any]] = {}
    contrast_rows = []
    has_technical = repeats != 1
    progress("group_comparison", 0, len(blocks))
    for index, (protein, _) in enumerate(blocks):
        _cancel(guard)
        block = summaries.loc[summaries.ProteinName.eq(protein)]
        fit = None
        if not block.empty:
            try:
                if options.sample_scope == "biological_research" and options.design == "independent" and len(block) == len(annotation) and repeats > 0:
                    fit = fit_independent_protein(block, groups, repeats=repeats)
                    fit.update({"converged": True, "design": "independent", "DF_rule": "N-G" if repeats == 1 else "N-rank(GROUP+SUBJECT)", "fixed_rank": len(groups)})
                else:
                    fit = fit_protein_model(block, groups, design=options.design, has_technical_repeats=has_technical,
                        cancel_event=guard, max_model_runs=options.max_model_runs, sample_scope=options.sample_scope)
                    fit["branch"] = branch
                fits[protein] = fit
            except (InterruptedError, TimeoutError):
                raise
            except ValueError as error:
                failures[protein] = str(error)
        if fit is None:
            fits[protein] = {"failure": failures.get(protein, "no_eligible_summary"), "converged": False,
                "formula": "declared source model; not replaced", "validation_level": "V1", "observed_runs": len(block),
                "declared_runs": len(annotation), "no_model_fallback": True}
        for label, weights in comparison.items():
            if fit is None:
                effect = se = t = p = width = df = np.nan
                issue = failures.get(protein, "no_eligible_summary")
            else:
                effect = float(weights @ fit["group_means"])
                variance = float(weights @ fit["group_mean_covariance"] @ weights)
                if variance < -1e-10:
                    raise ValueError("A contrast covariance is not positive semidefinite.")
                se = float(np.sqrt(max(0, variance)))
                df = fit["DF"]
                valid = se > 0
                t = effect / se if valid else np.nan
                p = float(2 * stats.t.sf(abs(t), df)) if valid else np.nan
                width = float(stats.t.ppf((1 + options.confidence_level) / 2, df) * se) if valid else np.nan
                issue = None if valid else "zero_variance_nonestimable"
            contrast_rows.append({"ProteinName": protein, "Label": label, "log2FC": effect, "SE": se,
                "Tvalue": t, "DF": df, "pvalue": p, "CI_lower": effect - width,
                "CI_upper": effect + width, "issue": issue, "family_member": not block.empty,
                "validation_level": "V1"})
        progress("group_comparison", index + 1, len(blocks))
    output = pd.DataFrame(contrast_rows)
    output["adj.pvalue"] = np.nan
    for _, block in output.loc[output.family_member].groupby("Label", sort=False):
        output.loc[block.index, "adj.pvalue"] = benjamini_hochberg(block["pvalue"].to_numpy())
    _cancel(guard)
    estimable = int(output.pvalue.notna().sum())
    feature_qc = []
    for run, block in features.groupby("Run", sort=True):
        metadata = annotation.loc[annotation.Run.eq(run)].iloc[0]
        raw = block.OriginalIntensity
        feature_qc.append({"Run": run, "Condition": metadata.Condition, "BioReplicate": metadata.BioReplicate,
            "feature_cells": len(block), "observed_input_cells": int(raw.notna().sum()),
            "missing_input_cells": int(raw.isna().sum()), "zero_or_low_input_cells": int(raw.le(1).sum()),
            "balanced_missing_cells": int(block.MeasurementOrigin.eq("balanced_missing").sum()) if "MeasurementOrigin" in block else 0,
            "censored_cells": int(block.censored.sum()) if "censored" in block else 0,
            "imputed_cells": int(block.Imputed.sum()) if "Imputed" in block else 0,
            "summarized_proteins": int(summaries.loc[summaries.Run.eq(run), "ProteinName"].nunique()),
            "missing_input_fraction": float(raw.isna().mean())})
    diagnostics = {"method_id": METHOD_ID, "implementation_version": IMPLEMENTATION_VERSION,
        "execution_state": "no_estimable_contrasts" if estimable == 0 else ("partial" if estimable < len(output) else "complete"),
        "estimable_contrasts": estimable, "requested_contrasts": len(output), "sample_scope": options.sample_scope,
        "validation_level": "V1", "original_version_oracle": "pending", "source_version": MSSTATS_VERSION,
        "source_commit": MSSTATS_COMMIT, "converter_version": CONVERTER_VERSION, "converter_commit": CONVERTER_COMMIT,
        "profile": options.profile, "normalization": options.normalization, "intensity_scale": "linear",
        "branch": branch, "design": options.design, "branch_status": dict(BRANCH_STATUS), "missing_policy": options.missing_policy,
        "censored_symbol": options.censored_symbol if options.missing_policy == "censored_aft" else None,
        "censoring": censor_diagnostics,
        "biological_subjects": None if options.sample_scope == "controlled_mixture_validation" else annotation["BioReplicate"].nunique(),
        "source_label_count": annotation["BioReplicate"].nunique(),
        "controlled_mixtures": len(groups) if options.sample_scope == "controlled_mixture_validation" else None,
        "runs": len(runs),
        "technical_repeats": repeats if repeats else "unbalanced", "contrast_family_size": int(output.loc[output.family_member, "ProteinName"].nunique()),
        "input_proteins": len(blocks), "unsummarizable_proteins_retained_as_NA_outside_BH": sorted(set(failures).difference(summaries.ProteinName)),
        "protein_failures": failures, "run_annotation": annotation.to_dict("records"),
        "feature_qc": feature_qc, "QC_scope": "measurement availability and declared run/subject structure; no inferred contamination or clinical threshold",
        "time_unit": options.time_unit, "time_model": "categorical GROUP; no continuous slope" if options.design == "time_course" else None,
        "median_polish": polish, "confidence_interval_provenance": "derived matching Student-t interval",
        "whole_missing_run_policy": "no fill; omit its summary without redetecting the global model branch",
        "missing_condition_boundary": "NA non-estimable; no upstream infinite effect/forced zero adjusted pvalue",
        "resource_limits": {"balanced_cells": MAX_BALANCED_CELLS, "model_runs": options.max_model_runs, "design_cells": options.max_design_cells, "aft_parameters": 256, "timeout_seconds": timeout_seconds, "hard_RSS_limit": False},
        "clinical_claim": False, "R_runtime_used": False}
    return ProteomicsStatisticsResult(features, summaries, output, fits, diagnostics)
