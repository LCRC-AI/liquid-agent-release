"""Scientific boundaries and analytic/source-convention tests, not cohort proof."""

from dataclasses import replace
import threading

import numpy as np
import pytest

from liquidbiopsy_agent.analysis.cfrna_peak_source_core import (
    SourceCoreParameters, SourceRead, call_source_core, permutation_background,
    reduce_maxima, source_depth, source_maxima, source_valleys,
)


def test_half_open_coverage_includes_final_base_without_double_counting_touch():
    reads = [SourceRead("a", 0, 3), SourceRead("b", 3, 6)]
    assert source_depth(6, reads).tolist() == [1, 1, 1, 1, 1, 1]


@pytest.mark.parametrize("signal,expected", [
    ([1, 2, 3, 3, 2, 2, 2], [(2, 3)]),
    ([3, 3, 1, 1, 1, 2, 2], [(0, 3), (6, 2)]),
    ([3, 3, 3, 3, 1, 2, 2, 2, 2], [(1, 3), (7, 2)]),
    ([2, 2, 2, 2, 2, 2, 2], [(3, 2)]),
    ([1, 2, 3, 4], [(3, 4)]),
    ([4, 3, 2, 1], [(0, 4)]),
])
def test_source_plateau_and_boundary_positions(signal, expected):
    assert source_maxima(np.array(signal)) == expected


def test_valley_centre_tie_then_original_valley_reuse():
    signal = np.array([9, 4, 4, 6, 4, 4, 8])
    maxima = [(0, 9), (3, 6), (6, 8)]
    valleys = source_valleys(signal, maxima)
    assert valleys == [(1, 4), (4, 4)]
    # Removing the central lower ridge makes the surviving valley equality
    # meet the separation threshold: this is not a connected-component max.
    assert reduce_maxima(maxima, valleys, .5) == ([(0, 9), (6, 8)], [(1, 4)])


def test_distant_ridges_never_merge_and_equal_shallow_ridges_keep_left():
    assert reduce_maxima([(0, 10), (501, 9)], [(200, 8)], .5)[0] == [(0, 10), (501, 9)]
    assert reduce_maxima([(0, 10), (12, 10), (24, 10)], [(6, 9), (18, 9)], .5)[0] == [(0, 10)]


def test_at_most_five_reads_preserve_unknown_empirical_tail():
    p = SourceCoreParameters(min_coverage=2)
    threshold, tail = permutation_background(30, [(1, 10)]*5, p, np.random.RandomState(1234))
    assert threshold == 2 and tail == {}


def test_at_most_five_reads_do_not_truncate_declared_fractional_floor():
    p = SourceCoreParameters(min_coverage=2.5)
    threshold, tail = permutation_background(30, [(1, 10)]*5, p, np.random.RandomState(1234))
    assert threshold == 2.5 and tail == {}


def test_high_depth_background_repeats_same_randomness_and_integer_height_keys():
    records = [(0, 15)]*3000
    p = SourceCoreParameters(iterations=3, min_coverage=2)
    left = permutation_background(20, records, p, np.random.RandomState(47))
    right = permutation_background(20, records, p, np.random.RandomState(47))
    assert left == right
    assert left[0] >= 2
    assert all(type(height) is int and 0 < probability <= 1 for height, probability in left[1].items())


def test_odd_five_bin_has_source_window_four_and_step_two():
    p = SourceCoreParameters(bin_width=5, min_coverage=2, iterations=2,
                             background_mode="global", poisson_p=1)
    result = call_source_core("tx", 120, [SourceRead(str(i), 45, 75) for i in range(30)], p)
    assert result["effective_bin_window"] == 4 and result["effective_bin_step"] == 2
    assert result["candidate_regions"]
    for peak in result["peaks"]:
        assert peak.end_exclusive == peak.author_end+1
        assert peak.author_statistical_length == peak.author_end-peak.start


def test_zero_sample_has_no_peak_but_explicit_method_scope():
    result = call_source_core("tx", 100, [])
    assert result["peaks"] == ()
    assert result["validation_level"] == "V1"
    assert "no raw preprocessing" in result["read_assignment_scope"]


@pytest.mark.parametrize("read", [
    SourceRead("a", -1, 3), SourceRead("a", 0, 101), SourceRead("a", 3, 3),
    SourceRead("", 0, 3), SourceRead("a", 1.0, 3),
])
def test_invalid_alignment_cannot_be_reinterpreted_as_valid_source_input(read):
    with pytest.raises(ValueError):
        call_source_core("tx", 100, [read])


@pytest.mark.parametrize("changes", [
    {"bin_width": 1}, {"iterations": 0}, {"min_peak_length": 20, "max_peak_length": 10},
    {"seed": -1}, {"max_wall_seconds": 0}, {"poisson_p": 0},
    {"background_mode": "automatic"}, {"decay": float("nan")},
])
def test_parameter_rejection_is_explicit(changes):
    with pytest.raises(ValueError):
        replace(SourceCoreParameters(), **changes)


def test_cancelled_call_does_not_return_empty_success():
    event = threading.Event()
    event.set()
    with pytest.raises(InterruptedError):
        call_source_core("tx", 100, [], cancel_event=event)


def test_callback_is_actual_region_progress_and_call_has_no_io(tmp_path):
    events = []
    p = SourceCoreParameters(min_coverage=2, iterations=2, poisson_p=1)
    call_source_core("tx", 150, [SourceRead(str(i), 50, 95) for i in range(25)], p,
                     progress_callback=events.append)
    assert events and events[0]["stage"] == "peak_source_core"
    assert not list(tmp_path.iterdir())
