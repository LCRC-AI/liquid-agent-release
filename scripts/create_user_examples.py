#!/usr/bin/env python3
"""Create small, explicitly synthetic user-tutorial datasets without an LLM call."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd


def create(root: Path) -> dict[str, str]:
    root.mkdir(parents=True, exist_ok=False)
    rng = np.random.default_rng(713)
    output = {}
    for assay, kind in [("digital-pcr", "partitions"), ("circulating-tumour-cells", "cell_counts"),
                        ("cell-free-rna", "raw_counts"), ("small-rna", "raw_counts"),
                        ("plasma-proteomics", "abundance"), ("plasma-metabolomics", "log_abundance"),
                        ("extracellular-vesicles", "abundance"), ("methylation-arrays", "beta")]:
        folder = root / assay
        folder.mkdir()
        spec = {"version": 1, "assay": assay, "value_kind": kind, "table": "measurements.csv", "synthetic": True}
        if kind == "partitions":
            table = pd.DataFrame({"sample_id": ["Blank", "Low", "Medium", "High", "Saturated"], "target": ["Target-A"] * 5,
                                  "positive_partitions": [0, 20, 200, 5000, 10000], "total_partitions": [10000] * 5,
                                  "partition_volume_nl": [.85] * 5, "dilution_factor": [1] * 5})
            spec["units"] = "copies/uL input"
        elif kind == "cell_counts":
            table = pd.DataFrame({"sample_id": ["S01", "S02", "S03"], "cell_count": [0, 10, 25], "volume_ml": [7.5, 7.5, 7.5]})
            spec["units"] = "cells/mL"
        else:
            if kind == "raw_counts":
                values = rng.negative_binomial(20, .3, (100, 8))
                values[:20, 4:] *= 4
                spec.update(units="reads", metadata="metadata.csv", group_column="condition", contrast=["case", "control"], independent_samples=True)
                pd.DataFrame({"sample_id": [f"S{i:02d}" for i in range(8)], "condition": ["control"] * 4 + ["case"] * 4}).to_csv(folder / "metadata.csv", index=False)
            elif kind == "beta":
                values = rng.beta(2, 4, (100, 8))
                values[:10, 0] = np.nan
                spec["units"] = "beta fraction"
            else:
                values = rng.lognormal(4, .6, (100, 8))
                values[:15, 0] = np.nan
                if kind == "log_abundance":
                    values = np.log2(values)
                spec["units"] = "log2 arbitrary abundance" if kind == "log_abundance" else "arbitrary abundance"
            table = pd.DataFrame(values, columns=[f"S{i:02d}" for i in range(8)])
            table.insert(0, "feature_id", [f"Feature-{i:03d}" for i in range(100)])
        table.to_csv(folder / "measurements.csv", index=False)
        (folder / "input.assay.json").write_text(json.dumps(spec, indent=2), encoding="utf-8")
        (folder / "README.txt").write_text("Synthetic software/tutorial data. No real patient or clinical result.\n", encoding="utf-8")
        output[assay] = str(folder)
    (root / "inventory.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory; never reuse an input or existing output directory")
    args = parser.parse_args()
    print(json.dumps(create(args.output.resolve()), indent=2))
