"""Independent mathematical cfPeak source-convention statistical kernel.

This module does not contain vendored CLIPper/CLAM code.  The explicitly named
profile follows the numerical conventions of lulab/cfPeak 2525d38, including
its unusual endpoints, RNG ordering and unexpanded local-background cache.
It is a core-only experimental implementation, not the complete upstream
pipeline or a licensed distribution of its CNN.  Original source comparisons
belong to the separately authorized private research oracle.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import math
import time
from typing import Any, Callable, Sequence

import numpy as np
from scipy.stats import poisson

ALGORITHM_PROFILE = "cfpeak_source_core_2525d38_v2"
UPSTREAM_COMMIT = "2525d38e47ef60dfd8b9ccdb27486cc00e2b17af"
IMPLEMENTATION_KIND = "independent_reimplementation"


@dataclass(frozen=True)
class SourceRead:
    read_id: str
    start: int
    end: int


@dataclass(frozen=True)
class SourceCoreParameters:
    bin_width: int = 10
    min_coverage: float = 5
    min_peak_length: int = 10
    max_peak_length: int = 500
    decay: float = .5
    permutation_p: float = .05
    poisson_p: float = .05
    iterations: int = 100
    seed: int = 1234
    background_mode: str = "local"
    boundary_mode: str = "background"
    recursive_elimination: bool = True
    max_transcript_length: int = 2_000_000
    max_reads: int = 200_000
    max_wall_seconds: float = 120

    def __post_init__(self) -> None:
        ints = (self.bin_width, self.min_peak_length, self.max_peak_length,
                self.iterations, self.seed, self.max_transcript_length, self.max_reads)
        if any(type(v) is not int for v in ints):
            raise ValueError("Integer core parameters must be actual integers.")
        if not 2 <= self.bin_width <= 1000 or not 1 <= self.iterations <= 1000:
            raise ValueError("Bin width or permutation iteration budget is unsupported.")
        if not 1 <= self.min_peak_length <= self.max_peak_length <= 100_000:
            raise ValueError("Peak length limits are invalid.")
        if not 0 <= self.seed <= 2**32 - 1 or type(self.recursive_elimination) is not bool:
            raise ValueError("Seed or recursion declaration is invalid.")
        for value in (self.min_coverage, self.decay, self.permutation_p, self.poisson_p,
                      self.max_wall_seconds):
            if isinstance(value, bool) or not math.isfinite(value):
                raise ValueError("Core numerical parameters must be finite.")
        if not self.min_coverage > 0 or not 0 < self.decay <= 1:
            raise ValueError("Coverage/decay parameters are invalid.")
        if not 0 < self.permutation_p < 1 or not 0 < self.poisson_p <= 1:
            raise ValueError("Tail probability limits are invalid.")
        if self.background_mode not in {"local", "global"} or self.boundary_mode not in {"background", "localmaxdecay"}:
            raise ValueError("Unsupported source background or boundary mode.")
        if not 3 <= self.max_transcript_length <= 2_000_000 or not 1 <= self.max_reads <= 200_000:
            raise ValueError("Core allocation bounds are invalid.")
        if not 0 < self.max_wall_seconds <= 3600:
            raise ValueError("Core wall-clock budget is invalid.")


@dataclass(frozen=True)
class SourcePeak:
    transcript_id: str
    start: int
    author_end: int
    summit: int
    height: int
    background: float
    permutation_tail: float | None
    poisson_tail: float

    @property
    def end_exclusive(self) -> int:
        """Coverage-inclusive final base converted to a half-open interval."""
        return self.author_end + 1

    @property
    def author_statistical_length(self) -> int:
        return self.author_end - self.start


class _Budget:
    def __init__(self, seconds: float, event: Any = None):
        self.deadline = time.monotonic() + seconds
        self.event = event

    def check(self) -> None:
        if self.event is not None and self.event.is_set():
            raise InterruptedError("cfRNA source-core analysis cancelled.")
        if time.monotonic() > self.deadline:
            raise TimeoutError("cfRNA source-core wall-clock budget exceeded.")


def _validate_reads(length: int, reads: Sequence[SourceRead], parameters: SourceCoreParameters) -> None:
    if type(length) is not int or not 3 <= length <= parameters.max_transcript_length:
        raise ValueError("Transcript length is outside the declared core scope.")
    if len(reads) > parameters.max_reads:
        raise ValueError("Transcript read budget exceeded.")
    for r in reads:
        if not isinstance(r, SourceRead) or not isinstance(r.read_id, str) or not r.read_id:
            raise ValueError("Reads require explicit local identity and typed coordinates.")
        if type(r.start) is not int or type(r.end) is not int or not 0 <= r.start < r.end <= length:
            raise ValueError("Reads must fit the declared half-open transcript.")


def _depth(length: int, starts: Sequence[int], lengths: Sequence[int], *, budget: _Budget | None = None) -> np.ndarray:
    delta = np.zeros(length + 1, dtype=np.float64)
    for i, (start, size) in enumerate(zip(starts, lengths, strict=True)):
        if budget is not None and i % 256 == 0:
            budget.check()
        left, right = max(0, start), min(length, start + size)
        if right > left:
            delta[left] += 1
            delta[right] -= 1
    return np.cumsum(delta[:-1])


def source_depth(length: int, reads: Sequence[SourceRead]) -> np.ndarray:
    """Unit assignment coverage, preserving supplied record order."""
    return _depth(length, [r.start for r in reads], [r.end-r.start for r in reads])


def _background_depth(length: int, records: Sequence[tuple[int, int]], rng: np.random.RandomState,
                      *, shuffled: bool, budget: _Budget) -> np.ndarray:
    total_length = sum(size for _, size in records)
    if total_length <= 0:
        return np.zeros(length)
    ratio = 1000 * length / total_length
    selected = records
    if ratio < 1:
        selected = []
        for i, item in enumerate(records):
            if i % 256 == 0:
                budget.check()
            if rng.random_sample() <= ratio:
                selected.append(item)
    starts: list[int] = []
    sizes: list[int] = []
    for i, (start, size) in enumerate(selected):
        if i % 256 == 0:
            budget.check()
        starts.append(int(rng.randint(-size, max(1, length))) if shuffled else start)
        sizes.append(size)
    result = _depth(length, starts, sizes, budget=budget)
    return np.trunc(result / ratio) if ratio < 1 else result


def permutation_background(length: int, records: Sequence[tuple[int, int]], parameters: SourceCoreParameters,
                           rng: np.random.RandomState, *, cancel_event: Any = None,
                           budget: _Budget | None = None) -> tuple[float, dict[int, float]]:
    """Source empirical coverage tail; not BH FDR or a patient probability."""
    budget = budget or _Budget(parameters.max_wall_seconds, cancel_event)
    budget.check()
    if len(records) <= 5:
        return parameters.min_coverage, {}
    histogram: Counter[int] = Counter()
    for shuffled in [False] + [True] * parameters.iterations:
        budget.check()
        signal = _background_depth(length, records, rng, shuffled=shuffled, budget=budget)
        # Dict insertion order is explicit because upstream tie handling uses it.
        for value in signal:
            if value != 0:
                histogram[int(value)] += 1
    total = sum(histogram.values())
    if total == 0:
        raise ValueError("Background contains no positive coverage.")
    tail = {h: sum(n for k, n in histogram.items() if k >= h) / total for h in histogram if h >= 1}
    nonsignificant = {h: p for h, p in tail.items() if p > parameters.permutation_p}
    height = min(nonsignificant, key=nonsignificant.get) if nonsignificant else int(np.percentile(list(histogram), 95))
    return int(max(height, parameters.min_coverage)), tail


def source_maxima(signal: np.ndarray) -> list[tuple[int, int]]:
    """Run-length extrema; terminal flat runs use the audited right-shift tie."""
    if signal.ndim != 1 or len(signal) < 3 or not np.isfinite(signal).all() or np.any(signal < 0):
        raise ValueError("Maxima require a finite nonnegative one-dimensional signal of length>=3.")
    changes = np.flatnonzero(np.diff(signal) != 0) + 1
    starts = np.r_[0, changes]
    ends = np.r_[changes, len(signal)]
    peaks = []
    for j, (start, end) in enumerate(zip(starts, ends, strict=True)):
        value = signal[start]
        rises = j == 0 or value > signal[starts[j-1]]
        falls = j == len(starts)-1 or value > signal[starts[j+1]]
        if rises and falls:
            pos = int((start + (end if end == len(signal) else end-1)) // 2)
            peaks.append((pos, int(value)))
    return peaks


def source_valleys(signal: np.ndarray, maxima: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    valleys = []
    for (left, _), (right, _) in zip(maxima[:-1], maxima[1:], strict=True):
        values = signal[left:right+1]
        locations = np.flatnonzero(values == np.min(values))
        centre = (len(values)-1)/2
        offset = int(locations[np.argmin(np.abs(locations-centre))])
        valleys.append((left+offset, int(values[offset])))
    return valleys


def reduce_maxima(maxima: Sequence[tuple[int, int]], valleys: Sequence[tuple[int, int]], decay: float,
                  *, recursive: bool = True) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    current, initial = list(maxima), list(valleys)
    current_valleys = initial
    if not recursive:
        return current, current_valleys
    while len(current) > 1:
        remove = set()
        for i, ((pa, ha), (pb, hb)) in enumerate(zip(current[:-1], current[1:], strict=True)):
            valley = current_valleys[i][1]
            separate = valley <= min(ha, hb)*decay or pb-pa > 500
            if not separate:
                remove.add(i if ha < hb else i+1)
        kept = [m for i, m in enumerate(current) if i not in remove]
        if len(kept) == len(current):
            break
        current = kept
        current_valleys = []
        for (left, _), (right, _) in zip(current[:-1], current[1:], strict=True):
            choices = [(p, h) for p, h in initial if left < p < right]
            if not choices:
                raise ValueError("Source maxima reduction has no intermediate valley.")
            current_valleys.append(min(choices, key=lambda item: item[1]))
    return current, current_valleys


def _overlapping_records(reads: Sequence[SourceRead], start: int, end: int) -> list[tuple[int, int]]:
    # Author's statistical overlap includes records touching either endpoint.
    return [(r.start-start, r.end-r.start) for r in reads if r.end >= start and r.start <= end]


def _gini(values: np.ndarray) -> float:
    if len(values) == 0 or np.mean(values) == 0:
        return 0.0
    ordered = np.sort(values)
    return float(np.dot(2*np.arange(1, len(values)+1)-len(values)-1, ordered) / (len(values)**2*np.mean(values)))


def call_source_core(transcript_id: str, length: int, reads: Sequence[SourceRead],
                     parameters: SourceCoreParameters | None = None, *, cancel_event: Any = None,
                     progress_callback: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    """Call a declared core-only source-convention subset; no I/O or fitting labels."""
    p = parameters or SourceCoreParameters()
    budget = _Budget(p.max_wall_seconds, cancel_event)
    budget.check()
    _validate_reads(length, reads, p)
    if not isinstance(transcript_id, str) or not transcript_id:
        raise ValueError("Transcript identity must be supplied.")
    rng = np.random.RandomState(p.seed)
    signal = source_depth(length, reads)
    threshold, tail = permutation_background(length, _overlapping_records(reads, 0, length), p, rng, budget=budget)
    half_bin = p.bin_width//2
    candidates = [(i*half_bin, min((i+2)*half_bin, length)) for i in range(max(1, length//half_bin))
                  if np.mean(signal[i*half_bin:min((i+2)*half_bin, length)]) > p.min_coverage]
    regions: list[tuple[int, int]] = []
    for left, right in candidates:
        if regions and left <= regions[-1][1]:
            regions[-1] = (regions[-1][0], max(right, regions[-1][1]))
        else:
            regions.append((left, right))
    last_block = (0, 0)
    last_fold: int | None = None
    results: list[SourcePeak] = []
    trace: list[dict[str, Any]] = []
    for region_left, region_right in regions:
        budget.check()
        maxima = [(pos, height) for pos, height in source_maxima(signal[region_left:region_right]) if height > p.min_coverage]
        valleys = source_valleys(signal[region_left:region_right], maxima)
        maxima, valleys = reduce_maxima(maxima, valleys, p.decay, recursive=p.recursive_elimination)
        maxima = [(pos+region_left, value) for pos, value in maxima]
        valleys = [(pos+region_left, value) for pos, value in valleys]
        left_bound, left_valley = region_left, p.min_coverage
        for i, (summit, height) in enumerate(maxima):
            budget.check()
            right_bound, right_valley = valleys[i] if i < len(valleys) else (region_right, p.min_coverage)
            item: dict[str, Any] = {"summit": summit, "candidate_height": height, "accepted": False}
            fold = last_fold
            if p.background_mode == "local":
                reuse = last_block[0] < summit < last_block[1]
                if reuse:
                    shuffle_left, shuffle_right = last_block
                else:
                    block_left = block_right = summit
                    while block_left > left_bound and signal[block_left-1] >= p.min_coverage:
                        block_left -= 1
                    while block_right < length-1 and signal[block_right+1] >= p.min_coverage:
                        block_right += 1
                    last_block = (block_left, block_right)
                    subset = min(500, block_right-block_left)
                    gini = _gini(rng.choice(signal[block_left:block_right], subset, replace=False))
                    fold = last_fold = int(3+47*(1-math.log2(gini+1)))
                    if block_right-block_left <= 10:
                        item["rejection"] = "initial_block_length_at_most_10"
                        trace.append(item)
                        left_bound, left_valley = right_bound, right_valley
                        continue
                    span = fold*(block_right-block_left)
                    shuffle_left = int((block_left+block_right)/2-span/2)
                    shuffle_right = shuffle_left+span
                    if length <= span:
                        shuffle_left, shuffle_right = 0, length
                    elif shuffle_left < 0:
                        shuffle_left, shuffle_right = 0, span
                    elif shuffle_right > length:
                        shuffle_left, shuffle_right = length-span, length
                    records = _overlapping_records(reads, block_left, block_right)
                    threshold, tail = permutation_background(shuffle_right-shuffle_left, records, p, rng, budget=budget)
                item.update(local_cache_reused=reuse, original_block=list(last_block),
                            shuffle_interval=[shuffle_left, shuffle_right], fold=fold)
            if height <= threshold:
                item["rejection"] = "summit_not_above_background"
            else:
                start = end = summit
                bound_height = p.decay*height if p.boundary_mode == "localmaxdecay" else threshold
                while start > left_bound and signal[start-1] >= bound_height and signal[start-1] >= left_valley:
                    start -= 1
                while end < right_bound-1 and signal[end+1] >= bound_height and signal[end+1] >= right_valley:
                    end += 1
                count_peak = len(_overlapping_records(reads, start, end))
                if p.background_mode == "local":
                    assert fold is not None
                    extent = int((max(10, fold)-1)*.5*(end-start))
                    stat_start, stat_end = max(0, start-extent), min(end+extent, length)
                else:
                    stat_start, stat_end = 0, length
                if stat_end <= stat_start:
                    raise ValueError("Source statistical background has zero length.")
                count_background = len(_overlapping_records(reads, stat_start, stat_end))
                probability = float(poisson.sf(count_peak, 1+count_background*(end-start)/(stat_end-stat_start)))
                empirical = tail.get(height, 0.0 if tail and height >= max(tail) else None)
                item.update(start=start, author_end=end, end_exclusive=end+1, background=threshold,
                            background_read_count=count_background, peak_read_count=count_peak,
                            poisson_background=[stat_start, stat_end], poisson_tail=probability,
                            permutation_tail=empirical)
                if not math.isfinite(probability):
                    raise ValueError("Source statistical calculation is not finite.")
                if not p.min_peak_length <= end-start <= p.max_peak_length:
                    item["rejection"] = "author_statistical_length_outside_range"
                elif probability > p.poisson_p:
                    item["rejection"] = "poisson_tail_above_cutoff"
                else:
                    item["accepted"] = True
                    results.append(SourcePeak(transcript_id, start, end, summit, height, threshold, empirical, probability))
            trace.append(item)
            left_bound, left_valley = right_bound, right_valley
        if progress_callback is not None:
            progress_callback({"stage": "peak_source_core", "message": "Source-convention candidate region completed."})
    budget.check()
    return {"algorithm_profile": ALGORITHM_PROFILE, "upstream_commit": UPSTREAM_COMMIT,
            "implementation_kind": IMPLEMENTATION_KIND, "validation_level": "V1",
            "peaks": tuple(results), "candidate_regions": tuple(regions), "candidate_trace": tuple(trace),
            "effective_bin_window": 2*half_bin, "effective_bin_step": half_bin,
            "read_assignment_scope": "Unit aligned assignments; no raw preprocessing, CNN or original consensus.",
            "coordinate_scope": "Original coverage-inclusive author_end and original end-start statistics; end_exclusive=author_end+1 is separate."}
