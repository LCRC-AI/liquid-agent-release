"""Current-message upload authority and bounded, single-file aggregate review.

Local receipts are controller-owned. An upload is neither a registered dataset
nor permission to inspect its parent, other uploads, or previous messages.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .conversations import ConversationStore

MAX_REVIEW_BYTES = 2 * 1024 * 1024
MAX_ROWS = 32_000
MAX_COLUMNS = 512


class UploadReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    receipt_version: Literal["message-upload-v1"] = "message-upload-v1"
    attachment_id: str = Field(pattern=r"^upload:[0-9a-f]{32}$")
    thread_id: str = Field(min_length=1, max_length=256)
    stored_name: str = Field(min_length=1, max_length=220)
    name: str = Field(min_length=1, max_length=180)
    mime: str = Field(min_length=1, max_length=128)
    size_bytes: int = Field(ge=0, le=50 * 1024 * 1024)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class BoundUpload:
    """Non-serialized controller capability, rechecked before every read."""
    receipt: UploadReceipt


def _cancel(event: Any) -> None:
    if event is not None and event.is_set():
        raise InterruptedError("The user stopped this turn.")


def _safe_file(path: Path, *, limit: int, cancel_event: Any = None) -> bytes:
    """No aliases, bounded read and unchanged descriptor/path identity."""
    for part in (path, *path.parents):
        if part.is_symlink():
            raise ValueError("Uploaded file aliases are not supported.")
    if path.resolve() != path:
        raise ValueError("The uploaded file path is not canonical.")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        before = os.fstat(descriptor)
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                or before.st_uid != os.getuid() or before.st_size > limit):
            raise ValueError("The uploaded file is not a bounded owned regular file.")
        chunks = []
        while True:
            _cancel(cancel_event)
            chunk = os.read(descriptor, 1024 * 1024)
            if not chunk:
                break
            chunks.append(chunk)
            if sum(map(len, chunks)) > limit:
                raise ValueError("The uploaded file exceeds the read limit.")
        after = os.fstat(descriptor)
        current = path.lstat()
        identity = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_nlink)
        if (identity(before) != identity(after) or identity(after) != identity(current)
                or path.resolve() != path or any(p.is_symlink() for p in (path, *path.parents))):
            raise ValueError("The uploaded file changed during inspection.")
        return b"".join(chunks)
    finally:
        os.close(descriptor)


def _root(thread_id: str) -> Path:
    record = ConversationStore().read(thread_id)
    if not record or record.get("status") != "active":
        raise ValueError("This conversation cannot inspect uploaded files.")
    owned = Path(record["output_root"])
    marker = json.loads(_safe_file(owned / ".owner.json", limit=4096))
    if marker != {"id": thread_id}:
        raise ValueError("The upload output ownership does not match this conversation.")
    root = owned / "uploads"
    if root.is_symlink() or any(p.is_symlink() for p in root.parents):
        raise ValueError("The upload directory cannot be an alias.")
    return root


def write_upload_receipt(thread_id: str, target: Path, *, name: str, mime: str,
                         content: bytes) -> tuple[str, Path]:
    root = _root(thread_id)
    if target.parent != root or target.is_symlink() or target.stat().st_nlink != 1:
        raise ValueError("The upload does not belong to this conversation.")
    attachment_id = "upload:" + target.name.split("-", 1)[0]
    receipt = UploadReceipt(attachment_id=attachment_id, thread_id=thread_id,
        stored_name=target.name, name=name, mime=mime, size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest())
    folder = root / ".receipts"
    if folder.is_symlink():
        raise ValueError("The receipt directory cannot be an alias.")
    folder.mkdir(exist_ok=True, mode=0o700)
    path = folder / (attachment_id.removeprefix("upload:") + ".json")
    with path.open("x", encoding="utf-8") as stream:
        os.chmod(path, 0o600)
        stream.write(receipt.model_dump_json() + "\n")
    return attachment_id, path


def _load(thread_id: str, attachment_id: str, *, cancel_event: Any = None) -> tuple[UploadReceipt, bytes]:
    if not isinstance(attachment_id, str) or not re.fullmatch(r"upload:[0-9a-f]{32}", attachment_id):
        raise ValueError("Select a valid uploaded attachment ID.")
    root = _root(thread_id)
    path = root / ".receipts" / (attachment_id[7:] + ".json")
    receipt = UploadReceipt.model_validate_json(_safe_file(path, limit=64 * 1024, cancel_event=cancel_event))
    if receipt.thread_id != thread_id or receipt.attachment_id != attachment_id:
        raise ValueError("The upload receipt belongs to a different conversation.")
    if (Path(receipt.stored_name).name != receipt.stored_name
            or not receipt.stored_name.startswith(attachment_id[7:] + "-")
            or "/" in receipt.name or "\\" in receipt.name
            or not re.fullmatch(r"[\w. -]+", receipt.name)):
        raise ValueError("The upload receipt has an invalid local filename.")
    content = _safe_file(root / receipt.stored_name, limit=50 * 1024 * 1024, cancel_event=cancel_event)
    if len(content) != receipt.size_bytes or hashlib.sha256(content).hexdigest() != receipt.sha256:
        raise ValueError("The uploaded file no longer matches its receipt.")
    return receipt, content


def bind_message_uploads(thread_id: str, attachment_ids: list[str] | None,
                         *, cancel_event: Any = None) -> tuple[BoundUpload, ...]:
    ids = attachment_ids or []
    if not isinstance(ids, list) or len(ids) > 16 or len(set(ids)) != len(ids):
        raise ValueError("Select at most 16 distinct uploaded files for this message.")
    bound = []
    total_bytes = 0
    for attachment_id in ids:
        receipt, _ = _load(thread_id, attachment_id, cancel_event=cancel_event)
        if receipt.mime.startswith("image/"):
            raise ValueError("Images must use the explicit vision attachment input.")
        total_bytes += receipt.size_bytes
        if total_bytes > 100 * 1024 * 1024:
            raise ValueError("Selected uploads exceed the 100 MB message limit.")
        bound.append(BoundUpload(receipt))
    return tuple(bound)


def upload_context(bound: tuple[BoundUpload, ...]) -> list[dict[str, Any]]:
    # Original filenames, full hashes and paths stay in the local receipt/UI.
    return [{"attachment_id": b.receipt.attachment_id,
             "format": "csv" if Path(b.receipt.name).suffix.lower() == ".csv" else
                       "tsv" if Path(b.receipt.name).suffix.lower() == ".tsv" else "unsupported",
             "size_bytes": b.receipt.size_bytes} for b in bound]


_ALIASES = {
    "sample": {"sample", "sample_id", "sampleid", "sample_name"},
    "patient": {"patient", "patient_id", "patientid", "subject", "subject_id"},
    "timepoint": {"time", "timepoint", "time_point", "visit", "visit_id", "collection_time", "collection_date"},
    "gene": {"gene", "gene_id", "gene_name", "symbol"},
    "chromosome": {"chrom", "chr", "chromosome"},
    "position": {"pos", "position", "start"},
    "reference": {"ref", "reference", "reference_allele"},
    "alternate": {"alt", "alternate", "alternate_allele"},
    "allele_fraction": {"vaf", "af", "allele_fraction", "variant_allele_fraction"},
}
_MISSING = {"", "na", "nan", "null", "none", "n/a"}


def inspect_message_upload(thread_id: str, attachment_id: str, bound: Any,
                           *, cancel_event: Any = None) -> dict[str, Any]:
    matches = [b for b in bound if isinstance(b, BoundUpload) and b.receipt.attachment_id == attachment_id]
    if len(matches) != 1:
        raise ValueError("This file is not attached to the current message. Select it explicitly before inspection.")
    receipt, content = _load(thread_id, attachment_id, cancel_event=cancel_event)
    if receipt != matches[0].receipt:
        raise ValueError("The upload receipt changed after this message was submitted.")
    base = {"attachment_id": attachment_id, "analysis_started": False, "source_registered": False,
            "inspection_scope": "current_message_single_file", "status": "unsupported", "role": "unknown_table"}
    suffix = Path(receipt.name).suffix.lower()
    if suffix not in {".csv", ".tsv"}:
        return {**base, "reason": "unsupported_format"}
    if len(content) > MAX_REVIEW_BYTES:
        return {**base, "reason": "review_byte_limit"}
    try:
        reader = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""),
                            delimiter="," if suffix == ".csv" else "\t", strict=True)
        header = next(reader)
        if not header or len(header) > MAX_COLUMNS:
            return {**base, "reason": "review_column_limit"}
        normalized = [h.strip().lower() for h in header]
        if len(set(normalized)) != len(normalized):
            return {**base, "reason": "duplicate_columns"}
        roles = {role: next((i for i, h in enumerate(normalized) if h in aliases), None)
                 for role, aliases in _ALIASES.items()}
        seen = {"sample": set(), "patient": set(), "timepoint": set()}
        missing = {role: 0 for role in seen}
        row_count = malformed = 0
        for row in reader:
            _cancel(cancel_event)
            if not row:
                continue
            row_count += 1
            if row_count > MAX_ROWS:
                return {**base, "reason": "review_row_limit"}
            if len(row) != len(header):
                malformed += 1
                continue
            for role in seen:
                index = roles[role]
                value = row[index].strip() if index is not None else ""
                if value.lower() in _MISSING:
                    missing[role] += 1
                else:
                    seen[role].add(value)
    except (UnicodeError, csv.Error, StopIteration):
        return {**base, "reason": "unreadable_delimited_table"}
    _cancel(cancel_event)
    # Recheck after parsing; never return a stale snapshot as current evidence.
    after, _ = _load(thread_id, attachment_id, cancel_event=cancel_event)
    if after != receipt:
        raise ValueError("The upload changed during inspection.")
    variant = all(roles[r] is not None for r in ("chromosome", "position", "reference", "alternate"))
    role = "variant_table" if variant else "sample_metadata" if roles["sample"] is not None else "unknown_table"
    return {**base, "status": "reviewed", "role": role,
            "schema_roles": [r for r, index in roles.items() if index is not None],
            "counts": {"row_count": row_count, "column_count": len(header), "malformed_row_count": malformed,
                "sample_count": len(seen["sample"]), "patient_count": len(seen["patient"]),
                "timepoint_count": len(seen["timepoint"]),
                "rows_missing_sample": missing["sample"], "rows_missing_patient": missing["patient"],
                "rows_missing_timepoint": missing["timepoint"]}}


def safe_upload_review(value: Any) -> dict[str, Any]:
    """Closed second boundary, even if an upstream review is compromised."""
    if not isinstance(value, dict):
        return {}
    result: dict[str, Any] = {"analysis_started": False, "source_registered": False,
        "inspection_scope": "current_message_single_file"}
    if re.fullmatch(r"upload:[0-9a-f]{32}", str(value.get("attachment_id", ""))):
        result["attachment_id"] = value["attachment_id"]
    for key, allowed in {"status": {"reviewed", "unsupported"},
            "role": {"variant_table", "sample_metadata", "unknown_table"},
            "reason": {"unsupported_format", "review_byte_limit", "review_column_limit",
                "duplicate_columns", "review_row_limit", "unreadable_delimited_table"}}.items():
        if value.get(key) in allowed:
            result[key] = value[key]
    roles = value.get("schema_roles")
    result["schema_roles"] = list(dict.fromkeys(r for r in roles if isinstance(r, str) and r in _ALIASES))[:len(_ALIASES)] if isinstance(roles, list) else []
    counts = value.get("counts") or {}
    if not isinstance(counts, dict):
        counts = {}
    result["counts"] = {k: v for k, v in counts.items() if k in {"row_count", "column_count", "malformed_row_count",
        "sample_count", "patient_count", "timepoint_count", "rows_missing_sample", "rows_missing_patient",
        "rows_missing_timepoint"} and type(v) is int and 0 <= v <= MAX_ROWS + MAX_COLUMNS}
    result["limitations"] = ["Only the explicitly selected current-message file was inspected.",
        "Schema roles and counts do not establish assay, variant validity, temporal order, readiness or clinical meaning.",
        "No raw records, identifiers, arbitrary headers, paths or measurement values were disclosed; no analysis or source registration occurred."]
    return result
