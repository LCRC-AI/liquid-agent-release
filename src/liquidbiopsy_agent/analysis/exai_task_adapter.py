"""Owned Exai representation tasks; original resources remain host-gated research.

No source/runtime executable or resource permission is accepted in scientific
JSON. Original GPL code and NC-ND model are external, unchanged resources.
Public summaries contain dimensions/reconstruction diagnostics, never cancer
scores or a claim of independent clinical validation.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import importlib
from importlib.metadata import version
from importlib.util import find_spec
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import time
from typing import Literal
from uuid import uuid4

import numpy as np
from pydantic import Field, model_validator

from . import cfrna_exai as core
from .publication import publish_new_directory, remove_generated_tree

ADAPTER_VERSION = 1
MAX_CONTRACT_BYTES = 64_000
MAX_SNAPSHOT_BYTES = 96 * 1024**2
NATIVE_ARTIFACTS = frozenset({'embedding.csv', 'reconstruction.tsv', 'sample_qc.json', 'feature_coverage.json',
    'qc.png', 'summary.json', 'provenance.json', 'report.md', 'worker.log'})
REQUIRED_ARTIFACTS = NATIVE_ARTIFACTS | {'task_binding.json'}


@dataclass(frozen=True)
class TrustedExaiResearchResources:
    """Only a reviewed host resolver constructs and reinjects this capability.

    Host-only LIQUID_AGENT_EXAI_SOURCE_ROOT/LIQUID_AGENT_EXAI_RESOURCE_ROOT may
    configure roots in that resolver. These are never model or manifest fields.
    """
    grant_id: str
    curated_root: Path
    workspace_root: Path
    source_code_dir: Path
    resource_hashes: tuple[tuple[str, str], ...]
    registry_sha256: str
    purpose: str = 'internal_original_conformity'
    license: str = 'CC-BY-NC-ND-4.0'


class ExaiTaskLimits(core.ExaiLimits):
    max_input_bytes: int = Field(default=32 * 1024**2, ge=1, le=32 * 1024**2)
    max_expanded_bytes: int = Field(default=64 * 1024**2, ge=1, le=64 * 1024**2)
    max_samples: int = Field(default=32, ge=1, le=32)
    batch_size: int = Field(default=8, ge=1, le=8)
    timeout_seconds: int = Field(default=600, ge=1, le=600)


class ExaiTaskSample(core.ExaiSample):
    patient_id: str | None = Field(min_length=1, max_length=120)
    draw_id: str | None = Field(min_length=1, max_length=120)
    aliquot_id: str | None = Field(min_length=1, max_length=120)
    sequencing_platform: str | None = Field(min_length=1, max_length=120)
    library_protocol: str | None = Field(min_length=1, max_length=400)
    original_split: Literal['training', 'validation', 'test', 'unknown']


class ExaiTaskManifest(core.ExaiManifest):
    samples: list[ExaiTaskSample] = Field(min_length=1, max_length=32)
    limits: ExaiTaskLimits = Field(default_factory=ExaiTaskLimits)
    feature_order_policy: Literal['exact'] = 'exact'
    reference_scope: Literal['author_fixture_reference', 'research_representation']
    training_overlap_status: Literal['known_overlap', 'unknown', 'declared_external_unverified']
    overlap_provenance: str = Field(min_length=1, max_length=1000)

    @model_validator(mode='after')
    def research_boundary(self):
        if any(s.original_split != 'unknown' for s in self.samples) and self.reference_scope != 'author_fixture_reference':
            raise ValueError('Declared author training/validation/test splits require reference-only scope.')
        if any(s.original_split == 'training' for s in self.samples) and self.training_overlap_status != 'known_overlap':
            raise ValueError('An actual author training sample cannot declare unknown/external training overlap.')
        if self.training_overlap_status in {'known_overlap', 'unknown'} and self.reference_scope != 'author_fixture_reference':
            raise ValueError('Known or unknown training overlap requires explicit reference-only scope, not independent inference validation.')
        if any(s.sequencing_platform is None or s.library_protocol is None for s in self.samples) and self.reference_scope != 'author_fixture_reference':
            raise ValueError('Unknown platform/library is only accepted for explicit author-fixture reference, never physical assay compatibility.')
        if any(not s.assay_protocol.strip() or not s.feature_generation_provenance.strip()
            or (s.sequencing_platform is not None and not s.sequencing_platform.strip())
            or (s.library_protocol is not None and not s.library_protocol.strip()) for s in self.samples) or not self.overlap_provenance.strip():
            raise ValueError('Actual declarations/provenance cannot be blank or guessed from factorized codes.')
        return self


class ExaiConfigurationFile(core.ExaiFile):
    sha256: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$')


class ExaiConfiguration(ExaiTaskManifest):
    matrix: ExaiConfigurationFile
    architecture: ExaiConfigurationFile
    weights: ExaiConfigurationFile

    @model_validator(mode='after')
    def fixed_resource_and_identity(self):
        # Resolve optional expected hashes to actual bytes before validating the
        # frozen schema. No configuration can change pinned resources.
        if len(self.samples) > self.limits.max_samples or len({s.sample_id for s in self.samples}) != len(self.samples):
            raise ValueError('Unique samples within the declared Exai task budget are required.')
        return self


class _Budget:
    def __init__(self, event=None, seconds=600):
        if not math.isfinite(seconds) or not 0 < seconds <= 600:
            raise ValueError('Exai task wall budget must be positive and at most600s.')
        self.event = event; self.deadline = time.monotonic() + seconds
    def is_set(self):
        if self.event is not None and self.event.is_set():
            return True
        if time.monotonic() > self.deadline:
            raise TimeoutError('Exai task cooperative wall budget exceeded.')
        return False
    def check(self):
        if self.is_set():raise InterruptedError('Exai task cancelled; no completed output was published.')


def _safe_path(value) -> Path:
    raw = Path(os.path.abspath(os.fspath(value)))
    if any(p.is_symlink() for p in (raw, *raw.parents)):
        raise ValueError('Exai task paths cannot traverse symlinks.')
    return raw.resolve()


def _hash(path: Path, budget=None):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024**2), b''):
            if budget:budget.check()
            h.update(chunk)
    return h.hexdigest()


def _files(root, spec):
    found = {}; inodes = set()
    for name in ('matrix', 'architecture', 'weights'):
        relative = Path(getattr(spec, name).path)
        if relative.is_absolute() or '..' in relative.parts or ':' in str(relative) or '\\' in str(relative):
            raise ValueError('Exai inputs must be relative within the scientific source.')
        path = _safe_path(root / relative)
        limit = spec.limits.max_input_bytes if name == 'matrix' else 200_000 if name == 'architecture' else 40_000_000
        if not path.is_relative_to(root) or not path.is_file() or not os.access(path, os.R_OK):
            raise ValueError('Exai source is missing, escaped or unreadable.')
        info = path.stat(); identity = (info.st_dev, info.st_ino)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or identity in inodes or not 0 < info.st_size <= limit:
            raise ValueError('Exai roles must be nonempty regular non-hardlinked files within their byte budgets.')
        if name == 'matrix' and not (path.name.endswith('.tsv') or path.name.endswith('.tsv.gz')):
            raise ValueError('Exai matrix requires an explicit TSV or TSV.gz representation.')
        inodes.add(identity); found[name] = path
    if sum(p.stat().st_size for p in found.values()) > MAX_SNAPSHOT_BYTES:
        raise ValueError('Exai selected-task snapshot exceeds96 MiB; full549MB dataset is not a default input.')
    return found


def _native_payload(spec):
    payload = spec.model_dump()
    for key in ('reference_scope', 'training_overlap_status', 'overlap_provenance'):
        payload.pop(key)
    for sample in payload['samples']:
        for key in ('sequencing_platform', 'library_protocol', 'original_split'):
            sample.pop(key)
    return payload


def _expected_resource_hashes(spec):
    return {'architecture': spec.architecture.sha256, 'weights': spec.weights.sha256,
            **{'source/' + name: digest for name, digest in core.ORIGINAL_CODE_HASHES.items()}}


def _grant(capability, spec, files, workspace, budget=None):
    if type(capability) is not TrustedExaiResearchResources:
        raise PermissionError('Original Exai resources require a separately trusted host grant; model JSON or a boolean cannot authorize NC-ND weights/GPL source.')
    if (capability.purpose != 'internal_original_conformity' or capability.license != 'CC-BY-NC-ND-4.0'
        or not isinstance(capability.grant_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', capability.grant_id)
        or not isinstance(capability.registry_sha256, str) or not re.fullmatch(r'[a-f0-9]{64}', capability.registry_sha256)
        or _safe_path(capability.workspace_root) != workspace
        or dict(capability.resource_hashes) != _expected_resource_hashes(spec)
        or len(capability.resource_hashes) != len(_expected_resource_hashes(spec))):
        raise PermissionError('Exai reviewed host grant method/resource/code/purpose/workspace scope does not match.')
    curated = _safe_path(capability.curated_root); code = _safe_path(capability.source_code_dir)
    for path in files.values():
        if not (path.is_relative_to(curated) or path.is_relative_to(workspace / 'method_inputs')):
            raise PermissionError('Exai scientific inputs are outside the reviewed curated source or owned conversation snapshot.')
    for relative, digest in core.ORIGINAL_CODE_HASHES.items():
        if budget:budget.check()
        path = _safe_path(code / relative)
        if not path.is_file() or path.stat().st_nlink != 1 or _hash(path, budget) != digest:
            raise ValueError('Exai host original GPL source/license must be unchanged reviewed regular files.')
    core._verify_original_source(code)
    return code


def _runtime_gate():
    missing = [name for name in ('numpy', 'torch', 'pandas', 'yaml', 'matplotlib', 'PIL', 'pytorch_lightning', 'torchmetrics') if find_spec(name) is None]
    if missing:raise ValueError('Exai main runtime dependencies unavailable: ' + ', '.join(missing))
    if sys.version_info[:2] not in {(3, 11), (3, 12)} or version('torch').split('+')[0] != '2.3.1' or version('pytorch-lightning') != '2.5.6':
        raise ValueError('Exai supported main Python3.11/3.12 requires verified Torch2.3.1 and Lightning2.5.6; no obsolete runtime or automatic installation.')
    try:
        importlib.import_module('pytorch_lightning')
    except Exception as exc:
        raise ValueError('Exai main Lightning CPU dependency cannot import: ' + type(exc).__name__) from exc


def _material(spec, files, budget):
    """No source class compilation, neural forward, Trainer, fitting or masking."""
    budget.check(); _runtime_gate()
    native = core.ExaiManifest.model_validate(_native_payload(spec))
    matrix, coverage = core._read_matrix(native, files['matrix'])
    budget.check()
    import yaml
    architecture = yaml.safe_load(files['architecture'].read_text())
    if not isinstance(architecture, dict) or tuple(architecture.get('features', [])) != core.FEATURES or architecture.get('precision') != 64 or architecture.get('transformation') != 'log1p_CPM':
        raise ValueError('Exai actual architecture/vocabulary/precision/normalization differs from the frozen original.')
    state = core.load_original_tensor_state(files['weights'])
    if len(state) != 113:
        raise ValueError('Exai original weights require all113 audited numeric parameter/buffer tensors.')
    del state; budget.check()
    return {'actual_matrix_checked': True, 'sample_count': len(matrix), 'feature_count': len(core.FEATURES),
            'feature_order': 'exact', 'coverage': coverage, 'model_executed': False,
            'physical_platform_library_compatibility_verified': False, 'independent_validation': False}


def _actual(spec, hashes):
    payload = spec.model_dump()
    for name in ('matrix', 'architecture', 'weights'):
        payload[name]['sha256'] = hashes[name]
    return ExaiTaskManifest.model_validate(payload)


def stage_exai_contract(source, workspace, spec: ExaiConfiguration, *, trusted_resources=None, cancel_event=None):
    spec = ExaiConfiguration.model_validate(spec.model_dump())
    if len(spec.model_dump_json().encode()) > MAX_CONTRACT_BYTES:raise ValueError('Exai configuration exceeds64 KB.')
    budget = _Budget(cancel_event, spec.limits.timeout_seconds); budget.check()
    source = _safe_path(source); source = source.parent if source.is_file() else source
    workspace = _safe_path(workspace); files = _files(source, spec)
    hashes = {name: _hash(path, budget) for name, path in files.items()}
    if any(getattr(spec, name).sha256 is not None and getattr(spec, name).sha256 != digest for name, digest in hashes.items()):
        raise ValueError('Exai actual source differs from the supplied expected SHA256.')
    actual = _actual(spec, hashes); code = _grant(trusted_resources, actual, files, workspace, budget)
    if workspace.is_relative_to(source) or workspace.is_relative_to(code):
        raise ValueError('Exai owner workspace must stay outside read-only scientific/GPL source directories.')
    material = _material(actual, files, budget)
    workspace.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(workspace).free < sum(p.stat().st_size for p in files.values()) + 100 * 1024**2:
        raise ValueError('Insufficient space for the owned bounded Exai task snapshot.')
    root = workspace / 'method_inputs' / uuid4().hex; root.mkdir(parents=True, mode=0o700)
    try:
        payload = actual.model_dump()
        for name, path in files.items():
            target = root / (name + ''.join(path.suffixes))
            with path.open('rb') as reader, target.open('xb') as writer:
                for chunk in iter(lambda: reader.read(1024**2), b''):
                    budget.check(); writer.write(chunk)
            if _hash(target, budget) != hashes[name]:raise ValueError('Exai source changed during owned snapshot copy.')
            payload[name]['path'] = target.name
        frozen = ExaiTaskManifest.model_validate(payload)
        manifest = root / 'input.method.json'; native = root / 'native.input.json'
        manifest.write_text(frozen.model_dump_json(indent=2)); native.write_text(core.ExaiManifest.model_validate(_native_payload(frozen)).model_dump_json(indent=2))
        if manifest.stat().st_size > MAX_CONTRACT_BYTES or native.stat().st_size > MAX_CONTRACT_BYTES:
            raise ValueError('Owned Exai typed/native contract exceeds64 KB.')
        if any(_hash(path, budget) != hashes[name] for name, path in files.items()):raise ValueError('Exai source changed during configuration.')
        _grant(trusted_resources, actual, files, workspace, budget)
        receipt = {'method_id': 'cfrna_exai', 'adapter_version': ADAPTER_VERSION, 'owner_workspace': str(workspace),
            'manifest_sha256': _hash(manifest, budget), 'native_sha256': _hash(native, budget), 'input_sha256': hashes,
            'grant_id': trusted_resources.grant_id, 'registry_sha256': trusted_resources.registry_sha256,
            'source_code_sha256': core.ORIGINAL_CODE_HASHES, 'analysis_started': False}
        budget.check(); (root / '.snapshot.json').write_text(json.dumps(receipt, indent=2) + '\n')
        return {'manifest_path': str(manifest), 'input_sha256': hashes, 'analysis_started': False, 'validation_level': 'V1',
            'material_readiness': material, 'reference_only': frozen.reference_scope == 'author_fixture_reference',
            'next': 'Inspect the owned reference contract; no model inference or cancer score was run.'}
    except BaseException:
        remove_generated_tree(root); raise


def read_exai_task_manifest(path, *, cancel_event=None):
    budget = _Budget(cancel_event); path = _safe_path(path)
    if not path.is_file() or path.stat().st_nlink != 1 or not 0 < path.stat().st_size <= MAX_CONTRACT_BYTES:
        raise ValueError('Exai typed contract must be a regular non-hardlinked JSON at most64 KB.')
    digest = _hash(path, budget); spec = ExaiTaskManifest.model_validate_json(path.read_text()); files = _files(path.parent, spec)
    hashes = {name: _hash(file, budget) for name, file in files.items()}
    if any(hashes[name] != getattr(spec, name).sha256 for name in hashes) or _hash(path, budget) != digest:
        raise ValueError('Exai actual source/manifest SHA256 differs from the frozen contract.')
    return spec, files, hashes, digest


def _snapshot(path, workspace, spec, hashes, digest, cap, budget):
    if not path.is_relative_to(workspace / 'method_inputs'):raise ValueError('Exai execution requires this conversation owned snapshot.')
    receipt_path = _safe_path(path.parent / '.snapshot.json'); native = _safe_path(path.parent / 'native.input.json')
    if any(not p.is_file() or p.stat().st_nlink != 1 or not 0 < p.stat().st_size <= MAX_CONTRACT_BYTES for p in (receipt_path, native)):
        raise ValueError('Exai owned snapshot/native integrity receipt is missing or invalid.')
    receipt = json.loads(receipt_path.read_text()); native_hash = _hash(native, budget)
    expected = {'method_id': 'cfrna_exai', 'adapter_version': ADAPTER_VERSION, 'owner_workspace': str(workspace),
        'manifest_sha256': digest, 'native_sha256': native_hash, 'input_sha256': hashes,
        'grant_id': cap.grant_id, 'registry_sha256': cap.registry_sha256,
        'source_code_sha256': core.ORIGINAL_CODE_HASHES, 'analysis_started': False}
    if receipt != expected or core.ExaiManifest.model_validate_json(native.read_text()).model_dump() != _native_payload(spec):
        raise ValueError('Exai snapshot owner/grant/native/scientific manifest binding differs.')
    return native, native_hash


def _identity(path, digest, native_digest):
    return hashlib.sha256(json.dumps([str(path), digest, native_digest, ADAPTER_VERSION, _hash(Path(core.__file__)), _hash(Path(__file__))]).encode()).hexdigest()[:16]


def exai_task_specs(path, workspace, *, trusted_resources=None):
    path = Path(path).absolute()
    try:
        path = _safe_path(path); workspace = _safe_path(workspace)
        if type(trusted_resources) is not TrustedExaiResearchResources:
            _grant(trusted_resources, None, {}, workspace)
        budget = _Budget(); spec, files, hashes, digest = read_exai_task_manifest(path)
        _grant(trusted_resources, spec, files, workspace, budget)
        native, native_digest = _snapshot(path, workspace, spec, hashes, digest, trusted_resources, budget)
        _material(spec, files, budget)
        if _hash(path, budget) != digest or _hash(native, budget) != native_digest or any(_hash(p, budget) != hashes[n] for n, p in files.items()):
            raise ValueError('Exai actual sources changed during readiness.')
        identity = _identity(path, digest, native_digest)
        return [{'key': 'method_exai_' + identity, 'title': 'Exai Fixed-smRNA Research Representation',
            'rationale': 'Original reference-only no-mask CPU embedding/reconstruction; no cancer classification, calibration or independent clinical inference.',
            'programmatic_api': 'liquidbiopsy_agent.analysis.exai_task_adapter.run_exai_task',
            'command_preview': f'liquid-agent exai-reference {path.name} --output <new-owned-run-directory>',
            'ready': True, 'missing_inputs': [], 'parameters': {'manifest_path': str(path),
                'output_dir': str(workspace / 'analysis/methods' / f'exai_{identity}_{uuid4().hex[:10]}')},
            'notes': ['Host source/resource capability must be reinjected outside serialized task parameters.',
                'Known or unknown training overlap is reference-only; reconstruction errors are not diagnostic accuracy.']}]
    except (OSError, ValueError, RuntimeError, ImportError) as exc:
        return [{'key': 'method_exai_blocked_' + hashlib.sha256(str(path).encode()).hexdigest()[:16],
            'title': 'Review Exai Input and Trusted Resource Rights', 'rationale': str(exc), 'ready': False,
            'missing_inputs': [str(exc)], 'parameters': {}, 'command_preview': 'Review fixed smRNA input and host scope; no model was run.'}]


def _artifact_names(root, *, allowed_sidecar=False):
    names = set(); metadata = []
    for path in root.iterdir():
        if path.name == '.complete.json':continue
        if allowed_sidecar and path.name == 'method_completion.json':continue
        if path.name.startswith('._') and path.is_file() and not path.is_symlink():
            primary = root / path.name[2:]
            with path.open('rb') as stream:
                if primary.is_file() and not primary.is_symlink() and stream.read(4) == b'\x00\x05\x16\x07':
                    metadata.append(path.name); continue
        info = path.lstat()
        if path.name.startswith('.') or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('Exai results require exact flat regular non-hardlinked artifacts; unknown metadata is rejected.')
        names.add(path.name)
    return names, metadata


def _tables(root, sample_ids):
    import pandas as pd
    embedding = pd.read_csv(root / 'embedding.csv', nrows=33)
    reconstruction = pd.read_csv(root / 'reconstruction.tsv', sep='\t', nrows=33)
    if (list(embedding) != ['sample_id', *[f'LV{i}' for i in range(32)]]
        or list(reconstruction) != ['sample_id', *core.FEATURES]
        or embedding.sample_id.to_list() != sample_ids or reconstruction.sample_id.to_list() != sample_ids
        or not np.isfinite(embedding.iloc[:, 1:].to_numpy(float)).all()
        or not np.isfinite(reconstruction.iloc[:, 1:].to_numpy(float)).all()):
        raise ValueError('Exai output numerical dimensions, finite values or sample order are incomplete.')
    qc = json.loads((root / 'sample_qc.json').read_text()); coverage = json.loads((root / 'feature_coverage.json').read_text())
    if (not isinstance(qc, list) or [row.get('sample_id') for row in qc] != sample_ids
        or any(not isinstance(row.get(k), (int, float)) or not math.isfinite(row[k]) for row in qc for k in ('reconstruction_mae', 'reconstruction_rmse'))
        or coverage.get('feature_count') != 7349 or coverage.get('coverage') != 1.0 or coverage.get('missing_features') != 0):
        raise ValueError('Exai actual QC/vocabulary coverage differs from the declared complete input.')
    from PIL import Image
    with Image.open(root / 'qc.png') as image:
        if image.format != 'PNG' or not 0 < image.width <= 4096 or not 0 < image.height <= 4096:raise ValueError('Exai actual QC image is not a bounded PNG.')
        image.verify()
    return qc


def verify_exai_outputs(output_dir, manifest_path, workspace, *, trusted_resources=None):
    root = _safe_path(output_dir); path = _safe_path(manifest_path); workspace = _safe_path(workspace)
    budget = _Budget(); spec, files, hashes, digest = read_exai_task_manifest(path)
    _grant(trusted_resources, spec, files, workspace, budget)
    _, native_digest = _snapshot(path, workspace, spec, hashes, digest, trusted_resources, budget)
    if not root.is_relative_to(workspace / 'analysis/methods'):raise ValueError('Exai output belongs to a foreign workspace.')
    marker = _safe_path(root / '.complete.json')
    if not marker.is_file() or marker.stat().st_nlink != 1 or not 0 < marker.stat().st_size <= MAX_CONTRACT_BYTES:raise ValueError('Exai completion marker is missing or not a regular non-hardlinked receipt.')
    completion = json.loads(marker.read_text()); identity = _identity(path, digest, native_digest)
    if (completion.get('method_id') != 'cfrna_exai' or completion.get('adapter_id') != 'cfrna_exai' or completion.get('task_identity') != identity
        or completion.get('manifest_sha256') != digest or completion.get('native_manifest_sha256') != native_digest
        or not isinstance(completion.get('artifact_sha256'), dict) or set(completion['artifact_sha256']) != REQUIRED_ARTIFACTS):
        raise ValueError('Exai completion lacks exact task/native/source/artifact binding.')
    sidecar = root / 'method_completion.json'; permitted = False
    if sidecar.exists() or sidecar.is_symlink():
        from .method_dispatch import valid_method_sidecar
        permitted = valid_method_sidecar(sidecar, completion, path, workspace)
        if not permitted or json.loads(sidecar.read_text()).get('task_key') != 'method_exai_' + identity:
            raise ValueError('Exai shared completion sidecar is not exactly bound to this owned task.')
    names, _ = _artifact_names(root, allowed_sidecar=permitted)
    if names != REQUIRED_ARTIFACTS:raise ValueError('Exai result has missing or extra unregistered artifacts.')
    for name, expected in completion['artifact_sha256'].items():
        artifact = _safe_path(root / name)
        if not 0 < artifact.stat().st_size <= 32 * 1024**2 or _hash(artifact, budget) != expected:
            raise ValueError('Exai completed artifact is empty, oversized or SHA-changed.')
    summary = json.loads((root / 'summary.json').read_text()); provenance = json.loads((root / 'provenance.json').read_text()); binding = json.loads((root / 'task_binding.json').read_text())
    expected_binding = {'schema_version': 1, 'adapter_version': ADAPTER_VERSION, 'task_identity': identity,
        'manifest_sha256': digest, 'native_manifest_sha256': native_digest, 'input_sha256': hashes,
        'source_code_sha256': core.ORIGINAL_CODE_HASHES, 'grant_id': trusted_resources.grant_id,
        'registry_sha256': trusted_resources.registry_sha256, 'adapter_sha256': _hash(Path(__file__)),
        'core_sha256': _hash(Path(core.__file__)), 'reference_scope': spec.reference_scope,
        'training_overlap_status': spec.training_overlap_status, 'independent_validation': False}
    if (binding != expected_binding or provenance.get('manifest_sha256') != native_digest
        or provenance.get('input_sha256') != hashes or provenance.get('original_code_sha256') != core.ORIGINAL_CODE_HASHES
        or provenance.get('adapter_source_sha256') != _hash(Path(core.__file__))
        or provenance.get('source_code_directory') != str(_safe_path(trusted_resources.source_code_dir))
        or provenance.get('resource_license') != 'CC-BY-NC-ND-4.0' or provenance.get('code_license') != 'GPL-3.0-or-later'
        or any(provenance.get(key) is not False for key in ('backbone_training', 'trainer_created', 'prediction_labels_as_input'))
        or provenance.get('cpu_only') is not True
        or summary.get('sample_count') != len(spec.samples) or summary.get('feature_count') != 7349
        or summary.get('embedding_dimensions') != 32 or summary.get('clinical_score_exposed') is not False):
        raise ValueError('Exai scientific controller/source/provenance/dimensions do not match the frozen task.')
    _tables(root, [s.sample_id for s in spec.samples])
    return sorted(str(root / name) for name in REQUIRED_ARTIFACTS)


def run_exai_task(manifest_path, output_dir, *, trusted_resources=None, cancel_event=None, progress_callback=None):
    if type(trusted_resources) is not TrustedExaiResearchResources:_grant(trusted_resources, None, {}, Path('.'))
    budget = _Budget(cancel_event); budget.check()
    path = _safe_path(manifest_path); workspace = _safe_path(trusted_resources.workspace_root); output = _safe_path(output_dir)
    spec, files, hashes, digest = read_exai_task_manifest(path, cancel_event=budget)
    budget.deadline = min(budget.deadline, time.monotonic() + spec.limits.timeout_seconds); budget.check()
    code = _grant(trusted_resources, spec, files, workspace, budget)
    native, native_digest = _snapshot(path, workspace, spec, hashes, digest, trusted_resources, budget)
    if output.exists() or not output.is_relative_to(workspace / 'analysis/methods'):raise ValueError('Exai requires a new output inside the trusted conversation workspace.')
    _material(spec, files, budget)
    identity = _identity(path, digest, native_digest)
    output.parent.mkdir(parents=True, exist_ok=True); stage = output.parent / ('.exai-task-' + uuid4().hex); stage.mkdir(mode=0o700)
    try:
        class Event:
            def is_set(self):
                budget.check()
                if _hash(path) != digest or _hash(native) != native_digest:raise ValueError('Exai owned scientific/native contract changed during execution.')
                return False
        # No caller runtime; the frozen core selects this process sys.executable.
        native_output = stage / 'native-result'
        core.run_cfrna_exai(native, native_output, source_code_dir=code, cancel_event=Event(), progress_callback=progress_callback)
        marker = json.loads((native_output / '.complete.json').read_text()); names, _ = _artifact_names(native_output)
        if names != NATIVE_ARTIFACTS or set(marker.get('artifact_sha256', {})) != NATIVE_ARTIFACTS or marker.get('manifest_sha256') != native_digest:
            raise ValueError('Exai native core failed its exact required flat artifact contract.')
        for name in NATIVE_ARTIFACTS:
            budget.check(); source = _safe_path(native_output / name)
            if _hash(source, budget) != marker['artifact_sha256'][name]:raise ValueError('Exai native output changed before task publication.')
            shutil.copyfile(source, stage / name)
        remove_generated_tree(native_output)
        _tables(stage, [s.sample_id for s in spec.samples]); _grant(trusted_resources, spec, files, workspace, budget)
        if _hash(path, budget) != digest or _hash(native, budget) != native_digest or any(_hash(p, budget) != hashes[n] for n, p in files.items()):
            raise ValueError('Exai owned input changed before task publication.')
        binding = {'schema_version': 1, 'adapter_version': ADAPTER_VERSION, 'task_identity': identity,
            'manifest_sha256': digest, 'native_manifest_sha256': native_digest, 'input_sha256': hashes,
            'source_code_sha256': core.ORIGINAL_CODE_HASHES, 'grant_id': trusted_resources.grant_id,
            'registry_sha256': trusted_resources.registry_sha256, 'adapter_sha256': _hash(Path(__file__)),
            'core_sha256': _hash(Path(core.__file__)), 'reference_scope': spec.reference_scope,
            'training_overlap_status': spec.training_overlap_status, 'independent_validation': False}
        (stage / 'task_binding.json').write_text(json.dumps(binding, indent=2) + '\n')
        artifact_hashes = {name: _hash(stage / name, budget) for name in REQUIRED_ARTIFACTS}
        (stage / '.complete.json').write_text(json.dumps({'method_id': 'cfrna_exai', 'adapter_id': 'cfrna_exai', 'task_identity': identity,
            'manifest_sha256': digest, 'native_manifest_sha256': native_digest, 'artifact_sha256': artifact_hashes}, indent=2) + '\n')
        verify_exai_outputs(stage, path, workspace, trusted_resources=trusted_resources)
        budget.check(); publish_new_directory(stage, output, budget.check)
        generated = verify_exai_outputs(output, path, workspace, trusted_resources=trusted_resources)
        qc = json.loads((output / 'sample_qc.json').read_text()); summary = json.loads((output / 'summary.json').read_text())
        return {'output_dir': str(output), 'report_path': str(output / 'report.md'), 'generated_files': generated,
            'validation_level': 'V1', 'execution_state': 'research_reference_complete', 'scientific_result_available': True,
            'reference_only': spec.reference_scope == 'author_fixture_reference', 'independent_validation': False,
            'public_summary': {'samples': len(spec.samples), 'features': 7349, 'embedding_dimensions': 32,
                'mean_no_mask_reconstruction_MAE': float(np.mean([r['reconstruction_mae'] for r in qc])),
                'clinical_score_exposed': False, 'physical_assay_compatibility_verified': False},
            'findings': [f"Produced 32-dimensional research representations and no-mask reconstruction diagnostics for {len(spec.samples)} complete-vocabulary samples."],
            'limitations': summary['limitations'] + ['Reference/training overlap status does not establish independent cohort or cancer calibration; patient/draw/source identifiers remain in local input/QC/provenance files.']}
    finally:
        if stage.exists():remove_generated_tree(stage)
