"""Bounded read-only structural review of attached scientific metadata tables.

Headers identify a *structural convention*, never an assay, clinical truth,
scientific provenance, compatible task or permission to execute. Identifiers,
arbitrary headers, sequences, paths and individual measurements remain local.
This module writes nothing and has no analysis/runtime or optional dependencies.
The controller supplies the attached source directory; it is not a model path
reader. Only CSV/TSV and bounded scored interval text within that directory
are considered. Interval records establish no assay or measurement provenance.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
import hashlib
import io
import math
import os
from pathlib import Path
import stat
import time
from typing import Any


MAX_FILES = 32
MAX_FILE_BYTES = 2 * 1024**2
MAX_TOTAL_BYTES = 12 * 1024**2
MAX_ROWS = 100_000
MAX_COLUMNS = 2048
MAX_CELLS = 500_000
MAX_ENTRIES = 512
MAX_DEPTH = 2
_SKIP_DIRS = {"analysis", "outputs", "results", "reports", "node_modules", "dist", "site", "docs_site"}
_UNKNOWN = {"", "unknown", "unspecified", "not available", "not_available", "not known", "not specified",
            "unavailable", "missing", "na", "n/a", "none", "null"}
_HEADERS = {
    "capture_panel": ("target", "library_version", "negative_control"),
    "sample_hierarchy": ("sample_id", "patient_id", "draw_id", "aliquot_id", "condition", "batch", "role"),
    "mark_hierarchy": ("sample_id", "patient_id", "draw_id", "mark", "replicate_id", "reference_build", "control"),
    "mrd_design_metadata": ("plasma_ml", "input_ng", "tracked_loci", "unique_molecules", "negative_mutants", "negative_molecules", "matched_wbc", "recovery_efficiency"),
    "platelet_handling_metadata": ("sample_id", "purity_percent", "processing_hours", "activation_marker", "drug_exposure"),
    "breakend_metadata": ("patient_id", "draw_id", "marker", "chrom1", "pos1", "orientation1", "chrom2", "pos2", "orientation2", "clone", "duplex_mutant", "duplex_total", "copy_number"),
    "paired_fluid_metadata": ("patient_id", "fluid", "draw_day", "processing_hours", "units", "concentration", "renal_context"),
}


class _Bound(Exception):
    pass


class _Cancelled(Exception):
    pass


@dataclass
class _Budget:
    started: float
    seconds: float
    cancel_event: Any = None
    entries: int = 0
    rows: int = 0
    cells: int = 0
    bytes: int = 0

    def check(self) -> None:
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise _Cancelled
        if time.monotonic() - self.started > self.seconds:
            raise _Bound


@dataclass
class _Table:
    path: Path
    role: str
    header: tuple[str, ...]
    rows: list[tuple[str, ...]]
    signature: tuple[int, int, int, int, int]
    sha256: str


def _signature(value: os.stat_result) -> tuple[int, int, int, int, int]:
    return value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns


def _safe_root(source: str | Path) -> Path:
    raw = Path(source).absolute()
    if ".." in raw.parts:
        raise ValueError
    aliases = {Path("/tmp"): Path("/private/tmp"), Path("/var"): Path("/private/var")}
    for component in (raw, *raw.parents):
        if component.is_symlink() and (component not in aliases or component.resolve() != aliases[component]):
            raise ValueError
    root = raw.resolve()
    if not root.is_dir():
        raise ValueError
    return root


def _candidates(root: Path, budget: _Budget, counts: dict[str, int]) -> list[Path]:
    candidates: list[Path] = []
    pending = [(root, 0)]
    while pending:
        directory, depth = pending.pop()
        budget.check()
        entries = []
        with os.scandir(directory) as stream:
            for entry in stream:
                budget.check()
                budget.entries += 1
                if budget.entries > MAX_ENTRIES:
                    raise _Bound
                entries.append(entry)
        for entry in sorted(entries, key=lambda value: value.name):
            budget.check()
            if entry.name.startswith("."):
                continue
            if entry.is_symlink():
                counts["unsafe_alias_count"] += 1
                continue
            if entry.is_dir(follow_symlinks=False):
                if entry.name not in _SKIP_DIRS and depth < MAX_DEPTH:
                    pending.append((Path(entry.path), depth + 1))
                elif entry.name not in _SKIP_DIRS:
                    counts["scan_depth_limit_reached"] = True
                continue
            if Path(entry.name).suffix.lower() not in {".csv", ".tsv", ".bed", ".bedgraph"}:
                continue
            counts["candidate_file_count"] += 1
            if counts["candidate_file_count"] > MAX_FILES:
                raise _Bound
            value = entry.stat(follow_symlinks=False)
            if not stat.S_ISREG(value.st_mode) or value.st_nlink != 1:
                counts["unsafe_alias_count"] += 1
                continue
            if not 0 < value.st_size <= MAX_FILE_BYTES:
                counts["rejected_file_count"] += 1
                continue
            if budget.bytes + value.st_size > MAX_TOTAL_BYTES:
                raise _Bound
            budget.bytes += value.st_size
            candidates.append(Path(entry.path))
    return candidates


def _read_bytes(path: Path, root: Path, budget: _Budget) -> tuple[bytes, tuple[int, int, int, int, int]]:
    budget.check()
    # Preserve all path-component evidence before resolve; reject inside-source
    # aliases as well as escapes. O_NOFOLLOW closes the final-component race.
    def check_path() -> None:
        for component in (path, *path.parents):
            if component == root.parent:
                break
            if component.is_symlink():
                raise ValueError
        if not path.resolve().is_relative_to(root):
            raise ValueError
    check_path()
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(descriptor, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or not 0 < before.st_size <= MAX_FILE_BYTES:
            raise ValueError
        chunks, size = [], 0
        while True:
            budget.check()
            block = stream.read(min(65536, MAX_FILE_BYTES + 1 - size))
            if not block:
                break
            chunks.append(block)
            size += len(block)
            if size > MAX_FILE_BYTES:
                raise ValueError
        after = os.fstat(stream.fileno())
    check_path()
    if _signature(before) != _signature(after) or _signature(after) != _signature(path.stat(follow_symlinks=False)):
        raise ValueError
    budget.check()
    return b"".join(chunks), _signature(after)


def _role(header: tuple[str, ...]) -> str | None:
    for role, expected in _HEADERS.items():
        if set(header) == set(expected):
            return role
    if len(header) >= 2 and header[0] == "feature_id":
        return "numeric_matrix"
    if len(header) >= 4 and header[:3] == ("chrom", "start", "end"):
        return "interval_signal_matrix"
    return None


def _parse(path: Path, root: Path, budget: _Budget) -> _Table | None:
    body, signature = _read_bytes(path, root, budget)
    if path.suffix.lower() in {".bed", ".bedgraph"}:
        return _parse_intervals(path, body, signature, budget)
    stream = csv.reader(io.StringIO(body.decode("utf-8-sig", errors="strict"), newline=""),
                        delimiter="\t" if path.suffix.lower() == ".tsv" else ",", strict=True)
    header = tuple(next(stream))
    budget.check()
    if not header or len(header) > MAX_COLUMNS or len(set(header)) != len(header):
        raise ValueError
    role = _role(header)
    if role is None:
        return None  # Unknown headers and bodies are never echoed or interpreted.
    rows = []
    budget.cells += len(header)
    for row in stream:
        budget.check()
        budget.rows += 1
        budget.cells += len(row)
        if budget.rows > MAX_ROWS or budget.cells > MAX_CELLS:
            raise _Bound
        if len(row) != len(header):
            raise ValueError
        if role in _HEADERS:
            rows.append(tuple(row[header.index(field)] for field in _HEADERS[role]))
        else:
            rows.append(tuple(row))
    if role == "interval_signal_matrix":
        rows = [(*_interval_coordinates(*row[:3]), *row[3:]) for row in rows]
    if role in _HEADERS:
        header = _HEADERS[role]
    return _Table(path, role, header, rows, signature, hashlib.sha256(body).hexdigest())


def _interval_coordinates(chrom: str, start: str, end: str) -> tuple[str, str, str]:
    if (not chrom or not start.isascii() or not end.isascii()
            or not start.isdigit() or not end.isdigit()
            or len(start) > 16 or len(end) > 16
            or not 0 <= int(start) < int(end) <= 2**53 - 1):
        raise ValueError
    return chrom, str(int(start)), str(int(end))


def _parse_intervals(path: Path, body: bytes, signature: tuple[int, int, int, int, int],
                     budget: _Budget) -> _Table:
    """Recognize scored interval structure without exporting coordinates/values.

    Four-column bedGraph and five/six-column scored interval text are separate
    layouts. A fractional fifth field is only a supplied numeric signal, not a
    claim of standard BED score validity, enrichment or sample independence.
    """
    rows: list[tuple[str, ...]] = []
    width = None
    for line in body.decode("utf-8-sig", errors="strict").splitlines():
        budget.check()
        if not line.strip() or line.startswith("#"):
            continue
        fields = tuple(line.split("\t"))
        expected = {4} if path.suffix.lower() == ".bedgraph" else {5, 6}
        if len(fields) not in expected or (width is not None and len(fields) != width):
            raise ValueError
        width = len(fields)
        budget.rows += 1
        budget.cells += len(fields)
        if budget.rows > MAX_ROWS or budget.cells > MAX_CELLS:
            raise _Bound
        start, end = fields[1:3]
        # Integer coordinates are structural checks; no coordinate is emitted.
        coordinates = _interval_coordinates(fields[0], start, end)
        if len(fields) == 6 and fields[5] not in {"+", "-", "."}:
            raise ValueError
        # Normalize only the local numeric coordinate identity for duplicates.
        signal = fields[3] if len(fields) == 4 else fields[4]
        rows.append((*coordinates, signal))
    if not rows:
        raise ValueError
    return _Table(path, "scored_interval_records", ("chrom", "start", "end", "signal"),
                  rows, signature, hashlib.sha256(body).hexdigest())


def _number(value: str, *, low: float | None = None, high: float | None = None, integer: bool = False) -> float | None:
    try:
        result = float(value)
    except (ValueError, OverflowError):
        return None
    if not math.isfinite(result) or (low is not None and result < low) or (high is not None and result > high) or (integer and (not result.is_integer() or abs(result) > 2**53-1)):
        return None
    return result


def _aggregate(values: list[str], *, low: float | None = None, high: float | None = None, integer: bool = False, disclose: bool = True) -> dict[str, Any]:
    valid = [_number(value, low=low, high=high, integer=integer) for value in values]
    numeric = [value for value in valid if value is not None]
    out: dict[str, Any] = {"supplied_count": sum(value.strip().lower() not in _UNKNOWN for value in values),
                           "valid_count": len(numeric), "missing_count": sum(value.strip().lower() in _UNKNOWN for value in values),
                           "invalid_count": sum(value.strip().lower() not in _UNKNOWN and number is None for value, number in zip(values, valid))}
    if disclose and len(numeric) >= 2:
        mean = math.fsum(value / len(numeric) for value in numeric)
        # Sample SD, with scaled differences to avoid summing enormous squares.
        differences = [abs(value - mean) for value in numeric]
        scale = max(differences)
        sd = scale * math.sqrt(math.fsum((value / scale)**2 for value in differences) / (len(numeric)-1)) if scale else 0.0
        if math.isfinite(mean) and math.isfinite(sd):
            out.update(mean=mean, sample_sd=sd)
    return out


def _base(table: _Table) -> dict[str, Any]:
    return {"role": table.role, "row_count": len(table.rows), "structural_schema_recognized": True}


def _matrix(table: _Table) -> dict[str, Any]:
    out = _base(table)
    ids = [row[0] for row in table.rows]
    values = [value for row in table.rows for value in row[1:]]
    out.update(sample_column_count=len(table.header)-1, unique_feature_count=len(set(ids)),
               duplicate_feature_row_count=len(ids)-len(set(ids)), empty_feature_id_count=ids.count(""),
               numeric_values=_aggregate(values, disclose=len(table.header) >= 3 and len(table.rows) >= 2),
               all_supplied_values_nonnegative_integers=bool(values) and all(_number(value, low=0, integer=True) is not None for value in values))
    return out


def _intervals(table: _Table) -> dict[str, Any]:
    out = _base(table)
    values = [value for row in table.rows for value in row[3:]]
    valid = [_number(value) for value in values]
    missing = [value.strip().lower() in _UNKNOWN or value.strip() == "." for value in values]
    out.update(numeric_signal_valid_count=sum(value is not None for value in valid),
               missing_signal_count=sum(missing),
               invalid_signal_count=sum(not absent and value is None for absent, value in zip(missing, valid)),
               duplicate_interval_record_count=len(table.rows)-len({row[:3] for row in table.rows}))
    if table.role == "interval_signal_matrix":
        out["sample_column_count"] = len(table.header) - 3
    return out


def _capture(table: _Table, matrices: list[_Table]) -> dict[str, Any]:
    out = _base(table)
    targets = [row[0] for row in table.rows]
    negatives = {row[0] for row in table.rows if row[2].strip().lower() in {"true", "1"}}
    valid_flags = all(row[2].strip().lower() in {"true", "false", "1", "0"} for row in table.rows)
    out.update(unique_target_count=len(set(targets)), duplicate_target_row_count=len(targets)-len(set(targets)),
               declared_library_count=len({row[1] for row in table.rows if row[1].strip().lower() not in _UNKNOWN}),
               negative_control_target_count=len(negatives), negative_control_flags_valid=valid_flags)
    matched = [matrix for matrix in matrices if set(targets) & {row[0] for row in matrix.rows}]
    out["matching_matrix_count"] = len(matched)
    # One unambiguous relation is required before linking panel and measurements.
    if len(matched) == 1 and valid_flags and len(set(targets)) == len(targets) and "" not in targets:
        matrix = matched[0]
        ids = [row[0] for row in matrix.rows]
        if len(set(ids)) == len(ids) and "" not in ids:
            out.update(matched_target_count=len(set(targets) & set(ids)), unmatched_target_count=len(set(targets)-set(ids)),
                       matrix_features_outside_panel_count=len(set(ids)-set(targets)),
                       negative_control_targets_present_count=len(negatives & set(ids)),
                       negative_control_values=_aggregate([value for row in matrix.rows if row[0] in negatives for value in row[1:]], low=0,
                                                          disclose=len(matrix.header) >= 3 and len(negatives & set(ids)) >= 2))
    return out


def _hierarchy(table: _Table) -> dict[str, Any]:
    out = _base(table)
    rows = [dict(zip(table.header, row)) for row in table.rows]
    patients = {row["patient_id"] for row in rows if row["patient_id"]}
    pairs = {(row["patient_id"], row["draw_id"]) for row in rows if row["patient_id"] and row["draw_id"]}
    patient_draws = Counter(patient for patient, _ in pairs)
    out.update(patient_count=len(patients), patient_draw_count=len(pairs),
               patients_with_repeated_draws_count=sum(value > 1 for value in patient_draws.values()),
               missing_patient_or_draw_count=sum(not row["patient_id"] or not row["draw_id"] for row in rows),
               duplicate_hierarchy_record_count=len(table.rows)-len(set(table.rows)))
    if table.role == "mark_hierarchy":
        marks: dict[tuple[str, str], set[str]] = defaultdict(set)
        for row in rows:
            if row["patient_id"] and row["draw_id"] and row["mark"]:
                marks[(row["patient_id"], row["draw_id"])].add(row["mark"])
        out.update(mark_count=len({row["mark"] for row in rows if row["mark"]}),
                   patient_draws_with_multiple_marks_count=sum(len(value) > 1 for value in marks.values()),
                   distinct_replicate_label_count=len({row["replicate_id"] for row in rows if row["replicate_id"]}),
                   control_role_supplied_count=sum(row["control"].strip().lower() not in _UNKNOWN for row in rows),
                   reference_build_label_count=len({row["reference_build"] for row in rows if row["reference_build"].strip().lower() not in _UNKNOWN}))
    else:
        out.update(sample_id_count=len({row["sample_id"] for row in rows if row["sample_id"]}),
                   aliquot_id_count=len({row["aliquot_id"] for row in rows if row["aliquot_id"]}),
                   batch_label_count=len({row["batch"] for row in rows if row["batch"]}))
    return out


def _mrd_design(table: _Table) -> dict[str, Any]:
    out = _base(table)
    # Availability only, including a one-row design: never reconstruct an
    # individual protocol/measurement row as a collection of scalar values.
    fields = (("plasma_volume", 0, False, True), ("input_mass", 1, False, True), ("tracked_loci", 2, True, True),
              ("unique_molecules", 3, True, False), ("negative_mutants", 4, True, False), ("negative_molecules", 5, True, True))
    for name, index, integer, positive in fields:
        values = [row[index] for row in table.rows]
        out[name + "_supplied"] = bool(values) and all(value.strip().lower() not in _UNKNOWN for value in values)
        numbers = [_number(value, low=0, integer=integer) for value in values]
        out[name + "_valid"] = bool(values) and all(value is not None and (not positive or value > 0) for value in numbers)
    out["negative_numerator_within_denominator"] = bool(table.rows) and all(
        _number(row[4], low=0, integer=True) is not None and _number(row[5], low=0, integer=True) is not None
        and 0 < float(row[5]) and float(row[4]) <= float(row[5]) for row in table.rows)
    out["matched_wbc_available"] = bool(table.rows) and all(row[6].strip().lower() in {"available", "true", "1"} for row in table.rows)
    out["matched_wbc_declaration_unknown"] = not table.rows or any(row[6].strip().lower() not in {"available", "unavailable", "true", "false", "1", "0"} for row in table.rows)
    out["recovery_efficiency_missing"] = not table.rows or any(row[7].strip().lower() in _UNKNOWN for row in table.rows)
    out["recovery_efficiency_valid"] = bool(table.rows) and all(_number(row[7], low=0, high=1) is not None for row in table.rows)
    return out


def _platelet(table: _Table) -> dict[str, Any]:
    out = _base(table)
    samples = {row[0] for row in table.rows if row[0]}
    out.update(unique_sample_count=len(samples),
               duplicate_sample_record_count=len(table.rows)-len({row[0] for row in table.rows}),
               purity_percent=_aggregate([row[1] for row in table.rows], low=0, high=100, disclose=len(samples) >= 2),
               processing_hours=_aggregate([row[2] for row in table.rows], low=0, disclose=len(samples) >= 2),
               activation_marker=_aggregate([row[3] for row in table.rows], low=0, disclose=len(samples) >= 2),
               drug_exposure_unknown_count=sum(row[4].strip().lower() in _UNKNOWN for row in table.rows))
    return out


def _breakends(table: _Table) -> dict[str, Any]:
    out = _base(table)
    groups: dict[tuple[Any, ...], list[tuple[Any, ...]]] = defaultdict(list)
    invalid = uncovered = shared = copy_unknown = evaluable = 0
    for row in table.rows:
        position1, position2 = _number(row[4], low=0, integer=True), _number(row[7], low=0, integer=True)
        if not row[0] or not row[1] or not row[3] or not row[6] or position1 is None or position2 is None or row[5] not in {"+", "-"} or row[8] not in {"+", "-"}:
            invalid += 1
        else:
            first, second = (row[3], position1, row[5]), (row[6], position2, row[8])
            groups[(row[0], row[1], *sorted((first, second)))].append((first, second))
        total, mutant = _number(row[11], low=0, integer=True), _number(row[10], low=0, integer=True)
        uncovered += total == 0
        evaluable += total is not None and total > 0 and mutant is not None and mutant <= total
        shared += len({value.strip() for value in row[9].split(",") if value.strip() and value.strip().lower() not in _UNKNOWN}) > 1
        copy_unknown += row[12].strip().lower() in _UNKNOWN
    reciprocal = []
    for value in groups.values():
        directions = set(value)
        if any((second, first) in directions for first, second in directions if first != second):
            reciprocal.append(value)
    out.update(patient_count=len({row[0] for row in table.rows if row[0]}),
               patient_draw_count=len({(row[0], row[1]) for row in table.rows if row[0] and row[1]}),
               invalid_breakend_record_count=invalid, structural_junction_group_count=len(groups),
               reciprocal_duplicate_group_count=len(reciprocal), reciprocal_duplicate_record_count=sum(len(value)-1 for value in reciprocal),
               uncovered_record_count=uncovered, molecule_count_fields_evaluable_record_count=evaluable,
               shared_marker_record_count=shared, copy_number_unknown_record_count=copy_unknown)
    return out


def _fluids(table: _Table) -> dict[str, Any]:
    out = _base(table)
    patients: dict[str, list[tuple[str, float | None, str | None]]] = defaultdict(list)
    unit_map = {"counts": "counts", "counts/ml": "counts_per_ml", "counts_per_ml": "counts_per_ml"}
    unknown_fluid = unknown_unit = 0
    for row in table.rows:
        fluid = row[1].strip().lower()
        unit = unit_map.get(row[4].strip().lower())
        unknown_fluid += fluid not in {"plasma", "urine", "csf"}
        unknown_unit += unit is None
        if row[0]:
            patients[row[0]].append((fluid, _number(row[2]), unit))
    paired = synchronous_patients = asynchronous_only_patients = synchronous = asynchronous = compatible = incompatible = unknown_pair_units = 0
    for rows in patients.values():
        plasma, urine = [row for row in rows if row[0] == "plasma"], [row for row in rows if row[0] == "urine"]
        if not plasma or not urine:
            continue
        paired += 1
        # Count pairs analytically; a large repeated-measure table must never
        # create an unbounded Cartesian join while answering a metadata audit.
        days1, days2 = (Counter(row[1] for row in values if row[1] is not None) for values in (plasma, urine))
        sync = sum(count * days2.get(day, 0) for day, count in days1.items())
        comparable = sum(days1.values()) * sum(days2.values())
        units1, units2 = (Counter(row[2] for row in values if row[2] is not None) for values in (plasma, urine))
        same_units = sum(count * units2.get(unit, 0) for unit, count in units1.items())
        known_units = sum(units1.values()) * sum(units2.values())
        synchronous += sync
        asynchronous += comparable - sync
        compatible += same_units
        incompatible += known_units - same_units
        unknown_pair_units += len(plasma) * len(urine) - known_units
        synchronous_patients += sync > 0
        asynchronous_only_patients += comparable > 0 and sync == 0
    out.update(patient_count=len(patients), patients_with_plasma_and_urine_count=paired,
               patients_with_synchronous_pair_count=synchronous_patients, patients_with_only_asynchronous_pairs_count=asynchronous_only_patients,
               synchronous_pair_count=synchronous, asynchronous_pair_count=asynchronous,
               same_allowlisted_unit_pair_count=compatible, different_allowlisted_unit_pair_count=incompatible,
               unknown_unit_pair_count=unknown_pair_units, unknown_fluid_record_count=unknown_fluid,
               unknown_unit_record_count=unknown_unit, missing_draw_day_count=sum(_number(row[2]) is None for row in table.rows),
               processing_hours=_aggregate([row[3] for row in table.rows], low=0, disclose=len(patients) >= 2),
               renal_context_unknown_count=sum(row[6].strip().lower() in _UNKNOWN for row in table.rows))
    return out


def review_source_intake(source: str | Path, *, cancel_event: Any = None, max_wall_seconds: float = 3.0) -> dict[str, Any]:
    """Return only fixed structural roles and privacy-reviewed aggregate fields.

    No source role is inferred from its filename. Unknown schemas are omitted;
    ambiguous panel/matrix relations remain unresolved. Review is bounded and
    fail-closed on cancellation, deadline or a source change. An omitted/invalid
    field is never a zero, missingness never establishes assay negativity, and a
    supplied declaration does not prove provenance, calibration or permission.
    """
    out: dict[str, Any] = {"schema": "liquid_source_intake_review_v1", "status": "complete",
                           "analysis_started": False, "scientific_provenance_validated": False,
                           "individual_records_disclosed": False, "reviews": []}
    counts = {"candidate_file_count": 0, "recognized_file_count": 0, "unrecognized_file_count": 0,
              "rejected_file_count": 0, "unsafe_alias_count": 0, "scan_depth_limit_reached": False}
    out.update(counts)
    if type(max_wall_seconds) not in {int, float} or not math.isfinite(max_wall_seconds) or not 0 < max_wall_seconds <= 10:
        out["status"] = "invalid_budget"
        return out
    budget = _Budget(time.monotonic(), max_wall_seconds, cancel_event)
    try:
        budget.check()
        root = _safe_root(source)
        root_before = _signature(root.stat())
        paths = _candidates(root, budget, counts)
        tables = []
        for path in paths:
            budget.check()
            try:
                table = _parse(path, root, budget)
            except (OSError, ValueError, UnicodeError, csv.Error, StopIteration):
                counts["rejected_file_count"] += 1
                continue
            if table is None:
                counts["unrecognized_file_count"] += 1
            else:
                counts["recognized_file_count"] += 1
                tables.append(table)
        matrices = [table for table in tables if table.role == "numeric_matrix"]
        dispatch = {"numeric_matrix": _matrix, "scored_interval_records": _intervals,
                    "interval_signal_matrix": _intervals,
                    "sample_hierarchy": _hierarchy, "mark_hierarchy": _hierarchy,
                    "mrd_design_metadata": _mrd_design, "platelet_handling_metadata": _platelet,
                    "breakend_metadata": _breakends, "paired_fluid_metadata": _fluids}
        reviews = []
        for table in tables:
            budget.check()
            reviews.append(_capture(table, matrices) if table.role == "capture_panel" else dispatch[table.role](table))
            budget.check()
        # Bind every emitted field to the same actual source bytes, not a stale
        # file-count scan or a user/model asserted ready flag.
        for table in tables:
            body, signature = _read_bytes(table.path, root, budget)
            if signature != table.signature or hashlib.sha256(body).hexdigest() != table.sha256:
                out["status"] = "source_changed"
                break
        else:
            if _signature(root.stat()) != root_before:
                out["status"] = "source_changed"
            else:
                out["reviews"] = reviews
    except _Cancelled:
        out["status"] = "cancelled"
    except _Bound:
        out["status"] = "bounded_review_incomplete"
    except (OSError, ValueError):
        out["status"] = "source_unavailable"
    out.update(counts)
    if out["status"] != "complete":
        out["reviews"] = []
    return out
