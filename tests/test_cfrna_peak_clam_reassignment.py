"""Bounded mathematical/engineering tests; no clinical or real-assay oracle."""

from dataclasses import replace
import threading

import numpy as np
import pytest

from liquidbiopsy_agent.analysis.cfrna_peak_clam_reassignment import (
    ClamAlignment, ClamParameters, DensityTrack, alignment_tag, reassign_clam,
    window_em,
)


def aln(identity, read, reference, start=100, end=120, strand="+", unique=False):
    return ClamAlignment(identity, read, reference, start, end, strand, unique)


def test_contiguous_median_and_strand_start_use_original_one_based_tags():
    assert alignment_tag(aln("a", "r", "x", 0, 4)) == 2
    assert alignment_tag(aln("a", "r", "x", 0, 5)) == 3
    assert alignment_tag(aln("a", "r", "x", 10, 20, "-"), "start") == 20
    assert alignment_tag(aln("a", "r", "x", 10, 20), "start") == 11


def test_fenwick_exact_prefix_and_source_outside_visible_extent():
    track = DensityTrack(5)
    track.add(1, .25)
    track.add(3, .75)
    track.add(6, 20)  # source one-past-end candidate does not contribute
    assert [track.sum(i) for i in range(7)] == [.0, .25, .25, 1, 1, 1, 1]
    track.add(3, -.5)
    assert track.sum(5) == .5


@pytest.mark.parametrize("seed,selected", [(0, 0), (4, 2)])
def test_symmetric_expected_mass_is_not_categorical_realized_mass(seed, selected):
    result = reassign_clam([aln("a", "r", "x"), aln("b", "r", "y")],
                           {"x": 500, "y": 500}, ClamParameters(seed=seed))
    assert [a["probability"] for a in result["assignments"]] == [.5, .5]
    assert result["expected_mass_by_read"] == {"r": 1}
    assert result["realized_selected_count_by_read"] == {"r": selected}


def test_actual_unique_anchor_changes_window_probability_not_read_identity():
    records = [aln("a", "r", "x"), aln("b", "r", "y")]
    records += [aln(f"u{i}", f"u{i}", "x", unique=True) for i in range(10)]
    result = reassign_clam(records, {"x": 500, "y": 500})
    by_ref = {a["transcript_id"]: a["probability"] for a in result["assignments"]}
    assert by_ref["x"] > .999 and by_ref["y"] < .001
    assert len(result["unique_alignments"]) == 10
    assert result["components"][0]["updates"] > 1


def test_connected_reads_share_one_component_and_keep_declared_alternatives():
    records = [aln("a", "r1", "x"), aln("b", "r1", "y"),
               aln("c", "r2", "y", 110, 130), aln("d", "r2", "z")]
    result = reassign_clam(records, {"x": 500, "y": 500, "z": 500})
    assert len(result["components"]) == 1
    assert result["components"][0]["read_count"] == 2
    assert result["components"][0]["node_count"] == 3
    assert np.allclose(list(result["expected_mass_by_read"].values()), 1)
    assert {a["alignment_id"] for a in result["assignments"]} == {"a", "b", "c", "d"}


def test_source_same_read_multiple_hits_in_one_cluster_are_discarded_explicitly():
    result = reassign_clam([aln("a", "r", "x"), aln("b", "r", "x", 105, 125),
                            aln("c", "r", "y")], {"x": 500, "y": 500})
    assert {a["alignment_id"] for a in result["discarded_candidates"]} == {"a", "b"}
    assert [a["alignment_id"] for a in result["assignments"]] == ["c"]
    assert result["expected_mass_by_read"] == {"r": 1}


def test_last_base_source_node_clamp_can_leave_zero_visible_probability_mass():
    result = reassign_clam([aln("a", "r", "x", 499, 500),
                            aln("b", "r", "y", 499, 500)], {"x": 500, "y": 500})
    assert result["expected_mass_by_read"] == {"r": 0}
    assert result["realized_selected_count_by_read"] == {"r": 0}


def test_unique_tag_at_first_base_is_outside_source_one_based_bam_fetch():
    records = [aln("a", "r", "x", 0, 1), aln("b", "r", "y", 0, 1)]
    no_anchor = reassign_clam(records, {"x": 100, "y": 100})
    first_anchor = reassign_clam(records+[aln("u", "u", "x", 0, 1, unique=True)],
                                 {"x": 100, "y": 100})
    assert no_anchor["assignments"] == first_anchor["assignments"]
    second_anchor = reassign_clam(records+[aln("u", "u", "x", 1, 2, unique=True)],
                                  {"x": 100, "y": 100})
    assert second_anchor["assignments"][0]["probability"] > .99


def test_declared_unstranded_branch_can_use_reverse_unique_anchor():
    records = [aln("a", "r", "x"), aln("b", "r", "y"),
               aln("u", "u", "x", strand="-", unique=True)]
    stranded = reassign_clam(records, {"x": 500, "y": 500})
    unstranded = reassign_clam(records, {"x": 500, "y": 500}, ClamParameters(unstranded=True))
    assert stranded["assignments"][0]["probability"] == .5
    assert unstranded["assignments"][0]["probability"] > .99


def test_empty_and_unique_only_do_not_invent_multimapping_evidence():
    assert reassign_clam([], {"x": 100})["assignments"] == ()
    result = reassign_clam([aln("u", "u", "x", 10, 20, unique=True)], {"x": 100})
    assert result["assignments"] == () and len(result["unique_alignments"]) == 1
    assert result["validation_level"] == "V1"


def test_component_density_budget_is_checked_before_numpy_allocation():
    with pytest.raises(ValueError, match="density allocation"):
        reassign_clam([aln("a", "r", "x"), aln("b", "r", "y")],
                      {"x": 500, "y": 500}, ClamParameters(max_density_cells=5))


def test_ordered_stopping_statistic_retains_per_read_division():
    x, y = ("x", "+", 1, 20), ("y", "+", 1, 20)
    tracks = {x: DensityTrack(20), y: DensityTrack(20)}
    tracks[x].add(10, 3)
    tracks[y].add(10, 1)
    candidates = {"r1": {x: [.5, 10], y: [.5, 10]},
                  "r2": {x: [.5, 10], y: [.5, 10]}}
    result = window_em(tracks, candidates, ClamParameters(max_iterations=2))
    trace = result["trace"][0]
    assert trace["source_ordered_residue"] == .09375
    assert trace["global_mean_squared_change"] == .125
    assert result["updates"] == 1


@pytest.mark.parametrize("bad", [
    aln("a", "r", "x", -1, 5), aln("a", "r", "x", 0, 501),
    aln("a", "r", "x", 1.0, 5), aln("a", "r", "x", strand="unknown"),
    aln(12, "r", "x"), aln("a", 12, "x"),
    replace(aln("a", "r", "x"), is_unique=None), aln("a", "r", "unknown"),
])
def test_unknown_or_invalid_alignment_declarations_fail_closed(bad):
    with pytest.raises(ValueError):
        reassign_clam([bad], {"x": 500})


def test_duplicate_alignment_id_and_mixed_unique_roles_are_rejected():
    with pytest.raises(ValueError):
        reassign_clam([aln("a", "r", "x"), aln("a", "r", "y")], {"x": 500, "y": 500})
    with pytest.raises(ValueError, match="both unique"):
        reassign_clam([aln("a", "r", "x", unique=True), aln("b", "r", "y")], {"x": 500, "y": 500})


@pytest.mark.parametrize("changes", [
    {"epsilon": True}, {"epsilon": float("nan")}, {"max_iterations": 1},
    {"tag_method": "KDE"}, {"seed": -1}, {"max_density_cells": 8_000_001},
    {"max_density_cells": True}, {"max_wall_seconds": True}, {"unstranded": 1},
])
def test_invalid_resource_or_method_parameters_cannot_be_silently_coerced(changes):
    with pytest.raises(ValueError):
        replace(ClamParameters(), **changes)


def test_cancel_and_progress_are_real_and_no_file_is_written(tmp_path):
    event = threading.Event()
    event.set()
    with pytest.raises(InterruptedError):
        reassign_clam([], {"x": 100}, cancel_event=event)
    events = []
    reassign_clam([aln("a", "r", "x"), aln("b", "r", "y")],
                  {"x": 500, "y": 500}, progress_callback=events.append)
    assert events and events[0]["stage"] == "peak_clam_window_em"
    assert not list(tmp_path.iterdir())
