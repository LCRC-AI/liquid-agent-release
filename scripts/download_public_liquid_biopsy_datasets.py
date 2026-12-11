from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import html
import json
import os
import re
import shutil
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urljoin, urlparse
from urllib.request import Request, urlopen


USER_AGENT = "LiquidBiopsyAgentDatasetDownloader/0.1"
READ_TIMEOUT_SECONDS = 120
RETRIES = 3
DEFAULT_MAX_AUTO_FILE_GB = 10
DEFAULT_MAX_HASH_GB = 5
SUCCESS_FILE_STATUSES = {"DOWNLOADED", "SKIPPED_EXISTS", "ADOPTED_EXISTING"}
INCOMPLETE_FILE_STATUSES = {"FAILED", "NO_PUBLIC_RUNS", "MANUAL_REQUIRED", "SKIPPED_TOO_LARGE", "SKIPPED_SIZE_UNKNOWN"}


@dataclass
class LinkInfo:
    label: str
    url: str


@dataclass
class DatasetRecord:
    dataset_id: str
    aliases: list[str]
    section: str
    modality: str = ""
    primary_goal: str = ""
    workflow: str = ""
    current_fit: str = ""
    notes: list[str] = field(default_factory=list)
    links: list[LinkInfo] = field(default_factory=list)


@dataclass
class FileEvent:
    dataset_id: str
    source_type: str
    source_url: str
    local_path: str
    status: str
    bytes: int = 0
    sha256: str = ""
    message: str = ""


@dataclass
class DatasetEvent:
    dataset_id: str
    aliases: str
    section: str
    source_type: str
    status: str
    local_dir: str
    downloaded_files: int
    downloaded_bytes: int
    notes: str
    recommended_action: str


class LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        for key, value in attrs:
            if key.lower() == "href" and value:
                self.hrefs.append(html.unescape(value))


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def slug(value: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip())
    return clean.strip("._") or "unknown"


def strip_markdown(value: str) -> str:
    value = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", value)
    value = value.replace("`", "")
    value = re.sub(r"<br\s*/?>", " ", value, flags=re.I)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def split_markdown_row(line: str) -> list[str]:
    line = line.strip()
    if not line.startswith("|") or not line.endswith("|"):
        return []
    return [cell.strip() for cell in line.strip("|").split("|")]


def extract_links(text: str) -> list[LinkInfo]:
    return [LinkInfo(label=m.group(1).strip(), url=m.group(2).strip()) for m in re.finditer(r"\[([^\]]+)\]\(([^)]+)\)", text)]


def extract_accessions(text: str) -> list[str]:
    codes = re.findall(r"`([^`]+)`", text)
    accessions: list[str] = []
    for code in codes:
        for part in re.split(r"\s*/\s*|\s*,\s*|\s+and\s+", code):
            part = part.strip()
            if part:
                accessions.append(part)
    if not accessions:
        accessions = [strip_markdown(text)]
    return list(dict.fromkeys(accessions))


def parse_catalog(path: Path) -> list[DatasetRecord]:
    lines = path.read_text(encoding="utf-8").splitlines()
    current_section = "Unsectioned"
    headers: list[str] = []
    records: dict[str, DatasetRecord] = {}

    for line in lines:
        if line.startswith("## "):
            current_section = strip_markdown(line.lstrip("# "))
            headers = []
            continue
        if not line.startswith("|"):
            continue
        cells = split_markdown_row(line)
        if not cells or all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
            continue
        if any("Dataset" in cell or cell == "Resource" for cell in cells):
            headers = [strip_markdown(cell) for cell in cells]
            continue
        if not headers:
            continue

        row = dict(zip(headers, cells))
        first_key = "Dataset / accession" if "Dataset / accession" in row else "Resource" if "Resource" in row else headers[0]
        aliases = extract_accessions(row.get(first_key, ""))
        if not aliases:
            continue
        dataset_id = aliases[0]
        if dataset_id.lower() in {"yes", "partial", "no"}:
            continue

        links: list[LinkInfo] = []
        for value in row.values():
            links.extend(extract_links(value))
        links.extend(default_links_for_aliases(aliases))
        dedup_links = []
        seen_urls = set()
        for link in links:
            if link.url in seen_urls:
                continue
            seen_urls.add(link.url)
            dedup_links.append(link)

        existing = records.get(dataset_id)
        if existing is None:
            existing = DatasetRecord(
                dataset_id=dataset_id,
                aliases=aliases,
                section=current_section,
                modality=strip_markdown(row.get("Modality / assay", row.get("Best-fit analysis families", row.get("What it contains", "")))),
                primary_goal=strip_markdown(row.get("Primary goal", row.get("Why it matters", row.get("Practical interpretation", "")))),
                workflow=strip_markdown(row.get("Expected Liquid Agent workflow", row.get("Recommended first validation path", ""))),
                current_fit=strip_markdown(row.get("Current fit", row.get("Fit to current default workflow", ""))),
            )
            records[dataset_id] = existing
        for alias in aliases:
            if alias not in existing.aliases:
                existing.aliases.append(alias)
        for link in dedup_links:
            if all(link.url != old.url for old in existing.links):
                existing.links.append(link)
        note = strip_markdown(row.get("Notes", row.get("Why it matters", row.get("Practical interpretation", ""))))
        if note and note not in existing.notes:
            existing.notes.append(note)

    return list(records.values())


def default_links_for_aliases(aliases: Iterable[str]) -> list[LinkInfo]:
    links: list[LinkInfo] = []
    for alias in aliases:
        if re.fullmatch(r"GSE\d+", alias):
            links.append(LinkInfo(f"GEO {alias}", f"https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc={alias}"))
        elif re.fullmatch(r"PRJNA\d+", alias):
            links.append(LinkInfo(f"BioProject {alias}", f"https://www.ncbi.nlm.nih.gov/bioproject/{alias}"))
        elif re.fullmatch(r"PRJEB\d+", alias):
            links.append(LinkInfo(f"ENA {alias}", f"https://www.ebi.ac.uk/ena/browser/view/{alias}"))
        elif re.fullmatch(r"SRP\d+", alias):
            links.append(LinkInfo(f"SRA {alias}", f"https://www.ncbi.nlm.nih.gov/sra?term={alias}"))
        elif re.fullmatch(r"SRA\d+", alias):
            links.append(LinkInfo(f"SRA {alias}", f"https://www.ncbi.nlm.nih.gov/sra?term={alias}"))
        elif re.fullmatch(r"PRJCA\d+", alias):
            links.append(LinkInfo(f"NGDC BioProject {alias}", f"https://ngdc.cncb.ac.cn/bioproject/browse/{alias}"))
        elif re.fullmatch(r"CRA\d+", alias):
            links.append(LinkInfo(f"GSA {alias}", f"https://ngdc.cncb.ac.cn/gsa/browse/{alias}"))
    return links


def request_url(url: str) -> Request:
    return Request(url, headers={"User-Agent": USER_AGENT})


def open_url(url: str):
    return urlopen(request_url(url), timeout=READ_TIMEOUT_SECONDS)


def remote_file_size(url: str) -> int | None:
    try:
        request = Request(url, headers={"User-Agent": USER_AGENT}, method="HEAD")
        with urlopen(request, timeout=READ_TIMEOUT_SECONDS) as response:
            value = response.headers.get("Content-Length")
        return int(value) if value and value.isdigit() else None
    except Exception:  # noqa: BLE001
        return None


def list_directory(url: str) -> list[str]:
    with open_url(url) as response:
        content = response.read().decode("utf-8", errors="replace")
    parser = LinkParser()
    parser.feed(content)
    hrefs = []
    base = urlparse(url)
    for href in parser.hrefs:
        if href in {"../", "/"} or href.startswith("?"):
            continue
        joined = urljoin(url, href)
        parsed = urlparse(joined)
        if parsed.scheme != base.scheme or parsed.netloc != base.netloc:
            continue
        if not parsed.path.startswith(base.path):
            continue
        hrefs.append(joined)
    return hrefs


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_if_reasonable(path: Path, max_hash_bytes: int) -> str:
    if path.stat().st_size > max_hash_bytes:
        return ""
    return sha256_file(path)


def adopt_existing_root_file(root: Path | None, path: Path, dataset_id: str, source_type: str, url: str) -> FileEvent | None:
    if root is None:
        return None
    candidate = root / path.name
    if candidate.resolve() == path.resolve() or not candidate.exists() or candidate.stat().st_size <= 0:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.with_suffix(path.suffix + ".part").unlink(missing_ok=True)
    candidate.replace(path)
    return FileEvent(
        dataset_id=dataset_id,
        source_type=source_type,
        source_url=url,
        local_path=str(path),
        status="ADOPTED_EXISTING",
        bytes=path.stat().st_size,
        sha256="",
        message="Pre-existing root-level file moved into the organized dataset directory.",
    )


def download_file(
    url: str,
    path: Path,
    dataset_id: str,
    source_type: str,
    *,
    root: Path | None = None,
    max_file_bytes: int | None = None,
    allow_large_files: bool = False,
    max_hash_bytes: int = int(DEFAULT_MAX_HASH_GB * 1024**3),
) -> FileEvent:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > 0:
        return FileEvent(
            dataset_id=dataset_id,
            source_type=source_type,
            source_url=url,
            local_path=str(path),
            status="SKIPPED_EXISTS",
            bytes=path.stat().st_size,
            sha256=sha256_if_reasonable(path, max_hash_bytes),
            message="Existing non-empty file reused.",
        )

    adopted = adopt_existing_root_file(root, path, dataset_id, source_type, url)
    if adopted is not None:
        return adopted

    if max_file_bytes is not None and not allow_large_files:
        size = remote_file_size(url)
        if size is None:
            return FileEvent(
                dataset_id=dataset_id,
                source_type=source_type,
                source_url=url,
                local_path=str(path),
                status="SKIPPED_SIZE_UNKNOWN",
                message=(
                    "Remote file size could not be determined safely. "
                    "Re-run with --download-large-files to fetch it anyway."
                ),
            )
        if size is not None and size > max_file_bytes:
            return FileEvent(
                dataset_id=dataset_id,
                source_type=source_type,
                source_url=url,
                local_path=str(path),
                status="SKIPPED_TOO_LARGE",
                bytes=size,
                message=(
                    f"Remote file is {size} bytes, above the automatic download limit "
                    f"of {max_file_bytes} bytes. Re-run with --download-large-files to fetch it."
                ),
            )

    tmp = path.with_suffix(path.suffix + ".part")
    if tmp.exists() and (not path.exists() or path.stat().st_size == 0):
        tmp.unlink(missing_ok=True)
    last_error = ""
    for attempt in range(1, RETRIES + 1):
        try:
            with open_url(url) as response, tmp.open("wb") as out:
                shutil.copyfileobj(response, out, length=1024 * 1024)
            tmp.replace(path)
            return FileEvent(
                dataset_id=dataset_id,
                source_type=source_type,
                source_url=url,
                local_path=str(path),
                status="DOWNLOADED",
                bytes=path.stat().st_size,
                sha256=sha256_if_reasonable(path, max_hash_bytes),
                message=f"Downloaded on attempt {attempt}.",
            )
        except Exception as exc:  # noqa: BLE001
            last_error = f"{type(exc).__name__}: {exc}"
            time.sleep(min(2 * attempt, 10))
    if tmp.exists():
        tmp.unlink(missing_ok=True)
    return FileEvent(
        dataset_id=dataset_id,
        source_type=source_type,
        source_url=url,
        local_path=str(path),
        status="FAILED",
        message=last_error,
    )


def geo_series_prefix(accession: str) -> str:
    return f"{accession[:-3]}nnn"


def geo_base_url(accession: str) -> str:
    return f"https://ftp.ncbi.nlm.nih.gov/geo/series/{geo_series_prefix(accession)}/{accession}/"


def download_geo(
    accession: str,
    record: DatasetRecord,
    dataset_dir: Path,
    root: Path,
    max_auto_file_bytes: int,
    allow_large_files: bool,
) -> list[FileEvent]:
    events: list[FileEvent] = []
    base = geo_base_url(accession)
    for subdir, label in [("soft/", "geo_soft"), ("matrix/", "geo_matrix"), ("suppl/", "geo_supplementary")]:
        dir_url = urljoin(base, subdir)
        try:
            urls = [u for u in list_directory(dir_url) if not u.endswith("/")]
        except HTTPError as exc:
            status = "NOT_AVAILABLE" if exc.code == 404 else "FAILED"
            events.append(FileEvent(accession, label, dir_url, "", status, message=f"Directory listing failed: HTTPError {exc.code}: {exc.reason}"))
            continue
        except (URLError, TimeoutError) as exc:
            events.append(FileEvent(accession, label, dir_url, "", "FAILED", message=f"Directory listing failed: {type(exc).__name__}: {exc}"))
            continue
        if not urls:
            events.append(FileEvent(accession, label, dir_url, "", "NO_FILES", message="Directory listed successfully but contained no files."))
            continue
        for url in urls:
            parsed_name = Path(urlparse(url).path).name
            local = dataset_dir / subdir.strip("/") / parsed_name
            max_file_bytes = max_auto_file_bytes if label == "geo_supplementary" else None
            events.append(
                download_file(
                    url,
                    local,
                    accession,
                    label,
                    root=root,
                    max_file_bytes=max_file_bytes,
                    allow_large_files=allow_large_files,
                )
            )
    return events


def ena_manifest_url(accession: str) -> str:
    fields = ",".join(
        [
            "run_accession",
            "sample_accession",
            "experiment_accession",
            "study_accession",
            "fastq_ftp",
            "fastq_md5",
            "fastq_bytes",
            "submitted_ftp",
            "submitted_md5",
            "submitted_bytes",
            "library_strategy",
            "library_source",
            "library_selection",
            "instrument_platform",
            "instrument_model",
        ]
    )
    return (
        "https://www.ebi.ac.uk/ena/portal/api/filereport"
        f"?accession={quote(accession)}&result=read_run&fields={quote(fields)}&format=tsv&download=true"
    )


def download_ena_manifest(accession: str, dataset_dir: Path) -> FileEvent:
    url = ena_manifest_url(accession)
    path = dataset_dir / "manifests" / f"{accession}_ena_read_run_manifest.tsv"
    event = download_file(url, path, accession, "ena_run_manifest")
    if event.status in {"DOWNLOADED", "SKIPPED_EXISTS"} and path.exists():
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = [line for line in text.splitlines() if line.strip()]
        if len(lines) <= 1:
            event.status = "NO_PUBLIC_RUNS"
            event.message = "ENA returned no public read_run rows for this accession."
    return event


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def write_failure_markdown(path: Path, failures: list[DatasetEvent]) -> None:
    lines = [
        "# Failed Or Incomplete Dataset Downloads",
        "",
        f"Generated at: `{utc_now()}`",
        "",
    ]
    if not failures:
        lines.append("No failed or incomplete dataset downloads were recorded.")
    for event in failures:
        lines.extend(
            [
                f"## {event.dataset_id}",
                "",
                f"- Status: `{event.status}`",
                f"- Section: {event.section}",
                f"- Local directory: `{event.local_dir}`",
                f"- Notes: {event.notes or 'None'}",
                f"- Recommended action: {event.recommended_action or 'Review source manually.'}",
                "",
            ]
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def record_landing_pages(record: DatasetRecord, dataset_dir: Path) -> list[FileEvent]:
    events: list[FileEvent] = []
    for link in record.links:
        name = slug(link.label or Path(urlparse(link.url).path).name or "landing_page")
        if not name.lower().endswith(".html"):
            name += ".html"
        events.append(download_file(link.url, dataset_dir / "landing_pages" / name, record.dataset_id, "landing_page"))
    return events


def classify_source(record: DatasetRecord) -> str:
    aliases = " ".join(record.aliases)
    if re.search(r"\bGSE\d+\b", aliases):
        return "geo"
    if re.search(r"\b(PRJNA|PRJEB|PRJCA)\d+\b|\b(SRP|SRA)\d+\b|\bCRA\d+\b", aliases):
        return "project"
    return "resource"


def recommended_action(record: DatasetRecord, status: str) -> str:
    aliases = " ".join(record.aliases)
    if "controlled" in " ".join(record.notes).lower() or "dbgap" in " ".join(record.notes).lower():
        return "Controlled-access data: apply for dbGaP/project access, then download with authorized SRA Toolkit credentials."
    if re.search(r"\b(PRJNA|PRJEB|PRJCA)\d+\b|\b(SRP|SRA)\d+\b|\bCRA\d+\b", aliases):
        return "Review the saved run manifest and use an explicit raw-data download plan before fetching FASTQ/BAM files."
    if status == "PARTIAL":
        return "Inspect downloaded metadata and supplementary files; fetch raw reads only if required for the selected workflow."
    return "Review source landing page and update the catalog with a direct file endpoint if available."


def main() -> int:
    parser = argparse.ArgumentParser(description="Download public liquid-biopsy dataset metadata and directly available files.")
    parser.add_argument("--catalog", type=Path, default=Path("docs/reference/public-liquid-biopsy-datasets.md"))
    configured_root = os.environ.get("LIQUID_BIOPSY_DATA_ROOT", "").strip()
    parser.add_argument(
        "--output-root",
        type=Path,
        default=Path(configured_root).expanduser() if configured_root else None,
        required=not configured_root,
        help="Download root. Defaults to LIQUID_BIOPSY_DATA_ROOT when configured.",
    )
    parser.add_argument(
        "--max-auto-file-gb",
        type=float,
        default=DEFAULT_MAX_AUTO_FILE_GB,
        help="Maximum size for automatic GEO supplementary file downloads. Larger files are logged, not fetched.",
    )
    parser.add_argument(
        "--download-large-files",
        action="store_true",
        help="Download files above --max-auto-file-gb. This can fetch hundreds of GB or more.",
    )
    args = parser.parse_args()

    root: Path = args.output_root
    max_auto_file_bytes = int(args.max_auto_file_gb * 1024**3)
    logs_dir = root / "_logs"
    manifest_dir = root / "_manifests"
    root.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)
    manifest_dir.mkdir(parents=True, exist_ok=True)

    records = parse_catalog(args.catalog)
    write_json(manifest_dir / "dataset_inventory.json", [asdict(record) for record in records])
    write_csv(
        manifest_dir / "dataset_inventory.csv",
        [
            {
                "dataset_id": r.dataset_id,
                "aliases": ";".join(r.aliases),
                "section": r.section,
                "modality": r.modality,
                "current_fit": r.current_fit,
                "links": ";".join(link.url for link in r.links),
            }
            for r in records
        ],
    )

    all_file_events: list[FileEvent] = []
    dataset_events: list[DatasetEvent] = []

    for record in records:
        source_type = classify_source(record)
        base_dir = root / ("resources" if source_type == "resource" else "datasets") / source_type / slug(record.dataset_id)
        base_dir.mkdir(parents=True, exist_ok=True)
        write_json(base_dir / "metadata" / "catalog_record.json", asdict(record))

        file_events: list[FileEvent] = []
        file_events.extend(record_landing_pages(record, base_dir))

        geo_aliases = [alias for alias in record.aliases if re.fullmatch(r"GSE\d+", alias)]
        for alias in geo_aliases:
            file_events.extend(download_geo(alias, record, base_dir, root, max_auto_file_bytes, args.download_large_files))

        project_aliases = [alias for alias in record.aliases if re.fullmatch(r"(PRJNA|PRJEB|PRJCA|SRP|SRA|CRA)\d+", alias)]
        for alias in project_aliases:
            if alias.startswith(("PRJNA", "PRJEB", "SRA")):
                file_events.append(download_ena_manifest(alias, base_dir))
            elif alias.startswith("SRP"):
                file_events.append(download_ena_manifest(alias, base_dir))
            else:
                file_events.append(
                    FileEvent(
                        dataset_id=alias,
                        source_type="manual_manifest_required",
                        source_url="",
                        local_path="",
                        status="MANUAL_REQUIRED",
                        message="No stable unauthenticated bulk API was configured for this accession namespace.",
                    )
                )

        success_files = [e for e in file_events if e.status in SUCCESS_FILE_STATUSES]
        failed_files = [e for e in file_events if e.status in INCOMPLETE_FILE_STATUSES]
        downloaded_bytes = sum(e.bytes for e in success_files)
        if success_files and failed_files:
            status = "PARTIAL"
        elif success_files:
            status = "SUCCESS"
        else:
            status = "FAILED"
        dataset_events.append(
            DatasetEvent(
                dataset_id=record.dataset_id,
                aliases=";".join(record.aliases),
                section=record.section,
                source_type=source_type,
                status=status,
                local_dir=str(base_dir),
                downloaded_files=len(success_files),
                downloaded_bytes=downloaded_bytes,
                notes=" | ".join(record.notes),
                recommended_action=recommended_action(record, status),
            )
        )
        all_file_events.extend(file_events)

        write_json(base_dir / "metadata" / "file_events.json", [asdict(e) for e in file_events])

    write_json(logs_dir / "dataset_download_log.json", [asdict(e) for e in dataset_events])
    write_csv(logs_dir / "dataset_download_log.csv", [asdict(e) for e in dataset_events])
    write_json(logs_dir / "file_download_log.json", [asdict(e) for e in all_file_events])
    write_csv(logs_dir / "file_download_log.csv", [asdict(e) for e in all_file_events])
    failures = [event for event in dataset_events if event.status != "SUCCESS"]
    write_csv(logs_dir / "failed_downloads.csv", [asdict(e) for e in failures])
    write_failure_markdown(logs_dir / "failed_downloads.md", failures)
    write_json(
        logs_dir / "run_summary.json",
        {
            "generated_at": utc_now(),
            "catalog": str(args.catalog),
            "output_root": str(root),
            "dataset_count": len(dataset_events),
            "success_count": sum(e.status == "SUCCESS" for e in dataset_events),
            "partial_count": sum(e.status == "PARTIAL" for e in dataset_events),
            "failed_count": sum(e.status == "FAILED" for e in dataset_events),
            "file_event_count": len(all_file_events),
            "downloaded_bytes": sum(e.downloaded_bytes for e in dataset_events),
            "max_auto_file_bytes": max_auto_file_bytes,
            "large_file_downloads_enabled": args.download_large_files,
        },
    )

    print(f"Dataset records: {len(dataset_events)}")
    print(f"Success: {sum(e.status == 'SUCCESS' for e in dataset_events)}")
    print(f"Partial: {sum(e.status == 'PARTIAL' for e in dataset_events)}")
    print(f"Failed: {sum(e.status == 'FAILED' for e in dataset_events)}")
    print(f"Downloaded bytes: {sum(e.downloaded_bytes for e in dataset_events)}")
    print(f"Logs: {logs_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
