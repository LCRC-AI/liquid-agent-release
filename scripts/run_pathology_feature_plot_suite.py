#!/usr/bin/env python
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from liquidbiopsy_agent.utils.storage import dataset_root_from_path, get_visualisation_root
from liquidbiopsy_agent.visualization import run_pathology_feature_plot_suite


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Pathology feature-space visualization suite: slide-level scatter and representative-tile scatter, "
            "with optional metadata-based colouring."
        )
    )
    parser.add_argument(
        "--output_dir",
        default=None,
        type=str,
        help=(
            "Optional explicit output directory under data root for generated pathology figures/tables. "
            "If omitted, the shell/script uses LIQUID_BIOPSY_VISUALISATION_ROOT "
            "(or LIQUID_BIOPSY_VISUALIZATION_ROOT), otherwise <dataset>/visualisation/pathology."
        ),
    )
    parser.add_argument("--slide_features_dir", default=None, type=str, help="Optional slide-level pathology feature-store directory.")
    parser.add_argument("--tile_features_dir", default=None, type=str, help="Optional tile-level pathology feature-store directory.")
    parser.add_argument(
        "--labels_table",
        default=None,
        type=str,
        help="Optional metadata/labels table used for colouring points by any cohort label column.",
    )
    parser.add_argument("--labels_slide_col", default="slide_id", type=str, help="Slide id column in labels table.")
    parser.add_argument("--labels_label_col", default=None, type=str, help="Metadata label column used for colouring. If omitted, the script tries to infer a sensible column.")
    parser.add_argument(
        "--pathology_level",
        default="auto",
        choices=("auto", "slide", "tile", "both"),
        help="Scatter granularity. 'auto' prefers tile-level when tile features exist, otherwise slide-level.",
    )
    parser.add_argument(
        "--projection",
        default="auto",
        choices=("auto", "umap", "tsne", "pca"),
        help="2D projection for pathology scatter. 'auto' prefers UMAP, then t-SNE, then PCA fallback.",
    )
    parser.add_argument("--seed", default=42, type=int, help="Random seed for projection, tile sampling, and hyperplane fitting.")
    parser.add_argument("--max_tiles_total", default=4000, type=int, help="Maximum sampled representative tiles to scatter globally.")
    parser.add_argument("--max_tiles_per_slide", default=128, type=int, help="Maximum sampled representative tiles per slide.")
    return parser


def main() -> None:
    parser = _build_parser()
    args = parser.parse_args()
    dataset_hint = next(
        (
            value
            for value in (
                args.slide_features_dir,
                args.tile_features_dir,
                args.labels_table,
            )
            if value
        ),
        None,
    )
    dataset_root = dataset_root_from_path(dataset_hint) if dataset_hint else None
    output_dir = args.output_dir or str(get_visualisation_root(dataset_root=dataset_root) / "pathology")
    summary = run_pathology_feature_plot_suite(
        output_dir=output_dir,
        slide_features_dir=args.slide_features_dir,
        tile_features_dir=args.tile_features_dir,
        labels_table=args.labels_table,
        labels_slide_col=args.labels_slide_col,
        labels_label_col=args.labels_label_col,
        pathology_level=args.pathology_level,
        projection=args.projection,
        random_seed=args.seed,
        max_tiles_total=args.max_tiles_total,
        max_tiles_per_slide=args.max_tiles_per_slide,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
