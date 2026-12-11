"""Independent cfDNA WPS/spectrum and expression-reference correlation ranking.

This CPU research implementation follows the mathematical stages audited in
d9-source-audit.json. It does not estimate cellular percentages, run R, import
a reference automatically, or determine tumour origin. Source coordinate and
period-band differences are explicit parameters, not silent corrections.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
import gzip
import hashlib
from importlib.metadata import version
import io
import json
import math
from pathlib import Path
import shutil
import time
from typing import Any, Iterator, Literal
from uuid import uuid4
import zipfile

import numpy as np
from pydantic import Field, model_validator
from scipy.signal import lfilter
from scipy.stats import mannwhitneyu, rankdata, t as student_t

from liquidbiopsy_agent.methods.contracts import ContractModel, SHA256, Text

METHOD_ID = "fragmentation_cell_origin"
IMPLEMENTATION_VERSION = 1
VALIDATION_LEVEL = "V1"
UPSTREAM_COMMIT = "fe3d5a647f2397dfa7aab40a2495a70bd28959de"
WPS_SOURCE_COMMIT = "91bd3ce6e7c1f7c99738b4eb157879147a298676"
LIMITS = [
    "Correlation ranks are relative reference support, not cellular fractions or cancer-origin probabilities.",
    "Blood/immune support cannot diagnose contamination; handling metadata and biological blood contributions both matter.",
    "Liver reference support does not establish liver metastasis.",
    "Fragment-nucleosome/expression correlation measures something different from methylation mixture deconvolution.",
    "Gene-block bootstrap and permutation results are conditional stability, not patient-level clinical validation.",
    "Exact full original WGS-to-Tabula equivalence and independent patient-cohort validation remain pending.",
]


def _cancel(event: Any = None) -> None:
    if event is not None and event.is_set():
        raise InterruptedError("Fragmentation origin analysis cancelled; no completed output was published.")


def _hash(path: Path, event: Any = None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024**2), b""):
            _cancel(event)
            digest.update(block)
    return digest.hexdigest()


class OriginParameters(ContractModel):
    coordinate_convention: Literal["half_open", "author_2016_inclusive"] = "author_2016_inclusive"
    short_gene_policy: Literal["exclude", "author_tss_10kb_window"] = "author_tss_10kb_window"
    band: Literal["author_labels_193_196_199", "paper_results_196_199"] = "author_labels_193_196_199"
    min_fragment_length: int = Field(default=120, ge=120, le=180)
    max_fragment_length: int = Field(default=180, ge=120, le=180)
    minimum_mapq: int = Field(default=0, ge=0, le=255)
    max_alignments: int = Field(default=50000000, ge=1, le=1000000000)
    max_fragments: int = Field(default=5000000, ge=1, le=50000000)
    max_seconds: float = Field(default=3600, gt=0, le=86400)
    max_genes: int = Field(default=25000, ge=3, le=50000)
    max_cells: int = Field(default=512, ge=2, le=1000)
    min_gene_fragments: int = Field(default=10, ge=1, le=100000)
    minimum_genes: int = Field(default=100, ge=3, le=20000)
    minimum_reference_fraction: float = Field(default=.5, gt=0, le=1)
    missing_policy: Literal["common_complete", "pairwise"] = "common_complete"
    bootstrap_replicates: int = Field(default=100, ge=0, le=1000)
    permutation_replicates: int = Field(default=100, ge=0, le=1000)
    seed: int = Field(default=1234, ge=0, le=2**32-1)
    collinearity_threshold: float = Field(default=.98, gt=0, le=1)

    @model_validator(mode="after")
    def consistent(self) -> "OriginParameters":
        if self.min_fragment_length > self.max_fragment_length:
            raise ValueError("Minimum fragment length exceeds maximum.")
        if self.minimum_genes > self.max_genes:
            raise ValueError("Minimum gene requirement exceeds the gene budget.")
        return self


class OriginSample(ContractModel):
    sample_id: Text
    input: Text
    input_sha256: SHA256
    representation: Literal["molecular_fragment_bed", "proper_paired_bam"]
    reference_build: Text
    specimen_type: Literal["plasma", "serum"]
    molecular_material: Literal["cfDNA"] = "cfDNA"
    library_strategy: Literal["paired_end_WGS"]
    assay_protocol: Text
    patient_id: Text | None = None
    batch: Text | None = None
    blood_cell_contamination: Literal["not_assessed", "suspected", "independently_assessed"] = "not_assessed"


class ReferenceDeclaration(ContractModel):
    input: Text
    input_sha256: SHA256
    reference_id: Text
    reference_version: Text
    reference_build: Text
    gene_annotation_version: Text
    value_scale: Literal["FPKM", "nCPM", "CPM", "TPM", "log2_expression"]
    transform: Literal["historical_hpa_log2_floor004", "log2p1", "identity"]
    source_uri: Text
    licence: Text
    donor_partition: Literal["external_reference", "training_only"]
    training_patient_ids: tuple[Text, ...] = ()
    evaluated_patient_ids: tuple[Text, ...] = ()

    @model_validator(mode="after")
    def scale_and_partition(self) -> "ReferenceDeclaration":
        if self.transform == "historical_hpa_log2_floor004" and self.value_scale != "FPKM":
            raise ValueError("The historical0.04 floor belongs to the declared FPKM reference, not another scale.")
        if (self.transform == "identity") != (self.value_scale == "log2_expression"):
            raise ValueError("Identity requires already log2-scaled expression; raw nonnegative expression requires an explicit transform.")
        if self.donor_partition == "training_only":
            if not self.training_patient_ids or not self.evaluated_patient_ids:
                raise ValueError("Training-derived references require known training and evaluated patient partitions.")
            if set(self.training_patient_ids) & set(self.evaluated_patient_ids):
                raise ValueError("Training-reference and evaluated patients overlap.")
        return self


class OriginManifest(ContractModel):
    version: Literal[1] = 1
    method_id: Literal["fragmentation_cell_origin"] = METHOD_ID
    source_kind: Literal["observed_assay", "synthetic_fixture", "author_reference"]
    gene_regions: Text
    gene_regions_sha256: SHA256
    reference_build: Text
    gene_annotation_version: Text
    expression_reference: ReferenceDeclaration
    samples: tuple[OriginSample, ...] = Field(min_length=1, max_length=64)
    parameters: OriginParameters = Field(default_factory=OriginParameters)

    @model_validator(mode="after")
    def identities(self) -> "OriginManifest":
        if len({s.sample_id for s in self.samples}) != len(self.samples):
            raise ValueError("Sample identities must be unique.")
        reference = self.expression_reference
        if reference.reference_build != self.reference_build or reference.gene_annotation_version != self.gene_annotation_version:
            raise ValueError("Reference build and gene annotation must match explicitly; liftover/ID remapping is not inferred.")
        if any(s.reference_build != self.reference_build for s in self.samples):
            raise ValueError("Sample/reference genome build mismatch.")
        if reference.donor_partition == "training_only":
            if any(s.patient_id is None or s.patient_id not in reference.evaluated_patient_ids for s in self.samples):
                raise ValueError("Scored samples must belong to the declared nonoverlapping evaluated-patient partition.")
        return self


@dataclass(frozen=True)
class GeneRegion:
    gene_id: str
    chromosome: str
    start: int
    end: int
    strand: str

    def __post_init__(self) -> None:
        if not self.gene_id or not self.chromosome or self.start < 0 or self.end <= self.start or self.strand not in ("+", "-"):
            raise ValueError("Gene regions require unique gene IDs, exact contigs, half-open bounds and explicit strand.")

    def positions(self, convention: str, short_gene_policy: str = "exclude") -> np.ndarray:
        if short_gene_policy not in ("exclude", "author_tss_10kb_window"):
            raise ValueError("Unknown short-gene target policy.")
        if self.end-self.start < 10000 and short_gene_policy == "exclude":
            raise ValueError("Short gene body requires explicit author_tss_10kb_window policy or exclusion.")
        if convention == "half_open":
            result = np.arange(self.start, self.start+10000) if self.strand == "+" else np.arange(self.end-1, self.end-10001, -1)
        elif convention == "author_2016_inclusive":
            result = np.arange(self.start, self.start+10001) if self.strand == "+" else np.arange(self.end-1, self.end-10002, -1)
        else:
            raise ValueError("Unknown coordinate convention.")
        if result.min() < 60:
            raise ValueError("A gene's complete protection window crosses the contig start.")
        return result


@dataclass(frozen=True)
class FragmentTable:
    chromosomes: tuple[str, ...]
    starts: np.ndarray
    ends: np.ndarray
    diagnostics: dict[str, Any]


@dataclass(frozen=True)
class ExpressionReference:
    genes: tuple[str, ...]
    cells: tuple[str, ...]
    values: np.ndarray
    metadata: dict[str, Any]


def _bounded_file(path: Path, maximum: int) -> None:
    if not path.is_file() or not 0 < path.stat().st_size <= maximum:
        raise ValueError("Input file is missing, empty or exceeds the explicit byte budget.")


def read_gene_regions(path: str | Path, parameters: OriginParameters | None = None) -> tuple[GeneRegion, ...]:
    p = parameters or OriginParameters()
    path = Path(path)
    _bounded_file(path, 16*1024**2)
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        if reader.fieldnames != ["gene_id", "chromosome", "start", "end", "strand"]:
            raise ValueError("Gene TSV requires gene_id/chromosome/start/end/strand and zero-based half-open full gene bodies.")
        genes = []
        for row in reader:
            if None in row or any(v is None for v in row.values()):
                raise ValueError("Malformed gene region row.")
            genes.append(GeneRegion(row["gene_id"], row["chromosome"], int(row["start"]), int(row["end"]), row["strand"]))
            if len(genes) > p.max_genes:
                raise ValueError("Gene budget exceeded.")
    if len({g.gene_id for g in genes}) != len(genes) or not genes:
        raise ValueError("Duplicate or absent genes; duplicate transcripts cannot become independent genes.")
    return tuple(genes)


def read_fragment_bed(path: str | Path, parameters: OriginParameters | None = None, *, cancel_event: Any = None) -> FragmentTable:
    p = parameters or OriginParameters()
    path = Path(path)
    _bounded_file(path, 8*1024**3)
    chromosomes, starts, ends = [], [], []
    examined = rejected = 0
    start_time = time.monotonic()
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if line.startswith("#") or not line.strip():
                continue
            examined += 1
            if examined > p.max_alignments or time.monotonic()-start_time > p.max_seconds:
                raise ValueError("Fragment input count/time budget exceeded.")
            if examined % 8192 == 1:
                _cancel(cancel_event)
            fields = line.rstrip().split("\t")
            if len(fields) != 3 or not fields[0]:
                raise ValueError("Molecular-fragment BED requires exactly chromosome/start/end, not centres or per-read BED.")
            left, right = int(fields[1]), int(fields[2])
            if left < 0 or right <= left:
                raise ValueError("Fragments require zero-based half-open positive bounds.")
            if not p.min_fragment_length <= right-left <= p.max_fragment_length:
                rejected += 1
                continue
            chromosomes.append(fields[0]); starts.append(left); ends.append(right)
            if len(starts) > p.max_fragments:
                raise ValueError("Accepted fragment budget exceeded.")
    _cancel(cancel_event)
    return FragmentTable(tuple(chromosomes), np.asarray(starts, dtype=np.int64), np.asarray(ends, dtype=np.int64),
        {"input_records": examined, "accepted_fragments": len(starts), "length_rejected": rejected,
         "representation": "molecular_fragment_bed", "duplicates": "Input declares one molecule per row; duplicate removal cannot be inferred from identical fragment coordinates."})


def read_paired_bam(path: str | Path, parameters: OriginParameters | None = None, *, cancel_event: Any = None,
                    progress_callback: Any = None) -> FragmentTable:
    """One actual proper-paired read1/TLEN molecule, regardless of read1 side.

    Scans EOF rather than fetching only a gene interval, so a read1 outside an
    interval cannot vanish while its physical fragment overlaps the interval.
    No index/centre BED/shared alignment adapter is used.
    """
    import pysam
    p = parameters or OriginParameters()
    path = Path(path)
    _bounded_file(path, 64*1024**3)
    chromosomes, starts, ends = [], [], []
    seen: set[tuple[str, str]] = set()
    reasons: dict[str, int] = {}
    scanned = 0
    start_time = time.monotonic()
    def reject(reason: str) -> None:
        reasons[reason] = reasons.get(reason, 0)+1
    with pysam.AlignmentFile(path, "rb") as bam:
        contigs = dict(zip(bam.references, bam.lengths))
        for read in bam.fetch(until_eof=True):
            scanned += 1
            if scanned > p.max_alignments or time.monotonic()-start_time > p.max_seconds:
                raise ValueError("BAM alignment/time budget exceeded.")
            if scanned % 8192 == 1:
                _cancel(cancel_event)
                if progress_callback:
                    progress_callback({"stage": "origin_fragments", "message": f"Scanned {scanned} alignments; {len(starts)} qualified molecules."})
            if (not read.is_paired or not read.is_proper_pair or not read.is_read1 or read.is_read2 or
                read.is_unmapped or read.mate_is_unmapped or read.is_duplicate or read.is_qcfail or
                read.is_secondary or read.is_supplementary or read.reference_id != read.next_reference_id):
                reject("pair_or_alignment_filter"); continue
            if not read.cigartuples or any(op in (4, 5, 6) for op, _ in read.cigartuples) or read.mapping_quality < p.minimum_mapq:
                reject("cigar_or_mapq"); continue
            length = abs(read.template_length)
            if not p.min_fragment_length <= length <= p.max_fragment_length:
                reject("length"); continue
            left = min(read.reference_start, read.next_reference_start)
            right = left+length
            chrom = bam.get_reference_name(read.reference_id)
            if (left < 0 or right > contigs[chrom] or read.reference_end is None or read.reference_end > right or
                read.reference_start >= right or not left <= read.next_reference_start < right):
                raise ValueError("Accepted BAM molecule has incoherent TLEN/contig/alignment bounds.")
            # A repeated primary read1 is a malformed/ambiguous molecule, not
            # an opportunity to silently count it twice or choose an alignment.
            if not read.query_name:
                raise ValueError("Accepted primary read1 has no molecule/query identity.")
            key = (read.get_tag("RG") if read.has_tag("RG") else "", read.query_name)
            if key in seen:
                raise ValueError("Duplicate primary read1 molecule identity; use explicit unique read-group/query names.")
            seen.add(key)
            chromosomes.append(chrom); starts.append(left); ends.append(right)
            if len(starts) > p.max_fragments:
                raise ValueError("Accepted fragment budget exceeded.")
    _cancel(cancel_event)
    return FragmentTable(tuple(chromosomes), np.asarray(starts, dtype=np.int64), np.asarray(ends, dtype=np.int64),
        {"input_alignments": scanned, "accepted_fragments": len(starts), "filtered": reasons,
         "representation": "proper_paired_bam", "contigs": contigs, "pysam_version": version("pysam"),
         "definition": "read1; start=min(reference_start,mate_start); end=start+abs(TLEN); read2 excluded"})


def window_protection(starts: Any, ends: Any, positions: Any, *, convention: str = "half_open") -> np.ndarray:
    """Integer WPS with a fragment disrupting a window counted only once."""
    starts, ends, positions = (np.asarray(x, dtype=np.int64) for x in (starts, ends, positions))
    if starts.ndim != 1 or ends.shape != starts.shape or positions.ndim != 1 or (ends <= starts).any() or (starts < 0).any():
        raise ValueError("Invalid fragment arrays or position vector.")
    if convention == "author_2016_inclusive":
        starts = starts+1  # Original bx intervals stored1-based inclusive endpoints.
    elif convention != "half_open":
        raise ValueError("Unknown WPS coordinate convention.")
    low, high = positions-60, positions+60
    if (low < 0).any():
        raise ValueError("Protection window crosses the contig start.")
    # All accepted mono-nucleosome fragments have length>=120, so end order
    # does not imply start order. Count fully spanning using an event sweep.
    overlap = np.searchsorted(np.sort(starts), high, side="left")-np.searchsorted(np.sort(ends), low, side="right")
    span = np.zeros(len(positions), dtype=np.int64)
    order = np.argsort(positions)
    sorted_positions = positions[order]
    diff = np.zeros(len(positions)+1, dtype=np.int64)
    a = np.searchsorted(sorted_positions, starts+60, side="left")
    b = np.searchsorted(sorted_positions, ends-60, side="right")
    valid = b > a
    np.add.at(diff, a[valid], 1); np.add.at(diff, b[valid], -1)
    span[order] = np.cumsum(diff[:-1])
    return 2*span-overlap


def iter_gene_wps(fragments: FragmentTable, genes: tuple[GeneRegion, ...], parameters: OriginParameters | None = None,
                  *, cancel_event: Any = None, progress_callback: Any = None) -> Iterator[tuple[GeneRegion, np.ndarray | None, dict[str, Any]]]:
    """One gene profile at a time, avoiding a genome-size dense WPS matrix."""
    p = parameters or OriginParameters()
    groups: dict[str, list[int]] = {}
    for i, chrom in enumerate(fragments.chromosomes):
        groups.setdefault(chrom, []).append(i)
    contigs = fragments.diagnostics.get("contigs")
    if contigs and any(g.chromosome not in contigs or g.end > contigs[g.chromosome] for g in genes):
        raise ValueError("Gene contig/bounds mismatch actual BAM header; chromosome aliases are not inferred.")
    by_chrom = {}
    for chrom, indices in groups.items():
        indices = np.asarray(indices)
        order = np.argsort(fragments.starts[indices])
        by_chrom[chrom] = (fragments.starts[indices][order], fragments.ends[indices][order])
    for number, gene in enumerate(genes):
        _cancel(cancel_event)
        if gene.end-gene.start < 10000 and p.short_gene_policy == "exclude":
            yield gene, None, {"gene_id": gene.gene_id, "status": "short_gene_excluded", "fragments_overlapping_body": None, "positions": 0}
            continue
        positions = gene.positions(p.coordinate_convention, p.short_gene_policy)
        if contigs and positions.max()+60 > contigs[gene.chromosome]:
            raise ValueError("Gene protection window crosses the contig end.")
        starts, ends = by_chrom.get(gene.chromosome, (np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64)))
        a = np.searchsorted(starts, positions.min()-60-p.max_fragment_length, side="left")
        b = np.searchsorted(starts, positions.max()+60, side="right")
        starts, ends = starts[a:b], ends[a:b]
        in_body = (starts < positions.max()+1) & (ends > positions.min())
        count = int(in_body.sum())
        status = "usable" if count >= p.min_gene_fragments else "low_coverage"
        qc = {"gene_id": gene.gene_id, "fragments_overlapping_body": count, "status": status, "positions": len(positions),
              "target_extends_beyond_annotated_gene": bool(positions.min() < gene.start or positions.max() >= gene.end),
              "short_gene_policy": p.short_gene_policy}
        profile = window_protection(starts, ends, positions, convention=p.coordinate_convention) if status == "usable" else None
        yield gene, profile, qc
        if number % 100 == 0 and progress_callback:
            progress_callback({"stage": "origin_wps", "message": f"Computed {number+1}/{len(genes)} declared gene bodies."})


def gene_wps(fragments: FragmentTable, genes: tuple[GeneRegion, ...], parameters: OriginParameters | None = None,
             *, cancel_event: Any = None, progress_callback: Any = None) -> tuple[dict[str, np.ndarray], list[dict[str, Any]]]:
    """Convenience collector for bounded numerical calls; runtime streams profiles."""
    profiles, qc = {}, []
    for gene, profile, details in iter_gene_wps(fragments, genes, parameters, cancel_event=cancel_event, progress_callback=progress_callback):
        qc.append(details)
        if profile is not None:
            profiles[gene.gene_id] = profile
    return profiles, qc


def next_235_length(n: int) -> int:
    """R nextn's 2/3/5-smooth choice; scipy.next_fast_len differs."""
    if n < 1:
        raise ValueError("FFT length must be positive.")
    best = 1
    while best < n:
        best *= 2
    a = 1
    while a <= best:
        b = a
        while b <= best:
            c = b
            while c < n:
                c *= 5
            best = min(best, c)
            b *= 3
        a *= 2
    return best


def periodogram(values: Any) -> dict[str, np.ndarray | int]:
    """Published detrend/taper/pad/Daniell formulas, independently expressed.

    The recursively filtered first300 prefix is the *executed upstream code*
    route. Return non-doubled positive-frequency spectral density per1bp.
    """
    x = np.asarray(values, dtype=np.float64)
    if x.ndim != 1 or not 300 <= len(x) <= 10001 or not np.isfinite(x).all():
        raise ValueError("WPS profile must contain300–10001 finite, ordered1bp values.")
    coefficients = 1/np.arange(5., 100., 4.)
    filtered = lfilter([1.], np.r_[1., -coefficients], np.r_[x[:300], x])[300:]
    n = len(filtered)
    coordinate = np.arange(1, n+1, dtype=np.float64)-(n+1)/2
    detrended = filtered-filtered.mean()-coordinate*np.dot(filtered, coordinate)/np.dot(coordinate, coordinate)
    m = math.floor(n*.3)
    taper = .5*(1-np.cos(np.pi*np.arange(1, 2*m, 2)/(2*m)))
    weights = np.r_[taper, np.ones(n-2*m), taper[::-1]]
    nfft = next_235_length(n+math.floor(n*.3))
    transform = np.fft.fft(detrended*weights, n=nfft)
    power = np.abs(transform)**2/n
    power[0] = .5*(power[1]+power[-1])
    power = (.25*np.roll(power, 1)+.5*power+.25*np.roll(power, -1))/(1-5/8*.6)
    indices = np.arange(1, nfft//2+1)
    frequencies = indices/nfft
    return {"frequency": frequencies, "period": 1/frequencies, "power": power[indices], "nfft": nfft, "n_positions": n}


def band_intensity(spectrum: dict[str, Any], band: str = "author_labels_193_196_199") -> tuple[float, dict[str, Any]]:
    periods = np.asarray(spectrum["period"])
    if band == "author_labels_193_196_199":
        selected = np.isin(np.rint(periods), [193, 196, 199])
    elif band == "paper_results_196_199":
        selected = (periods >= 196) & (periods <= 199)
    else:
        raise ValueError("Unknown period band.")
    if not selected.any():
        raise ValueError("Declared period band has no FFT bins at this gene-body resolution.")
    return float(np.mean(np.asarray(spectrum["power"])[selected])), {
        "band": band, "periods_bp": periods[selected].tolist(), "bins": int(selected.sum()), "nfft": int(spectrum["nfft"])}


def read_expression_reference(path: str | Path, declaration: ReferenceDeclaration, parameters: OriginParameters | None = None,
                               *, cancel_event: Any = None) -> ExpressionReference:
    p = parameters or OriginParameters()
    path = Path(path)
    _bounded_file(path, 256*1024**2)
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", newline="", encoding="utf-8-sig") as stream:
        reader = csv.reader(stream, delimiter="\t")
        header = next(reader, [])
        if not header or header[0] != "gene_id" or not 2 <= len(header)-1 <= p.max_cells or len(set(header)) != len(header):
            raise ValueError("Expression TSV requires gene_id then2–max_cells unique reference columns.")
        genes, rows = [], []
        for row in reader:
            _cancel(cancel_event)
            if len(row) != len(header) or not row[0]:
                raise ValueError("Malformed expression reference row.")
            genes.append(row[0])
            rows.append([float(v) if v.strip() and v not in ("NA", "NaN", "nan") else np.nan for v in row[1:]])
            if len(rows) > p.max_genes:
                raise ValueError("Expression gene budget exceeded.")
    if not genes or len(set(genes)) != len(genes):
        raise ValueError("Absent/duplicate reference genes; ID version or transcript aggregation must be explicit upstream.")
    return transform_reference(ExpressionReference(tuple(genes), tuple(header[1:]), np.asarray(rows), declaration.model_dump()), declaration.transform)


def transform_reference(reference: ExpressionReference, transform: str) -> ExpressionReference:
    x = np.asarray(reference.values, dtype=np.float64).copy()
    if x.shape != (len(reference.genes), len(reference.cells)) or np.isinf(x).any():
        raise ValueError("Reference shape/infinite values invalid.")
    genes = np.asarray(reference.genes)
    if transform == "historical_hpa_log2_floor004":
        if np.nanmin(x) < 0:
            raise ValueError("FPKM cannot be negative.")
        keep = np.sum(x > 0, axis=1) >= 3
        x, genes = x[keep], genes[keep]
        x[x == 0] = .04
        x = np.log2(x)
    elif transform == "log2p1":
        if np.nanmin(x) < 0:
            raise ValueError("Raw reference expression cannot be negative.")
        x = np.log2(1+x)
    elif transform != "identity":
        raise ValueError("Unknown reference transform.")
    return ExpressionReference(tuple(genes.tolist()), reference.cells, x, {**reference.metadata, "transform": transform})


def _zip_member(path: Path, expected_name: str) -> tuple[zipfile.ZipFile, zipfile.ZipInfo]:
    _bounded_file(path, 32*1024**2)
    archive = zipfile.ZipFile(path)
    members = archive.infolist()
    if len(members) != 1 or members[0].filename != expected_name or members[0].file_size > 256*1024**2 or members[0].flag_bits & 1:
        archive.close()
        raise ValueError("Reference archive must contain only the expected bounded unencrypted TSV; no extraction is performed.")
    return archive, members[0]


def read_hpa_single_cell(path: str | Path, metadata_path: str | Path, gene_ids: tuple[str, ...], *,
                         reference_version: str, reference_build: str, gene_annotation_version: str,
                         cancel_event: Any = None) -> ExpressionReference:
    """Stream actual HPA nCPM rows for explicit genes, with no filesystem extraction.

    Missing genes/cells stay NaN. This is not the paper's Tabula456 reference.
    Versions/build/annotation are caller evidence, not guessed from gene IDs.
    """
    if not reference_version or not reference_build or not gene_annotation_version or not 3 <= len(gene_ids) <= 25000 or len(set(gene_ids)) != len(gene_ids):
        raise ValueError("Explicit reference version/build/annotation and unique bounded gene selection required.")
    archive, member = _zip_member(Path(metadata_path), "rna_single_cell_type_cell_types.tsv")
    with archive, archive.open(member) as stream:
        reader = csv.DictReader(io.TextIOWrapper(stream), delimiter="\t")
        if reader.fieldnames != ["Cell type", "Cell type group", "Cell type class"]:
            raise ValueError("Unexpected HPA cell metadata format.")
        annotations = list(reader)
    cells = tuple(row["Cell type"] for row in annotations)
    if not 2 <= len(cells) <= 512 or len(set(cells)) != len(cells):
        raise ValueError("Duplicate/absent/excess reference cell identities.")
    genes = {gene: i for i, gene in enumerate(gene_ids)}
    cell_indices = {cell: i for i, cell in enumerate(cells)}
    values = np.full((len(gene_ids), len(cells)), np.nan)
    archive, member = _zip_member(Path(path), "rna_single_cell_type.tsv")
    nrows = 0
    with archive, archive.open(member) as stream:
        reader = csv.DictReader(io.TextIOWrapper(stream), delimiter="\t")
        if reader.fieldnames != ["Gene", "Gene name", "Cell type", "nCPM"]:
            raise ValueError("Unexpected HPA nCPM format; scale is not inferred.")
        for row in reader:
            nrows += 1
            if nrows % 8192 == 1:
                _cancel(cancel_event)
            if nrows > 15000000:
                raise ValueError("HPA row budget exceeded.")
            if row["Gene"] not in genes:
                continue
            if row["Cell type"] not in cell_indices:
                raise ValueError("HPA expression cell missing from metadata.")
            i, j = genes[row["Gene"]], cell_indices[row["Cell type"]]
            value = float(row["nCPM"])
            if not np.isfinite(value) or value < 0 or np.isfinite(values[i, j]):
                raise ValueError("Nonfinite/negative/duplicate HPA expression value.")
            values[i, j] = value
    _cancel(cancel_event)
    reference = ExpressionReference(gene_ids, cells, values, {"reference_id": "HPA_single_cell_type", "reference_version": reference_version,
        "reference_build": reference_build, "gene_annotation_version": gene_annotation_version, "value_scale": "nCPM",
        "source_uri": "https://www.proteinatlas.org/download/tsv/rna_single_cell_type.tsv.zip", "licence": "HPA terms and source-study terms require review",
        "reference_sha256": _hash(Path(path), cancel_event), "cell_metadata_sha256": _hash(Path(metadata_path), cancel_event),
        "cell_annotations": annotations, "input_rows": nrows, "paper_reference_equivalence": False})
    return transform_reference(reference, "log2p1")


def _correlation(x: np.ndarray, y: np.ndarray) -> float | None:
    x, y = x-x.mean(), y-y.mean()
    denominator = np.linalg.norm(x)*np.linalg.norm(y)
    return float(np.clip(np.dot(x, y)/denominator, -1, 1)) if denominator > 0 else None


def rank_correlations(correlations: Any, cell_ids: tuple[str, ...]) -> list[dict[str, Any]]:
    values = np.asarray([np.nan if v is None else v for v in correlations], dtype=np.float64)
    if values.shape != (len(cell_ids),) or len(set(cell_ids)) != len(cell_ids) or np.isinf(values).any() or (np.abs(values) > 1).any():
        raise ValueError("Correlation/cell identities invalid.")
    finite = np.isfinite(values)
    ranks = np.full(len(values), np.nan)
    ranks[finite] = rankdata(values[finite], method="average")
    rows = [{"cell_id": cell, "pearson_correlation": float(values[i]) if finite[i] else None,
             "rank": float(ranks[i]) if finite[i] else None, "relative_support": float(-values[i]) if finite[i] else None}
            for i, cell in enumerate(cell_ids)]
    return sorted(rows, key=lambda row: (row["rank"] is None, row["rank"] or 0, row["cell_id"]))


def reference_collinearity(values: Any, cell_ids: tuple[str, ...], threshold: float = .98) -> dict[str, Any]:
    x = np.asarray(values, dtype=np.float64)
    complete = np.isfinite(x).all(axis=1)
    x = x[complete]
    pairs = []
    if len(x) < 3:
        return {"complete_genes": len(x), "ambiguous_pairs": [], "matrix_rank": None, "condition_number": None,
                "reason": "Too few complete genes for joint reference-identifiability diagnostics."}
    sd = x.std(axis=0)
    usable = sd > 0
    standardized = (x[:, usable]-x[:, usable].mean(axis=0))/sd[usable]
    identifiers = np.asarray(cell_ids)[usable]
    gram = standardized.T@standardized/len(x)
    for i in range(len(identifiers)):
        for j in range(i+1, len(identifiers)):
            if abs(gram[i, j]) >= threshold:
                pairs.append({"cells": [str(identifiers[i]), str(identifiers[j])], "reference_correlation": float(gram[i, j])})
    singular = np.linalg.svd(standardized, compute_uv=False)
    condition = float(singular[0]/singular[-1]) if len(singular) and singular[-1] > singular[0]*1e-12 else None
    return {"complete_genes": len(x), "ambiguous_pairs": pairs, "matrix_rank": int(np.linalg.matrix_rank(standardized)),
            "condition_number": condition, "constant_cells": np.asarray(cell_ids)[~usable].tolist(),
            "interpretation": "Related or collinear reference profiles cannot establish uniquely identifiable cellular mixtures."}


def score_cell_origins(intensities: dict[str, float], reference: ExpressionReference, parameters: OriginParameters | None = None,
                       *, gene_blocks: dict[str, str] | None = None, cancel_event: Any = None) -> dict[str, Any]:
    p = parameters or OriginParameters()
    started = time.monotonic()
    def check_budget() -> None:
        _cancel(cancel_event)
        if time.monotonic()-started > p.max_seconds:
            raise ValueError("Reference-scoring time budget exceeded.")
    check_budget()
    declared_values = np.asarray(list(intensities.values()), dtype=np.float64)
    if np.isinf(declared_values).any() or (declared_values < 0).any():
        raise ValueError("Gene spectral intensities must be nonnegative; missing values are NaN, not infinite or negative power.")
    if len(set(reference.genes)) != len(reference.genes) or len(set(reference.cells)) != len(reference.cells):
        raise ValueError("Duplicate reference gene/cell identities.")
    if reference.values.shape != (len(reference.genes), len(reference.cells)) or np.isinf(reference.values).any():
        raise ValueError("Reference dimensions/nonfinite values invalid.")
    indices = [i for i, gene in enumerate(reference.genes) if gene in intensities and np.isfinite(intensities[gene])]
    if len(indices) < p.minimum_genes or len(indices)/len(reference.genes) < p.minimum_reference_fraction:
        raise ValueError("Matched usable gene coverage below the explicit reference requirement.")
    ids = [reference.genes[i] for i in indices]
    x = np.asarray([intensities[gene] for gene in ids], dtype=np.float64)
    y = np.asarray(reference.values)[indices]
    if p.missing_policy == "common_complete":
        keep = np.isfinite(y).all(axis=1)
        x, y = x[keep], y[keep]
        ids = [gene for gene, ok in zip(ids, keep) if ok]
        if len(ids) < p.minimum_genes or len(ids)/len(reference.genes) < p.minimum_reference_fraction:
            raise ValueError("Complete-reference gene coverage below the explicit requirement.")
    def correlate(xs: np.ndarray, ys: np.ndarray) -> tuple[list[float | None], list[int]]:
        correlations, counts = [], []
        for column in ys.T:
            finite = np.isfinite(column) & np.isfinite(xs)
            count = int(finite.sum())
            counts.append(count)
            correlations.append(_correlation(xs[finite], column[finite]) if count >= p.minimum_genes and count/len(reference.genes) >= p.minimum_reference_fraction else None)
        return correlations, counts
    correlations, counts = correlate(x, y)
    rows = rank_correlations(correlations, reference.cells)
    if not any(row["rank"] is not None for row in rows):
        raise ValueError("No cell profile can be correlated: constant sample/reference or insufficient pairwise coverage.")
    for row in rows:
        row["matched_genes"] = counts[reference.cells.index(row["cell_id"])]
        row["status"] = "scored" if row["rank"] is not None else "unscored_constant_or_insufficient_reference"
    rng = np.random.default_rng(p.seed)
    boot_ranks, nulls = [], []
    if p.bootstrap_replicates:
        if gene_blocks is None or any(g not in gene_blocks for g in ids):
            raise ValueError("Bootstrap requires explicit genomic/independent gene blocks; genes are not assumed independent.")
        unique_blocks = sorted({gene_blocks[g] for g in ids})
        if len(unique_blocks) < 3:
            raise ValueError("Bootstrap requires at least three declared independent genomic blocks.")
        blocks = [np.asarray([i for i, g in enumerate(ids) if gene_blocks[g] == block]) for block in unique_blocks]
        for _ in range(p.bootstrap_replicates):
            check_budget()
            chosen = np.concatenate([blocks[i] for i in rng.integers(0, len(blocks), len(blocks))])
            corr, _ = correlate(x[chosen], y[chosen])
            ranking = {row["cell_id"]: row["rank"] for row in rank_correlations(corr, reference.cells)}
            boot_ranks.append([np.nan if ranking[cell] is None else ranking[cell] for cell in reference.cells])
    for _ in range(p.permutation_replicates):
        check_budget()
        corr, _ = correlate(rng.permutation(x), y)
        nulls.append([np.nan if v is None else v for v in corr])
    for row in rows:
        i = reference.cells.index(row["cell_id"])
        if boot_ranks:
            finite = np.asarray(boot_ranks)[:, i]
            finite = finite[np.isfinite(finite)]
            row["bootstrap_rank_interval_95"] = np.quantile(finite, [.025, .975]).tolist() if len(finite) else None
            row["bootstrap_scored_replicates"] = len(finite)
        if nulls and row["pearson_correlation"] is not None:
            finite = np.asarray(nulls)[:, i]
            finite = finite[np.isfinite(finite)]
            row["permutation_lower_tail_p"] = float((1+np.sum(finite <= row["pearson_correlation"]))/(1+len(finite))) if len(finite) else None
    collinearity = reference_collinearity(y, reference.cells, p.collinearity_threshold)
    check_budget()
    return {"cells": rows, "matched_genes": ids, "reference_genes": len(reference.genes), "missing_policy": p.missing_policy,
        "reference": reference.metadata, "collinearity": collinearity,
        "stability": {"seed": p.seed, "gene_block_bootstrap_replicates": p.bootstrap_replicates,
                      "gene_permutation_replicates": p.permutation_replicates, "permutation_exchangeability": "Exploratory gene-label background; spatial correlation is not removed."},
        "interpretation": "Smaller rank and more negative Pearson correlation indicate stronger relative support; scores do not sum to one."}


def _bh(pvalues: np.ndarray) -> np.ndarray:
    order = np.argsort(pvalues)
    q = np.minimum.accumulate((pvalues[order]*len(pvalues)/np.arange(1, len(pvalues)+1))[::-1])[::-1]
    adjusted = np.empty(len(q)); adjusted[order] = np.minimum(q, 1)
    return adjusted


def compare_cohort_ranks(ranks: Any, cell_ids: tuple[str, ...], groups: tuple[str, ...], patient_ids: tuple[str, ...],
                         *, group_order: tuple[str, str], batches: tuple[str, ...] | None = None,
                         covariates: Any = None, feature_hashes: tuple[str, ...], reference_hashes: tuple[str, ...]) -> dict[str, Any]:
    """Independent-patient rank comparison; original two-sided test or OLS.

    Explicit group order avoids upstream lexicographic control/reference
    ambiguity. No aggregation of draws, selection leakage or clinical labels.
    """
    values = np.asarray(ranks, dtype=np.float64)
    if values.ndim != 2 or values.shape != (len(groups), len(cell_ids)) or not np.isfinite(values).all() or (values <= 0).any():
        raise ValueError("Cohort rank matrix requires complete positive finite ranks for common cell references.")
    if len(set(cell_ids)) != len(cell_ids) or len(patient_ids) != len(groups) or not all(patient_ids) or len(set(patient_ids)) != len(patient_ids):
        raise ValueError("Independent-patient comparison requires known unique patient IDs; repeated draws need a separate model.")
    if group_order[0] == group_order[1] or set(groups) != set(group_order):
        raise ValueError("Exactly two explicit ordered comparison groups required.")
    n = len(groups)
    all_hashes = (*feature_hashes, *reference_hashes)
    if (len(feature_hashes) != n or len(reference_hashes) != n or len(set(feature_hashes)) != 1 or len(set(reference_hashes)) != 1 or
        any(len(h) != 64 or any(c not in "abcdef0123456789" for c in h) for h in all_hashes)):
        raise ValueError("Cohort feature definitions/reference hashes must be identical and known.")
    case = np.asarray(groups) == group_order[1]
    if min(np.sum(case), np.sum(~case)) < 3:
        raise ValueError("At least three independent patients per group are required for this research comparison.")
    columns = [np.ones(n), case.astype(float)]
    if batches is not None:
        if len(batches) != n or not all(batches):
            raise ValueError("Batch identities must be complete when declared.")
        columns.extend([(np.asarray(batches) == label).astype(float) for label in sorted(set(batches))[1:]])
    if covariates is not None:
        cov = np.asarray(covariates, dtype=np.float64)
        if cov.ndim != 2 or len(cov) != n or not np.isfinite(cov).all():
            raise ValueError("Covariates require explicit complete numeric encoding; missing values are not imputed.")
        columns.extend(cov.T)
    design = np.column_stack(columns)
    if np.linalg.matrix_rank(design) != design.shape[1] or n-design.shape[1] < 3:
        raise ValueError("Group/covariate design is confounded or has insufficient residual degrees of freedom.")
    adjusted = batches is not None or covariates is not None
    rows = []
    for i, cell in enumerate(cell_ids):
        y = values[:, i]
        if adjusted:
            beta = np.linalg.lstsq(design, y, rcond=None)[0]
            df = n-design.shape[1]
            residual = y-design@beta
            se = math.sqrt(float(residual@residual/df*np.linalg.inv(design.T@design)[1, 1]))
            pvalue = float(2*student_t.sf(abs(beta[1]/se), df)) if se > 0 else (1. if beta[1] == 0 else 0.)
            statistic = float(beta[1]/se) if se > 0 else None
            contrast = float(beta[1])
        else:
            result = mannwhitneyu(y[~case], y[case], alternative="two-sided", method="asymptotic", use_continuity=True)
            statistic, pvalue = float(result.statistic), float(result.pvalue)
            contrast = float(y[case].mean()-y[~case].mean())
        rows.append({"cell_id": cell, "mean_rank_first": float(y[~case].mean()), "mean_rank_second": float(y[case].mean()),
                     "foldchange_second_over_first": float(y[case].mean()/y[~case].mean()), "rank_contrast": contrast,
                     "statistic": statistic, "p": pvalue})
    qvalues = _bh(np.asarray([r["p"] for r in rows]))
    for row, q in zip(rows, qvalues):
        row["q_bh"] = float(q)
    return {"cells": rows, "group_order": list(group_order), "patients": n,
            "method": "independent_covariate_OLS_rank_contrast" if adjusted else "two_sided_asymptotic_Mann_Whitney_continuity",
            "interpretation": "Higher mean rank means weaker relative support; unadjusted foldchange direction is not an abundance ratio.",
            "limits": "Ranks share compositional ordering and reference dependence; patient-level predictive validation is separate."}


def _input_path(root: Path, text: str) -> Path:
    relative = Path(text.replace("\\", "/"))
    path = (root/relative).resolve()
    if relative.is_absolute() or ".." in relative.parts or not path.is_relative_to(root) or not path.is_file():
        raise ValueError("Inputs must be existing relative files within the manifest root.")
    return path


def _json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, allow_nan=False)+"\n", encoding="utf-8")


def _render(rows: list[dict[str, Any]], path: Path, sample: str) -> None:
    from liquidbiopsy_agent.visualization.figure_export import save_figure
    from liquidbiopsy_agent.visualization.figure_style import PRIMARY, SECONDARY, plot_context, style_axes, wrap_label
    with plot_context():
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        selected = [row for row in rows if row["rank"] is not None][:15]
        fig, ax = plt.subplots(figsize=(8, max(4, .32*len(selected))))
        ax.barh([wrap_label(r["cell_id"], width=25) for r in selected][::-1],
                [r["pearson_correlation"] for r in selected][::-1],
                color=[PRIMARY if r["pearson_correlation"] < 0 else SECONDARY for r in selected][::-1])
        ax.axvline(0, color=".5", linewidth=.7)
        ax.set(xlim=(-1, 1), xlabel="Pearson correlation (more negative = stronger relative support)", title=f"{sample}: fragmentation reference ranking")
        style_axes(ax, grid="x")
        fig.tight_layout(); save_figure(fig, path, dpi=140); plt.close(fig)


def run_fragmentation_cell_origin(manifest_path: str | Path, output_dir: str | Path, *, cancel_event: Any = None,
                                  progress_callback: Any = None) -> dict[str, Any]:
    started = time.monotonic()
    def progress(stage: str, message: str) -> None:
        _cancel(cancel_event)
        if time.monotonic()-started > spec.parameters.max_seconds:
            raise ValueError("Origin-analysis total time budget exceeded.")
        if progress_callback:
            progress_callback({"stage": stage, "message": message})
    manifest = Path(manifest_path).resolve()
    _bounded_file(manifest, 256*1024)
    raw = manifest.read_bytes()
    spec = OriginManifest.model_validate_json(raw)
    progress("origin_preflight", "Verifying gene, sample and expression-reference identities and SHA256.")
    paths = {_input_path(manifest.parent, spec.gene_regions): spec.gene_regions_sha256,
             _input_path(manifest.parent, spec.expression_reference.input): spec.expression_reference.input_sha256}
    samples = {s.sample_id: _input_path(manifest.parent, s.input) for s in spec.samples}
    for s in spec.samples:
        path = samples[s.sample_id]
        if path in paths and paths[path] != s.input_sha256:
            raise ValueError("The same scientific file has contradictory expected hashes.")
        paths[path] = s.input_sha256
    if any(_hash(path, cancel_event) != digest for path, digest in paths.items()):
        raise ValueError("Scientific input no longer matches its declared SHA256.")
    genes = read_gene_regions(_input_path(manifest.parent, spec.gene_regions), spec.parameters)
    reference = read_expression_reference(_input_path(manifest.parent, spec.expression_reference.input), spec.expression_reference, spec.parameters, cancel_event=cancel_event)
    output = Path(output_dir).resolve()
    if output.exists():
        raise FileExistsError("Origin output exists; previous results are never overwritten.")
    if any(output == p.parent or output.is_relative_to(p.parent) for p in [manifest, *paths]):
        raise ValueError("Output must be outside scientific input/source directories.")
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = output.with_name(f".{output.name}.staging-{uuid4().hex}")
    staging.mkdir()
    try:
        results, artifacts = [], []
        for sample in spec.samples:
            progress("origin_fragments", f"Reading qualified molecular fragments for {sample.sample_id}.")
            table = read_paired_bam(samples[sample.sample_id], spec.parameters, cancel_event=cancel_event, progress_callback=progress_callback) if sample.representation == "proper_paired_bam" else read_fragment_bed(samples[sample.sample_id], spec.parameters, cancel_event=cancel_event)
            if table.diagnostics["accepted_fragments"] == 0:
                raise ValueError("No qualified mono-nucleosome fragments; missing assay evidence cannot be synthesized.")
            intensities, bands, qc = {}, {}, []
            progress("origin_spectrum", f"Computing declared WPS gene-body spectra for {sample.sample_id}.")
            for gene, profile, details in iter_gene_wps(table, genes, spec.parameters, cancel_event=cancel_event, progress_callback=progress_callback):
                _cancel(cancel_event)
                if time.monotonic()-started > spec.parameters.max_seconds:
                    raise ValueError("Origin-analysis total time budget exceeded.")
                qc.append(details)
                if profile is None:
                    continue
                intensity, details = band_intensity(periodogram(profile), spec.parameters.band)
                intensities[gene.gene_id], bands[gene.gene_id] = intensity, details
            progress("origin_ranking", "Correlating actual gene spectra with the declared expression reference.")
            blocks = {g.gene_id: f"{g.chromosome}:{g.start//1000000}" for g in genes}
            scored = score_cell_origins(intensities, reference, spec.parameters, gene_blocks=blocks, cancel_event=cancel_event)
            suffix = hashlib.sha256(sample.sample_id.encode()).hexdigest()[:12]
            plot = f"origin-{suffix}.png"
            _render(scored["cells"], staging/plot, sample.sample_id)
            artifacts.append(plot)
            results.append({"sample": sample.model_dump(), "fragments": table.diagnostics, "gene_qc": qc,
                "gene_intensities": intensities, "bands": bands, "origin": scored, "plot": plot,
                "preanalytical_warning": "Blood-cell contamination was not assessed by this algorithm; reference support cannot distinguish handling artefact from physiological blood contributions.",
                "specimen_scope_warning": "Serum coagulation can alter cfDNA sources; plasma-paper equivalence is not established." if sample.specimen_type == "serum" else None})
        payload = {"version": 1, "method_id": METHOD_ID, "implementation_version": IMPLEMENTATION_VERSION,
            "implementation_kind": "independent_reimplementation", "validation_level": VALIDATION_LEVEL,
            "manifest_sha256": hashlib.sha256(raw).hexdigest(), "input_hashes": {str(p.relative_to(manifest.parent)): h for p, h in paths.items()},
            "source_kind": spec.source_kind, "reference_build": spec.reference_build, "gene_annotation_version": spec.gene_annotation_version,
            "feature_definition_sha256": spec.gene_regions_sha256, "parameters": spec.parameters.model_dump(), "samples": results, "limits": LIMITS}
        _json(staging/"origin.json", payload)
        summary = {"method_id": METHOD_ID, "implementation_version": IMPLEMENTATION_VERSION, "validation_level": VALIDATION_LEVEL,
            "sample_count": len(results), "source_commits": {"cell_ranking": UPSTREAM_COMMIT, "WPS_spectrum": WPS_SOURCE_COMMIT},
            "packages": {name: version(name) for name in ("numpy", "scipy", "pydantic", "matplotlib")},
            "coordinate_convention": spec.parameters.coordinate_convention, "band": spec.parameters.band,
            "reference_id": spec.expression_reference.reference_id, "reference_version": spec.expression_reference.reference_version,
            "manifest_sha256": payload["manifest_sha256"], "limits": LIMITS}
        _json(staging/"summary.json", summary)
        with (staging/"cell_ranks.tsv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream, delimiter="\t")
            writer.writerow(["sample_id", "cell_id", "rank", "pearson_correlation", "matched_genes"])
            for item in results:
                for row in item["origin"]["cells"]:
                    writer.writerow([item["sample"]["sample_id"], row["cell_id"], row["rank"], row["pearson_correlation"], row["matched_genes"]])
        (staging/"report.md").write_text("# cfDNA fragmentation cell-reference ranking\n\n"+f"{len(results)} samples, reference {spec.expression_reference.reference_id} {spec.expression_reference.reference_version}.\n\n"+
            f"Coordinate convention: {spec.parameters.coordinate_convention}. Period band: {spec.parameters.band}.\n\n"+
            "The most negative correlation has the strongest relative reference support. No cell-composition percentage is produced.\n\n"+
            "\n".join(f"- {x}" for x in LIMITS)+"\n", encoding="utf-8")
        progress("origin_publish", "Rechecking scientific file hashes and publishing immutable results.")
        if manifest.read_bytes() != raw or any(_hash(path, cancel_event) != digest for path, digest in paths.items()):
            raise ValueError("Scientific inputs changed during analysis; no completed output was published.")
        _cancel(cancel_event)
        _json(staging/".complete.json", {"engine": METHOD_ID, "version": IMPLEMENTATION_VERSION, "manifest_sha256": payload["manifest_sha256"]})
        if output.exists():
            raise FileExistsError("Output appeared during execution; another result is never overwritten.")
        from .publication import publish_new_directory
        publish_new_directory(staging, output, lambda: _cancel(cancel_event))
        return {**summary, "output_dir": str(output), "artifacts": ["origin.json", "summary.json", "cell_ranks.tsv", "report.md", *artifacts]}
    except BaseException:
        from .publication import remove_generated_tree
        remove_generated_tree(staging)
        raise
