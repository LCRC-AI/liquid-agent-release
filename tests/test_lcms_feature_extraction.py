"""D4 engineering contracts and fixed-author-API numerical conformity.

The mzML is synthetic MS1 acquisition data, not plasma validation. Set
LIQUID_ASARI_TEST_PYTHON to a trusted same-version runtime with asari==1.18.5
to enable the actual original-author API checks; no dependency is installed.
"""
from __future__ import annotations

import base64
import csv
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Event

import numpy as np
import pandas as pd
import pytest

from liquidbiopsy_agent.analysis.lcms_feature_extraction import (
    read_manifest, run_lcms_feature_extraction,
)


def mzml(path: Path, *, scale=1.0, shift=0, polarity="positive", profile=False, zero=False,
         bad_intensity=False, rt_decreases=False, scans=72, overlapping=False, missing_pair=None) -> None:
    masses = np.array([100 + 50 * i + isotope * 1.003355 for i in range(6) for isotope in range(2)], dtype="<f8")
    mz_binary = base64.b64encode(masses.tobytes()).decode()
    rows = []
    for scan in range(scans):
        areas = np.array([scale * (2 + (20000 if isotope == 0 else 8000) * np.exp(-((scan - (10 + 9 * i + shift)) / 2.5) ** 2 / 2))
                          for i in range(6) for isotope in range(2)], dtype="<f4")
        if overlapping:
            areas[:2] += np.array([12000, 5000], dtype="<f4") * np.float32(scale * np.exp(-((scan - (23 + shift)) / 2.5) ** 2 / 2))
        if missing_pair is not None:
            areas[missing_pair * 2:missing_pair * 2 + 2] = 0
        if zero:
            areas[:] = 0
        if bad_intensity and scan == 20:
            areas[0] = np.nan
        rt = scan if not rt_decreases or scan != 20 else 0
        binary = base64.b64encode(areas.tobytes()).decode()
        rows.append(f'''<spectrum index="{scan}" id="scan={scan+1}" defaultArrayLength="12">
<cvParam cvRef="MS" accession="MS:1000511" name="ms level" value="1"/>
<cvParam cvRef="MS" accession="{'MS:1000128' if profile else 'MS:1000127'}" name="{'profile' if profile else 'centroid'} spectrum" value=""/>
<cvParam cvRef="MS" accession="{'MS:1000130' if polarity == 'positive' else 'MS:1000129'}" name="{polarity} scan" value=""/>
<scanList count="1"><scan><cvParam cvRef="MS" accession="MS:1000016" name="scan start time" value="{rt / 60}" unitCvRef="UO" unitAccession="UO:0000031" unitName="minute"/></scan></scanList>
<binaryDataArrayList count="2"><binaryDataArray encodedLength="{len(mz_binary)}"><cvParam cvRef="MS" accession="MS:1000523" name="64-bit float" value=""/><cvParam cvRef="MS" accession="MS:1000576" name="no compression" value=""/><cvParam cvRef="MS" accession="MS:1000514" name="m/z array" value=""/><binary>{mz_binary}</binary></binaryDataArray>
<binaryDataArray encodedLength="{len(binary)}"><cvParam cvRef="MS" accession="MS:1000521" name="32-bit float" value=""/><cvParam cvRef="MS" accession="MS:1000576" name="no compression" value=""/><cvParam cvRef="MS" accession="MS:1000515" name="intensity array" value=""/><binary>{binary}</binary></binaryDataArray></binaryDataArrayList></spectrum>''')
    path.write_text(f'''<?xml version="1.0" encoding="UTF-8"?>
<mzML xmlns="http://psi.hupo.org/ms/mzml" version="1.1.0" id="D4-synthetic">
<cvList count="2"><cv id="MS" fullName="PSI-MS" version="4.1.0" URI="https://purl.obolibrary.org/obo/ms.obo"/><cv id="UO" fullName="Unit Ontology" version="1" URI="https://purl.obolibrary.org/obo/uo.obo"/></cvList>
<fileDescription><fileContent><cvParam cvRef="MS" accession="MS:1000579" name="MS1 spectrum" value=""/></fileContent></fileDescription>
<softwareList count="1"><software id="D4" version="1"><cvParam cvRef="MS" accession="MS:1000799" name="custom unreleased software tool" value="synthetic D4 fixture"/></software></softwareList>
<instrumentConfigurationList count="1"><instrumentConfiguration id="IC1"><componentList count="1"><source order="1"><cvParam cvRef="MS" accession="MS:1000073" name="electrospray ionization" value=""/></source></componentList></instrumentConfiguration></instrumentConfigurationList>
<dataProcessingList count="1"><dataProcessing id="DP1"><processingMethod order="0" softwareRef="D4"><cvParam cvRef="MS" accession="MS:1000544" name="Conversion to mzML" value=""/></processingMethod></dataProcessing></dataProcessingList>
<run id="D4" defaultInstrumentConfigurationRef="IC1" startTimeStamp="2026-10-03T00:00:00Z"><spectrumList count="{scans}" defaultDataProcessingRef="DP1">{''.join(rows)}</spectrumList></run></mzML>''')


def manifest(root: Path, *, full=False, **kwargs) -> Path:
    root.mkdir()
    runs = []
    configurations = [("Bio", "biological", 1.0, 0)]
    if full:
        configurations += [("QC1", "pooled_qc", 1.0, 1), ("QC2", "pooled_qc", 1.1, 2), ("Blank", "blank", 0.15, 0)]
    for order, (sample, role, scale, shift) in enumerate(configurations, 1):
        path = root / (sample + ".mzML")
        mzml(path, scale=scale, shift=shift, **kwargs)
        runs.append({"sample_id": sample, "path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                     "role": role, "polarity": "positive", "chromatography_method": "synthetic-HILIC",
                     "batch": "fixture-1", "injection_order": order,
                     "qc_pool_id": "synthetic_fixture_pool" if role == "pooled_qc" else None})
    value = {"version": 1, "assay": "plasma-metabolomics", "representation": "centroid_mzml",
             "specimen_type": "plasma", "molecular_material": "small_molecules", "assay_protocol": "synthetic centroid MS1 acquisition",
             "value_scale": "raw_detector_intensity", "units": "instrument_intensity", "synthetic": True,
             "runs": runs, "parameters": {"min_intensity_threshold": 1.0, "min_peak_height": 200.0,
               "cal_min_peak_height": 200.0, "peak_number_rt_calibration": 3, "wlen": 15,
               "reference_sample_id": "Bio", "multicores": 1}}
    path = root / "input.lcms.json"
    path.write_text(json.dumps(value))
    return path


def change(path: Path, mutate) -> None:
    value = json.loads(path.read_text())
    mutate(value)
    path.write_text(json.dumps(value))


@pytest.fixture(scope="session")
def asari_runtime():
    path = os.environ.get("LIQUID_ASARI_TEST_PYTHON")
    if path is None:
        from importlib.metadata import PackageNotFoundError, version
        try:
            if version("asari-metabolomics") == "1.18.5":
                path = sys.executable
        except PackageNotFoundError:
            pass
    if path is None:
        pytest.skip("Optional pinned asari runtime is not installed; no package acquisition is performed by tests")
    return path


def test_manifest_keeps_roles_identity_and_units(tmp_path):
    path = manifest(tmp_path / "inputs", full=True)
    spec, inputs = read_manifest(path)
    assert list(inputs) == ["Bio", "QC1", "QC2", "Blank"]
    assert [r.role for r in spec.runs] == ["biological", "pooled_qc", "pooled_qc", "blank"]
    assert spec.parameters.peak_area == "sum"
    assert spec.method_id == "lcms_feature_extraction"
    assert spec.limits.max_total_bytes == 2_000_000_000


@pytest.mark.parametrize("name", ["feature_table.tsv", "preferred_feature_table.tsv"])
def test_original_reference_first_column_permutation_preserves_exact_identity_values(tmp_path, name):
    from liquidbiopsy_agent.analysis.lcms_feature_extraction import (
        _ASARI_FEATURE_COLUMNS, _copy_asari_table_in_manifest_order,
    )
    source = tmp_path / ("native_" + name)
    target = tmp_path / name
    native = ["QC10", "Blank", "QC1"]
    declared = ["Blank", "QC1", "QC10"]
    values = {"Blank": ["0", "17"], "QC1": ["100.000000000000003", "2.000e10"],
              "QC10": ["987654321.123456789", "3.14159265358979323846"]}
    with source.open("w", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t")
        writer.writerow([*_ASARI_FEATURE_COLUMNS, *native])
        for i in range(2):
            writer.writerow([str(i), *["1.0000"] * (len(_ASARI_FEATURE_COLUMNS) - 1),
                             *[values[s][i] for s in native]])
    before = source.read_bytes()
    receipt = _copy_asari_table_in_manifest_order(source, target, declared)
    with target.open(newline="") as stream:
        rows = list(csv.reader(stream, delimiter="\t"))
    assert rows[0] == [*_ASARI_FEATURE_COLUMNS, *declared]
    assert [row[-3:] for row in rows[1:]] == [[values[s][i] for s in declared] for i in range(2)]
    assert source.read_bytes() == before
    assert receipt == {"native_sample_order": native, "declared_sample_order": declared,
                       "columns_reordered": True, "numeric_values_recomputed": False}
    # Existing correctly ordered output keeps its exact original byte spelling.
    copied = tmp_path / ("again_" + name)
    assert not _copy_asari_table_in_manifest_order(source, copied, native)["columns_reordered"]
    assert copied.read_bytes() == before


@pytest.mark.parametrize("sample_columns", [
    ["QC1"], ["QC1", "Blank", "Extra"], ["QC1", "Other"], ["QC1", "QC1"],
])
def test_asari_export_reordering_never_accepts_missing_extra_renamed_or_duplicate_samples(tmp_path, sample_columns):
    from liquidbiopsy_agent.analysis.lcms_feature_extraction import (
        _ASARI_FEATURE_COLUMNS, _copy_asari_table_in_manifest_order,
    )
    source = tmp_path / "native.tsv"
    source.write_text("\t".join([*_ASARI_FEATURE_COLUMNS, *sample_columns]) + "\n")
    before = source.read_bytes()
    target = tmp_path / "owned.tsv"
    with pytest.raises(RuntimeError, match="identities"):
        _copy_asari_table_in_manifest_order(source, target, ["Blank", "QC1"])
    assert source.read_bytes() == before and not target.exists()
    assert not list(tmp_path.glob("*.partial"))


def test_asari_permutation_rejects_malformed_row_without_publishing(tmp_path):
    from liquidbiopsy_agent.analysis.lcms_feature_extraction import (
        _ASARI_FEATURE_COLUMNS, _copy_asari_table_in_manifest_order,
    )
    source = tmp_path / "native.tsv"
    source.write_text("\t".join([*_ASARI_FEATURE_COLUMNS, "QC1", "Blank"]) + "\n0\t1\n")
    target = tmp_path / "owned.tsv"
    with pytest.raises(RuntimeError, match="row width"):
        _copy_asari_table_in_manifest_order(source, target, ["Blank", "QC1"])
    assert not target.exists() and not list(tmp_path.glob("*.partial"))


@pytest.mark.parametrize("run_count", [4, 32])
def test_long_injection_ids_do_not_collapse_or_clip_qc_plots(tmp_path, monkeypatch, run_count):
    from matplotlib.figure import Figure
    from liquidbiopsy_agent.analysis.lcms_feature_extraction import _plot_acquisition_qc

    rows = [{"sample_id": f"Sample_{i:02d}_" + "x" * 54, "display_label": f"Run {i + 1}",
             "injection_order": i + 1, "median_tic": 120000 + i * 1200,
             "detected_features_area_gt_1": 4000 + i * 10} for i in range(run_count)]
    qc = pd.DataFrame(rows)
    before = qc.copy(deep=True)
    tic = [{"sample_id": r["sample_id"], "rt_seconds": t, "tic": r["median_tic"] + t * 100}
           for r in rows for t in range(10)]
    save = Figure.savefig
    checked = []

    def inspect_layout(fig, path, **kwargs):
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        width, height = fig.canvas.get_width_height()
        assert all(ax.get_window_extent(renderer).height > 150 for ax in fig.axes)
        for ax in fig.axes:
            # tightbbox includes actually rendered ticks; get_*ticklabels also
            # returns locator ticks outside the view which are never drawn.
            box = ax.get_tightbbox(renderer)
            assert box.x0 >= -1 and box.y0 >= -1
            assert box.x1 <= width + 1 and box.y1 <= height + 1
        checked.append(Path(path).name)
        return save(fig, path, **kwargs)

    monkeypatch.setattr(Figure, "savefig", inspect_layout)
    _plot_acquisition_qc(tmp_path, qc, tic)
    assert checked == ["tic.png", "qc.png"]
    pd.testing.assert_frame_equal(qc, before)


@pytest.mark.parametrize("field", ["polarity", "chromatography_method", "batch"])
def test_mixed_acquisition_contract_rejected(tmp_path, field):
    path = manifest(tmp_path / "inputs", full=True)
    change(path, lambda v: v["runs"][1].update({field: "negative" if field == "polarity" else "different"}))
    with pytest.raises(ValueError, match=f"Mixed {field}"):
        read_manifest(path)


@pytest.mark.parametrize("field,value", [("injection_order", 1), ("sample_id", "Bio"), ("path", "Bio.mzML")])
def test_duplicate_identity_rejected(tmp_path, field, value):
    path = manifest(tmp_path / "inputs", full=True)
    change(path, lambda v: v["runs"][1].update({field: value}))
    with pytest.raises(ValueError, match="unique"):
        read_manifest(path)


@pytest.mark.parametrize("mutation", [
    lambda v: v.update({"label": "cancer"}),
    lambda v: v.update({"method_id": "arbitrary_python"}),
    lambda v: v["parameters"].update({"anno": True}),
    lambda v: v["parameters"].update({"drop_unaligned_samples": True}),
    lambda v: v["runs"][0].update({"role": "unknown"}),
    lambda v: v["runs"][0].pop("sha256"),
    lambda v: v["runs"][0].update({"path": "../Bio.mzML"}),
    lambda v: v["parameters"].update({"multicores": 64}),
    lambda v: v["parameters"].update({"reference_sample_id": "unknown"}),
    lambda v: v["parameters"].update({"mz_tolerance_ppm": float("nan")}),
    lambda v: v.update({"limits": {"max_total_bytes": 1}}),
])
def test_strict_schema_blocks_unsafe_or_ambiguous_inputs(tmp_path, mutation):
    path = manifest(tmp_path / "inputs")
    change(path, mutation)
    with pytest.raises(ValueError):
        read_manifest(path)


def test_raw_and_outside_alias_rejected(tmp_path):
    path = manifest(tmp_path / "inputs")
    raw = path.parent / "Bio.RAW"
    raw.write_bytes(b"vendor data")
    change(path, lambda v: v["runs"][0].update({"path": raw.name}))
    with pytest.raises(ValueError, match="RAW conversion"):
        read_manifest(path)
    outside = tmp_path / "outside.mzML"
    outside.write_text("outside")
    (path.parent / "alias.mzML").symlink_to(outside)
    change(path, lambda v: v["runs"][0].update({"path": "alias.mzML"}))
    with pytest.raises(ValueError, match="source folder"):
        read_manifest(path)


@pytest.mark.parametrize("kwargs,match", [({"profile": True}, "centroid"), ({"polarity": "negative"}, "polarity"),
                                         ({"rt_decreases": True}, "strictly increasing"), ({"scans": 2}, "Too few")])
def test_actual_mzml_cvs_rejected_before_worker(tmp_path, kwargs, match):
    path = manifest(tmp_path / "inputs", **kwargs)
    with pytest.raises(ValueError, match=match):
        run_lcms_feature_extraction(path, tmp_path / "result")
    assert not (tmp_path / "result").exists()
    assert not list(tmp_path.glob(".partial-*"))


@pytest.mark.parametrize("limits,match", [({"max_scans_total": 10}, "scan count"),
                                        ({"max_points_per_scan": 5}, "array length"),
                                        ({"max_ms1_points_total": 20}, "points exceed"),
                                        ({"max_spectral_points_total": 20}, "spectral points exceed")])
def test_scan_resource_bounds(tmp_path, limits, match):
    path = manifest(tmp_path / "inputs")
    change(path, lambda v: v.update({"limits": limits}))
    with pytest.raises(ValueError, match=match):
        run_lcms_feature_extraction(path, tmp_path / "result")
    assert not list(tmp_path.glob(".partial-*"))


def test_sha_and_cancel_publish_nothing(tmp_path):
    path = manifest(tmp_path / "inputs")
    change(path, lambda v: v["runs"][0].update({"sha256": "0" * 64}))
    with pytest.raises(ValueError, match="SHA256 mismatch"):
        run_lcms_feature_extraction(path, tmp_path / "result")
    event = Event(); event.set()
    with pytest.raises(RuntimeError, match="cancelled"):
        run_lcms_feature_extraction(path, tmp_path / "result", cancel_event=event)
    assert not (tmp_path / "result").exists()


def test_xml_entities_and_malformed_input_rejected(tmp_path):
    path = manifest(tmp_path / "inputs")
    for content, match in [("<!DOCTYPE mzML [<!ENTITY x 'x'>]><mzML/>", "DTD/entity"), ("not an XML", "structure")]:
        target = path.parent / "Bio.mzML"
        target.write_text(content)
        change(path, lambda v: v["runs"][0].update({"sha256": hashlib.sha256(target.read_bytes()).hexdigest()}))
        with pytest.raises(ValueError, match=match):
            run_lcms_feature_extraction(path, tmp_path / "result")


@pytest.mark.parametrize("area", ["sum", "auc", "gauss"])
def test_actual_author_api_conformity_and_qc(tmp_path, asari_runtime, area, reference="Bio"):
    path = manifest(tmp_path / "inputs", full=True)
    change(path, lambda v: v["parameters"].update({"peak_area": area, "reference_sample_id": reference}))
    events = []
    result = run_lcms_feature_extraction(path, tmp_path / "result", runtime_python=asari_runtime, progress_callback=events.append)
    out = Path(result["output_dir"])
    actual = pd.read_csv(out / "feature_table.tsv", sep="\t")
    assert len(actual) == 12
    assert result["summary"]["blank_count"] == 1
    assert result["summary"]["pooled_qc_count"] == 2
    assert result["summary"]["annotation_confidence"] == "unidentified MS1 feature"
    assert result["summary"]["validation_level"] == "V1"
    assert all(Path(p).is_file() for p in result["generated_files"])
    assert (out / ".complete.json").is_file()
    assert (out / "tic.png").stat().st_size > 5000
    assert (out / "qc.png").stat().st_size > 5000
    assert "![MS1 total ion chromatograms](tic.png)" in (out / "report.md").read_text()
    assert "not chemically confirmed" in (out / "report.md").read_text()
    assert {e["stage"] for e in events} >= {"lcms_validation", "lcms_extraction", "lcms_publish"}
    alignment = json.loads((out / "alignment.json").read_text())
    assert all(r["rt_aligned"] for r in alignment)
    assert len(pd.read_csv(out / "tic.csv")) == 4 * 72
    assert set(pd.read_csv(out / "eic.csv")["sample_id"]) == {"Bio", "QC1", "QC2", "Blank"}
    original_inputs = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in path.parent.iterdir()}
    # Fixed author process_project is the oracle, with the same input order and effective defaults.
    config = tmp_path / "oracle.json"
    spec = json.loads(path.read_text())
    config.write_text(json.dumps({"input": str(path.parent), "output": str(tmp_path / "oracle"), "manifest": spec}))
    code = '''import json,sys
from copy import deepcopy
from pathlib import Path
from asari.default_parameters import PARAMETERS
from asari.workflow import process_project
from asari.main import update_peak_detection_params
from types import SimpleNamespace
c=json.loads(Path(sys.argv[1]).read_text()); m=c['manifest']; p=deepcopy(PARAMETERS)
p.update({k:v for k,v in m['parameters'].items() if k!='reference_sample_id'})
p.update(outdir=c['output'],project_name='author_asari_reference',database_mode='ondisk',workflow='LC',anno=False,keep_intermediates=False,reuse_intermediates=None,drop_unaligned_samples=False,autoheight=False)
update_peak_detection_params(p,SimpleNamespace(min_peak_height=p['min_peak_height'],min_prominence_threshold=p.get('min_prominence_threshold'),cal_min_peak_height=p['cal_min_peak_height'],min_intensity_threshold=p['min_intensity_threshold']))
p['reference']=str(Path(c['input'])/(m['parameters']['reference_sample_id']+'.mzML'))
process_project([str(Path(c['input'])/r['path']) for r in m['runs']],p)
Path(c['output']+'.path').write_text(p['outdir'])
'''
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MPLCONFIGDIR": str(tmp_path / "mpl")}
    oracle = subprocess.run([asari_runtime, "-c", code, str(config)], text=True, capture_output=True, timeout=90, env=env)
    assert oracle.returncode == 0, oracle.stdout + oracle.stderr
    native = Path((tmp_path / "oracle.path").read_text())
    expected = pd.read_csv(native / "export" / "full_Feature_table.tsv", sep="\t")
    # Original asari can put the reference first; compare each exact named
    # column rather than treating an export-order permutation as new data.
    assert len(expected.columns) == len(actual.columns) and set(expected.columns) == set(actual.columns)
    pd.testing.assert_frame_equal(actual, expected[actual.columns], check_exact=True)
    np.testing.assert_allclose(np.sort(actual["mz"]), np.sort([100 + 50 * i + j * 1.003355 for i in range(6) for j in range(2)]), atol=0.000051, rtol=0)
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in path.parent.iterdir()} == original_inputs
    assert not list(out.rglob("*.pickle"))
    assert not (out / "input-links").exists()
    with pytest.raises(ValueError, match="already exists"):
        run_lcms_feature_extraction(path, out, runtime_python=asari_runtime)


def test_missing_controls_reported_and_identical_rerun(tmp_path, asari_runtime):
    path = manifest(tmp_path / "inputs")
    first = run_lcms_feature_extraction(path, tmp_path / "first", runtime_python=asari_runtime)
    second = run_lcms_feature_extraction(path, tmp_path / "second", runtime_python=asari_runtime)
    assert any("No blank" in s for s in first["limitations"])
    assert any("No pooled QC" in s for s in first["limitations"])
    assert (tmp_path / "first" / "feature_table.tsv").read_bytes() == (tmp_path / "second" / "feature_table.tsv").read_bytes()


def test_nonfirst_reference_uses_identity_to_restore_declared_sample_order(tmp_path, asari_runtime):
    # Same tiny fixed-author numerical oracle, with its reference deliberately
    # outside the first declared position; no real acquisition is rerun here.
    test_actual_author_api_conformity_and_qc(tmp_path, asari_runtime, "sum", reference="QC2")
    output = tmp_path / "result"
    provenance = json.loads((output / "provenance.json").read_text())
    declared = ["Bio", "QC1", "QC2", "Blank"]
    for exported in ("feature_table.tsv", "preferred_feature_table.tsv"):
        receipt = provenance["sample_column_order"][exported]
        assert receipt["native_sample_order"][0] == "QC2"
        assert receipt["declared_sample_order"] == declared and receipt["columns_reordered"]
        actual = pd.read_csv(output / exported, sep="\t")
        assert list(actual.columns[-4:]) == declared


@pytest.mark.parametrize("kwargs", [{"zero": True}, {"bad_intensity": True}])
def test_no_features_or_invalid_decoded_values_cannot_succeed(tmp_path, asari_runtime, kwargs):
    path = manifest(tmp_path / "inputs", **kwargs)
    with pytest.raises(RuntimeError, match="worker failed"):
        run_lcms_feature_extraction(path, tmp_path / "result", runtime_python=asari_runtime)
    assert not (tmp_path / "result").exists()
    assert not list(tmp_path.glob(".partial-*"))


def test_running_worker_cancel_and_input_mutation_publish_nothing(tmp_path, asari_runtime):
    path = manifest(tmp_path / "inputs")
    event = Event()
    def cancel(progress):
        if progress["stage"] == "lcms_extraction" and "processing the bounded" in progress["message"]:
            event.set()
    with pytest.raises(RuntimeError, match="cancelled"):
        run_lcms_feature_extraction(path, tmp_path / "cancel", runtime_python=asari_runtime,
                                    cancel_event=event, progress_callback=cancel)
    assert not list(tmp_path.glob(".partial-*"))
    def mutate(progress):
        if progress["stage"] == "lcms_publish":
            with (path.parent / "Bio.mzML").open("a") as stream:
                stream.write("\n")
    with pytest.raises(ValueError, match="changed during"):
        run_lcms_feature_extraction(path, tmp_path / "mutation", runtime_python=asari_runtime, progress_callback=mutate)
    assert not (tmp_path / "mutation").exists()
    assert not list(tmp_path.glob(".partial-*"))


def test_failed_alignment_is_retained_flagged_and_not_dropped(tmp_path, asari_runtime):
    path = manifest(tmp_path / "inputs", full=True)
    change(path, lambda v: v["parameters"].update({"peak_number_rt_calibration": 500}))
    result = run_lcms_feature_extraction(path, tmp_path / "result", runtime_python=asari_runtime)
    assert set(result["summary"]["alignment_failed_samples"]) == {"QC1", "QC2", "Blank"}
    assert result["summary"]["sample_count"] == 4
    table = pd.read_csv(tmp_path / "result" / "feature_table.tsv", sep="\t")
    assert list(table.columns[-4:]) == ["Bio", "QC1", "QC2", "Blank"]
    assert sum("alignment failed" in s for s in result["limitations"]) == 3


@pytest.mark.parametrize("limit,value,match", [("timeout_seconds", 1, "exceeded timeout"),
                                              ("max_mass_tracks_per_run", 1, "worker failed")])
def test_worker_resource_limit_failures_cleanup(tmp_path, asari_runtime, limit, value, match):
    path = manifest(tmp_path / "inputs")
    change(path, lambda v: v.update({"limits": {limit: value}}))
    with pytest.raises(RuntimeError, match=match):
        run_lcms_feature_extraction(path, tmp_path / "result", runtime_python=asari_runtime)
    assert not (tmp_path / "result").exists()
    assert not list(tmp_path.glob(".partial-*"))


def test_overlapping_elution_peaks_keep_distinct_rt_on_same_mass_track(tmp_path, asari_runtime):
    path = manifest(tmp_path / "inputs", overlapping=True)
    result = run_lcms_feature_extraction(path, tmp_path / "result", runtime_python=asari_runtime)
    table = pd.read_csv(tmp_path / "result" / "feature_table.tsv", sep="\t")
    peaks = table.loc[table["mz"] == 100.0].sort_values("rtime")
    assert result["summary"]["feature_count"] == 14
    assert peaks["parent_masstrack_id"].nunique() == 1
    np.testing.assert_allclose(peaks["rtime"], [10, 23], atol=1, rtol=0)
    assert (peaks["Bio"] > 0).all()


def test_absent_mass_tracks_keep_zero_area_without_imputation(tmp_path, asari_runtime):
    path = manifest(tmp_path / "inputs", full=True)
    target = path.parent / "QC2.mzML"
    mzml(target, scale=1.1, shift=2, missing_pair=3)
    change(path, lambda v: v["runs"][2].update({"sha256": hashlib.sha256(target.read_bytes()).hexdigest()}))
    run_lcms_feature_extraction(path, tmp_path / "result", runtime_python=asari_runtime)
    table = pd.read_csv(tmp_path / "result" / "feature_table.tsv", sep="\t")
    absent = table.loc[table["mz"].between(249.99, 251.01)]
    assert len(absent) == 2
    assert (absent["QC2"] == 0).all()
    assert (absent["Bio"] > 0).all()
    qc = pd.read_csv(tmp_path / "result" / "sample_qc.csv").set_index("sample_id")
    assert qc.loc["QC2", "zero_area_features"] == 2


def test_declared_negative_polarity_uses_original_negative_mode(tmp_path, asari_runtime):
    path = manifest(tmp_path / "inputs", polarity="negative")
    change(path, lambda v: v["runs"][0].update({"polarity": "negative"}))
    result = run_lcms_feature_extraction(path, tmp_path / "result", runtime_python=asari_runtime)
    assert result["summary"]["polarity"] == "negative"
    assert result["summary"]["feature_count"] == 12
    provenance = json.loads((tmp_path / "result" / "provenance.json").read_text())
    assert provenance["parameters"]["mode"] == "neg"
