"""Bounded inert readers for reviewed GeneLLM resources, never unpickling.

GLOBAL/REDUCE/NEWOBJ/BUILD are interpreted as data descriptors, never resolved
to imported classes or invoked. This is deliberately not a general pickle API.
"""
from __future__ import annotations

from dataclasses import dataclass
import gzip
import hashlib
import math
from pathlib import Path
import pickletools
import re
import stat
import sys
from typing import Any
import zipfile


@dataclass(frozen=True)
class Symbol:
    name: str


@dataclass(frozen=True)
class Storage:
    key: str
    dtype: str
    count: int


@dataclass(frozen=True)
class TensorDescriptor:
    storage: Storage
    offset: int
    shape: tuple[int, ...]


@dataclass
class InertCriterion:
    state: dict[str, Any] | None = None


_GLOBALS = {
    "collections OrderedDict": Symbol("ordered"),
    "torch._utils _rebuild_tensor_v2": Symbol("tensor"),
    "torch FloatStorage": Symbol("float32"),
    "torch BFloat16Storage": Symbol("bfloat16"),
    "torch LongStorage": Symbol("int64"),
    "__builtin__ set": Symbol("set"),
    "torch.nn.modules.loss CrossEntropyLoss": Symbol("criterion"),
}


def checked_file(path: str | Path, expected_sha256: str, max_bytes: int, *, cancel_event: Any = None, deadline: float | None = None) -> Path:
    from .cfrna_genellm import guard
    path = Path(path)
    if path.is_symlink() or not path.is_file() or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        raise ValueError("Resource requires a regular nonsymlink file and explicit SHA256.")
    if path.stat().st_size > max_bytes:
        raise ValueError("Resource exceeds its byte budget.")
    before = path.stat()
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            guard(cancel_event, deadline)
            digest.update(chunk)
    if digest.hexdigest() != expected_sha256:
        raise ValueError("GeneLLM resource SHA256 mismatch.")
    after = path.stat()
    if path.is_symlink() or (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
        raise ValueError("Resource changed during verification.")
    return path


def inert_pickle(payload: bytes, *, tensors: bool = False) -> Any:
    """Interpret only reviewed primitives and tensor descriptors, without calls."""
    if len(payload) > 2_000_000:
        raise ValueError("Inert descriptor exceeds two-megabyte limit.")
    stack, memo, marker = [], {}, object()
    stopped = False

    def marked():
        indices = [i for i, value in enumerate(stack) if value is marker]
        if not indices:
            raise ValueError("Malformed inert descriptor marker.")
        index = indices[-1]; values = stack[index + 1:]; del stack[index:]
        return values

    def set_items(target, pairs):
        if not isinstance(target, dict) or len(pairs) % 2:
            raise ValueError("Malformed inert dictionary.")
        for key, value in zip(pairs[::2], pairs[1::2], strict=True):
            if not isinstance(key, (str, int)) or isinstance(key, bool) or key in target:
                raise ValueError("Duplicate or invalid inert dictionary key.")
            target[key] = value

    try:
        for number, (op, arg, position) in enumerate(pickletools.genops(payload)):
            if number > 250_000 or len(stack) > 20_000 or len(memo) > 40_000:
                raise ValueError("Inert descriptor complexity limit exceeded.")
            name = op.name
            if name == "PROTO":
                if position != 0 or arg not in ((2,) if tensors else (2, 3, 4, 5)):
                    raise ValueError("Unreviewed pickle protocol.")
            elif name == "FRAME":
                if arg > len(payload):
                    raise ValueError("Invalid descriptor frame size.")
            elif name == "MARK": stack.append(marker)
            elif name == "EMPTY_DICT": stack.append({})
            elif name == "EMPTY_LIST": stack.append([])
            elif name == "EMPTY_TUPLE": stack.append(())
            elif name in ("BINUNICODE", "SHORT_BINUNICODE", "BININT", "BININT1", "BININT2", "LONG1", "BINFLOAT"):
                if isinstance(arg, str) and len(arg) > 4096 or isinstance(arg, float) and not math.isfinite(arg):
                    raise ValueError("Inert scalar exceeds its bound.")
                stack.append(arg)
            elif name == "NONE": stack.append(None)
            elif name == "NEWTRUE": stack.append(True)
            elif name == "NEWFALSE": stack.append(False)
            elif name in ("BINPUT", "LONG_BINPUT", "MEMOIZE"):
                key = len(memo) if name == "MEMOIZE" else arg
                if not stack or not 0 <= key < 40_000 or key in memo:
                    raise ValueError("Invalid descriptor memo.")
                memo[key] = stack[-1]
            elif name in ("BINGET", "LONG_BINGET"): stack.append(memo[arg])
            elif name == "TUPLE": stack.append(tuple(marked()))
            elif name in ("TUPLE1", "TUPLE2", "TUPLE3"):
                count = int(name[-1]); values = stack[-count:]; del stack[-count:]; stack.append(tuple(values))
            elif name == "SETITEMS":
                values = marked(); set_items(stack[-1], values)
            elif name == "SETITEM":
                value, key = stack.pop(), stack.pop(); set_items(stack[-1], [key, value])
            elif name == "APPENDS":
                values = marked()
                if not isinstance(stack[-1], list): raise ValueError("Invalid inert list.")
                stack[-1].extend(values)
            elif name == "APPEND":
                value = stack.pop()
                if not isinstance(stack[-1], list): raise ValueError("Invalid inert list.")
                stack[-1].append(value)
            elif name == "GLOBAL":
                if not tensors or arg not in _GLOBALS: raise ValueError("Executable or unreviewed GLOBAL rejected.")
                stack.append(_GLOBALS[arg])
            elif name == "BINPERSID":
                value = stack.pop()
                if (not tensors or not isinstance(value, tuple) or len(value) != 5 or value[0] != "storage"
                        or value[1] not in (Symbol("float32"), Symbol("bfloat16"), Symbol("int64"))
                        or not isinstance(value[2], str) or not re.fullmatch(r"\d{1,5}", value[2])
                        or not isinstance(value[3], str) or not re.fullmatch(r"cpu|cuda:\d{1,2}", value[3])
                        or type(value[4]) is not int or not 1 <= value[4] <= 100_000_000):
                    raise ValueError("Unreviewed persistent storage descriptor.")
                stack.append(Storage(value[2], value[1].name, value[4]))
            elif name == "REDUCE":
                args, function = stack.pop(), stack.pop()
                if function == Symbol("ordered") and args == (): stack.append({})
                elif function == Symbol("set") and args == ([],): stack.append(frozenset())
                elif function == Symbol("tensor") and isinstance(args, tuple) and len(args) == 6:
                    storage, offset, shape, stride, gradients, hooks = args
                    if (not isinstance(storage, Storage) or type(offset) is not int or offset < 0 or type(gradients) is not bool
                            or hooks != {} or not isinstance(shape, tuple) or not isinstance(stride, tuple)
                            or not 1 <= len(shape) <= 4 or len(shape) != len(stride)
                            or any(type(s) is not int or not 1 <= s <= 100_000 for s in shape)):
                        raise ValueError("Invalid tensor descriptor or executable tensor hooks.")
                    size, expected = 1, []
                    for dim in reversed(shape): expected.insert(0, size); size *= dim
                    if tuple(expected) != stride or offset + size > storage.count:
                        raise ValueError("Tensor shape/stride/storage bounds disagree.")
                    stack.append(TensorDescriptor(storage, offset, shape))
                else: raise ValueError("Executable or unreviewed REDUCE rejected.")
            elif name == "NEWOBJ":
                args, cls = stack.pop(), stack.pop()
                if cls != Symbol("criterion") or args != (): raise ValueError("Executable NEWOBJ rejected.")
                stack.append(InertCriterion())
            elif name == "BUILD":
                state = stack.pop(); target = stack[-1]
                if isinstance(target, dict) and isinstance(state, dict) and set(state) == {"_metadata"}:
                    metadata = state["_metadata"]
                    if not isinstance(metadata, dict) or any(not isinstance(v, dict) or set(v) != {"version"} or type(v["version"]) is not int for v in metadata.values()):
                        raise ValueError("Invalid OrderedDict metadata.")
                elif isinstance(target, InertCriterion) and isinstance(state, dict): target.state = state
                else: raise ValueError("Executable or unreviewed BUILD rejected.")
            elif name == "STOP":
                if position != len(payload) - 1 or len(stack) != 1: raise ValueError("Trailing or incomplete descriptor.")
                stopped = True
            else: raise ValueError("Unsupported inert opcode: " + name)
    except (IndexError, KeyError, TypeError, OverflowError) as exc:
        raise ValueError("Malformed inert descriptor.") from exc
    if not stopped: raise ValueError("Missing descriptor STOP.")
    return stack[0]


def load_tensor_archive(path: str | Path, *, expected_sha256: str, cancel_event: Any = None, deadline: float | None = None) -> dict[str, Any]:
    """Read checked ZIP raw arrays; CUDA locations remain inert strings."""
    import torch
    from .cfrna_genellm import guard
    path = checked_file(path, expected_sha256, 400_000_000, cancel_event=cancel_event, deadline=deadline)
    identity = path.stat()
    if sys.byteorder != "little": raise ValueError("GeneLLM original resources require little-endian CPU.")
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist(); names = [i.filename for i in infos]
        if not 3 <= len(infos) <= 2000 or len(set(names)) != len(names) or sum(i.file_size for i in infos) > 400_000_000:
            raise ValueError("Archive member/expanded-byte budget or duplicate member violation.")
        prefixes = set()
        for info in infos:
            match = re.fullmatch(r"([A-Za-z0-9_-]+)/(data\.pkl|data/\d{1,5}|version|byteorder|\.data/serialization_id)", info.filename)
            if not match or info.flag_bits & 1 or stat.S_ISLNK(info.external_attr >> 16) or info.file_size > 400_000_000:
                raise ValueError("Unreviewed archive path or link.")
            prefixes.add(match[1])
        if len(prefixes) != 1: raise ValueError("Multiple archive roots.")
        prefix = next(iter(prefixes))
        if f"{prefix}/byteorder" in names and archive.read(f"{prefix}/byteorder") != b"little": raise ValueError("Unsupported byte order.")
        info = archive.getinfo(f"{prefix}/data.pkl")
        if info.file_size > 2_000_000: raise ValueError("Oversized descriptor.")
        root = inert_pickle(archive.read(info), tensors=True)
        if not isinstance(root, dict): raise ValueError("Expected a tensor state dictionary.")
        is_classifier = "model" in root
        if is_classifier:
            if set(root) != {"n_estimators", "model", "_criterion", "n_outputs"} or root["n_estimators"] != 10 or root["n_outputs"] != 6 or not isinstance(root["_criterion"], InertCriterion):
                raise ValueError("Unknown classifier wrapper.")
            criterion = root["_criterion"].state
            if not isinstance(criterion, dict) or criterion.get("reduction") != "mean" or criterion.get("label_smoothing") != 0 or criterion.get("weight") is not None:
                raise ValueError("Unknown inert criterion metadata.")
            root = root["model"]
        if not isinstance(root, dict) or not root or any(not isinstance(k, str) or not re.fullmatch(r"[A-Za-z0-9_.]{1,200}", k) or not isinstance(v, TensorDescriptor) for k, v in root.items()):
            raise ValueError("Tensor state contains non-tensor or invalid values.")
        storages = {}
        for descriptor in root.values():
            old = storages.setdefault(descriptor.storage.key, descriptor.storage)
            if old != descriptor.storage: raise ValueError("Conflicting shared storage metadata.")
        actual = {i.filename for i in infos if "/data/" in i.filename}
        if actual != {f"{prefix}/data/{key}" for key in storages}: raise ValueError("Unreferenced/missing storage.")
        cache = {}
        dtypes = {"float32": (torch.float32, 4), "bfloat16": (torch.bfloat16, 2), "int64": (torch.int64, 8)}
        for key, storage in storages.items():
            guard(cancel_event, deadline); dtype, size = dtypes[storage.dtype]
            storage_info = archive.getinfo(f"{prefix}/data/{key}")
            if storage_info.file_size != storage.count * size: raise ValueError("Storage byte count mismatch.")
            raw = bytearray()
            with archive.open(storage_info) as stream:
                for chunk in iter(lambda: stream.read(1 << 20), b""):
                    guard(cancel_event, deadline); raw.extend(chunk)
            tensor = torch.frombuffer(raw, dtype=dtype)
            for start in range(0, len(tensor), 1_000_000):
                guard(cancel_event, deadline)
                if tensor.is_floating_point() and not torch.isfinite(tensor[start:start + 1_000_000]).all(): raise ValueError("Nonfinite released tensor.")
            cache[key] = tensor
        after = path.stat()
        if path.is_symlink() or (identity.st_dev, identity.st_ino, identity.st_size, identity.st_mtime_ns) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
            raise ValueError("Resource changed during inert tensor loading.")
        return {key: cache[d.storage.key][d.offset:d.offset + math.prod(d.shape)].reshape(d.shape) for key, d in root.items()}


def read_example_prefix(path: str | Path, *, expected_sha256: str, max_reads: int = 16, max_expanded_bytes: int = 2_000_000,
                        cancel_event: Any = None, deadline: float | None = None) -> tuple[list[str], dict[str, Any]]:
    """Read a bounded primitive-string prefix; trailing sample is never decoded."""
    from .cfrna_genellm import guard
    if type(max_reads) is not int or not 1 <= max_reads <= 1000 or not 4096 <= max_expanded_bytes <= 8_000_000:
        raise ValueError("Example prefix budget exceeded.")
    path = checked_file(path, expected_sha256, 30_000_000, cancel_event=cancel_event, deadline=deadline)
    # pickletools only reads opcode arguments; no pickle implementation or callable.
    with gzip.open(path, "rb") as stream:
        payload = stream.read(max_expanded_bytes + 1)
    guard(cancel_event, deadline)
    reads = []
    first = []
    allowed = {"PROTO", "FRAME", "EMPTY_LIST", "MEMOIZE", "MARK", "SHORT_BINUNICODE", "BINUNICODE", "APPENDS", "APPEND", "STOP"}
    for op, arg, position in pickletools.genops(payload):
        if len(first) < 3: first.append(op.name)
        if op.name not in allowed or op.name == "PROTO" and (position != 0 or arg not in (4, 5)):
            raise ValueError("Public example prefix is not a reviewed primitive read list.")
        if op.name == "EMPTY_LIST" and position != 11:
            raise ValueError("Nested or unreviewed read-list prefix.")
        if op.name in ("SHORT_BINUNICODE", "BINUNICODE"):
            if len(first) != 3 or first != ["PROTO", "FRAME", "EMPTY_LIST"] or not isinstance(arg, str) or not 1 <= len(arg) <= 4096 or set(arg) - set("ACGTN"):
                raise ValueError("Public example prefix has non-read content.")
            reads.append(arg)
            if len(reads) == max_reads:
                return reads, {"scope": "bounded_first_string_prefix_only", "reads": len(reads), "expanded_bytes_read": len(payload),
                               "entire_sample_decoded": False, "selection": "first_reads_in_stored_order", "seed": None}
    if not reads: raise ValueError("Empty public example.")
    return reads, {"scope": "complete_short_primitive_prefix", "reads": len(reads), "expanded_bytes_read": len(payload), "entire_sample_decoded": False}
