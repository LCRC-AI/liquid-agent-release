from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import sys
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


USER_AGENT = "LiquidBiopsyAgentEnaFastqDownloader/0.1"
READ_TIMEOUT_SECONDS = 180
RETRIES = 4
CHUNK_SIZE = 1024 * 1024


@dataclass
class FastqPlanItem:
    dataset_id: str
    manifest_path: str
    study_accession: str
    sample_accession: str
    experiment_accession: str
    run_accession: str
    file_index: int
    source_url: str
    local_path: str
    expected_bytes: int
    expected_md5: str
    duplicate_count: int = 1


@dataclass
class FastqEvent:
    dataset_id: str
    run_accession: str
    source_url: str
    local_path: str
    status: str
    expected_bytes: int = 0
    actual_bytes: int = 0
    expected_md5: str = ""
    actual_md5: str = ""
    message: str = ""
    started_at: str = ""
    finished_at: str = ""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def split_multi(value: str) -> list[str]:
    return [part.strip() for part in (value or "").split(";") if part.strip()]


def parse_int(value: str) -> int:
    return int(value) if value and value.isdigit() else 0


def normalize_ena_url(value: str) -> str:
    if value.startswith(("http://", "https://", "ftp://")):
        return value.replace("ftp://", "https://", 1)
    return "https://" + value


def dataset_id_from_manifest(root: Path, manifest: Path) -> str:
    rel = manifest.relative_to(root)
    parts = rel.parts
    if len(parts) >= 4 and parts[0] == "datasets":
        return parts[2]
    return manifest.parent.parent.name


def build_plan(root: Path) -> list[FastqPlanItem]:
    by_url: dict[str, FastqPlanItem] = {}
    duplicates: dict[str, int] = {}

    for manifest in sorted(root.glob("datasets/**/*_ena_read_run_manifest.tsv")):
        dataset_id = dataset_id_from_manifest(root, manifest)
        dataset_dir = manifest.parent.parent
        with manifest.open("r", encoding="utf-8", errors="replace", newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            for row in reader:
                urls = [normalize_ena_url(url) for url in split_multi(row.get("fastq_ftp", ""))]
                if not urls:
                    continue
                md5s = split_multi(row.get("fastq_md5", ""))
                byte_values = split_multi(row.get("fastq_bytes", ""))
                run = row.get("run_accession", "")
                for index, url in enumerate(urls, start=1):
                    parsed_name = Path(urlparse(url).path).name or f"{run}_{index}.fastq.gz"
                    local_path = dataset_dir / "raw" / "ena_fastq" / run / parsed_name
                    item = FastqPlanItem(
                        dataset_id=dataset_id,
                        manifest_path=str(manifest),
                        study_accession=row.get("study_accession", ""),
                        sample_accession=row.get("sample_accession", ""),
                        experiment_accession=row.get("experiment_accession", ""),
                        run_accession=run,
                        file_index=index,
                        source_url=url,
                        local_path=str(local_path),
                        expected_bytes=parse_int(byte_values[index - 1]) if index <= len(byte_values) else 0,
                        expected_md5=md5s[index - 1] if index <= len(md5s) else "",
                    )
                    if url in by_url:
                        duplicates[url] = duplicates.get(url, 1) + 1
                        continue
                    by_url[url] = item
                    duplicates[url] = 1

    for url, count in duplicates.items():
        by_url[url].duplicate_count = count
    return list(by_url.values())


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


def md5_file(path: Path) -> str:
    digest = hashlib.md5()  # noqa: S324 - ENA publishes MD5 for file integrity, not security.
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def integrity_marker(path: Path) -> Path:
    return Path(str(path) + ".integrity.json")


def read_integrity_marker(path: Path) -> dict | None:
    marker = integrity_marker(path)
    if not marker.exists():
        return None
    try:
        return json.loads(marker.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def write_integrity_marker(path: Path, expected_bytes: int, expected_md5: str, actual_md5: str) -> None:
    integrity_marker(path).write_text(
        json.dumps(
            {
                "verified_at": utc_now(),
                "expected_bytes": expected_bytes,
                "actual_bytes": path.stat().st_size,
                "expected_md5": expected_md5,
                "actual_md5": actual_md5,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def request_url(url: str, start: int = 0) -> Request:
    headers = {"User-Agent": USER_AGENT}
    if start > 0:
        headers["Range"] = f"bytes={start}-"
    return Request(url, headers=headers)


def verify_existing(path: Path, expected_bytes: int, expected_md5: str) -> tuple[bool, str, str]:
    if not path.exists() or path.stat().st_size <= 0:
        return False, "", "File does not exist."
    actual_bytes = path.stat().st_size
    if expected_bytes and actual_bytes != expected_bytes:
        return False, "", f"Existing file size mismatch: expected {expected_bytes}, found {actual_bytes}."
    marker = read_integrity_marker(path)
    if (
        marker
        and marker.get("expected_bytes") == expected_bytes
        and marker.get("actual_bytes") == actual_bytes
        and marker.get("expected_md5") == expected_md5
        and (not expected_md5 or marker.get("actual_md5"))
    ):
        return True, str(marker.get("actual_md5", "")), "Existing file verified from integrity marker."
    actual_md5 = md5_file(path) if expected_md5 else ""
    if expected_md5 and actual_md5.lower() != expected_md5.lower():
        return False, actual_md5, f"Existing file MD5 mismatch: expected {expected_md5}, found {actual_md5}."
    write_integrity_marker(path, expected_bytes, expected_md5, actual_md5)
    return True, actual_md5, "Existing file verified."


def _curl_command() -> str | None:
    return shutil.which("curl") or shutil.which("curl.exe")


def download_with_curl(url: str, tmp: Path) -> tuple[bool, str]:
    curl = _curl_command()
    if curl is None:
        return False, "curl is not available on PATH."
    tmp.parent.mkdir(parents=True, exist_ok=True)
    command = [
        curl,
        "--silent",
        "--show-error",
        "--fail",
        "--location",
        "--continue-at",
        "-",
        "--retry",
        "5",
        "--retry-delay",
        "5",
        "--retry-all-errors",
        "--connect-timeout",
        "60",
        "--speed-time",
        "300",
        "--speed-limit",
        "1024",
        "--output",
        str(tmp),
        url,
    ]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode == 0:
        return True, "curl completed successfully."
    return False, (result.stderr or result.stdout or f"curl exited with code {result.returncode}").strip()


def download_with_python(url: str, tmp: Path) -> tuple[bool, str]:
    start = tmp.stat().st_size if tmp.exists() else 0
    mode = "ab" if start > 0 else "wb"
    with urlopen(request_url(url, start), timeout=READ_TIMEOUT_SECONDS) as response:
        status = getattr(response, "status", None)
        if start > 0 and status != 206:
            mode = "wb"
        with tmp.open(mode) as handle:
            while True:
                chunk = response.read(CHUNK_SIZE)
                if not chunk:
                    break
                handle.write(chunk)
    return True, "urllib completed successfully."


def download_one(item: FastqPlanItem) -> FastqEvent:
    started_at = utc_now()
    path = Path(item.local_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    ok, actual_md5, message = verify_existing(path, item.expected_bytes, item.expected_md5)
    if ok:
        return FastqEvent(
            dataset_id=item.dataset_id,
            run_accession=item.run_accession,
            source_url=item.source_url,
            local_path=item.local_path,
            status="SKIPPED_EXISTS",
            expected_bytes=item.expected_bytes,
            actual_bytes=path.stat().st_size,
            expected_md5=item.expected_md5,
            actual_md5=actual_md5,
            message=message,
            started_at=started_at,
            finished_at=utc_now(),
        )

    tmp = path.with_suffix(path.suffix + ".part")
    last_error = message
    for attempt in range(1, RETRIES + 1):
        try:
            ok, download_message = download_with_curl(item.source_url, tmp)
            if not ok:
                ok, download_message = download_with_python(item.source_url, tmp)
                if not ok:
                    last_error = download_message
                    time.sleep(min(2 * attempt, 20))
                    continue
            tmp.replace(path)
            ok, actual_md5, message = verify_existing(path, item.expected_bytes, item.expected_md5)
            return FastqEvent(
                dataset_id=item.dataset_id,
                run_accession=item.run_accession,
                source_url=item.source_url,
                local_path=item.local_path,
                status="DOWNLOADED" if ok else "VERIFY_FAILED",
                expected_bytes=item.expected_bytes,
                actual_bytes=path.stat().st_size if path.exists() else 0,
                expected_md5=item.expected_md5,
                actual_md5=actual_md5,
                message=message if ok else f"Downloaded file failed verification: {message}",
                started_at=started_at,
                finished_at=utc_now(),
            )
        except HTTPError as exc:
            if exc.code == 416 and tmp.exists():
                tmp.replace(path)
                ok, actual_md5, message = verify_existing(path, item.expected_bytes, item.expected_md5)
                if ok:
                    return FastqEvent(
                        dataset_id=item.dataset_id,
                        run_accession=item.run_accession,
                        source_url=item.source_url,
                        local_path=item.local_path,
                        status="DOWNLOADED",
                        expected_bytes=item.expected_bytes,
                        actual_bytes=path.stat().st_size,
                        expected_md5=item.expected_md5,
                        actual_md5=actual_md5,
                        message="Partial file was already complete and verified.",
                        started_at=started_at,
                        finished_at=utc_now(),
                    )
            last_error = f"HTTPError {exc.code}: {exc.reason}"
        except (URLError, TimeoutError, OSError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        except Exception as exc:  # noqa: BLE001
            last_error = f"{type(exc).__name__}: {exc}"
        time.sleep(min(2 * attempt, 20))

    return FastqEvent(
        dataset_id=item.dataset_id,
        run_accession=item.run_accession,
        source_url=item.source_url,
        local_path=item.local_path,
        status="FAILED",
        expected_bytes=item.expected_bytes,
        actual_bytes=tmp.stat().st_size if tmp.exists() else path.stat().st_size if path.exists() else 0,
        expected_md5=item.expected_md5,
        actual_md5="",
        message=last_error,
        started_at=started_at,
        finished_at=utc_now(),
    )


def append_csv(path: Path, row: dict, lock: threading.Lock) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with lock:
        exists = path.exists() and path.stat().st_size > 0
        with path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(row.keys()))
            if not exists:
                writer.writeheader()
            writer.writerow(row)


def write_failure_markdown(path: Path, failures: Iterable[FastqEvent]) -> None:
    lines = [
        "# Failed ENA FASTQ Downloads",
        "",
        f"Generated at: `{utc_now()}`",
        "",
    ]
    failures = list(failures)
    if not failures:
        lines.append("No failed ENA FASTQ downloads were recorded.")
    for event in failures:
        lines.extend(
            [
                f"## {event.run_accession}",
                "",
                f"- Dataset: `{event.dataset_id}`",
                f"- Status: `{event.status}`",
                f"- Source URL: `{event.source_url}`",
                f"- Local path: `{event.local_path}`",
                f"- Expected bytes: `{event.expected_bytes}`",
                f"- Actual bytes: `{event.actual_bytes}`",
                f"- Message: {event.message}",
                "- Recommended action: Re-run this downloader; partial `.part` files are reused when the server supports HTTP range requests. If repeated failures persist, download the listed URL manually or with the ENA/SRA toolkit.",
                "",
            ]
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Download public ENA FASTQ files referenced by saved read_run manifests.")
    configured_root = os.environ.get("LIQUID_BIOPSY_DATA_ROOT", "").strip()
    parser.add_argument(
        "--output-root",
        type=Path,
        default=Path(configured_root).expanduser() if configured_root else None,
        required=not configured_root,
        help="Download root. Defaults to LIQUID_BIOPSY_DATA_ROOT when configured.",
    )
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument(
        "--dataset-id",
        action="append",
        default=[],
        help="Only download files for this dataset id. Can be supplied multiple times.",
    )
    parser.add_argument(
        "--max-new-download-gb",
        type=float,
        default=None,
        help="Cap newly downloaded bytes for this run. Existing verified files do not count toward the cap.",
    )
    args = parser.parse_args()

    root = args.output_root
    logs_dir = root / "_logs"
    manifest_dir = root / "_manifests"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)

    plan = build_plan(root)
    if args.dataset_id:
        allowed = {str(item).strip() for item in args.dataset_id if str(item).strip()}
        plan = [item for item in plan if item.dataset_id in allowed]
    skipped_by_budget = 0
    budget_bytes = int(args.max_new_download_gb * 1024**3) if args.max_new_download_gb is not None else None
    if budget_bytes is not None:
        selected: list[FastqPlanItem] = []
        planned_new_bytes = 0
        for item in plan:
            local_path = Path(item.local_path)
            existing_ok = local_path.exists() and local_path.stat().st_size > 0
            if existing_ok:
                selected.append(item)
                continue
            expected = max(0, int(item.expected_bytes or 0))
            if expected and planned_new_bytes + expected > budget_bytes:
                skipped_by_budget += 1
                continue
            selected.append(item)
            planned_new_bytes += expected
        plan = selected
    write_json(manifest_dir / "ena_fastq_download_plan.json", [asdict(item) for item in plan])
    write_csv(manifest_dir / "ena_fastq_download_plan.csv", [asdict(item) for item in plan])

    total_expected = sum(item.expected_bytes for item in plan)
    summary = {
        "generated_at": utc_now(),
        "output_root": str(root),
        "planned_file_count": len(plan),
        "planned_expected_bytes": total_expected,
        "planned_expected_gib": round(total_expected / 1024**3, 3),
        "workers": args.workers,
        "plan_only": args.plan_only,
        "dataset_id_filter": args.dataset_id,
        "max_new_download_gb": args.max_new_download_gb,
        "skipped_by_budget": skipped_by_budget,
    }
    write_json(logs_dir / "ena_fastq_run_summary.json", summary)

    print(f"Planned FASTQ files: {len(plan)}")
    print(f"Planned FASTQ GiB: {total_expected / 1024**3:.3f}")
    if args.dataset_id:
        print(f"Dataset filter: {', '.join(args.dataset_id)}")
    if budget_bytes is not None:
        print(f"Budget skipped files: {skipped_by_budget}")
    if args.plan_only:
        print(f"Plan: {manifest_dir / 'ena_fastq_download_plan.csv'}")
        return 0

    event_csv = logs_dir / "ena_fastq_download_log.csv"
    if event_csv.exists():
        event_csv.unlink()
    lock = threading.Lock()
    events: list[FastqEvent] = []
    completed = 0
    completed_bytes = 0

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
        futures = [executor.submit(download_one, item) for item in plan]
        for future in as_completed(futures):
            event = future.result()
            events.append(event)
            append_csv(event_csv, asdict(event), lock)
            completed += 1
            if event.status in {"DOWNLOADED", "SKIPPED_EXISTS"}:
                completed_bytes += event.actual_bytes
            print(
                f"[{completed}/{len(plan)}] {event.status} {event.dataset_id} "
                f"{event.run_accession} {event.actual_bytes} bytes",
                flush=True,
            )

    write_json(logs_dir / "ena_fastq_download_log.json", [asdict(event) for event in events])
    failures = [event for event in events if event.status not in {"DOWNLOADED", "SKIPPED_EXISTS"}]
    write_csv(logs_dir / "ena_fastq_failed_downloads.csv", [asdict(event) for event in failures])
    write_failure_markdown(logs_dir / "ena_fastq_failed_downloads.md", failures)

    final_summary = {
        **summary,
        "finished_at": utc_now(),
        "downloaded_or_existing_files": sum(event.status in {"DOWNLOADED", "SKIPPED_EXISTS"} for event in events),
        "failed_files": len(failures),
        "downloaded_or_existing_bytes": completed_bytes,
        "downloaded_or_existing_gib": round(completed_bytes / 1024**3, 3),
    }
    write_json(logs_dir / "ena_fastq_run_summary.json", final_summary)
    print(f"Downloaded or existing files: {final_summary['downloaded_or_existing_files']}")
    print(f"Failed files: {final_summary['failed_files']}")
    print(f"Logs: {logs_dir}")
    return 0 if not failures else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        raise SystemExit(130)
