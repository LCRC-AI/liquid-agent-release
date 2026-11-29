"""Bounded Python FastNeo source-derived candidate sequence evidence.

The published workflow's scanner is Julia, not Python. The scanner, paired
selection, alignment filters and read-count aggregation are expressed here in
Python; the native Bowtie2 mapper and pysam's bundled samtools are reused.
No upstream shell, Julia program, clinical classifier or HLA predictor is run.
Original and conservative differences are declared in the generated report.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import csv
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import gzip
import hashlib
import json
import multiprocessing as mp
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import time
from typing import Callable
from uuid import uuid4

from .publication import publish_new_directory, remove_generated_tree

UPSTREAM_COMMIT = "57556da3c64eaeb8037df822a142fb0caf475435"
MAX_FASTQ_BYTES = 128 * 1024**2
MAX_REFERENCE_BYTES = 800 * 1024**2
MAX_LIBRARY_ROWS = 1_000_000
MAX_SUPPORTED_HITS = 1_000_000
INDEX_SUFFIXES = (".1.bt2", ".2.bt2", ".3.bt2", ".4.bt2", ".rev.1.bt2", ".rev.2.bt2")
_DNA = frozenset(b"ACGTN")


@dataclass(frozen=True)
class TargetDetectionOptions:
    library_policy: str = "strict"
    nullomer_length: int = 16
    min_base_quality: int = 20
    min_mapq: int = 10
    fusion_min_mapq: int = 30
    clip_ratio: float = 3.0
    score_at_35: float = 64.0
    score_at_150: float = 277.0
    fusion_min_overlap: int = 5
    max_pairs: int = 250_000
    max_seconds: float = 600.0
    threads: int = 1
    min_report_reads: int = 2

    def __post_init__(self):
        if self.library_policy not in {"strict", "author_fixture_compatibility"}:
            raise ValueError("Library policy must be strict or explicit author_fixture_compatibility.")
        if not 8 <= self.nullomer_length <= 32 or not 0 <= self.min_base_quality <= 93:
            raise ValueError("Nullomer length/Phred+33 quality is outside the supported range.")
        if not 0 <= self.min_mapq <= 60 or not 0 <= self.fusion_min_mapq <= 60:
            raise ValueError("MAPQ thresholds must be within 0–60.")
        import math
        if not all(math.isfinite(float(v)) for v in (self.clip_ratio, self.score_at_35, self.score_at_150, self.max_seconds)):
            raise ValueError("Finite clipping, alignment-score and CPU limits are required.")
        if self.clip_ratio <= 1 or not 0 < self.max_seconds <= 600:
            raise ValueError("Clipping ratio must exceed one; total time limit must be at most 600 seconds.")
        if not 1 <= self.fusion_min_overlap <= 50 or not 1 <= self.max_pairs <= 250_000:
            raise ValueError("Junction overlap/pair count exceeds the product bound.")
        if not 1 <= self.threads <= 4 or not 1 <= self.min_report_reads <= 100:
            raise ValueError("Use 1–4 mapper threads and an explicit positive read reporting threshold.")

    @property
    def score_slope(self) -> float:
        # The source awk prints two decimal places before the threshold is used.
        return float(f"{(self.score_at_150 - self.score_at_35) / 115:.2f}")


@dataclass(frozen=True)
class TargetSequenceInput:
    molecular_material: str
    specimen_type: str
    representation: str
    library_orientation: str
    library_protocol: str
    platform: str
    database_version: str
    reference_build: str
    database_provenance: str
    patient_id: str | None = None
    draw_id: str | None = None

    def validate(self):
        if self.molecular_material != "cfRNA" or self.specimen_type not in {"plasma", "serum"}:
            raise ValueError("This route requires explicitly declared plasma/serum cfRNA.")
        if self.representation != "paired_fastq_reads":
            raise ValueError("Paired sequencing reads are required; gene matrices cannot establish target sequences.")
        if self.library_orientation != "R1_forward_R2_reverse":
            raise ValueError("This source-derived branch requires declared stranded R1-forward/R2-reverse nullomer selection.")
        if any(not isinstance(v, str) or not v.strip() or len(v) > 500 for v in
               (self.library_protocol, self.platform, self.database_version, self.reference_build, self.database_provenance)):
            raise ValueError("Actual library/platform/database/reference provenance must be declared.")


@dataclass(frozen=True)
class FastqRecord:
    name: str
    sequence: bytes
    quality: bytes
    raw: bytes


def reverse_complement(sequence: bytes) -> bytes:
    return sequence.translate(bytes.maketrans(b"ACGTN", b"TGCAN"))[::-1]


def _read_fastq(path: Path, *, max_records: int, check: Callable[[], None]):
    if not path.is_file() or path.is_symlink() or not 0 < path.stat().st_size <= MAX_FASTQ_BYTES:
        raise ValueError("Each read file must be a nonempty regular FASTQ, at most 128 MiB compressed or plain.")
    opener = gzip.open if path.suffix == ".gz" else open
    total = 0
    seen = set()
    with opener(path, "rb") as stream:
        for number in range(max_records + 1):
            check()
            header = stream.readline(8194)
            if not header:
                return
            lines = [header] + [stream.readline(8194) for _ in range(3)]
            total += sum(map(len, lines))
            if total > MAX_FASTQ_BYTES or number == max_records:
                raise ValueError("FASTQ decompressed bytes or pair count exceeds the declared limit; no silent truncation.")
            if any(not line.endswith(b"\n") or len(line) > 8192 for line in lines):
                raise ValueError("FASTQ contains incomplete, oversized or unterminated four-line records.")
            h, seq, plus, qual = (line.rstrip(b"\r\n") for line in lines)
            if not h.startswith(b"@") or not plus.startswith(b"+") or not seq or len(seq) != len(qual):
                raise ValueError("FASTQ record structure/sequence-quality lengths are invalid.")
            if len(seq) > 2000 or not set(seq) <= _DNA or any(q < 33 or q > 126 for q in qual):
                raise ValueError("Reads must be uppercase A/C/G/T/N with valid Phred+33 quality and at most 2,000 bases.")
            token = h[1:].split()[0]
            if token.endswith((b"/1", b"/2")):
                token = token[:-2]
            try:
                name = token.decode("ascii")
            except UnicodeDecodeError as exc:
                raise ValueError("Read identifiers must be ASCII.") from exc
            if not name or len(name) > 250 or name in seen:
                raise ValueError("Read identifiers must be nonempty, bounded and unique within each mate file.")
            seen.add(name)
            yield FastqRecord(name, seq, qual, b"".join(lines))


def iter_paired_fastq(read1: Path, read2: Path, options: TargetDetectionOptions, *, check=lambda: None):
    from itertools import zip_longest
    for first, second in zip_longest(_read_fastq(read1, max_records=options.max_pairs, check=check),
                                    _read_fastq(read2, max_records=options.max_pairs, check=check)):
        if first is None or second is None or first.name != second.name:
            raise ValueError("FASTQ mates must have matching identifiers, order and record count.")
        yield first, second


def scan_nullomers(sequence: bytes, quality: bytes, lookup: set[bytes], options: TargetDetectionOptions) -> list[tuple[bytes, int]]:
    """The original parseRead rule is strictly quality > minqual, not >=."""
    k = options.nullomer_length
    if len(sequence) != len(quality):
        raise ValueError("Sequence-quality lengths differ.")
    threshold = options.min_base_quality + 33
    return [(sequence[i:i+k], i) for i in range(len(sequence)-k+1)
            if sequence[i:i+k] in lookup and min(quality[i:i+k]) > threshold]


def read_nullomer_list(path: Path, options: TargetDetectionOptions, *, with_audit=False):
    if not path.is_file() or path.is_symlink() or not 0 < path.stat().st_size <= 64 * 1024**2:
        raise ValueError("Nullomer lists must be bounded regular text files.")
    result = set()
    lengths = Counter()
    inactive = 0
    with path.open("rb") as stream:
        for line_no, line in enumerate(stream, 1):
            if line_no > MAX_LIBRARY_ROWS or len(line) > 256:
                raise ValueError("Nullomer library exceeds its bounded line/row budget.")
            value = line.strip().split(b"\t")[0]
            if not value or value.startswith(b"#"):
                continue
            lengths[len(value)] += 1
            if options.library_policy == "author_fixture_compatibility":
                if not 1 <= len(value) <= 32 or not set(value) <= _DNA:
                    raise ValueError("Original compatibility still requires bounded literal A/C/G/T/N nullomers.")
                if len(value) != options.nullomer_length:
                    # parseRead slices exactly k bases; these source entries
                    # can never be selected and are recorded in provenance.
                    inactive += 1
                    continue
            elif len(value) != options.nullomer_length or not set(value) <= frozenset(b"ACGT"):
                raise ValueError("Every strict nullomer must have the declared length and contain A/C/G/T only.")
            result.add(value)
    if not result:
        raise ValueError("An empty target library cannot define a detection experiment.")
    audit = {"source_rows": sum(lengths.values()), "length_counts": dict(lengths),
             "inactive_non_k_length_rows": inactive, "active_unique_entries": len(result)}
    return (result, audit) if with_audit else result


def _rows(path: Path):
    if not path.is_file() or path.is_symlink() or not 0 < path.stat().st_size <= 128 * 1024**2:
        raise ValueError("Candidate annotation tables must be bounded regular TSV files.")
    with path.open(encoding="utf-8", newline="") as stream:
        for line_no, row in enumerate(csv.reader(stream, delimiter="\t"), 1):
            if line_no > MAX_LIBRARY_ROWS or sum(map(len, row)) > 65536:
                raise ValueError("Candidate table row/field budget exceeded.")
            if row and row[0] and not row[0].startswith("#"):
                yield row


def load_candidate_annotations(annotation_files: dict[str, Path], gene_map: Path | None,
                               options: TargetDetectionOptions, *, kind: str):
    """Load the actual author's epitope/fusion TSV schema, not inferred genes."""
    if kind not in {"epitope", "fusion"}:
        raise ValueError("Only explicit epitope/fusion candidate branches are implemented.")
    genes = {}
    if kind == "epitope":
        if gene_map is None:
            raise ValueError("Epitope candidates require a versioned transcript/gene/symbol map.")
        for row in _rows(gene_map):
            if len(row) != 3:
                raise ValueError("Transcript mapping requires exactly three columns.")
            genes[row[0]] = (row[1], row[2])
    candidates = defaultdict(dict)
    homology = defaultdict(set)
    for database, path in annotation_files.items():
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", database):
            raise ValueError("Database identifiers must be explicit safe names.")
        for row in _rows(path):
            if len(row) < (5 if kind == "epitope" else 6):
                raise ValueError("Candidate annotation row is incomplete for its declared branch.")
            target = row[3] if kind == "epitope" else row[2]
            if not target or len(target) > 250:
                raise ValueError("Candidate target IDs are empty or too long.")
            peptide = row[2] if kind == "epitope" else row[1]
            gene, symbol = genes.get(target, ("", "")) if kind == "epitope" else ("", row[4])
            for word in row[0].split(";"):
                if not word:
                    continue
                seq = word.encode("ascii")
                allowed = _DNA if options.library_policy == "author_fixture_compatibility" else frozenset(b"ACGT")
                if len(seq) != options.nullomer_length or not set(seq) <= allowed:
                    raise ValueError("Annotation nullomers must have the declared A/C/G/T length.")
                entry = candidates[target].setdefault(seq, {"peptides": set(), "databases": set(),
                    "gene_id": gene, "symbol": symbol, "annotation": row[4] if kind == "epitope" else row[4],
                    "junction5": row[3] if kind == "fusion" else None,
                    "junction3": row[5] if kind == "fusion" else None})
                if (entry["gene_id"], entry["symbol"]) != (gene, symbol):
                    raise ValueError("A candidate has inconsistent gene mapping.")
                entry["peptides"].add(peptide)
                entry["databases"].add(database)
                homology[seq].add(target)
    if not candidates:
        raise ValueError("No candidate-specific annotation was available.")
    return dict(candidates), homology


def alignment_filter(read, options: TargetDetectionOptions, *, kind: str, fusion_junction: int = 500):
    """SAM-aligned sequence is already in reference orientation.

    The source uses MAPQ or a two-decimal interpolated AS threshold. Optional
    AS tags are located by name here rather than assuming the first SAM tag.
    Fusion overlap uses actual aligned reference bases, correcting the source
    awk's `ov`/`ovl` typo and avoiding deletion-as-coverage false support.
    """
    if read.is_unmapped:
        return "unmapped"
    if read.is_secondary or read.is_supplementary:
        return "nonprimary_alignment"
    if read.is_duplicate:
        return "marked_duplicate"
    if not read.is_paired or not (read.is_read1 or read.is_read2):
        return "missing_mate_role"
    length = len(read.query_sequence or "")
    if not length or read.cigartuples is None:
        return "missing_sequence_or_cigar"
    soft = sum(n for code, n in read.cigartuples if code == 4)
    low_mapq = read.mapping_quality < (options.fusion_min_mapq if kind == "fusion" else options.min_mapq)
    if kind == "fusion" or low_mapq:
        if length < soft * options.clip_ratio:
            return "excessive_soft_clipping"
    if low_mapq:
        if not read.has_tag("AS"):
            return "missing_alignment_score"
        expected = options.score_slope * (length - soft - 35) + options.score_at_35
        if read.get_tag("AS") < expected:
            return "low_alignment_score"
    if kind == "fusion":
        positions = [ref for query, ref in read.get_aligned_pairs() if query is not None and ref is not None]
        if sum(p < fusion_junction for p in positions) < options.fusion_min_overlap or sum(p >= fusion_junction for p in positions) < options.fusion_min_overlap:
            return "insufficient_junction_overlap"
    return None


def count_target_alignments(bam: Path, candidates, homology, options: TargetDetectionOptions,
                            *, kind: str, evidence_file: Path, check=lambda: None):
    import pysam
    counts = Counter()
    pairs = defaultdict(set)
    mates = defaultdict(lambda: defaultdict(set))
    reasons = Counter()
    ambiguous = Counter()
    alignments = evidence_rows = low_quality_hits = 0
    columns = ["read_id", "mate", "reference_id", "nullomer", "mapq", "alignment_score",
               "reverse_alignment", "reference_start", "reference_end", "candidate_target_count",
               "mapper_alternative_score", "nullomer_min_quality", "filter_reason"]
    with evidence_file.open("x", encoding="utf-8", newline="") as out, pysam.AlignmentFile(str(bam), "rb") as source:
        writer = csv.DictWriter(out, fieldnames=columns, delimiter="\t")
        writer.writeheader()
        for read in source.fetch(until_eof=True):
            check()
            alignments += 1
            if alignments > 2 * options.max_pairs:
                raise ValueError("Mapped primary alignment count exceeds the input pair budget.")
            reason = alignment_filter(read, options, kind=kind)
            reference = (read.reference_name or "").split(".", 1)[0]
            if reason is None and reference not in candidates:
                reason = "no_candidate_annotation"
            if reason:
                reasons[reason] += 1
                writer.writerow({"read_id": read.query_name, "mate": 1 if read.is_read1 else 2,
                                 "reference_id": reference, "mapq": read.mapping_quality, "filter_reason": reason})
                continue
            sequence = (read.query_sequence or "").encode("ascii")
            for word in candidates[reference]:
                position = sequence.find(word)
                if position < 0:
                    continue
                check()
                evidence_rows += 1
                if evidence_rows > MAX_SUPPORTED_HITS:
                    raise ValueError("Candidate evidence exceeds the one-million-row bound.")
                key = (reference, word)
                counts[key] += 1  # once per nullomer per mapped read, not per occurrence
                pairs[key].add(read.query_name)
                mates[key][read.query_name].add(1 if read.is_read1 else 2)
                q = read.query_qualities
                minimum = min(q[position:position+len(word)]) if q is not None else None
                if minimum is None or minimum <= options.min_base_quality:
                    low_quality_hits += 1
                is_ambiguous = len(homology[word]) > 1 or read.mapping_quality < options.min_mapq or read.has_tag("XS")
                if is_ambiguous:
                    ambiguous[key] += 1
                writer.writerow({"read_id": read.query_name, "mate": 1 if read.is_read1 else 2,
                    "reference_id": reference, "nullomer": word.decode(), "mapq": read.mapping_quality,
                    "alignment_score": read.get_tag("AS") if read.has_tag("AS") else None,
                    "reverse_alignment": read.is_reverse, "reference_start": read.reference_start,
                    "reference_end": read.reference_end, "candidate_target_count": len(homology[word]),
                    "mapper_alternative_score": read.get_tag("XS") if read.has_tag("XS") else None,
                    "nullomer_min_quality": minimum, "filter_reason": "source_counted_postmapping"})
    raw = []
    for (reference, word), count in sorted(counts.items()):
        ann = candidates[reference][word]
        raw.append({"reference_id": reference, "gene_id": ann["gene_id"], "symbol": ann["symbol"],
            "nullomer": word.decode(), "neoepitopes": ";".join(sorted(ann["peptides"])),
            "read_count": count, "read_pair_support": len(pairs[(reference, word)]),
            "both_mates_support": sum(len(v) == 2 for v in mates[(reference, word)].values()),
            "independent_molecule_support": None, "ambiguous_read_support": ambiguous[(reference, word)],
            "database": ";".join(sorted(ann["databases"])), "annotation": ann["annotation"],
            "junction5": ann["junction5"], "junction3": ann["junction3"]})
    # The source sorts by symbol/epitope then read_count and keeps the maximum
    # nullomer count. It never sums overlapping nullomers into extra reads.
    groups = defaultdict(list)
    for row in raw:
        key = (row["symbol"], row["neoepitopes"]) if kind == "epitope" else (row["reference_id"],)
        groups[key].append(row)
    summary = []
    for rows in groups.values():
        top = max(rows, key=lambda row: (row["read_count"], row["nullomer"], row["reference_id"]))
        if top["read_count"] >= options.min_report_reads:
            summary.append({**top, "nullomer_count": len(rows)})
    summary.sort(key=lambda row: (row["symbol"], row["neoepitopes"], row["reference_id"]))
    return raw, summary, {"mapped_records": alignments, "candidate_evidence_rows": evidence_rows,
        "filter_reasons": dict(reasons), "postmapping_low_quality_hits_counted_by_source_rule": low_quality_hits,
        "mapper_multihit_scope": "MAPQ/XS and library homology flags; not an exhaustive alternate-alignment list"}


def _digest(path: Path, check=lambda: None):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024**2), b""):
            check()
            result.update(block)
    return result.hexdigest()


def _native_operation(mode, arguments, queue):
    try:
        import pysam
        function = {"sort": pysam.sort, "rmdup": pysam.rmdup}[mode]
        function(*arguments, catch_stdout=False)
        queue.put({"ok": True})
    except BaseException as exc:
        queue.put({"ok": False, "error_type": type(exc).__name__})


def _pysam_task(mode, arguments, check):
    context = mp.get_context("spawn")
    queue = context.Queue(maxsize=1)
    worker = context.Process(target=_native_operation, args=(mode, arguments, queue))
    try:
        worker.start()
        while worker.is_alive():
            check()
            worker.join(.05)
        check()
        try:
            result = queue.get(timeout=1)
        except Exception as exc:
            raise RuntimeError("Native SAM operation did not return a completed receipt.") from exc
        if worker.exitcode != 0 or not result.get("ok"):
            raise RuntimeError("Native SAM operation failed; no completed scientific result was published.")
    finally:
        if worker.is_alive():
            worker.terminate()
            worker.join(2)
            if worker.is_alive():
                worker.kill()
                worker.join(2)
        queue.close()
        queue.join_thread()


def _map_pair(executable: Path, index: Path, read1: Path, read2: Path, sam: Path,
              options: TargetDetectionOptions, check):
    if not executable.is_file() or not executable.name.startswith("bowtie2"):
        raise ValueError("A controller-selected native Bowtie2 executable is required.")
    arguments = [str(executable), "-x", str(index), "-p", str(options.threads), "--no-unal",
                 "--omit-sec-seq", "--very-sensitive-local", "-1", str(read1), "-2", str(read2), "-S", str(sam)]
    log = sam.with_suffix(".mapper.log")
    with log.open("xb") as error:
        child = subprocess.Popen(arguments, cwd=sam.parent, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=error, shell=False,
                                 start_new_session=os.name != "nt")
        try:
            while child.poll() is None:
                check()
                if log.stat().st_size > 2 * 1024**2 or (sam.exists() and sam.stat().st_size > 256 * 1024**2):
                    raise ValueError("Native mapper log/SAM exceeds its output budget.")
                time.sleep(.05)
            if child.returncode:
                raise RuntimeError(f"Native Bowtie2 mapping failed with exit code {child.returncode}; no completed scientific output was published. Check the supplied index and host mapper dependency.")
            check()
        finally:
            if child.poll() is None:
                if os.name != "nt":
                    os.killpg(child.pid, signal.SIGTERM)
                else:
                    child.terminate()
                try:
                    child.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    if os.name != "nt":
                        os.killpg(child.pid, signal.SIGKILL)
                    else:
                        child.kill()
                    child.wait(timeout=2)


def _write_rows(path, rows, columns):
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def run_target_sequence_detection(read1: str | Path, read2: str | Path, output_dir: str | Path, *,
        metadata: TargetSequenceInput, nullomer_lists: dict[str, tuple[Path, Path]],
        annotation_files: dict[str, dict[str, Path]], indices: dict[str, Path],
        bowtie2_executable: Path, gene_map: Path | None = None,
        options: TargetDetectionOptions = TargetDetectionOptions(), cancel_event=None, progress_callback=None):
    """Read-only actual paired reads + explicit original-format references.

    Native executable selection is a controller argument, never a manifest
    grant or arbitrary model-provided shell. The function accepts no commands.
    Missing necessary mappings/references block rather than fake aligned hits.
    """
    metadata.validate()
    started = time.monotonic()
    def check():
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Target-sequence analysis cancelled; no completed result was published.")
        if time.monotonic() - started >= options.max_seconds:
            raise TimeoutError("Target-sequence total execution budget exceeded.")
    def progress(stage):
        check()
        if progress_callback:
            progress_callback({"stage": stage, "completed": None, "total": None})
    if not nullomer_lists or set(nullomer_lists) != set(annotation_files) or set(indices) != set(nullomer_lists) or not set(indices) <= {"epitope", "fusion"}:
        raise ValueError("Each declared epitope/fusion branch requires two stranded nullomer lists, annotations and a mapper index.")
    first, second = Path(read1).resolve(), Path(read2).resolve()
    output = Path(output_dir).resolve()
    if first == second or output.exists() or output == first.parent or first.is_relative_to(output) or second.is_relative_to(output):
        raise ValueError("Use distinct mate inputs and a new output directory outside the read-only source.")
    paths = {"read1": first, "read2": second}
    for branch, lists in nullomer_lists.items():
        if len(lists) != 2:
            raise ValueError("Every strand-specific library needs two mate-specific lists.")
        for i, p in enumerate(lists, 1):
            paths[f"{branch}_nullomers_{i}"] = Path(p).resolve()
        for database, p in annotation_files[branch].items():
            paths[f"{branch}_annotation_{database}"] = Path(p).resolve()
        for suffix in INDEX_SUFFIXES:
            paths[branch + "_index" + suffix] = Path(str(indices[branch]) + suffix).resolve()
    if gene_map is not None:
        paths["gene_map"] = Path(gene_map).resolve()
    if len(set(paths.values())) != len(paths):
        raise ValueError("Declared scientific input roles cannot alias one file.")
    if any(not p.is_file() or p.is_symlink() or p.stat().st_size <= 0 for p in paths.values()):
        raise ValueError("All read/reference/index inputs must be nonempty regular files.")
    if sum(p.stat().st_size for p in paths.values()) > MAX_REFERENCE_BYTES + 2 * MAX_FASTQ_BYTES:
        raise ValueError("Aggregate source/reference size exceeds the declared bound.")
    if any(output.is_relative_to(p.parent) for p in paths.values()):
        raise ValueError("Output must be outside all read-only input/reference directories.")
    progress("source_integrity")
    hashes = {name: _digest(path, check) for name, path in paths.items()}
    output.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(output.parent).free < 4 * MAX_FASTQ_BYTES + 256 * 1024**2:
        raise ValueError("At least 768 MiB free is required for the bounded owned work directory.")
    stage = output.parent / ("." + output.name + ".owned-" + uuid4().hex)
    stage.mkdir()
    work = stage / "work"
    work.mkdir()
    try:
        progress("stranded_pair_selection")
        libraries = {k: tuple(read_nullomer_list(Path(p), options, with_audit=True) for p in values) for k, values in nullomer_lists.items()}
        lookups = {k: tuple(value[0] for value in values) for k, values in libraries.items()}
        library_diagnostics = {}
        for branch, (a, b) in lookups.items():
            expected_reverse = {reverse_complement(word) for word in a}
            difference = len(expected_reverse ^ b)
            library_diagnostics[branch] = {"active_R1_entries": len(a), "active_R2_entries": len(b),
                "R1_source_audit": libraries[branch][0][1], "R2_source_audit": libraries[branch][1][1],
                "active_reverse_complement_difference": difference,
                "literal_N_entries": sum(b"N" in word for word in a) + sum(b"N" in word for word in b),
                "library_policy": options.library_policy}
            if difference and options.library_policy == "strict":
                raise ValueError("R2 library must match the exact reverse complements of the R1 nullomer library.")
        handles = {branch: ((work / (branch + "_1.fastq")).open("xb"),
                            (work / (branch + "_2.fastq")).open("xb")) for branch in lookups}
        selected = Counter()
        total_pairs = 0
        try:
            for r1, r2 in iter_paired_fastq(first, second, options, check=check):
                total_pairs += 1
                for branch, (left, right) in lookups.items():
                    if scan_nullomers(r1.sequence, r1.quality, left, options) or scan_nullomers(r2.sequence, r2.quality, right, options):
                        handles[branch][0].write(r1.raw)
                        handles[branch][1].write(r2.raw)
                        selected[branch] += 1
        finally:
            for h1, h2 in handles.values():
                h1.close()
                h2.close()
        if total_pairs == 0:
            raise ValueError("No actual paired reads were available.")
        del lookups, libraries
        columns = ["reference_id", "gene_id", "symbol", "nullomer", "neoepitopes", "read_count",
                   "read_pair_support", "both_mates_support", "independent_molecule_support",
                   "ambiguous_read_support", "database", "annotation", "junction5", "junction3"]
        diagnostics = {}
        candidate_counts = {}
        for branch in nullomer_lists:
            progress(branch + "_mapping")
            candidates, homology = load_candidate_annotations(annotation_files[branch], gene_map, options, kind=branch)
            evidence = stage / (branch + "_read_evidence.tsv")
            if selected[branch]:
                sam = work / (branch + ".sam")
                _map_pair(Path(bowtie2_executable), Path(indices[branch]), work / (branch + "_1.fastq"),
                          work / (branch + "_2.fastq"), sam, options, check)
                sorted_bam = work / (branch + ".sorted.bam")
                _pysam_task("sort", ("-m", "64M", "-@", "1", "-o", str(sorted_bam), str(sam)), check)
                bam = work / (branch + ".deduplicated.bam")
                _pysam_task("rmdup", (str(sorted_bam), str(bam)), check)
                progress(branch + "_candidate_evidence")
                raw, summary, diag = count_target_alignments(bam, candidates, homology, options,
                                                            kind=branch, evidence_file=evidence, check=check)
                shutil.copyfile(sam.with_suffix(".mapper.log"), stage / (branch + "_mapper.log"))
            else:
                raw, summary = [], []
                diag = {"mapped_records": 0, "candidate_evidence_rows": 0, "filter_reasons": {},
                        "postmapping_low_quality_hits_counted_by_source_rule": 0}
                _write_rows(evidence, [], ["read_id", "mate", "reference_id", "nullomer", "filter_reason"])
            _write_rows(stage / (branch + "_nullomer_counts.tsv"), raw, columns)
            _write_rows(stage / (branch + "_candidates.tsv"), summary, columns + ["nullomer_count"])
            diagnostics[branch] = {**diag, "selected_read_pairs": selected[branch]}
            candidate_counts[branch] = len(summary)
            del candidates, homology
        progress("report")
        summary = {"method_id": "cfrna_target_sequence_detection", "validation_level": "V1",
                   "implementation_kind": "source_derived_python_port_with_declared_fixes", "upstream_commit": UPSTREAM_COMMIT,
                   "input_pairs": total_pairs, "candidate_counts": candidate_counts, "diagnostics": diagnostics,
                   "library_diagnostics": library_diagnostics,
                   "count_unit": "mapped_reads_after_legacy_coordinate_duplicate_removal",
                   "independent_molecule_support": None, "detection_status": "candidate_support" if any(candidate_counts.values()) else "no_reportable_candidate_support",
                   "clinical_inference": False}
        from liquidbiopsy_agent.visualization.figure_export import save_figure
        from liquidbiopsy_agent.visualization.figure_style import PRIMARY, plot_context, style_axes
        with plot_context():
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            fig, ax = plt.subplots(figsize=(7, 3.8), layout="constrained")
            branches = list(candidate_counts)
            ax.bar(branches, [candidate_counts[b] for b in branches], color=PRIMARY)
            ax.set(title="Reportable candidate sequence groups", ylabel="Candidate groups", xlabel="Declared reference branch")
            ax.yaxis.get_major_locator().set_params(integer=True)
            style_axes(ax, grid="y")
            if not any(candidate_counts.values()):
                ax.text(.5, .5, "No reportable support under these inputs and filters",
                        ha="center", va="center", transform=ax.transAxes, fontsize=12)
            save_figure(fig, stage / "candidate_qc.png", dpi=140)
            plt.close(fig)
        (stage / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        (stage / "provenance.json").write_text(json.dumps({"metadata": asdict(metadata), "options": asdict(options),
            "input_sha256": hashes, "source_commit": UPSTREAM_COMMIT,
            "mapper": str(Path(bowtie2_executable).resolve()), "native_sam_operations": "pysam bundled samtools sort/rmdup; legacy coordinate duplicate removal, not UMI consensus",
            "created_utc": datetime.now(timezone.utc).isoformat()}, indent=2) + "\n")
        (stage / "report.md").write_text("# cfRNA target sequence evidence\n\n"
            f"Scanned {total_pairs:,} actual read pairs using declared stranded libraries. "
            f"Reportable epitope/fusion candidate groups: {sum(candidate_counts.values())}.\n\n"
            "![Candidate group QC](candidate_qc.png)\n\n"
            "The source counts each nullomer once per mapped read and reports the largest nullomer read count in a candidate group; overlapping nullomer counts are not added. Read-pair support is separately reported. Coordinate duplicate removal does not establish independent molecules or UMI consensus.\n\n"
            "The scanner preserves the original strict Phred quality > threshold. Original postmapping counting does not repeat that quality filter, so lower-quality mate hits remain explicitly flagged. MAPQ/XS and library homology flags record ambiguity, without claiming all alternative alignments were enumerated.\n\n"
            "Strict libraries require exact A/C/G/T k-mers and mate reverse-complement equality. The separately declared author_fixture_compatibility policy preserves literal N matching and records unequal active libraries; shorter original entries cannot match a k-base scanner and are inactive. This compatibility does not establish sequence specificity or a valid new clinical panel.\n\n"
            "Declared fixes: FASTQ structural/pair validation; SAM AS tag lookup by name; actual fusion junction overlap >= the declared minimum (the original awk ov/ovl typo is not reproduced). These fixes prevent a complete byte-for-byte original workflow conformity claim. Source-like alignment/duplicate primitives are reused without running upstream Shell or Julia.\n\n"
            "Candidate sequences are evidence of sequencing support only. They do not prove somatic status, antigen presentation, HLA binding, immunogenicity, cancer diagnosis or treatment utility. Database peptide labels are reference annotations, not new protein measurements. A negative table means no reportable support under this library, coverage and filtering, not tumour absence.\n")
        remove_generated_tree(work)
        if any(_digest(path, check) != hashes[name] for name, path in paths.items()):
            raise ValueError("A read/reference input changed during analysis.")
        check()
        artifacts = sorted(p.name for p in stage.iterdir() if p.is_file())
        (stage / ".complete.json").write_text(json.dumps({"method_id": summary["method_id"], "artifacts": artifacts,
            "input_sha256": hashes, "validation_level": "V1"}, indent=2) + "\n")
        publish_new_directory(stage, output, check=check)
        return {"output_dir": str(output), "summary": summary, "artifacts": artifacts}
    except BaseException:
        remove_generated_tree(stage)
        raise
