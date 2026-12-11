"""Fragment and coverage ingestion without optional neural-model dependencies."""
from __future__ import annotations

import gzip
import numpy as np
from pathlib import Path
from typing import Any, Callable, Iterable

from liquidbiopsy_agent.utils.storage import resolve_data_path

ProgressCallback = Callable[[dict[str, Any]], None]
_ALIGNMENT_INPUT_FORMATS = {"bam", "cram"}


def _emit_progress(progress_callback: ProgressCallback | None, event: str, **payload: Any) -> None:
    if progress_callback is None:
        return
    try:
        progress_callback({"event": event, **payload})
    except Exception:
        return


def _require_pysam():
    try:
        import pysam  # type: ignore
    except ImportError as e:
        raise ImportError(
            "pysam is required for BAM/CRAM blood-signal ingestion. "
            "Install with pip install -e \".[blood-io]\""
        ) from e
    return pysam


def _collect_input_files(
    input_path: Path,
    *,
    suffixes: tuple[str, ...],
) -> list[Path]:
    suffixes_norm = tuple(str(s).lower() for s in suffixes)
    if input_path.is_file():
        return [input_path] if input_path.name.lower().endswith(suffixes_norm) else []
    if not input_path.is_dir():
        raise NotADirectoryError(f"Input path is neither a file nor a directory: {input_path}")
    return sorted(
        p
        for p in input_path.iterdir()
        if p.is_file() and not p.name.startswith("._") and p.name.lower().endswith(suffixes_norm)
    )


def _iter_alignment_fragments(
    path: Path,
    *,
    fasta_path: str | Path | None = None,
) -> Iterable[tuple[str, int, int]]:
    pysam = _require_pysam()
    mode = "rc" if path.name.lower().endswith(".cram") else "rb"
    kwargs: dict[str, Any] = {}
    if mode == "rc":
        if fasta_path is None:
            raise ValueError("fasta_path is required when reading CRAM inputs.")
        kwargs["reference_filename"] = str(resolve_data_path(fasta_path, path_kind="CRAM reference FASTA", must_exist=True))
    with pysam.AlignmentFile(str(path), mode, **kwargs) as bam:
        for read in bam.fetch(until_eof=True):
            if read.is_unmapped or read.is_secondary or read.is_supplementary or read.is_duplicate or read.is_qcfail:
                continue
            if read.reference_id < 0:
                continue
            chrom = bam.get_reference_name(read.reference_id)
            if not chrom:
                continue
            if read.is_paired:
                # A paired molecule is represented once, including when read1
                # is the right-hand mate and TLEN is negative. Invalid pairs
                # cannot fall back to two aligned-read spans called fragments.
                if (not read.is_read1 or not read.is_proper_pair or read.mate_is_unmapped
                        or read.next_reference_id != read.reference_id or read.next_reference_start < 0
                        or read.template_length == 0):
                    continue
                start = min(int(read.reference_start), int(read.next_reference_start))
                end = start + abs(int(read.template_length))
                if (end < int(read.reference_end or start) or end <= int(read.next_reference_start)
                        or end > bam.get_reference_length(chrom)):
                    continue
            else:
                start = int(read.reference_start)
                end = int(read.reference_end or start)
            if end <= start:
                continue
            yield chrom, start, end


def _materialize_alignment_fragments_to_bed_dir(
    *,
    input_path: Path,
    input_format: str,
    output_dir: Path,
    fasta_path: str | Path | None = None,
    verbose: bool = True,
    progress_callback: ProgressCallback | None = None,
    cancel_event: Any | None = None,
) -> Path:
    def _raise_if_cancelled(current_file: str | None = None) -> None:
        if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
            suffix = f" while materializing {current_file}" if current_file else ""
            raise RuntimeError(f"Task cancelled by user{suffix}.")

    in_fmt = str(input_format).strip().lower()
    if in_fmt not in _ALIGNMENT_INPUT_FORMATS:
        raise ValueError(f"alignment materialization expects bam/cram, got '{input_format}'")
    suffixes = (".bam",) if in_fmt == "bam" else (".cram",)
    files = _collect_input_files(input_path, suffixes=suffixes)
    if not files:
        raise ValueError(f"No '*.{in_fmt}' files found in: {input_path}")
    output_dir.mkdir(parents=True, exist_ok=True)
    _emit_progress(
        progress_callback,
        "stage",
        stage="materialize_alignment_fragments",
        message="Materializing alignment files into fragment BED files.",
        input_dir=str(input_path),
        output_dir=str(output_dir),
        files_total=len(files),
        input_format=in_fmt,
    )
    for idx, path in enumerate(files, start=1):
        _raise_if_cancelled(path.name)
        sample_id = _sample_id_from_path(path)
        out_path = output_dir / f"{sample_id}.bed.gz"
        if out_path.exists():
            if verbose:
                print(f"[RESUME] Skip existing derived BED for alignment sample_id={sample_id}")
            _emit_progress(
                progress_callback,
                "item",
                stage="materialize_alignment_fragments",
                current=idx,
                total=len(files),
                sample_id=sample_id,
                source_file=path.name,
                status="skipped_existing",
                output_file=out_path.name,
            )
            continue
        if verbose:
            print(f"[ALIGNMENT] Materializing fragments: {path.name} -> {out_path.name}")
        with gzip.open(out_path, "wt", encoding="utf-8") as f:
            for chrom, start, end in _iter_alignment_fragments(path, fasta_path=fasta_path):
                _raise_if_cancelled(path.name)
                f.write(f"{chrom}\t{start}\t{end}\n")
        _emit_progress(
            progress_callback,
            "item",
            stage="materialize_alignment_fragments",
            current=idx,
            total=len(files),
            sample_id=sample_id,
            source_file=path.name,
            status="ok",
            output_file=out_path.name,
        )
    return output_dir


def _sample_id_from_path(path: Path) -> str:
    name = path.name
    lower = name.lower()
    for suffix in (
        ".vcf.gz",
        ".maf.tsv.gz",
        ".maf.gz",
        ".bedgraph.gz",
        ".wig.gz",
        ".narrowpeak.gz",
        ".broadpeak.gz",
        ".gappedpeak.gz",
        ".vcf",
        ".maf.tsv",
        ".maf",
        ".bam",
        ".cram",
        ".bigwig",
        ".bedgraph",
        ".wig",
        ".bw",
        ".narrowpeak",
        ".broadpeak",
        ".gappedpeak",
    ):
        if lower.endswith(suffix):
            return name[: -len(suffix)]
    for suffix in (".bed.gz", ".bed"):
        if lower.endswith(suffix):
            return name[:-len(suffix)]
    return path.stem


def _require_pybigwig():
    try:
        import pyBigWig  # type: ignore
    except ImportError as e:
        raise ImportError(
            "pyBigWig is required for bigWig blood-signal ingestion. "
            "Install with pip install -e \".[blood-io]\""
        ) from e
    return pyBigWig


def _open_text_track(path: Path):
    if path.name.lower().endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8", errors="ignore")
    return path.open("r", encoding="utf-8", errors="ignore")


def _chrom_sort_key(chrom: str) -> tuple[int, str]:
    c = str(chrom).strip()
    c_norm = c[3:] if c.lower().startswith("chr") else c
    if c_norm.isdigit():
        return (0, f"{int(c_norm):03d}")
    if c_norm in {"X", "x"}:
        return (1, "X")
    if c_norm in {"Y", "y"}:
        return (2, "Y")
    if c_norm in {"M", "MT", "m", "mt"}:
        return (3, "M")
    return (4, c_norm)


def _iter_bedgraph_rows(path: Path) -> Iterable[tuple[str, int, int, float]]:
    with _open_text_track(path) as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#") or s.startswith("track") or s.startswith("browser"):
                continue
            parts = s.split("\t")
            if len(parts) < 4:
                continue
            chrom = parts[0].strip()
            try:
                start = int(float(parts[1]))
                end = int(float(parts[2]))
                value = float(parts[3])
            except ValueError:
                continue
            if chrom and end > start and np.isfinite(value):
                yield chrom, start, end, value


def _iter_wig_rows(path: Path) -> Iterable[tuple[str, int, int, float]]:
    current_chrom = ""
    current_pos = 0
    span = 1
    step = 1
    mode = ""
    with _open_text_track(path) as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#") or s.startswith("track") or s.startswith("browser"):
                continue
            if s.startswith("fixedStep"):
                mode = "fixed"
                tokens = dict(
                    part.split("=", 1)
                    for part in s.split()
                    if "=" in part
                )
                current_chrom = str(tokens.get("chrom", "")).strip()
                current_pos = int(tokens.get("start", "1")) - 1
                step = int(tokens.get("step", "1"))
                span = int(tokens.get("span", "1"))
                continue
            if s.startswith("variableStep"):
                mode = "variable"
                tokens = dict(
                    part.split("=", 1)
                    for part in s.split()
                    if "=" in part
                )
                current_chrom = str(tokens.get("chrom", "")).strip()
                span = int(tokens.get("span", "1"))
                continue
            if mode == "fixed":
                try:
                    value = float(s)
                except ValueError:
                    continue
                if current_chrom and np.isfinite(value):
                    yield current_chrom, current_pos, current_pos + span, value
                current_pos += step
            elif mode == "variable":
                parts = s.split()
                if len(parts) < 2:
                    continue
                try:
                    pos = int(float(parts[0])) - 1
                    value = float(parts[1])
                except ValueError:
                    continue
                if current_chrom and np.isfinite(value):
                    yield current_chrom, pos, pos + span, value


def _iter_bigwig_rows(path: Path) -> Iterable[tuple[str, int, int, float]]:
    pybigwig = _require_pybigwig()
    with pybigwig.open(str(path)) as bw:
        chrom_items = sorted(bw.chroms().items(), key=lambda x: _chrom_sort_key(x[0]))
        for chrom, chrom_len in chrom_items:
            intervals = bw.intervals(chrom, 0, chrom_len)
            if not intervals:
                continue
            for start, end, value in intervals:
                if end > start and value is not None and np.isfinite(float(value)):
                    yield chrom, int(start), int(end), float(value)


def _load_coverage_rows(path: Path, *, input_format: str) -> list[tuple[str, int, int, float]]:
    in_fmt = str(input_format).strip().lower()
    if in_fmt in {"bedgraph", "bedgraph.gz"}:
        return list(_iter_bedgraph_rows(path))
    if in_fmt in {"wig", "wig.gz"}:
        return list(_iter_wig_rows(path))
    if in_fmt in {"bigwig", "bw"}:
        return list(_iter_bigwig_rows(path))
    raise ValueError(f"Unsupported coverage input format: {input_format}")
