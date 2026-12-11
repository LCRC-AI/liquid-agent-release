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

from liquidbiopsy_agent.analysis import run_cfdna_raw_signal_analysis_suite
from liquidbiopsy_agent.utils.storage import dataset_root_from_path, get_analysis_root


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "cfDNA raw-signal numeric analysis suite: fragment-size summaries, genome-wide raw-signal summaries, "
            "region summaries, variant/VAF summaries, longitudinal summaries, arm-level burden, end-motif summaries, "
            "and browser-track inventory summaries."
        )
    )
    parser.add_argument(
        "--output_dir",
        default=None,
        type=str,
        help=(
            "Optional explicit output directory under data root for generated raw-signal analysis tables and summaries. "
            "If omitted, the shell/script uses LIQUID_BIOPSY_ANALYSIS_ROOT, otherwise <dataset>/analysis/cfdna_raw."
        ),
    )
    parser.add_argument("--labels_table", default=None, type=str, help="Optional labels table used for grouped summaries.")
    parser.add_argument("--labels_sample_col", default="sample_id", type=str, help="Sample id column in labels table.")
    parser.add_argument("--labels_label_col", default="her2_status", type=str, help="Label column in labels table.")
    parser.add_argument("--frag_dir", default=None, type=str, help="Optional fragmentomics directory (expects *_length_hist.parquet).")
    parser.add_argument("--cnv_dir", default=None, type=str, help="Optional CNV directory (expects *_bin_counts.parquet).")
    parser.add_argument("--coverage_input", default=None, type=str, help="Optional coverage input directory or file (bedGraph/WIG/bigWig).")
    parser.add_argument("--coverage_format", default=None, type=str, help="Coverage input format: bedgraph, bedgraph.gz, wig, wig.gz, bigwig, or bw.")
    parser.add_argument("--region_signal_table", default=None, type=str, help="Optional table containing region-centered raw signals.")
    parser.add_argument("--region_sample_col", default="sample_id", type=str)
    parser.add_argument("--region_position_col", default="relative_position", type=str)
    parser.add_argument("--region_signal_col", default="signal", type=str)
    parser.add_argument("--region_group_col", default="region_group", type=str)
    parser.add_argument("--region_id_col", default="region_id", type=str)
    parser.add_argument("--variant_input", default=None, type=str, help="Optional variant input path (VCF/MAF/CSV/TSV/PARQUET).")
    parser.add_argument("--variant_sample_col", default=None, type=str)
    parser.add_argument("--variant_gene_col", default=None, type=str)
    parser.add_argument("--variant_vaf_col", default=None, type=str)
    parser.add_argument("--sample_time_table", default=None, type=str, help="Optional sample-to-timepoint table for longitudinal summaries.")
    parser.add_argument("--time_sample_col", default="sample_id", type=str)
    parser.add_argument("--time_value_col", default="timepoint", type=str)
    parser.add_argument("--time_patient_col", default="patient_id", type=str)
    parser.add_argument("--arm_annotation_table", default=None, type=str, help="Optional chromosome-arm annotation table for arm-level burden summaries.")
    parser.add_argument("--arm_chrom_col", default="chrom", type=str)
    parser.add_argument("--arm_start_col", default="start", type=str)
    parser.add_argument("--arm_end_col", default="end", type=str)
    parser.add_argument("--arm_label_col", default="arm", type=str)
    parser.add_argument("--end_motif_table", default=None, type=str, help="Optional fragment end-motif count/proportion table.")
    parser.add_argument("--motif_sample_col", default="sample_id", type=str)
    parser.add_argument("--motif_col", default="motif", type=str)
    parser.add_argument("--motif_value_col", default="count", type=str)
    parser.add_argument(
        "--browser_track_input",
        action="append",
        default=None,
        help="Optional browser-track input (repeatable). Accepts directories or files with bigWig/BAM/CRAM/bigBed/VCF.gz/BCF.",
    )
    return parser


def main() -> None:
    parser = _build_parser()
    args = parser.parse_args()

    dataset_hint = next(
        (
            value
            for value in (
                args.labels_table,
                args.frag_dir,
                args.cnv_dir,
                args.coverage_input,
                args.region_signal_table,
                args.variant_input,
                args.sample_time_table,
                args.arm_annotation_table,
                args.end_motif_table,
                args.browser_track_input[0] if args.browser_track_input else None,
            )
            if value
        ),
        None,
    )
    dataset_root = dataset_root_from_path(dataset_hint) if dataset_hint else None
    output_dir = args.output_dir or str(get_analysis_root(dataset_root=dataset_root) / "cfdna_raw")

    summary = run_cfdna_raw_signal_analysis_suite(
        output_dir=output_dir,
        labels_table=args.labels_table,
        labels_sample_col=args.labels_sample_col,
        labels_label_col=args.labels_label_col,
        frag_dir=args.frag_dir,
        cnv_dir=args.cnv_dir,
        coverage_input=args.coverage_input,
        coverage_format=args.coverage_format,
        region_signal_table=args.region_signal_table,
        region_sample_col=args.region_sample_col,
        region_position_col=args.region_position_col,
        region_signal_col=args.region_signal_col,
        region_group_col=args.region_group_col,
        region_id_col=args.region_id_col,
        variant_input=args.variant_input,
        variant_sample_col=args.variant_sample_col,
        variant_gene_col=args.variant_gene_col,
        variant_vaf_col=args.variant_vaf_col,
        sample_time_table=args.sample_time_table,
        time_sample_col=args.time_sample_col,
        time_value_col=args.time_value_col,
        time_patient_col=args.time_patient_col,
        arm_annotation_table=args.arm_annotation_table,
        arm_chrom_col=args.arm_chrom_col,
        arm_start_col=args.arm_start_col,
        arm_end_col=args.arm_end_col,
        arm_label_col=args.arm_label_col,
        end_motif_table=args.end_motif_table,
        motif_sample_col=args.motif_sample_col,
        motif_col=args.motif_col,
        motif_value_col=args.motif_value_col,
        browser_track_inputs=args.browser_track_input,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
