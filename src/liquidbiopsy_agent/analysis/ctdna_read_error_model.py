"""DREAMS feature, calibration and evidence equations on bounded CPU inputs.

GPL-3.0 structural migration of JakobSkouPedersenLab/dreams at
7b71930bc013a848977f35c5d345316414b94de7. See d7-specification.md and the
third-party notice. Test fixtures are not clinical models. No R/TF execution.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import asdict, dataclass
import math
from pathlib import Path
import re
import time
from typing import Any, Literal

import numpy as np
import pandas as pd

SOURCE_COMMIT = "7b71930bc013a848977f35c5d345316414b94de7"
SNV_LABELS = ("A", "T", "C", "G")
INDEL_LABELS = ("ATCG", "D", "I")
NUMERIC_FEATURES = frozenset(("read_index", "fragment_size", "local_GC", "umi_count", "umi_errors",
                            "local_complexity_1", "local_complexity_2", "n_other_errors", "prior_error", "seq_length"))
CATEGORICAL_FEATURES = frozenset(("ref", "strand", "first_in_pair", "ctx_minus1", "ctx_plus1", "chr", "genomic_pos"))
PAPER_FEATURES = ("read_index", "strand", "trinucleotide_ctx", "first_in_pair", "umi_count",
                  "seq_length", "fragment_size", "n_other_errors")
FEATURE_COLUMNS = ("qname", "chr", "genomic_pos", "obs", "ref", "strand", "first_in_pair",
                   "read_index", "fragment_size", "ctx_minus1", "ctx_plus1", "trinucleotide_ctx", "context11",
                   "local_complexity_1", "local_complexity_2", "local_GC", "n_other_errors",
                   "n_insertions_in_read", "n_deletions_in_read", "seq_length", "mapping_quality", "base_quality",
                   "read_group", "source_molecule_tag", "read_start", "feature_status")


def _guard(cancel_event: Any = None, deadline: float | None = None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise InterruptedError("DREAMS CPU analysis was cancelled.")
    if deadline is not None and time.monotonic() > deadline:
        raise TimeoutError("DREAMS CPU analysis exceeded its explicit wall-clock budget.")


@dataclass(frozen=True)
class AssayContract:
    platform: str
    panel: str
    library_protocol: str
    reference_build: str
    umi_convention: str
    molecule_preparation: str
    material: str = "cfDNA"

    def __post_init__(self) -> None:
        if self.material != "cfDNA" or any(not isinstance(v, str) or not v.strip() for v in asdict(self).values()):
            raise ValueError("DREAMS requires explicit cfDNA platform/panel/library/reference/UMI/molecule contracts.")
        if any(v.strip().lower() in ("unknown", "unspecified", "pending", "na", "n/a", "none") for v in asdict(self).values()):
            raise ValueError("Unknown assay fields cannot establish model transferability.")
        if self.umi_convention not in ("fgbio_cd_ce_consensus", "no_umi"):
            raise ValueError("Unknown UMI convention: no fabricated family tags or generic UMI substitution.")
        if self.molecule_preparation not in ("consensus_overlap_trimmed", "unique_fragments_overlap_trimmed"):
            raise ValueError("Consensus or unique fragments must have explicit overlap trimming.")
        if self.umi_convention == "fgbio_cd_ce_consensus" and self.molecule_preparation != "consensus_overlap_trimmed":
            raise ValueError("UMI features require explicitly collapsed consensus molecules.")


def require_matching_assay(model_assay: AssayContract, observed_assay: AssayContract) -> None:
    differences = [key for key in asdict(model_assay) if asdict(model_assay)[key] != asdict(observed_assay)[key]]
    if differences:
        raise ValueError("Out-of-domain DREAMS model: mismatched " + ", ".join(differences) + "; retraining/calibration required.")


def sequence_entropy(sequence: str, k: int = 1) -> float:
    """Author overlapping-k-mer Shannon entropy uses log10, not log2."""
    if not isinstance(sequence, str) or k not in (1, 2) or len(sequence) < k or set(sequence) - set("ATCGN"):
        raise ValueError("Entropy needs an ATCGN context and supported k=1 or2.")
    counts = Counter(sequence[i:i + k] for i in range(len(sequence) - k + 1))
    probabilities = np.asarray(list(counts.values()), dtype=float) / (len(sequence) - k + 1)
    return float(-(probabilities * np.log10(probabilities)).sum())


@dataclass
class FeatureExtraction:
    features: pd.DataFrame
    coverage: pd.DataFrame
    warnings: list[str]
    records_scanned: int


def _trimmed_read(read: Any, umi: bool) -> tuple[str, list[tuple[int, int]], np.ndarray | None, np.ndarray | None, Any]:
    operations = list(read.cigartuples or ())
    if not operations or any(op not in (0, 1, 2, 4, 5) or length < 1 for op, length in operations):
        raise ValueError("DREAMS author CIGAR subset is M/I/D with terminal S/H; N/P/=/X are unverified.")
    sequence = read.query_sequence
    if not sequence or len(sequence) > 10000 or len(operations) > 128 or read.query_qualities is None or len(sequence) != len(read.query_qualities):
        raise ValueError("Missing/malformed read sequence or quality vector.")
    hard_start = operations.pop(0)[1] if operations[0][0] == 5 else 0
    hard_end = operations.pop()[1] if operations and operations[-1][0] == 5 else 0
    soft_start = operations.pop(0)[1] if operations and operations[0][0] == 4 else 0
    soft_end = operations.pop()[1] if operations and operations[-1][0] == 4 else 0
    if not operations or any(op in (4, 5) for op, _ in operations) or operations[0][0] == 2 or operations[-1][0] == 2:
        raise ValueError("Internal clips or terminal deletions lack a verified author coordinate mapping.")
    end = len(sequence) - soft_end
    sequence = sequence[soft_start:end].upper()
    quality = np.asarray(read.query_qualities)[soft_start:end]
    if sum(n for op, n in operations if op in (0, 1)) != len(sequence):
        raise ValueError("CIGAR query span differs from the clipped sequence.")
    cd = ce = None
    if umi:
        if not all(read.has_tag(tag) for tag in ("cd", "ce", "cD", "cE")):
            raise ValueError("UMI model requires complete cd/ce/cD/cE consensus tags on every selected read.")
        total_depth, total_error = read.get_tag("cD"), read.get_tag("cE")
        if not isinstance(total_depth, int) or isinstance(total_depth, bool) or total_depth < 1 or not isinstance(total_error, (int, float)) or not math.isfinite(total_error) or total_error < 0:
            raise ValueError("Malformed scalar consensus depth/error tags.")
        cd, ce = np.asarray(read.get_tag("cd")), np.asarray(read.get_tag("ce"))
        expected = len(read.query_sequence) + hard_start + hard_end
        if cd.shape != (expected,) or ce.shape != (expected,) or not np.issubdtype(cd.dtype, np.integer) or not np.issubdtype(ce.dtype, np.integer):
            raise ValueError("UMI arrays do not match the untrimmed source convention.")
        if (cd < 1).any() or (ce < 0).any() or (ce > cd).any():
            raise ValueError("Invalid UMI family counts/disagreements.")
        if read.is_reverse:
            cd, ce = cd[::-1], ce[::-1]
        cd, ce = cd[hard_start:expected - hard_end], ce[hard_start:expected - hard_end]
        cd, ce = cd[soft_start:len(cd) - soft_end], ce[soft_start:len(ce) - soft_end]
    elif any(read.has_tag(tag) for tag in ("cd", "ce", "cD", "cE")):
        # A caller deliberately selecting no-UMI features may retain consensus reads.
        pass
    return sequence, operations, cd, ce, quality


def extract_bam_features(bam_path: str | Path, reference_path: str | Path, positions: list[tuple[str, int]], *,
                         include_umi: bool = True, kind: Literal["snv", "indel"] = "snv",
                         max_records: int = 2_000_000, max_rows: int = 1_000_000,
                         timeout_seconds: float = 300, cancel_event: Any = None) -> FeatureExtraction:
    """Read only. Input sites are one-based; never create an index or rewrite BAM.

    Low-level author feature extraction is separate from molecule-safe calling.
    Source identity tags are metadata, not an assertion of independent molecules.
    """
    import pysam
    if not Path(bam_path).is_file() or not Path(reference_path).is_file():
        raise ValueError("DREAMS requires explicit existing local BAM/FASTA files; no implicit downloads.")
    if kind not in ("snv", "indel") or not 0 < timeout_seconds <= 3600 or not 0 < max_records <= 10_000_000 or not 0 < max_rows <= 2_000_000:
        raise ValueError("Invalid DREAMS feature kind/resource budget.")
    if len(positions) > 100_000 or any(not isinstance(c, str) or not c or len(c) > 256 or isinstance(p, bool) or not isinstance(p, int) or p < 1 for c, p in positions):
        raise ValueError("DREAMS sites need bounded explicit chromosome and one-based integer positions.")
    positions = list(dict.fromkeys(positions))
    by_chrom: dict[str, list[int]] = {}
    for chrom, pos in positions:
        by_chrom.setdefault(chrom, []).append(pos)
    by_chrom = {chrom: sorted(sites) for chrom, sites in by_chrom.items()}
    deadline, rows, warnings, scanned = time.monotonic() + timeout_seconds, [], [], 0
    coverage = dict.fromkeys(positions, 0)
    columns = list(FEATURE_COLUMNS) + (["umi_count", "umi_errors"] if include_umi else []) + (["indel_length"] if kind == "indel" else [])
    with pysam.FastaFile(str(reference_path)) as reference, pysam.AlignmentFile(str(bam_path), "rb") as bam:
        contexts = {}
        for chrom, pos in positions:
            _guard(cancel_event, deadline)
            if chrom not in reference.references or pos + 5 > reference.get_reference_length(chrom) or pos < 6:
                contexts[(chrom, pos)] = None
            else:
                context = reference.fetch(chrom, pos - 6, pos + 5).upper()
                contexts[(chrom, pos)] = context if len(context) == 11 and not set(context) - set("ATCGN") else None
        for read in bam.fetch(until_eof=True):
            scanned += 1
            _guard(cancel_event, deadline)
            if scanned > max_records:
                raise ValueError("BAM exceeds the explicit scanned-read budget.")
            if not read.is_paired or not read.is_proper_pair or read.is_unmapped or read.mate_is_unmapped or read.is_secondary or read.is_supplementary:
                continue
            chrom = read.reference_name
            if chrom not in by_chrom or read.reference_end is None:
                continue
            sites = by_chrom[chrom]
            selected = sites[bisect_left(sites, read.reference_start + 1):bisect_right(sites, read.reference_end)]
            if not selected or read.template_length == 0:
                continue
            sequence, operations, cd, ce, quality = _trimmed_read(read, include_umi)
            if not read.has_tag("MD"):
                raise ValueError("DREAMS mismatch features require a valid MD tag.")
            md = str(read.get_tag("MD")).upper()
            if len(md) > 10000 or not re.fullmatch(r"(?:\d+|\^[ATCGN]+|[ATCGN])+", md) or re.search(r"(?<!\^)[ATCG]{2,}", re.sub(r"\^[ATCGN]+", "", md)):
                raise ValueError("Invalid/consecutive MD mismatches cannot be mapped to author's event counter.")
            reference_span = sum(n for op, n in operations if op in (0, 2))
            if not md[0].isdigit() or sum(int(n) for n in re.findall(r"\d+", md)) + len(re.findall(r"[ATCGN]", md)) != reference_span:
                raise ValueError("MD reference span conflicts with the clipped CIGAR.")
            errors = len(re.findall(r"\d+[ATCG]", md))
            insertions = sum(op == 1 for op, _ in operations)
            deletions = sum(op == 2 for op, _ in operations)
            if kind == "indel" and insertions + deletions > 1:
                raise ValueError("Multiple/complex indels have unverified source length recycling and are not called.")
            refpos, querypos = read.reference_start + 1, 0
            mapped: dict[int, tuple[str, int | None]] = {}
            indel_length = next((n for op, n in operations if op in (1, 2)), 0)
            for op, count in operations:
                if op == 0:
                    for offset in range(count):
                        if refpos + offset in selected:
                            mapped[refpos + offset] = (sequence[querypos + offset], querypos + offset)
                    querypos += count
                    refpos += count
                elif op == 1:
                    if kind == "indel" and refpos - 1 in selected:
                        # Author clean_insertions replaces the preceding reference base by I.
                        mapped[refpos - 1] = ("I", querypos - 1)
                    querypos += count
                else:
                    for offset in range(count):
                        if refpos + offset in selected:
                            mapped[refpos + offset] = ("D" if kind == "indel" else "N", None)
                    refpos += count
            for pos in selected:
                if pos not in mapped:
                    continue
                context = contexts[(chrom, pos)]
                if context is None:
                    continue
                obs, q = mapped[pos]
                # Source deletion index points to next query coordinate, capped only by explicit validity.
                if q is None:
                    q = None
                    rp, qp = read.reference_start + 1, 0
                    for op, n in operations:
                        if op == 2 and rp <= pos < rp + n:
                            q = qp + pos - rp
                            break
                        if op in (0, 2):
                            rp += n
                        if op in (0, 1):
                            qp += n
                if q is None or not 0 <= q < len(sequence):
                    raise ValueError("Deletion/UMI source index is outside the read; unsupported boundary case.")
                other = errors - int(obs not in ("N", "D") and obs != context[5])
                if kind == "snv" and other < 0:
                    raise ValueError("MD mismatch count conflicts with observed/reference base.")
                row = {"qname": read.query_name, "chr": chrom, "genomic_pos": pos, "obs": obs,
                       "ref": context[5], "strand": "rev" if read.is_reverse else "fwd",
                       "first_in_pair": int(read.is_read1), "read_index": len(sequence) - q if read.is_reverse else q + 1,
                       "fragment_size": abs(read.template_length), "ctx_minus1": context[4], "ctx_plus1": context[6],
                       "trinucleotide_ctx": context[4:7], "context11": context,
                       "local_complexity_1": sequence_entropy(context), "local_complexity_2": sequence_entropy(context, 2),
                       "local_GC": (context.count("G") + context.count("C")) / 11,
                       "n_other_errors": other, "n_insertions_in_read": insertions, "n_deletions_in_read": deletions,
                       "seq_length": len(sequence), "mapping_quality": int(read.mapping_quality), "base_quality": int(quality[q]),
                       "read_group": str(read.get_tag("RG")) if read.has_tag("RG") else "",
                       "source_molecule_tag": str(read.get_tag("MI")) if read.has_tag("MI") else "",
                       "read_start": read.reference_start + 1,
                       "feature_status": "source_single_indel_class" if kind == "indel" else "complete"}
                if include_umi:
                    row.update(umi_count=int(cd[q]), umi_errors=int(ce[q]))
                if kind == "indel":
                    row["indel_length"] = indel_length
                rows.append(row)
                coverage[(chrom, pos)] += 1
                if len(rows) > max_rows:
                    raise ValueError("DREAMS feature rows exceed the explicit memory budget.")
        for chrom in by_chrom:
            if chrom in bam.references and chrom in reference.references and bam.get_reference_length(chrom) != reference.get_reference_length(chrom):
                warnings.append(f"BAM/FASTA contig length differs for {chrom}; validate reference identity before assay use.")
    cov = pd.DataFrame([{"chr": c, "genomic_pos": p, "coverage": n,
                         "status": "unscored_reference_boundary" if contexts[(c, p)] is None else "covered" if n else "unscored_no_coverage"}
                        for (c, p), n in coverage.items()])
    return FeatureExtraction(pd.DataFrame(rows, columns=columns), cov, warnings, scanned)


def downsampling_beta(*, retained_mismatches: int, eligible_coverage: int, sampled_matches: int) -> float:
    values = (retained_mismatches, eligible_coverage, sampled_matches)
    if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in values) or eligible_coverage <= retained_mismatches or sampled_matches < 1:
        raise ValueError("Beta requires explicit eligible coverage and positive sampled matches; no inferred calibration.")
    return sampled_matches / (eligible_coverage - retained_mismatches)


def sample_background_training(features: pd.DataFrame, *, sampled_matches: int, eligible_coverage: int,
                               excluded_positions: set[tuple[str, int]], mm_rate_max: float = 1,
                               seed: int = 0, kind: Literal["snv", "indel"] = "snv") -> tuple[pd.DataFrame, dict[str, Any]]:
    """Author two-stage negative sampling on an explicit complete feature grid.

    Every row represents one read-position. The caller must supply the complete
    eligible coverage denominator from its assay-filtered pileup; this primitive
    does not pretend a subset of extracted positions is a whole BAM background.
    Negative candidates exclude known variant positions too (a safety correction
    to source sampling). Duplicate sampled matches are deliberate importance
    sampling rows, never independent molecule evidence.
    """
    required = {"qname", "chr", "genomic_pos", "read_start", "first_in_pair", "obs", "ref", "fragment_size"}
    if required - set(features.columns) or not len(features) or len(features) > 1_000_000 or kind not in ("snv", "indel") or not isinstance(seed, int) or isinstance(seed, bool) or not 0 <= seed < 2**32 or not 0 < mm_rate_max <= 1:
        raise ValueError("Sampling requires complete explicit read-position features and bounded parameters.")
    if not isinstance(sampled_matches, int) or isinstance(sampled_matches, bool) or not 1 <= sampled_matches <= 1_000_000:
        raise ValueError("Sampled negative count must be an explicit bounded integer.")
    identity = ["qname", "chr", "read_start", "first_in_pair", "genomic_pos"]
    if features.duplicated(identity).any() or not np.isfinite(features.fragment_size.to_numpy(dtype=float)).all() or (features.fragment_size <= 0).any():
        raise ValueError("Read-position identities or sampling weights are invalid.")
    selected = features[[((c, int(p)) not in excluded_positions) for c, p in zip(features.chr, features.genomic_pos, strict=True)]].copy()
    selected = selected[selected.obs.isin(SNV_LABELS if kind == "snv" else SNV_LABELS + ("I", "D"))]
    is_error = selected.obs != selected.ref if kind == "snv" else selected.obs.isin(("I", "D"))
    counts = selected.assign(_error=is_error).groupby(["chr", "genomic_pos"])._error.agg(["sum", "count"])
    allowed = set(counts.index[counts["sum"] / counts["count"] < mm_rate_max])
    positives = selected[is_error & pd.Series([(c, p) in allowed for c, p in zip(selected.chr, selected.genomic_pos, strict=True)], index=selected.index)]
    if not len(positives):
        raise ValueError("No observed background errors survive known-variant/mismatch-rate exclusions.")
    negative_candidates = selected[~is_error]
    groups = list(negative_candidates.groupby(["qname", "chr", "read_start", "first_in_pair"], sort=True))
    if not groups:
        raise ValueError("No eligible reference-matching background positions; no fabricated negatives.")
    weights = []
    for _, group in groups:
        if group.fragment_size.nunique() != 1:
            raise ValueError("Fragment size differs within one source read.")
        weights.append(float(group.fragment_size.iloc[0]))
    rng = np.random.default_rng(seed)
    read_indices = rng.choice(len(groups), size=sampled_matches, replace=True, p=np.asarray(weights) / sum(weights))
    negatives = pd.DataFrame([groups[i][1].iloc[int(rng.integers(len(groups[i][1])))] for i in read_indices], columns=features.columns)
    beta = downsampling_beta(retained_mismatches=len(positives), eligible_coverage=eligible_coverage, sampled_matches=len(negatives))
    data = pd.concat([positives, negatives], ignore_index=True)
    return data, {"retained_mismatches": len(positives), "sampled_matches": len(negatives), "eligible_coverage": eligible_coverage,
                  "beta": beta, "seed": seed, "kind": kind, "sampling": "abs_fragment_size_weighted_read_then_uniform_matched_position_with_replacement",
                  "scope": "explicit_feature_grid_and_external_pileup_denominator", "deviation": "Known variant exclusions also apply to negative sampling."}


def background_from_bam(bam_path: str | Path, reference_path: str | Path, positions: list[tuple[str, int]], *,
                        registration: pd.DataFrame, assay: AssayContract, excluded_positions: set[tuple[str, int]],
                        negative_factor: int = 1, seed: int = 0, kind: Literal["snv", "indel"] = "snv",
                        mm_rate_max: float = 1, cancel_event: Any = None, timeout_seconds: float = 300) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Bounded explicit high-quality/panel background subset, not whole-cohort validation.

    The source uses a separate Rsamtools pileup denominator with default flags,
    while feature reads use a narrower proper-pair flag set. This implementation
    declares its denominator from the same eligible complete feature grid. It
    does not claim exact whole-BAM Rsamtools pileup equivalence.
    """
    required = {"qname", "read_group", "molecule_id", "patient_id", "role", "is_background", "known_variants_excluded"}
    if required - set(registration.columns) or registration.duplicated(["qname", "read_group"]).any() or not len(registration) or len(registration) > 1_000_000:
        raise ValueError("Explicit unique read-group/qname-to-patient/molecule registration is required.")
    if not isinstance(negative_factor, int) or isinstance(negative_factor, bool) or not 1 <= negative_factor <= 100:
        raise ValueError("Background negative factor must be a bounded positive integer.")
    deadline = time.monotonic() + timeout_seconds
    extracted = extract_bam_features(bam_path, reference_path, positions,
                                    include_umi=assay.umi_convention == "fgbio_cd_ce_consensus", kind=kind,
                                    timeout_seconds=timeout_seconds, cancel_event=cancel_event)
    _guard(cancel_event, deadline)
    if extracted.warnings or (extracted.coverage.status == "unscored_reference_boundary").any():
        raise ValueError("Background training requires complete reference contexts and matching BAM/FASTA contig lengths.")
    merged = extracted.features.merge(registration[list(required)], on=["qname", "read_group"], how="left", validate="many_to_one")
    if merged.empty or merged[["patient_id", "molecule_id", "role"]].isna().any().any() or not merged.role.isin(("train", "validation", "test")).all():
        raise ValueError("Every background observation requires explicit patient, molecule and split metadata.")
    if merged.role.nunique() != 1:
        raise ValueError("Sample each patient-role partition separately; held-out error counts must not alter training sampling.")
    for field in ("patient_id", "molecule_id"):
        if any(not isinstance(v, str) or not v for v in merged[field]):
            raise ValueError("Background patient/molecule IDs are invalid.")
    if not merged.is_background.map(lambda v: isinstance(v, (bool, np.bool_)) and bool(v)).all() or not merged.known_variants_excluded.map(lambda v: isinstance(v, (bool, np.bool_)) and bool(v)).all():
        raise ValueError("Background/known-variant exclusion attestations are required, never inferred.")
    if (merged.base_quality < 13).any() or merged.duplicated(["molecule_id", "chr", "genomic_pos"]).any():
        raise ValueError("This validated background subset requires quality≥13 and resolved overlapping/duplicate molecules.")
    if (merged.groupby("patient_id").role.nunique() > 1).any() or (merged.groupby("molecule_id").role.nunique() > 1).any():
        raise ValueError("Background patient/molecule split leakage.")
    eligible = merged[[((c, int(p)) not in excluded_positions) for c, p in zip(merged.chr, merged.genomic_pos, strict=True)]].copy()
    labels = SNV_LABELS if kind == "snv" else SNV_LABELS + ("I", "D")
    eligible = eligible[eligible.obs.isin(labels)]
    if not 0 < mm_rate_max <= 1:
        raise ValueError("Background mismatch-rate gate must be explicitly within(0,1].")
    error = eligible.obs != eligible.ref if kind == "snv" else eligible.obs.isin(("I", "D"))
    rates = eligible.assign(_error=error).groupby(["chr", "genomic_pos"])._error.mean()
    allowed = set(rates.index[rates < mm_rate_max])
    retained = error & pd.Series([(c, p) in allowed for c, p in zip(eligible.chr, eligible.genomic_pos, strict=True)], index=eligible.index)
    count = int(retained.sum())
    if count == 0:
        raise ValueError("No observed background errors: balanced error-model training and beta are not estimable.")
    removed = set(rates.index[rates > mm_rate_max])
    eligible = eligible[[((c, p) not in removed) for c, p in zip(eligible.chr, eligible.genomic_pos, strict=True)]].copy()
    sampled, receipt = sample_background_training(eligible, sampled_matches=count * negative_factor,
                                                  eligible_coverage=len(eligible), excluded_positions=set(), seed=seed, kind=kind, mm_rate_max=mm_rate_max)
    _guard(cancel_event, deadline)
    receipt.update({"positions": len(set(positions)), "records_scanned": extracted.records_scanned,
                    "denominator_scope": "same_registered_high_quality_proper_pair_feature_grid",
                    "assay": asdict(assay), "validation_level": "V1",
                    "limitations": ["Rsamtools full-BAM pileup flag/filter equivalence is pending.",
                                    "Known variant exclusions and panel boundaries also constrain sampled matches.",
                                    "Negative rows are sampled with replacement; this is training weighting, not molecule evidence."]})
    return sampled, receipt


def correct_probabilities(probabilities: Any, reference_classes: list[str], beta: float, *, kind: Literal["snv", "indel"] = "snv") -> np.ndarray:
    labels = SNV_LABELS if kind == "snv" else INDEL_LABELS if kind == "indel" else ()
    x = np.asarray(probabilities, dtype=np.float64)
    if not labels or x.ndim != 2 or x.shape != (len(reference_classes), len(labels)) or not np.isfinite(x).all() or (x < 0).any() or (x > 1).any() or not np.allclose(x.sum(1), 1, atol=1e-6, rtol=0):
        raise ValueError("Network probabilities must have exact class width and sum to one.")
    if not math.isfinite(beta) or beta <= 0:
        raise ValueError("DREAMS beta must be a positive explicit background sampling ratio.")
    refs = ["ATCG" if kind == "indel" and ref in SNV_LABELS else ref for ref in reference_classes]
    if any(ref not in labels for ref in refs):
        raise ValueError("Reference class is unknown for this model.")
    indices = np.asarray([labels.index(ref) for ref in refs], dtype=int)
    error = 1 - x[np.arange(len(x)), indices]
    corrected = beta * error / (1 - error + beta * error)
    out = x * np.divide(corrected, error, out=np.zeros_like(error), where=error != 0)[:, None]
    out[np.arange(len(x)), indices] = 1 - corrected
    # Author class-wise clamp does not renormalize near zero; preserve that detail.
    return np.clip(out, 1e-13, .999999999999)


@dataclass(frozen=True)
class LocusEvidence:
    locus_id: str
    observed_alternate: np.ndarray
    error_ref_to_mut: np.ndarray
    error_mut_to_ref: np.ndarray
    molecule_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        x = np.asarray(self.observed_alternate)
        a, b = np.asarray(self.error_ref_to_mut, dtype=float), np.asarray(self.error_mut_to_ref, dtype=float)
        if not self.locus_id or x.ndim != 1 or a.shape != x.shape or b.shape != x.shape or len(self.molecule_ids) != len(x):
            raise ValueError("Evidence vectors require an explicit locus and matching molecule dimensions.")
        if not np.isin(x, (0, 1)).all() or not np.isfinite(a).all() or not np.isfinite(b).all() or (a <= 0).any() or (a >= 1).any() or (b <= 0).any() or (b >= 1).any():
            raise ValueError("Observations must be binary and directional error probabilities strictly between0and1.")
        if any(not isinstance(m, str) or not m for m in self.molecule_ids) or len(set(self.molecule_ids)) != len(x):
            raise ValueError("Repeated/unknown molecule or overlapping paired reads cannot be counted independently.")
        frozen_arrays = (x.astype(bool).copy(), a.copy(), b.copy())
        for name, array in zip(("observed_alternate", "error_ref_to_mut", "error_mut_to_ref"), frozen_arrays, strict=True):
            array.setflags(write=False)
            object.__setattr__(self, name, array)
        object.__setattr__(self, "molecule_ids", tuple(self.molecule_ids))


def _validate_catalog(loci: list[LocusEvidence]) -> None:
    if not loci or len(loci) > 10000 or sum(len(l.observed_alternate) for l in loci) > 2_000_000:
        raise ValueError("A bounded nonempty registered candidate catalog is required.")
    if len({l.locus_id for l in loci}) != len(loci):
        raise ValueError("Duplicate loci/alleles cannot be treated as independent candidates.")
    identities = [m for locus in loci for m in locus.molecule_ids]
    if len(set(identities)) != len(identities):
        raise ValueError("Catalog loci share molecules; correlation-aware aggregation is not yet validated.")


def log_likelihood(loci: list[LocusEvidence], tf: float, r: float = 1) -> float:
    """Source heterozygous mixture tf/2, with stable log-space locus products."""
    _validate_catalog(loci)
    if not math.isfinite(tf) or not 0 <= tf <= 2 or not math.isfinite(r) or not 0 <= r <= 1:
        raise ValueError("DREAMS parameters require tf∈[0,2], r∈[0,1].")
    answer = 0.0
    for locus in loci:
        x, a, b = locus.observed_alternate, locus.error_ref_to_mut, locus.error_mut_to_ref
        null = float(np.where(x, np.log(a), np.log1p(-a)).sum())
        alt_prob = tf / 2 * (1 - b) + (1 - tf / 2) * a
        signal = float(np.where(x, np.log(alt_prob), np.log1p(-alt_prob)).sum())
        if r == 1:
            answer += signal
        elif r == 0:
            answer += null
        else:
            answer += float(np.logaddexp(math.log(r) + signal, math.log1p(-r) + null))
    return answer


def _posterior(loci: list[LocusEvidence], tf: float, r: float) -> tuple[np.ndarray, list[np.ndarray]]:
    z, y = [], []
    for locus in loci:
        x, a, b = locus.observed_alternate, locus.error_ref_to_mut, locus.error_mut_to_ref
        q1 = tf / 2 * np.where(x, 1 - b, b)
        q0 = (1 - tf / 2) * np.where(x, a, 1 - a)
        y.append(q1 / (q0 + q1))
        if r in (0, 1):
            z.append(r)
        else:
            ln = float(np.where(x, np.log(a), np.log1p(-a)).sum()) + math.log1p(-r)
            ls = float(np.log(q0 + q1).sum()) + math.log(r)
            z.append(float(np.exp(ls - np.logaddexp(ls, ln))))
    return np.asarray(z), y


@dataclass
class EvidenceFit:
    tf_est: float | None
    r_est: float | None
    posterior_mutation: list[float]
    ll_null: float | None
    ll_alternative: float | None
    statistic: float | None
    degrees_of_freedom: int
    source_asymptotic_pvalue: float | None
    converged: bool
    iterations: int
    status: str
    trace: list[float]
    limitations: tuple[str, ...] = ("tf is the source heterozygous model parameter, not an independently calibrated tumor-fraction measurement.",
                                  "Source asymptotic chi-square p-values are not calibrated MRD/diagnostic probabilities.",
                                  "Confidence intervals hold the other parameter fixed; real background calibration remains required.",
                                  "Site mode fixes Z=1; its posterior-mutation entries are model assumptions, not evidence of variant presence.")


def fit_evidence(loci: list[LocusEvidence], *, mode: Literal["site", "catalog"] = "site", max_iterations: int | None = None,
                 timeout_seconds: float = 60, cancel_event: Any = None) -> EvidenceFit:
    from scipy.stats import chi2
    _validate_catalog(loci)
    if mode not in ("site", "catalog") or (mode == "site" and len(loci) != 1):
        raise ValueError("Site inference needs one locus; catalog mode must be explicit.")
    budget = (5000 if mode == "site" else 10000) if max_iterations is None else max_iterations
    if isinstance(budget, bool) or not isinstance(budget, int) or not 1 <= budget <= 10000 or not 0 < timeout_seconds <= 3600:
        raise ValueError("Invalid EM iteration/wall-clock budget.")
    deadline = time.monotonic() + timeout_seconds
    _guard(cancel_event, deadline)
    coverage = sum(len(l.observed_alternate) for l in loci)
    count = sum(int(l.observed_alternate.sum()) for l in loci)
    df = 1 if mode == "site" else 2
    if coverage == 0:
        return EvidenceFit(None, None, [], None, None, None, df, None, False, 0, "unscored_no_coverage", [])
    null = log_likelihood(loci, 0, 0 if mode == "catalog" else 1)
    if count == 0 or count == coverage:
        tf, r = (0.0, 0.0 if mode == "catalog" else 1.0) if count == 0 else (2.0, 1.0)
        trace, converged, steps = [], True, 1
    else:
        raw = np.asarray([l.observed_alternate.mean() if len(l.observed_alternate) else 0 for l in loci])
        maximum = min(2 * float(raw.max()), 1.999)
        expected = sum(float(l.error_ref_to_mut.sum()) for l in loci)
        guess = min(max(2 * (count - expected) / coverage, 1e-5), maximum)
        tfs = np.unique(np.r_[np.linspace(guess / 100, guess, 4), np.linspace(guess, maximum, 4)])
        if mode == "site":
            # Author vc initializer swaps the directional vectors; preserved here.
            swapped = sum(float(l.error_mut_to_ref.sum()) for l in loci)
            vcguess = min(max(2 * (count - swapped) / coverage, 1e-5), maximum)
            tfs = np.unique(np.r_[np.linspace(vcguess / 100, vcguess, 4), np.linspace(vcguess, maximum, 4)])
            rs = [1.0]
        else:
            minimum_r, maximum_r = 1 / len(loci), float((raw > 0).mean())
            rguess = min(max(float(count > expected), minimum_r), maximum_r)
            rs = np.unique(np.r_[np.linspace(minimum_r, rguess, 4), np.linspace(rguess, maximum_r, 4)])
        candidates = [(float(t), float(rr)) for rr in rs for t in tfs]
        initial_loci = [LocusEvidence(l.locus_id, l.observed_alternate, l.error_mut_to_ref, l.error_ref_to_mut, l.molecule_ids) for l in loci] if mode == "site" else loci
        best_initial = -float("inf")
        for candidate_tf, candidate_r in candidates:
            _guard(cancel_event, deadline)
            initial_ll = log_likelihood(initial_loci, candidate_tf, candidate_r)
            if initial_ll > best_initial:
                best_initial, tf, r = initial_ll, candidate_tf, candidate_r
        trace, converged, steps = [log_likelihood(loci, tf, r)], False, 0
        for step in range(budget):
            _guard(cancel_event, deadline)
            previous_tf = tf
            z, y = _posterior(loci, tf, r)
            n = float(sum(zz * len(yy) for zz, yy in zip(z, y, strict=True)))
            tf = 0.0 if n == 0 else 2 * float(sum(zz * yy.sum() for zz, yy in zip(z, y, strict=True))) / n
            if mode == "catalog":
                r = max(float(z.mean()), 1 / len(loci))
            ll = log_likelihood(loci, tf, r)
            steps = step + 1
            trace.append(ll)
            delta = abs(tf - previous_tf) / (previous_tf + 1e-8) if mode == "site" else ll - trace[-2]
            if delta < 1e-8 and steps >= 5:
                converged = True
                break
        if null >= log_likelihood(loci, tf, r):
            tf, r = 0.0, 0.0 if mode == "catalog" else 1.0
    alternative = log_likelihood(loci, tf, r)
    statistic = max(0.0, 2 * (alternative - null))
    z, _ = _posterior(loci, tf, r)
    return EvidenceFit(tf, r, z.tolist(), null, alternative, statistic, df, float(chi2.sf(statistic, df)),
                       converged, steps, "source_model_converged" if converged else "source_model_not_converged", trace)


def fixed_parameter_interval(loci: list[LocusEvidence], fit: EvidenceFit, *, parameter: Literal["tf", "r"] = "tf", alpha: float = .05,
                             timeout_seconds: float = 60, cancel_event: Any = None) -> tuple[float, float]:
    from scipy.optimize import brentq
    from scipy.stats import chi2
    if fit.tf_est is None or fit.r_est is None or not fit.converged or not 0 < alpha < 1 or parameter not in ("tf", "r") or not 0 < timeout_seconds <= 3600:
        raise ValueError("Intervals need a converged scored fit and a valid explicit parameter/alpha.")
    deadline = time.monotonic() + timeout_seconds
    _guard(cancel_event, deadline)
    center, upper = (fit.tf_est, 2.0) if parameter == "tf" else (fit.r_est, 1.0)
    maximum = log_likelihood(loci, fit.tf_est, fit.r_est)
    threshold = float(chi2.ppf(1 - alpha, 1))
    def objective(value: float) -> float:
        _guard(cancel_event, deadline)
        ll = log_likelihood(loci, value if parameter == "tf" else fit.tf_est, fit.r_est if parameter == "tf" else value)
        return 2 * (maximum - ll) - threshold
    low = 0.0 if center == 0 or objective(0) <= 0 else float(brentq(objective, 0, center))
    high = upper if center == upper or objective(upper) <= 0 else float(brentq(objective, center, upper))
    return low, high


def prepare_locus_evidence(features: pd.DataFrame, mutations: pd.DataFrame, model: Any, *, model_assay: AssayContract,
                           observed_assay: AssayContract, beta: float, kind: Literal["snv", "indel"] = "snv",
                           timeout_seconds: float = 300, cancel_event: Any = None) -> list[LocusEvidence]:
    """Counterfactual reference changes only ref, as the author's source does.

    Indel result represents I/D event-class evidence only, never an exact allele.
    Caller must register globally unique molecule_id; qname/MI is not inferred.
    """
    require_matching_assay(model_assay, observed_assay)
    if not 0 < timeout_seconds <= 3600 or len(features) > 1_000_000 or len(mutations) > 10000:
        raise ValueError("Counterfactual evidence exceeds its explicit resource budget.")
    deadline = time.monotonic() + timeout_seconds
    if getattr(model, "assay", None) != model_assay:
        raise ValueError("Model weights need an actual registered matched assay; public test weights are not an assay model.")
    if getattr(model, "source_scope", "").startswith("author_public_categorical"):
        raise ValueError("Public categorical test weights cannot be relabeled as a calibrated assay model.")
    if set(("chr", "genomic_pos", "ref", "alt")) - set(mutations.columns) or set(("chr", "genomic_pos", "ref", "obs", "molecule_id")) - set(features.columns):
        raise ValueError("Explicit mutation catalog, feature rows and registered molecule IDs are required.")
    if getattr(model, "kind", None) != kind:
        raise ValueError("SNV and indel architectures/labels/weights are distinct.")
    if model_assay.umi_convention == "fgbio_cd_ce_consensus" and set(("umi_count", "umi_errors")) - set(features.columns):
        raise ValueError("This matched consensus assay requires actual UMI features.")
    if mutations.duplicated(["chr", "genomic_pos"]).any():
        raise ValueError("Different alleles at the same locus are not independent catalog candidates.")
    labels = SNV_LABELS if kind == "snv" else INDEL_LABELS
    loci = []
    for item in mutations.to_dict("records"):
        _guard(cancel_event, deadline)
        chrom, pos, ref, alt = item["chr"], item["genomic_pos"], item["ref"], item["alt"]
        if ref not in SNV_LABELS or alt not in (SNV_LABELS if kind == "snv" else ("I", "D")) or ref == alt:
            raise ValueError("Only explicit SNV alleles or separately declared I/D classes are supported.")
        selected = features[(features.chr == chrom) & (features.genomic_pos == pos)]
        if len(selected) and (selected.ref != ref).any():
            raise ValueError("Mutation reference differs from the exact FASTA-derived feature reference.")
        selected = selected[selected.obs.isin([ref, alt])].copy()
        identity = f"{chrom}:{pos}"
        if not len(selected):
            loci.append(LocusEvidence(identity, np.array([], dtype=bool), np.array([]), np.array([]), ()))
            continue
        if selected.molecule_id.duplicated().any():
            raise ValueError("Overlapping pairs or duplicate consensus families require upstream resolution.")
        base = correct_probabilities(model.predict(selected, timeout_seconds=max(1e-6, deadline - time.monotonic()), cancel_event=cancel_event), selected.ref.tolist(), beta, kind=kind)
        counter = selected.copy()
        counter["ref"] = alt
        changed = correct_probabilities(model.predict(counter, timeout_seconds=max(1e-6, deadline - time.monotonic()), cancel_event=cancel_event), counter.ref.tolist(), beta, kind=kind)
        ri, ai = labels.index(ref if kind == "snv" else "ATCG"), labels.index(alt)
        a = base[:, ai] / (base[:, ri] + base[:, ai])
        b = changed[:, ri] / (changed[:, ri] + changed[:, ai])
        loci.append(LocusEvidence(identity, (selected.obs == alt).to_numpy(), a, b, tuple(selected.molecule_id.tolist())))
    _validate_catalog(loci)
    return loci


def evaluate_background_calibration(probabilities: Any, reference_classes: list[str], observations: list[str], *, beta: float,
                                    training_patient_ids: set[str], heldout_patient_ids: list[str], bins: int = 10,
                                    kind: Literal["snv", "indel"] = "snv") -> dict[str, Any]:
    """Held-out descriptive calibration, never a trained or clinical threshold."""
    if len(heldout_patient_ids) != len(observations) or not observations or any(not p for p in heldout_patient_ids) or set(heldout_patient_ids) & training_patient_ids:
        raise ValueError("Background calibration must contain explicit unseen patient IDs.")
    if not 2 <= bins <= 100:
        raise ValueError("Calibration bin count is outside the bounded range.")
    x = correct_probabilities(probabilities, reference_classes, beta, kind=kind)
    labels = SNV_LABELS if kind == "snv" else INDEL_LABELS
    obs = ["ATCG" if kind == "indel" and o in SNV_LABELS else o for o in observations]
    refs = ["ATCG" if kind == "indel" and r in SNV_LABELS else r for r in reference_classes]
    if len(obs) != len(x) or any(o not in labels for o in obs):
        raise ValueError("Calibration labels differ from the declared model class map.")
    predicted = 1 - x[np.arange(len(x)), [labels.index(r) for r in refs]]
    errors = np.asarray([o != r for o, r in zip(obs, refs, strict=True)], dtype=float)
    bucket = np.minimum((predicted * bins).astype(int), bins - 1)
    output = []
    for i in range(bins):
        mask = bucket == i
        if mask.any():
            output.append({"bin": i, "count": int(mask.sum()), "predicted_error_mean": float(predicted[mask].mean()), "observed_error_rate": float(errors[mask].mean())})
    return {"kind": kind, "rows": len(x), "heldout_patients": len(set(heldout_patient_ids)), "brier_error": float(((predicted - errors) ** 2).mean()),
            "log_loss": float(-np.log(x[np.arange(len(x)), [labels.index(o) for o in obs]]).mean()), "bins": output,
            "status": "descriptive_heldout_background_only", "clinical_threshold": None}
