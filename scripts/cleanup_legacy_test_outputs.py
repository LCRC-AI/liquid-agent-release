#!/usr/bin/env python3
"""Review then delete a bounded set of recognisable legacy test outputs.

No automatic volume-wide deletion. Run plan with an explicit dataset, inspect the
local audit JSON, then apply that exact inventory. Raw inputs are never candidates.
Conversation-owned outputs should instead use the application's Trash mechanism.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil


OUTPUT_NAMES = {"assistant", "analysis", "visualisation", "visualization"}
PREFIXES = ("cfdna_", "liquid_biopsy_method_advice", "plan_", "run_", "result_evaluation_",
            "analysis_concept_book", "step_report_", "autopilot_report_", "review_report_", "assistant_review_")


def inventory(root: Path) -> dict[str, dict]:
    rows = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"Symlinks require manual review: {path}")
        if path.is_file():
            stat = path.stat()
            rows[str(path.relative_to(root))] = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
    return rows


def _metadata_disappeared(function, path, error):
    # ExFAT on macOS may remove the AppleDouble file when its data file is removed.
    if isinstance(error, FileNotFoundError) and Path(path).name.startswith("._"):
        return
    raise error


def plan(dataset: Path, audit: Path, before: str) -> dict:
    dataset = dataset.resolve(strict=True)
    audit = audit.resolve()
    if not dataset.is_dir() or audit.is_relative_to(dataset):
        raise ValueError("Use a dataset directory and an audit file outside it.")
    if audit.exists():
        raise ValueError("Use a new audit file; existing evidence is never overwritten.")
    cutoff = datetime.fromisoformat(before).replace(tzinfo=timezone.utc).timestamp()
    all_files = inventory(dataset)
    candidates = {}
    for name in sorted(OUTPUT_NAMES):
        folder = dataset / name
        if not folder.exists():
            continue
        files = {path: meta for path, meta in all_files.items() if Path(path).parts[0] == name}
        if "._" + name in all_files:
            files["._" + name] = all_files["._" + name]
        meaningful = [Path(path) for path in files if not Path(path).name.startswith("._") and Path(path).name != ".DS_Store"]
        if not meaningful:
            raise ValueError(f"No provenance-bearing outputs in {folder}; inspect manually.")
        if not any(p.name.startswith(PREFIXES) and p.suffix in {".json", ".md"} for p in meaningful):
            raise ValueError(f"No known Liquid Agent output signature in {folder}.")
        for path in meaningful:
            template = "ucsc_track_hub_template" in path.parts and path.name in {"hub.txt", "genomes.txt", "trackDb.txt", "README.txt"}
            if not path.name.startswith(PREFIXES) and not template:
                raise ValueError(f"Unrecognised file, preserved for manual review: {dataset / path}")
        if any(meta["mtime_ns"] >= cutoff * 1e9 for meta in files.values()):
            raise ValueError(f"Recent files in {folder}; refuse to delete potentially active work.")
        candidates[name] = files
    candidate_paths = {path for files in candidates.values() for path in files}
    preserved = {path: meta for path, meta in all_files.items() if path not in candidate_paths}
    if not candidates or not preserved:
        raise ValueError("Require both identified outputs and preserved input files.")
    payload = {"version": 1, "dataset": str(dataset), "before_utc": before,
               "filesystem_identity": [dataset.stat().st_dev, dataset.stat().st_ino],
               "created_at": datetime.now(timezone.utc).isoformat(), "candidates": candidates,
               "preserved_inputs": preserved, "logical_bytes": sum(all_files[p]["size"] for p in candidate_paths)}
    payload["inventory_sha256"] = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    audit.parent.mkdir(parents=True, exist_ok=True)
    audit.write_text(json.dumps(payload, indent=2) + "\n")
    return payload


def apply(audit: Path) -> dict:
    payload = json.loads(audit.read_text())
    checksum = payload.pop("inventory_sha256")
    if hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest() != checksum:
        raise ValueError("Audit inventory changed; create and review a new plan.")
    dataset = Path(payload["dataset"]).resolve(strict=True)
    if [dataset.stat().st_dev, dataset.stat().st_ino] != payload["filesystem_identity"]:
        raise ValueError("Dataset filesystem identity changed; reattach and create a new review plan.")
    if audit.resolve().is_relative_to(dataset):
        raise ValueError("Audit must remain outside the dataset.")
    current = inventory(dataset)
    expected = {**payload["preserved_inputs"], **{p: m for rows in payload["candidates"].values() for p, m in rows.items()}}
    if current != expected or any(name not in OUTPUT_NAMES for name in payload["candidates"]):
        raise ValueError("Dataset changed since review; nothing was deleted.")
    receipt = audit.with_suffix(".applied.json")
    if receipt.exists():
        raise ValueError("This cleanup already has an application receipt.")
    for name in payload["candidates"]:
        folder = dataset / name
        if folder.is_symlink() or folder.resolve().parent != dataset:
            raise ValueError("Output directory identity changed; refusing deletion.")
    removed = []
    try:
        for name in payload["candidates"]:
            shutil.rmtree(dataset / name, onexc=_metadata_disappeared)
            if "._" + name in payload["candidates"][name]:
                (dataset / ("._" + name)).unlink(missing_ok=True)
            removed.append(name)
        preserved_unchanged = inventory(dataset) == payload["preserved_inputs"]
        if not preserved_unchanged:
            raise RuntimeError("Input inventory changed during cleanup; review the application receipt.")
        status = "completed"
    except BaseException:
        receipt.write_text(json.dumps({"status": "interrupted", "removed_directories": removed, "audit": str(audit)}, indent=2))
        raise
    result = {"status": status, "removed_directories": removed, "removed_files": sum(map(len, payload["candidates"].values())),
              "logical_bytes": payload["logical_bytes"], "preserved_files": len(payload["preserved_inputs"]),
              "preserved_inventory_unchanged": preserved_unchanged, "audit": str(audit)}
    receipt.write_text(json.dumps(result, indent=2) + "\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser("plan")
    prepare.add_argument("dataset", type=Path)
    prepare.add_argument("audit", type=Path)
    prepare.add_argument("--before", required=True, help="UTC date; all candidate files must be older.")
    execute = sub.add_parser("apply")
    execute.add_argument("audit", type=Path)
    args = parser.parse_args()
    result = plan(args.dataset, args.audit, args.before) if args.command == "plan" else apply(args.audit)
    if args.command == "plan":
        result = {"candidate_directories": list(result["candidates"]), "candidate_files": sum(map(len, result["candidates"].values())),
                  "preserved_files": len(result["preserved_inputs"]), "logical_bytes": result["logical_bytes"], "audit": str(args.audit)}
    print(json.dumps(result, indent=2))
