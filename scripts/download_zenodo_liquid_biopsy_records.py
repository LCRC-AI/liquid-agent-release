from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen


USER_AGENT = "LiquidBiopsyAgentZenodoDownloader/0.1"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_json_url(url: str) -> dict[str, Any]:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=120) as response:
        return json.loads(response.read())


def md5_file(path: Path) -> str:
    digest = hashlib.md5()  # noqa: S324 - Zenodo publishes MD5 for file integrity.
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_with_curl(url: str, target: Path) -> tuple[bool, str]:
    curl = shutil.which("curl") or "curl"
    part = Path(str(target) + ".part")
    target.parent.mkdir(parents=True, exist_ok=True)
    command = [
        curl,
        "--fail",
        "--location",
        "--continue-at",
        "-",
        "--retry",
        "8",
        "--retry-delay",
        "10",
        "--retry-all-errors",
        "--connect-timeout",
        "60",
        "--speed-time",
        "600",
        "--speed-limit",
        "1024",
        "--output",
        str(part),
        url,
    ]
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    if result.returncode != 0:
        return False, (result.stderr or result.stdout or f"curl exited with code {result.returncode}").strip()
    part.replace(target)
    return True, "Downloaded with curl."


def download_record(record_id: str, output_root: Path) -> dict[str, Any]:
    record = read_json_url(f"https://zenodo.org/api/records/{record_id}")
    dataset_dir = output_root / "datasets" / "resource" / f"zenodo_{record_id}"
    metadata_dir = dataset_dir / "metadata"
    files_dir = dataset_dir / "files"
    metadata_dir.mkdir(parents=True, exist_ok=True)
    files_dir.mkdir(parents=True, exist_ok=True)
    (metadata_dir / f"zenodo_{record_id}_record.json").write_text(
        json.dumps(record, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    events: list[dict[str, Any]] = []
    for item in record.get("files") or []:
        key = str(item.get("key") or "unknown")
        url = str((item.get("links") or {}).get("self") or (item.get("links") or {}).get("download") or "")
        expected_size = int(item.get("size") or 0)
        checksum = str(item.get("checksum") or "")
        expected_md5 = checksum.split(":", 1)[1] if checksum.startswith("md5:") else ""
        target = files_dir / key

        status = ""
        message = ""
        actual_md5 = ""
        if target.exists() and target.stat().st_size == expected_size and expected_size > 0:
            actual_md5 = md5_file(target) if expected_md5 else ""
            if not expected_md5 or actual_md5.lower() == expected_md5.lower():
                status = "SKIPPED_EXISTS"
                message = "Existing file verified."
            else:
                target.unlink()

        if not status:
            ok, message = download_with_curl(url, target)
            status = "DOWNLOADED" if ok else "FAILED"
            if ok and expected_md5:
                actual_md5 = md5_file(target)
                if actual_md5.lower() != expected_md5.lower():
                    status = "FAILED"
                    message = f"MD5 mismatch: expected {expected_md5}, found {actual_md5}."

        event = {
            "record_id": record_id,
            "file": key,
            "url": url,
            "local_path": str(target),
            "status": status,
            "expected_bytes": expected_size,
            "actual_bytes": target.stat().st_size if target.exists() else 0,
            "expected_md5": expected_md5,
            "actual_md5": actual_md5,
            "message": message,
            "finished_at": utc_now(),
        }
        events.append(event)
        (metadata_dir / "file_events.json").write_text(json.dumps(events, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(event, ensure_ascii=False), flush=True)

    summary = {
        "record_id": record_id,
        "title": (record.get("metadata") or {}).get("title"),
        "downloaded_at": utc_now(),
        "file_count": len(record.get("files") or []),
        "total_expected_bytes": sum(int(item.get("size") or 0) for item in record.get("files") or []),
        "events": events,
    }
    (metadata_dir / "download_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Download selected Zenodo liquid-biopsy records.")
    configured_root = os.environ.get("LIQUID_BIOPSY_DATA_ROOT", "").strip()
    parser.add_argument(
        "--output-root",
        type=Path,
        default=Path(configured_root).expanduser() if configured_root else None,
        required=not configured_root,
        help="Download root. Defaults to LIQUID_BIOPSY_DATA_ROOT when configured.",
    )
    parser.add_argument("--record-id", action="append", required=True)
    args = parser.parse_args()

    output_root = args.output_root.expanduser().resolve()
    log_dir = output_root / "_logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    summaries = [download_record(str(record_id), output_root) for record_id in args.record_id]
    (log_dir / "zenodo_download_events_20260620.json").write_text(
        json.dumps(summaries, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
