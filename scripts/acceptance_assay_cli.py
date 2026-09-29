#!/usr/bin/env python3
"""Exercise the real npm CLI with synthetic assay inputs; no LLM or clinical claims."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pandas as pd
from PIL import Image


def run(inputs: Path, output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=False)
    repo = Path(__file__).resolve().parents[1]
    entry = repo / "frontend" / "bin" / "liquid-agent.mjs"
    env = {**os.environ, "LIQUID_AGENT_PYTHON": sys.executable, "MPLBACKEND": "Agg"}
    catalog_run = subprocess.run(["node", str(entry), "skills", "tree", "--json"], env=env, text=True, capture_output=True, check=True, timeout=30)
    catalog = [s for s in json.loads(catalog_run.stdout) if s["key"].startswith("default:")]
    assert len(catalog) == 27
    for skill in catalog:
        loaded = subprocess.run(["node", str(entry), "skills", "load", skill["key"]], env=env, text=True, capture_output=True, check=True, timeout=30)
        assert skill["title"] in loaded.stdout and len(loaded.stdout) > 300
    originals = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs.rglob("*") if p.is_file()}
    cases = []
    for manifest in sorted(inputs.glob("*/input.assay.json")):
        spec = json.loads(manifest.read_text())
        for differential in ([False, True] if spec.get("contrast") else [False]):
            name = spec["assay"] + ("-contrast" if differential else "-qc")
            target = output / name
            command = ["node", str(entry), "assay", str(manifest), "--output", str(target)]
            if differential:
                command.append("--differential")
            result = subprocess.run(command, env=env, text=True, capture_output=True, timeout=180)
            if result.returncode:
                raise RuntimeError(f"{name} failed: {result.stderr[-2000:]}")
            report = (target / "report.md").read_text()
            assert "Synthetic" in report and "|" in report
            figures = re.findall(r"!\[[^]]*\]\(([^)]+)\)", report)
            assert figures
            for figure in figures:
                with Image.open(target / figure) as image:
                    image.verify()
                with Image.open(target / figure) as image:
                    assert min(image.size) > 100
            assert (target / ".complete.json").exists()
            if differential:
                frame = pd.read_csv(target / "differential_expression.csv")
                assert frame.padj.notna().any() and (frame.padj < .05).any()
            else:
                assert not (target / "differential_expression.csv").exists()
            cases.append({"case": name, "status": "passed", "figures": figures,
                          "tables": [p.name for p in target.glob("*.csv")], "report": str(target / "report.md")})
    assert len(cases) == 10, "Expected eight QC assays and two separately authorized RNA contrasts."
    for path, digest in originals.items():
        assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == digest
    receipt = {"synthetic": True, "interface": "npm CLI -> Python kernel", "cases": cases,
               "skill_packages_loaded": [s["key"] for s in catalog],
               "inputs_unchanged": True, "not_tested": ["real-cohort inference", "clinical validation"]}
    (output / "acceptance.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.inputs.resolve(), args.output.resolve()), indent=2))
