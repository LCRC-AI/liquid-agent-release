from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Iterable

import pandas as pd

from liquidbiopsy_agent.utils.storage import resolve_data_path


VALID_BINARY_HER2 = {"HER2+", "HER2-"}
VALID_TCGA_STATUS = {"Positive", "Negative"}
BREAST_CANCER_LABEL = "Breast"


def _strip_bed_suffix(file_name: str) -> str:
    if file_name.lower().endswith(".bed.gz"):
        return file_name[:-7]
    if file_name.lower().endswith(".bed"):
        return file_name[:-4]
    return Path(file_name).stem


def _extract_study_name_from_bed_id(sample_id: str) -> str:
    return re.sub(r"(?i)^GSM\d+[_-]?", "", sample_id).strip()


def _map_binary_her2_label(value: object) -> str:
    text = str(value).strip()
    if text == "HER2+":
        return "Positive"
    if text == "HER2-":
        return "Negative"
    return ""


def _find_header_row(xlsx_path: Path, sheet_name: str, required_columns: Iterable[str], max_scan_rows: int = 50) -> int:
    raw = pd.read_excel(
        xlsx_path,
        sheet_name=sheet_name,
        header=None,
        dtype=object,
        nrows=max_scan_rows,
        engine="openpyxl",
    )
    normalized_required = {_normalize_col_name(col) for col in required_columns}
    for ridx in range(len(raw)):
        row_values = [_normalize_col_name(v) for v in raw.iloc[ridx].tolist() if pd.notna(v)]
        if normalized_required.issubset(set(row_values)):
            return ridx
    raise ValueError(
        f"Could not detect a header row in sheet '{sheet_name}' containing required columns: {sorted(required_columns)}"
    )


def _normalize_col_name(value: object) -> str:
    if value is None:
        return ""
    return re.sub(r"[^a-z0-9]+", "", str(value).strip().lower())


def extract_cfdna_her2_table(
    xlsx_path: Path,
    output_csv: Path,
    *,
    breast_bed_dir: Path,
    sheet_name: str = "Table S1",
) -> pd.DataFrame:
    header_row = _find_header_row(
        xlsx_path,
        sheet_name,
        required_columns=("study_name", "sample_id", "cancer_type", "HER2"),
    )
    df = pd.read_excel(
        xlsx_path,
        sheet_name=sheet_name,
        header=header_row,
        dtype=object,
        engine="openpyxl",
    )
    df.columns = [str(c).strip() for c in df.columns]

    required = {"study_name", "sample_id", "cancer_type", "HER2"}
    missing = required.difference(df.columns)
    if missing:
        raise ValueError(f"Required columns not found in {xlsx_path}: {sorted(missing)}")

    meta = pd.DataFrame(
        {
            "study_name": df["study_name"].fillna("").astype(str).str.strip(),
            "sample_id": df["sample_id"].fillna("").astype(str).str.strip(),
            "source_sample_id": df["sample_id"].fillna("").astype(str).str.strip(),
            "cancer_type": df["cancer_type"].fillna("").astype(str).str.strip(),
            "her2_status": df["HER2"].map(_map_binary_her2_label),
        }
    )
    meta = meta[meta["study_name"] != ""].copy()
    meta = meta[meta["cancer_type"].str.casefold() == BREAST_CANCER_LABEL.casefold()].copy()
    meta = meta[meta["her2_status"].isin(VALID_TCGA_STATUS)].copy()
    meta = meta.drop_duplicates(subset=["study_name"]).sort_values("study_name").reset_index(drop=True)

    bed_rows: list[dict[str, str]] = []
    for bed_path in sorted(breast_bed_dir.iterdir()):
        if not bed_path.is_file() or bed_path.name.startswith("._") or not bed_path.name.lower().endswith((".bed", ".bed.gz")):
            continue
        file_sample_id = _strip_bed_suffix(bed_path.name)
        bed_rows.append(
            {
                "sample_id": file_sample_id,
                "study_name": _extract_study_name_from_bed_id(file_sample_id),
            }
        )
    bed_df = pd.DataFrame(bed_rows)
    if bed_df.empty:
        raise ValueError(f"No BED/BED.GZ files found in breast BED dir: {breast_bed_dir}")

    extracted = bed_df.merge(meta[["study_name", "source_sample_id", "her2_status"]], on="study_name", how="inner")
    extracted = extracted.drop_duplicates(subset=["sample_id"]).sort_values("sample_id").reset_index(drop=True)

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    extracted.to_csv(output_csv, index=False)
    return extracted


def _extract_tcga_slide_tokens(slide_path: Path) -> tuple[str, str]:
    slide_filename = slide_path.name
    slide_id_match = re.match(r"^(TCGA-[A-Z0-9]{2}-[A-Z0-9]{4}-\d{2}[A-Z]-\d{2}-[A-Z0-9]{3})", slide_filename)
    patient_match = re.match(r"^(TCGA-[A-Z0-9]{2}-[A-Z0-9]{4})", slide_filename)
    slide_id = slide_id_match.group(1) if slide_id_match else ""
    patient_barcode = patient_match.group(1) if patient_match else ""
    return slide_id, patient_barcode


def _clean_tcga_status(series: pd.Series) -> pd.Series:
    return series.fillna("").astype(str).str.strip()


def _normalize_tcga_status_value(value: object) -> str:
    if pd.isna(value):
        return ""
    return str(value).strip()


def _resolve_tcga_her2_status(fish_status: str) -> tuple[str, str]:
    fish = _normalize_tcga_status_value(fish_status)
    if fish in VALID_TCGA_STATUS:
        return fish, "fish"
    return "", ""


def extract_tcga_slide_her2_table(
    clinical_txt_path: Path,
    slides_dir: Path,
    output_csv: Path,
) -> pd.DataFrame:
    clinical = pd.read_csv(clinical_txt_path, sep="\t", dtype=object, skiprows=[1, 2])
    clinical.columns = [str(c).strip() for c in clinical.columns]

    required_columns = {"bcr_patient_barcode", "her2_status_by_ihc", "her2_fish_status"}
    missing = required_columns.difference(clinical.columns)
    if missing:
        raise ValueError(f"Required columns missing from TCGA clinical table: {sorted(missing)}")

    clinical = clinical[list(required_columns)].copy()
    clinical["bcr_patient_barcode"] = _clean_tcga_status(clinical["bcr_patient_barcode"])
    clinical["her2_fish_status"] = _clean_tcga_status(clinical["her2_fish_status"])
    clinical["her2_status_by_ihc"] = _clean_tcga_status(clinical["her2_status_by_ihc"])
    clinical = clinical[clinical["bcr_patient_barcode"] != ""].drop_duplicates(subset=["bcr_patient_barcode"])

    slide_rows: list[dict[str, object]] = []
    for slide_path in sorted(slides_dir.glob("*.svs")):
        if slide_path.name.startswith("._"):
            continue
        slide_id, patient_barcode = _extract_tcga_slide_tokens(slide_path)
        slide_rows.append(
            {
                "slide_filename": slide_path.name,
                "slide_id": slide_id,
                "patient_barcode": patient_barcode,
            }
        )

    slides = pd.DataFrame(slide_rows)
    merged = slides.merge(
        clinical,
        left_on="patient_barcode",
        right_on="bcr_patient_barcode",
        how="left",
    )

    resolved = merged.apply(
        lambda row: _resolve_tcga_her2_status(row.get("her2_fish_status", "") or ""),
        axis=1,
        result_type="expand",
    )
    resolved.columns = ["her2_status", "her2_status_source"]
    merged = pd.concat([merged, resolved], axis=1)

    extracted = merged.loc[merged["her2_status"].isin(VALID_TCGA_STATUS)].copy()
    extracted = extracted[
        [
            "slide_filename",
            "slide_id",
            "patient_barcode",
            "her2_status",
            "her2_status_source",
            "her2_fish_status",
        ]
    ].sort_values(["slide_id", "slide_filename"]).reset_index(drop=True)

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    extracted.to_csv(output_csv, index=False)
    return extracted


def build_argparser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Extract HER2 label tables from the raw cfDNA (GSE243474) and TCGA-BRCA "
            "metadata files, then save them as CSV files under each dataset's meta directory. "
            "TCGA slide labels are derived strictly from her2_fish_status."
        )
    )
    parser.add_argument(
        "--cfdna-xlsx",
        default="GSE243474/meta/41591_2023_2605_MOESM2_ESM.xlsx",
        help="Relative or absolute path to the GSE243474 metadata Excel file.",
    )
    parser.add_argument(
        "--cfdna-output-csv",
        default="GSE243474/meta/gse243474_breast_her2_status.csv",
        help="Relative or absolute output CSV path for the breast-only cfDNA HER2 table.",
    )
    parser.add_argument(
        "--cfdna-bed-dir",
        default="GSE243474/breast",
        help="Relative or absolute path to the breast BED directory used to build filename-aligned ids.",
    )
    parser.add_argument(
        "--tcga-clinical-txt",
        default="TCGA-BRCA/meta/nationwidechildrens.org_clinical_patient_brca.txt",
        help="Relative or absolute path to the TCGA-BRCA clinical patient table.",
    )
    parser.add_argument(
        "--tcga-slides-dir",
        default="TCGA-BRCA/slides",
        help="Relative or absolute path to the TCGA-BRCA slides directory.",
    )
    parser.add_argument(
        "--tcga-output-csv",
        default="TCGA-BRCA/meta/tcga_brca_slide_her2_status.csv",
        help="Relative or absolute output CSV path for the TCGA slide HER2 table.",
    )
    return parser


def main() -> None:
    args = build_argparser().parse_args()

    cfdna_xlsx = resolve_data_path(args.cfdna_xlsx, path_kind="cfDNA metadata xlsx", must_exist=True)
    cfdna_output_csv = resolve_data_path(args.cfdna_output_csv, path_kind="cfDNA HER2 output csv", must_exist=False)
    cfdna_bed_dir = resolve_data_path(args.cfdna_bed_dir, path_kind="cfDNA breast BED dir", must_exist=True)
    tcga_clinical_txt = resolve_data_path(args.tcga_clinical_txt, path_kind="TCGA clinical txt", must_exist=True)
    tcga_slides_dir = resolve_data_path(args.tcga_slides_dir, path_kind="TCGA slides directory", must_exist=True)
    tcga_output_csv = resolve_data_path(args.tcga_output_csv, path_kind="TCGA HER2 output csv", must_exist=False)

    cfdna_df = extract_cfdna_her2_table(cfdna_xlsx, cfdna_output_csv, breast_bed_dir=cfdna_bed_dir)
    tcga_df = extract_tcga_slide_her2_table(tcga_clinical_txt, tcga_slides_dir, tcga_output_csv)

    print(f"[cfDNA] wrote {len(cfdna_df)} rows to {cfdna_output_csv}")
    if not cfdna_df.empty:
        print(cfdna_df["her2_status"].value_counts().sort_index().to_string())

    print()
    print(f"[TCGA] wrote {len(tcga_df)} rows to {tcga_output_csv}")
    if not tcga_df.empty:
        print(tcga_df["her2_status"].value_counts().sort_index().to_string())


if __name__ == "__main__":
    main()
