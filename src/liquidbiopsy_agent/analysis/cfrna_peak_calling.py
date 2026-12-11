"""Independent CPU research implementation of cfRNA peak-analysis steps.

Implements interval depth, pooled permutation background, overlapping-bin
discovery, plateau/valley resolution, local background, Poisson tails, recurrent
regions and frozen-region quantification. It does not copy CLIPper routines or
run the original GPL/UCSD-restricted pipeline. Differences from the author's
coordinate/statistical conventions are explicit in the specification/report.
Not an end-to-end reproduction or a clinically validated diagnostic.
"""
from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
import math
from pathlib import Path
import shutil
from typing import Any, Literal
from uuid import uuid4

import numpy as np
from pydantic import Field, model_validator

from liquidbiopsy_agent.methods.contracts import ContractModel, SHA256, Text

METHOD_ID = "cfrna_peak_calling"
IMPLEMENTATION_VERSION = 1
VALIDATION_LEVEL = "V1"
UPSTREAM_COMMIT = "2525d38e47ef60dfd8b9ccdb27486cc00e2b17af"


def _check_cancel(event: Any = None) -> None:
    if event is not None and event.is_set():
        raise InterruptedError("cfRNA peak analysis cancelled; no completed output was published.")


@dataclass(frozen=True)
class Fragment:
    read_id: str
    start: int
    end: int
    weight: float = 1.0


@dataclass(frozen=True)
class AlignmentCandidate:
    read_id: str
    transcript_id: str
    start: int
    end: int


@dataclass(frozen=True)
class Peak:
    transcript_id: str
    start: int
    end: int  # normalized zero-based half-open endpoint
    summit: int
    maximum_depth: float
    background_depth: float
    permutation_tail: float | None
    poisson_p: float | None
    author_end_inclusive: int
    count_mass: float
    false_peak_probability: float | None = None
    cnn_status: str = "not_requested"


@dataclass(frozen=True)
class ConsensusPeak:
    peak_id: str
    transcript_id: str
    start: int
    end: int
    minimum_sample_support: int
    maximum_sample_support: int


class PeakParameters(ContractModel):
    min_cov: float = Field(default=2, ge=0, le=100000)
    bin_width: int = Field(default=10, ge=4, le=1000)
    min_peak_length: int = Field(default=10, ge=1, le=100000)
    max_peak_length: int = Field(default=200, ge=1, le=100000)
    iterations: int = Field(default=100, ge=1, le=1000)
    seed: int = Field(default=1234, ge=0, le=2**32 - 1)
    permutation_p: float = Field(default=.05, gt=0, lt=1)
    poisson_p: float = Field(default=1, gt=0, le=1)
    decay: float = Field(default=.5, gt=0, le=1)
    background_mode: Literal["local", "global"] = "local"
    boundary: Literal["background", "localmaxdecay"] = "background"
    recursive_maxima_elimination: bool = True
    coordinate_policy: Literal["half_open", "author_endpoint_compat"] = "half_open"
    min_sample_fraction: float = Field(default=.21, gt=0, le=1)
    count_policy: Literal["all_overlaps", "exclusive_max_overlap"] = "all_overlaps"
    max_transcript_nt: int = Field(default=2000000, ge=100, le=10000000)
    max_group_fragments: int = Field(default=200000, ge=1, le=2000000)
    em_window_nt: int = Field(default=50, ge=1, le=10000)
    em_max_iterations: int = Field(default=100, ge=1, le=1000)
    em_tolerance: float = Field(default=1e-6, gt=0, le=.1)

    @model_validator(mode="after")
    def ranges(self) -> "PeakParameters":
        if self.min_peak_length > self.max_peak_length:
            raise ValueError("Minimum peak length exceeds maximum peak length.")
        if self.bin_width % 2:
            raise ValueError("Overlapping bins require an even bin width.")
        return self


class PeakSample(ContractModel):
    sample_id: Text
    patient_id: Text | None = None
    role: Literal["train", "validation", "test", "descriptive"]
    input: Text
    input_sha256: SHA256
    input_index: Text | None = None
    input_index_sha256: SHA256 | None = None

    @model_validator(mode="after")
    def index_integrity(self):
        if bool(self.input_index) != bool(self.input_index_sha256):
            raise ValueError("An index resource requires both a relative path and its SHA256.")
        return self


class PeakManifest(ContractModel):
    version: Literal[1] = 1
    method_id: Literal["cfrna_peak_calling"] = METHOD_ID
    molecular_material: Literal["cfRNA"]
    representation: Literal["transcript_aligned_fragments", "transcript_aligned_bam"]
    library_strategy: Text
    assay_protocol: Text
    specimen_type: Text
    reference_build: Text
    annotation_version: Text
    strandness: Literal["forward", "reverse", "unstranded"]
    alignment_orientation: Literal["transcript_forward_normalized"]
    molecule_unit: Literal["single_end_read"]
    coordinates: Literal["zero_based_half_open"]
    duplicate_policy: Literal["retained", "position_deduplicated", "umi_deduplicated"]
    multimap_policy: Literal["unique_only", "preassigned_weights", "independent_local_bin_em"]
    assignment_provenance: Text | None = None
    purpose: Literal["supervised_train_discovery", "descriptive_all_samples"]
    source_kind: Literal["observed_assay", "synthetic_fixture", "author_reference"]
    reference_table: Text
    reference_table_sha256: SHA256
    fasta: Text
    fasta_sha256: SHA256
    samples: tuple[PeakSample, ...] = Field(min_length=1, max_length=500)
    parameters: PeakParameters = Field(default_factory=PeakParameters)

    @model_validator(mode="after")
    def scientific_boundaries(self) -> "PeakManifest":
        ids = [s.sample_id for s in self.samples]
        if len(ids) != len(set(ids)):
            raise ValueError("Sample IDs must be unique.")
        if any(i in {"fasta", "reference_table"} or i.endswith("_index") for i in ids):
            raise ValueError("Sample IDs cannot collide with reserved resource identities.")
        if self.representation == "transcript_aligned_bam" and any(not s.input_index for s in self.samples):
            raise ValueError("Each BAM requires an explicit hash-verified index resource.")
        if self.representation != "transcript_aligned_bam" and any(s.input_index or s.input_index_sha256 for s in self.samples):
            raise ValueError("Fragment TSV inputs do not use BAM index resources.")
        if self.multimap_policy == "preassigned_weights" and not self.assignment_provenance:
            raise ValueError("Preassigned multi-map weights require explicit external assignment provenance; EM is not run here.")
        if self.purpose == "supervised_train_discovery":
            if any(s.patient_id is None for s in self.samples):
                raise ValueError("Supervised discovery requires actual patient identities for partition checks; unknown IDs cannot be inferred.")
            if not any(s.role == "train" for s in self.samples) or any(s.role == "descriptive" for s in self.samples):
                raise ValueError("Supervised discovery requires explicit train and held-out sample roles.")
            roles: dict[str, set[str]] = defaultdict(set)
            for sample in self.samples:
                roles[sample.patient_id].add(sample.role)
            if any(len(v) != 1 for v in roles.values()):
                raise ValueError("A patient's samples cannot cross train/validation/test partitions.")
        elif any(s.role != "descriptive" for s in self.samples):
            raise ValueError("Whole-cohort descriptive discovery requires every sample to be explicitly descriptive.")
        return self


def sha256_file(path: Path, *, cancel_event: Any = None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024**2), b""):
            _check_cancel(cancel_event)
            digest.update(block)
    return digest.hexdigest()


def _input_path(parent: Path, raw: str, limit: int) -> Path:
    relative = Path(raw.replace("\\", "/"))
    if relative.is_absolute() or ".." in relative.parts or ":" in raw:
        raise ValueError("Inputs must be relative paths inside the manifest's source.")
    path = (parent / relative).resolve()
    if not path.is_relative_to(parent) or not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise ValueError("Input is absent, escapes its source, or exceeds its bounded input budget.")
    return path


def read_peak_manifest(path: str | Path) -> PeakManifest:
    path = Path(path).resolve()
    if not 0 < path.stat().st_size <= 256000:
        raise ValueError("Peak manifest exceeds the bounded 256 KB metadata limit.")
    return PeakManifest.model_validate_json(path.read_text(encoding="utf-8"))


def read_reference(table: Path, fasta: Path, parameters: PeakParameters) -> dict[str, dict[str, Any]]:
    """Verify exact transcript IDs/lengths against the declared FASTA.

    Genomic projection remains optional and explicit; synthetic transcript IDs
    or a species label cannot supply a missing genome map.
    """
    reference = {}
    with table.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        required = {"transcript_id", "length_nt", "transcript_type"}
        if not required.issubset(reader.fieldnames or ()):
            raise ValueError("Reference table requires transcript_id, length_nt and transcript_type.")
        for row in reader:
            tx, length = row["transcript_id"], int(row["length_nt"])
            if not tx or tx in reference or not 1 <= length <= parameters.max_transcript_nt or len(reference) >= 100000:
                raise ValueError("Reference IDs/lengths are duplicate or exceed the bounded scope.")
            item = dict(row)
            item["length_nt"] = length
            # Optional exons: genomic half-open blocks in transcript order.
            if row.get("exons_json"):
                exons = json.loads(row["exons_json"])
                if not row.get("chrom") or row.get("strand") not in {"+", "-"} or not isinstance(exons, list) or not exons:
                    raise ValueError("Genomic mapping needs chromosome, strand and exon blocks.")
                if any(not isinstance(e, list) or len(e) != 2 or any(type(n) is not int for n in e) or not 0 <= e[0] < e[1] for e in exons):
                    raise ValueError("Invalid genomic exon blocks.")
                if sum(e[1] - e[0] for e in exons) != length:
                    raise ValueError("Exon lengths differ from the FASTA transcript length.")
                for a, b in zip(exons[:-1], exons[1:]):
                    if (row["strand"] == "+" and a[1] > b[0]) or (row["strand"] == "-" and a[0] < b[1]):
                        raise ValueError("Genomic exons must be disjoint and ordered in transcript orientation.")
                item["exons"] = exons
            reference[tx] = item
    lengths: dict[str, int] = {}
    current = None
    with fasta.open(encoding="ascii") as stream:
        for line in stream:
            line = line.strip()
            if not line:
                continue
            if line.startswith(">"):
                current = line[1:].split()[0]
                if current in lengths:
                    raise ValueError("FASTA contains duplicate transcript identities.")
                lengths[current] = 0
            else:
                if current is None or any(c not in "ACGTUNacgtun" for c in line):
                    raise ValueError("Invalid or unsupported FASTA nucleotide sequence.")
                lengths[current] += len(line)
    if not reference or lengths != {tx: row["length_nt"] for tx, row in reference.items()}:
        raise ValueError("FASTA and annotation transcript identities/lengths must agree exactly.")
    return reference


def project_peak(peak: Peak | ConsensusPeak, annotation: dict[str, Any]) -> list[tuple[str, int, int, str]] | None:
    if "exons" not in annotation:
        return None
    blocks, offset = [], 0
    for left, right in annotation["exons"]:
        length = right - left
        start, end = max(peak.start, offset), min(peak.end, offset + length)
        if start < end:
            if annotation["strand"] == "+":
                a, b = left + start - offset, left + end - offset
            else:
                a, b = right - (end - offset), right - (start - offset)
            blocks.append((annotation["chrom"], a, b, annotation["strand"]))
        offset += length
    return blocks


def validate_fragments(fragments: tuple[Fragment, ...] | list[Fragment], length: int, parameters: PeakParameters) -> None:
    if not 1 <= length <= parameters.max_transcript_nt or len(fragments) > parameters.max_group_fragments:
        raise ValueError("Transcript or aligned fragment group exceeds the bounded CPU scope.")
    for read in fragments:
        if not read.read_id or type(read.start) is not int or type(read.end) is not int or not 0 <= read.start < read.end <= length:
            raise ValueError("Fragment coordinates must fit the declared zero-based half-open transcript.")
        if not math.isfinite(read.weight) or not 0 < read.weight <= 1:
            raise ValueError("Assignment weights must be finite and within (0,1].")


def coverage_depth(length: int, fragments: tuple[Fragment, ...] | list[Fragment], *,
                   parameters: PeakParameters | None = None) -> np.ndarray:
    parameters = parameters or PeakParameters()
    validate_fragments(fragments, length, parameters)
    difference = np.zeros(length + 1, dtype=float)
    for read in fragments:
        difference[read.start] += read.weight
        difference[read.end] -= read.weight
    values = np.cumsum(difference[:-1])
    values[np.abs(values) < 1e-10] = 0
    return values


def _overlap(read: Fragment, start: int, end: int, *, author_endpoint_compat: bool = False) -> bool:
    return read.end >= start and read.start <= end if author_endpoint_compat else read.end > start and read.start < end


def permutation_background(length: int, fragments: tuple[Fragment, ...] | list[Fragment], parameters: PeakParameters,
                           rng: np.random.RandomState, *, cancel_event: Any = None,
                           progress_callback: Any = None) -> tuple[float, dict[float, float]]:
    """Pooled positive-position empirical tail, including the observed profile.

    This is not a Benjamini-Hochberg FDR or a patient-level probability. Unlike
    the original unit-score shuffler, fractional assignment mass is preserved.
    """
    if not fragments or len(fragments) <= 5:
        return parameters.min_cov, {}
    histogram: dict[float, int] = defaultdict(int)
    def accumulate(signal):
        heights, counts = np.unique(np.round(signal[signal > 1e-10], 10), return_counts=True)
        for height, count in zip(heights, counts, strict=True):
            histogram[float(height)] += int(count)
    accumulate(_clipped_depth(length, fragments))
    read_lengths = np.array([r.end - r.start for r in fragments], dtype=np.int64)
    weights = np.array([r.weight for r in fragments], dtype=float)
    for iteration in range(parameters.iterations):
        _check_cancel(cancel_event)
        # Vectorized discrete uniform start over [-read_length, transcript_length).
        # This has the published distribution, not bit-for-bit randint draws.
        starts = np.floor(rng.random_sample(len(fragments)) * (length + read_lengths) - read_lengths).astype(np.int64)
        accumulate(_depth_from_arrays(length, starts, starts + read_lengths, weights))
        if progress_callback and (iteration == 0 or (iteration + 1) % 10 == 0):
            progress_callback({"stage": "peak_background", "message": f"Pooled coverage background: {iteration + 1}/{parameters.iterations} permutations."})
    if not histogram:
        return parameters.min_cov, {}
    heights = sorted(histogram)
    denominator = sum(histogram.values())
    cumulative = np.cumsum([histogram[h] for h in heights][::-1])[::-1] / denominator
    tail = dict(zip(heights, (float(x) for x in cumulative), strict=True))
    nonsignificant = [h for h in heights if tail[h] > parameters.permutation_p]
    threshold = max(nonsignificant) if nonsignificant else float(np.percentile(heights, 95))
    return max(parameters.min_cov, threshold), tail


def _clipped_depth(length: int, fragments: tuple[Fragment, ...] | list[Fragment]) -> np.ndarray:
    starts = np.array([r.start for r in fragments], dtype=np.int64)
    ends = np.array([r.end for r in fragments], dtype=np.int64)
    weights = np.array([r.weight for r in fragments], dtype=float)
    return _depth_from_arrays(length, starts, ends, weights)


def _depth_from_arrays(length: int, starts: np.ndarray, ends: np.ndarray, weights: np.ndarray) -> np.ndarray:
    difference = np.zeros(length + 1, dtype=float)
    starts, ends = np.maximum(0, starts), np.minimum(length, ends)
    valid = starts < ends
    np.add.at(difference, starts[valid], weights[valid])
    np.add.at(difference, ends[valid], -weights[valid])
    return np.cumsum(difference[:-1])


def plateau_maxima(signal: np.ndarray) -> list[int]:
    """Midpoints of maximal plateaus, including transcript-edge maxima."""
    if not len(signal):
        return []
    transitions = np.r_[0, np.flatnonzero(np.diff(signal) != 0) + 1, len(signal)]
    positions = []
    for start, end in zip(transitions[:-1], transitions[1:], strict=True):
        value = signal[start]
        if value > 0 and (start == 0 or value > signal[start - 1]) and (end == len(signal) or value > signal[end]):
            positions.append((int(start) + int(end) - 1) // 2)
    return positions


def candidate_regions(signal: np.ndarray, parameters: PeakParameters) -> list[tuple[int, int]]:
    step = parameters.bin_width // 2
    regions: list[tuple[int, int]] = []
    for start in range(0, len(signal), step):
        end = min(start + parameters.bin_width, len(signal))
        if float(signal[start:end].mean()) > parameters.min_cov:
            if regions and regions[-1][1] >= start:
                regions[-1] = (regions[-1][0], max(end, regions[-1][1]))
            else:
                regions.append((start, end))
    return regions


def resolve_maxima(signal: np.ndarray, maxima: list[int], parameters: PeakParameters) -> list[int]:
    if not parameters.recursive_maxima_elimination:
        return maxima
    maxima = list(maxima)
    while len(maxima) > 1:
        removed = False
        for index in range(len(maxima) - 1):
            a, b = maxima[index:index + 2]
            valley = float(signal[a + 1:b].min()) if b > a + 1 else min(signal[a], signal[b])
            if b - a <= 500 and valley > parameters.decay * min(signal[a], signal[b]):
                del maxima[index if signal[a] < signal[b] else index + 1]
                removed = True
                break
        if not removed:
            break
    return maxima


def gini_coefficient(values: np.ndarray) -> float:
    if not len(values) or float(values.sum()) == 0:
        return 0.0
    ordered = np.sort(values)
    n = len(ordered)
    return float((2 * np.dot(np.arange(1, n + 1), ordered) / ordered.sum() - n - 1) / n)


def poisson_tail(read_mass: float, background_mass: float, region_length: int, background_length: int) -> float:
    from scipy.stats import poisson
    if region_length <= 0 or background_length <= 0 or read_mass < 0 or background_mass < 0:
        raise ValueError("Poisson tail requires valid region lengths and nonnegative read counts.")
    if not math.isclose(read_mass, round(read_mass), abs_tol=1e-8) or not math.isclose(background_mass, round(background_mass), abs_tol=1e-8):
        raise ValueError("An integer-count Poisson test cannot silently treat fractional assignment mass as integer reads.")
    lam = 1 + background_mass * region_length / background_length
    return float(poisson.sf(round(read_mass), lam))  # published strict-greater tail


def call_transcript_peaks(transcript_id: str, length: int, fragments: tuple[Fragment, ...] | list[Fragment],
                          parameters: PeakParameters | None = None, *, cancel_event: Any = None,
                          progress_callback: Any = None) -> list[Peak]:
    parameters = parameters or PeakParameters()
    signal = coverage_depth(length, fragments, parameters=parameters)
    _check_cancel(cancel_event)
    if not len(signal) or signal.max() <= parameters.min_cov:
        return []
    rng = np.random.RandomState(parameters.seed)
    global_bg, global_tail = permutation_background(length, fragments, parameters, rng, cancel_event=cancel_event, progress_callback=progress_callback)
    peaks = []
    for region_start, region_end in candidate_regions(signal, parameters):
        maxima = [p + region_start for p in plateau_maxima(signal[region_start:region_end]) if signal[p + region_start] > parameters.min_cov]
        maxima = resolve_maxima(signal, maxima, parameters)
        valleys = []
        for a, b in zip(maxima[:-1], maxima[1:]):
            segment = signal[a + 1:b]
            if len(segment):
                matches = np.flatnonzero(segment == segment.min())
                valleys.append(a + 1 + int(matches[(len(matches) - 1) // 2]))
            else:
                valleys.append(b)
        for index, summit in enumerate(maxima):
            _check_cancel(cancel_event)
            lower = region_start if index == 0 else valleys[index - 1]
            upper = region_end if index == len(maxima) - 1 else valleys[index]
            background, tail = global_bg, global_tail
            fold = 1
            if parameters.background_mode == "local":
                block_start, block_end = summit, summit + 1
                while block_start > lower and signal[block_start - 1] >= parameters.min_cov:
                    block_start -= 1
                while block_end < length and signal[block_end] >= parameters.min_cov:
                    block_end += 1
                width = block_end - block_start
                if width <= 10:
                    continue
                sampled = rng.choice(signal[block_start:block_end], min(500, width), replace=False)
                fold = int(3 + 47 * (1 - math.log2(gini_coefficient(sampled) + 1)))
                span = min(length, max(width, fold * width))
                bg_start = max(0, min(length - span, (block_start + block_end - span) // 2))
                bg_end = bg_start + span
                selected = [r for r in fragments if _overlap(r, block_start, block_end)]
                relative = [Fragment(r.read_id, r.start - bg_start, r.end - bg_start, r.weight) for r in selected]
                background, tail = permutation_background(span, relative, parameters, rng, cancel_event=cancel_event, progress_callback=progress_callback)
            if signal[summit] <= background:
                continue
            cutoff = background if parameters.boundary == "background" else parameters.decay * signal[summit]
            start, end = summit, summit + 1
            left_valley = parameters.min_cov if index == 0 else signal[lower]
            right_valley = parameters.min_cov if index == len(maxima) - 1 else signal[upper]
            while start > lower and signal[start - 1] >= max(cutoff, left_valley):
                start -= 1
            while end < upper and signal[end] >= max(cutoff, right_valley):
                end += 1
            author_end = end - 1
            compat = parameters.coordinate_policy == "author_endpoint_compat"
            effective_length = end - start - (1 if compat else 0)
            if not parameters.min_peak_length <= effective_length <= parameters.max_peak_length:
                continue
            query_end = author_end if compat else end
            mass = sum(r.weight for r in fragments if _overlap(r, start, query_end, author_endpoint_compat=compat))
            if parameters.background_mode == "local":
                pad = int((max(10, fold) - 1) * .5 * effective_length)
                a, b = max(0, start - pad), min(length, query_end + pad)
            else:
                a, b = 0, length
            background_mass = sum(r.weight for r in fragments if _overlap(r, a, b, author_endpoint_compat=compat))
            fractional = any(not math.isclose(r.weight, 1.0) for r in fragments)
            if fractional and parameters.poisson_p != 1:
                raise ValueError("Fractional multi-map weights require explicitly skipping the integer Poisson filter.")
            pvalue = None if fractional else poisson_tail(mass, background_mass, effective_length, b - a)
            if pvalue is not None and pvalue > parameters.poisson_p:
                continue
            height = float(signal[summit])
            p_tail = tail.get(round(height, 10))
            if p_tail is None and tail and height > max(tail):
                p_tail = 0.0
            peaks.append(Peak(transcript_id, start, end, summit, height, background, p_tail, pvalue, author_end, mass))
    return peaks


def build_consensus(peaks_by_sample: dict[str, list[Peak]], discovery_samples: tuple[str, ...],
                    parameters: PeakParameters) -> list[ConsensusPeak]:
    if not discovery_samples or len(discovery_samples) != len(set(discovery_samples)):
        raise ValueError("Consensus discovery requires unique, explicit source samples.")
    threshold = math.ceil(parameters.min_sample_fraction * len(discovery_samples))
    events: dict[str, dict[int, list[tuple[str, int]]]] = defaultdict(lambda: defaultdict(list))
    for sample in discovery_samples:
        for peak in peaks_by_sample.get(sample, []):
            events[peak.transcript_id][peak.start].append((sample, 1))
            events[peak.transcript_id][peak.end].append((sample, -1))
    result = []
    for tx in sorted(events):
        active: dict[str, int] = defaultdict(int)
        points = sorted(events[tx])
        regions = []
        for pos, end in zip(points[:-1], points[1:]):
            for sample, change in events[tx][pos]:
                active[sample] += change
            support = sum(count > 0 for count in active.values())
            if support >= threshold:
                if regions and regions[-1][1] == pos:
                    regions[-1] = (regions[-1][0], end, min(support, regions[-1][2]), max(support, regions[-1][3]))
                else:
                    regions.append((pos, end, support, support))
        for start, end, low, high in regions:
            if parameters.min_peak_length <= end - start <= parameters.max_peak_length:
                key = hashlib.sha256(f"{tx}\0{start}\0{end}".encode()).hexdigest()[:16]
                result.append(ConsensusPeak(f"peak_{key}", tx, start, end, low, high))
    return result


def quantify_regions(fragments: list[Fragment], peaks: list[ConsensusPeak], policy: str) -> tuple[np.ndarray, float]:
    counts = np.zeros(len(peaks), dtype=float)
    union_mass = 0.0
    for read in fragments:
        overlaps = [(i, min(read.end, peak.end) - max(read.start, peak.start)) for i, peak in enumerate(peaks) if _overlap(read, peak.start, peak.end)]
        if overlaps:
            union_mass += read.weight
            if policy == "exclusive_max_overlap":
                i = max(overlaps, key=lambda value: (value[1], -value[0]))[0]
                counts[i] += read.weight
            elif policy == "all_overlaps":
                for i, _ in overlaps:
                    counts[i] += read.weight
            else:
                raise ValueError("Unknown quantification count policy.")
    return counts, union_mass


def _fragment_groups(path: Path, spec: PeakManifest, reference: dict[str, dict[str, Any]], *, cancel_event: Any = None, index_path: Path | None = None):
    """One transcript group at a time; no whole-BAM alignment list."""
    if spec.representation == "transcript_aligned_bam":
        import pysam
        with pysam.AlignmentFile(str(path), "rb", index_filename=str(index_path) if index_path else None) as bam:
            if bam.header.to_dict().get("HD", {}).get("SO") != "coordinate" or not bam.has_index():
                raise ValueError("BAM requires a coordinate-sorted header and a readable index.")
            if dict(zip(bam.references, bam.lengths, strict=True)) != {tx: row["length_nt"] for tx, row in reference.items()}:
                raise ValueError("BAM reference identities/lengths differ from the declared FASTA.")
            for tx in bam.references:
                group = []
                for read in bam.fetch(tx):
                    _check_cancel(cancel_event)
                    if read.is_unmapped:
                        continue
                    if read.is_paired or read.is_secondary or read.is_supplementary or read.is_reverse:
                        raise ValueError("Only transcript-forward, single-end primary alignments are supported; normalize or declare a separate adapter.")
                    if any(op not in {0, 7, 8, 4, 5} for op, _ in read.cigartuples or ()):
                        raise ValueError("Spliced/gapped BAM records require an explicit block-aware adapter.")
                    if spec.multimap_policy == "unique_only" and not read.has_tag("NH"):
                        raise ValueError("Unique-only BAM needs NH=1 tags; uniqueness cannot be inferred from missing metadata.")
                    nh = read.get_tag("NH") if read.has_tag("NH") else 1
                    if nh != 1:
                        raise ValueError("BAM multi-map alignments need external EM reassignment and a verified unit-score export.")
                    group.append(Fragment(read.query_name, int(read.reference_start), int(read.reference_end)))
                    if len(group) > spec.parameters.max_group_fragments:
                        raise ValueError("BAM transcript group exceeds the bounded fragment budget.")
                yield tx, group
    else:
        last_key, tx, group = None, None, []
        with path.open(newline="", encoding="utf-8") as stream:
            reader = csv.DictReader(stream, delimiter="\t")
            if set(reader.fieldnames or ()) != {"transcript_id", "read_id", "start", "end", "weight"}:
                raise ValueError("Aligned-fragment TSV requires transcript_id, read_id, start, end, weight only; a gene matrix is not an input.")
            for row in reader:
                _check_cancel(cancel_event)
                key = (row["transcript_id"], int(row["start"]), int(row["end"]))
                if key[0] not in reference or (last_key is not None and key < last_key):
                    raise ValueError("Fragment TSV must be sorted by declared transcript_id, start and end.")
                if tx is not None and key[0] != tx:
                    yield tx, group
                    group = []
                tx, last_key = key[0], key
                group.append(Fragment(row["read_id"], key[1], key[2], float(row["weight"])))
                if len(group) > spec.parameters.max_group_fragments:
                    raise ValueError("Aligned transcript group exceeds the bounded fragment budget.")
            if tx is not None:
                yield tx, group


def _check_assignments(mass_by_read: dict[str, float], spec: PeakManifest) -> None:
    if any(not math.isclose(mass, 1, abs_tol=1e-6) for mass in mass_by_read.values()):
        raise ValueError("Each read's declared aligned assignment mass must sum to one; duplicated or incomplete multi-map records cannot be silently counted.")
    if len(mass_by_read) > 2000000:
        raise ValueError("Sample exceeds the bounded two-million-read assignment audit.")


def em_reassign(candidates: list[AlignmentCandidate], reference_lengths: dict[str, int],
                parameters: PeakParameters | None = None, *, pseudocount: float = .001,
                cancel_event: Any = None, progress_callback: Any = None) -> tuple[dict[str, list[Fragment]], dict[str, Any]]:
    """Independent multinomial EM on fixed transcript-local bins.

    Each read is an observation with a fixed set of compatible alignments. E:
    r_ij = theta_j * likelihood_ij / sum_k(theta_k * likelihood_ik). M:
    theta_j = (unique_j + sum_i r_ij + pseudocount) / total. Equal candidate
    likelihoods are declared, not inferred from MAPQ. This is NOT CLAM's exact
    density/realigner algorithm and does not reconstruct missing alignments.
    """
    parameters = parameters or PeakParameters()
    if not math.isfinite(pseudocount) or not 0 < pseudocount <= 1 or len(candidates) > 200000:
        raise ValueError("EM pseudocount or candidate budget is invalid.")
    by_read: dict[str, list[AlignmentCandidate]] = defaultdict(list)
    identities = set()
    for c in candidates:
        _check_cancel(cancel_event)
        identity = (c.read_id, c.transcript_id, c.start, c.end)
        if identity in identities or c.transcript_id not in reference_lengths:
            raise ValueError("EM alignments are duplicate or reference an undeclared transcript.")
        validate_fragments([Fragment(c.read_id, c.start, c.end)], reference_lengths[c.transcript_id], parameters)
        identities.add(identity)
        by_read[c.read_id].append(c)
        if len(by_read[c.read_id]) > 100 or len(by_read) > 50000:
            raise ValueError("EM exceeds the bounded 100-alignments-per-read or 50000-read scope.")
    if not by_read:
        return {}, {"method": "independent_local_bin_em", "converged": True, "iterations": 0, "read_count": 0, "ambiguous_reads": 0, "objective": []}
    bin_keys = sorted({(c.transcript_id, ((c.start + c.end - 1) // 2) // parameters.em_window_nt) for c in candidates})
    bin_index = {key: i for i, key in enumerate(bin_keys)}
    unique = np.zeros(len(bin_keys), dtype=float)
    ambiguous, weights = [], []
    for read, choices in by_read.items():
        indices = np.array([bin_index[(c.transcript_id, ((c.start + c.end - 1) // 2) // parameters.em_window_nt)] for c in choices])
        if len(choices) == 1:
            unique[indices[0]] += 1
        else:
            ambiguous.append((read, choices, indices))
            weights.append(np.full(len(choices), 1 / len(choices)))
    def abundances(current):
        sufficient = unique + pseudocount
        for (_, _, indices), probabilities in zip(ambiguous, current, strict=True):
            np.add.at(sufficient, indices, probabilities)
        return sufficient / sufficient.sum()
    def objective(theta):
        value = float(np.dot(unique + pseudocount, np.log(theta)))
        for _, choices, indices in ambiguous:
            value += math.log(float(theta[indices].sum()) / len(choices))
        return value
    theta = abundances(weights)
    objectives = [objective(theta)]
    converged, delta, iteration = not ambiguous, 0.0, 0
    for iteration in range(1, parameters.em_max_iterations + 1):
        _check_cancel(cancel_event)
        if not ambiguous:
            iteration = 0
            break
        updated = [theta[indices] / theta[indices].sum() for _, _, indices in ambiguous]
        delta = float(sum(np.abs(a - b).sum() for a, b in zip(updated, weights, strict=True)) / len(ambiguous))
        weights, theta = updated, abundances(updated)
        score = objective(theta)
        if score + 1e-9 < objectives[-1]:
            raise RuntimeError("Independent EM objective decreased; no assignments were published.")
        objectives.append(score)
        if progress_callback and (iteration == 1 or iteration % 10 == 0):
            progress_callback({"stage": "peak_em", "message": f"Local-bin EM iteration {iteration}; mean assignment change {delta:.3g}."})
        if delta <= parameters.em_tolerance:
            converged = True
            break
    assigned: dict[str, list[Fragment]] = defaultdict(list)
    for choices in by_read.values():
        if len(choices) == 1:
            c = choices[0]
            assigned[c.transcript_id].append(Fragment(c.read_id, c.start, c.end))
    for (_, choices, _), probabilities in zip(ambiguous, weights, strict=True):
        for c, probability in zip(choices, probabilities, strict=True):
            assigned[c.transcript_id].append(Fragment(c.read_id, c.start, c.end, float(probability)))
    for group in assigned.values():
        group.sort(key=lambda r: (r.start, r.end, r.read_id))
    diagnostics = {"method": "independent_local_bin_em", "converged": converged, "iterations": iteration,
                   "read_count": len(by_read), "ambiguous_reads": len(ambiguous), "mean_assignment_change": delta,
                   "bin_width_nt": parameters.em_window_nt, "pseudocount": pseudocount, "objective": objectives,
                   "assignment_mass": float(sum(r.weight for group in assigned.values() for r in group)),
                   "limits": "Equal candidate likelihood; sample-local fixed bins; not the author's CLAM/KDE realigner; no missing alignments recovered."}
    if not math.isclose(diagnostics["assignment_mass"], len(by_read), abs_tol=1e-6):
        raise RuntimeError("EM did not conserve read assignment mass.")
    return dict(assigned), diagnostics


def run_cfrna_peak_calling(manifest_path: str | Path, output_dir: str | Path, *, cancel_event: Any = None,
                         progress_callback: Any = None) -> dict[str, Any]:
    from .cfrna_peak_task_adapter import _source_profile_v2
    if _source_profile_v2(manifest_path):
        from .cfrna_peak_source_profile import run_source_peak_task
        return run_source_peak_task(manifest_path, output_dir, cancel_event=cancel_event,
            progress_callback=progress_callback)
    def progress(stage, message):
        _check_cancel(cancel_event)
        if progress_callback:
            progress_callback({"stage": stage, "message": message})
    progress("peak_preflight", "Verifying declared libraries, sample roles, reference identities and input hashes.")
    manifest = Path(manifest_path).resolve()
    payload = manifest.read_bytes()
    spec = read_peak_manifest(manifest)
    parent = manifest.parent
    table = _input_path(parent, spec.reference_table, 16 * 1024**2)
    fasta = _input_path(parent, spec.fasta, 64 * 1024**2)
    paths = {"reference_table": table, "fasta": fasta}
    expected = {"reference_table": spec.reference_table_sha256, "fasta": spec.fasta_sha256}
    for sample in spec.samples:
        paths[sample.sample_id] = _input_path(parent, sample.input, 256 * 1024**2)
        expected[sample.sample_id] = sample.input_sha256
        if sample.input_index:
            paths[sample.sample_id + "_index"] = _input_path(parent, sample.input_index, 16 * 1024**2)
            expected[sample.sample_id + "_index"] = sample.input_index_sha256
    if any(sha256_file(path, cancel_event=cancel_event) != expected[key] for key, path in paths.items()):
        raise ValueError("A scientific input no longer matches its exact manifest SHA256.")
    reference = read_reference(table, fasta, spec.parameters)
    output = Path(output_dir).resolve()
    if output.is_relative_to(parent):
        raise ValueError("Peak output must be outside the read-only input source.")
    if output.exists():
        raise FileExistsError("Peak output already exists; previous results will not be overwritten.")
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = output.with_name(f".{output.name}.staging-{uuid4().hex}")
    staging.mkdir()
    try:
        analysis_paths = dict(paths)
        working_spec = spec
        em_diagnostics = {}
        if spec.multimap_policy == "independent_local_bin_em":
            if spec.representation != "transcript_aligned_fragments":
                raise ValueError("Independent EM requires all candidate alignments in the explicit fragment TSV; primary-only BAM cannot reconstruct them.")
            working_spec = spec.model_copy(update={"multimap_policy": "preassigned_weights", "assignment_provenance": "Independent local-bin EM implementation v1"})
            for sample in spec.samples:
                progress("peak_em", f"Validating all supplied alignment candidates for sample {sample.sample_id}.")
                candidates = []
                for tx, group in _fragment_groups(paths[sample.sample_id], spec, reference, cancel_event=cancel_event):
                    if any(r.weight != 1 for r in group):
                        raise ValueError("EM candidate inputs use weight=1 before reassignment; do not mix preassigned probabilities with candidate likelihoods.")
                    candidates.extend(AlignmentCandidate(r.read_id, tx, r.start, r.end) for r in group)
                    if len(candidates) > 200000:
                        raise ValueError("EM candidate budget exceeds the bounded independent scope.")
                assigned, diagnostic = em_reassign(candidates, {tx: r["length_nt"] for tx, r in reference.items()}, spec.parameters,
                                                     cancel_event=cancel_event, progress_callback=progress_callback)
                if not diagnostic["converged"]:
                    raise ValueError("EM did not converge within its declared iteration budget; no downstream peak result is published.")
                target = staging / f"assignments-{hashlib.sha256(sample.sample_id.encode()).hexdigest()[:16]}.tsv"
                with target.open("w", newline="") as stream:
                    writer = csv.writer(stream, delimiter="\t")
                    writer.writerow(["transcript_id", "read_id", "start", "end", "weight"])
                    for tx in sorted(assigned):
                        for read in assigned[tx]:
                            writer.writerow([tx, read.read_id, read.start, read.end, read.weight])
                analysis_paths[sample.sample_id] = target
                em_diagnostics[sample.sample_id] = {**diagnostic, "assignment_sha256": sha256_file(target), "assignment_file": target.name}
        discovery = tuple(s.sample_id for s in spec.samples if spec.purpose == "descriptive_all_samples" or s.role == "train")
        by_sample, qc, profiles = {}, {}, []
        # Even held-out inputs are validated, but never enter peak discovery.
        for sample in spec.samples:
            progress("peak_discovery", f"Inspecting sample {sample.sample_id}; discovery uses declared training samples only when supervised.")
            peaks, mass_by_read, total_mass, total_nt = [], defaultdict(float), 0.0, 0.0
            for tx, group in _fragment_groups(analysis_paths[sample.sample_id], working_spec, reference, cancel_event=cancel_event,
                                             index_path=paths.get(sample.sample_id + "_index")):
                validate_fragments(group, reference[tx]["length_nt"], spec.parameters)
                for read in group:
                    if working_spec.multimap_policy == "unique_only" and (read.weight != 1 or read.read_id in mass_by_read):
                        raise ValueError("Unique-only inputs contain ambiguous, duplicated or fractional assignments.")
                    mass_by_read[read.read_id] += read.weight
                    total_mass += read.weight
                    total_nt += (read.end - read.start) * read.weight
                    if len(mass_by_read) > 2000000:
                        raise ValueError("Sample exceeds its bounded assignment-audit budget.")
                if sample.sample_id in discovery:
                    called = call_transcript_peaks(tx, reference[tx]["length_nt"], group, spec.parameters, cancel_event=cancel_event, progress_callback=progress_callback)
                    peaks.extend(called)
                    if len(profiles) < 6 and called:
                        profiles.append((sample.sample_id, tx, coverage_depth(reference[tx]["length_nt"], group, parameters=spec.parameters), called))
            _check_assignments(mass_by_read, spec)
            by_sample[sample.sample_id] = peaks
            qc[sample.sample_id] = {"role": sample.role, "patient_id": sample.patient_id, "unique_read_ids": len(mass_by_read),
                                    "assignment_mass": total_mass, "coverage_nt_mass": total_nt, "discovered_peaks": len(peaks),
                                    "discovery_used": sample.sample_id in discovery}
        consensus = build_consensus(by_sample, discovery, spec.parameters)
        progress("peak_freeze", f"Freezing {len(consensus)} recurrent regions before any held-out quantification.")
        if len(consensus) * len(spec.samples) > 10000000:
            raise ValueError("Consensus matrix exceeds the bounded ten-million-cell budget.")
        feature_payload = {"reference_sha256": spec.fasta_sha256, "annotation_sha256": spec.reference_table_sha256,
                           "purpose": spec.purpose, "discovery_samples": discovery, "parameters": spec.parameters.model_dump(),
                           "regions": [asdict(p) for p in consensus]}
        feature_hash = hashlib.sha256(json.dumps(feature_payload, sort_keys=True).encode()).hexdigest()
        (staging / "frozen_features.json").write_text(json.dumps({**feature_payload, "feature_definition_hash": feature_hash}, indent=2) + "\n")
        index_by_tx: dict[str, list[int]] = defaultdict(list)
        for i, peak in enumerate(consensus):
            index_by_tx[peak.transcript_id].append(i)
        matrix = np.zeros((len(spec.samples), len(consensus)))
        for row, sample in enumerate(spec.samples):
            progress("peak_quantification", f"Quantifying frozen regions in sample {sample.sample_id}.")
            assigned = 0.0
            for tx, group in _fragment_groups(analysis_paths[sample.sample_id], working_spec, reference, cancel_event=cancel_event,
                                             index_path=paths.get(sample.sample_id + "_index")):
                indices = index_by_tx.get(tx, [])
                counts, union = quantify_regions(group, [consensus[i] for i in indices], spec.parameters.count_policy)
                matrix[row, indices] = counts
                assigned += union
            qc[sample.sample_id].update({"mass_overlapping_any_consensus": assigned, "matrix_count_mass": float(matrix[row].sum())})
        with (staging / "counts.csv").open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["sample_id", *[p.peak_id for p in consensus]])
            for sample, counts in zip(spec.samples, matrix, strict=True):
                writer.writerow([sample.sample_id, *counts.tolist()])
        with (staging / "sample_peaks.csv").open("w", newline="") as stream:
            fields = ["sample_id", *Peak.__dataclass_fields__, "genomic_blocks_json"]
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            for sample in spec.samples:
                for peak in by_sample[sample.sample_id]:
                    writer.writerow({"sample_id": sample.sample_id, **asdict(peak),
                                     "genomic_blocks_json": json.dumps(project_peak(peak, reference[peak.transcript_id]))})
        (staging / "qc.json").write_text(json.dumps(qc, indent=2, allow_nan=False) + "\n")
        from liquidbiopsy_agent.visualization.figure_export import save_figure
        from liquidbiopsy_agent.visualization.figure_style import PRIMARY, group_styles, plot_context, style_axes
        with plot_context():
            import matplotlib
            progress("peak_report", "Rendering observed coverage and peak-length QC; preserving scope and input provenance.")
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            fig, axes = plt.subplots(2, 1, figsize=(9, 6))
            lengths = [p.end - p.start for peaks in by_sample.values() for p in peaks]
            if lengths:
                axes[0].hist(lengths, bins=min(30, max(1, len(set(lengths)))), color=PRIMARY)
            else:
                axes[0].text(.5, .5, "No peaks passed the declared filters", ha="center", transform=axes[0].transAxes)
            axes[0].set(xlabel="Normalized peak length (nt)", ylabel="Discovered peaks")
            styles = group_styles([f"{sample}: {tx}" for sample, tx, signal, peaks in profiles])
            for sample, tx, signal, peaks in profiles:
                label = f"{sample}: {tx}"
                style = styles[label]
                axes[1].plot(np.arange(len(signal)), signal, label=label, alpha=.8,
                             color=style["color"], linestyle=style["linestyle"])
            if profiles:
                axes[1].legend(fontsize=9.5)
            axes[1].set(xlabel="Transcript coordinate (nt, zero-based)", ylabel="Aligned assignment depth")
            for axis in axes: style_axes(axis, grid="y")
            fig.tight_layout()
            save_figure(fig, staging / "peak_qc.png", dpi=140)
            plt.close(fig)
        limits = ["V1 independent research implementation; no original raw-cohort or author-output validation (V3/V4).",
                  "External alignment, library normalization and duplicate handling are not executed here; EM runs only when explicitly selected with complete candidate alignments.",
                  "Independent fixed-local-bin EM is not an exact reproduction of the author's CLAM/KDE reassignment algorithm.",
                  "Published CNN rights/class labels remain separately gated; this callable performs core-only peak analysis.",
                  "Permutation values are pooled empirical coverage tails, not BH-FDR, cancer probabilities or clinical evidence.",
                  "Plateau/valley/local-background conventions have documented differences from the author's restricted implementation.",
                  "Transcript endpoints are normalized half-open; author_end_inclusive retains the unnormalized endpoint.",
                  "All-overlap counts can count a read in several disjoint regions; union mass is recorded separately.",
                  "Discovering descriptive peaks across a whole cohort does not establish held-out prediction performance."]
        summary = {"method_id": METHOD_ID, "implementation_kind": "independent_reimplementation", "implementation_version": IMPLEMENTATION_VERSION,
                   "validation_level": VALIDATION_LEVEL, "upstream_audit_commit": UPSTREAM_COMMIT, "device": "cpu",
                   "generated_at_utc": datetime.now(timezone.utc).isoformat(), "source_kind": spec.source_kind,
                   "manifest_sha256": hashlib.sha256(payload).hexdigest(), "input_hashes": expected,
                   "parameters": spec.parameters.model_dump(), "feature_definition_hash": feature_hash,
                   "discovery_samples": discovery, "consensus_regions": len(consensus), "sample_count": len(spec.samples),
                   "reference_transcripts": len(reference), "cnn": "not_executed", "em": em_diagnostics, "limitations": limits,
                   "packages": {p: version(p) for p in ("numpy", "scipy", "matplotlib", "pydantic")}}
        (staging / "summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n")
        text = ["# cfRNA Peak Analysis", "", f"Research implementation: **{VALIDATION_LEVEL}**, independent CPU steps, core-only.", "",
                f"Frozen {len(consensus)} recurrent regions from {len(discovery)} declared discovery samples; quantified {len(spec.samples)} samples.", "",
                "![Observed peak lengths and aligned coverage profiles](peak_qc.png)", "", "## Scientific limits", "",
                *[f"- {notice}" for notice in limits], "", "Manifest, input/resource hashes, exact parameters and feature freeze are retained in summary.json and frozen_features.json.", ""]
        (staging / "report.md").write_text("\n".join(text), encoding="utf-8")
        _check_cancel(cancel_event)
        if manifest.read_bytes() != payload or any(sha256_file(path, cancel_event=cancel_event) != expected[key] for key, path in paths.items()):
            raise ValueError("Inputs changed during analysis; no completed output was published.")
        (staging / ".complete.json").write_text(json.dumps({"engine": METHOD_ID, "version": IMPLEMENTATION_VERSION, "input_hashes": expected,
                                                           "feature_definition_hash": feature_hash}) + "\n")
        from .publication import publish_new_directory
        publish_new_directory(staging, output, lambda: _check_cancel(cancel_event))
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return {"output_dir": str(output), "report_path": str(output / "report.md"), "validation_level": VALIDATION_LEVEL,
            "feature_definition_hash": feature_hash, "findings": [f"Quantified {len(consensus)} frozen cfRNA regions across {len(spec.samples)} samples."],
            "limitations": limits, "generated_files": [str(path) for path in sorted(output.iterdir()) if not path.name.startswith(".")]}
