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
from liquidbiopsy_agent.visualization import run_cfdna_raw_signal_suite


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "cfDNA raw-signal visualisation suite: fragment-length distributions, genome-wide signal profiles, "
            "sample-by-bin heatmaps, region metaprofiles, variant VAF distributions, and browser-track bundle export."
        )
    )
    parser.add_argument(
        "--output_dir",
        default=None,
        type=str,
        help=(
            "Optional explicit output directory under data root. If omitted, the script uses "
            "LIQUID_BIOPSY_VISUALISATION_ROOT / LIQUID_BIOPSY_VISUALIZATION_ROOT, otherwise "
            "<dataset>/visualisation/cfdna_raw."
        ),
    )
    parser.add_argument("--labels_table", default=None, type=str, help="Optional labels table used for grouped overlays.")
    parser.add_argument("--labels_sample_col", default="sample_id", type=str, help="Sample id column in labels table.")
    parser.add_argument("--labels_label_col", default="her2_status", type=str, help="Label column in labels table.")

    parser.add_argument("--frag_dir", default=None, type=str, help="Optional fragmentomics dir (expects *_length_hist.parquet).")
    parser.add_argument("--cnv_dir", default=None, type=str, help="Optional CNV dir (expects *_bin_counts.parquet).")
    parser.add_argument(
        "--coverage_input",
        default=None,
        type=str,
        help="Optional coverage track file or directory (bedGraph / WIG / bigWig family).",
    )
    parser.add_argument(
        "--coverage_format",
        default=None,
        type=str,
        help="Coverage input format: bedgraph, bedgraph.gz, wig, wig.gz, bigwig, bw.",
    )

    parser.add_argument(
        "--region_signal_table",
        default=None,
        type=str,
        help="Optional region-aligned signal table for metaprofile plotting.",
    )
    parser.add_argument("--region_sample_col", default="sample_id", type=str, help="Sample id column in region signal table.")
    parser.add_argument("--region_position_col", default="relative_position", type=str, help="Relative position/bin column in region signal table.")
    parser.add_argument("--region_signal_col", default="signal", type=str, help="Signal value column in region signal table.")
    parser.add_argument("--region_group_col", default="region_group", type=str, help="Optional region-group/panel column in region signal table.")
    parser.add_argument("--region_id_col", default="region_id", type=str, help="Optional region identifier column used for region heatmaps.")

    parser.add_argument(
        "--variant_input",
        default=None,
        type=str,
        help="Optional variant file or directory (VCF/VCF.GZ/MAF/CSV/TSV/PARQUET).",
    )
    parser.add_argument("--variant_sample_col", default=None, type=str, help="Optional sample id column for table-like variant inputs.")
    parser.add_argument("--variant_gene_col", default=None, type=str, help="Optional gene column for table-like variant inputs.")
    parser.add_argument("--variant_vaf_col", default=None, type=str, help="Optional VAF column for table-like variant inputs.")

    parser.add_argument("--sample_time_table", default=None, type=str, help="Optional sample-time metadata table for longitudinal VAF and timeline heatmaps.")
    parser.add_argument("--time_sample_col", default="sample_id", type=str, help="Sample id column in sample-time metadata.")
    parser.add_argument("--time_value_col", default="timepoint", type=str, help="Time or ordered timepoint column in sample-time metadata.")
    parser.add_argument("--time_patient_col", default="patient_id", type=str, help="Optional patient id column in sample-time metadata.")

    parser.add_argument("--arm_annotation_table", default=None, type=str, help="Optional chromosome-arm annotation table for arm-level CNV burden plots.")
    parser.add_argument("--arm_chrom_col", default="chrom", type=str, help="Chromosome column in arm annotation table.")
    parser.add_argument("--arm_start_col", default="start", type=str, help="Start column in arm annotation table.")
    parser.add_argument("--arm_end_col", default="end", type=str, help="End column in arm annotation table.")
    parser.add_argument("--arm_label_col", default="arm", type=str, help="Arm label column in arm annotation table.")

    parser.add_argument("--end_motif_table", default=None, type=str, help="Optional fragment end-motif summary table.")
    parser.add_argument("--motif_sample_col", default="sample_id", type=str, help="Sample id column in end-motif table.")
    parser.add_argument("--motif_col", default="motif", type=str, help="Motif column in end-motif table.")
    parser.add_argument("--motif_value_col", default="count", type=str, help="Count or normalized-value column in end-motif table.")

    parser.add_argument("--loci_table", default=None, type=str, help="Optional loci table for browser-style locus snapshots.")
    parser.add_argument("--locus_id_col", default="locus_id", type=str, help="Locus id column in loci table.")
    parser.add_argument("--locus_chrom_col", default="chrom", type=str, help="Chromosome column in loci table.")
    parser.add_argument("--locus_start_col", default="start", type=str, help="Start column in loci table.")
    parser.add_argument("--locus_end_col", default="end", type=str, help="End column in loci table.")

    parser.add_argument(
        "--browser_track_input",
        action="append",
        default=None,
        help="Optional browser-track file or directory. Can be passed multiple times.",
    )
    parser.add_argument("--browser_track_genome", default="hg38", type=str, help="Genome name for UCSC track-hub template (default: hg38).")
    parser.add_argument(
        "--browser_track_url_base",
        default=None,
        type=str,
        help="Optional public HTTP(S) base URL used when writing UCSC track-hub templates.",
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
                args.loci_table,
                *(args.browser_track_input or []),
            )
            if value
        ),
        None,
    )
    dataset_root = dataset_root_from_path(dataset_hint) if dataset_hint else None
    output_dir = args.output_dir or str(get_visualisation_root(dataset_root=dataset_root) / "cfdna_raw")

    summary = run_cfdna_raw_signal_suite(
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
        loci_table=args.loci_table,
        locus_id_col=args.locus_id_col,
        locus_chrom_col=args.locus_chrom_col,
        locus_start_col=args.locus_start_col,
        locus_end_col=args.locus_end_col,
        browser_track_inputs=args.browser_track_input,
        browser_track_genome=args.browser_track_genome,
        browser_track_url_base=args.browser_track_url_base,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
