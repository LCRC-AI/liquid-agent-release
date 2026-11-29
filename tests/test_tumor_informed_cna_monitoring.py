from __future__ import annotations

from dataclasses import replace
import hashlib
import itertools
import json
from pathlib import Path
from threading import Event

import numpy as np
import pytest
from scipy import optimize

from liquidbiopsy_agent.analysis.tumor_informed_cna_monitoring import (
    BinTable, CNAManifest, CNAParameters, CNASegment, _Guard, chromosome_segment_weights,
    count_bam_overlaps, dunn_sidak, monitor_pair, pelt_l2, positive_wls_lasso,
    read_bin_table, read_sample_vector, reference_segments, robust_spline_correction,
    run_tumor_informed_cna_monitoring, significance_features,
)


def parameters(**updates):
    return CNAParameters(lasso_lambda=0, segmentation_penalty=.01, normalization="reviewed_log2_ratio",
                         min_segment_bins=2, breakpoint_jump=1, **updates)


def bins(n=24):
    start = np.arange(n, dtype=np.int64)*10000
    return BinTable(("1",)*n, start, start+100000, np.full(n, .5), np.full(n, .9), np.zeros(n), np.ones(n, bool))


def test_known_signal_dilution_and_reference_fraction():
    a = np.repeat([-.4, -.2, .2, .5], 6)
    result = monitor_pair(a, a*.0375, bins(), parameters(), reference_tf=.8, evolution_review="reviewed_stable")
    assert result["similarity"] == pytest.approx(.0375, abs=1e-14)
    assert result["tumor_fraction"] == pytest.approx(.03, abs=1e-14)
    assert result["status"] == "conditional_research_estimate"
    assert result["ctdna_positive"] is None and result["cancer_probability"] is None
    assert result["significance"]["status"] == "descriptive_complete"


def test_physical_dilution_log_scale_bias_is_not_hidden_as_exact_tf():
    tumor_cn = np.repeat([1., 1.5, 2.5, 3.], 6)
    reference_tf, true_query_tf = .8, .04
    ref = np.log2((2*(1-reference_tf)+tumor_cn*reference_tf)/2)
    qry = np.log2((2*(1-true_query_tf)+tumor_cn*true_query_tf)/2)
    result = monitor_pair(ref, qry, bins(), parameters(), reference_tf=reference_tf, evolution_review="reviewed_stable")
    expected = float(np.dot(ref, qry)/np.dot(ref, ref)*reference_tf)
    assert result["tumor_fraction"] == pytest.approx(expected, abs=1e-14)
    assert abs(result["tumor_fraction"]-true_query_tf) > .001
    assert any("linear-copy-signal assumptions" in line for line in result["limits"])


def test_neutral_query_is_valid_zero_not_positive():
    a = np.repeat([-.4, -.2, .2, .5], 6)
    result = monitor_pair(a, np.zeros(24), bins(), parameters(), reference_tf=.8, evolution_review="reviewed_stable")
    assert result["similarity"] == result["tumor_fraction"] == 0
    assert result["ctdna_positive"] is None
    assert result["significance"]["features"]["kendall_tau"] is None


def test_neutral_baseline_is_nonidentifiable():
    result = monitor_pair(np.zeros(24), np.ones(24)*.1, bins(), parameters(), reference_tf=.8, evolution_review="reviewed_stable")
    assert result["status"] == "no_informative_baseline_cna"
    assert result["similarity"] is None and result["tumor_fraction"] is None
    assert positive_wls_lasso(np.zeros(24), np.ones(24), np.ones(24), 0)["similarity"] is None


def test_constant_offset_baseline_is_not_informative_cna():
    result = monitor_pair(np.full(24, .4), np.full(24, .04), bins(), parameters(), reference_tf=.8, evolution_review="reviewed_stable")
    assert result["status"] == "no_informative_baseline_cna"
    assert result["similarity"] is None


@pytest.mark.parametrize("evolution", ["not_assessed", "suspected_evolution"])
def test_evolution_withholds_fraction(evolution):
    a = np.r_[np.full(12, -.2), np.full(12, .4)]
    result = monitor_pair(a, a*.2, bins(), parameters(), reference_tf=.8, evolution_review=evolution)
    assert result["similarity"] == pytest.approx(.2)
    assert result["tumor_fraction"] is None and result["status"] == "evolution_unresolved_fraction_withheld"


def test_reference_tf_absent_and_scale_incompatible():
    a = np.r_[np.full(12, -.2), np.full(12, .4)]
    assert monitor_pair(a, a*.2, bins(), parameters(), evolution_review="reviewed_stable")["tumor_fraction"] is None
    result = monitor_pair(a, a*3, bins(), parameters(), reference_tf=.8, evolution_review="reviewed_stable")
    assert result["tumor_fraction"] is None and result["status"] == "incompatible_reference_scale"


@pytest.mark.parametrize("seed", range(5))
def test_positive_lasso_matches_independent_convex_optimizer(seed):
    rng = np.random.default_rng(seed)
    a, b, w = rng.normal(size=40), rng.normal(size=40), rng.uniform(.2, 3, 40)
    lam = float(seed)*.7
    objective = lambda x: np.sum((w*(a*x-b))**2)+lam*x
    result = positive_wls_lasso(a, b, w, lam)
    numerical = optimize.minimize_scalar(objective, bounds=(0, 3), method="bounded", options={"xatol": 1e-13})
    expected = 0 if objective(0) <= numerical.fun else numerical.x
    assert result["similarity"] == pytest.approx(expected, abs=2e-8)
    assert result["objective"] == pytest.approx(objective(expected), abs=1e-11)


@pytest.mark.parametrize("weights", [[0, 1], [-1, 1], [float("nan"), 1]])
def test_invalid_weights_fail(weights):
    with pytest.raises(ValueError):
        positive_wls_lasso([1, 2], [2, 4], weights, 0)


def brute_partition(x, penalty, min_size, jump):
    n = len(x)
    best = float("inf")
    best_parts = []
    grid = list(range(jump, n, jump))
    for bits in itertools.product([False, True], repeat=len(grid)):
        endpoints = [0]+[v for v, selected in zip(grid, bits) if selected]+[n]
        if min(np.diff(endpoints)) < min_size:
            continue
        value = penalty*(len(endpoints)-2)+sum(np.sum((x[a:b]-np.mean(x[a:b]))**2) for a, b in zip(endpoints[:-1], endpoints[1:]))
        if value < best-1e-10:
            best, best_parts = value, [tuple(endpoints[1:])]
        elif abs(value-best) <= 1e-10:
            best_parts.append(tuple(endpoints[1:]))
    return best_parts


@pytest.mark.parametrize("seed,min_size,jump", [(i, m, j) for i in range(4) for m, j in [(1, 1), (2, 1), (3, 2)]])
def test_pelt_exact_global_partition_vs_exhaustive(seed, min_size, jump):
    x = np.random.default_rng(seed).normal(size=10)
    result = pelt_l2(x, .45, min_size=min_size, jump=jump)
    assert result in brute_partition(x, .45, min_size, jump)


def test_pelt_expected_changes_and_budgets():
    x = np.repeat([-.5, .2, .8], 10)
    assert pelt_l2(x, .1, min_size=3, jump=1) == (10, 20, 30)
    with pytest.raises(ValueError, match="evaluation budget"):
        pelt_l2(np.zeros(100), 1, max_evaluations=1)
    event = Event(); event.set()
    with pytest.raises(InterruptedError):
        pelt_l2(x, .1, guard=_Guard(60, event))


def test_pelt_tie_pruning_bounds_constant_plateau():
    assert pelt_l2(np.ones(20000), 1, min_size=10, jump=10, max_evaluations=10000) == (20000,)


def test_pelt_does_not_join_chromosomes_or_excluded_gaps():
    table = bins(12)
    table = replace(table, chromosome=("1",)*6+("2",)*6)
    assert [s.chromosome for s in reference_segments(table, np.ones(12), np.ones(12), parameters())] == ["1", "2"]
    table = bins(12)
    shifted = table.start.copy(); shifted[6:] += 50000
    table = replace(table, start=shifted, end=shifted+100000)
    assert len(reference_segments(table, np.ones(12), np.ones(12), parameters())) == 2


def test_spline_fits_known_bias_and_preserves_nonanchor_cna():
    n = 120
    gc = np.linspace(.25, .75, n)
    anchors = np.ones(n, bool); anchors[40:60] = False
    bias = 4+2*gc-3*gc**2
    signal = bias.copy(); signal[40:60] += .4
    p = parameters().model_copy(update={"normalization": "neutral_anchor_robust_splines"})
    corrected, diagnostics = robust_spline_correction(signal, np.column_stack([gc, np.full(n, .9), np.zeros(n)]), anchors, p)
    assert np.max(np.abs(corrected[anchors])) < 1e-6
    assert np.median(corrected[~anchors]) == pytest.approx(.4, abs=1e-6)
    assert diagnostics[0]["status"] == "converged"
    assert diagnostics[1]["status"] == "constant_anchor_covariate"


def test_spline_neutral_support_extrapolation_refused():
    anchor = np.ones(24, bool); anchor[:3] = False
    with pytest.raises(ValueError, match="outside neutral-anchor support"):
        robust_spline_correction(np.arange(24), np.column_stack([np.arange(24), np.ones(24), np.ones(24)]), anchor, parameters())


def test_spline_cancellation_and_timeout():
    event = Event(); event.set()
    with pytest.raises(InterruptedError):
        robust_spline_correction(np.arange(24), np.ones((24, 3)), np.ones(24), parameters(), guard=_Guard(60, event))
    guard = _Guard(60); guard.end = 0
    with pytest.raises(TimeoutError):
        robust_spline_correction(np.arange(24), np.ones((24, 3)), np.ones(24), parameters(), guard=guard)


# Reference outputs from scikit-posthocs posthoc_dunn(p_adjust="sidak"),
# upstream file SHA-256 0273fe0c9e92257b61c7608b493c12ee1871e962c172aed803df0a03abb12d54.
@pytest.mark.parametrize("groups,upper", [
    (([1., 2, 3], [4., 5, 6], [7., 8, 9]), [0.4480518413045346, 0.02171201378888161, 0.4480518413045346]),
    (([1., 1, 2, 2], [2., 3], [3., 3, 4]), [0.5398549795710826, 0.04293999797019428, 0.7469957048900716]),
    (([0., .2, .4], [0., .2, .4]), [1.0]),
])
def test_dunn_all_pairs_match_reference(groups, upper):
    expected = np.eye(len(groups))
    row, col = np.triu_indices(len(groups), k=1)
    expected[row, col] = expected[col, row] = upper
    actual = dunn_sidak(tuple(np.asarray(g) for g in groups))
    np.testing.assert_allclose(actual, expected, rtol=0, atol=2e-15)


def test_dunn_all_tied_is_noninformative():
    assert np.array_equal(dunn_sidak((np.ones(3), np.ones(4))), np.ones((2, 2)))


def test_explicit_chromosome_variance_weights_and_single_segment():
    segments = (CNASegment("1", (0, 1), -.5, -.05), CNASegment("1", (2, 3), .5, .05), CNASegment("2", (4, 5), .2, .02))
    expected = [1+2*2**(-.5)*.1]*2+[1+2*2**(.5)*.1]*2+[1]*2
    assert chromosome_segment_weights(segments, 6) == pytest.approx(expected)
    invalid = tuple(replace(s, reference_median=1) for s in segments[:2])
    with pytest.raises(ValueError, match="nonidentifiable"):
        chromosome_segment_weights(invalid, 4)


def test_mann_whitney_direction_and_rank_ties_are_explicit():
    a = np.repeat([-.5, -.4, .3, .4], 6)
    segments = reference_segments(bins(), a, a*.1, parameters())
    greater = significance_features(segments, a*.1, alternative="greater")
    less = significance_features(segments, a*.1, alternative="less")
    assert greater["features"]["lower_vs_cross_p"] < less["features"]["lower_vs_cross_p"]
    assert greater["features"]["lower_vs_higher_p"] == 1.0
    tied = tuple(replace(s, reference_median=0) for s in segments)
    features = significance_features(tied, a*.1)
    assert features["median_rank_tied_segments_excluded"] == 4
    assert features["features"]["cross_median_p"] is None
    assert features["svm_prediction"] is None


def fixture_manifest(tmp_path, *, counts=False):
    source = tmp_path/"source"; source.mkdir()
    table = bins()
    header = "chromosome\tstart\tend\tgc\tmappability\treplication_timing\tneutral_anchor\n"
    text = header+"".join(f"1\t{s}\t{e}\t.5\t.9\t0\t1\n" for s, e in zip(table.start, table.end))
    (source/"bins.tsv").write_text(text)
    a = np.repeat([-.4, -.2, .2, .5], 6)
    values = (np.r_[np.full(12, 100), np.full(12, 200)], np.r_[np.full(12, 100), np.full(12, 110)]) if counts else (a, a*.1)
    for name, vector in zip(("baseline", "followup"), values):
        sampletext = "chromosome\tstart\tend\t"+("count" if counts else "log2_ratio")+"\n"
        sampletext += "".join(f"1\t{s}\t{e}\t{v}\n" for s, e, v in zip(table.start, table.end, vector))
        (source/(name+".tsv")).write_text(sampletext)
    digest = lambda name: hashlib.sha256((source/name).read_bytes()).hexdigest()
    common = dict(patient_id="synthetic-patient-private", reference_build="hg38", genome_reference_sha256="a"*64,
                  bin_resource_sha256=digest("bins.tsv"), normalization_reference_sha256="b"*64, assay_protocol="synthetic-WGS",
                  batch_id="batch1", coverage=1., normalization_review_id="review1", evolution_review="reviewed_stable",
                  library_strategy="paired_end_WGS", duplicate_policy="removed_or_marked")
    baseline = dict(**common, sample_id="baseline", draw_id="draw1", aliquot_id="aliquot1", input="baseline.tsv", input_sha256=digest("baseline.tsv"),
                    representation="raw_bin_counts" if counts else "reviewed_log2_ratio", specimen="tumor_tissue", molecular_material="DNA", reference_tumor_fraction=.8, reference_tf_method="synthetic-known")
    query = dict(**common, sample_id="followup", draw_id="draw2", aliquot_id="aliquot2", input="followup.tsv", input_sha256=digest("followup.tsv"),
                 representation="raw_bin_counts" if counts else "reviewed_log2_ratio", specimen="plasma", molecular_material="cfDNA")
    payload = dict(version=1, method_id="tumor_informed_cna_monitoring", source_kind="synthetic_fixture", bin_table="bins.tsv", bin_table_sha256=digest("bins.tsv"),
                   reference_build="hg38", genome_reference_sha256="a"*64, normalization_reference_id="normal-ref", normalization_reference_sha256="b"*64,
                   baseline=baseline, queries=[query], parameters=parameters().model_dump())
    if counts:
        payload["parameters"]["normalization"] = "neutral_anchor_robust_splines"
        payload["neutral_anchor_review_id"] = "reviewed-synthetic-anchors"
    manifest = source/"manifest.json"; manifest.write_text(json.dumps(payload))
    return manifest, payload


@pytest.mark.parametrize("field,value", [("patient_id", "other-patient"), ("draw_id", "draw1"), ("aliquot_id", "aliquot1"), ("reference_build", "hg19"),
    ("genome_reference_sha256", "c"*64), ("bin_resource_sha256", "c"*64), ("normalization_reference_sha256", "c"*64),
    ("batch_id", "batch2"), ("coverage", .01), ("assay_protocol", "different-preprocessing"),
    ("molecular_material", "RNA"), ("molecular_material", "DNA"), ("library_strategy", "RNA-seq")])
def test_manifest_incompatible_identity_and_depth_rejected(tmp_path, field, value):
    _, payload = fixture_manifest(tmp_path)
    payload["queries"][0][field] = value
    with pytest.raises(ValueError):
        CNAManifest.model_validate(payload)


def test_depth_review_is_explicit_and_no_query_label(tmp_path):
    _, payload = fixture_manifest(tmp_path)
    payload["queries"][0]["coverage"] = .2
    with pytest.raises(ValueError, match="Depth change"):
        CNAManifest.model_validate(payload)
    payload["queries"][0]["depth_comparison_review_id"] = "matched-depth-controlled-review"
    CNAManifest.model_validate(payload)
    payload["queries"][0]["reference_tumor_fraction"] = .01
    payload["queries"][0]["reference_tf_method"] = "provided-answer"
    with pytest.raises(ValueError, match="output"):
        CNAManifest.model_validate(payload)


def test_runtime_new_output_privacy_and_source_unchanged(tmp_path):
    manifest, _ = fixture_manifest(tmp_path)
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in manifest.parent.iterdir()}
    output = tmp_path/"output"
    result = run_tumor_informed_cna_monitoring(manifest, output)
    assert result["results"][0]["tumor_fraction"] == pytest.approx(.08)
    combined = "".join(p.read_text() for p in output.iterdir())
    assert "synthetic-patient-private" not in combined and str(manifest.parent) not in combined
    assert "log2_ratio\t" not in combined
    assert result["results"][0]["ctdna_positive"] is None
    assert hashes == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in manifest.parent.iterdir()}
    with pytest.raises(ValueError, match="new nonsymlink"):
        run_tumor_informed_cna_monitoring(manifest, output)


def test_runtime_counts_and_mappability_filter(tmp_path):
    manifest, payload = fixture_manifest(tmp_path, counts=True)
    source = manifest.parent
    text = (source/"bins.tsv").read_text().replace("1\t0\t100000\t.5\t.9", "1\t0\t100000\t.5\t.1")
    (source/"bins.tsv").write_text(text)
    digest = hashlib.sha256(text.encode()).hexdigest()
    payload["bin_table_sha256"] = digest
    for sample in (payload["baseline"], *payload["queries"]): sample["bin_resource_sha256"] = digest
    manifest.write_text(json.dumps(payload))
    run_tumor_informed_cna_monitoring(manifest, tmp_path/"output")
    receipt = json.loads((tmp_path/"output/execution.json").read_text())
    assert receipt["excluded_mappability_bins"] == 1
    assert receipt["retained_bins"] == 23
    assert receipt["reference_qc"]["normalization"] == "independent_neutral_anchor_huber_splines"


def test_supplied_reviewed_weights_hash_and_schema(tmp_path):
    manifest, payload = fixture_manifest(tmp_path)
    payload["parameters"]["weight_mode"] = "supplied_reviewed"
    payload["supplied_weights"] = "weights.json"
    payload["supplied_weights_review_id"] = "external-weight-review"
    weight_path = manifest.parent/"weights.json"
    weight_path.write_text(json.dumps({"bin_table_sha256": payload["bin_table_sha256"], "weights": list(range(1, 25))}))
    payload["supplied_weights_sha256"] = hashlib.sha256(weight_path.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(payload))
    result = run_tumor_informed_cna_monitoring(manifest, tmp_path/"output")
    assert result["results"][0]["similarity"] == pytest.approx(.1)
    assert result["results"][0]["weight_range"] == [1., 24.]
    weight_path.write_text(json.dumps({"bin_table_sha256": "a"*64, "weights": list(range(1, 25))}))
    payload["supplied_weights_sha256"] = hashlib.sha256(weight_path.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="matched bin table"):
        run_tumor_informed_cna_monitoring(manifest, tmp_path/"output2")


def test_cancel_after_last_progress_publishes_nothing(tmp_path):
    manifest, _ = fixture_manifest(tmp_path)
    event = Event()
    with pytest.raises(InterruptedError):
        run_tumor_informed_cna_monitoring(manifest, tmp_path/"output", cancel_event=event, progress_callback=lambda _: event.set())
    assert not (tmp_path/"output").exists()


def test_source_mutation_during_execution_refuses_publication(tmp_path):
    manifest, _ = fixture_manifest(tmp_path)
    def mutate(_):
        (manifest.parent/"followup.tsv").write_text("changed-by-fixture")
    with pytest.raises(ValueError, match="Source changed"):
        run_tumor_informed_cna_monitoring(manifest, tmp_path/"output", progress_callback=mutate)
    assert not (tmp_path/"output").exists()


def test_monitoring_input_file_alias_is_rejected(tmp_path):
    manifest, payload = fixture_manifest(tmp_path)
    payload["queries"][0]["input"] = payload["baseline"]["input"]
    payload["queries"][0]["input_sha256"] = payload["baseline"]["input_sha256"]
    manifest.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="alias"):
        run_tumor_informed_cna_monitoring(manifest, tmp_path/"output")


def test_concurrent_empty_output_is_not_replaced(tmp_path, monkeypatch):
    manifest, _ = fixture_manifest(tmp_path)
    output = tmp_path/"output"
    original = Path.mkdir
    def racing_mkdir(path, *args, **kwargs):
        if path == output and not output.exists():
            original(output)
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "mkdir", racing_mkdir)
    from liquidbiopsy_agent.analysis import publication
    monkeypatch.setattr(publication, "_exclusive_rename", lambda *_: False)
    with pytest.raises(FileExistsError):
        run_tumor_informed_cna_monitoring(manifest, output)
    assert output.is_dir() and list(output.iterdir()) == []
    assert not list(tmp_path.glob(".cna-staging-*"))


def test_publication_exfat_fallback_hashes_and_completion_last(tmp_path, monkeypatch):
    manifest, _ = fixture_manifest(tmp_path)
    from liquidbiopsy_agent.analysis import publication
    monkeypatch.setattr(publication, "_exclusive_rename", lambda *_: False)
    result = run_tumor_informed_cna_monitoring(manifest, tmp_path/"output")
    receipt = json.loads((tmp_path/"output/.complete.json").read_text())
    for name in result["artifacts"]:
        assert receipt["artifact_sha256"][name] == hashlib.sha256((tmp_path/"output"/name).read_bytes()).hexdigest()
    assert not list(tmp_path.glob(".cna-staging-*"))


@pytest.mark.parametrize("mutation", ["cancel", "hash", "traversal", "symlink", "overlap", "time"])
def test_runtime_failures_publish_nothing(tmp_path, mutation):
    manifest, payload = fixture_manifest(tmp_path)
    output = tmp_path/"output"; event = Event()
    if mutation == "cancel": event.set()
    if mutation == "hash": (manifest.parent/"baseline.tsv").write_text("changed")
    if mutation == "traversal": payload["baseline"]["input"] = "../baseline.tsv"
    if mutation == "symlink":
        original = manifest.parent/"baseline.tsv"; original.rename(manifest.parent/"original.tsv"); original.symlink_to(manifest.parent/"original.tsv")
    if mutation == "overlap": output = manifest.parent/"output"
    if mutation == "time": payload["parameters"]["max_seconds"] = 1e-12
    manifest.write_text(json.dumps(payload))
    with pytest.raises((ValueError, InterruptedError, TimeoutError)):
        run_tumor_informed_cna_monitoring(manifest, output, cancel_event=event)
    assert not output.exists() and not list(tmp_path.glob(".cna-staging-*"))


def test_gene_matrix_schema_and_bin_order_rejected(tmp_path):
    path = tmp_path/"bins.tsv"; path.write_text("gene\tsample1\nsome_gene\t2\n")
    with pytest.raises(ValueError, match="gene-level"):
        read_bin_table(path, parameters())
    manifest, _ = fixture_manifest(tmp_path)
    rows = (manifest.parent/"followup.tsv").read_text().splitlines()
    (manifest.parent/"followup.tsv").write_text("\n".join([rows[0], *rows[:0:-1]])+"\n")
    with pytest.raises(ValueError, match="identity/order"):
        read_sample_vector(manifest.parent/"followup.tsv", bins(), counts=False)


def test_bam_read_overlap_mapq_duplicate_and_half_open(tmp_path):
    pysam = pytest.importorskip("pysam")
    path = tmp_path/"reads.bam"
    header = {"HD": {"VN": "1.6", "SO": "coordinate"}, "SQ": [{"SN": "1", "LN": 300000}]}
    with pysam.AlignmentFile(path, "wb", header=header) as stream:
        for i, (start, quality, duplicate) in enumerate([(0, 30, False), (100000, 30, False), (100000, 29, False), (100000, 30, True)]):
            read = pysam.AlignedSegment(); read.query_name = f"synthetic{i}"; read.query_sequence = "A"*50
            read.flag = 1 | (1024 if duplicate else 0); read.reference_id = read.next_reference_id = 0
            read.reference_start = start; read.next_reference_start = start+50; read.mapping_quality = quality; read.cigar = [(0, 50)]
            stream.write(read)
    pysam.index(str(path))
    counts, qc = count_bam_overlaps(path, bins(12), parameters())
    assert counts.tolist() == [1]+[1]*10+[0]
    assert qc["qualifying_alignments"] == 2 and qc["alignments_scanned"] == 4
    with pytest.raises(ValueError, match="alignment budget"):
        count_bam_overlaps(path, bins(12), parameters(max_alignments=1))


def test_actual_bam_to_profile_runner_index_hash_and_read_only(tmp_path):
    pysam = pytest.importorskip("pysam")
    manifest, payload = fixture_manifest(tmp_path, counts=True)
    source = manifest.parent
    header = {"HD": {"VN": "1.6", "SO": "coordinate"}, "SQ": [{"SN": "1", "LN": 400000}]}
    for sample, multiplier in ((payload["baseline"], 5), (payload["queries"][0], 2)):
        path = source/(sample["sample_id"]+".bam")
        with pysam.AlignmentFile(path, "wb", header=header) as stream:
            for position in (0, 50000, 200000, 300000):
                for copy in range(multiplier):
                    read = pysam.AlignedSegment(); read.query_name = f"synthetic{position}_{copy}"; read.query_sequence = "A"*50
                    read.flag = 1; read.reference_id = read.next_reference_id = 0; read.reference_start = position
                    read.next_reference_start = position+50; read.mapping_quality = 40; read.cigar = [(0, 50)]; stream.write(read)
        pysam.index(str(path))
        sample.update(representation="aligned_bam", input=path.name, input_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                      bam_index=path.name+".bai", bam_index_sha256=hashlib.sha256(Path(str(path)+".bai").read_bytes()).hexdigest())
    manifest.write_text(json.dumps(payload))
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
    result = run_tumor_informed_cna_monitoring(manifest, tmp_path/"output")
    receipt = json.loads((tmp_path/"output/execution.json").read_text())
    assert receipt["reference_qc"]["qualifying_alignments"] == 20
    assert result["results"][0]["query_qc"]["qualifying_alignments"] == 8
    assert receipt["input_sha256"]["baseline.index"] == payload["baseline"]["bam_index_sha256"]
    assert hashes == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
    payload["queries"][0]["bam_index_sha256"] = "c"*64
    manifest.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="SHA256"):
        run_tumor_informed_cna_monitoring(manifest, tmp_path/"output2")
