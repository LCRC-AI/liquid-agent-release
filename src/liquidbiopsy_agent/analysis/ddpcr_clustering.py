"""Independent, review-first two-channel ddPCR research classification.

Three mathematical families run independently: sequential marginal-density
gates, faithful-community spectral clustering, and microcluster Gaussian-density
mode finding. The implementation maps ddPCRclust's scientific mechanisms but
is not the original R packages or an established equivalent. No R, GMM fitting,
clinical threshold, or automatic conversion of unreviewed labels to counts.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
import math
from pathlib import Path
import shutil
from typing import Any, Literal
from uuid import uuid4

import numpy as np
from pydantic import Field, model_validator
from scipy.linalg import eigh
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import linear_sum_assignment, minimize
from scipy.signal import find_peaks
from scipy.spatial import cKDTree
from scipy.spatial.distance import cdist
from scipy.special import logsumexp

from liquidbiopsy_agent.methods.contracts import ContractModel, SHA256, Text

METHOD_ID = "ddpcr_clustering"
IMPLEMENTATION_VERSION = 1
VALIDATION_LEVEL = "V1"
UPSTREAM_COMMIT = "24dbdce3b357a2863a1e281a8cc35bbe84343f09"
FAMILIES = ("sequential_density", "faithful_spectral", "microcluster_density_modes")


def _cancel(event: Any = None) -> None:
    if event is not None and event.is_set():
        raise InterruptedError("ddPCR classification cancelled; no completed output was published.")


def _digest(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _hash(path: Path, event: Any = None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024**2), b""):
            _cancel(event)
            digest.update(block)
    return digest.hexdigest()


class ClusteringParameters(ContractModel):
    seed: int = Field(default=1234, ge=0, le=2**32-1)
    max_events: int = Field(default=20000, ge=20, le=50000)
    minimum_population: int = Field(default=8, ge=3, le=1000)
    density_bins: int = Field(default=192, ge=32, le=512)
    density_smoothing_bins: float = Field(default=2, ge=.5, le=10)
    density_bandwidth_fraction: float = Field(default=.003, ge=.001, le=.2)
    density_valley_ratio: float = Field(default=.45, gt=0, lt=1)
    max_populations: int = Field(default=32, ge=4, le=64)
    max_communities: int = Field(default=192, ge=16, le=512)
    max_kernel_pairs: int = Field(default=400000000, ge=400, le=2500000000)
    spectral_sigma_fraction: float = Field(default=.045, gt=.001, le=1)
    spectral_cluster_selection: Literal["regression_knee", "eigengap"] = "regression_knee"
    spectral_separation_factor: float = Field(default=.88, gt=0, le=2)
    max_spectral_clusters: int = Field(default=16, ge=2, le=32)
    max_microclusters: int = Field(default=96, ge=8, le=300)
    max_iterations: int = Field(default=300, ge=20, le=1000)
    peak_h: float = Field(default=.5, gt=0, le=10)
    peak_h0: float = Field(default=.3, gt=0, le=10)
    peak_valley_tolerance: float = Field(default=0, ge=0, le=1)
    core_mahalanobis_radius: float = Field(default=3, ge=1, le=8)
    control_separation_noise: float = Field(default=6, ge=3, le=20)
    label_matching_fraction: float = Field(default=.25, gt=0, le=.49)
    rain_distance_fraction: float = Field(default=.2, ge=0, le=1)
    rain_similarity_ratio: float = Field(default=.95, gt=0, le=1)


class DropletWell(ContractModel):
    well_id: Text
    sample_id: Text
    input: Text
    input_sha256: SHA256
    run_id: Text
    role: Literal["sample", "negative_control", "single_positive_control"] = "sample"
    target: Text | None = None
    channel1: Text
    channel2: Text
    specimen_type: Text
    patient_id: Text | None = None
    partition_volume_nl: float | None = Field(default=None, gt=0, le=1000)
    dilution_factor: float | None = Field(default=None, gt=0, le=1000000)

    @model_validator(mode="after")
    def identities(self) -> "DropletWell":
        if self.channel1 == self.channel2:
            raise ValueError("Channel identities must be distinct, explicit and ordered.")
        if (self.role == "single_positive_control") != (self.target is not None):
            raise ValueError("Only a single-positive control declares its one target.")
        return self


class ClusteringManifest(ContractModel):
    version: Literal[1] = 1
    method_id: Literal["ddpcr_clustering"] = METHOD_ID
    molecular_material: Text
    representation: Literal["two_channel_droplet_amplitudes"]
    platform: Literal["Bio-Rad QX100", "Bio-Rad QX200"]
    assay_protocol: Text
    source_kind: Literal["observed_assay", "synthetic_fixture", "author_reference"]
    targets: tuple[Text, ...] = Field(min_length=1, max_length=4)
    wells: tuple[DropletWell, ...] = Field(min_length=1, max_length=32)
    parameters: ClusteringParameters = Field(default_factory=ClusteringParameters)

    @model_validator(mode="after")
    def unambiguous(self) -> "ClusteringManifest":
        if len(self.targets) != len(set(self.targets)):
            raise ValueError("Targets must be unique; one to four are supported.")
        if len({w.well_id for w in self.wells}) != len(self.wells):
            raise ValueError("Well identities must be unique; replicate aggregation is not implicit.")
        if not any(w.role == "sample" for w in self.wells):
            raise ValueError("At least one sample well is required.")
        if any(w.target and w.target not in self.targets for w in self.wells):
            raise ValueError("A control target is not declared in this run.")
        if len({(w.run_id, w.channel1, w.channel2) for w in self.wells}) != 1:
            raise ValueError("Controls and samples require the same run and ordered channel identities; swapping is not inferred.")
        return self


@dataclass(frozen=True)
class Partition:
    family: str
    labels: np.ndarray
    centres: np.ndarray
    diagnostics: dict[str, Any]


def _points(values: Any, parameters: ClusteringParameters | None = None) -> np.ndarray:
    parameters = parameters or ClusteringParameters()
    points = np.asarray(values, dtype=np.float64)
    if points.ndim != 2 or points.shape[1] != 2 or not 3 <= len(points) <= parameters.max_events:
        raise ValueError("Amplitude input requires 3 to the declared maximum events and exactly two channels.")
    if not np.isfinite(points).all() or (points < 0).any():
        raise ValueError("Amplitudes must be finite nonnegative numbers; missing/rejected partitions need an explicit export policy.")
    return points


def read_amplitudes(path: str | Path, parameters: ClusteringParameters | None = None) -> np.ndarray:
    parameters = parameters or ClusteringParameters()
    path = Path(path)
    if not path.is_file() or not 0 < path.stat().st_size <= 16*1024**2:
        raise ValueError("Droplet CSV is missing, empty or exceeds the bounded input budget.")
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != ["Ch1 Amplitude", "Ch2 Amplitude"]:
            raise ValueError("Verified Bio-Rad format requires ordered Ch1 Amplitude, Ch2 Amplitude only.")
        rows = []
        for row in reader:
            if None in row or any(v is None or not v.strip() for v in row.values()):
                raise ValueError("Incomplete droplet row; missing values are not silently omitted.")
            rows.append([float(row[c]) for c in reader.fieldnames])
            if len(rows) > parameters.max_events:
                raise ValueError("Droplet event budget exceeded.")
    return _points(rows, parameters)


def _renumber(labels: np.ndarray) -> np.ndarray:
    return np.unique(labels, return_inverse=True)[1]


def _partition(points: np.ndarray, labels: np.ndarray, family: str, diagnostics: dict[str, Any]) -> Partition:
    labels = _renumber(labels)
    centres = np.asarray([np.median(points[labels == k], axis=0) for k in np.unique(labels)])
    return Partition(family, labels, centres, diagnostics)


def _normalise(points: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    lower = np.min(points, axis=0)
    scale = np.maximum(np.ptp(points, axis=0), 1)
    return (points-lower)/scale, lower, scale


def _lloyd(points: np.ndarray, k: int, seed: int, max_iterations: int, *, initial: np.ndarray | None = None,
           cancel_event: Any = None) -> tuple[np.ndarray, np.ndarray]:
    k = min(k, len(np.unique(points, axis=0)))
    rng = np.random.default_rng(seed)
    if initial is None:
        centres = [points[int(rng.integers(len(points)))]]
        for _ in range(1, k):
            distances = np.min(cdist(points, centres, metric="sqeuclidean"), axis=1)
            centres.append(points[int(rng.choice(len(points), p=distances/distances.sum()))])
        centres = np.asarray(centres)
    else:
        centres = initial.copy()
    last = None
    for _ in range(max_iterations):
        _cancel(cancel_event)
        labels = np.argmin(cdist(points, centres, metric="sqeuclidean"), axis=1)
        if last is not None and np.array_equal(labels, last):
            labels = _renumber(labels)
            centres = np.asarray([points[labels == i].mean(axis=0) for i in np.unique(labels)])
            return labels, centres
        centres = np.asarray([points[labels == i].mean(axis=0) if np.any(labels == i) else points[np.argmax(np.min(cdist(points, centres), axis=1))] for i in range(len(centres))])
        last = labels
    raise ValueError("Bounded Lloyd optimisation did not converge; no substituted clustering is published.")


def sequential_density(points: Any, parameters: ClusteringParameters | None = None, *,
                       rotation: np.ndarray | None = None, cancel_event: Any = None) -> Partition:
    """Independent marginal-density valley gates, optionally on rotated axes."""
    parameters = parameters or ClusteringParameters()
    points = _points(points, parameters)
    work, _, _ = _normalise(points)
    if rotation is not None:
        rotation = np.asarray(rotation, dtype=float)
        if rotation.shape != (2, 2) or not np.isfinite(rotation).all() or not np.allclose(rotation @ rotation.T, np.eye(2), atol=1e-8):
            raise ValueError("Density rotation must be an orthonormal two-channel transform.")
        work = work @ rotation.T
    groups = [np.arange(len(points))]
    splits = []
    while len(groups) < parameters.max_populations:
        _cancel(cancel_event)
        best = None
        for gi, indices in enumerate(groups):
            if len(indices) < 2*parameters.minimum_population:
                continue
            for axis in range(2):
                x = work[indices, axis]
                if np.ptp(x) < 1e-8:
                    continue
                # Padding preserves a population peak at either endpoint.
                width = np.ptp(x)/parameters.density_bins
                histogram, edges = np.histogram(x, bins=parameters.density_bins, range=(x.min()-4*width, x.max()+4*width))
                bandwidth = max(parameters.density_smoothing_bins,
                                parameters.density_bandwidth_fraction/(edges[1]-edges[0]))
                smooth = gaussian_filter1d(histogram.astype(float), bandwidth)
                peaks, _ = find_peaks(smooth, prominence=max(smooth.max()*.025, .05))
                for left, right in zip(peaks[:-1], peaks[1:]):
                    valley = left + int(np.argmin(smooth[left:right+1]))
                    ratio = smooth[valley]/min(smooth[left], smooth[right])
                    cut = (edges[valley]+edges[valley+1])/2
                    lower = indices[x <= cut]
                    upper = indices[x > cut]
                    if ratio <= parameters.density_valley_ratio and min(len(lower), len(upper)) >= parameters.minimum_population:
                        candidate = (float(1-ratio), gi, axis, float(cut), lower, upper)
                        if best is None or candidate[0] > best[0]:
                            best = candidate
        if best is None:
            break
        _, gi, axis, cut, lower, upper = best
        groups[gi:gi+1] = [lower, upper]
        splits.append({"axis": axis, "cut": cut, "valley_contrast": best[0]})
    labels = np.zeros(len(points), dtype=int)
    for k, indices in enumerate(groups):
        labels[indices] = k
    return _partition(points, labels, FAMILIES[0], {"gates": splits, "population_count": len(groups),
        "rotation": None if rotation is None else rotation.tolist(), "limits": "Independent sequential marginal-density gates; not original flowDensity staircase/default tuning."})


def faithful_communities(points: np.ndarray, radius: float, seed: int, *, cancel_event: Any = None) -> tuple[np.ndarray, np.ndarray]:
    """Random unregistered representatives and all unregistered radius neighbours."""
    if radius <= 0 or not math.isfinite(radius):
        raise ValueError("Faithful sampling radius must be finite and positive.")
    tree = cKDTree(points)
    labels = np.full(len(points), -1, dtype=int)
    representatives = []
    for index in np.random.default_rng(seed).permutation(len(points)):
        _cancel(cancel_event)
        if labels[index] >= 0:
            continue
        members = np.asarray(tree.query_ball_point(points[index], radius), dtype=int)
        members = members[labels[members] < 0]
        labels[members] = len(representatives)
        representatives.append(index)
    return labels, np.asarray(representatives, dtype=int)


def community_conductance(points: np.ndarray, communities: np.ndarray, sigma: float, *,
                          max_kernel_pairs: int, include_self: bool = False, cancel_event: Any = None) -> np.ndarray:
    """Sum exp(-distance²/(2*sigma²)) over actual members, retaining density."""
    if not sigma > 0 or not math.isfinite(sigma) or len(communities) != len(points) or (communities < 0).any():
        raise ValueError("Invalid community heat-kernel inputs.")
    if len(points)**2 > max_kernel_pairs:
        raise ValueError("Exact full-member conductance exceeds the declared kernel-pair budget; no representative-only approximation is substituted.")
    communities = _renumber(communities)
    count = int(communities.max())+1
    sums = np.zeros((count, count))
    # Only block-by-event storage; never allocate the entire event² matrix.
    for start in range(0, len(points), 128):
        _cancel(cancel_event)
        end = min(start+128, len(points))
        kernel = np.exp(-cdist(points[start:end], points, metric="sqeuclidean")/(2*sigma*sigma))
        for local, row in enumerate(kernel):
            sums[communities[start+local]] += np.bincount(communities, weights=row, minlength=count)
    sums = (sums+sums.T)/2
    if not include_self:
        np.fill_diagonal(sums, 0)
    return sums


def normalized_adjacency(conductance: np.ndarray) -> np.ndarray:
    if conductance.ndim != 2 or conductance.shape[0] != conductance.shape[1] or not np.isfinite(conductance).all() or (conductance < 0).any() or not np.allclose(conductance, conductance.T):
        raise ValueError("Conductance must be finite, symmetric and nonnegative.")
    degree = conductance.sum(axis=1)
    if (degree <= 0).any():
        raise ValueError("A graph community has no conductance.")
    return conductance/np.sqrt(degree[:, None]*degree[None, :])


def _merge_spectral(labels: np.ndarray, conductance: np.ndarray, factor: float) -> np.ndarray:
    labels = _renumber(labels)
    while len(np.unique(labels)) > 1:
        groups = [np.flatnonzero(labels == i) for i in np.unique(labels)]
        within = [float(conductance[np.ix_(g, g)].max()) for g in groups]
        positive = conductance[conductance > 0]
        if not len(positive):
            break
        floor = float(positive.min())*min(factor, 1)/2
        within = [max(value, floor) for value in within]
        best = None
        for i, a in enumerate(groups):
            for j in range(i+1, len(groups)):
                between = float(conductance[np.ix_(a, groups[j])].max())
                ratio = between/min(within[i], within[j])
                if ratio > factor and (best is None or ratio > best[0]):
                    best = ratio, i, j
        if best is None:
            break
        labels[labels == best[2]] = best[1]
        labels = _renumber(labels)
    return labels


def regression_knee(eigenvalues: np.ndarray, maximum_clusters: int) -> tuple[int, dict[str, Any]]:
    """Horizontal1 segment plus OLS tail, scored by absolute residuals.

    The author knee calculation also enforces at least15 spectral fragments
    before connecting them. Small graphs are bounded below their vertex count.
    No executable R source is used.
    """
    values = np.asarray(eigenvalues, dtype=float)[:2*maximum_clusters]
    cap = min(maximum_clusters, len(values)-1)
    if len(values) < 4:
        return max(1, cap), {"knee": "small_graph_bound", "minimum_fragment_rule": "At most vertex_count-1."}
    positions = np.arange(1, len(values)+1, dtype=float)
    best = None
    for split in range(2, len(values)-1):
        x, y = positions[split:], values[split:]
        slope = float(np.sum((x-x.mean())*(y-y.mean()))/np.sum((x-x.mean())**2))
        intercept = float(y.mean()-slope*x.mean())
        score = float(np.abs(1-values[:split]).sum()+np.abs(y-(slope*x+intercept)).sum())
        if best is None or score < best[0]:
            best = score, split, slope, intercept
    score, split, slope, intercept = best
    last = split
    while last < len(values) and values[last-1] < slope*last+intercept:
        last += 1
    fragments = max(15, last+1)
    return max(1, min(cap, fragments)), {"split_index_one_based": split, "tail_slope": slope,
        "tail_intercept": intercept, "absolute_residual_score": score, "unbounded_fragments": fragments,
        "minimum_fragment_rule": "15 before component connecting, bounded by declared maximum and graph size."}


def faithful_spectral(points: Any, parameters: ClusteringParameters | None = None, *, cancel_event: Any = None) -> Partition:
    parameters = parameters or ClusteringParameters()
    points = _points(points, parameters)
    work, _, _ = _normalise(points)
    if len(np.unique(work, axis=0)) == 1:
        return _partition(points, np.zeros(len(points), dtype=int), FAMILIES[1], {"communities": 1, "spectral_clusters": 1, "population_count": 1})
    target = min(parameters.max_communities, max(4, len(points)//20))
    radius = math.sqrt(max(np.prod(np.maximum(np.ptp(work, axis=0), .01)), .0001)/target)
    for _ in range(24):
        _cancel(cancel_event)
        communities, representatives = faithful_communities(work, radius, parameters.seed, cancel_event=cancel_event)
        count = len(representatives)
        if count <= parameters.max_communities and (count >= target*.65 or radius < 1e-6):
            break
        radius *= 1.3 if count > target else .8
    else:
        raise ValueError("Faithful sampling could not meet the declared community budget.")
    graph = community_conductance(work, communities, parameters.spectral_sigma_fraction,
                                 max_kernel_pairs=parameters.max_kernel_pairs, cancel_event=cancel_event)
    eigenvalues, vectors = eigh(normalized_adjacency(graph))
    eigenvalues, vectors = eigenvalues[::-1], vectors[:, ::-1]
    cap = min(parameters.max_spectral_clusters, len(eigenvalues)-1)
    if parameters.spectral_cluster_selection == "regression_knee":
        k, selection = regression_knee(eigenvalues, parameters.max_spectral_clusters)
    else:
        k = 1 if cap == 0 else int(np.argmax(eigenvalues[:cap]-eigenvalues[1:cap+1]))+1
        selection = {"rule": "Independent bounded eigengap, explicitly selected instead of regression knee."}
    if k == 1:
        component_labels = np.zeros(count, dtype=int)
    else:
        embedding = vectors[:, :k]
        embedding /= np.maximum(np.linalg.norm(embedding, axis=1, keepdims=True), 1e-12)
        component_labels, _ = _lloyd(embedding, k, parameters.seed, parameters.max_iterations, cancel_event=cancel_event)
        component_labels = _merge_spectral(component_labels, graph, parameters.spectral_separation_factor)
    result = _partition(points, component_labels[communities], FAMILIES[1], {"communities": count,
        "community_target": target, "sampling_radius": radius, "spectral_clusters": k, "eigenvalues": eigenvalues[:cap+1].tolist(),
        "spectral_cluster_selection": parameters.spectral_cluster_selection, "knee_diagnostics": selection,
        "sigma_fraction": parameters.spectral_sigma_fraction, "kernel_pairs": len(points)**2,
        "conductance": "Exact full-member heat-kernel sum, zero diagonal as original graph; not normalized by community size.",
        "limits": "Independent bounded sampling/seed/solver parameters; original SamSPECTRAL numeric parity and raw-unit sigma tuning unverified."})
    return result


def smooth_microcluster_covariances(points: np.ndarray, labels: np.ndarray, h: float, h0: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Paper/source shrinkage: lambda=K/(n_k+K), S0=diag((range/sqrt(K))²)/3."""
    labels = _renumber(labels)
    k = int(labels.max())+1
    centres, covariances, weights = [], [], []
    baseline = np.diag(np.maximum(np.ptp(points, axis=0), 1e-6)**2/k/3)
    for i in range(k):
        group = points[labels == i]
        cov = np.cov(group, rowvar=False, ddof=0) if len(group) > 1 else np.zeros((2, 2))
        shrink = k/(len(group)+k)
        smooth = ((1-shrink)*h*cov + shrink*h0*baseline)*math.sqrt(2)
        smooth += np.eye(2)*1e-10
        centres.append(group.mean(axis=0))
        covariances.append(smooth)
        weights.append(len(group)/len(points))
    return np.asarray(centres), np.asarray(covariances), np.asarray(weights)


def gaussian_density(point: np.ndarray, centres: np.ndarray, covariance: np.ndarray, weights: np.ndarray) -> tuple[float, np.ndarray]:
    inverse = np.linalg.inv(covariance)
    delta = np.asarray(point)-centres
    scores = np.log(weights)-np.log(2*math.pi)-.5*np.log(np.linalg.det(covariance))-.5*np.einsum("ki,kij,kj->k", delta, inverse, delta)
    log_density = float(logsumexp(scores))
    responsibilities = np.exp(scores-log_density)
    gradient_log = -np.sum(responsibilities[:, None]*np.einsum("kij,kj->ki", inverse, delta), axis=0)
    return log_density, gradient_log


def microcluster_density_modes(points: Any, parameters: ClusteringParameters | None = None, *, cancel_event: Any = None) -> Partition:
    parameters = parameters or ClusteringParameters()
    points = _points(points, parameters)
    work, _, _ = _normalise(points)
    unique = len(np.unique(work, axis=0))
    if unique == 1:
        return _partition(points, np.zeros(len(points), dtype=int), FAMILIES[2], {"microclusters": 1, "population_count": 1})
    # Freedman-Diaconis marginal bin estimate and cube-root lower bound.
    fd = []
    for axis in range(2):
        iqr = float(np.subtract(*np.percentile(work[:, axis], [75, 25])))
        width = 2*iqr/len(work)**(1/3)
        fd.append(math.ceil(np.ptp(work[:, axis])/width) if width > 1e-12 else 1)
    k = min(parameters.max_microclusters, unique, max(math.ceil(np.median(fd)), math.ceil(len(work)**(1/3))))
    first, centres = _lloyd(work, k, parameters.seed, parameters.max_iterations, cancel_event=cancel_event)
    labels, _ = _lloyd(work, len(centres), parameters.seed+1, parameters.max_iterations, initial=centres, cancel_event=cancel_event)
    centres, covariance, weights = smooth_microcluster_covariances(work, labels, parameters.peak_h, parameters.peak_h0)
    modes = []
    gradient_norms = []
    for centre in centres:
        _cancel(cancel_event)
        def objective(x):
            _cancel(cancel_event)
            value, gradient = gaussian_density(x, centres, covariance, weights)
            return -value, -gradient
        optimum = minimize(objective, centre, jac=True, method="BFGS", options={"gtol": 1e-6, "maxiter": parameters.max_iterations})
        value, gradient = gaussian_density(optimum.x, centres, covariance, weights)
        norm = float(np.linalg.norm(gradient))
        if not np.isfinite(optimum.x).all() or norm > .001:
            raise ValueError("A Gaussian-density mode did not converge; no GMM class fallback is substituted.")
        modes.append(optimum.x)
        gradient_norms.append(norm)
    modes = np.asarray(modes)
    owners = np.arange(len(modes))
    for i in range(len(modes)):
        for j in range(i+1, len(modes)):
            if np.linalg.norm(modes[i]-modes[j]) < 1e-4:
                owners[owners == owners[j]] = owners[i]
                continue
            if parameters.peak_valley_tolerance > 0:
                log_values = np.asarray([gaussian_density((1-t)*modes[i]+t*modes[j], centres, covariance, weights)[0] for t in np.linspace(0, 1, 101)])
                density = np.exp(log_values-log_values.max())
                linear = np.linspace(density[0], density[-1], 101)
                deviation = float(np.max(np.abs(linear-density)/np.maximum(linear, 1e-15)))
                if deviation <= parameters.peak_valley_tolerance:
                    owners[owners == owners[j]] = owners[i]
    return _partition(points, owners[labels], FAMILIES[2], {"microclusters": len(centres), "modes": modes.tolist(),
        "gradient_norms": gradient_norms, "covariance_rule": "lambda=K/(n_k+K); ((1-lambda)*h*S_k+lambda*h0*S0)*sqrt(2); S0=diag(range²/K/3)",
        "mode_solver": "SciPy BFGS of negative log Gaussian-kernel density; no EM mixture fitting",
        "limits": "Independent Lloyd/BFGS/duplicate-mode tolerances; original GSL descent and neighbour-aware valley merge parity unverified."})


def _contingency(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    if np.asarray(a).ndim != 1 or np.asarray(b).ndim != 1 or len(a) != len(b) or not len(a):
        raise ValueError("Partitions must be equal-length, nonempty one-dimensional arrays.")
    _, ai = np.unique(a, return_inverse=True)
    _, bi = np.unique(b, return_inverse=True)
    table = np.zeros((int(ai.max())+1, int(bi.max())+1), dtype=np.int64)
    np.add.at(table, (ai, bi), 1)
    return table


def partition_euclidean(a: np.ndarray, b: np.ndarray) -> float:
    table = _contingency(a, b)
    row, col = linear_sum_assignment(-table)
    return math.sqrt(2*(len(a)-int(table[row, col].sum())))


def adjusted_rand(a: np.ndarray, b: np.ndarray) -> float:
    table = _contingency(a, b)
    choose2 = lambda values: float(np.sum(values*(values-1)/2))
    n = len(a)
    if n < 2:
        return 1.0
    pairs = n*(n-1)/2
    row, col = choose2(table.sum(axis=1)), choose2(table.sum(axis=0))
    observed, expected = choose2(table), row*col/pairs
    denominator = (row+col)/2-expected
    return 1.0 if abs(denominator) < 1e-15 else (observed-expected)/denominator


def ensemble_medoid(partitions: list[Partition]) -> tuple[Partition, dict[str, Any]]:
    if tuple(p.family for p in partitions) != FAMILIES:
        raise ValueError("All three declared families are required; density-only/failure results are not a complete ensemble.")
    distances, agreements = np.zeros((3, 3)), np.eye(3)
    for i in range(3):
        for j in range(i+1, 3):
            distances[i, j] = distances[j, i] = partition_euclidean(partitions[i].labels, partitions[j].labels)
            agreements[i, j] = agreements[j, i] = adjusted_rand(partitions[i].labels, partitions[j].labels)
    medoid = int(np.argmin(distances.sum(axis=1)))
    return partitions[medoid], {"selected_family": FAMILIES[medoid], "euclidean_distances": distances.tolist(),
        "pairwise_adjusted_rand": agreements.tolist(), "mean_pairwise_adjusted_rand": float(agreements[np.triu_indices(3, 1)].mean()),
        "confidence_meaning": "Agreement of three mathematical classifications, not biological correctness probability or clinical sensitivity.",
        "tie_policy": "First declared family", "original_dummy_label_events": "Not appended; actual event identity is retained."}


def segment_geometry(points: np.ndarray, start: np.ndarray, end: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    vector = np.asarray(end)-start
    norm = float(vector @ vector)
    if norm <= 0:
        raise ValueError("Rain endpoints must be distinct.")
    fraction = np.clip((points-start) @ vector/norm, 0, 1)
    distance = np.linalg.norm(points-(start+fraction[:, None]*vector), axis=1)
    return distance, fraction


def endpoint_distance_fraction(points: np.ndarray, start: np.ndarray, end: np.ndarray) -> np.ndarray:
    """Original rain lower-end rule, distinct from off-line projection t."""
    if np.array_equal(start, end):
        raise ValueError("Rain endpoints must be distinct.")
    lower = np.linalg.norm(points-start, axis=1)
    upper = np.linalg.norm(points-end, axis=1)
    return lower/(lower+upper)


def combination_centres(negative: np.ndarray, positives: np.ndarray) -> np.ndarray:
    if not 1 <= len(positives) <= 4 or np.asarray(positives).shape != (len(positives), 2):
        raise ValueError("One to four two-channel single-positive references are required.")
    return np.asarray([negative+sum((positives[i]-negative for i in range(len(positives)) if mask & (1 << i)), start=np.zeros(2)) for mask in range(2**len(positives))])


def calibrate_controls(amplitudes: dict[str, np.ndarray], spec: ClusteringManifest) -> dict[str, Any]:
    negatives = [w for w in spec.wells if w.role == "negative_control"]
    positives = {target: [w for w in spec.wells if w.role == "single_positive_control" and w.target == target] for target in spec.targets}
    if len(negatives) != 1 or any(len(wells) != 1 for wells in positives.values()):
        return {"ready": False, "reason": "One explicit negative and one single-positive control per target are required; filenames/low amplitudes do not establish roles."}
    negative_data = amplitudes[negatives[0].well_id]
    negative = np.median(negative_data, axis=0)
    noise = np.maximum(np.std(negative_data, axis=0, ddof=1), 1)
    primary, provenance = [], {}
    for target, wells in positives.items():
        data = amplitudes[wells[0].well_id]
        partition = sequential_density(data, spec.parameters)
        distances = np.linalg.norm((partition.centres-negative)/noise, axis=1)
        candidates = [k for k in range(len(partition.centres)) if distances[k] >= spec.parameters.control_separation_noise and np.sum(partition.labels == k) >= spec.parameters.minimum_population]
        if len(candidates) != 1:
            return {"ready": False, "reason": f"Single-positive control for {target} has absent/ambiguous positive modes; no primary reference is forced."}
        centre = partition.centres[candidates[0]]
        if (centre < negative-spec.parameters.control_separation_noise*noise).any():
            return {"ready": False, "reason": "Single-positive control decreases a channel beyond negative noise; channel/assay mapping needs review."}
        primary.append(centre)
        provenance[target] = {"well_id": wells[0].well_id, "input_sha256": wells[0].input_sha256, "positive_events": int(np.sum(partition.labels == candidates[0]))}
    references = combination_centres(negative, np.asarray(primary))
    distances = cdist(references/noise, references/noise)
    np.fill_diagonal(distances, np.inf)
    if float(distances.min()) < spec.parameters.control_separation_noise:
        return {"ready": False, "reason": "Target combinations overlap relative to negative-control noise; not identifiable in these two channels."}
    return {"ready": True, "negative": negative.tolist(), "negative_noise": noise.tolist(), "primary_centres": np.asarray(primary).tolist(),
        "combination_centres": references.tolist(), "negative_well": negatives[0].well_id, "positive_provenance": provenance,
        "limits": "Linear single-control vector sums; no assay-specific compensation, nonlinear saturation or higher-order correction learned without measured combination controls."}


def assign_targets(points: np.ndarray, partition: Partition, references: np.ndarray | None,
                   parameters: ClusteringParameters, *, cancel_event: Any = None) -> dict[str, Any]:
    n = len(points)
    labels = np.full(n, -1, dtype=int)
    status = np.full(n, "unresolved", dtype=object)
    if references is None:
        return {"labels": labels, "status": status, "cluster_to_mask": {}, "absent_combinations": [], "reason": "Automatic target identification blocked by control/reference uncertainty."}
    references = np.asarray(references)
    distances = cdist(references, references)
    np.fill_diagonal(distances, np.inf)
    separation = float(distances.min())
    gate = separation*parameters.label_matching_fraction
    costs = cdist(partition.centres, references)
    rows, columns = linear_sum_assignment(costs)
    mapping = {int(row): int(col) for row, col in zip(rows, columns, strict=True) if costs[row, col] <= gate}
    # Use observed centres for matched clusters and theoretical centres only for
    # preserving absent combinations. Never create a populated missing cluster.
    centres = references.copy()
    covariances = {}
    for cluster, mask in mapping.items():
        indices = np.flatnonzero(partition.labels == cluster)
        centres[mask] = partition.centres[cluster]
        group = points[indices]
        covariance = np.cov(group, rowvar=False) if len(group) > 2 else np.eye(2)
        covariance += np.eye(2)*(separation*.008)**2
        covariances[mask] = covariance
    if not mapping:
        return {"labels": labels, "status": status, "cluster_to_mask": {}, "absent_combinations": list(range(len(references))), "reason": "No observed cluster lies inside a control-based assignment gate."}
    status[:] = "rejected"
    for cluster, mask in mapping.items():
        _cancel(cancel_event)
        indices = np.flatnonzero(partition.labels == cluster)
        delta = points[indices]-centres[mask]
        mahalanobis = np.einsum("ni,ij,nj->n", delta, np.linalg.inv(covariances[mask]), delta)
        core = indices[mahalanobis <= parameters.core_mahalanobis_radius**2]
        # A broad rain-containing cluster cannot accept a far point by covariance.
        core = core[np.linalg.norm(points[core]-centres[mask], axis=1) <= gate]
        labels[core], status[core] = mask, "core"
    edges = [(a, b) for a in mapping.values() for b in mapping.values() if a < b and (a & b) == a and (b-a).bit_count() == 1]
    remaining = np.flatnonzero(status != "core")
    if edges and len(remaining):
        metrics = [segment_geometry(points[remaining], centres[a], centres[b]) for a, b in edges]
        edge_distance = np.asarray([m[0] for m in metrics]).T
        edge_fraction = np.asarray([m[1] for m in metrics]).T
        endpoint_fraction = np.asarray([endpoint_distance_fraction(points[remaining], centres[a], centres[b]) for a, b in edges]).T
        for local, index in enumerate(remaining):
            if local % 256 == 0:
                _cancel(cancel_event)
            order = np.argsort(edge_distance[local])
            best = int(order[0])
            if edge_distance[local, best] > gate*.35 or not 0 < edge_fraction[local, best] < 1:
                continue
            a, b = edges[best]
            mask = a if endpoint_fraction[local, best] <= parameters.rain_distance_fraction else b
            if len(order) > 1:
                second = int(order[1])
                other_a, other_b = edges[second]
                other_mask = other_a if endpoint_fraction[local, second] <= parameters.rain_distance_fraction else other_b
                similar = edge_distance[local, best] >= parameters.rain_similarity_ratio*edge_distance[local, second]
                near_both = edge_distance[local, second] < separation*.005
                if mask != other_mask and (similar or near_both):
                    status[index] = "ambiguous"
                    continue
            labels[index], status[index] = mask, "rain"
    return {"labels": labels, "status": status, "cluster_to_mask": mapping,
        "absent_combinations": sorted(set(range(len(references)))-set(mapping.values())), "matching_gate": gate,
        "reason": "Core and vector-distance rain suggestions require human review; unmapped/outside events remain rejected or ambiguous."}


def _input_path(parent: Path, text: str) -> Path:
    relative = Path(text.replace("\\", "/"))
    path = (parent/relative).resolve()
    if relative.is_absolute() or ".." in relative.parts or not path.is_relative_to(parent) or not path.is_file():
        raise ValueError("Scientific inputs must be existing relative files within the manifest root.")
    return path


def _output(output_dir: str | Path, protected: list[Path]) -> tuple[Path, Path]:
    output = Path(output_dir).resolve()
    if any(output == p.parent or output.is_relative_to(p.parent) for p in protected):
        raise ValueError("Output must be outside the scientific input/source directories.")
    if output.exists():
        raise FileExistsError("ddPCR output already exists; previous results are never overwritten.")
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = output.with_name(f".{output.name}.staging-{uuid4().hex}")
    staging.mkdir()
    return output, staging


def _json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, allow_nan=False)+"\n", encoding="utf-8")


def _render(points: np.ndarray, labels: np.ndarray, statuses: list[str] | np.ndarray, path: Path, well: DropletWell) -> None:
    from liquidbiopsy_agent.visualization.figure_export import save_figure
    from liquidbiopsy_agent.visualization.figure_style import group_styles, plot_context, style_axes
    with plot_context():
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(7, 5))
        styles = group_styles([str(label) for label in np.unique(labels)])
        status = np.asarray(statuses)
        for label in np.unique(labels):
            indices = np.flatnonzero(labels == label)
            style = styles[str(label)]
            ax.scatter(points[indices, 0], points[indices, 1], s=3, alpha=.55,
                       color="#7D8996" if label < 0 else style["color"], marker=style["marker"],
                       linewidths=0, rasterized=True)
        ambiguous = np.flatnonzero(np.isin(status, ["ambiguous", "rejected"]))
        if len(ambiguous):
            ax.scatter(points[ambiguous, 0], points[ambiguous, 1], s=6, color="black", marker="x", alpha=.5, label="Ambiguous/rejected")
            ax.legend()
        ax.set(xlabel=f"Ch1 amplitude ({well.channel1})", ylabel=f"Ch2 amplitude ({well.channel2})", title=f"{well.well_id}: initial research classification")
        style_axes(ax, grid=None)
        fig.tight_layout()
        save_figure(fig, path, dpi=140)
        plt.close(fig)


def run_ddpcr_clustering(manifest_path: str | Path, output_dir: str | Path, *, cancel_event: Any = None,
                        progress_callback: Any = None) -> dict[str, Any]:
    def progress(stage: str, message: str) -> None:
        _cancel(cancel_event)
        if progress_callback:
            progress_callback({"stage": stage, "message": message})
    progress("droplet_preflight", "Verifying ordered amplitudes, assay/control roles and input hashes.")
    manifest = Path(manifest_path).resolve()
    if not 0 < manifest.stat().st_size <= 256*1024:
        raise ValueError("Droplet manifest is empty or exceeds the bounded256KiB metadata budget.")
    raw = manifest.read_bytes()
    spec = ClusteringManifest.model_validate_json(raw)
    paths = {w.well_id: _input_path(manifest.parent, w.input) for w in spec.wells}
    expected = {w.well_id: w.input_sha256 for w in spec.wells}
    if any(_hash(path, cancel_event) != expected[key] for key, path in paths.items()):
        raise ValueError("Droplet/control input no longer matches its declared SHA256.")
    amplitudes = {key: read_amplitudes(path, spec.parameters) for key, path in paths.items()}
    calibration = calibrate_controls(amplitudes, spec)
    references = np.asarray(calibration["combination_centres"]) if calibration["ready"] else None
    rotation = None
    if calibration["ready"] and len(spec.targets) > 1:
        outer = np.asarray(calibration["primary_centres"])
        vector = outer[0]-outer[-1]
        angle = -math.atan2(vector[1], vector[0])
        rotation = np.array([[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]])
    output, staging = _output(output_dir, [manifest, *paths.values()])
    try:
        wells = []
        for well in spec.wells:
            if well.role != "sample":
                continue
            points = amplitudes[well.well_id]
            partitions = []
            progress("droplet_density", f"Computing sequential density gates for well {well.well_id}.")
            partitions.append(sequential_density(points, spec.parameters, rotation=rotation, cancel_event=cancel_event))
            progress("droplet_spectral", f"Computing faithful communities and exact member conductance for well {well.well_id}.")
            partitions.append(faithful_spectral(points, spec.parameters, cancel_event=cancel_event))
            progress("droplet_density_modes", f"Computing microcluster Gaussian-density modes for well {well.well_id}.")
            partitions.append(microcluster_density_modes(points, spec.parameters, cancel_event=cancel_event))
            medoid, agreement = ensemble_medoid(partitions)
            assignments = [assign_targets(points, p, references, spec.parameters, cancel_event=cancel_event) for p in partitions]
            chosen = assignments[FAMILIES.index(medoid.family)]
            labels, status = chosen["labels"].copy(), chosen["status"].copy()
            if references is not None:
                # ARI ignores label permutations, so exact semantic disagreement
                # is retained separately and cannot appear as an accepted core.
                semantic = np.asarray([a["labels"] for a in assignments])
                mismatch = np.any(semantic != semantic[0], axis=0)
                status[mismatch & (status == "core")] = "ambiguous"
                labels[mismatch & (status == "ambiguous")] = -1
            events = [{"event_id": i+1, "amplitude": points[i].tolist(), "suggested_mask": int(labels[i]), "status": str(status[i]),
                       "algorithm_clusters": [int(p.labels[i]) for p in partitions],
                       "algorithm_masks": [int(a["labels"][i]) for a in assignments]} for i in range(len(points))]
            plot = f"well-{hashlib.sha256(well.well_id.encode()).hexdigest()[:12]}.png"
            _render(points, labels if references is not None else medoid.labels, status, staging/plot, well)
            wells.append({"well": well.model_dump(), "events": events, "all_events": len(points),
                "status_counts": {s: int(np.sum(status == s)) for s in ("core", "rain", "ambiguous", "rejected", "unresolved")},
                "absent_combinations": chosen["absent_combinations"], "agreement": agreement,
                "algorithms": [{"family": p.family, "centres": p.centres.tolist(), "diagnostics": p.diagnostics,
                                "cluster_to_mask": assignments[j]["cluster_to_mask"]} for j, p in enumerate(partitions)], "plot": plot})
        classification = {"version": 1, "method_id": METHOD_ID, "implementation_version": IMPLEMENTATION_VERSION,
            "implementation_kind": "independent_reimplementation", "validation_level": VALIDATION_LEVEL,
            "manifest_sha256": hashlib.sha256(raw).hexdigest(), "input_hashes": expected,
            "targets": list(spec.targets), "parameters": spec.parameters.model_dump(), "calibration": calibration,
            "source_kind": spec.source_kind, "molecular_material": spec.molecular_material, "assay_protocol": spec.assay_protocol,
            "platform": spec.platform, "representation": spec.representation,
            "wells": wells, "limits": ["Original R package numeric equivalence and author expert-label validation remain unverified.",
                "No unreviewed target count, concentration, detection limit or MRD status is produced.",
                "Single-control vector sums do not establish nonlinear combination response or channel compensation.",
                "Absent/ambiguous/rejected events are retained; ensemble agreement is not biological correctness."]}
        classification_hash = _digest(classification)
        _json(staging/"classification.json", {**classification, "classification_sha256": classification_hash})
        summary = {"method_id": METHOD_ID, "implementation_version": IMPLEMENTATION_VERSION, "validation_level": VALIDATION_LEVEL,
            "classification_sha256": classification_hash, "controls_ready": calibration["ready"], "review_state": "human_review_required",
            "well_count": len(wells), "sample_well_count": len(wells),
            "control_well_count": len(spec.wells) - len(wells), "input_well_count": len(spec.wells),
            "sample_droplet_count": sum(w["all_events"] for w in wells),
            "source_commit": UPSTREAM_COMMIT,
            "packages": {name: version(name) for name in ("numpy", "scipy", "pydantic", "matplotlib")},
            "limits": classification["limits"]}
        _json(staging/"summary.json", summary)
        (staging/"report.md").write_text("# Two-channel droplet research classification\n\n"+f"Input wells: {len(spec.wells)} total, {len(wells)} sample, {len(spec.wells) - len(wells)} control. All three independent clustering families ran on the sample wells. Human review is required before quantitative counts.\n\n"+
            f"Control calibration: {'available' if calibration['ready'] else 'unresolved: '+calibration['reason']}.\n\n"+
            "\n".join(f"- {x}" for x in classification["limits"])+"\n", encoding="utf-8")
        progress("droplet_publish", "Rechecking all amplitudes/control hashes before publishing immutable review input.")
        if manifest.read_bytes() != raw or any(_hash(path, cancel_event) != expected[key] for key, path in paths.items()):
            raise ValueError("Scientific inputs changed during classification; no completed output was published.")
        _cancel(cancel_event)
        _json(staging/".complete.json", {"engine": METHOD_ID, "version": IMPLEMENTATION_VERSION, "classification_sha256": classification_hash})
        from .publication import publish_new_directory
        publish_new_directory(staging, output, lambda: _cancel(cancel_event))
        return {**summary, "output_dir": str(output), "artifacts": ["classification.json", "summary.json", "report.md", *[w["plot"] for w in wells]]}
    except BaseException:
        from .publication import remove_generated_tree
        remove_generated_tree(staging)
        raise


class EventReview(ContractModel):
    well_id: Text
    event_id: int = Field(ge=1)
    decision: Literal["accept", "exclude"]
    targets: tuple[Text, ...] = ()
    reason: Text

    @model_validator(mode="after")
    def unique_targets(self) -> "EventReview":
        if len(set(self.targets)) != len(self.targets) or (self.decision == "exclude" and self.targets):
            raise ValueError("Review targets must be unique; excluded partitions cannot have accepted targets.")
        return self


class DropletReview(ContractModel):
    version: Literal[1] = 1
    method_id: Literal["ddpcr_clustering"] = METHOD_ID
    classification_sha256: SHA256
    reviewer: Text
    reviewed_at: datetime
    revision: int = Field(default=1, ge=1, le=10000)
    previous_review_sha256: SHA256 | None = None
    label_evidence: Text
    default_decision: Literal["exclude", "accept_core_suggestions"]
    excluded_partition_policy: Literal["exclude_from_quantitative_denominator"]
    overrides: tuple[EventReview, ...] = ()

    @model_validator(mode="after")
    def history(self) -> "DropletReview":
        if self.reviewed_at.tzinfo is None:
            raise ValueError("Review timestamp needs an explicit timezone.")
        if (self.revision == 1) != (self.previous_review_sha256 is None):
            raise ValueError("Review revisions after1 require the exact prior record hash.")
        keys = [(r.well_id, r.event_id) for r in self.overrides]
        if len(keys) != len(set(keys)):
            raise ValueError("Each event has one explicit review decision.")
        return self


def reviewed_counts(classification: dict[str, Any], review: DropletReview) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Actual reviewer-supplied classes, separate from initial algorithm labels."""
    payload = {k: v for k, v in classification.items() if k != "classification_sha256"}
    actual_hash = _digest(payload)
    if classification.get("classification_sha256") != actual_hash or review.classification_sha256 != actual_hash:
        raise ValueError("Review references a different or changed classification content hash.")
    targets = classification["targets"]
    if classification.get("method_id") != METHOD_ID or classification.get("version") != 1 or not 1 <= len(targets) <= 4 or len(set(targets)) != len(targets):
        raise ValueError("Reviewed classification has an unsupported method/version or target identity.")
    override = {(r.well_id, r.event_id): r for r in review.overrides}
    seen = set()
    rows, lineage = [], {}
    for result in classification["wells"]:
        well = DropletWell.model_validate(result["well"])
        events = result["events"]
        if not events or len(events) > 50000 or [e["event_id"] for e in events] != list(range(1, len(events)+1)):
            raise ValueError("Classification event rows must preserve unique ordered source-row identities within the event budget.")
        if any(e["status"] not in {"core", "rain", "ambiguous", "rejected", "unresolved"} or not isinstance(e["suggested_mask"], int) or not -1 <= e["suggested_mask"] < 2**len(targets) for e in events):
            raise ValueError("Classification contains an unknown status or incompatible target mask.")
        counts, accepted, decisions = {t: 0 for t in targets}, 0, []
        for event in result["events"]:
            key = well.well_id, event["event_id"]
            seen.add(key)
            change = override.get(key)
            if change:
                chosen = change.targets if change.decision == "accept" else None
                if any(t not in targets for t in change.targets):
                    raise ValueError("A manual review uses an undeclared target.")
                basis = "explicit_manual_decision"
            elif review.default_decision == "accept_core_suggestions" and event["status"] == "core" and event["suggested_mask"] >= 0:
                if not classification["calibration"]["ready"]:
                    raise ValueError("Automatic core labels are unresolved without controls; explicit expert event decisions are required.")
                chosen = tuple(t for i, t in enumerate(targets) if event["suggested_mask"] & (1 << i))
                basis = "human_accepted_core_suggestion"
            else:
                chosen, basis = None, "human_explicit_exclusion_policy"
            if chosen is not None:
                accepted += 1
                for target in chosen:
                    counts[target] += 1
            decisions.append({"event_id": event["event_id"], "accepted": chosen is not None,
                "targets": None if chosen is None else list(chosen), "basis": basis, "initial_status": event["status"],
                "initial_suggested_mask": event["suggested_mask"], "manual_reason": None if change is None else change.reason})
        if accepted == 0:
            raise ValueError("No human-accepted usable partitions; Poisson counts are not estimable.")
        if well.partition_volume_nl is None or well.dilution_factor is None:
            raise ValueError("Quantitative handoff needs an explicit partition volume and dilution factor.")
        for target in targets:
            rows.append({"sample_id": well.sample_id, "target": target, "positive_partitions": counts[target],
                "total_partitions": accepted, "partition_volume_nl": well.partition_volume_nl, "dilution_factor": well.dilution_factor,
                "well_id": well.well_id, "all_events": len(result["events"]), "excluded_events": len(result["events"])-accepted})
        lineage[well.well_id] = {"accepted": accepted, "excluded": len(result["events"])-accepted, "decisions": decisions,
            "control_uncertainty": None if classification["calibration"]["ready"] else classification["calibration"]["reason"]}
    if set(override)-seen:
        raise ValueError("Review contains an event or well absent from the exact classification.")
    if len({(row["sample_id"], row["target"]) for row in rows}) != len(rows):
        raise ValueError("Multiple wells share a sample/target; supply a separate explicit replicate-aggregation policy.")
    return rows, lineage


def apply_ddpcr_review(classification_path: str | Path, review_path: str | Path, output_dir: str | Path, *,
                       human_review_confirmed: bool = False, previous_review_path: str | Path | None = None,
                       cancel_event: Any = None, progress_callback: Any = None) -> dict[str, Any]:
    """Caller-authorized review only. The record does not authenticate a person.

    Runtime/UI confirmation must be verified by the caller, not inferred by an
    LLM from these files or set because automatic algorithms agree.
    """
    if not human_review_confirmed:
        raise PermissionError("Actual human review confirmation is required; model-generated labels/flags do not authorize quantitative handoff.")
    _cancel(cancel_event)
    classification_path, review_path = Path(classification_path).resolve(), Path(review_path).resolve()
    original, review_bytes = classification_path.read_bytes(), review_path.read_bytes()
    classification = json.loads(original)
    review = DropletReview.model_validate_json(review_bytes)
    previous = None
    previous_bytes = None
    if review.revision > 1:
        if previous_review_path is None:
            raise ValueError("Review history is required for a revision; old decisions are not overwritten.")
        previous = Path(previous_review_path).resolve()
        previous_bytes = previous.read_bytes()
        record = json.loads(previous_bytes)
        if _digest({k: v for k, v in record.items() if k != "review_sha256"}) != record.get("review_sha256") or record["review_sha256"] != review.previous_review_sha256:
            raise ValueError("Previous review content does not match the supplied exact hash.")
        if record["review"]["classification_sha256"] != review.classification_sha256 or record["review"]["revision"]+1 != review.revision:
            raise ValueError("Review history refers to a different classification or nonconsecutive revision.")
    elif previous_review_path is not None:
        raise ValueError("Initial review cannot silently include a previous revision.")
    rows, lineage = reviewed_counts(classification, review)
    if progress_callback:
        progress_callback({"stage": "droplet_review", "message": "Preserving human decisions and exporting accepted partition counts to the existing Poisson contract."})
    output, staging = _output(output_dir, [classification_path, review_path, *([previous] if previous else [])])
    try:
        record = {"method_id": METHOD_ID, "implementation_version": IMPLEMENTATION_VERSION, "review": review.model_dump(mode="json"),
            "classification_file_sha256": hashlib.sha256(original).hexdigest(), "review_input_sha256": hashlib.sha256(review_bytes).hexdigest(),
            "lineage": lineage, "counts": rows, "human_confirmation": "Caller-confirmed; record does not authenticate reviewer identity."}
        review_hash = _digest(record)
        _json(staging/"review.json", {**record, "review_sha256": review_hash})
        columns = ["sample_id", "target", "positive_partitions", "total_partitions", "partition_volume_nl", "dilution_factor"]
        with (staging/"reviewed_partitions.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        limits = ["Only reviewer-accepted partitions enter the quantitative denominator; exclusions can change apparent occupancy.",
            "Feed reviewed_partitions.csv to the existing digital-pcr partition assay. No new uncertainty formula or automatic constant-reference normalization is introduced.",
            "Existing Poisson/binomial intervals exclude volume, gating, rain exclusion and false-positive uncertainty.",
            "Zero positives does not establish absence/MRD negativity; fully positive wells are saturated.",
            "Manual acceptance does not resolve missing control evidence or prove clinical sensitivity."]
        _json(staging/"summary.json", {"method_id": METHOD_ID, "validation_level": VALIDATION_LEVEL, "review_sha256": review_hash,
            "classification_sha256": review.classification_sha256, "revision": review.revision, "limits": limits})
        (staging/"report.md").write_text("# Reviewed ddPCR partition counts\n\n"+f"Reviewer: {review.reviewer}. Revision: {review.revision}.\n\n"+"\n".join(f"- {x}" for x in limits)+"\n", encoding="utf-8")
        _cancel(cancel_event)
        if classification_path.read_bytes() != original or review_path.read_bytes() != review_bytes or (previous is not None and previous.read_bytes() != previous_bytes):
            raise ValueError("Classification/review changed during handoff; no completed output was published.")
        _json(staging/".complete.json", {"engine": METHOD_ID, "review_sha256": review_hash, "revision": review.revision})
        from .publication import publish_new_directory
        publish_new_directory(staging, output, lambda: _cancel(cancel_event))
        return {"method_id": METHOD_ID, "review_sha256": review_hash, "output_dir": str(output), "artifacts": ["reviewed_partitions.csv", "review.json", "summary.json", "report.md"]}
    except BaseException:
        from .publication import remove_generated_tree
        remove_generated_tree(staging)
        raise
