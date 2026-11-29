"""Opt-in CPU inference adapter for the pinned original Exai-1 model.

The original GPL implementation and NC-ND research resources are caller-owned
external inputs. Neither is bundled, downloaded or enabled by this module.
Only the reviewed fixed vocabulary, original float64 backbone and deterministic
inference contract are supported. No classifier, training or clinical score is
exposed. Torch 2.3's vulnerable pickle loader is deliberately never used.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import pickletools
import re
import shutil
import signal
import subprocess
import sys
import time
from typing import Any, Literal
from uuid import uuid4
import zipfile

from pydantic import BaseModel, ConfigDict, Field, model_validator

EXAI_COMMIT = "8d044e5a46d22b0aae128f90d7f96cc7f6d6e7b1"
ARCHITECTURE_SHA256 = "3fa3d271e00aadfa7889e949960bea8d4ba07e64ddc71a83f33f7b506c2e2487"
WEIGHTS_SHA256 = "0a44a6cc45a1058be8f3c6f578adf4de85a4cfd68f9b8b728b71ffe7f56e232c"
ORIGINAL_CODE_HASHES = {
    "LICENSE": "8b1ba204bb69a0ade2bfcf65ef294a920f6bb361b317dba43c7ef29d96332b9b",
    "exai1/dataset/dataset.py": "ec2765a0ba4a12d8424d519f481350d0f49e887824c4650ce6e40ddf3861d5fb",
    "exai1/model/model.py": "ec29e9adbed49aab78ee8abfa9ba6333f808bb393a02d9dcafb48a9ec9ff3388",
    "exai1/losses/losses.py": "0b0c1a9be2f19996f3960eb818e5470997e25948d530c39de376943b3d8a9c77",
    "exai1/utils/utils.py": "7c5bc3499351514e906e405794726ad12278d0d0828cb4c5cf38f573f4b39f5b",
}
FEATURES = tuple(f"EXAI-smRNA-{i:04d}" for i in range(1, 7350))
TOKENS = (
    "categorical_cohort", "categorical_cancer_diagnosis",
    "numerical_cfrna_expression", "categorical_assay_version",
    "categorical_collection_tube_type",
)


class ExaiFile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str = Field(min_length=1, max_length=1024)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class ExaiSample(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    sample_id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,119}$")
    patient_id: str | None = Field(default=None, min_length=1, max_length=120)
    draw_id: str | None = Field(default=None, min_length=1, max_length=120)
    aliquot_id: str | None = Field(default=None, min_length=1, max_length=120)
    factorized_assay_version: int = Field(ge=0, le=12)
    factorized_biofluid: int = Field(ge=0, le=2)
    specimen_type: Literal["plasma", "serum"]
    assay_protocol: str = Field(min_length=1, max_length=200)
    feature_generation_provenance: str = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def consistent_biofluid(self) -> "ExaiSample":
        if (self.factorized_biofluid == 2) != (self.specimen_type == "serum"):
            raise ValueError("Original biofluid code 2 is serum; codes 0/1 are declared plasma tube types.")
        return self


class ExaiLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    max_input_bytes: int = Field(default=100_000_000, ge=1, le=800_000_000)
    max_expanded_bytes: int = Field(default=700_000_000, ge=1, le=2_000_000_000)
    max_samples: int = Field(default=256, ge=1, le=2048)
    batch_size: int = Field(default=8, ge=1, le=32)
    timeout_seconds: int = Field(default=600, ge=1, le=7200)


class ExaiManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal[1]
    method_id: Literal["cfrna_exai"] = "cfrna_exai"
    assay: Literal["cfrna"]
    representation: Literal["exai_smrna_log1p_cpm"]
    molecular_material: Literal["cell_free_RNA"]
    value_scale: Literal["log1p_CPM"]
    normalization: Literal["author_log1p_CPM"]
    feature_namespace: Literal["EXAI-smRNA-v1.0.0"]
    rights_scope: Literal["internal_original_conformity"]
    resource_license: Literal["CC-BY-NC-ND-4.0"]
    code_license: Literal["GPL-3.0-or-later"]
    usage_acknowledgement: Literal["no_default_commercial_use_no_redistribution_no_weight_adaptation"]
    matrix: ExaiFile
    architecture: ExaiFile
    weights: ExaiFile
    feature_order_policy: Literal["exact", "explicit_reorder"] = "exact"
    samples: list[ExaiSample] = Field(min_length=1, max_length=2048)
    limits: ExaiLimits = Field(default_factory=ExaiLimits)

    @model_validator(mode="after")
    def fixed_resource_and_identity(self) -> "ExaiManifest":
        if self.architecture.sha256 != ARCHITECTURE_SHA256 or self.weights.sha256 != WEIGHTS_SHA256:
            raise ValueError("Only the reviewed unchanged Exai-1 v1.0.0 architecture and weights are supported.")
        if len(self.samples) > self.limits.max_samples:
            raise ValueError("Declared samples exceed the input limit.")
        if len({s.sample_id for s in self.samples}) != len(self.samples):
            raise ValueError("Exai sample IDs must be unique.")
        return self


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_manifest(path: str | Path) -> tuple[ExaiManifest, dict[str, Path]]:
    """Validate declarations and paths only; this does not execute a model."""
    path = Path(path).resolve()
    if not path.is_file() or path.stat().st_size > 1_500_000:
        raise ValueError("Exai manifest must be a readable JSON file of at most 1.5 MB.")
    spec = ExaiManifest.model_validate_json(path.read_text())
    files = {}
    for name in ("matrix", "architecture", "weights"):
        rel = Path(getattr(spec, name).path)
        if rel.is_absolute() or ".." in rel.parts:
            raise ValueError("Exai input paths must be relative without '..'.")
        source = (path.parent / rel).resolve()
        if not source.is_relative_to(path.parent) or not source.is_file() or not os.access(source, os.R_OK):
            raise ValueError("Exai inputs must be readable files within the manifest directory.")
        files[name] = source
    if files["matrix"].stat().st_size > spec.limits.max_input_bytes:
        raise ValueError("Exai matrix exceeds the compressed/file byte limit.")
    if files["architecture"].stat().st_size > 200_000 or files["weights"].stat().st_size > 40_000_000:
        raise ValueError("Exai fixed resource exceeds its byte limit.")
    if len(set(files.values())) != 3:
        raise ValueError("Exai source files cannot alias each other.")
    return spec, files


@dataclass(frozen=True)
class _Symbol:
    name: str


@dataclass(frozen=True)
class _Storage:
    key: str
    dtype: str
    count: int


@dataclass(frozen=True)
class _Tensor:
    storage: _Storage
    offset: int
    shape: tuple[int, ...]
    stride: tuple[int, ...]


def _tensor_descriptors(payload: bytes) -> dict[str, _Tensor]:
    """Interpret the small fixed protocol-2 state format without unpickling.

    GLOBAL and REDUCE produce inert descriptors. No imported object, callable,
    constructor, persistent hook or Python pickle implementation is invoked.
    """
    if len(payload) > 1_000_000:
        raise ValueError("Exai tensor descriptor exceeds its byte limit.")
    stack: list[Any] = []
    memo: dict[int, Any] = {}
    marker = object()
    globals_allowed = {
        "torch._utils _rebuild_tensor_v2": _Symbol("tensor"),
        "torch DoubleStorage": _Symbol("float64"),
        "torch LongStorage": _Symbol("int64"),
        "collections OrderedDict": _Symbol("ordered"),
    }

    def take_mark() -> list[Any]:
        if marker not in stack:
            raise ValueError("Invalid Exai tensor descriptor stack.")
        i = len(stack) - 1 - stack[::-1].index(marker)
        values = stack[i + 1:]
        del stack[i:]
        return values

    seen_stop = False
    operations = 0
    try:
        for op, arg, pos in pickletools.genops(payload):
            operations += 1
            if operations > 100_000 or len(stack) > 5000 or len(memo) > 5000:
                raise ValueError("Exai tensor descriptor complexity exceeds its bound.")
            name = op.name
            if name == "PROTO":
                if arg != 2 or pos != 0:
                    raise ValueError("Only reviewed protocol-2 Exai tensor descriptors are supported.")
            elif name == "EMPTY_DICT":
                stack.append({})
            elif name == "MARK":
                stack.append(marker)
            elif name in ("BINUNICODE", "BININT", "BININT1", "BININT2"):
                if isinstance(arg, str) and len(arg) > 1000:
                    raise ValueError("Exai tensor descriptor string exceeds its bound.")
                stack.append(arg)
            elif name == "NEWFALSE":
                stack.append(False)
            elif name == "EMPTY_TUPLE":
                stack.append(())
            elif name == "GLOBAL":
                if arg not in globals_allowed:
                    raise ValueError("Unreviewed executable global in Exai weights.")
                stack.append(globals_allowed[arg])
            elif name in ("BINPUT", "LONG_BINPUT"):
                if not stack or not 0 <= arg < 5000 or arg in memo:
                    raise ValueError("Invalid Exai tensor descriptor memo.")
                memo[arg] = stack[-1]
            elif name in ("BINGET", "LONG_BINGET"):
                stack.append(memo[arg])
            elif name == "TUPLE":
                stack.append(tuple(take_mark()))
            elif name in ("TUPLE1", "TUPLE2"):
                count = int(name[-1]); values = stack[-count:]
                del stack[-count:]; stack.append(tuple(values))
            elif name == "BINPERSID":
                value = stack.pop()
                if (not isinstance(value, tuple) or len(value) != 5 or value[0] != "storage"
                        or value[1] not in (_Symbol("float64"), _Symbol("int64"))
                        or not isinstance(value[2], str) or not re.fullmatch(r"[0-9]{1,4}", value[2])
                        or not isinstance(value[3], str) or not re.fullmatch(r"cpu|cuda:[0-9]+", value[3])
                        or type(value[4]) is not int or not 1 <= value[4] <= 5_000_000):
                    raise ValueError("Unreviewed Exai persistent storage descriptor.")
                stack.append(_Storage(value[2], value[1].name, value[4]))
            elif name == "REDUCE":
                args = stack.pop(); function = stack.pop()
                if function == _Symbol("ordered") and args == ():
                    stack.append({})
                elif function == _Symbol("tensor") and isinstance(args, tuple) and len(args) == 6:
                    storage, offset, shape, stride, requires_grad, hooks = args
                    if (not isinstance(storage, _Storage) or offset != 0 or requires_grad is not False
                            or hooks != {} or not isinstance(shape, tuple) or not isinstance(stride, tuple)
                            or len(shape) != len(stride) or len(shape) > 4
                            or any(type(s) is not int or not 1 <= s <= 100_000 for s in shape)
                            or any(type(s) is not int or s < 1 for s in stride)):
                        raise ValueError("Only contiguous, unhooked original Exai tensors are supported.")
                    expected_stride = []; accumulator = 1
                    for size in reversed(shape):
                        expected_stride.insert(0, accumulator); accumulator *= size
                    if tuple(expected_stride) != stride or accumulator != storage.count:
                        raise ValueError("Exai tensor shape/stride/storage extent mismatch.")
                    stack.append(_Tensor(storage, offset, shape, stride))
                else:
                    raise ValueError("Executable or unreviewed REDUCE in Exai weights.")
            elif name == "SETITEMS":
                pairs = take_mark()
                if not stack or not isinstance(stack[-1], dict) or len(pairs) % 2:
                    raise ValueError("Invalid Exai state dictionary.")
                for i in range(0, len(pairs), 2):
                    key, value = pairs[i:i + 2]
                    if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_.]{1,200}", key) or key in stack[-1] or not isinstance(value, _Tensor):
                        raise ValueError("Exai state has a duplicate/unreviewed parameter.")
                    stack[-1][key] = value
            elif name == "STOP":
                if pos != len(payload) - 1 or len(stack) != 1 or not isinstance(stack[0], dict) or not stack[0]:
                    raise ValueError("Exai state descriptor has trailing or invalid data.")
                seen_stop = True
            else:
                raise ValueError(f"Unsupported Exai tensor descriptor opcode: {name}.")
    except (IndexError, KeyError, TypeError, OverflowError) as exc:
        raise ValueError("Malformed Exai tensor descriptors.") from exc
    if not seen_stop:
        raise ValueError("Incomplete Exai tensor descriptors.")
    return stack[0]


def load_original_tensor_state(path: str | Path, *, require_original_hash: bool = True) -> dict[str, Any]:
    """Read original state tensors on CPU without torch.load or pickle.load.

    The relaxed hash option exists only for local structural unit fixtures.
    Public inference always requires the exact reviewed original file hash.
    """
    import torch
    path = Path(path)
    if path.stat().st_size > 40_000_000 or not zipfile.is_zipfile(path):
        raise ValueError("Exai weights must be the bounded original ZIP tensor archive; legacy pickle is rejected.")
    if require_original_hash and _sha256(path) != WEIGHTS_SHA256:
        raise ValueError("Exai original weight hash mismatch.")
    with zipfile.ZipFile(path) as archive:
        members = archive.infolist()
        if not 3 <= len(members) <= 256 or len({i.filename for i in members}) != len(members):
            raise ValueError("Exai weights have duplicate/excess archive members.")
        prefixes = set()
        for info in members:
            match = re.fullmatch(r"([A-Za-z0-9_-]+)/(data\.pkl|data/[0-9]{1,4}|version|byteorder|\.data/serialization_id)", info.filename)
            if (not match or info.flag_bits & 1 or info.file_size > 40_000_000
                    or (info.external_attr >> 16) & 0o170000 == 0o120000):
                raise ValueError("Unreviewed Exai archive member.")
            prefixes.add(match[1])
        if len(prefixes) != 1 or sum(i.file_size for i in members) > 40_000_000:
            raise ValueError("Exai storage archive exceeds its scope.")
        prefix = next(iter(prefixes))
        if f"{prefix}/byteorder" in archive.namelist() and archive.read(f"{prefix}/byteorder") != b"little":
            raise ValueError("Only original little-endian Exai tensors are supported.")
        if sys.byteorder != "little":
            raise ValueError("Exai CPU reader currently requires little-endian hardware.")
        descriptors = _tensor_descriptors(archive.read(f"{prefix}/data.pkl"))
        state = {}; cache = {}
        for key, descriptor in descriptors.items():
            storage = descriptor.storage
            identity = (storage.key, storage.dtype, storage.count)
            if identity not in cache:
                raw = archive.read(f"{prefix}/data/{storage.key}")
                if len(raw) != storage.count * 8:
                    raise ValueError("Exai raw storage length mismatch.")
                dtype = torch.float64 if storage.dtype == "float64" else torch.int64
                cache[identity] = torch.frombuffer(bytearray(raw), dtype=dtype).clone()
            tensor = cache[identity].reshape(descriptor.shape)
            if tensor.is_floating_point() and not torch.isfinite(tensor).all():
                raise ValueError("Nonfinite original Exai state tensor.")
            state[key] = tensor
        required = {f"{prefix}/data/{d.storage.key}" for d in descriptors.values()}
        actual = {i.filename for i in members if "/data/" in i.filename}
        if required != actual:
            raise ValueError("Exai archive has missing/unreferenced tensor storage.")
        return state


def _read_matrix(spec: ExaiManifest, path: Path) -> tuple[Any, dict[str, Any]]:
    import numpy as np
    opener = gzip.open if path.name.endswith(".gz") else open
    total = 0; rows = []; observed_ids = []; positions = None
    with opener(path, "rt", encoding="utf-8", newline="") as stream:
        header_line = stream.readline(300_000)
        total += len(header_line.encode())
        header = next(csv.reader([header_line], delimiter="\t"))
        if not header or header[0] != "sample_id" or len(header) != len(FEATURES) + 1:
            raise ValueError("Exai input needs sample_id and the complete 7,349-feature smRNA vocabulary; arbitrary gene matrices are incompatible.")
        names = header[1:]
        if len(set(names)) != len(names) or set(names) != set(FEATURES):
            raise ValueError("Exai missing, unknown or duplicate features must be resolved upstream; zero filling is unsupported.")
        if tuple(names) != FEATURES:
            if spec.feature_order_policy != "explicit_reorder":
                raise ValueError("Exai feature order differs; explicit_reorder is required for a complete identical vocabulary.")
            locations = {n: i for i, n in enumerate(names)}
            positions = [locations[n] for n in FEATURES]
        while True:
            line = stream.readline(300_001)
            if not line:
                break
            if len(line) > 300_000:
                raise ValueError("Exai input row exceeds the bounded text-record size.")
            total += len(line.encode())
            if total > spec.limits.max_expanded_bytes or len(rows) >= spec.limits.max_samples:
                raise ValueError("Exai input exceeds expanded-byte/sample limits.")
            fields = next(csv.reader([line], delimiter="\t"))
            if len(fields) != len(header) or fields[0] in observed_ids:
                raise ValueError("Exai matrix has invalid row width or duplicate sample identity.")
            try:
                values = np.asarray(fields[1:], dtype=np.float64)
            except ValueError as exc:
                raise ValueError("Exai abundance values must be numeric.") from exc
            if not np.isfinite(values).all() or (values < 0).any() or (values > math.log1p(1_000_000) + 1e-8).any():
                raise ValueError("Exai values must be finite nonnegative author log1p_CPM, without unhandled missing values.")
            # CPM conversion is deliberately not performed by this adapter.
            if math.fsum(np.expm1(values).tolist()) > 1_000_000.01:
                raise ValueError("Exai row exceeds the total CPM contract; raw counts/other transforms are incompatible.")
            rows.append(values if positions is None else values[positions]); observed_ids.append(fields[0])
    expected = [s.sample_id for s in spec.samples]
    if observed_ids != expected or not rows:
        raise ValueError("Exai matrix rows must exactly match the declared nonempty sample order.")
    matrix = np.stack(rows)
    return matrix, {"feature_count": len(FEATURES), "coverage": 1.0, "missing_features": 0,
                    "unknown_features": 0, "missing_values": 0, "zero_values": int((matrix == 0).sum()),
                    "explicit_feature_reorder_applied": positions is not None,
                    "normalization_executed": False, "expanded_bytes": total,
                    "declaration_limit": "Values/namespace are checked; feature-generation and assay identity are explicit upstream provenance, not inferred from numbers."}


def check_exai_compatibility(manifest_path: str | Path) -> dict[str, Any]:
    """Check a matrix's strict input contract without importing or running Exai."""
    spec, files = read_manifest(manifest_path)
    for key, path in files.items():
        if _sha256(path) != getattr(spec, key).sha256:
            raise ValueError(f"Exai {key} input hash mismatch.")
    matrix, coverage = _read_matrix(spec, files["matrix"])
    return {"compatible": True, "sample_count": len(matrix), "feature_coverage": coverage,
            "model_executed": False, "resource_rights": "internal_original_conformity only"}


def _verify_original_source(root: Path) -> None:
    root = root.resolve()
    for rel, digest in ORIGINAL_CODE_HASHES.items():
        p = root / rel
        if not p.is_file() or p.is_symlink() or _sha256(p) != digest:
            raise ValueError("Exai external original source/license differs from the pinned reviewed code.")
    # The pinned reference is imported as namespace packages. An injected init
    # module could execute before the reviewed model, so reject it explicitly.
    for rel in ("exai1", "exai1/model", "exai1/dataset", "exai1/utils", "exai1/losses"):
        if (root / rel / "__init__.py").exists():
            raise ValueError("Unexpected executable Exai package initializer.")


def _build_original_model(architecture: dict[str, Any], code_root: Path) -> Any:
    """Configure the reviewed external original model; never invoke Trainer."""
    import torch
    _verify_original_source(code_root)
    import types
    # Explicit namespace paths prevent an unrelated installed exai1 package or
    # injected __init__ module from shadowing the reviewed external modules.
    for name in ("exai1", "exai1.utils", "exai1.losses", "exai1.model"):
        relative = name.replace(".", "/")
        existing = sys.modules.get(name)
        if existing is not None and list(getattr(existing, "__path__", [])) != [str(code_root / relative)]:
            raise ValueError("An unrelated Exai package is already imported.")
        namespace = types.ModuleType(name)
        namespace.__path__ = [str(code_root / relative)]
        sys.modules[name] = namespace
    # Compile only the very bytes whose SHA was checked, avoiding an import
    # race and any search for additional source modules. Source/license stay
    # in the caller's external GPL reference directory.
    for name in ("exai1.utils.utils", "exai1.losses.losses", "exai1.model.model"):
        relative = name.replace(".", "/") + ".py"
        source_path = code_root / relative
        source_bytes = source_path.read_bytes()
        if hashlib.sha256(source_bytes).hexdigest() != ORIGINAL_CODE_HASHES[relative]:
            raise ValueError("Exai original source changed before compilation.")
        module = types.ModuleType(name)
        module.__file__ = str(source_path)
        module.__package__ = name.rsplit(".", 1)[0]
        sys.modules[name] = module
        exec(compile(source_bytes, str(source_path), "exec"), module.__dict__)
    from exai1.model.model import TransformerVAE
    from exai1.utils.utils import MlpConfig, TransformerVaeConfig
    from exai1.losses.losses import ExaiOneLoss
    if tuple(architecture.get("features", [])) != FEATURES or architecture.get("precision") != 64 or architecture.get("transformation") != "log1p_CPM":
        raise ValueError("Exai architecture feature order, precision or transformation differs.")
    config = TransformerVaeConfig(
        seq_len=7354, num_tokens=7354, hidden_dim=128, latent_dim=32,
        query_dim=128, num_heads=1, embed_dim=32, num_layers=2, nhead=1,
        dim_feedforward=128, dropout=0.2, activation="gelu", masking_type="random",
        mask_prob=0.25, train_mask_prob=0.25, val_mask_prob=0.25,
        num_clusters_to_mask=4, deterministic_validation=True,
        use_self_attention=True, use_vae=True,
    )
    dimensions = dict(zip(TOKENS, (2, 14, 1, 13, 3)))
    mlps = {name: MlpConfig(activations=[torch.nn.LeakyReLU(), None],
                          dimensions=[32, 16, dimension], dropouts=[0.2, None])
            for name, dimension in dimensions.items()}
    scalers = {"categorical_cohort": 10.0, "cfrna_expression_masked": 100.0,
               "cfrna_expression_total": 100.0, "kld_loss": 10.0,
               "triplet_margin_loss": 1.0, **{k: 1.0 for k in TOKENS if k != "categorical_cohort"}}
    loss = ExaiOneLoss(scalers, torch.nn.SmoothL1Loss(), tml_rounds=1,
                       tml_objective="categorical_cancer_diagnosis", allow_kld=True)
    return TransformerVAE(config, mlps, loss, lr=0.0001, weight_decay=1e-5,
                          verbose_log=True).cpu().double().eval()


def _write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def _remove_generated_tree(path: Path) -> None:
    # US202 may remove a generated AppleDouble sidecar when its primary is
    # unlinked. Ignore only the resulting stale-list FileNotFound race inside
    # our own staging/cache tree; all other deletion errors remain failures.
    def onerror(function: Any, filename: str, info: Any) -> None:
        if not isinstance(info[1], FileNotFoundError) or not Path(filename).absolute().is_relative_to(path.absolute()):
            raise info[1]
    if path.exists():
        shutil.rmtree(path, onerror=onerror)
        if path.exists() or path.is_symlink():
            raise RuntimeError("Exai owned generated tree could not be completely removed.")


def _publish_new_directory(staging: Path, output: Path, check: Any = None) -> None:
    """Never replace a concurrent target; completion is published last.

    Native no-replace directory rename is preferred. ExFAT lacks that primitive
    on macOS, so an exclusive directory reservation and verified exclusive
    artifact copies precede atomic publication of its completion marker.
    """
    if os.name == "nt":
        os.rename(staging, output)  # Windows rename rejects existing targets.
        return
    import ctypes
    library = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin" and hasattr(library, "renamex_np"):
        function = library.renamex_np
        function.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
        function.restype = ctypes.c_int
        result = function(os.fsencode(staging), os.fsencode(output), 0x00000004)  # RENAME_EXCL
    elif sys.platform.startswith("linux") and hasattr(library, "renameat2"):
        function = library.renameat2
        function.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
        function.restype = ctypes.c_int
        result = function(-100, os.fsencode(staging), -100, os.fsencode(output), 1)  # RENAME_NOREPLACE
    else:
        result = -1
        import errno
        ctypes.set_errno(errno.ENOSYS)
    if result != 0:
        code = ctypes.get_errno()
        import errno
        if code not in (errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP):
            raise OSError(code, os.strerror(code), str(output))
    else:
        return
    marker = staging / ".complete.json"
    completion = json.loads(marker.read_text())
    expected_hashes = completion.get("artifact_sha256", {})
    if not isinstance(expected_hashes, dict) or not expected_hashes or any(
            not isinstance(name, str) or not name or Path(name).name != name or name in ("..", ".complete.json")
            or name.startswith(".complete.publish-") or not isinstance(digest, str)
            or not re.fullmatch(r"[a-f0-9]{64}", digest) for name, digest in expected_hashes.items()):
        raise RuntimeError("Exai fallback publication requires reviewed completed artifacts.")
    output.mkdir(mode=0o700)  # Atomic exclusive reservation; any target fails.
    owned_files = []
    try:
        for name, digest in expected_hashes.items():
            source = staging / name
            if not source.is_file() or source.is_symlink() or _sha256(source) != digest:
                raise RuntimeError("Exai artifact changed before fallback publication.")
            target = output / name
            with source.open("rb") as reader, target.open("xb") as writer:
                owned_files.append(target)
                for chunk in iter(lambda: reader.read(1024 * 1024), b""):
                    if check: check()
                    writer.write(chunk)
            if _sha256(target) != digest:
                raise RuntimeError("Exai published artifact hash mismatch.")
        if check: check()
        pending_marker = output / f".complete.publish-{uuid4().hex}"
        with pending_marker.open("xb") as writer:
            owned_files.append(pending_marker); writer.write(marker.read_bytes())
            writer.flush(); os.fsync(writer.fileno())
        final_marker = output / ".complete.json"
        if final_marker.exists():
            raise RuntimeError("Exai completion path was created unexpectedly.")
        # This directory was reserved exclusively and has one writer; normal
        # rename makes the fully written marker visible in one filesystem op.
        pending_marker.rename(final_marker)
        owned_files.append(final_marker)
        _remove_generated_tree(staging)
    except BaseException:
        for path in reversed(owned_files):
            path.unlink(missing_ok=True)
        try: output.rmdir()
        except OSError: pass  # Preserve unexpected files; never delete others.
        raise


def _plot_qc(output: Path, qc: list[dict[str, Any]]) -> None:
    from liquidbiopsy_agent.visualization.figure_export import save_figure
    from liquidbiopsy_agent.visualization.figure_style import PRIMARY, SECONDARY, plot_context, style_axes
    with plot_context():
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        height = max(4.5, len(qc) * 0.25) if len(qc) <= 32 else 4.5
        fig, axes = plt.subplots(1, 2, figsize=(11, height), layout="constrained")
        labels = [q["display_label"] for q in qc]
        for axis, key, title, xlabel in (
            (axes[0], "zero_input_features", "Original input sparsity", "Zero smRNA features"),
            (axes[1], "reconstruction_mae", "No-mask reconstruction error", "Mean absolute error (log1p_CPM)"),
        ):
            if len(qc) <= 32:
                axis.barh(labels, [q[key] for q in qc], color=PRIMARY if key == "zero_input_features" else SECONDARY)
                axis.invert_yaxis()
            else:
                axis.hist([q[key] for q in qc], bins=min(30, len(qc)), color=PRIMARY if key == "zero_input_features" else SECONDARY)
                axis.set_ylabel("Samples (all declared inputs)")
            axis.set_title(title); axis.set_xlabel(xlabel)
            style_axes(axis, grid="x" if len(qc) <= 32 else "y")
        save_figure(fig, output / "qc.png", dpi=140)
        plt.close(fig)


def _worker(manifest_path: Path, output: Path, code_root: Path) -> None:
    import importlib.metadata
    import resource
    import numpy as np
    import torch
    import yaml
    if sys.version_info[:2] != tuple(json.loads(os.environ["LIQUID_EXAI_PY_VERSION"])):
        raise ValueError("Exai runtime must use the controller's Python major/minor.")
    if torch.__version__.split("+")[0] != "2.3.1":
        raise ValueError("This fixed Exai CPU contract was validated for Torch 2.3.1.")
    torch.set_num_threads(1); torch.manual_seed(42)
    torch.use_deterministic_algorithms(True)
    spec, files = read_manifest(manifest_path)
    hashes = {name: _sha256(path) for name, path in files.items()}
    if any(hashes[k] != getattr(spec, k).sha256 for k in hashes):
        raise ValueError("Exai input hash mismatch.")
    matrix, coverage = _read_matrix(spec, files["matrix"])
    architecture = yaml.safe_load(files["architecture"].read_text())
    model = _build_original_model(architecture, code_root)
    state = load_original_tensor_state(files["weights"])
    expected = model.state_dict()
    if set(expected) != set(state) or any(expected[k].shape != state[k].shape or expected[k].dtype != state[k].dtype for k in expected):
        raise ValueError("Exai state parameter names, shape or original dtype differ from the author model.")
    model.load_state_dict(state, strict=True)
    def deny_network(event: str, args: Any) -> None:
        if event in ("socket.connect", "socket.getaddrinfo", "subprocess.Popen", "os.system"):
            raise RuntimeError("Exai scientific inference cannot access network or launch subprocesses.")
    sys.addaudithook(deny_network)
    embeddings = []; reconstructions = []
    start = time.monotonic()
    with torch.inference_mode():
        for offset in range(0, len(matrix), spec.limits.batch_size):
            # The original ExaiOneDataset explicitly converts abundance to
            # float32 before the author's float64 model/Trainer promotion.
            # Preserve that rounding rather than silently changing inference.
            values = torch.from_numpy(matrix[offset:offset + spec.limits.batch_size]).float().double()
            selected = spec.samples[offset:offset + len(values)]
            conditioning = torch.tensor([[-1., -1., -1., float(s.factorized_assay_version), float(s.factorized_biofluid)] for s in selected], dtype=torch.float64)
            batch = {"cfrna_ids": torch.arange(7354).expand(len(values), -1),
                     "masked_input": torch.cat((values, conditioning), dim=1)}
            for i, token in enumerate(TOKENS):
                batch[token] = torch.full((len(values),), len(FEATURES) + i, dtype=torch.int64)
            result = model(batch, deterministic=True)
            embedding = result.latent_ev.detach().cpu().numpy()
            reconstruction = result.token_outputs["numerical_cfrna_expression"][:, :len(FEATURES)].detach().cpu().numpy()
            if embedding.shape != (len(values), 32) or reconstruction.shape != values.shape or not np.isfinite(embedding).all() or not np.isfinite(reconstruction).all():
                raise ValueError("Exai original inference produced invalid/nonfinite outputs.")
            embeddings.append(embedding); reconstructions.append(reconstruction)
            print(json.dumps({"stage": "exai_inference", "completed_samples": offset + len(values), "total_samples": len(matrix)}), flush=True)
    embeddings = np.concatenate(embeddings); reconstruction = np.concatenate(reconstructions)
    with (output / "embedding.csv").open("w", newline="") as stream:
        writer = csv.writer(stream); writer.writerow(["sample_id"] + [f"LV{i}" for i in range(32)])
        for sample, row in zip(spec.samples, embeddings):
            writer.writerow([sample.sample_id, *row])
    with (output / "reconstruction.tsv").open("w", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t"); writer.writerow(["sample_id", *FEATURES])
        for sample, row in zip(spec.samples, reconstruction):
            writer.writerow([sample.sample_id, *row])
    residual = reconstruction - matrix.astype(np.float32).astype(np.float64)
    qc = [{"sample_id": s.sample_id, "patient_id": s.patient_id, "draw_id": s.draw_id,
           "display_label": f"Run {i + 1}",
           "aliquot_id": s.aliquot_id, "factorized_assay_version": s.factorized_assay_version,
           "factorized_biofluid": s.factorized_biofluid, "specimen_type": s.specimen_type,
           "zero_input_features": int((matrix[i] == 0).sum()),
           "reconstruction_mae": float(np.mean(np.abs(residual[i]))),
           "reconstruction_rmse": float(np.sqrt(np.mean(residual[i] ** 2)))} for i, s in enumerate(spec.samples)]
    _write_json(output / "sample_qc.json", qc)
    _plot_qc(output, qc)
    _remove_generated_tree(output / "mpl-cache")
    _write_json(output / "feature_coverage.json", coverage)
    limits = [
        "This opt-in run uses original CC-BY-NC-ND resources for internal original conformity only; no default commercial deployment, resource redistribution or weight adaptation is authorized.",
        "Embedding and no-mask reconstruction are research outputs, not calibrated cancer scores, chemical identity, sensitivity/specificity or independent clinical validation.",
        "The original collection_tube_type token is conditioned on the released factorized_biofluid code; assay and tube/biofluid equivalence require explicit upstream provenance.",
        "The adapter checks vocabulary, value bounds and declared identity; it cannot prove that an arbitrary assay generated the required smRNA features.",
        "No preprocessing, missing-value imputation, weight conversion, training, fine-tuning or label-driven mask was performed.",
        "Original deterministic forward still samples its unused variational field; reported embedding/reconstruction use the original expected-value branch with no random feature mask.",
        "Repeated patient/draw/aliquot identifiers remain repeated identities; this inference does not constitute patient-independent external validation.",
    ]
    summary = {"engine": "cfrna_exai", "schema_version": 1, "implementation_kind": "original_adapter",
               "original_commit": EXAI_COMMIT, "validation_level": "V1", "sample_count": len(matrix),
               "feature_count": len(FEATURES), "embedding_dimensions": 32, "precision": "float64",
               "supported_scope": "fixed Exai-smRNA-v1.0.0 log1p_CPM, original deterministic CPU inference",
               "mask_probability": 0.0, "clinical_score_exposed": False, "limitations": limits}
    _write_json(output / "summary.json", summary)
    for key, source in files.items():
        if _sha256(source) != hashes[key]:
            raise ValueError("Exai source changed during inference.")
    _verify_original_source(code_root)
    provenance = {"input_sha256": hashes, "manifest_sha256": _sha256(manifest_path),
                  "original_code_sha256": ORIGINAL_CODE_HASHES, "source_code_directory": str(code_root),
                  "resource_license": "CC-BY-NC-ND-4.0", "code_license": "GPL-3.0-or-later",
                  "loader": "bounded inert protocol2 tensor descriptors and CPU raw storage; no pickle/torch.load",
                  "torch_native_weights_only_security": "not used: Torch<=2.5.1 affected by CVE-2025-32434",
                  "versions": {p: importlib.metadata.version(p) for p in ("torch", "numpy", "pandas", "pytorch-lightning", "torchmetrics")},
                  "backbone_training": False, "trainer_created": False, "conditioning_labels": [TOKENS[3], TOKENS[4]],
                  "input_abundance_precision": "original Dataset float32 then float64 model promotion",
                  "adapter_source_sha256": _sha256(Path(__file__)),
                  "prediction_labels_as_input": False, "cpu_only": True, "seed": 42,
                  "inference_seconds": time.monotonic() - start,
                  "worker_peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)}
    _write_json(output / "provenance.json", provenance)
    (output / "report.md").write_text("# Exai-1 fixed-vocabulary CPU representation\n\n"
        f"Processed {len(matrix)} declared samples and {len(FEATURES)} original smRNA features into 32-dimensional embeddings. "
        "Original float64 expected-value inference was used without masking or training.\n\n"
        + "\n".join(f"- {limit}" for limit in limits) + "\n\n"
        "![Input sparsity and no-mask reconstruction QC](qc.png)\n\n"
        "Short Run display labels map to full source IDs and patient identifiers in `sample_qc.json`; cohorts above 32 samples use all-sample QC histograms.\n\n"
        "Artifacts: `embedding.csv`, `reconstruction.tsv`, `sample_qc.json`, `feature_coverage.json`, `qc.png`, `summary.json`, `provenance.json`.\n")


def run_cfrna_exai(manifest_path: str | Path, output_dir: str | Path, *, source_code_dir: str | Path,
                   runtime_python: str | Path | None = None, cancel_event: Any = None,
                   progress_callback: Any = None) -> dict[str, Any]:
    """Run opt-in research inference in a cancellable same-Python CPU worker.

    Runtime/source paths are trusted caller configuration, never executable
    fields supplied by a manifest, LLM or remote checkpoint.
    """
    manifest_path = Path(manifest_path).resolve(); spec, files = read_manifest(manifest_path)
    original_manifest_hash = _sha256(manifest_path)
    source_code_dir = Path(source_code_dir).resolve(); _verify_original_source(source_code_dir)
    output = Path(output_dir).resolve()
    if output.exists() or output == manifest_path.parent or output.is_relative_to(manifest_path.parent):
        raise ValueError("Exai output must be a new directory outside the input folder; overwriting is prohibited.")
    if output.is_relative_to(source_code_dir):
        raise ValueError("Exai output cannot modify the original GPL source folder.")
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Exai inference cancelled before worker start.")
    output.parent.mkdir(parents=True, exist_ok=True)
    estimated_bytes = 2 * len(spec.samples) * (len(FEATURES) * 32 + 1000) + 100_000_000
    if shutil.disk_usage(output.parent).free < estimated_bytes:
        raise ValueError("Insufficient space for bounded Exai outputs and staging.")
    partial = output.parent / f".partial-exai-{uuid4().hex}"
    partial.mkdir()
    process = None; started = time.monotonic()
    try:
        env = os.environ.copy(); env.update(CUDA_VISIBLE_DEVICES="", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1",
                                            PYTHONDONTWRITEBYTECODE="1", MPLCONFIGDIR=str(partial / "mpl-cache"),
                                            LIQUID_EXAI_PY_VERSION=json.dumps(list(sys.version_info[:2])))
        module_path = str(Path(__file__).resolve())
        command = [str(runtime_python or sys.executable), module_path, "--worker", str(manifest_path), str(partial), str(source_code_dir)]
        with (partial / "worker.log").open("w") as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=os.name == "posix")
            while process.poll() is None:
                if (cancel_event is not None and cancel_event.is_set()) or time.monotonic() - started > spec.limits.timeout_seconds:
                    if os.name == "posix":
                        os.killpg(process.pid, signal.SIGTERM)
                    else:
                        process.terminate()
                    try: process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        if os.name == "posix": os.killpg(process.pid, signal.SIGKILL)
                        else: process.kill()
                        process.wait()
                    raise RuntimeError("Exai inference cancelled or exceeded its timeout.")
                if progress_callback is not None:
                    progress_callback({"stage": "exai_inference", "elapsed_seconds": round(time.monotonic() - started, 2)})
                time.sleep(0.05)
        if process.returncode != 0:
            raise RuntimeError("Exai CPU worker failed: " + (partial / "worker.log").read_text()[-3000:])
        required = ("embedding.csv", "reconstruction.tsv", "sample_qc.json", "feature_coverage.json", "qc.png", "summary.json", "provenance.json", "report.md", "worker.log")
        if any(not (partial / name).is_file() or not (partial / name).stat().st_size for name in required):
            raise RuntimeError("Exai worker lacks nonempty expected scientific artifacts.")
        summary = json.loads((partial / "summary.json").read_text())
        provenance = json.loads((partial / "provenance.json").read_text())
        if summary.get("sample_count") != len(spec.samples) or summary.get("feature_count") != len(FEATURES) or summary.get("embedding_dimensions") != 32:
            raise RuntimeError("Exai output shape does not match the declared original contract.")
        for artifact, width in (("embedding.csv", 33), ("reconstruction.tsv", len(FEATURES) + 1)):
            with (partial / artifact).open(newline="") as stream:
                reader = csv.reader(stream, delimiter="\t" if artifact.endswith(".tsv") else ",")
                header = next(reader)
                expected_header = ["sample_id", *(FEATURES if artifact.endswith(".tsv") else [f"LV{i}" for i in range(32)])]
                if header != expected_header:
                    raise RuntimeError("Exai result header has incorrect dimensions.")
                expected_ids = [s.sample_id for s in spec.samples]; actual_ids = []
                for row in reader:
                    if len(row) != width or any(not math.isfinite(float(v)) for v in row[1:]):
                        raise RuntimeError("Exai result values are incomplete/nonfinite.")
                    actual_ids.append(row[0])
                if actual_ids != expected_ids:
                    raise RuntimeError("Exai result order differs from the original declared sample order.")
        qc = json.loads((partial / "sample_qc.json").read_text())
        if [q.get("sample_id") for q in qc] != [s.sample_id for s in spec.samples] or any(
                not math.isfinite(q[k]) for q in qc for k in ("reconstruction_mae", "reconstruction_rmse")):
            raise RuntimeError("Exai scientific QC is missing, nonfinite or has incorrect sample identity.")
        coverage = json.loads((partial / "feature_coverage.json").read_text())
        if coverage.get("feature_count") != len(FEATURES) or coverage.get("coverage") != 1.0 or coverage.get("missing_features") != 0:
            raise RuntimeError("Exai output feature coverage differs from the fixed vocabulary contract.")
        if provenance.get("manifest_sha256") != original_manifest_hash:
            raise RuntimeError("Exai worker manifest provenance mismatch.")
        if original_manifest_hash != _sha256(manifest_path):
            raise RuntimeError("Exai manifest changed during inference.")
        for key, path in files.items():
            if _sha256(path) != getattr(spec, key).sha256 or provenance.get("input_sha256", {}).get(key) != getattr(spec, key).sha256:
                raise RuntimeError("Exai input changed before publication.")
        hashes = {name: _sha256(partial / name) for name in required}
        _write_json(partial / ".complete.json", {"schema_version": 1, "engine": "cfrna_exai", "manifest_sha256": original_manifest_hash,
                                               "artifact_sha256": hashes, "wall_seconds": time.monotonic() - started})
        if output.exists():
            raise RuntimeError("Exai output was created concurrently; refusing overwrite.")
        def check_publication() -> None:
            if (cancel_event is not None and cancel_event.is_set()) or time.monotonic() - started > spec.limits.timeout_seconds:
                raise RuntimeError("Exai publication cancelled or exceeded its timeout.")
        check_publication()
        _publish_new_directory(partial, output, check_publication)
        if progress_callback is not None:
            progress_callback({"stage": "exai_complete", "sample_count": len(spec.samples)})
        return {"output_dir": str(output), **summary}
    finally:
        if process is not None and process.poll() is None:
            if os.name == "posix": os.killpg(process.pid, signal.SIGKILL)
            else: process.kill()
            process.wait()
        if partial.exists():
            _remove_generated_tree(partial)


if __name__ == "__main__":
    if len(sys.argv) != 5 or sys.argv[1] != "--worker":
        raise SystemExit("Exai worker is an internal controlled entry point.")
    _worker(Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
