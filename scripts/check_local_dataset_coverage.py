from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any


DATA_ROOT_ENV_NAMES = (
    "LIQUID_BIOPSY_DATA_ROOT",
    "LIQUID_BIOPSY_DATA_ROOT_MACOS",
    "LIQUID_BIOPSY_DATA_ROOT_UBUNTU",
    "LIQUID_BIOPSY_DATA_ROOT_WINDOWS",
)


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def default_data_root() -> Path | None:
    for name in DATA_ROOT_ENV_NAMES:
        value = os.environ.get(name)
        if value:
            return Path(value).expanduser()
    return None


def dir_size_bytes(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    total = 0
    for item in path.rglob("*"):
        if item.is_file() and not item.name.startswith("._"):
            try:
                total += item.stat().st_size
            except OSError:
                continue
    return total


def load_matrix(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def assess_entry(entry: dict[str, Any], data_root: Path) -> dict[str, Any]:
    local_path = data_root / str(entry["relative_path"])
    exists = local_path.exists()
    size_bytes = dir_size_bytes(local_path) if exists else 0
    status = str(entry.get("status", "optional"))
    required_for_strict = status in {"required", "representative", "representative_subset"}
    return {
        **entry,
        "local_path": str(local_path),
        "exists": exists,
        "size_bytes": size_bytes,
        "size_gib": round(size_bytes / 1024**3, 3),
        "required_for_strict": required_for_strict,
        "ok": exists or not required_for_strict,
    }


def render_markdown(rows: list[dict[str, Any]], data_root: Path) -> str:
    missing = [row for row in rows if not row["ok"]]
    lines = [
        "# Local Liquid Agent Dataset Type-Coverage Check",
        "",
        f"- Data root: `{data_root}`",
        f"- Entries: {len(rows)}",
        f"- Present: {sum(row['exists'] for row in rows)}",
        f"- Missing required/representative: {len(missing)}",
        "",
        "| Family | Dataset | Scope | Status | Present | Size | Role |",
        "| --- | --- | --- | --- | --- | ---: | --- |",
    ]
    for row in rows:
        present = "yes" if row["exists"] else ("optional" if row["ok"] else "missing")
        lines.append(
            "| {family} | `{relative_path}` | {scope} | `{status}` | {present} | {size:.3f} GiB | {role} |".format(
                family=row["family"],
                relative_path=row["relative_path"],
                scope=row.get("module_scope", ""),
                status=row.get("status", ""),
                present=present,
                size=row["size_gib"],
                role=str(row.get("role", "")).replace("|", "/"),
            )
        )
    if missing:
        lines.extend(["", "## Missing Required Coverage", ""])
        lines.extend(f"- `{row['relative_path']}` ({row['family']})" for row in missing)
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check whether the mounted data root covers the representative Liquid Agent dataset matrix."
    )
    parser.add_argument(
        "--matrix",
        type=Path,
        default=repo_root() / "configs" / "local_type_coverage_datasets.json",
        help="Machine-readable type-coverage matrix.",
    )
    configured_root = default_data_root()
    parser.add_argument(
        "--data-root",
        type=Path,
        default=configured_root,
        required=configured_root is None,
        help="Dataset root to inspect. Defaults to LIQUID_BIOPSY_DATA_ROOT when configured.",
    )
    parser.add_argument("--json", action="store_true", help="Print JSON instead of Markdown.")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero when required/representative entries are missing.")
    parser.add_argument("--write-report", type=Path, default=None, help="Optional path for a Markdown report.")
    args = parser.parse_args()

    data_root = args.data_root.expanduser().resolve()
    matrix = load_matrix(args.matrix)
    rows = [assess_entry(entry, data_root) for entry in matrix.get("datasets", [])]
    payload = {
        "data_root": str(data_root),
        "matrix": str(args.matrix),
        "policy": matrix.get("policy", {}),
        "entry_count": len(rows),
        "present_count": sum(row["exists"] for row in rows),
        "missing_required_count": sum(not row["ok"] for row in rows),
        "rows": rows,
    }

    markdown = render_markdown(rows, data_root)
    if args.write_report is not None:
        args.write_report.parent.mkdir(parents=True, exist_ok=True)
        args.write_report.write_text(markdown, encoding="utf-8")

    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(markdown)

    if args.strict and payload["missing_required_count"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
