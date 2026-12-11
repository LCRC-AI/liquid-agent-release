"""Independent mathematical CLAM local-window reassignment conventions.

The reference is cfPeak 2525d38's CLAM branch. This implementation contains no
vendored source. It operates on complete explicitly classified alignments and
does not infer missing alternate hits, UMI deduplication or reference history.
Expected candidate probabilities and independently sampled unit alignments
are separate: the upstream Bernoulli realization is not a categorical draw.
"""

from __future__ import annotations

from collections import defaultdict, deque
from bisect import bisect_left
from dataclasses import dataclass
import math
import random
from typing import Any, Callable, Sequence

import numpy as np

from .cfrna_peak_source_core import UPSTREAM_COMMIT, _Budget

ALGORITHM_PROFILE = "clam_source_window_2525d38_v2"


@dataclass(frozen=True)
class ClamAlignment:
    alignment_id: str
    read_id: str
    transcript_id: str
    start: int
    end: int
    strand: str
    is_unique: bool


@dataclass(frozen=True)
class ClamParameters:
    window: int = 50
    epsilon: float = 1e-6
    max_iterations: int = 100
    seed: int = 1234
    tag_method: str = "median"
    unstranded: bool = False
    max_alignments: int = 200_000
    max_reads: int = 50_000
    max_alternatives: int = 100
    max_reference_length: int = 2_000_000
    max_density_cells: int = 8_000_000
    max_wall_seconds: float = 120

    def __post_init__(self):
        values = (self.window, self.max_iterations, self.seed, self.max_alignments,
                  self.max_reads, self.max_alternatives, self.max_reference_length,
                  self.max_density_cells)
        if any(type(v) is not int for v in values) or type(self.unstranded) is not bool:
            raise ValueError("CLAM discrete parameters require exact integer/boolean types.")
        if not 1 <= self.window <= 10_000 or not 2 <= self.max_iterations <= 1000:
            raise ValueError("CLAM window or update budget is unsupported.")
        if not 0 <= self.seed <= 2**32-1 or self.tag_method not in {"median", "start"}:
            raise ValueError("CLAM seed or tag method is invalid.")
        if isinstance(self.epsilon, bool) or not math.isfinite(self.epsilon) or not 0 < self.epsilon < 1:
            raise ValueError("CLAM convergence threshold must be finite and positive.")
        if not 1 <= self.max_alignments <= 200_000 or not 1 <= self.max_reads <= 50_000:
            raise ValueError("CLAM allocation budget is invalid.")
        if not 1 <= self.max_alternatives <= 100 or not 3 <= self.max_reference_length <= 2_000_000:
            raise ValueError("CLAM candidate/reference bound is invalid.")
        if not 1 <= self.max_density_cells <= 8_000_000:
            raise ValueError("CLAM density allocation budget is invalid.")
        if isinstance(self.max_wall_seconds, bool) or not math.isfinite(self.max_wall_seconds) or not 0 < self.max_wall_seconds <= 3600:
            raise ValueError("CLAM wall-clock budget is invalid.")


def alignment_tag(alignment: ClamAlignment, method: str = "median") -> int:
    """Contiguous reference-position tags are one-based, as in the source."""
    if method == "median":
        return (alignment.start+alignment.end+1)//2
    if method == "start":
        return alignment.start+1 if alignment.strand == "+" else alignment.end
    raise ValueError("Unsupported CLAM tag method.")


class DensityTrack:
    """One-based Fenwick sums for the declared rectangular tag kernel."""
    def __init__(self, length: int):
        if type(length) is not int or length < 1:
            raise ValueError("Density track length must be a positive integer.")
        self.array_size = length
        self.values = np.zeros(length+1)

    def add(self, position: int, mass: float) -> None:
        if type(position) is not int or position <= 0 or isinstance(mass, bool) or not math.isfinite(mass):
            raise ValueError("Density updates require a positive tag and finite mass.")
        while position <= self.array_size:
            self.values[position] += mass
            position += position & -position

    def sum(self, position: int) -> float:
        if type(position) is not int or position < 0:
            raise ValueError("Density prefix endpoint must be a nonnegative integer.")
        position = min(position, self.array_size)
        value = 0.0
        while position > 0:
            value += self.values[position]
            position -= position & -position
        return float(value)


def window_em(tracks: dict[tuple[str, str, int, int], DensityTrack],
              candidates: dict[str, dict[tuple[str, str, int, int], list[float | int]]],
              parameters: ClamParameters, *, cancel_event: Any = None,
              progress_callback: Callable[[dict[str, Any]], None] | None = None,
              budget: _Budget | None = None) -> dict[str, Any]:
    """Source-shaped simultaneous window scores and ordered stopping statistic.

    The stopping statistic divides after each read, matching the pinned
    implementation. It is not advertised as a conventional global mean-square
    EM tolerance or a monotone likelihood objective.
    """
    budget = budget or _Budget(parameters.max_wall_seconds, cancel_event)
    budget.check()
    if (len(candidates) > parameters.max_reads
            or sum(len(locations) for locations in candidates.values()) > parameters.max_alignments
            or sum(t.array_size+1 for t in tracks.values()) > parameters.max_density_cells):
        raise ValueError("CLAM EM exceeds its declared allocation budget.")
    for read, locations in candidates.items():
        if not isinstance(read, str) or not read or not 1 <= len(locations) <= parameters.max_alternatives:
            raise ValueError("CLAM EM requires bounded complete read candidates.")
        for node, state in locations.items():
            if node not in tracks or len(state) != 2 or type(state[1]) is not int or state[1] <= 0:
                raise ValueError("CLAM EM candidate tag or track is invalid.")
            if isinstance(state[0], bool) or not math.isfinite(state[0]) or not 0 <= state[0] <= 1:
                raise ValueError("CLAM EM probability must be finite and within [0,1].")
    if not candidates:
        return {"updates": 0, "converged": True, "trace": []}
    n_reads = len(candidates)
    residue = 1.0
    trace = []
    updates = 0
    for _ in range(parameters.max_iterations-1):
        if residue <= parameters.epsilon:
            break
        budget.check()
        scores = {}
        for i, (read, locations) in enumerate(candidates.items()):
            if i % 128 == 0:
                budget.check()
            scores[read] = {}
            for node, (_, tag) in locations.items():
                track = tracks[node]
                scores[read][node] = max(0.0, track.sum(min(track.array_size, int(tag)+parameters.window))
                                         - track.sum(max(0, int(tag)-parameters.window)))
        residue = 0.0
        iteration_squared_change = 0.0
        for read, locations in candidates.items():
            denominator = sum(scores[read].values()) or 1
            read_squared_change = 0.0
            for node, state in locations.items():
                old, tag = state
                new = scores[read][node]/denominator
                tracks[node].add(int(tag), new-float(old))
                read_squared_change += (float(old)-new)**2
                state[0] = new
            residue = (residue+read_squared_change)/n_reads
            iteration_squared_change += read_squared_change
        updates += 1
        trace.append({"update": updates, "source_ordered_residue": residue,
                      "global_mean_squared_change": iteration_squared_change/n_reads})
        if progress_callback is not None:
            progress_callback({"stage": "peak_clam_window_em", "message": f"Local-window reassignment update {updates}."})
    return {"updates": updates, "converged": residue <= parameters.epsilon,
            "trace": trace, "source_stopping_rule": "ordered residue division after each read; at most max_iterations-1 updates"}


def reassign_clam(alignments: Sequence[ClamAlignment], reference_lengths: dict[str, int],
                  parameters: ClamParameters | None = None, *, cancel_event: Any = None,
                  progress_callback: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    """Reassign a complete explicitly classified transcript alignment set.

    No output file, model, input mutation or permission grant is produced.
    Roles are factual caller declarations, not inferred from counts/filenames.
    """
    p = parameters or ClamParameters()
    budget = _Budget(p.max_wall_seconds, cancel_event)
    budget.check()
    if not reference_lengths or len(alignments) > p.max_alignments:
        raise ValueError("Reference declarations or alignment budget are invalid.")
    for ref, length in reference_lengths.items():
        if not isinstance(ref, str) or not ref or type(length) is not int or not 3 <= length <= p.max_reference_length:
            raise ValueError("Each reference requires an explicit bounded transcript length.")
    by_read: dict[str, list[ClamAlignment]] = {}
    seen = set()
    unique: list[ClamAlignment] = []
    multi: list[ClamAlignment] = []
    for i, a in enumerate(alignments):
        if i % 128 == 0:
            budget.check()
        if (not isinstance(a, ClamAlignment) or not isinstance(a.alignment_id, str)
                or not isinstance(a.read_id, str) or not isinstance(a.transcript_id, str)
                or not a.alignment_id or not a.read_id or a.alignment_id in seen):
            raise ValueError("Every complete alignment requires a distinct local alignment identity.")
        if a.transcript_id not in reference_lengths or type(a.start) is not int or type(a.end) is not int:
            raise ValueError("Alignment reference or coordinate declaration is invalid.")
        if not 0 <= a.start < a.end <= reference_lengths[a.transcript_id] or a.strand not in {"+", "-"} or type(a.is_unique) is not bool:
            raise ValueError("Alignment geometry, strand or unique/multi classification is invalid.")
        seen.add(a.alignment_id)
        by_read.setdefault(a.read_id, []).append(a)
        (unique if a.is_unique else multi).append(a)
    if len(by_read) > p.max_reads:
        raise ValueError("CLAM read budget exceeded.")
    for alternatives in by_read.values():
        if len(alternatives) > p.max_alternatives:
            raise ValueError("A read exceeds the complete-candidate limit.")
        if any(a.is_unique for a in alternatives) and (len(alternatives) != 1 or not all(a.is_unique for a in alternatives)):
            raise ValueError("A read cannot be both unique and multiply aligned.")

    # Tag-sorted BAM traversal order is explicit and stable within tied tags.
    reference_order = {ref: i for i, ref in enumerate(reference_lengths)}
    multi.sort(key=lambda a: (reference_order[a.transcript_id], alignment_tag(a, p.tag_method)))
    multi_by_reference: dict[str, list[ClamAlignment]] = defaultdict(list)
    for a in multi:
        multi_by_reference[a.transcript_id].append(a)
    unique_by_reference_strand: dict[tuple[str, str], list[int]] = defaultdict(list)
    for a in unique:
        unique_by_reference_strand[(a.transcript_id, "+" if p.unstranded else a.strand)].append(alignment_tag(a, p.tag_method))
    for tags in unique_by_reference_strand.values():
        tags.sort()
    read_order: dict[str, list[ClamAlignment]] = {}
    raw_clusters: dict[tuple[str, str, int, int], list[ClamAlignment]] = {}
    alignment_cluster = {}
    for ref in reference_lengths:
        grouped = {"+": [], "-": []}
        budget.check()
        for a in multi_by_reference[ref]:
            read_order.setdefault(a.read_id, []).append(a)
            grouped["+" if p.unstranded else a.strand].append(a)
        for strand, records in grouped.items():
            start = end = 0
            members: list[ClamAlignment] = []
            for a in records:
                if len(members) % 128 == 0:
                    budget.check()
                tag = alignment_tag(a, p.tag_method)
                if tag <= end+p.window:
                    start, end = min(start, tag), max(end, tag)
                    members.append(a)
                else:
                    if members:
                        raw_clusters[(ref, strand, start, end+1)] = members
                    start, end, members = tag, tag+1, [a]
            if members:
                raw_clusters[(ref, strand, start, end+1)] = members
    for node, records in raw_clusters.items():
        for a in records:
            alignment_cluster[a.alignment_id] = node

    handled_reads = set()
    handled_alignments = set()
    handled_clusters = set()
    assignments = []
    components = []
    discarded = []
    rng = random.Random(p.seed)
    for seed_read, seed_alternatives in read_order.items():
        budget.check()
        if seed_read in handled_reads:
            continue
        handled_reads.add(seed_read)
        queue = deque(seed_alternatives)
        locations: dict[str, dict[tuple[str, str, int, int], ClamAlignment]] = {}
        while queue:
            budget.check()
            a = queue.popleft()
            if a.alignment_id in handled_alignments:
                continue
            node = alignment_cluster[a.alignment_id]
            if node in handled_clusters:
                raise ValueError("A source cluster was revisited with an untracked candidate.")
            handled_clusters.add(node)
            ref, strand, start, end = node
            expanded = (ref, strand, max(1, start-p.window), min(reference_lengths[ref]-1, end+p.window))
            candidates_by_read: dict[str, list[ClamAlignment]] = {}
            for item in raw_clusters[node]:
                candidates_by_read.setdefault(item.read_id, []).append(item)
            accepted = []
            for read, alternatives in candidates_by_read.items():
                if len(alternatives) > 1:
                    for item in alternatives:
                        handled_alignments.add(item.alignment_id)
                        discarded.append({"alignment_id": item.alignment_id, "read_id": read,
                                          "reason": "multiple_locations_within_one_source_cluster"})
                    handled_reads.add(read)
                else:
                    accepted.append(alternatives[0])
                    locations.setdefault(read, {})[expanded] = alternatives[0]
            for item in accepted:
                handled_alignments.add(item.alignment_id)
            for item in accepted:
                if item.read_id not in handled_reads:
                    queue.extend(other for other in read_order[item.read_id] if other.alignment_id not in handled_alignments)
            handled_reads.update(item.read_id for item in accepted)
        if not locations:
            continue
        tracks: dict[tuple[str, str, int, int], DensityTrack] = {}
        states = {}
        allocated_cells = 0
        for read, nodes in locations.items():
            budget.check()
            states[read] = {}
            initial = 1/len(nodes)
            for node, a in nodes.items():
                if node not in tracks:
                    cells = node[3]-node[2]+2
                    if cells < 2 or allocated_cells+cells > p.max_density_cells:
                        raise ValueError("CLAM component exceeds the density allocation budget.")
                    tracks[node] = DensityTrack(cells-1)
                    allocated_cells += cells
                track = tracks[node]
                tag = alignment_tag(a, p.tag_method)-node[2]+1
                track.add(tag, initial)
                states[read][node] = [initial, tag]
        for node, track in tracks.items():
            ref, strand, start, end = node
            tags = unique_by_reference_strand[(ref, strand)]
            # Tagged BAM fetch is half-open in zero-based position, then RT
            # is separately included one-based. Together: start+1 <= RT <= end.
            lo, hi = bisect_left(tags, start+1), bisect_left(tags, end+1)
            for i, tag in enumerate(tags[lo:hi]):
                if i % 128 == 0:
                    budget.check()
                track.add(tag-start+1, 1)
        result = window_em(tracks, states, p, budget=budget, progress_callback=progress_callback)
        components.append({"read_count": len(states), "node_count": len(tracks), **result})
        for read, nodes in states.items():
            for node, (probability, _) in nodes.items():
                score = round(float(probability), 3)
                selected = not (score < 1 and rng.random() > score)
                a = locations[read][node]
                assignments.append({"alignment_id": a.alignment_id, "read_id": read,
                                    "transcript_id": a.transcript_id, "start": a.start, "end": a.end,
                                    "strand": a.strand, "probability": float(probability),
                                    "rounded_source_score": score, "selected_unit_assignment": selected})
    budget.check()
    probability_mass = defaultdict(float)
    selected_per_read = defaultdict(int)
    for item in assignments:
        probability_mass[item["read_id"]] += item["probability"]
        selected_per_read[item["read_id"]] += int(item["selected_unit_assignment"])
    return {"algorithm_profile": ALGORITHM_PROFILE, "upstream_commit": UPSTREAM_COMMIT,
            "implementation_kind": "independent_reimplementation", "validation_level": "V1",
            "assignments": tuple(assignments), "unique_alignments": tuple(unique),
            "discarded_candidates": tuple(discarded), "components": tuple(components),
            "expected_mass_by_read": dict(probability_mass),
            "realized_selected_count_by_read": dict(selected_per_read),
            "limits": "Complete caller-classified contiguous transcript alignments only. Rectangular window density, not Gaussian KDE. Source ordered stopping statistic and independently Bernoulli selected alignments. No UMI/sequence deduplication, missing-hit recovery, library preprocessing, CNN, clinical inference or automatic cache/publication."}
