"""Source-specific GeneLLM CPU inference, not a calibrated cancer diagnosis.

Released resources stay external and are hash/rights checked. The original
last-padded-position pooling and its batch dependence are retained explicitly.
No upstream scripts, callbacks, CUDA operations or pickle loaders are invoked.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import time
from typing import Any

import numpy as np
import torch
from torch.nn import functional as F


SOURCE_DOI = "10.1038/s41467-026-74411-3"
RECORD_ID = "18822017"
MODEL_LABELS = ("healthy", "colorectal", "gastric", "lung", "liver", "pancreatic")
RELEASED_HASHES = {
    "voc.pkl": "f2533744efb8f940f48ff7b5a6d095161dd5bd23d8159eec6ec58b3dcdca8af4",
    "output_model.pt": "c001660f5d41fd06b40c4c67ec92099359474f0efa2222a37512897adec4df9a",
    "kmeans_whole_Centroids.pt": "3c3968b2d8f7d98b0d76e84a113fc21e6ae91dbf04546327e7cf4efab00ffccb",
    "AdversarialTrainingClassifier_ResNet_10_ckpt.pth": "d56a5b068b66beb70155c5f3842f278da10eb5a52ca37e042f42b1eb3c41f8fb",
}


def guard(cancel_event: Any = None, deadline: float | None = None) -> None:
    if cancel_event is not None and cancel_event.is_set(): raise InterruptedError("GeneLLM CPU operation cancelled.")
    if deadline is not None and time.monotonic() > deadline: raise TimeoutError("GeneLLM CPU wall-clock budget exceeded.")


@dataclass(frozen=True)
class GeneLLMVocabulary:
    word2index: dict[str, int]
    index2word: tuple[str, ...]
    sha256: str

    def tokenize(self, read: str) -> list[int]:
        if not isinstance(read, str) or len(read) > 100_000 or set(read) - set("ACGT"):
            raise ValueError("GeneLLM tokenization requires uppercase A/C/G/T reads without ambiguity.")
        tokens = []
        for offset in range(len(read) - 6):
            word = read[offset:offset + 7]
            if word not in self.word2index: raise ValueError("Unknown 7-mer; source inference terminates rather than inventing an embedding.")
            tokens.append(self.word2index[word])
        return tokens


def load_vocabulary(path: str | Path, *, expected_sha256: str, cancel_event: Any = None, deadline: float | None = None) -> GeneLLMVocabulary:
    from .genellm_serialization import checked_file, inert_pickle
    path = checked_file(path, expected_sha256, 1_000_000, cancel_event=cancel_event, deadline=deadline)
    value = inert_pickle(path.read_bytes())
    if not isinstance(value, dict) or set(value) != {"word2index", "index2word"} or not isinstance(value["word2index"], dict) or not isinstance(value["index2word"], list):
        raise ValueError("Unknown vocabulary structure.")
    mapping, words = value["word2index"], value["index2word"]
    if any(not isinstance(word, str) for word in words) or len(words) != 8196 or len(mapping) != 16388 or words[:4] != ["<PAD>", "<UNK>", "<SOS>", "<EOS>"] or len(set(words)) != len(words):
        raise ValueError("Vocabulary dimensions/special tokens do not match released GeneLLM.")
    for word, index in mapping.items():
        if not isinstance(word, str) or type(index) is not int or not 0 <= index < len(words): raise ValueError("Invalid vocabulary item.")
        if word in words[:4]:
            if words[index] != word: raise ValueError("Special token identity mismatch.")
        elif len(word) != 7 or set(word) - set("ACGT"): raise ValueError("Unreviewed vocabulary token.")
    if any(mapping.get(word) != index for index, word in enumerate(words)): raise ValueError("Forward/reverse vocabulary index mismatch.")
    complement = str.maketrans("ACGT", "TGCA")
    if any(mapping[word] != mapping[word.translate(complement)[::-1]] for word in mapping if len(word) == 7):
        raise ValueError("Released reverse-complement alias mapping is inconsistent.")
    return GeneLLMVocabulary(mapping, tuple(words), expected_sha256)


@dataclass(frozen=True)
class EncoderConfig:
    vocab_size: int = 8196
    context_length: int = 1024
    width: int = 768
    heads: int = 12
    layers: int = 12

    def __post_init__(self):
        if any(type(v) is not int or v < 1 for v in (self.vocab_size, self.context_length, self.width, self.heads, self.layers)) or self.width % self.heads or self.context_length > 1024 or self.width > 768 or self.layers > 12 or self.vocab_size > 8196:
            raise ValueError("Invalid or oversized GeneLLM architecture.")


def encoder_shapes(config: EncoderConfig) -> dict[str, tuple[int, ...]]:
    d = config.width
    expected = {"wpe": (config.context_length, d), "wte": (config.vocab_size, d), "ln.g": (d,), "ln.b": (d,)}
    for i in range(config.layers):
        prefix = f"blocks.{i}."
        expected.update({prefix + name: shape for name, shape in {
            "ln_1.g": (d,), "ln_1.b": (d,), "ln_2.g": (d,), "ln_2.b": (d,),
            "attn.conv1d_c_attn.w": (1, d, 3 * d), "attn.conv1d_c_attn.b": (3 * d,),
            "attn.conv1d_c_proj.w": (1, d, d), "attn.conv1d_c_proj.b": (d,),
            "mlp.c_fc.w": (1, d, 4 * d), "mlp.c_fc.b": (4 * d,),
            "mlp.c_proj.w": (1, 4 * d, d), "mlp.c_proj.b": (d,),
        }.items()})
    return expected


def _check_state(state: dict[str, torch.Tensor], expected: dict[str, tuple[int, ...]], *, dtype=torch.float32):
    if not isinstance(state, dict) or set(state) != set(expected): raise ValueError("GeneLLM parameter names do not match source architecture.")
    for key, shape in expected.items():
        tensor = state[key]
        if not isinstance(tensor, torch.Tensor) or tuple(tensor.shape) != shape or tensor.dtype != dtype or tensor.device.type != "cpu":
            raise ValueError("GeneLLM parameter shape/dtype/device mismatch: " + key)


class GeneLLMEncoder:
    """Exact source Conv1D, population LayerNorm, tanh GELU and causal mask.

    Input PAD is an ordinary attended token; pooling uses the final batch-padded
    position, even for shorter reads. Changing that would be a different model.
    """
    def __init__(self, state: dict[str, torch.Tensor], *, config: EncoderConfig = EncoderConfig(), precision: str = "bfloat16"):
        _check_state(state, encoder_shapes(config))
        if precision not in ("float32", "bfloat16"): raise ValueError("CPU precision must be explicitly float32 or bfloat16.")
        self.config, self.precision = config, precision
        dtype = torch.float32 if precision == "float32" else torch.bfloat16
        self.state = {key: tensor.detach().to(dtype=dtype) for key, tensor in state.items()}

    def forward(self, tokens: torch.Tensor, *, return_trace: bool = False, cancel_event: Any = None, deadline: float | None = None):
        c = self.config
        if not isinstance(tokens, torch.Tensor) or tokens.device.type != "cpu" or tokens.dtype != torch.int64 or tokens.ndim != 2 or not 1 <= tokens.shape[0] <= 64 or not 1 <= tokens.shape[1] <= c.context_length or (tokens < 0).any() or (tokens >= c.vocab_size).any():
            raise ValueError("Invalid bounded CPU token batch.")
        b, length = tokens.shape
        if b * c.heads * length * length > 32_000_000 or return_trace and b * length * c.width * (c.layers + 2) > 8_000_000:
            raise ValueError("Attention/trace allocation exceeds CPU budget.")
        guard(cancel_event, deadline)
        s, trace = self.state, {}

        def norm(x, prefix):
            mean = x.mean(-1, keepdim=True)
            variance = (x - mean).square().mean(-1, keepdim=True)
            return (x - mean) * torch.rsqrt(variance + 1e-5) * s[prefix + ".g"] + s[prefix + ".b"]

        def conv(x, prefix): return x.reshape(-1, x.shape[-1]).matmul(s[prefix + ".w"].reshape(x.shape[-1], -1)).add(s[prefix + ".b"]).reshape(b, length, -1)

        with torch.no_grad():
            x = F.embedding(tokens, s["wte"]) + F.embedding(torch.arange(length), s["wpe"])
            if return_trace: trace["embedding"] = x.clone()
            mask = torch.arange(length)[:, None] >= torch.arange(length)[None, :]
            mask = mask.to(dtype=x.dtype)[None, None, :, :]
            for i in range(c.layers):
                guard(cancel_event, deadline); p = f"blocks.{i}."
                qkv = conv(norm(x, p + "ln_1"), p + "attn.conv1d_c_attn")
                q, k, v = (part.reshape(b, length, c.heads, c.width // c.heads).transpose(1, 2) for part in qkv.chunk(3, -1))
                weights = q.matmul(k.transpose(-2, -1)) / np.sqrt(c.width // c.heads)
                weights = weights * mask - torch.tensor(1e10, dtype=x.dtype) * (1 - mask)
                attended = weights.softmax(-1).matmul(v).transpose(1, 2).reshape(b, length, c.width)
                x = x + conv(attended, p + "attn.conv1d_c_proj")
                hidden = conv(norm(x, p + "ln_2"), p + "mlp.c_fc")
                hidden = .5 * hidden * (1 + torch.tanh(np.sqrt(2 / np.pi) * (hidden + .044715 * hidden.pow(3))))
                x = x + conv(hidden, p + "mlp.c_proj")
                if not torch.isfinite(x).all(): raise ValueError("Nonfinite source-specific encoder output.")
                if return_trace: trace[f"block_{i}"] = x.clone()
            x = norm(x, "ln")
            pooled = x[:, -1, :].clone()
            if not torch.isfinite(pooled).all(): raise ValueError("Nonfinite pooled read representation.")
            guard(cancel_event, deadline)
            if return_trace:
                trace["normalized"] = x.clone(); trace["pooled"] = pooled
                return trace
            return pooled


def create_token_batch(tokenized: list[list[int]], vocabulary: GeneLLMVocabulary) -> tuple[torch.Tensor, dict[str, Any]]:
    if not tokenized or len(tokenized) > 64 or any(not row or any(type(i) is not int or not 4 <= i < 8196 for i in row) for row in tokenized):
        raise ValueError("Token batch must contain nonempty source 7-mer sequences.")
    truncated = [row[:1000] for row in tokenized]
    length = max(len(row) + 1 for row in truncated)
    tokens = [[vocabulary.word2index["<SOS>"]] + row + [vocabulary.word2index["<PAD>"]] * (length - len(row) - 1) for row in truncated]
    return torch.tensor(tokens, dtype=torch.int64), {"batch_padded_length": length, "input_includes_sos": True, "input_includes_eos": False,
                                                   "truncated_reads": sum(len(row) > 1000 for row in tokenized), "pooling": "last_batch_padded_position_no_padding_mask"}


def classifier_shapes(input_size: int = 1994, hidden: int = 500, estimators: int = 10) -> dict[str, tuple[int, ...]]:
    if input_size != 1994 or hidden != 500 or estimators != 10: raise ValueError("Only released classifier architecture is accepted.")
    expected = {}
    for e in range(estimators):
        root = f"estimators_.{e}."
        for i in range(7):
            d = input_size if i == 0 else hidden; p = root + f"resnets.{i}."
            expected.update({p + name: shape for name, shape in {"x2z.weight": (hidden, d), "x2z.bias": (hidden,), "z2z.weight": (hidden, hidden), "z2z.bias": (hidden,), "layer_norm.weight": (d,), "layer_norm.bias": (d,)}.items()})
            if i == 0: expected.update({p + "trans.weight": (hidden, d), p + "trans.bias": (hidden,)})
        expected.update({root + "fc.weight": (6, hidden), root + "fc.bias": (6,)})
        # Serialized but never used by ResNet.build/forward. Verify, do not pretend used.
        for layer in range(3):
            p = root + f"transformer_encoder.layers.{layer}."
            expected.update({p + name: shape for name, shape in {
                "self_attn.in_proj_weight": (384, 128), "self_attn.in_proj_bias": (384,),
                "self_attn.out_proj.weight": (128, 128), "self_attn.out_proj.bias": (128,),
                "linear1.weight": (2048, 128), "linear1.bias": (2048,),
                "linear2.weight": (128, 2048), "linear2.bias": (128,),
                "norm1.weight": (128,), "norm1.bias": (128,), "norm2.weight": (128,), "norm2.bias": (128,),
            }.items()})
    return expected


class GeneLLMClassifier:
    def __init__(self, state: dict[str, torch.Tensor]):
        _check_state(state, classifier_shapes())
        self.active = {key: tensor.detach() for key, tensor in state.items() if ".transformer_encoder." not in key}
        self.unused_parameter_tensors = len(state) - len(self.active)

    def forward(self, normalized_occupancy: torch.Tensor, *, return_trace: bool = False, cancel_event: Any = None, deadline: float | None = None):
        if normalized_occupancy.shape != (1994,) or normalized_occupancy.dtype != torch.float32 or not torch.isfinite(normalized_occupancy).all() or (normalized_occupancy < 0).any() or (normalized_occupancy > 1).any():
            raise ValueError("Classifier requires one finite minmax occupancy vector of 1994 active clusters.")
        logits, traces = [], []
        with torch.no_grad():
            for e in range(10):
                guard(cancel_event, deadline); x = normalized_occupancy; stages = []
                for i in range(7):
                    p = f"estimators_.{e}.resnets.{i}."; s = self.active
                    normalized = F.layer_norm(x, (x.shape[-1],), s[p + "layer_norm.weight"], s[p + "layer_norm.bias"], eps=1e-5)
                    y = F.linear(normalized, s[p + "x2z.weight"], s[p + "x2z.bias"])
                    z = F.linear(y.tanh() if i % 2 == 0 else y.relu(), s[p + "z2z.weight"], s[p + "z2z.bias"])
                    # Dropout .1 is disabled in source eval mode.
                    x = z + (F.linear(x, s[p + "trans.weight"], s[p + "trans.bias"]) if i == 0 else x)
                    if return_trace: stages.append(x.clone())
                p = f"estimators_.{e}.fc."
                value = F.linear(x, self.active[p + "weight"], self.active[p + "bias"])
                if not torch.isfinite(value).all(): raise ValueError("Nonfinite source classifier logits.")
                logits.append(value); traces.append(stages)
            logits = torch.stack(logits); distributions = logits.softmax(-1); scores = distributions.mean(0)
            guard(cancel_event, deadline)
            return {"residual_stages": traces, "estimator_logits": logits, "estimator_scores": distributions, "mean_scores": scores} if return_trace else scores


@dataclass
class GeneLLMResources:
    vocabulary: GeneLLMVocabulary
    encoder: GeneLLMEncoder
    centroids: torch.Tensor
    active_cluster_ids: tuple[int, ...]
    classifier: GeneLLMClassifier
    receipt: dict[str, Any]


def load_released_resources(directory: str | Path, *, research_permission_confirmed: bool = False, precision: str = "bfloat16",
                            timeout_seconds: float = 300, cancel_event: Any = None) -> GeneLLMResources:
    if not research_permission_confirmed: raise PermissionError("External released resources need explicit local research-use permission.")
    if not 0 < timeout_seconds <= 3600: raise ValueError("Invalid resource-load deadline.")
    directory = Path(directory)
    if directory.is_symlink() or not directory.is_dir(): raise ValueError("Resource root must be a nonsymlink directory.")
    deadline = time.monotonic() + timeout_seconds
    from .genellm_serialization import load_tensor_archive
    vocabulary = load_vocabulary(directory / "voc.pkl", expected_sha256=RELEASED_HASHES["voc.pkl"], cancel_event=cancel_event, deadline=deadline)
    state = load_tensor_archive(directory / "output_model.pt", expected_sha256=RELEASED_HASHES["output_model.pt"], cancel_event=cancel_event, deadline=deadline)
    encoder = GeneLLMEncoder(state, precision=precision); del state
    centroid_state = load_tensor_archive(directory / "kmeans_whole_Centroids.pt", expected_sha256=RELEASED_HASHES["kmeans_whole_Centroids.pt"], cancel_event=cancel_event, deadline=deadline)
    if set(centroid_state) != {"cluster_centers", "class_count"} or centroid_state["cluster_centers"].shape != (2000, 768) or centroid_state["cluster_centers"].dtype != torch.bfloat16 or centroid_state["class_count"].shape != (2000, 1) or centroid_state["class_count"].dtype != torch.int64 or (centroid_state["class_count"] < 0).any():
        raise ValueError("Released centroid schema mismatch.")
    ids = tuple(torch.nonzero(centroid_state["class_count"].flatten() > 0).flatten().tolist())
    if len(ids) != 1994: raise ValueError("Released nonempty-centroid count differs from classifier input.")
    centroids = centroid_state["cluster_centers"][list(ids)].float(); del centroid_state
    state = load_tensor_archive(directory / "AdversarialTrainingClassifier_ResNet_10_ckpt.pth", expected_sha256=RELEASED_HASHES["AdversarialTrainingClassifier_ResNet_10_ckpt.pth"], cancel_event=cancel_event, deadline=deadline)
    classifier = GeneLLMClassifier(state); del state
    guard(cancel_event, deadline)
    receipt = {"source_record": RECORD_ID, "source_doi": SOURCE_DOI, "hashes": dict(RELEASED_HASHES), "device": "cpu", "encoder_precision": precision,
               "encoder_parameter_tensors": 148, "classifier_parameter_tensors_checked": 820, "classifier_parameter_tensors_used": len(classifier.active),
               "classifier_unused_transformer_tensors": classifier.unused_parameter_tensors, "active_cluster_count": len(ids), "calibration_status": "unvalidated_external_assay",
               "clinical_validation": False, "original_full_script_executed": False,
               "source_repairs": ["Original ensemble indexes a Tensor and applies softmax on a nonexistent dimension; explicit per-estimator logits/mean of distributions preserves intended aggregation.",
                                  "CPU distance uses float32 on stored bfloat16 centroid values and quantized read vectors; no claim of CUDA bfloat16 cdist bitwise equality."],
               "resource_redistribution_authorized": False}
    return GeneLLMResources(vocabulary, encoder, centroids, ids, classifier, receipt)


@dataclass(frozen=True)
class GeneLLMRead:
    read_id: str
    sequence: str
    human_mapped: bool
    quality_preprocessed: bool


@dataclass(frozen=True)
class GeneLLMAssay:
    material: str
    species: str
    platform: str
    library_protocol: str
    reference_build: str
    preprocessing: str
    read_orientation: str

    def __post_init__(self):
        if any(not isinstance(v, str) or not v.strip() for v in (self.material, self.species, self.platform, self.library_protocol, self.reference_build, self.preprocessing, self.read_orientation)):
            raise ValueError("GeneLLM needs an explicit assay/preprocessing contract.")
        if self.material != "plasma_cfRNA" or self.species != "human" or self.read_orientation != "stored_read_orientation":
            raise ValueError("Released GeneLLM is limited to human plasma cfRNA reads in stored orientation.")


@dataclass
class GeneLLMResult:
    representation: np.ndarray | None
    normalized_representation: np.ndarray | None
    source_model_scores: dict[str, float] | None
    read_statistics: dict[str, Any]
    receipt: dict[str, Any]
    status: str


def assign_centroids(representations: torch.Tensor, centroids: torch.Tensor, *, cancel_event: Any = None, deadline: float | None = None) -> torch.Tensor:
    if representations.ndim != 2 or centroids.ndim != 2 or representations.shape[1] != centroids.shape[1] or not 1 <= len(representations) <= 64 or not 1 <= len(centroids) <= 2000 or representations.shape[1] > 768 or not torch.isfinite(representations).all() or not torch.isfinite(centroids).all():
        raise ValueError("Invalid bounded nearest-centroid inputs.")
    guard(cancel_event, deadline)
    # Quantized source values converted to CPU float32. No CPU BF16 cdist kernel.
    distances = torch.cdist(representations.float(), centroids.float())
    guard(cancel_event, deadline)
    return distances.argmin(-1)


def normalize_occupancy(counts: torch.Tensor) -> torch.Tensor:
    if counts.ndim != 1 or not len(counts) or counts.dtype not in (torch.int64, torch.float32) or not torch.isfinite(counts).all() or (counts < 0).any():
        raise ValueError("Invalid occupancy counts.")
    values = counts.float(); span = values.max() - values.min()
    if span == 0: raise ValueError("Constant occupancy is unscored; source minmax would divide by zero.")
    return (values - values.min()) / span


def infer_sample(reads: list[GeneLLMRead], resources: GeneLLMResources, *, assay: GeneLLMAssay, max_reads: int = 128,
                 batch_size: int = 16, selection: str = "stored_order_prefix", seed: int = 0,
                 research_scores: bool = False, timeout_seconds: float = 300, cancel_event: Any = None) -> GeneLLMResult:
    """Bounded sample occupancy. Scores require explicit uncalibrated research opt-in.

    A count matrix is not input. Human mapping and quality preprocessing must
    already be attested per read; this encoder does not perform those steps.
    Sequence length, selection order and batch size are part of representation
    identity because the released encoder attends PAD and pools its final slot.
    """
    if not isinstance(assay, GeneLLMAssay) or not isinstance(resources, GeneLLMResources) or type(research_scores) is not bool:
        raise ValueError("Explicit resource and assay contracts are required.")
    if not isinstance(reads, list) or len(reads) > 50_000 or type(max_reads) is not int or not 1 <= max_reads <= 10_000 or type(batch_size) is not int or not 1 <= batch_size <= 64 or type(seed) is not int or not 0 <= seed < 2**32 or not 0 < timeout_seconds <= 3600 or selection not in ("stored_order_prefix", "stable_id_hash"):
        raise ValueError("GeneLLM sampling/CPU budget violation.")
    if any(not isinstance(read, GeneLLMRead) or not isinstance(read.read_id, str) or not 1 <= len(read.read_id) <= 200 or not isinstance(read.sequence, str) or len(read.sequence) > 100_000 or type(read.human_mapped) is not bool or type(read.quality_preprocessed) is not bool for read in reads) or len({read.read_id for read in reads}) != len(reads) or sum(len(read.sequence) for read in reads) > 10_000_000:
        raise ValueError("Reads require unique explicit IDs, bounded sequences and mapping/QC attestations.")
    deadline = time.monotonic() + timeout_seconds
    stats = {"candidate_reads": len(reads), "used_reads": 0, "unmapped": 0, "quality_not_preprocessed": 0, "ambiguous": 0, "short": 0,
             "sampled_out": 0, "truncated_reads": 0, "unknown_7mer": 0}
    eligible = []
    for read in reads:
        guard(cancel_event, deadline)
        if not read.human_mapped: stats["unmapped"] += 1; continue
        if not read.quality_preprocessed: stats["quality_not_preprocessed"] += 1; continue
        if "N" in read.sequence: stats["ambiguous"] += 1; continue
        if set(read.sequence) - set("ACGT"): raise ValueError("Noncanonical/lowercase bases are not silently translated.")
        if len(read.sequence) < 7: stats["short"] += 1; continue
        eligible.append(read)
    if selection == "stable_id_hash":
        import hashlib
        eligible.sort(key=lambda r: (hashlib.sha256(f"{seed}:{r.read_id}".encode()).digest(), r.read_id))
    stats["sampled_out"] = max(0, len(eligible) - max_reads); eligible = eligible[:max_reads]
    metadata = {**resources.receipt, "assay": dict(vars(assay)), "selection": selection, "seed": seed if selection == "stable_id_hash" else None,
                "requested_reads": max_reads, "batch_size": batch_size, "pooling": "last_batch_padded_position_no_padding_mask",
                "orientation": "stored_read_orientation_no_extra_reverse_complement", "sample_identity_depends_on_batch_layout": True,
                "heldout_patient_overlap": "unknown_public_weight_training_ids", "clinical_validation": False,
                "scores_are_disease_probabilities": False, "biomarker_sequences": "not_generated_original_get_seq_uses_fake_random_sequences",
                "ood": {"library_protocol_match": "unverified", "platform_match": "unverified", "reference_preprocessing_match": "unverified", "clinical_transfer": "unvalidated"},
                "source_deviations": ["Empty/short reads are unscored instead of an SOS-only biological read.", "Explicit per-read human-mapping/QC attestations replace omitted upstream preprocessing in public inference script."]}
    if not eligible: return GeneLLMResult(None, None, None, stats, metadata, "unscored_no_eligible_reads")
    counts = torch.zeros(len(resources.active_cluster_ids), dtype=torch.int64)
    layouts = []
    previous_threads = torch.get_num_threads()
    try:
        torch.set_num_threads(1)
        for start in range(0, len(eligible), batch_size):
            guard(cancel_event, deadline); batch = eligible[start:start + batch_size]
            try: tokenized = [resources.vocabulary.tokenize(read.sequence) for read in batch]
            except ValueError as exc:
                stats["unknown_7mer"] += 1
                raise ValueError("GeneLLM sample unscored after invalid/unknown tokens; no partial representation.") from exc
            tokens, layout = create_token_batch(tokenized, resources.vocabulary)
            embeddings = resources.encoder.forward(tokens, cancel_event=cancel_event, deadline=deadline)
            assignment = assign_centroids(embeddings, resources.centroids, cancel_event=cancel_event, deadline=deadline)
            counts += torch.bincount(assignment, minlength=len(counts)); stats["used_reads"] += len(batch)
            stats["truncated_reads"] += layout["truncated_reads"]; layouts.append({"reads": len(batch), **layout})
        try: normalized = normalize_occupancy(counts)
        except ValueError:
            metadata["batch_layout"] = layouts
            return GeneLLMResult(counts.numpy().copy(), None, None, stats, metadata, "unscored_constant_occupancy")
        scores = resources.classifier.forward(normalized, cancel_event=cancel_event, deadline=deadline) if research_scores else None
    finally:
        torch.set_num_threads(previous_threads)
    guard(cancel_event, deadline)
    metadata["batch_layout"] = layouts; metadata["classifier_executed"] = research_scores
    metadata["score_scope"] = "unvalidated_author_classifier_research_only" if research_scores else "withheld_pending_assay_calibration"
    return GeneLLMResult(counts.numpy().copy(), normalized.numpy().copy(),
                        dict(zip(MODEL_LABELS, map(float, scores.tolist()), strict=True)) if scores is not None else None,
                        stats, metadata, "research_representation")
