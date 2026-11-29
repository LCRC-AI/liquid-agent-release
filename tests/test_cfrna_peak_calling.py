"""Predefined numerical/negative-input regressions, not author-cohort validation."""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
import threading

import numpy as np
import pytest

from liquidbiopsy_agent.analysis import cfrna_peak_calling as peaks


def test_interval_depth_mass_and_boundary_exclusion():
    reads = [peaks.Fragment("a", 0, 3), peaks.Fragment("b", 2, 5, .5)]
    actual = peaks.coverage_depth(6, reads)
    np.testing.assert_array_equal(actual, [1, 1, 1.5, .5, .5, 0])
    assert actual.sum() == 4.5
    assert not peaks._overlap(peaks.Fragment("c", 3, 4), 0, 3)
    assert peaks._overlap(peaks.Fragment("c", 3, 4), 0, 3, author_endpoint_compat=True)


@pytest.mark.parametrize("read", [peaks.Fragment("x", -1, 5), peaks.Fragment("x", 0, 11),
    peaks.Fragment("x", 3, 3), peaks.Fragment("x", 0, 3, -1), peaks.Fragment("x", 0, 3, float("nan"))])
def test_invalid_coordinates_or_assignments_are_rejected(read):
    with pytest.raises(ValueError):
        peaks.coverage_depth(10, [read])


def test_poisson_strict_greater_hand_reference():
    # lambda=1+20*10/100=3; P(X>4)=1-exp(-3)*sum(k=0..4,3**k/k!).
    expected = 1 - np.exp(-3) * (1 + 3 + 4.5 + 4.5 + 3.375)
    assert peaks.poisson_tail(4, 20, 10, 100) == pytest.approx(expected, abs=1e-14)
    with pytest.raises(ValueError, match="fractional"):
        peaks.poisson_tail(.5, 2, 10, 100)
    with pytest.raises(ValueError):
        peaks.poisson_tail(2, 4, 0, 100)


def test_plateau_valley_and_transcript_edge_conventions():
    assert peaks.plateau_maxima(np.array([4, 4, 0, 3, 3, 3, 0, 2])) == [0, 4, 7]
    params = peaks.PeakParameters()
    assert peaks.resolve_maxima(np.array([0, 8, 7, 6, 7, 9, 0]), [1, 5], params) == [5]
    assert peaks.resolve_maxima(np.array([0, 8, 1, 1, 1, 9, 0]), [1, 5], params) == [1, 5]
    assert peaks.gini_coefficient(np.array([0, 0, 1, 1])) == pytest.approx(.5)


def test_permutation_has_predefined_small_read_fallback_and_determinism():
    params = peaks.PeakParameters(iterations=7)
    few = [peaks.Fragment(str(i), 30, 50) for i in range(5)]
    assert peaks.permutation_background(100, few, params, np.random.RandomState(9)) == (2, {})
    many = few + [peaks.Fragment("six", 30, 50)]
    a = peaks.permutation_background(100, many, params, np.random.RandomState(9))
    b = peaks.permutation_background(100, many, params, np.random.RandomState(9))
    assert a == b
    assert all(0 < p <= 1 for p in a[1].values())
    assert list(a[1].values()) == sorted(a[1].values(), reverse=True)


@pytest.mark.parametrize("start,end", [(0, 20), (40, 60), (180, 200)])
def test_narrow_peaks_preserve_both_endpoints(start, end):
    params = peaks.PeakParameters(iterations=10, background_mode="global", min_peak_length=10)
    reads = [peaks.Fragment(str(i), start, end) for i in range(20)]
    found = peaks.call_transcript_peaks("tx", 200, reads, params)
    assert [(p.start, p.end, p.author_end_inclusive) for p in found] == [(start, end, end - 1)]
    assert found[0].count_mass == 20


def test_author_length_filter_is_separate_from_half_open_length():
    reads = [peaks.Fragment(str(i), 40, 50) for i in range(20)]
    regular = peaks.PeakParameters(iterations=5, background_mode="global", min_peak_length=10)
    compat = regular.model_copy(update={"coordinate_policy": "author_endpoint_compat"})
    assert len(peaks.call_transcript_peaks("tx", 200, reads, regular)) == 1
    assert peaks.call_transcript_peaks("tx", 200, reads, compat) == []


def test_wide_and_no_peak_filters_and_cancel():
    params = peaks.PeakParameters(iterations=3, background_mode="global", max_peak_length=50)
    assert peaks.call_transcript_peaks("tx", 300, []) == []
    assert peaks.call_transcript_peaks("tx", 300, [peaks.Fragment("x", 20, 100)], params) == []
    assert peaks.call_transcript_peaks("tx", 300, [peaks.Fragment(str(i), 20, 100) for i in range(20)], params) == []
    event = threading.Event()
    event.set()
    with pytest.raises(InterruptedError):
        peaks.call_transcript_peaks("tx", 300, [], params, cancel_event=event)


def test_consensus_counts_unique_samples_not_overlapping_same_sample_peaks():
    def peak(a, b):
        return peaks.Peak("tx", a, b, a, 10, 2, .01, .01, b - 1, 10)
    by_sample = {"a": [peak(10, 30), peak(20, 40)], "b": [peak(20, 35)], "held": [peak(80, 100)]}
    params = peaks.PeakParameters(min_sample_fraction=1, min_peak_length=10)
    regions = peaks.build_consensus(by_sample, ("a", "b"), params)
    assert [(r.start, r.end, r.minimum_sample_support) for r in regions] == [(20, 35, 2)]
    assert all(r.end < 80 for r in regions)


def test_quantification_all_overlap_vs_exclusive_mass_conservation():
    regions = [peaks.ConsensusPeak("a", "tx", 10, 20, 1, 1), peaks.ConsensusPeak("b", "tx", 20, 30, 1, 1)]
    reads = [peaks.Fragment("x", 15, 25, .5), peaks.Fragment("y", 0, 10)]
    counts, union = peaks.quantify_regions(reads, regions, "all_overlaps")
    np.testing.assert_array_equal(counts, [.5, .5])
    assert union == .5
    exclusive, union = peaks.quantify_regions(reads, regions, "exclusive_max_overlap")
    np.testing.assert_array_equal(exclusive, [.5, 0])
    assert exclusive.sum() == union


def test_plus_minus_exon_projection_without_inventing_mapping():
    peak = peaks.ConsensusPeak("p", "tx", 5, 15, 1, 1)
    assert peaks.project_peak(peak, {}) is None
    assert peaks.project_peak(peak, {"chrom": "chr1", "strand": "+", "exons": [[100, 110], [200, 210]]}) == [("chr1", 105, 110, "+"), ("chr1", 200, 205, "+")]
    assert peaks.project_peak(peak, {"chrom": "chr1", "strand": "-", "exons": [[200, 210], [100, 110]]}) == [("chr1", 200, 205, "-"), ("chr1", 105, 110, "-")]


def fixture_manifest(tmp_path: Path):
    tmp_path = tmp_path / "source"
    tmp_path.mkdir()
    (tmp_path / "reference.tsv").write_text("transcript_id\tlength_nt\ttranscript_type\ntx\t200\tmRNA\n")
    (tmp_path / "reference.fa").write_text(">tx\n" + "A" * 200 + "\n")
    samples = []
    for sample, role, start in (("train", "train", 30), ("held", "test", 100)):
        path = tmp_path / f"{sample}.tsv"
        with path.open("w", newline="") as stream:
            writer = csv.writer(stream, delimiter="\t")
            writer.writerow(["transcript_id", "read_id", "start", "end", "weight"])
            for i in range(20):
                writer.writerow(["tx", f"r{i}", start, start + 20, 1])
        samples.append({"sample_id": sample, "patient_id": sample, "role": role, "input": path.name, "input_sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    data = {"molecular_material": "cfRNA", "representation": "transcript_aligned_fragments", "library_strategy": "small RNA-seq",
            "assay_protocol": "synthetic exact intervals", "specimen_type": "synthetic", "reference_build": "synthetic-v1", "annotation_version": "fixture-v1",
            "strandness": "forward", "alignment_orientation": "transcript_forward_normalized", "molecule_unit": "single_end_read",
            "coordinates": "zero_based_half_open", "duplicate_policy": "retained", "multimap_policy": "unique_only",
            "purpose": "supervised_train_discovery", "source_kind": "synthetic_fixture", "reference_table": "reference.tsv", "fasta": "reference.fa",
            "reference_table_sha256": hashlib.sha256((tmp_path / "reference.tsv").read_bytes()).hexdigest(),
            "fasta_sha256": hashlib.sha256((tmp_path / "reference.fa").read_bytes()).hexdigest(), "samples": samples,
            "parameters": {"iterations": 5, "background_mode": "global"}}
    manifest = tmp_path / "input.method.json"
    manifest.write_text(json.dumps(data))
    return manifest, data


def test_supervised_execution_freezes_train_only_and_emits_real_artifacts(tmp_path, monkeypatch):
    manifest, _ = fixture_manifest(tmp_path)
    original, calls = peaks.call_transcript_peaks, []
    def audited(tx, length, reads, *args, **kwargs):
        calls.append(reads[0].start)
        return original(tx, length, reads, *args, **kwargs)
    monkeypatch.setattr(peaks, "call_transcript_peaks", audited)
    progress = []
    result = peaks.run_cfrna_peak_calling(manifest, tmp_path / "result", progress_callback=progress.append)
    assert calls == [30]
    out = Path(result["output_dir"])
    frozen = json.loads((out / "frozen_features.json").read_text())
    assert frozen["discovery_samples"] == ["train"]
    assert [(r["start"], r["end"]) for r in frozen["regions"]] == [(30, 50)]
    assert list(csv.reader((out / "counts.csv").open()))[1:] == [["train", "20.0"], ["held", "0.0"]]
    assert (out / "peak_qc.png").read_bytes().startswith(b"\x89PNG")
    assert (out / ".complete.json").is_file()
    assert progress[-1]["stage"] == "peak_report"
    with pytest.raises(FileExistsError):
        peaks.run_cfrna_peak_calling(manifest, out)


def test_cancel_and_changed_input_never_publish(tmp_path):
    manifest, _ = fixture_manifest(tmp_path)
    event = threading.Event()
    def cancel(update):
        if update["stage"] == "peak_freeze":
            event.set()
    with pytest.raises(InterruptedError):
        peaks.run_cfrna_peak_calling(manifest, tmp_path / "result", cancel_event=event, progress_callback=cancel)
    assert not (tmp_path / "result").exists()
    assert not list(tmp_path.glob(".*.staging-*"))
    (manifest.parent / "train.tsv").write_text("gene\tcount\nx\t3\n")
    with pytest.raises(ValueError, match="SHA256"):
        peaks.run_cfrna_peak_calling(manifest, tmp_path / "result")


def test_manifest_patient_leakage_and_unknown_assignment_rejected(tmp_path):
    _, data = fixture_manifest(tmp_path)
    data["samples"][1]["patient_id"] = "train"
    with pytest.raises(ValueError, match="patient"):
        peaks.PeakManifest.model_validate(data)
    data["samples"][1]["patient_id"] = "held"
    data["multimap_policy"] = "preassigned_weights"
    with pytest.raises(ValueError, match="provenance"):
        peaks.PeakManifest.model_validate(data)


def test_unknown_patient_identity_is_preserved_only_for_descriptive_discovery(tmp_path):
    _, data = fixture_manifest(tmp_path)
    data["samples"][0]["patient_id"] = None
    with pytest.raises(ValueError, match="actual patient identities"):
        peaks.PeakManifest.model_validate(data)
    data["purpose"] = "descriptive_all_samples"
    for sample in data["samples"]:
        sample["role"] = "descriptive"
        sample.pop("patient_id", None)
    spec = peaks.PeakManifest.model_validate(data)
    assert all(sample.patient_id is None for sample in spec.samples)


def test_peak_outputs_cannot_be_published_into_source(tmp_path):
    manifest, _ = fixture_manifest(tmp_path)
    with pytest.raises(ValueError, match="read-only input source"):
        peaks.run_cfrna_peak_calling(manifest, manifest.parent / "result")
    assert not (manifest.parent / "result").exists()


def test_reference_length_disagreement_and_path_escape(tmp_path):
    manifest, data = fixture_manifest(tmp_path)
    (manifest.parent / "reference.fa").write_text(">tx\nA\n")
    with pytest.raises(ValueError, match="agree"):
        peaks.read_reference(manifest.parent / "reference.tsv", manifest.parent / "reference.fa", peaks.PeakParameters())
    data["reference_table"] = "../secret.tsv"
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="relative"):
        peaks.run_cfrna_peak_calling(manifest, tmp_path / "out")


def test_independent_em_hand_oracle_monotone_and_assignment_conservation():
    candidates = [peaks.AlignmentCandidate(f"a{i}", "A", 20, 40) for i in range(9)]
    candidates += [peaks.AlignmentCandidate("b", "B", 20, 40)]
    for i in range(10):
        candidates += [peaks.AlignmentCandidate(f"m{i}", "A", 20, 40), peaks.AlignmentCandidate(f"m{i}", "B", 20, 40)]
    params = peaks.PeakParameters(em_tolerance=1e-9, em_max_iterations=100)
    assigned, diagnostic = peaks.em_reassign(candidates, {"A": 100, "B": 100}, params)
    expected = (9 + .001) / (10 + 2 * .001)
    assert diagnostic["converged"]
    assert diagnostic["assignment_mass"] == pytest.approx(20)
    assert all(b >= a - 1e-10 for a, b in zip(diagnostic["objective"], diagnostic["objective"][1:]))
    assert next(r.weight for r in assigned["A"] if r.read_id == "m0") == pytest.approx(expected, abs=1e-8)
    for i in range(10):
        assert sum(r.weight for group in assigned.values() for r in group if r.read_id == f"m{i}") == pytest.approx(1)


def test_em_unidentifiable_repeat_stays_uncertain_and_does_not_drop_read():
    candidates = [peaks.AlignmentCandidate("r", "repeatA", 0, 20), peaks.AlignmentCandidate("r", "repeatB", 0, 20)]
    assigned, diagnostic = peaks.em_reassign(candidates, {"repeatA": 100, "repeatB": 100})
    assert assigned["repeatA"][0].weight == assigned["repeatB"][0].weight == .5
    assert diagnostic["assignment_mass"] == 1
    with pytest.raises(ValueError, match="duplicate"):
        peaks.em_reassign(candidates + candidates[:1], {"repeatA": 100, "repeatB": 100})


def test_em_cancel_and_iteration_failure_are_explicit():
    event = threading.Event()
    event.set()
    candidates = [peaks.AlignmentCandidate("r", "A", 0, 20)]
    with pytest.raises(InterruptedError):
        peaks.em_reassign(candidates, {"A": 100}, cancel_event=event)
    candidates += [peaks.AlignmentCandidate("m", "A", 0, 20), peaks.AlignmentCandidate("m", "B", 0, 20)]
    _, diagnostics = peaks.em_reassign(candidates, {"A": 100, "B": 100}, peaks.PeakParameters(em_max_iterations=1, em_tolerance=1e-12))
    assert diagnostics["converged"] is False


def test_em_runner_preserves_external_input_hash_and_owned_assignment(tmp_path):
    manifest, data = fixture_manifest(tmp_path)
    data["multimap_policy"] = "independent_local_bin_em"
    manifest.write_text(json.dumps(data))
    source_hash = hashlib.sha256((manifest.parent / "train.tsv").read_bytes()).hexdigest()
    result = peaks.run_cfrna_peak_calling(manifest, tmp_path / "result")
    summary = json.loads((tmp_path / "result/summary.json").read_text())
    assert summary["em"]["train"]["converged"]
    assert summary["em"]["train"]["assignment_mass"] == 20
    assert hashlib.sha256((manifest.parent / "train.tsv").read_bytes()).hexdigest() == source_hash
    assert len(list((tmp_path / "result").glob("assignments-*.tsv"))) == 2


def test_bam_sorted_index_reference_and_transcript_orientation(tmp_path):
    pysam = pytest.importorskip("pysam")
    _, data = fixture_manifest(tmp_path)
    path = tmp_path / "sample.bam"
    with pysam.AlignmentFile(str(path), "wb", header={"HD": {"SO": "coordinate"}, "SQ": [{"SN": "tx", "LN": 200}]}) as file:
        read = pysam.AlignedSegment()
        read.query_name = "r"
        read.query_sequence = "A" * 20
        read.flag, read.reference_id, read.reference_start, read.mapping_quality = 0, 0, 30, 60
        read.cigartuples = [(0, 20)]
        read.set_tag("NH", 1)
        file.write(read)
    pysam.index(str(path))
    data["representation"] = "transcript_aligned_bam"
    data["samples"] = [data["samples"][0]]
    data["samples"][0].update({"input": path.name, "input_sha256": peaks.sha256_file(path)})
    with pytest.raises(ValueError, match="index"):
        peaks.PeakManifest.model_validate(data)
    data["samples"][0].update({"input_index": "sample.bam.bai", "input_index_sha256": peaks.sha256_file(tmp_path / "sample.bam.bai")})
    spec = peaks.PeakManifest.model_validate(data)
    actual = list(peaks._fragment_groups(path, spec, {"tx": {"length_nt": 200}}, index_path=tmp_path / "sample.bam.bai"))
    assert actual == [("tx", [peaks.Fragment("r", 30, 50)])]
    with pytest.raises(ValueError, match="reference"):
        list(peaks._fragment_groups(path, spec, {"tx": {"length_nt": 201}}, index_path=tmp_path / "sample.bam.bai"))


def test_reserved_resource_identity_and_fractional_poisson_gate(tmp_path):
    _, data = fixture_manifest(tmp_path)
    data["samples"][0]["sample_id"] = "fasta"
    with pytest.raises(ValueError, match="reserved"):
        peaks.PeakManifest.model_validate(data)
    params = peaks.PeakParameters(iterations=2, background_mode="global", poisson_p=.05)
    reads = [peaks.Fragment(str(i), 20, 40, .5) for i in range(30)]
    with pytest.raises(ValueError, match="(?i)fractional"):
        peaks.call_transcript_peaks("tx", 200, reads, params)
