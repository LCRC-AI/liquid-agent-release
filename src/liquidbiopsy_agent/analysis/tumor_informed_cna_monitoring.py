"""Independent, bounded tumor-informed CNA research mathematics (V1).

Public equations: DOI10.1038/s44321-026-00399-4. No academic-only
informCNA implementation or SVM is imported, copied, or executed. Unknown
upstream defaults are explicit independent choices, not original conformity.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import time
from typing import Any, Literal
from uuid import uuid4

import numpy as np
from pydantic import Field, model_validator
from scipy.interpolate import BSpline
from scipy.stats import kendalltau, mannwhitneyu, norm, rankdata

from liquidbiopsy_agent.methods.contracts import ContractModel, SHA256, Text

METHOD_ID = "tumor_informed_cna_monitoring"
IMPLEMENTATION_VERSION = 1
VALIDATION_LEVEL = "V1"
LIMITS = [
    "Independent paper-derived mathematics; original normalization, segmentation, weighting and dilution oracle unavailable.",
    "Similarity is conditional on conserved patient-specific CNAs and the declared normalization reference.",
    "Scaled tumor fraction inherits the reference tumor-fraction estimate and linear-copy-signal assumptions.",
    "Eight descriptive significance features are not cancer probabilities or validated detection thresholds.",
    "Original SVM and training labels unavailable: ctDNA positivity and clinical limits of detection are withheld.",
    "Overlapping genomic bins and section p-values are dependent; descriptive tests are not independent clinical evidence.",
]


class CNAParameters(ContractModel):
    lasso_lambda: float = Field(ge=0, le=1e12)
    segmentation_penalty: float = Field(gt=0, le=1e12)
    segmentation_cost: Literal["independent_l2"] = "independent_l2"
    min_segment_bins: int = Field(default=10, ge=1, le=10000)
    breakpoint_jump: int = Field(default=10, ge=1, le=10000)
    normalization: Literal["neutral_anchor_robust_splines", "reviewed_log2_ratio"]
    count_pseudocount: float = Field(default=.5, gt=0, le=10)
    spline_internal_knots: int = Field(default=6, ge=0, le=20)
    spline_huber_delta: float = Field(default=1.345, gt=0, le=10)
    spline_iterations: int = Field(default=50, ge=2, le=200)
    spline_ridge: float = Field(default=1e-8, gt=0, le=1)
    weight_mode: Literal["unit", "supplied_reviewed", "independent_chromosome_segment_sd"] = "unit"
    weight_sd_ddof: Literal[0, 1] = 1
    absolute_cn_conversion: Literal["diploid_log2_ratio"] = "diploid_log2_ratio"
    within_vs_cross_alternative: Literal["greater", "less"] = "greater"
    significance_rank_split: Literal["strict_below_above_median"] = "strict_below_above_median"
    minimum_cna_amplitude: float = Field(default=.1, gt=0, le=5)
    minimum_cna_fraction: float = Field(default=.01, gt=0, le=1)
    minimum_query_depth: float = Field(default=.1, gt=0, le=100)
    maximum_unreviewed_depth_ratio: float = Field(default=2, ge=1, le=1000)
    minimum_mappability: float = Field(default=.2, ge=.2, le=1)
    minimum_mapq: int = Field(default=30, ge=30, le=255)
    max_bins: int = Field(default=350000, ge=4, le=1000000)
    bin_window_bp: int = Field(default=100000, ge=1000, le=1000000)
    bin_step_bp: int = Field(default=10000, ge=1000, le=1000000)
    max_segments: int = Field(default=512, ge=2, le=1024)
    max_alignments: int = Field(default=50000000, ge=1, le=1000000000)
    max_pelt_evaluations: int = Field(default=20000000, ge=1, le=100000000)
    max_input_bytes: int = Field(default=100000000000, ge=1024, le=2000000000000)
    max_seconds: float = Field(default=3600, gt=0, le=86400)


class CNASample(ContractModel):
    sample_id: Text = Field(pattern=r"^[A-Za-z0-9_.-]+$")
    patient_id: Text
    draw_id: Text
    aliquot_id: Text
    input: Text
    input_sha256: SHA256
    bam_index: Text | None = None
    bam_index_sha256: SHA256 | None = None
    representation: Literal["aligned_bam", "raw_bin_counts", "reviewed_log2_ratio"]
    reference_build: Text
    genome_reference_sha256: SHA256
    bin_resource_sha256: SHA256
    normalization_reference_sha256: SHA256
    assay_protocol: Text
    specimen: Literal["tumor_tissue", "plasma"]
    molecular_material: Literal["DNA", "cfDNA"]
    library_strategy: Literal["paired_end_WGS"]
    duplicate_policy: Literal["removed_or_marked"]
    batch_id: Text
    coverage: float = Field(gt=0, le=1000)
    normalization_review_id: Text | None = None
    depth_comparison_review_id: Text | None = None
    evolution_review: Literal["reviewed_stable", "not_assessed", "suspected_evolution"] = "not_assessed"
    reference_tumor_fraction: float | None = Field(default=None, gt=0, le=1)
    reference_tf_method: Text | None = None

    @model_validator(mode="after")
    def reference_fraction(self) -> "CNASample":
        if (self.specimen == "plasma") != (self.molecular_material == "cfDNA"):
            raise ValueError("Plasma input must explicitly be cfDNA and tissue input must be DNA; RNA matrices are incompatible.")
        if (self.reference_tumor_fraction is None) != (self.reference_tf_method is None):
            raise ValueError("Reference tumor fraction and its assessed method must be supplied together.")
        if self.representation == "reviewed_log2_ratio" and self.normalization_review_id is None:
            raise ValueError("Processed log2 ratios require an explicit normalization review.")
        if self.representation == "aligned_bam":
            if self.bam_index is None or self.bam_index_sha256 is None:
                raise ValueError("BAM requires an explicit preexisting index and its immutable SHA256.")
        elif self.bam_index is not None or self.bam_index_sha256 is not None:
            raise ValueError("A BAM index cannot be attached to a bin-table input.")
        return self


class CNAManifest(ContractModel):
    version: Literal[1] = 1
    method_id: Literal["tumor_informed_cna_monitoring"] = METHOD_ID
    source_kind: Literal["synthetic_fixture", "observed_assay", "author_reference"]
    bin_table: Text
    bin_table_sha256: SHA256
    reference_build: Text
    genome_reference_sha256: SHA256
    normalization_reference_id: Text
    normalization_reference_sha256: SHA256
    neutral_anchor_review_id: Text | None = None
    baseline: CNASample
    queries: tuple[CNASample, ...] = Field(min_length=1, max_length=64)
    parameters: CNAParameters
    supplied_weights: Text | None = None
    supplied_weights_sha256: SHA256 | None = None
    supplied_weights_review_id: Text | None = None

    @model_validator(mode="after")
    def matched_samples(self) -> "CNAManifest":
        samples = (self.baseline, *self.queries)
        if len({s.sample_id for s in samples}) != len(samples):
            raise ValueError("Baseline and query sample IDs must be unique.")
        if len({s.aliquot_id for s in samples}) != len(samples):
            raise ValueError("One aliquot cannot be reused as different monitoring samples.")
        if any(s.sample_id in {"bins", "weights"} or s.sample_id.endswith(".index") for s in samples):
            raise ValueError("Sample IDs conflict with reserved input resource keys.")
        for sample in samples:
            if sample.reference_build != self.reference_build or sample.genome_reference_sha256 != self.genome_reference_sha256:
                raise ValueError("Genome/reference mismatch; liftover is not inferred.")
            if sample.bin_resource_sha256 != self.bin_table_sha256 or sample.normalization_reference_sha256 != self.normalization_reference_sha256:
                raise ValueError("Bin or normalization reference mismatch.")
        for query in self.queries:
            if query.patient_id != self.baseline.patient_id:
                raise ValueError("Patient-specific CNA baselines cannot be transferred between patients.")
            if query.draw_id == self.baseline.draw_id or query.aliquot_id == self.baseline.aliquot_id:
                raise ValueError("Monitoring requires a separate draw and aliquot, not a baseline technical repeat.")
            if query.specimen != "plasma" or query.assay_protocol != self.baseline.assay_protocol:
                raise ValueError("Query must be matched-protocol plasma WGS.")
            if query.batch_id != self.baseline.batch_id:
                raise ValueError("Unresolved batch change; supply externally harmonized matched inputs instead.")
            if query.reference_tumor_fraction is not None:
                raise ValueError("Query fraction is an output, not a supplied label in the scoring manifest.")
            ratio = max(query.coverage, self.baseline.coverage)/min(query.coverage, self.baseline.coverage)
            if ratio > self.parameters.maximum_unreviewed_depth_ratio and query.depth_comparison_review_id is None:
                raise ValueError("Depth change exceeds the explicit limit without matched-depth review.")
            if query.coverage < self.parameters.minimum_query_depth:
                raise ValueError("Query depth below the declared research adequacy threshold.")
        reviewed = self.parameters.normalization == "reviewed_log2_ratio"
        if any((s.representation == "reviewed_log2_ratio") != reviewed for s in samples):
            raise ValueError("Processed ratios and raw-count normalization routes must not be mixed.")
        if not reviewed and self.neutral_anchor_review_id is None:
            raise ValueError("Count normalization requires independently reviewed neutral anchors.")
        weight_fields = (self.supplied_weights, self.supplied_weights_sha256, self.supplied_weights_review_id)
        if (self.parameters.weight_mode == "supplied_reviewed") != all(v is not None for v in weight_fields) or any(v is not None for v in weight_fields) != all(v is not None for v in weight_fields):
            raise ValueError("Supplied weights require file, hash and review only in the supplied-weight branch.")
        return self


class _Guard:
    def __init__(self, seconds: float, event: Any = None):
        if not math.isfinite(seconds) or not 0 < seconds <= 86400:
            raise ValueError("CPU time budget must be finite, positive and at most one day.")
        self.end = time.monotonic()+seconds
        self.event = event

    def check(self) -> None:
        if self.event is not None and self.event.is_set():
            raise InterruptedError("CNA analysis cancelled; no completed output was published.")
        if time.monotonic() > self.end:
            raise TimeoutError("CNA analysis exceeded its CPU wall-time budget.")


@dataclass(frozen=True)
class BinTable:
    chromosome: tuple[str, ...]
    start: np.ndarray
    end: np.ndarray
    gc: np.ndarray
    mappability: np.ndarray
    replication_timing: np.ndarray
    neutral_anchor: np.ndarray


@dataclass(frozen=True)
class CNASegment:
    chromosome: str
    indices: tuple[int, ...]
    reference_median: float
    query_median: float


def _finite_vector(values: Any, minimum: int = 1) -> np.ndarray:
    x = np.asarray(values, dtype=np.float64)
    if x.ndim != 1 or len(x) < minimum or not np.isfinite(x).all():
        raise ValueError("Expected a bounded, nonempty finite vector.")
    return x


def pelt_l2(values: Any, penalty: float, *, min_size: int = 1, jump: int = 1,
            max_evaluations: int = 20000000, guard: _Guard | None = None) -> tuple[int, ...]:
    """Exact L2 penalized partition on an explicit breakpoint grid.

    K=0 PELT pruning is delayed until a replacement segment satisfies min_size.
    Prefix sums make each cost O(1); adversarial evaluation count is bounded.
    Returned endpoints include n. Chromosome boundaries are handled by caller.
    """
    x = _finite_vector(values)
    if not math.isfinite(penalty) or penalty <= 0 or min_size < 1 or jump < 1 or len(x) < min_size:
        raise ValueError("Invalid PELT penalty, grid or minimum segment length.")
    x = x-x.mean()  # Improves cumulative-sum numerical stability.
    sums, squares = np.r_[0., np.cumsum(x)], np.r_[0., np.cumsum(x*x)]
    points = sorted(set([0, *range(jump, len(x)+1, jump), len(x)]))
    scores, previous = {0: -float(penalty)}, {}
    candidates, expires = [0], {}
    evaluations = 0
    for endpoint in points[1:]:
        if guard:
            guard.check()
        candidates = [s for s in candidates if endpoint < expires.get(s, math.inf)]
        eligible = [s for s in candidates if endpoint-s >= min_size]
        if not eligible:
            continue
        starts = np.asarray(eligible)
        lengths = endpoint-starts
        costs = np.maximum(0., squares[endpoint]-squares[starts]-(sums[endpoint]-sums[starts])**2/lengths)
        total = np.asarray([scores[s] for s in eligible])+costs+penalty
        evaluations += len(eligible)
        if evaluations > max_evaluations:
            raise ValueError("PELT candidate evaluation budget exceeded; change the declared grid or budget.")
        best = int(np.argmin(total))
        scores[endpoint], previous[endpoint] = float(total[best]), eligible[best]
        # A failed start can only be removed once 'endpoint' is a valid new start.
        for s, cost in zip(eligible, costs):
            if scores[s]+cost >= scores[endpoint]:
                expires[s] = min(expires.get(s, math.inf), endpoint+min_size)
        candidates.append(endpoint)
    if len(x) not in previous:
        raise ValueError("No partition satisfies the declared breakpoint/minimum-length grid.")
    result, endpoint = [], len(x)
    while endpoint:
        result.append(endpoint)
        endpoint = previous[endpoint]
    return tuple(reversed(result))


def robust_spline_correction(values: Any, covariates: Any, anchors: Any, parameters: CNAParameters,
                             *, guard: _Guard | None = None) -> tuple[np.ndarray, list[dict[str, Any]]]:
    """Sequential GC/map/replication Huber-IRLS cubic B-splines.

    Fits learn only from predeclared neutral anchors, never from query labels.
    Corrections preserve the fitted anchor median; final anchor-median centers.
    This choice is independent and is not the unreported informCNA smoother.
    """
    y = _finite_vector(values, 4).copy()
    cov = np.asarray(covariates, dtype=np.float64)
    anchor = np.asarray(anchors, dtype=bool)
    if cov.shape != (len(y), 3) or anchor.shape != y.shape or not np.isfinite(cov).all() or anchor.sum() < 4:
        raise ValueError("Three complete covariates and at least four reviewed neutral anchors are required.")
    diagnostics = []
    for column, name in zip(cov.T, ("gc", "mappability", "replication_timing")):
        if guard:
            guard.check()
        lo, hi = float(column[anchor].min()), float(column[anchor].max())
        if hi == lo:
            diagnostics.append({"covariate": name, "status": "constant_anchor_covariate"})
            continue
        if column.min() < lo or column.max() > hi:
            raise ValueError("Covariates outside neutral-anchor support require an explicitly reviewed reference; extrapolation is refused.")
        degree = min(3, len(np.unique(column[anchor]))-1)
        quantiles = np.linspace(0, 1, parameters.spline_internal_knots+2)[1:-1]
        internal = np.unique(np.quantile(column[anchor], quantiles))
        internal = internal[(internal > lo) & (internal < hi)]
        knots = np.r_[np.repeat(lo, degree+1), internal, np.repeat(hi, degree+1)]
        design = BSpline.design_matrix(column, knots, degree).toarray()
        train, target = design[anchor], y[anchor]
        weights = np.ones(len(target))
        beta = np.zeros(train.shape[1])
        converged = False
        for iteration in range(parameters.spline_iterations):
            if guard:
                guard.check()
            lhs = train.T@(weights[:, None]*train)+parameters.spline_ridge*np.eye(train.shape[1])
            updated = np.linalg.solve(lhs, train.T@(weights*target))
            residual = target-train@updated
            scale = 1.4826*np.median(np.abs(residual-np.median(residual)))
            if np.max(np.abs(updated-beta)) <= 1e-8*(1+np.max(np.abs(beta))):
                beta, converged = updated, True
                break
            beta = updated
            if scale < 1e-12:
                converged = True
                break
            distance = np.abs(residual)/(parameters.spline_huber_delta*scale)
            weights = 1/np.maximum(1., distance)
        if not converged:
            raise ValueError("Robust spline did not converge within the declared iteration budget.")
        fitted = design@beta
        y -= fitted-np.median(fitted[anchor])
        diagnostics.append({"covariate": name, "status": "converged", "iterations": iteration+1,
                            "anchor_bins": int(anchor.sum()), "degree": degree, "internal_knots": internal.tolist()})
    y -= np.median(y[anchor])
    return y, diagnostics


def positive_wls_lasso(reference: Any, query: Any, weights: Any, lasso_lambda: float) -> dict[str, float | None]:
    """Scalar nonnegative argmin sum((w*(a*x-b))**2)+lambda*x."""
    a, b, w = (_finite_vector(v) for v in (reference, query, weights))
    if a.shape != b.shape or w.shape != a.shape or (w <= 0).any() or not math.isfinite(lasso_lambda) or lasso_lambda < 0:
        raise ValueError("Aligned vectors, positive finite weights and a nonnegative finite lambda are required.")
    denominator = float(np.dot(w*a, w*a))
    if not np.isfinite(denominator):
        raise ValueError("Weighted objective overflow; inspect the input scale and weights.")
    if denominator <= np.finfo(float).eps*len(a):
        return {"similarity": None, "objective": None, "denominator": denominator}
    numerator = float(np.dot(w*a, w*b))
    if not np.isfinite(numerator):
        raise ValueError("Weighted cross-product overflow; inspect the input scale and weights.")
    x = max(0., (numerator-lasso_lambda/2)/denominator)
    return {"similarity": x, "objective": float(np.dot(w*(a*x-b), w*(a*x-b))+lasso_lambda*x),
            "denominator": denominator}


def dunn_sidak(groups: tuple[np.ndarray, ...], *, guard: _Guard | None = None) -> np.ndarray:
    """Dunn pooled-average ranks, Glantz ties, single-step Sidak all pairs."""
    if not 2 <= len(groups) <= 1024:
        raise ValueError("Dunn comparisons require two to1024 segments.")
    groups = tuple(_finite_vector(g) for g in groups)
    combined = np.concatenate(groups)
    n = len(combined)
    ranks = rankdata(combined, method="average")
    _, counts = np.unique(combined, return_counts=True)
    tie = float(np.sum(counts.astype(np.float64)**3-counts)/(12*(n-1)))
    variance = n*(n+1)/12-tie
    output = np.ones((len(groups), len(groups)))
    if variance <= 0:
        return output  # Every observed bin tied: no contrast.
    means, offset = [], 0
    for group in groups:
        means.append(float(ranks[offset:offset+len(group)].mean()))
        offset += len(group)
    comparisons = len(groups)*(len(groups)-1)//2
    for i in range(len(groups)):
        if guard:
            guard.check()
        for j in range(i):
            z = abs(means[i]-means[j])/math.sqrt(variance*(1/len(groups[i])+1/len(groups[j])))
            p = float(2*norm.sf(z))
            adjusted = 1. if p >= 1 else float(-np.expm1(comparisons*np.log1p(-p)))
            output[i, j] = output[j, i] = adjusted
    return output


def significance_features(segments: tuple[CNASegment, ...], query: Any, *, alternative: str = "greater",
                          guard: _Guard | None = None) -> dict[str, Any]:
    values = _finite_vector(query)
    if alternative not in {"greater", "less"}:
        raise ValueError("Within-versus-cross Mann–Whitney direction must be explicit.")
    names = ("kendall_tau", "kendall_p", "lower_lower_median_p", "higher_higher_median_p", "cross_median_p",
             "lower_vs_cross_p", "higher_vs_cross_p", "lower_vs_higher_p")
    features: dict[str, float | None] = dict.fromkeys(names)
    if len(segments) < 2:
        return {"features": features, "status": "insufficient_segments", "svm_prediction": None}
    ref = np.asarray([s.reference_median for s in segments])
    qry = np.asarray([s.query_median for s in segments])
    # SciPy's exact/normal auto selection also handles the two-segment case;
    # its asymptotic variance formula is undefined when n=2.
    tau = kendalltau(ref, qry, variant="b", method="auto")
    features["kendall_tau"] = float(tau.statistic) if np.isfinite(tau.statistic) else None
    features["kendall_p"] = float(tau.pvalue) if np.isfinite(tau.pvalue) else None
    ranks = rankdata(ref, method="average")
    midpoint = float(np.median(ranks))
    low, high = np.flatnonzero(ranks < midpoint), np.flatnonzero(ranks > midpoint)
    matrix = dunn_sidak(tuple(values[list(s.indices)] for s in segments), guard=guard)
    lower = np.asarray([matrix[i, j] for n, i in enumerate(low) for j in low[:n]])
    higher = np.asarray([matrix[i, j] for n, i in enumerate(high) for j in high[:n]])
    cross = np.asarray([matrix[i, j] for i in high for j in low])
    for key, section in zip(names[2:5], (lower, higher, cross)):
        features[key] = float(np.median(section)) if len(section) else None
    for key, first, second, direction in ((names[5], lower, cross, alternative), (names[6], higher, cross, alternative),
                                           (names[7], lower, higher, "two-sided")):
        if guard:
            guard.check()
        if len(first) and len(second):
            # When every rank ties, every permutation gives the observed statistic.
            if np.all(first == first[0]) and np.all(second == first[0]):
                features[key] = 1.0
            else:
                features[key] = float(mannwhitneyu(first, second, alternative=direction, method="asymptotic", use_continuity=True).pvalue)
    return {"features": features, "status": "descriptive_complete" if all(v is not None for v in features.values()) else "descriptive_partial",
            "section_counts": {"lower_lower": len(lower), "higher_higher": len(higher), "cross": len(cross)},
            "median_rank_tied_segments_excluded": int(np.sum(ranks == midpoint)),
            "within_vs_cross_alternative": alternative, "kendall_method": "scipy_auto_tau_b", "svm_prediction": None}


def _hash(path: Path, guard: _Guard) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024**2), b""):
            guard.check()
            result.update(block)
    return result.hexdigest()


def _input(root: Path, value: str, maximum: int) -> Path:
    raw = Path(value.replace("\\", "/"))
    if raw.is_absolute() or ".." in raw.parts or ":" in value:
        raise ValueError("Inputs must be relative to the manifest directory.")
    path = root/raw
    if any(part.is_symlink() for part in (path, *path.parents)) or not path.is_file() or path.stat().st_size > maximum:
        raise ValueError("Input is absent, oversized, or a symlink.")
    if not path.resolve().is_relative_to(root):
        raise ValueError("Input escaped the manifest directory.")
    return path


def _unsafe_symlink(path: Path) -> bool:
    # macOS /var and /tmp are fixed system aliases, not user-selected escapes.
    aliases = {Path("/var"): Path("/private/var"), Path("/tmp"): Path("/private/tmp")}
    return any(p.is_symlink() and not (p in aliases and p.resolve() == aliases[p]) for p in (path, *path.parents))


def read_bin_table(path: str | Path, parameters: CNAParameters, *, guard: _Guard | None = None) -> BinTable:
    columns = ["chromosome", "start", "end", "gc", "mappability", "replication_timing", "neutral_anchor"]
    rows = []
    with Path(path).open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        if reader.fieldnames != columns:
            raise ValueError("Bin table requires the exact declared seven-column schema; gene-level CNV matrices are incompatible.")
        for row in reader:
            if guard:
                guard.check()
            if None in row or any(v is None for v in row.values()):
                raise ValueError("Malformed bin table.")
            chrom = row["chromosome"]
            if chrom not in {str(i) for i in range(1, 23)}:
                raise ValueError("Only explicitly named autosomes1–22 are supported; aliases are not inferred.")
            values = (int(row["start"]), int(row["end"]), float(row["gc"]), float(row["mappability"]), float(row["replication_timing"]), int(row["neutral_anchor"]))
            if values[0] < 0 or values[1] <= values[0] or not np.isfinite(values).all() or not 0 <= values[2] <= 1 or not 0 <= values[3] <= 1 or values[5] not in (0, 1):
                raise ValueError("Invalid bin coordinates, annotations or neutral-anchor flag.")
            rows.append((chrom, *values))
            if len(rows) > parameters.max_bins:
                raise ValueError("Bin budget exceeded.")
    if len(rows) < 4 or len(set((r[0], r[1], r[2]) for r in rows)) != len(rows):
        raise ValueError("Absent, insufficient or duplicate bins.")
    ordered = sorted(rows, key=lambda r: (int(r[0]), r[1], r[2]))
    if rows != ordered:
        raise ValueError("Bins must be ordered by explicit chromosome and start; row alignment is never inferred.")
    widths = {r[2]-r[1] for r in rows}
    if widths != {parameters.bin_window_bp} or any(r[1] % parameters.bin_step_bp for r in rows):
        raise ValueError("Bins do not match the explicitly declared window width and step.")
    return BinTable(tuple(r[0] for r in rows), *(np.asarray([r[i] for r in rows], dtype=bool if i == 6 else np.float64 if i > 2 else np.int64) for i in range(1, 7)))


def read_sample_vector(path: str | Path, bins: BinTable, *, counts: bool, guard: _Guard | None = None) -> np.ndarray:
    rows = []
    with Path(path).open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.reader(stream, delimiter="\t")
        if next(reader, []) != ["chromosome", "start", "end", "count" if counts else "log2_ratio"]:
            raise ValueError("Sample bin schema must explicitly declare raw counts or reviewed log2 ratios.")
        for i, row in enumerate(reader):
            if guard:
                guard.check()
            if len(row) != 4 or i >= len(bins.start) or (row[0], int(row[1]), int(row[2])) != (bins.chromosome[i], bins.start[i], bins.end[i]):
                raise ValueError("Sample bin identity/order mismatch; row-number joining is refused.")
            rows.append(float(row[3]))
    result = _finite_vector(rows)
    if len(result) != len(bins.start) or (counts and ((result < 0).any() or (result != np.floor(result)).any())):
        raise ValueError("Incomplete bin vector or noninteger/negative read counts.")
    return result


def count_bam_overlaps(path: str | Path, bins: BinTable, parameters: CNAParameters,
                       *, guard: _Guard | None = None, index_path: str | Path | None = None) -> tuple[np.ndarray, dict[str, Any]]:
    """Count each qualifying alignment once in every overlapping half-open bin.

    Both mates count as reads; this is intentionally NOT molecular-fragment
    counting. Supplementary/secondary/duplicate/QC-failed reads are excluded.
    BAM sorting and a valid index are required, no index is created here.
    """
    import pysam
    output = np.zeros(len(bins.start), dtype=np.int64)
    scanned, accepted = 0, 0
    groups = {chrom: np.flatnonzero(np.asarray(bins.chromosome) == chrom) for chrom in dict.fromkeys(bins.chromosome)}
    with pysam.AlignmentFile(str(path), "rb", require_index=True, index_filename=str(index_path) if index_path is not None else None) as bam:
        if bam.header.to_dict().get("HD", {}).get("SO") != "coordinate":
            raise ValueError("BAM must declare coordinate sorting and have an existing index.")
        contigs = dict(zip(bam.references, bam.lengths))
        if any(chrom not in contigs or bins.end[idx].max() > contigs[chrom] for chrom, idx in groups.items()):
            raise ValueError("BAM reference contigs/bounds do not match the declared bins.")
        for chrom, idx in groups.items():
            starts, ends = bins.start[idx], bins.end[idx]
            for read in bam.fetch(chrom):
                scanned += 1
                if guard and scanned % 1024 == 0:
                    guard.check()
                if scanned > parameters.max_alignments:
                    raise ValueError("BAM alignment budget exceeded.")
                if read.is_unmapped or read.is_secondary or read.is_supplementary or read.is_duplicate or read.is_qcfail or read.mapping_quality < parameters.minimum_mapq:
                    continue
                if not read.is_paired or read.mate_is_unmapped or read.reference_id != read.next_reference_id:
                    continue
                lo = int(np.searchsorted(ends, read.reference_start, side="right"))
                hi = int(np.searchsorted(starts, read.reference_end, side="left"))
                output[idx[lo:hi]] += 1
                accepted += 1
    if guard:
        guard.check()
    return output, {"alignments_scanned": scanned, "qualifying_alignments": accepted, "count_definition": "aligned_reads_overlap; both mates count", "minimum_mapq": parameters.minimum_mapq}


def reference_segments(bins: BinTable, reference: Any, query: Any, parameters: CNAParameters,
                       *, guard: _Guard | None = None) -> tuple[CNASegment, ...]:
    a, b = _finite_vector(reference), _finite_vector(query)
    if len(a) != len(bins.start) or b.shape != a.shape:
        raise ValueError("Segment profiles must match the filtered bin table.")
    segments = []
    for chrom in dict.fromkeys(bins.chromosome):
        idx = np.flatnonzero(np.asarray(bins.chromosome) == chrom)
        # Never bridge an excluded-bin gap, even if values appear similar.
        breaks = np.r_[0, np.flatnonzero(np.diff(bins.start[idx]) != parameters.bin_step_bp)+1, len(idx)]
        for first, last in zip(breaks[:-1], breaks[1:]):
            contiguous = idx[first:last]
            if len(contiguous) < parameters.min_segment_bins:
                raise ValueError("A mapped bin run is shorter than the required segment length.")
            endpoints = pelt_l2(a[contiguous], parameters.segmentation_penalty, min_size=parameters.min_segment_bins,
                                jump=parameters.breakpoint_jump, max_evaluations=parameters.max_pelt_evaluations, guard=guard)
            begin = 0
            for end in endpoints:
                selected = contiguous[begin:end]
                segments.append(CNASegment(chrom, tuple(int(i) for i in selected), float(np.median(a[selected])), float(np.median(b[selected]))))
                begin = end
                if len(segments) > parameters.max_segments:
                    raise ValueError("Segment/significance matrix budget exceeded.")
    return tuple(segments)


def chromosome_segment_weights(segments: tuple[CNASegment, ...], n_bins: int, *, ddof: int = 1) -> np.ndarray:
    """Explicit independent interpretation: SD over same-chromosome medians.

    Absolute CN=2*2**reference_log2_ratio. Undefined multi-segment SD is a
    failure, not silently regularized to a potentially huge informative weight.
    """
    if ddof not in (0, 1):
        raise ValueError("SD degrees of freedom must be0 or1.")
    weights = np.ones(n_bins)
    for chrom in dict.fromkeys(s.chromosome for s in segments):
        group = [s for s in segments if s.chromosome == chrom]
        if len(group) == 1:
            continue
        sd_ref = float(np.std([s.reference_median for s in group], ddof=ddof))
        sd_query = float(np.std([s.query_median for s in group], ddof=ddof))
        if sd_ref <= 1e-12 or not np.isfinite([sd_ref, sd_query]).all():
            raise ValueError("Multi-segment chromosome weights are nonidentifiable; use independently reviewed supplied weights.")
        for segment in group:
            cn = 2*np.exp2(segment.reference_median)
            weight = 1+cn*sd_query/sd_ref
            if not np.isfinite(weight) or weight <= 0:
                raise ValueError("Copy-number weight overflow or invalid value.")
            weights[list(segment.indices)] = weight
    return weights


def monitor_pair(reference: Any, query: Any, bins: BinTable, parameters: CNAParameters, *,
                 reference_tf: float | None = None, evolution_review: str = "not_assessed", supplied_weights: Any = None,
                 guard: _Guard | None = None) -> dict[str, Any]:
    a, b = _finite_vector(reference, 4), _finite_vector(query, 4)
    if a.shape != b.shape or len(a) != len(bins.start):
        raise ValueError("Matched profiles must have identical declared bins.")
    if reference_tf is not None and (not math.isfinite(reference_tf) or not 0 < reference_tf <= 1):
        raise ValueError("Reference tumor fraction must be a measured proportion in(0,1].")
    if evolution_review not in {"reviewed_stable", "not_assessed", "suspected_evolution"}:
        raise ValueError("Clonal evolution review must be explicit.")
    if guard:
        guard.check()
    burden = float(np.mean(np.abs(a) >= parameters.minimum_cna_amplitude))
    if burden < parameters.minimum_cna_fraction or np.ptp(a) < parameters.minimum_cna_amplitude:
        return {"status": "no_informative_baseline_cna", "similarity": None, "tumor_fraction": None,
                "ctdna_positive": None, "cancer_probability": None, "baseline_cna_fraction": burden, "limits": LIMITS}
    segments = reference_segments(bins, a, b, parameters, guard=guard)
    median_range = float(np.ptp([s.reference_median for s in segments]))
    if median_range < parameters.minimum_cna_amplitude:
        return {"status": "no_informative_baseline_cna", "similarity": None, "tumor_fraction": None,
                "ctdna_positive": None, "cancer_probability": None, "baseline_cna_fraction": burden,
                "baseline_segment_median_range": median_range, "limits": LIMITS}
    if parameters.weight_mode == "supplied_reviewed":
        weights = _finite_vector(supplied_weights)
        if weights.shape != a.shape or (weights <= 0).any():
            raise ValueError("Supplied weights must be positive and matched to every retained bin.")
    elif supplied_weights is not None:
        raise ValueError("Weights cannot be supplied outside their explicit branch.")
    elif parameters.weight_mode == "independent_chromosome_segment_sd":
        weights = chromosome_segment_weights(segments, len(a), ddof=parameters.weight_sd_ddof)
    else:
        weights = np.ones(len(a))
    fit = positive_wls_lasso(a, b, weights, parameters.lasso_lambda)
    significance = significance_features(segments, b, alternative=parameters.within_vs_cross_alternative, guard=guard)
    x = fit["similarity"]
    fraction = float(x*reference_tf) if x is not None and reference_tf is not None and evolution_review == "reviewed_stable" else None
    status = "conditional_research_estimate" if fraction is not None and fraction <= 1 else "similarity_only"
    if fraction is not None and fraction > 1:
        fraction, status = None, "incompatible_reference_scale"
    if evolution_review != "reviewed_stable":
        status = "evolution_unresolved_fraction_withheld"
    residual = b-(x or 0)*a
    return {"status": status, "similarity": x, "tumor_fraction": fraction, "ctdna_positive": None, "cancer_probability": None,
            "objective": fit["objective"], "baseline_cna_fraction": burden,
            "residual_rms": float(np.sqrt(np.mean(residual**2))),
            "residual_interpretation": "Discordance can reflect evolution, batch, depth or biology; it does not diagnose any cause.",
            "significance": significance, "segments": [{"chromosome": s.chromosome, "bins": len(s.indices),
                "reference_median": s.reference_median, "query_median": s.query_median} for s in segments],
            "weight_range": [float(weights.min()), float(weights.max())], "weight_mode": parameters.weight_mode, "limits": LIMITS}


def run_tumor_informed_cna_monitoring(manifest_path: str | Path, output_dir: str | Path, *, cancel_event: Any = None,
                                     progress_callback: Any = None) -> dict[str, Any]:
    manifest_path, output = Path(manifest_path), Path(output_dir)
    if manifest_path.is_symlink() or not manifest_path.is_file() or manifest_path.stat().st_size > 1024**2:
        raise ValueError("Manifest must be a bounded regular JSON file.")
    manifest = CNAManifest.model_validate_json(manifest_path.read_text())
    p, root = manifest.parameters, manifest_path.parent.resolve()
    guard = _Guard(p.max_seconds, cancel_event)
    guard.check()
    if output.exists() or _unsafe_symlink(output):
        raise ValueError("Output must be a new nonsymlink directory.")
    if output.resolve().is_relative_to(root) or root.is_relative_to(output.resolve()):
        raise ValueError("Output and source tree must not overlap.")
    paths = {}
    expected_hashes = {}
    declarations = [("bins", manifest.bin_table, manifest.bin_table_sha256)]
    declarations += [(s.sample_id, s.input, s.input_sha256) for s in (manifest.baseline, *manifest.queries)]
    declarations += [(s.sample_id+".index", s.bam_index, s.bam_index_sha256) for s in (manifest.baseline, *manifest.queries) if s.bam_index is not None]
    if manifest.supplied_weights is not None:
        declarations.append(("weights", manifest.supplied_weights, manifest.supplied_weights_sha256))
    for key, filename, expected in declarations:
        sample = next((s for s in (manifest.baseline, *manifest.queries) if s.sample_id == key), None)
        maximum = min(p.max_input_bytes, 256*1024**2 if key == "bins" or key.endswith(".index") else 32*1024**2 if key == "weights" else
                      p.max_input_bytes if sample is not None and sample.representation == "aligned_bam" else 64*1024**2)
        path = _input(root, filename, maximum)
        if _hash(path, guard) != expected:
            raise ValueError("Declared input SHA256 does not match the immutable source.")
        paths[key] = path
        expected_hashes[key] = expected
    identities = [(path.stat().st_dev, path.stat().st_ino) for path in paths.values()]
    if len(set(identities)) != len(identities):
        raise ValueError("Declared input files alias the same underlying source; distinct assay/resource roles must not reuse one file.")
    bins = read_bin_table(paths["bins"], p, guard=guard)
    keep = bins.mappability >= p.minimum_mappability
    if keep.sum() < 4:
        raise ValueError("Insufficient mappable bins.")
    filtered = BinTable(tuple(np.asarray(bins.chromosome)[keep]), *(getattr(bins, k)[keep] for k in ("start", "end", "gc", "mappability", "replication_timing", "neutral_anchor")))
    cov = np.column_stack([filtered.gc, filtered.mappability, filtered.replication_timing])
    def load(sample: CNASample) -> tuple[np.ndarray, dict[str, Any]]:
        if sample.representation == "aligned_bam":
            values, diagnostics = count_bam_overlaps(paths[sample.sample_id], bins, p, guard=guard, index_path=paths[sample.sample_id+".index"])
        else:
            values = read_sample_vector(paths[sample.sample_id], bins, counts=sample.representation == "raw_bin_counts", guard=guard)
            diagnostics = {"representation": sample.representation}
        values = values[keep]
        if p.normalization == "reviewed_log2_ratio":
            if np.max(np.abs(values)) > 20:
                raise ValueError("Processed log2 ratio magnitude is inconsistent with the declared scale.")
            return values, {**diagnostics, "normalization": "externally_reviewed; not independently re-normalized"}
        if not values.sum() > 0:
            raise ValueError("No usable mapped read counts; zero-depth samples cannot be normalized.")
        corrected, stages = robust_spline_correction(np.log2(values+p.count_pseudocount), cov, filtered.neutral_anchor, p, guard=guard)
        return corrected, {**diagnostics, "normalization": "independent_neutral_anchor_huber_splines", "stages": stages,
                           "zero_count_bins": int(np.sum(values == 0)), "retained_bins": len(values)}
    reference, ref_qc = load(manifest.baseline)
    weights = None
    if "weights" in paths:
        with paths["weights"].open() as stream:
            payload = json.load(stream)
        if not isinstance(payload, dict) or set(payload) != {"bin_table_sha256", "weights"} or payload["bin_table_sha256"] != manifest.bin_table_sha256:
            raise ValueError("Reviewed weights must identify exactly the matched bin table.")
        weights = _finite_vector(payload["weights"])
        if len(weights) != len(bins.start):
            raise ValueError("Supplied weights must match all original bins before filtering.")
        weights = weights[keep]
    rows = []
    for query in manifest.queries:
        guard.check()
        values, qc = load(query)
        result = monitor_pair(reference, values, filtered, p, reference_tf=manifest.baseline.reference_tumor_fraction,
                              evolution_review=query.evolution_review, supplied_weights=weights, guard=guard)
        rows.append({"sample_id": query.sample_id, **result, "query_qc": qc})
        if progress_callback:
            progress_callback({"stage": "tumor_informed_cna", "message": f"Completed {len(rows)}/{len(manifest.queries)} matched query profiles."})
    for key, path in paths.items():
        if _hash(path, guard) != expected_hashes[key]:
            raise ValueError("Source changed during execution; completion was not published.")
    receipt = {"method_id": METHOD_ID, "implementation_version": IMPLEMENTATION_VERSION, "validation_level": VALIDATION_LEVEL,
               "source_kind": manifest.source_kind, "parameters": p.model_dump(), "input_sha256": expected_hashes,
               "reference_qc": ref_qc, "retained_bins": len(filtered.start), "excluded_mappability_bins": int((~keep).sum()),
               "bin_width": int(bins.end[0]-bins.start[0]), "reference_tf_method": manifest.baseline.reference_tf_method,
               "upstream_classifier_available": False, "clinical_lod": None, "limits": LIMITS}
    guard.check()
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = output.parent/(".cna-staging-"+uuid4().hex)
    staging.mkdir()
    try:
        (staging/"results.json").write_text(json.dumps(rows, indent=2, allow_nan=False)+"\n")
        (staging/"execution.json").write_text(json.dumps(receipt, indent=2, allow_nan=False)+"\n")
        report = "# Tumor-informed CNA research analysis\n\nValidation: V1 independent implementation.\n\n"
        for row in rows:
            report += f"- Query {row['sample_id']}: {row['status']}; similarity {row['similarity']}; conditional fraction {row['tumor_fraction']}.\n"
        report += "\nctDNA positivity, cancer probability and clinical detection limit are withheld.\n\n"+"\n".join("- "+limit for limit in LIMITS)+"\n"
        (staging/"report.md").write_text(report)
        guard.check()
        (staging/".complete.json").write_text(json.dumps({"method_id": METHOD_ID, "implementation_version": IMPLEMENTATION_VERSION,
            "validation_level": VALIDATION_LEVEL, "input_sha256": expected_hashes}, indent=2, allow_nan=False)+"\n")
        # Existing shared primitive reserves even empty destinations, records
        # artifact hashes and handles ExFAT without unsupported hard links.
        from .publication import publish_new_directory
        publish_new_directory(staging, output, guard.check)
    except BaseException:
        from .publication import remove_generated_tree
        remove_generated_tree(staging)
        raise
    return {"method_id": METHOD_ID, "validation_level": VALIDATION_LEVEL, "results": rows,
            "artifacts": ["results.json", "report.md", "execution.json"], "limits": LIMITS}
