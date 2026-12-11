"""Exact declared DREAMS numeric/embedding/categorical CPU network in Torch.

GPL-3.0 structural migration; no Keras/TF import or arbitrary H5 deserialization.
H5 test weights stay external and require an explicit hash/rights confirmation.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import shutil
import time
from typing import Any, Literal
from uuid import uuid4

import numpy as np
import pandas as pd
import torch
from torch import nn

from liquidbiopsy_agent.analysis.ctdna_read_error_model import (
    AssayContract, CATEGORICAL_FEATURES, INDEL_LABELS, NUMERIC_FEATURES, SNV_LABELS, _guard,
)

CONTEXT_VOCABULARY = tuple(a + b + c for c in SNV_LABELS for b in SNV_LABELS for a in SNV_LABELS)


@dataclass(frozen=True)
class DreamsSchema:
    numeric: tuple[str, ...]
    categorical: tuple[tuple[str, tuple[Any, ...]], ...]
    embedding_dim: int = 0
    hidden: tuple[int, ...] = (128, 64, 32)
    kind: Literal["snv", "indel"] = "snv"

    def __post_init__(self) -> None:
        catnames = [name for name, _ in self.categorical]
        if self.kind not in ("snv", "indel") or not self.hidden or len(self.hidden) > 8 or any(isinstance(w, bool) or not isinstance(w, int) or not 1 <= w <= 1024 for w in self.hidden):
            raise ValueError("Unsupported DREAMS architecture/hidden width.")
        if self.numeric != tuple(sorted(set(self.numeric))) or set(self.numeric) - NUMERIC_FEATURES or catnames != sorted(set(catnames)) or set(catnames) - CATEGORICAL_FEATURES:
            raise ValueError("Feature-column order must be sorted and supported exactly.")
        for name, vocab in self.categorical:
            if not vocab or len(vocab) > 10000 or len(set(vocab)) != len(vocab) or any(not isinstance(v, (str, int, float)) or isinstance(v, bool) or (isinstance(v, float) and not math.isfinite(v)) for v in vocab):
                raise ValueError("Invalid frozen categorical vocabulary for " + name)
        if not 0 <= self.embedding_dim <= 64 or not self.numeric and not self.categorical and not self.embedding_dim:
            raise ValueError("At least one declared input branch is required.")
        if self.input_width > 20000 or sum(a * b for a, b in zip((self.input_width,) + self.hidden, self.hidden + (len(self.labels),))) > 4_000_000:
            raise ValueError("DREAMS parameter budget exceeded.")

    @property
    def labels(self) -> tuple[str, ...]:
        return SNV_LABELS if self.kind == "snv" else INDEL_LABELS

    @property
    def input_width(self) -> int:
        return len(self.numeric) + self.embedding_dim + sum(len(vocab) for _, vocab in self.categorical)


def fit_schema(training: pd.DataFrame, model_features: tuple[str, ...], *, hidden: tuple[int, ...] = (128, 64, 32),
               ctx3_embed_dim: int = 3, kind: Literal["snv", "indel"] = "snv") -> DreamsSchema:
    if len(model_features) != len(set(model_features)) or set(model_features) - (NUMERIC_FEATURES | CATEGORICAL_FEATURES | {"trinucleotide_ctx"}) or set(model_features) - set(training.columns) or not len(training):
        raise ValueError("Training input features are missing, duplicated or outside the exact DREAMS encoding.")
    categorical = []
    for name in sorted(set(model_features) & CATEGORICAL_FEATURES):
        if training[name].isna().any():
            raise ValueError("Missing categorical training values.")
        values = training[name].tolist()
        if any(isinstance(v, (np.integer,)) for v in values):
            values = [int(v) if isinstance(v, np.integer) else v for v in values]
        if len({type(v) for v in values}) > 1:
            raise ValueError("Mixed categorical types cannot be silently coerced.")
        categorical.append((name, tuple(sorted(set(values)))))
    schema = DreamsSchema(tuple(sorted(set(model_features) & NUMERIC_FEATURES)), tuple(categorical),
                          ctx3_embed_dim if "trinucleotide_ctx" in model_features else 0, hidden, kind)
    encode_features(training, schema)
    return schema


def encode_features(frame: pd.DataFrame, schema: DreamsSchema, *, precision: str = "float32") -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    if precision not in ("float32", "float64") or len(frame) > 1_000_000:
        raise ValueError("Unsupported DREAMS precision/row budget.")
    required = set(schema.numeric) | {name for name, _ in schema.categorical} | ({"trinucleotide_ctx"} if schema.embedding_dim else set())
    if required - set(frame.columns):
        raise ValueError("Network features differ from the frozen schema.")
    dtype = torch.float32 if precision == "float32" else torch.float64
    try:
        numeric = frame[list(schema.numeric)].to_numpy(dtype=np.float64) if schema.numeric else np.empty((len(frame), 0))
    except (ValueError, TypeError) as exc:
        raise ValueError("Numeric model features must be finite measured values.") from exc
    if not np.isfinite(numeric).all():
        raise ValueError("Nonfinite/missing numeric features are not imputed by DREAMS.")
    if precision == "float32" and (np.abs(numeric) > np.finfo(np.float32).max).any():
        raise ValueError("Numeric features overflow the declared float32 precision.")
    cat = []
    for name, vocab in schema.categorical:
        mapping = {v: i for i, v in enumerate(vocab)}
        if frame[name].isna().any() or any(v not in mapping for v in frame[name]):
            raise ValueError("Unknown categorical token for " + name + "; no invented OOV embedding.")
        indices = np.asarray([mapping[v] for v in frame[name]], dtype=int)
        onehot = np.zeros((len(frame), len(vocab)))
        onehot[np.arange(len(frame)), indices] = 1
        cat.append(onehot)
    categorical = np.concatenate(cat, axis=1) if cat else np.empty((len(frame), 0))
    if schema.embedding_dim:
        mapping = {v: i for i, v in enumerate(CONTEXT_VOCABULARY)}
        if any(v not in mapping for v in frame.trinucleotide_ctx):
            raise ValueError("Trinucleotide context must belong to the exact 64 ATCG vocabulary.")
        context = np.asarray([mapping[v] for v in frame.trinucleotide_ctx], dtype=np.int64)
    else:
        context = np.zeros(len(frame), dtype=np.int64)
    return torch.tensor(numeric, dtype=dtype), torch.tensor(context, dtype=torch.long), torch.tensor(categorical, dtype=dtype)


class KerasNumericBatchNorm(nn.Module):
    """Rank2 nonfused Keras2.6 semantics, including population moving variance."""
    def __init__(self, width: int):
        super().__init__()
        self.gamma = nn.Parameter(torch.ones(width))
        self.beta = nn.Parameter(torch.zeros(width))
        self.register_buffer("moving_mean", torch.zeros(width))
        self.register_buffer("moving_variance", torch.ones(width))
        self.epsilon, self.momentum = .001, .99

    def forward(self, values: torch.Tensor) -> torch.Tensor:
        if self.training:
            if not len(values):
                raise ValueError("Empty batch cannot update DREAMS numeric statistics.")
            mean, variance = values.mean(0), values.var(0, unbiased=False)
            with torch.no_grad():
                self.moving_mean.mul_(self.momentum).add_(mean.detach(), alpha=1 - self.momentum)
                self.moving_variance.mul_(self.momentum).add_(variance.detach(), alpha=1 - self.momentum)
        else:
            mean, variance = self.moving_mean, self.moving_variance
        return (values - mean) * torch.rsqrt(variance + self.epsilon) * self.gamma + self.beta


class DreamsNet(nn.Module):
    def __init__(self, schema: DreamsSchema, *, seed: int = 0):
        super().__init__()
        self.schema = schema
        if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**32:
            raise ValueError("Explicit bounded random seed required.")
        # Constructor defaults must not perturb the application's global Torch RNG.
        with torch.random.fork_rng(devices=[]):
            torch.manual_seed(seed)
            self.numeric_bn = KerasNumericBatchNorm(len(schema.numeric)) if schema.numeric else None
            self.embedding = nn.Embedding(64, schema.embedding_dim) if schema.embedding_dim else None
            widths = (schema.input_width,) + schema.hidden + (len(schema.labels),)
            self.layers = nn.ModuleList(nn.Linear(a, b) for a, b in zip(widths[:-1], widths[1:], strict=True))
            for layer in self.layers:
                nn.init.xavier_uniform_(layer.weight)
                nn.init.zeros_(layer.bias)
            if self.embedding is not None:
                nn.init.constant_(self.embedding.weight, .01)

    def forward(self, numeric: torch.Tensor, context: torch.Tensor, categorical: torch.Tensor, *, trace: bool = False):
        parts, traces = [], {}
        if self.numeric_bn is not None:
            values = self.numeric_bn(numeric)
            parts.append(values)
            traces["numeric_bn"] = values
        if self.embedding is not None:
            values = self.embedding(context)
            parts.append(values)
            traces["context_embedding"] = values
        if self.schema.categorical:
            parts.append(categorical)
            traces["categorical"] = categorical
        values = torch.cat(parts, 1)
        traces["encoded_input"] = values
        for i, layer in enumerate(self.layers):
            values = layer(values)
            if i < len(self.layers) - 1:
                values = torch.relu(values)
                traces[f"hidden_{i + 1}"] = values
        traces["logits"] = values
        traces["probabilities"] = torch.softmax(values, 1)
        return traces if trace else values


def dreams_loss(logits: torch.Tensor, labels: torch.Tensor, network: DreamsNet, l2_reg: float = 0) -> torch.Tensor:
    if logits.ndim != 2 or logits.shape != (len(labels), len(network.schema.labels)) or labels.dtype != torch.long or not len(labels) or (labels < 0).any() or (labels >= logits.shape[1]).any() or not 0 <= l2_reg < 1:
        raise ValueError("Loss labels, dimensions or hidden-kernel L2 are invalid.")
    loss = nn.functional.cross_entropy(logits, labels, reduction="mean")
    if l2_reg:
        loss = loss + l2_reg * sum(layer.weight.square().sum() for layer in network.layers[:-1])
    return loss


class KerasAdam:
    """Epsilon-hat in sqrt(v)+epsilon before bias correction, unlike TorchAdam."""
    def __init__(self, parameters: Any, *, lr: float, epsilon: float = 1e-7, beta1: float = .9, beta2: float = .999):
        if not 0 < lr < 1 or not 0 < epsilon < 1 or not 0 < beta1 < 1 or not 0 < beta2 < 1:
            raise ValueError("Invalid Keras-compatible Adam parameters.")
        self.parameters = list(parameters)
        self.m = [torch.zeros_like(p) for p in self.parameters]
        self.v = [torch.zeros_like(p) for p in self.parameters]
        self.lr, self.epsilon, self.beta1, self.beta2, self.iterations = lr, epsilon, beta1, beta2, 0

    def zero_grad(self) -> None:
        for parameter in self.parameters:
            parameter.grad = None

    def step(self) -> None:
        self.iterations += 1
        scale = self.lr * math.sqrt(1 - self.beta2 ** self.iterations) / (1 - self.beta1 ** self.iterations)
        with torch.no_grad():
            for parameter, m, v in zip(self.parameters, self.m, self.v, strict=True):
                if parameter.grad is None:
                    continue
                gradient = parameter.grad
                if not torch.isfinite(gradient).all():
                    raise ValueError("Nonfinite DREAMS training gradient; no completed model.")
                m.mul_(self.beta1).add_(gradient, alpha=1 - self.beta1)
                v.mul_(self.beta2).addcmul_(gradient, gradient, value=1 - self.beta2)
                parameter.addcdiv_(m, v.sqrt().add(self.epsilon), value=-scale)


@dataclass
class DreamsModel:
    network: DreamsNet
    assay: AssayContract | None = None
    weights_sha256: str | None = None
    source_scope: str = "independent_training_V1"
    training_patient_ids: frozenset[str] = frozenset()
    training_molecule_ids: frozenset[str] = frozenset()
    calibration_beta: float | None = None

    @property
    def kind(self) -> str:
        return self.network.schema.kind

    def predict(self, frame: pd.DataFrame, *, batch_size: int = 4096, timeout_seconds: float = 60, cancel_event: Any = None,
                return_trace: bool = False) -> np.ndarray | dict[str, np.ndarray]:
        if not 1 <= batch_size <= 65536 or not 0 < timeout_seconds <= 3600:
            raise ValueError("Invalid DREAMS prediction resource budget.")
        deadline, results = time.monotonic() + timeout_seconds, {}
        dtype = next(self.network.parameters()).dtype
        precision = "float64" if dtype == torch.float64 else "float32"
        batch_size = min(batch_size, max(1, 1_000_000 // max(self.network.schema.input_width, *self.network.schema.hidden)))
        self.network.eval()
        with torch.no_grad():
            for begin in range(0, len(frame), batch_size):
                _guard(cancel_event, deadline)
                tensors = encode_features(frame.iloc[begin:begin + batch_size], self.network.schema, precision=precision)
                trace = self.network(*tensors, trace=True)
                if not torch.isfinite(trace["logits"]).all() or not torch.isfinite(trace["probabilities"]).all():
                    raise ValueError("Nonfinite network inference; no probabilities were published.")
                for key, tensor in trace.items():
                    if return_trace or key == "probabilities":
                        results.setdefault(key, []).append(tensor.cpu().numpy().copy())
        _guard(cancel_event, deadline)
        if not len(frame):
            return {} if return_trace else np.empty((0, len(self.network.schema.labels)))
        joined = {key: np.concatenate(values) for key, values in results.items()}
        return joined if return_trace else joined["probabilities"]


def labels_for_observations(observations: list[str], kind: str) -> torch.Tensor:
    labels = SNV_LABELS if kind == "snv" else INDEL_LABELS if kind == "indel" else ()
    obs = ["ATCG" if kind == "indel" and value in SNV_LABELS else value for value in observations]
    if not labels or any(value not in labels for value in obs):
        raise ValueError("Observed labels do not match the explicit SNV/indel class mapping.")
    return torch.tensor([labels.index(value) for value in obs], dtype=torch.long)


@dataclass
class TrainingResult:
    model: DreamsModel
    history: list[dict[str, float]]
    epochs_completed: int
    stopped_early: bool
    split_receipt: dict[str, Any]


def train_dreams(training: pd.DataFrame, validation: pd.DataFrame, *, model_features: tuple[str, ...], assay: AssayContract,
                 hidden: tuple[int, ...] = (128, 64, 32), ctx3_embed_dim: int = 3, kind: Literal["snv", "indel"] = "snv",
                 lr: float = .001, batch_size: int = 1024, epochs: int = 100, l2_reg: float = 0,
                 min_delta: float = 0, patience: int = 0, seed: int = 0,
                 timeout_seconds: float = 300, cancel_event: Any = None) -> TrainingResult:
    """Explicit patient holdout; training-only vocab/BN; no read-level leakage.

    Background/variant exclusions are caller-recorded boolean attestations, not
    inferred from allele balance. Validation never changes preprocessing state.
    """
    required = {"patient_id", "molecule_id", "ref", "obs", "role", "is_background", "known_variants_excluded"}
    if required - set(training.columns) or required - set(validation.columns) or not len(training) or not len(validation):
        raise ValueError("Training requires explicit nonempty background train/validation patient+molecule splits.")
    for data, role in ((training, "train"), (validation, "validation")):
        if not (data.role == role).all() or data.patient_id.isna().any() or data.molecule_id.isna().any() or any(not isinstance(v, str) or not v for column in ("patient_id", "molecule_id") for v in data[column]):
            raise ValueError("Patient/molecule identity or split role is invalid.")
        if not data.is_background.map(lambda v: isinstance(v, (bool, np.bool_)) and bool(v)).all() or not data.known_variants_excluded.map(lambda v: isinstance(v, (bool, np.bool_)) and bool(v)).all():
            raise ValueError("Background and tumor/germline/CHIP exclusion attestations are required.")
        if not data.ref.isin(SNV_LABELS).all():
            raise ValueError("Explicit reference bases must be A/T/C/G even when ref is not a neural input.")
        labels_for_observations(data.obs.tolist(), kind)
    train_patients, valid_patients = set(training.patient_id), set(validation.patient_id)
    train_molecules, valid_molecules = set(training.molecule_id), set(validation.molecule_id)
    if train_patients & valid_patients or train_molecules & valid_molecules:
        raise ValueError("Patient or molecule leakage across training/validation.")
    errors = training.obs.ne(training.ref) if kind == "snv" else training.obs.isin(("I", "D"))
    if not errors.any() or errors.all():
        raise ValueError("Background training requires observed error and matching examples; no error labels are invented.")
    if len(training) + len(validation) > 1_000_000 or not 1 <= batch_size <= 65536 or not 1 <= epochs <= 5000 or not 0 <= min_delta < 1 or not 0 <= patience <= 1000 or not 0 < timeout_seconds <= 3600:
        raise ValueError("DREAMS training exceeds its explicit CPU/memory budget.")
    if assay.umi_convention == "no_umi" and set(model_features) & {"umi_count", "umi_errors"}:
        raise ValueError("No-UMI assay cannot fabricate family-count features.")
    deadline = time.monotonic() + timeout_seconds
    _guard(cancel_event, deadline)
    schema = fit_schema(training, model_features, hidden=hidden, ctx3_embed_dim=ctx3_embed_dim, kind=kind)
    if (len(training) + len(validation)) * schema.input_width > 10_000_000 or batch_size * max(schema.input_width, *schema.hidden) > 4_000_000:
        raise ValueError("Encoded DREAMS input/activation matrix exceeds the bounded CPU memory budget.")
    network = DreamsNet(schema, seed=seed)
    train_tensors, val_tensors = encode_features(training, schema), encode_features(validation, schema)
    train_labels, val_labels = labels_for_observations(training.obs.tolist(), kind), labels_for_observations(validation.obs.tolist(), kind)
    optimizer = KerasAdam(network.parameters(), lr=lr)
    rng, history, best, best_state, wait, stopped = np.random.default_rng(seed), [], float("inf"), None, 0, False
    previous_threads = torch.get_num_threads()
    try:
        torch.set_num_threads(1)
        for epoch in range(epochs):
            network.train()
            total_loss, total_rows = 0.0, 0
            permutation = rng.permutation(len(training))
            for begin in range(0, len(training), batch_size):
                indices = permutation[begin:begin + batch_size]
                _guard(cancel_event, deadline)
                batch = torch.tensor(indices, dtype=torch.long)
                optimizer.zero_grad()
                logits = network(*(tensor[batch] for tensor in train_tensors))
                loss = dreams_loss(logits, train_labels[batch], network, l2_reg)
                if not torch.isfinite(loss):
                    raise ValueError("Nonfinite DREAMS training loss.")
                loss.backward()
                optimizer.step()
                total_loss += float(loss.detach()) * len(indices)
                total_rows += len(indices)
            network.eval()
            validation_loss, validation_rows = 0.0, 0
            with torch.no_grad():
                for begin in range(0, len(validation), batch_size):
                    _guard(cancel_event, deadline)
                    sl = slice(begin, begin + batch_size)
                    loss = dreams_loss(network(*(tensor[sl] for tensor in val_tensors)), val_labels[sl], network, l2_reg)
                    if not torch.isfinite(loss):
                        raise ValueError("Nonfinite DREAMS held-out loss; no completed model.")
                    validation_loss += float(loss) * len(val_labels[sl])
                    validation_rows += len(val_labels[sl])
            val = validation_loss / validation_rows
            history.append({"epoch": epoch + 1, "loss": total_loss / total_rows, "val_loss": val})
            if min_delta > 0:
                wait += 1
                if val < best - min_delta:
                    best, wait = val, 0
                    best_state = {key: value.detach().clone() for key, value in network.state_dict().items()}
                if wait >= patience:
                    stopped = True
                    break
        if stopped and best_state is not None:
            network.load_state_dict(best_state)
    finally:
        torch.set_num_threads(previous_threads)
    _guard(cancel_event, deadline)
    model = DreamsModel(network, assay, source_scope="source_architecture_independent_training_V1",
                        training_patient_ids=frozenset(train_patients), training_molecule_ids=frozenset(train_molecules))
    receipt = {"train_patients": sorted(train_patients), "validation_patients": sorted(valid_patients), "train_rows": len(training), "validation_rows": len(validation),
               "seed": seed, "patient_holdout": True, "vocabulary_scope": "training_only", "numeric_statistics_scope": "training_only",
               "optimizer": "Keras2.6 epsilon-hat Adam equations", "precision": "float32", "device": "cpu",
               "deviations": ["Explicit patient/molecule split replaces source read-level validation_split.",
                              "Local NumPy seeded sampling and Torch Glorot RNG differ from R/TensorFlow random streams."]}
    return TrainingResult(model, history, len(history), stopped, receipt)


def save_dreams_model(model: DreamsModel, directory: str | Path) -> dict[str, str]:
    """New atomic model snapshot, numeric NPZ only, never pickle/torch.load.

    Author external test weights are not repackaged by this API. Original source
    provenance and resource-specific permissions remain external.
    """
    if model.assay is None or model.source_scope.startswith("author_public"):
        raise ValueError("Only independently trained registered assay models may be persisted here.")
    if model.calibration_beta is not None and (not math.isfinite(model.calibration_beta) or model.calibration_beta <= 0):
        raise ValueError("Persisted beta must be a positive explicit sampling ratio.")
    directory = Path(directory)
    if directory.exists() or directory.is_symlink():
        raise FileExistsError("DREAMS model output exists; previous models are not overwritten.")
    directory.parent.mkdir(parents=True, exist_ok=True)
    staging = directory.with_name("." + directory.name + ".staging-" + uuid4().hex)
    staging.mkdir()
    try:
        arrays = {key: value.detach().cpu().numpy().copy() for key, value in model.network.state_dict().items()}
        np.savez(staging / "weights.npz", **arrays)
        digest = hashlib.sha256((staging / "weights.npz").read_bytes()).hexdigest()
        from dataclasses import asdict
        schema = model.network.schema
        metadata = {"version": 1, "implementation": "dreams_cpu_source_architecture", "schema": asdict(schema),
                    "assay": asdict(model.assay), "source_scope": model.source_scope, "source_weights_sha256": model.weights_sha256,
                    "training_patient_ids": sorted(model.training_patient_ids), "training_molecule_ids": sorted(model.training_molecule_ids),
                    "calibration_beta": model.calibration_beta, "precision": str(next(model.network.parameters()).dtype).split(".")[-1],
                    "weights_sha256": digest, "validation_level": "V1", "clinical_validation": False}
        (staging / "model.json").write_text(json.dumps(metadata, indent=2, allow_nan=False) + "\n")
        staging.rename(directory)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return {"model_json": str(directory / "model.json"), "weights_npz": str(directory / "weights.npz"), "weights_sha256": digest}


def load_dreams_model(directory: str | Path) -> DreamsModel:
    """Validate bounded numeric snapshot with allow_pickle=False and exact keys."""
    directory = Path(directory)
    metadata_path, weights_path = directory / "model.json", directory / "weights.npz"
    if directory.is_symlink() or metadata_path.is_symlink() or weights_path.is_symlink() or not metadata_path.is_file() or not weights_path.is_file() or not 0 < metadata_path.stat().st_size <= 4 * 1024**2 or not 0 < weights_path.stat().st_size <= 64 * 1024**2:
        raise ValueError("Model snapshot metadata/weights exceed regular-file budgets.")
    text, payload = metadata_path.read_bytes(), weights_path.read_bytes()
    meta = json.loads(text)
    if meta.get("version") != 1 or meta.get("implementation") != "dreams_cpu_source_architecture" or meta.get("clinical_validation") is not False or meta.get("validation_level") != "V1" or hashlib.sha256(payload).hexdigest() != meta.get("weights_sha256"):
        raise ValueError("Model snapshot version/hash/validation contract is invalid.")
    raw = meta["schema"]
    schema = DreamsSchema(tuple(raw["numeric"]), tuple((name, tuple(vocab)) for name, vocab in raw["categorical"]),
                          raw["embedding_dim"], tuple(raw["hidden"]), raw["kind"])
    assay = AssayContract(**meta["assay"])
    if meta["precision"] not in ("float32", "float64") or not isinstance(meta.get("source_scope"), str) or meta["source_scope"].startswith("author_public"):
        raise ValueError("Snapshot source/precision is unsupported.")
    beta = meta.get("calibration_beta")
    if beta is not None and (not isinstance(beta, (int, float)) or not math.isfinite(beta) or beta <= 0):
        raise ValueError("Snapshot beta is invalid.")
    for field in ("training_patient_ids", "training_molecule_ids"):
        ids = meta[field]
        if not isinstance(ids, list) or len(ids) > 1_000_000 or any(not isinstance(v, str) or not v for v in ids) or len(set(ids)) != len(ids):
            raise ValueError("Snapshot training identity metadata is invalid.")
    network = DreamsNet(schema).to(dtype=torch.float64 if meta["precision"] == "float64" else torch.float32)
    import zipfile
    with zipfile.ZipFile(weights_path) as archive:
        entries = archive.infolist()
        if len(entries) != len(network.state_dict()) or sum(entry.file_size for entry in entries) > 64 * 1024**2 or len({entry.filename for entry in entries}) != len(entries):
            raise ValueError("Compressed numeric model exceeds expanded-file budget.")
        expected_entries = {key + ".npy": target for key, target in network.state_dict().items()}
        if {entry.filename for entry in entries} != set(expected_entries):
            raise ValueError("Compressed numeric model has undeclared entries.")
        for entry in entries:
            with archive.open(entry) as stream:
                version = np.lib.format.read_magic(stream)
                if version == (1, 0):
                    shape, fortran, dtype = np.lib.format.read_array_header_1_0(stream, max_header_size=10000)
                elif version == (2, 0):
                    shape, fortran, dtype = np.lib.format.read_array_header_2_0(stream, max_header_size=10000)
                else:
                    raise ValueError("Unknown NPY header version.")
                target = expected_entries[entry.filename]
                if shape != tuple(target.shape) or fortran or dtype.kind != "f" or dtype.itemsize not in (4, 8) or entry.file_size - stream.tell() != target.numel() * dtype.itemsize:
                    raise ValueError("NPY declared dimensions/payload size differ from the bounded model.")
    state = {}
    with np.load(weights_path, allow_pickle=False) as arrays:
        if set(arrays.files) != set(network.state_dict()):
            raise ValueError("Snapshot weight keys differ from the declared network.")
        for key, target in network.state_dict().items():
            value = arrays[key]
            if value.shape != tuple(target.shape) or value.dtype.kind != "f" or not np.isfinite(value).all() or ("moving_variance" in key and (value < 0).any()):
                raise ValueError("Snapshot weight dimensions/values are invalid.")
            state[key] = torch.tensor(value.copy(), dtype=target.dtype)
    if metadata_path.read_bytes() != text or weights_path.read_bytes() != payload:
        raise ValueError("Model snapshot changed while validated.")
    network.load_state_dict(state)
    network.eval()
    return DreamsModel(network, assay, meta.get("source_weights_sha256"), meta["source_scope"],
                        frozenset(meta["training_patient_ids"]), frozenset(meta["training_molecule_ids"]), beta)


def read_dreams_h5(path: str | Path, *, expected_sha256: str, research_permission_confirmed: bool = False) -> DreamsModel:
    """Known categorical test-network H5 only; no optimizer-state resume claim.

    Full numeric/embedding H5 transfer needs an additional audited serialized
    architecture and original oracle; training those branches is supported.
    """
    import h5py
    if not research_permission_confirmed:
        raise PermissionError("External DREAMS test weights need resource-specific research permission.")
    path = Path(path)
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 16 * 1024**2 or len(expected_sha256) != 64:
        raise ValueError("H5 source exceeds the regular-file/hash budget.")
    before = path.read_bytes()
    digest = hashlib.sha256(before).hexdigest()
    if digest != expected_sha256:
        raise ValueError("DREAMS weights differ from their pinned SHA256.")
    with h5py.File(path, "r") as h5:
        seen, entries = set(), [0]
        def verify(group: Any, depth: int = 0) -> None:
            address = h5py.h5o.get_info(group.id).addr
            if address in seen or depth > 12:
                raise ValueError("Cyclic/aliased or too deeply nested H5 groups are prohibited.")
            seen.add(address)
            for name in group:
                entries[0] += 1
                if entries[0] > 1000:
                    raise ValueError("H5 object budget exceeded.")
                link = group.get(name, getlink=True)
                if not isinstance(link, h5py.HardLink):
                    raise ValueError("H5 soft/external links are prohibited.")
                value = group[name]
                if isinstance(value, h5py.Group):
                    verify(value, depth + 1)
                elif value.is_virtual or value.external or value.size > 4_000_000 or value.dtype.kind not in "fi":
                    raise ValueError("Unsupported or external H5 weight dataset.")
        verify(h5)
        raw = h5.attrs.get("model_config")
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        if not isinstance(raw, str) or len(raw) > 128000:
            raise ValueError("Missing/bounded model configuration required.")
        config = json.loads(raw)
        if config.get("class_name") != "Functional":
            raise ValueError("Only exact Functional DREAMS test networks are supported.")
        layers = config["config"]["layers"]
        if not 3 <= len(layers) <= 16 or any(layer["class_name"] not in ("InputLayer", "DenseFeatures", "Dense") for layer in layers):
            raise ValueError("Unknown H5 layer; arbitrary Keras objects are never executed.")
        densefeatures = [layer for layer in layers if layer["class_name"] == "DenseFeatures"]
        if len(densefeatures) != 1 or densefeatures[0]["config"]["name"] != "input_categorical":
            raise ValueError("This H5 needs a separately audited numeric/embedding architecture.")
        categorical = []
        for feature in densefeatures[0]["config"]["feature_columns"]:
            if feature["class_name"] != "IndicatorColumn":
                raise ValueError("Only frozen categorical indicator columns are permitted.")
            column = feature["config"]["categorical_column"]
            if column["class_name"] != "VocabularyListCategoricalColumn":
                raise ValueError("Unknown categorical encoding in H5.")
            details = column["config"]
            if details.get("num_oov_buckets", 0) != 0 or details.get("default_value", -1) != -1:
                raise ValueError("Unverified H5 OOV encoding.")
            categorical.append((details["key"], tuple(details["vocabulary_list"])))
        categorical = tuple(sorted(categorical))
        if categorical not in ((("ref", ("A", "C", "G", "T")),),
                               (("ref", ("A", "C", "G", "T")), ("strand", ("fwd", "rev")))):
            raise ValueError("H5 categorical vocabulary is outside the two audited public test architectures.")
        inputs = [layer for layer in layers if layer["class_name"] == "InputLayer"]
        if len(inputs) != len(categorical) or {layer["config"]["name"] for layer in inputs} != {name for name, _ in categorical} or any(layer["config"]["batch_input_shape"] != [None] or layer["config"]["dtype"] != "string" or layer["config"].get("sparse") or layer["config"].get("ragged") or layer.get("inbound_nodes") != [] for layer in inputs):
            raise ValueError("H5 input identities/shapes disagree with the frozen encoding.")
        names = [name for name, _ in categorical]
        expected_inputs = {name: [name, 0, 0] for name in names}
        expected_connections = [{name: [name, 0, 0, {}] for name in names}]
        if config["config"].get("input_layers") != expected_inputs or config["config"].get("output_layers") != [["output", 0, 0]] or densefeatures[0].get("inbound_nodes") != expected_connections:
            raise ValueError("H5 feature-input/output graph is not the audited topology.")
        dense = [layer for layer in layers if layer["class_name"] == "Dense"]
        if len(dense) != 4 or [layer["config"]["units"] for layer in dense] != [8, 4, 2, 4]:
            raise ValueError("Published SNV H5 has four outputs; it cannot serve as indel weights.")
        for i, layer in enumerate(dense):
            details = layer["config"]
            if details["name"] != (f"hidden_{i + 1}" if i < len(dense) - 1 else "output") or details["activation"] != ("relu" if i < len(dense) - 1 else "softmax") or not details.get("use_bias", True):
                raise ValueError("H5 dense ordering/activation differs from DREAMS.")
        schema = DreamsSchema((), categorical, 0, tuple(layer["config"]["units"] for layer in dense[:-1]), "snv")
        network = DreamsNet(schema)
        with torch.no_grad():
            for layer, target in zip(dense, network.layers, strict=True):
                name = layer["config"]["name"]
                previous = "input_categorical" if name == "hidden_1" else f"hidden_{int(name.split('_')[1]) - 1}" if name.startswith("hidden_") else f"hidden_{len(dense) - 1}"
                if layer.get("inbound_nodes") != [[[previous, 0, 0, {}]]]:
                    raise ValueError("H5 graph is not the audited sequential DREAMS topology.")
                kernel = np.asarray(h5[f"model_weights/{name}/{name}/kernel:0"])
                bias = np.asarray(h5[f"model_weights/{name}/{name}/bias:0"])
                if kernel.dtype != np.float32 or bias.dtype != np.float32 or kernel.shape != (target.in_features, target.out_features) or bias.shape != (target.out_features,) or not np.isfinite(kernel).all() or not np.isfinite(bias).all():
                    raise ValueError("H5 kernel/bias dimensions or values are invalid.")
                target.weight.copy_(torch.tensor(kernel.T.copy(), dtype=torch.float32))
                target.bias.copy_(torch.tensor(bias.copy(), dtype=torch.float32))
    if path.read_bytes() != before:
        raise ValueError("Weights changed while being validated.")
    network.eval()
    return DreamsModel(network, weights_sha256=digest, source_scope="author_public_categorical_SNV_test_weights")
