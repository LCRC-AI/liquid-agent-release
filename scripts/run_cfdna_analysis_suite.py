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

from liquidbiopsy_agent.analysis import run_cfdna_analysis_suite
from liquidbiopsy_agent.utils.storage import dataset_root_from_path, get_analysis_root


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "cfDNA downstream analysis suite: feature-space distance/QC summaries, "
            "fragmentomics summaries, methylation-proxy summaries, and CNV summaries."
        )
    )
    parser.add_argument(
        "--output_dir",
        default=None,
        type=str,
        help=(
            "Optional explicit output directory under data root for generated analysis tables and summaries. "
            "If omitted, the shell/script uses LIQUID_BIOPSY_ANALYSIS_ROOT, otherwise <dataset>/analysis/cfdna."
        ),
    )
    parser.add_argument(
        "--cfdna_features_dir",
        default=None,
        type=str,
        help="cfDNA feature-store directory (one sample .pt per sample_id).",
    )
    parser.add_argument(
        "--labels_table",
        default=None,
        type=str,
        help="Optional labels table used for grouped summaries and distance comparisons.",
    )
    parser.add_argument("--labels_sample_col", default="sample_id", type=str, help="Sample id column in labels table.")
    parser.add_argument("--labels_label_col", default="her2_status", type=str, help="Label column in labels table.")
    parser.add_argument(
        "--frag_dir",
        default=None,
        type=str,
        help="Optional fragmentomics directory (expects *_length_hist.parquet and optional frag_summary.parquet).",
    )
    parser.add_argument(
        "--meth_summary_path",
        default=None,
        type=str,
        help="Optional methylation proxy summary table path (for example meth_proxy_summary.parquet).",
    )
    parser.add_argument(
        "--region_signal_table",
        default=None,
        type=str,
        help="Optional epigenomic region-signal table or directory (for example region_signal_long.csv or region_signal_matrix.csv).",
    )
    parser.add_argument(
        "--cnv_dir",
        default=None,
        type=str,
        help="Optional CNV directory (expects *_bin_counts.parquet and optional cnv_summary.parquet).",
    )
    parser.add_argument("--cnv_matrix_table", default=None, type=str, help="Optional supplied CNV signal matrix table, with either samples x features or features x samples.")
    parser.add_argument("--methylation_matrix_table", default=None, type=str, help="Optional supplied methylation signal matrix table, including GEO CPM/promoter or EPIC-like signal matrices.")
    parser.add_argument("--signal_matrix_table", default=None, type=str, help="Optional generic supplied liquid-biopsy signal matrix table.")
    parser.add_argument("--matrix_max_features", default=1000, type=int, help="Maximum variable features retained from supplied matrix tables.")
    parser.add_argument("--matrix_max_source_rows", default=50000, type=int, help="Maximum source rows read from large supplied matrix tables; set <=0 to read all rows.")
    parser.add_argument("--arm_burden_dir", default=None, type=str, help="Optional LPWGS arm-burden directory (expects *_arm_burden.csv).")
    parser.add_argument("--segments_dir", default=None, type=str, help="Optional LPWGS segments directory (expects *_segments.csv).")
    parser.add_argument("--supervised_modeling", default="auto", choices=["auto", "off"], help="Run exploratory supervised modeling when metadata labels are suitable.")
    parser.add_argument("--supervised_backend", default="auto", help="Supervised backend: auto, sklearn_logistic_regression, or pytorch_linear_probe.")
    return parser


def main() -> None:
    parser = _build_parser()
    args = parser.parse_args()

    dataset_hint = next(
        (
            value
            for value in (
                args.cfdna_features_dir,
                args.labels_table,
                args.frag_dir,
                args.meth_summary_path,
                args.region_signal_table,
                args.cnv_dir,
                args.cnv_matrix_table,
                args.methylation_matrix_table,
                args.signal_matrix_table,
                args.arm_burden_dir,
                args.segments_dir,
            )
            if value
        ),
        None,
    )
    dataset_root = dataset_root_from_path(dataset_hint) if dataset_hint else None
    output_dir = args.output_dir or str(get_analysis_root(dataset_root=dataset_root) / "cfdna")

    summary = run_cfdna_analysis_suite(
        output_dir=output_dir,
        cfdna_features_dir=args.cfdna_features_dir,
        labels_table=args.labels_table,
        labels_sample_col=args.labels_sample_col,
        labels_label_col=args.labels_label_col,
        frag_dir=args.frag_dir,
        meth_summary_path=args.meth_summary_path,
        region_signal_table=args.region_signal_table,
        cnv_dir=args.cnv_dir,
        cnv_matrix_table=args.cnv_matrix_table,
        methylation_matrix_table=args.methylation_matrix_table,
        signal_matrix_table=args.signal_matrix_table,
        matrix_max_features=args.matrix_max_features,
        matrix_max_source_rows=None if args.matrix_max_source_rows <= 0 else args.matrix_max_source_rows,
        arm_burden_dir=args.arm_burden_dir,
        segments_dir=args.segments_dir,
        supervised_modeling=args.supervised_modeling,
        supervised_backend=args.supervised_backend,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
