"""Bounded OpenSWATH transition conversion; no clinical or full-R parity claim."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from liquidbiopsy_agent.analysis.proteomics_feature_statistics import (
    ProteomicsStatisticsOptions, UnsupportedProteomicsDesign, PendingProteomicsBranch,
    convert_openswath, _validate_feature_table,
)
from liquidbiopsy_agent.analysis.proteomics_task_adapter import (
    ProteomicsStatisticsManifest, stage_proteomics_contract, proteomics_task_specs,
    run_proteomics_statistics,
)


def native_fixture():
    rows = []
    annotation = []
    for i in range(4):
        run = f"/original/acquisition/run_{i}.mzXML.gz"
        rows.append({"ProteinName": "protein_group", "FullPeptideName": "PEPTIDE(UniMod:35)",
                     "Charge": 2, "filename": run, "aggr_Fragment_Annotation": "0001_transition;0002_transition",
                     "aggr_Peak_Area": f"{100 * (i+1)};{50 * (i+1)}", "m_score": 0.01, "decoy": 0,
                     "Intensity": 99999999, "peak_group_rank": 1})
        annotation.append({"Run": run, "Condition": "A" if i < 2 else "B", "BioReplicate": f"000{i}"})
    return pd.DataFrame(rows), pd.DataFrame(annotation)


def test_native_transition_vectors_are_measured_areas_not_precursor_intensity():
    raw, annotation = native_fixture()
    before = raw.copy(deep=True)
    result = convert_openswath(raw, annotation)
    pd.testing.assert_frame_equal(raw, before)
    assert len(result.table) == 8
    assert set(result.table.FragmentIon) == {"0001_transition", "0002_transition"}
    assert result.table.ProductCharge.isna().all()
    assert set(result.table.PeptideSequence) == {"PEPTIDE(UniMod:35)"}
    assert set(result.table.BioReplicate) == {"0000", "0001", "0002", "0003"}
    assert set(result.table.OriginalRun) == set(raw.filename)
    first = result.table.loc[result.table.OriginalRun.eq(raw.filename.iloc[0])].set_index("FragmentIon")
    assert first.loc["0001_transition", "Intensity"] == 100
    assert first.loc["0002_transition", "Intensity"] == 50
    assert result.diagnostics["original_converter_equivalence"] is False
    assert result.diagnostics["m_score_cutoff"] == 0.01


@pytest.mark.parametrize("score", [0.010001, 2.0, np.nan])
def test_failed_confidence_is_missing_and_never_a_fabricated_zero(score):
    raw, annotation = native_fixture()
    raw.loc[3, "m_score"] = score
    raw.loc[3, "peak_group_rank"] = -1
    result = convert_openswath(raw, annotation)
    failed = result.table.loc[result.table.OriginalRun.eq(raw.filename.iloc[3])]
    assert len(failed) == 2 and failed.Intensity.isna().all()
    assert result.diagnostics["score_filtered_peak_groups"] == 1
    assert len(result.table) == 8 and result.table.Run.nunique() == 4


def test_decoy_removal_and_raw_low_area_withholding_are_explicit():
    raw, annotation = native_fixture()
    decoy = raw.iloc[[0]].copy()
    decoy["decoy"] = 1
    decoy["aggr_Fragment_Annotation"] = "decoy1;decoy2"
    raw = pd.concat([raw, decoy], ignore_index=True)
    raw.loc[3, "aggr_Peak_Area"] = "0;1"
    result = convert_openswath(raw, annotation)
    assert result.diagnostics["decoy_rows_removed"] == 1
    assert not result.table.FragmentIon.str.startswith("decoy").any()
    assert result.table.loc[result.table.OriginalRun.eq(raw.filename.iloc[3]), "Intensity"].isna().all()


@pytest.mark.parametrize("column,value,match", [
    ("aggr_Peak_Area", "100", "vectors must match"),
    ("aggr_Fragment_Annotation", "same;same", "unique"),
    ("aggr_Fragment_Annotation", "one;", "nonempty"),
    ("aggr_Peak_Area", "-1;100", "nonnegative"),
    ("aggr_Peak_Area", "inf;100", "finite"),
    ("m_score", -0.1, "m_score"),
    ("m_score", 1.2, "m_score"),
    ("decoy", np.nan, "decoy"),
    ("decoy", 3, "decoy"),
    ("Charge", 2.5, "precursor charge"),
])
def test_malformed_native_vectors_and_flags_are_rejected(column, value, match):
    raw, annotation = native_fixture()
    raw[column] = raw[column].astype(object)
    raw.loc[0, column] = value
    with pytest.raises(ValueError, match=match):
        convert_openswath(raw, annotation)


def test_annotation_is_exact_and_does_not_guess_run_basename_or_subjects():
    raw, annotation = native_fixture()
    annotation.loc[0, "Run"] = Path(annotation.loc[0, "Run"]).name
    with pytest.raises(ValueError, match="exact physical filename"):
        convert_openswath(raw, annotation)
    raw, annotation = native_fixture()
    with pytest.raises(ValueError, match="exact physical filename"):
        convert_openswath(raw, pd.concat([annotation, annotation.iloc[[0]]]))
    with pytest.raises(ValueError, match="explicit physical-run"):
        convert_openswath(raw, None)


def test_opaque_transition_identity_cannot_change_precursor_across_runs():
    raw, annotation = native_fixture()
    raw.loc[3, "FullPeptideName"] = "DIFFERENTPEPTIDE"
    with pytest.raises(ValueError, match="transition IDs disagree"):
        convert_openswath(raw, annotation)


def test_only_new_profile_accepts_explicit_unknown_product_charge():
    raw, annotation = native_fixture()
    converted = convert_openswath(raw, annotation).table
    valid = _validate_feature_table(converted, ProteomicsStatisticsOptions(profile="dia_openswath"))
    assert len(valid) == 8
    with pytest.raises(ValueError, match="charge"):
        _validate_feature_table(converted, ProteomicsStatisticsOptions(profile="dia_spectronaut"))
    with pytest.raises(ValueError, match="DDA precursor"):
        _validate_feature_table(converted, ProteomicsStatisticsOptions(profile="dda_maxquant"))


def test_fraction_and_embedded_design_are_not_silently_dropped():
    raw, annotation = native_fixture()
    raw["Condition"] = "different"
    with pytest.raises(UnsupportedProteomicsDesign, match="explicit annotation only"):
        convert_openswath(raw, annotation)
    raw, annotation = native_fixture()
    annotation["Fraction"] = [1, 2, 1, 2]
    with pytest.raises(PendingProteomicsBranch, match="fraction"):
        convert_openswath(raw, annotation)


def test_expansion_is_bounded_before_materializing_large_transition_table(monkeypatch):
    import liquidbiopsy_agent.analysis.proteomics_feature_statistics as numerical
    raw, annotation = native_fixture()
    monkeypatch.setattr(numerical, "MAX_BALANCED_CELLS", 7)
    with pytest.raises(ValueError, match="expansion exceeds"):
        convert_openswath(raw, annotation)


@pytest.mark.parametrize("masked_column,masked_value", [("decoy", 1), ("m_score", 2.0)])
def test_masked_openswath_rows_still_validate_all_transition_areas(masked_column, masked_value):
    raw, annotation = native_fixture()
    raw.loc[0, masked_column] = masked_value
    raw.loc[0, "aggr_Peak_Area"] = "NA;-1"
    with pytest.raises(ValueError, match="nonnegative"):
        convert_openswath(raw, annotation)


def test_complete_owned_config_run_and_history_have_v1_conversion_scope(tmp_path, monkeypatch):
    raw, annotation = native_fixture()
    source = tmp_path / "source"
    source.mkdir()
    raw.to_csv(source / "openswath.tsv", sep="\t", index=False)
    annotation.to_csv(source / "annotation.csv", index=False)
    before = {p.name: p.read_bytes() for p in source.iterdir()}
    spec = ProteomicsStatisticsManifest(specimen_type="plasma", assay_protocol="Synthetic native OpenSWATH export",
        profile="dia_openswath", input_format="openswath", files={"export": "openswath.tsv", "annotation": "annotation.csv"},
        normalization="none", contrasts={"B-A": {"A": -1., "B": 1.}}, synthetic=True)
    assert spec.max_total_bytes == 50 * 1024**2 and spec.max_input_rows == 250_000
    staged = stage_proteomics_contract(source, tmp_path / "workspace", spec)
    assert staged["analysis_started"] is False
    task = proteomics_task_specs(staged["manifest_path"], tmp_path / "workspace")[0]
    assert task["ready"]
    result = run_proteomics_statistics(**task["parameters"])
    summary = json.loads((Path(result["output_dir"]) / "summary.json").read_text())
    assert summary["execution_state"] == "complete"
    assert summary["conversion"]["profile"] == "dia_openswath"
    assert summary["conversion"]["validation_level"] == "V1"
    assert summary["conversion"]["original_converter_equivalence"] is False
    assert any("OpenSWATH transition-ID conversion is a new V1 subset" in value for value in summary["limitations"])
    assert (Path(result["output_dir"]) / ".complete.json").is_file()
    assert {p.name: p.read_bytes() for p in source.iterdir()} == before
    with pytest.raises(ValueError, match="preserve result history"):
        run_proteomics_statistics(**task["parameters"])

    from liquidbiopsy_agent.agent.assistant import scan_project_profile
    from liquidbiopsy_agent.agent.data_state import build_liquid_biopsy_data_state
    from liquidbiopsy_agent.analysis import method_dispatch
    manifest = Path(staged["manifest_path"])
    profile = scan_project_profile(tmp_path / "workspace")
    validated = []
    original_specs = method_dispatch.method_task_specs
    def observed_specs(path, owner):
        validated.append(Path(path))
        return original_specs(path, owner)
    monkeypatch.setattr(method_dispatch, "method_task_specs", observed_specs)
    state = build_liquid_biopsy_data_state(profile)
    assert validated == [manifest]
    assert state["scientific_method_contracts"][0]["execution_ready"]
    owned_export = manifest.parent / json.loads(manifest.read_text())["files"]["export"]
    with owned_export.open("ab") as stream:
        stream.write(b"\n")
    changed_state = build_liquid_biopsy_data_state(profile)
    assert validated == [manifest, manifest]
    assert changed_state["scientific_method_contracts"][0]["status"] == "invalid"
    assert not changed_state["scientific_method_contracts"][0]["execution_ready"]


def test_manifest_does_not_relabel_openswath_as_a_vendor_profile():
    with pytest.raises(ValidationError, match="own transition-ID"):
        ProteomicsStatisticsManifest(specimen_type="plasma", assay_protocol="Explicit native DIA",
            profile="dia_spectronaut", input_format="openswath", files={"export": "x.tsv", "annotation": "a.csv"},
            contrasts={"B-A": {"A": -1., "B": 1.}})
