"""Owned Fragle research task lifecycle; restricted resources are blocked by default.

A host-created capability is passed separately from scientific/task JSON. No
model-provided flag, environment setting supplied as task input, or copied
manifest can grant resource rights. The default own-model persisted contract is
not yet implemented; this adapter never falls back to original weights.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from importlib.util import find_spec
import json
import os
from pathlib import Path
import re
import shutil
import time
from typing import Any
from uuid import uuid4

import numpy as np
from pydantic import Field, model_validator

from . import fragment_length_tumor_fraction as core
from .fragle_safe_loader import read_inert
from .publication import remove_generated_tree
from .ddpcr_task_adapter import _safe_path, _regular_file

ADAPTER_VERSION = 1
MAX_CONTRACT_BYTES = 64_000
MAX_TOTAL_BYTES = 512 * 1024**2
MAX_BAM_BYTES = 256 * 1024**2
REQUIRED_ARTIFACTS = frozenset({'predictions.csv', 'fragment_counts.csv', 'selected_features.csv',
    'fragment_length_qc.png', 'summary.json', 'provenance.json', 'report.md'})
RESOURCE_ROLES = ('metadata', 'ht_weights', 'lt_weights', 'selector', 'regions')


@dataclass(frozen=True)
class TrustedFragleResearchResources:
    """Host-only capability, never a scientific configuration or tool schema.

    The host must independently review rights before construction. Curated
    source and conversation-owned workspace are bound as well as exact hashes.
    The class alone cannot adjudicate a legal use or trust an LLM assertion.
    """
    grant_id: str
    curated_root: Path
    workspace_root: Path
    resource_hashes: tuple[tuple[str, str], ...]
    registry_sha256: str
    purpose: str = 'internal_original_conformity'
    license: str = 'CC-BY-NC-SA-4.0'


class FragleConfigurationFile(core.FragleFile):
    sha256: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$')


class FragleConfigurationSample(core.FragleSample):
    bam: FragleConfigurationFile | None = None
    bai: FragleConfigurationFile | None = None


class FragleConfiguration(core.FragleManifest):
    metadata: FragleConfigurationFile
    ht_weights: FragleConfigurationFile
    lt_weights: FragleConfigurationFile
    selector: FragleConfigurationFile
    regions: FragleConfigurationFile
    target_bed: FragleConfigurationFile | None = None
    samples: list[FragleConfigurationSample] = Field(min_length=1, max_length=32)

    @model_validator(mode='after')
    def consistent(self):
        # Actual controller hashes are validated by the complete frozen core
        # schema after resolution. Expected hashes are optional at configuration.
        if len(self.samples) > self.limits.max_samples or len({s.sample_id for s in self.samples}) != len(self.samples):
            raise ValueError('Unique samples within the declared product budget are required.')
        if (self.mode == 'targeted') != (self.target_bed is not None):
            raise ValueError('Targeted mode requires the actual on-target BED only.')
        for sample in self.samples:
            if self.mode == 'histogram':
                if sample.counts is None or sample.bam is not None or sample.bai is not None or any(n < 0 or n > 10**12 for n in sample.counts):
                    raise ValueError('Explicit bounded histogram counts and generation provenance are required.')
            elif sample.bam is None or sample.bai is None or sample.counts is not None:
                raise ValueError('BAM modes require exactly the paired BAM/BAI declarations.')
        return self


def _cancel(event=None):
    if event is not None and event.is_set():
        raise InterruptedError('Fragle task cancelled; no completed output was published.')


def _hash(path: Path, event=None):
    return core._hash(path, lambda: _cancel(event))


def _entries(spec):
    result = {name: getattr(spec, name) for name in RESOURCE_ROLES}
    if spec.target_bed is not None:
        result['target_bed'] = spec.target_bed
    for i, sample in enumerate(spec.samples):
        if sample.bam is not None:
            result[f'sample_{i}_bam'] = sample.bam
            result[f'sample_{i}_bai'] = sample.bai
    return result


def _paths(root: Path, spec):
    paths = {}
    for name, entry in _entries(spec).items():
        relative = Path(entry.path)
        if relative.is_absolute() or '..' in relative.parts or ':' in entry.path or '\\' in entry.path:
            raise ValueError('Fragle paths must be relative within the attached scientific source.')
        path = _safe_path(root / relative)
        maximum = MAX_BAM_BYTES if name.endswith('_bam') else 16 * 1024**2 if name == 'regions' else 8 * 1024**2
        if not path.is_relative_to(root) or not _regular_file(path) or not os.access(path, os.R_OK) or not 0 < path.stat().st_size <= maximum:
            raise ValueError('Fragle source is missing, escaped, empty, unreadable or above its product byte budget.')
        paths[name] = path
    if len({(p.stat().st_dev, p.stat().st_ino) for p in paths.values()}) != len(paths) or sum(p.stat().st_size for p in paths.values()) > MAX_TOTAL_BYTES:
        raise ValueError('Distinct Fragle roles cannot alias; aggregate snapshot is bounded at512 MiB.')
    return paths


def _require_grant(grant, spec, paths, workspace: Path):
    if type(grant) is not TrustedFragleResearchResources:
        raise PermissionError(
            'Restricted Fragle original resources require a separately trusted host grant; scientific JSON or an LLM boolean cannot grant rights. '
            'The separate independent own-model train/infer route is implemented, with matching assay provenance and its own reviewed host scope; '
            'training requires independent measured TF reference labels. This does not authorize use of the restricted original resources.'
        )
    if (not isinstance(grant.grant_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', grant.grant_id)
        or not isinstance(grant.registry_sha256, str) or not re.fullmatch(r'[a-f0-9]{64}', grant.registry_sha256)
        or grant.license != 'CC-BY-NC-SA-4.0'
        or grant.purpose != 'internal_original_conformity' or Path(grant.workspace_root).resolve() != workspace):
        raise PermissionError('Trusted Fragle grant purpose or conversation workspace does not match.')
    curated = Path(grant.curated_root).resolve()
    approved = dict(grant.resource_hashes)
    if len(approved) != len(grant.resource_hashes) or set(approved) != set(RESOURCE_ROLES):
        raise PermissionError('Trusted Fragle grant requires the complete exact original resource role map.')
    expected = {name: getattr(spec, name).sha256 for name in RESOURCE_ROLES}
    if approved != expected:
        raise PermissionError('Trusted Fragle grant does not match this assembly/resource hash set.')
    if any(not (path.is_relative_to(curated) or path.is_relative_to(workspace / 'method_inputs')) for path in paths.values()):
        raise PermissionError('Scientific resources are outside the reviewed curated source or owned snapshot.')
    return grant.grant_id


def _actual_spec(spec, paths, hashes):
    payload = spec.model_dump()
    for name in RESOURCE_ROLES:
        payload[name] = {'path': getattr(spec, name).path, 'sha256': hashes[name]}
    if spec.target_bed is not None:
        payload['target_bed'] = {'path': spec.target_bed.path, 'sha256': hashes['target_bed']}
    for i, sample in enumerate(spec.samples):
        if sample.bam is not None:
            for role in ('bam', 'bai'):
                payload['samples'][i][role] = {'path': getattr(sample, role).path, 'sha256': hashes[f'sample_{i}_{role}']}
    return core.FragleManifest.model_validate(payload)


def _inspect_material(spec, paths, event=None):
    """Inspect actual material schema/header/index; never fit, infer or extract."""
    _cancel(event)
    if len(spec.samples) > 32 or spec.limits.timeout_seconds > 600 or spec.limits.max_alignment_visits > 100_000_000:
        raise ValueError('Fragle product profile is bounded at32 samples,600s and100M alignment visits; requested parameters are not silently changed.')
    if len({s.assay_protocol for s in spec.samples}) != 1 or any(not s.assay_protocol.strip() or not s.feature_generation_provenance.strip() for s in spec.samples):
        raise ValueError('A single explicitly declared library/assay protocol and traceable generation provenance are required.')
    regions = core.read_regions(paths['regions'])
    metadata = core.validate_metadata(read_inert(paths['metadata'].read_bytes()))
    # Validate original arrays against exact architecture without model fitting,
    # preprocessing, BAM fetching or network forward execution.
    for name in ('ht_weights', 'lt_weights'):
        _cancel(event)
        model = core.load_research_network(paths[name], len(metadata['sig_lens']))
        del model
    selector = read_inert(paths['selector'].read_bytes(), allow_joblib=True)
    # Schema-only arithmetic probe over a neutral two-vector, not sample TF.
    core.selector_predict(selector, np.empty((0, 2)))
    targets = core.read_target_bed(paths['target_bed']) if spec.target_bed is not None else None
    if spec.mode == 'histogram':
        if any(sum(sample.counts) <= 0 for sample in spec.samples):
            raise ValueError('Empty histogram cannot establish Fragle execution readiness.')
        return {'actual_material_checked': True, 'BAM_reconstruction_available': False,
                'feature_generation_status': 'caller-declared; no BAM extraction proof', 'genomic_windows': len(regions)}
    import pysam
    for i, sample in enumerate(spec.samples):
        _cancel(event)
        with pysam.AlignmentFile(str(paths[f'sample_{i}_bam']), 'rb', index_filename=str(paths[f'sample_{i}_bai'])) as bam:
            if not bam.has_index() or not bam.check_index() or bam.header.to_dict().get('HD', {}).get('SO') != 'coordinate':
                raise ValueError('Actual readable indexed coordinate-sorted BAM is required.')
            if bam.mapped <= 0:
                raise ValueError('An empty/unmapped BAM cannot establish Fragle research readiness.')
            lengths = dict(zip(bam.references, bam.lengths))
            has_chr = any(line.startswith('@SQ') and 'chr' in line for line in bam.text.splitlines())
            for j, (contig, start, end) in enumerate(regions):
                if j % 2048 == 0:
                    _cancel(event)
                name = contig if has_chr else contig[3:]
                if name not in lengths or not 0 <= start < end <= lengths[name]:
                    raise ValueError('Actual BAM reference and declared reviewed assembly region table differ.')
            if targets is not None and any(contig not in lengths or any(end > lengths[contig] for _, end in intervals) for contig, intervals in targets.items()):
                raise ValueError('Actual target BED contigs/coordinates must match BAM references.')
    return {'actual_material_checked': True, 'BAM_header_and_index_checked': True,
            'feature_generation_status': 'readiness only; extraction/counts occur during authorized execution', 'genomic_windows': len(regions)}


def stage_fragle_contract(source: str | Path, workspace: str | Path, spec: FragleConfiguration, *,
                          trusted_resources: TrustedFragleResearchResources | None = None, cancel_event=None):
    """Create a bounded owned snapshot after separately trusted rights review."""
    _cancel(cancel_event)
    source = _safe_path(source); source = source.parent if source.is_file() else source
    workspace = _safe_path(workspace)
    if not source.is_dir() or workspace.is_relative_to(source):
        raise ValueError('Owned Fragle workspace must be outside the read-only scientific source.')
    spec = FragleConfiguration.model_validate(spec.model_dump())
    if len(spec.model_dump_json().encode()) > MAX_CONTRACT_BYTES:
        raise ValueError('Fragle typed configuration exceeds64 KB.')
    started = time.monotonic()
    class Budget:
        def is_set(self):
            _cancel(cancel_event)
            if time.monotonic() - started > min(600, spec.limits.timeout_seconds):
                raise TimeoutError('Fragle configuration budget exceeded; no snapshot was published.')
            return False
    event = Budget()
    paths = _paths(source, spec)
    hashes = {name: _hash(path, event) for name, path in paths.items()}
    if any(entry.sha256 is not None and entry.sha256 != hashes[name] for name, entry in _entries(spec).items()):
        raise ValueError('Fragle source differs from supplied expected SHA256.')
    actual = _actual_spec(spec, paths, hashes)
    grant_id = _require_grant(trusted_resources, actual, paths, workspace)
    material = _inspect_material(actual, paths, event)
    workspace.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(workspace).free < sum(p.stat().st_size for p in paths.values()) + 100 * 1024**2:
        raise ValueError('Insufficient free space for the owned Fragle snapshot.')
    root = workspace / 'method_inputs' / uuid4().hex; root.mkdir(parents=True)
    try:
        copied = {}
        for name, path in paths.items():
            _cancel(event)
            target = root / (name + ''.join(path.suffixes[-2:] if name.endswith('_bai') else path.suffixes[-1:]))
            with path.open('rb') as reader, target.open('xb') as writer:
                for chunk in iter(lambda: reader.read(1024**2), b''):
                    _cancel(event); writer.write(chunk)
            if _hash(target, event) != hashes[name]:
                raise ValueError('Fragle source changed while creating the owned snapshot.')
            copied[name] = target.name
        payload = actual.model_dump()
        for name in RESOURCE_ROLES:
            payload[name]['path'] = copied[name]
        if actual.target_bed is not None:
            payload['target_bed']['path'] = copied['target_bed']
        for i, sample in enumerate(actual.samples):
            if sample.bam is not None:
                for role in ('bam', 'bai'):
                    payload['samples'][i][role]['path'] = copied[f'sample_{i}_{role}']
        frozen = core.FragleManifest.model_validate(payload)
        manifest = root / 'input.method.json'; content = frozen.model_dump_json(indent=2).encode()
        if len(content) > MAX_CONTRACT_BYTES:
            raise ValueError('Fragle frozen task contract exceeds64 KB.')
        manifest.write_bytes(content)
        if any(_hash(path, event) != hashes[name] for name, path in paths.items()):
            raise ValueError('Fragle source changed during configuration.')
        _cancel(event)
        receipt = {'adapter_version': ADAPTER_VERSION, 'method_id': core.METHOD_ID, 'manifest_sha256': _hash(manifest, event),
                   'input_sha256': hashes, 'trusted_grant_id': grant_id, 'owner_workspace': str(workspace),
                   'trusted_registry_sha256': trusted_resources.registry_sha256,
                   'analysis_started': False, 'material_readiness': material}
        (root / '.snapshot.json').write_text(json.dumps(receipt, indent=2) + '\n')
        return {'manifest_path': str(manifest), 'input_sha256': hashes, 'analysis_started': False,
                'validation_level': 'V1', 'material_readiness': material,
                'next': 'Inspect the owned research contract; configuration did not authorize or run inference.'}
    except BaseException:
        remove_generated_tree(root)
        raise


def read_fragle_task_manifest(path: str | Path, *, cancel_event=None):
    path = _safe_path(path)
    if not _regular_file(path) or not 0 < path.stat().st_size <= MAX_CONTRACT_BYTES:
        raise ValueError('Fragle typed method contract must be at most64 KB.')
    before = _hash(path, cancel_event)
    spec, _ = core.read_manifest(path); paths = _paths(path.parent, spec)
    hashes = {name: _hash(source, cancel_event) for name, source in paths.items()}
    if any(hashes[name] != entry.sha256 for name, entry in _entries(spec).items()):
        raise ValueError('Fragle actual input/resource SHA256 differs from the frozen contract.')
    if _hash(path, cancel_event) != before:
        raise ValueError('Fragle manifest changed while validating readiness.')
    return spec, paths, hashes, before


def _owned_snapshot(path, workspace, digest, hashes, grant):
    if not path.is_relative_to(workspace / 'method_inputs'):
        raise ValueError('Execution requires an owned Fragle input snapshot, not an original or foreign conversation contract.')
    receipt_path = path.parent / '.snapshot.json'
    if receipt_path.is_symlink() or not receipt_path.is_file() or not 0 < receipt_path.stat().st_size <= MAX_CONTRACT_BYTES:
        raise ValueError('Owned Fragle snapshot integrity receipt is missing or invalid.')
    receipt = json.loads(receipt_path.read_text())
    if (receipt.get('owner_workspace') != str(workspace) or receipt.get('manifest_sha256') != digest
        or receipt.get('input_sha256') != hashes or receipt.get('trusted_grant_id') != grant.grant_id
        or receipt.get('trusted_registry_sha256') != grant.registry_sha256
        or receipt.get('analysis_started') is not False):
        raise ValueError('Fragle snapshot owner, grant or frozen input hash no longer matches.')


def fragle_task_specs(path: str | Path, workspace: str | Path, *,
                      trusted_resources: TrustedFragleResearchResources | None = None):
    path = _safe_path(path); workspace = _safe_path(workspace)
    try:
        missing = [name for name in ('numpy', 'pandas', 'pydantic', 'torch', 'pysam', 'matplotlib') if find_spec(name) is None]
        if missing:
            raise ValueError('Missing Fragle runtime dependencies: ' + ', '.join(missing))
        spec, paths, hashes, digest = read_fragle_task_manifest(path)
        _require_grant(trusted_resources, spec, paths, workspace)
        _owned_snapshot(path, workspace, digest, hashes, trusted_resources)
        readiness = _inspect_material(spec, paths)
        if _hash(path) != digest or any(_hash(source) != hashes[name] for name, source in paths.items()):
            raise ValueError('Fragle input changed during actual readiness inspection.')
        identity = hashlib.sha256(json.dumps([str(path), digest, hashes, ADAPTER_VERSION, core.IMPLEMENTATION_VERSION], sort_keys=True).encode()).hexdigest()[:16]
        return [{'key': 'method_fragle_' + identity, 'title': 'Fragle Fragment-Length Research (Restricted Resources)',
            'rationale': 'Attempt explicitly authorized original-method research inference after actual resource, assembly, library and owned snapshot checks. TF calibration remains unvalidated.',
            'command_preview': f'liquid-agent fragle-research {path.name} --output <new-owned-run-directory>',
            'programmatic_api': 'liquidbiopsy_agent.analysis.fragle_task_adapter.run_fragle_task', 'ready': True,
            'missing_inputs': [], 'parameters': {'manifest_path': str(path),
                'output_dir': str(workspace / 'analysis' / 'methods' / f'fragle_{identity}_{uuid4().hex[:10]}')},
            'notes': ['V1 branch tests and real author-example algorithm conformity only; no independent TF calibration/CI/MRD LoD.',
                'Trusted host capability must be reinjected at execution outside task parameters; own persisted model contract remains missing.'],
            'material_readiness': readiness}]
    except (OSError, ValueError, RuntimeError) as exc:
        return [{'key': 'method_fragle_blocked_' + hashlib.sha256(str(path).encode()).hexdigest()[:16],
            'title': 'Review Fragle Research Contract and Resource Rights', 'rationale': str(exc),
            'command_preview': 'Review the explicit scientific contract and independently trusted host rights; no analysis was run.',
            'programmatic_api': 'liquidbiopsy_agent.analysis.fragle_task_adapter.fragle_task_specs', 'ready': False,
            'missing_inputs': [str(exc)], 'parameters': {}, 'notes': [path.name]}]


def verify_fragle_outputs(output_dir: str | Path, *, expected_manifest_sha256: str | None = None):
    root = Path(output_dir).resolve(); marker = root / '.complete.json'
    if marker.is_symlink() or not marker.is_file() or not 0 < marker.stat().st_size <= MAX_CONTRACT_BYTES:
        raise ValueError('Fragle completion marker is missing or invalid.')
    body = json.loads(marker.read_text()); hashes = body.get('artifact_sha256')
    if body.get('method_id') != core.METHOD_ID or not isinstance(hashes, dict) or set(hashes) != REQUIRED_ARTIFACTS:
        raise ValueError('Fragle completion requires every exact flat numerical/QC/report/provenance artifact.')
    for name, digest in hashes.items():
        path = root / name
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 32 * 1024**2 or _hash(path) != digest:
            raise ValueError('Fragle completed output artifact is missing, escaped or hash-changed.')
    summary = json.loads((root / 'summary.json').read_text()); provenance = json.loads((root / 'provenance.json').read_text())
    if summary.get('method_id') != core.METHOD_ID or not provenance.get('source_hashes_unchanged') or not provenance.get('no_resource_bundling'):
        raise ValueError('Fragle scientific provenance is incomplete.')
    if (provenance.get('implementation_sha256') != _hash(Path(core.__file__))
        or provenance.get('inert_loader_sha256') != _hash(Path(core.__file__).with_name('fragle_safe_loader.py'))
        or (expected_manifest_sha256 is not None and provenance.get('manifest_sha256') != expected_manifest_sha256)):
        raise ValueError('Fragle output controller/loader/manifest SHA does not match the executed contract.')
    import pandas as pd
    prediction = pd.read_csv(root / 'predictions.csv', nrows=33)
    counts = pd.read_csv(root / 'fragment_counts.csv', nrows=33)
    features = pd.read_csv(root / 'selected_features.csv', nrows=33)
    if (not 1 <= len(prediction) <= 32 or len(prediction) != summary.get('samples')
        or not {'sample_id', 'counted_window_visits', 'tumor_fraction_estimate', 'status'} <= set(prediction)
        or prediction.sample_id.duplicated().any()
        or list(counts.columns) != ['sample_id', *[str(i) for i in range(51, 401)]]
        or 'sample_id' not in features or len(features.columns) - 1 != summary.get('feature_dimensions')
        or counts.sample_id.to_list() != prediction.sample_id.to_list() or features.sample_id.to_list() != prediction.sample_id.to_list()):
        raise ValueError('Fragle numerical outputs have incomplete or inconsistent sample/feature identities.')
    values = counts.iloc[:, 1:].to_numpy(float)
    selected = features.iloc[:, 1:].to_numpy(float)
    available = prediction.tumor_fraction_estimate.notna()
    if (not np.isfinite(values).all() or (values < 0).any() or (values != np.floor(values)).any()
        or not np.array_equal(values.sum(1), prediction.counted_window_visits.to_numpy())
        or not np.isfinite(selected).all() or int(available.sum()) != summary.get('point_estimates_available')
        or (available & (prediction.status != 'research_estimate_uncalibrated')).any()):
        raise ValueError('Fragle numerical/QC status outputs are inconsistent.')
    from PIL import Image
    with Image.open(root / 'fragment_length_qc.png') as image:
        if image.format != 'PNG' or not 0 < image.width <= 4096 or not 0 < image.height <= 4096:
            raise ValueError('Fragle QC must be a bounded actual PNG.')
        image.verify()
    return sorted(str(root / name) for name in REQUIRED_ARTIFACTS)


def run_fragle_task(manifest_path: str | Path, output_dir: str | Path, *,
                    trusted_resources: TrustedFragleResearchResources | None = None, cancel_event=None,
                    progress_callback=None, max_wall_seconds: float = 600):
    _cancel(cancel_event)
    started = time.monotonic()
    if not np.isfinite(max_wall_seconds) or not 0 < max_wall_seconds <= 600:
        raise ValueError('Fragle product task budget must be positive and at most600s.')
    if type(trusted_resources) is not TrustedFragleResearchResources:
        _require_grant(trusted_resources, None, {}, Path('.').resolve())
    workspace = Path(trusted_resources.workspace_root).resolve()
    path = _safe_path(manifest_path); output = _safe_path(output_dir)
    if output.exists() or output.is_symlink() or not output.resolve().is_relative_to(workspace / 'analysis' / 'methods'):
        raise ValueError('Fragle requires a new result directory inside the trusted conversation workspace.')
    class Budget:
        def is_set(self):
            _cancel(cancel_event)
            if time.monotonic() - started > max_wall_seconds:
                raise TimeoutError('Fragle product task wall budget exceeded; no completed result was published.')
            if expected_manifest_digest is not None and _hash(path) != expected_manifest_digest:
                raise ValueError('Fragle frozen manifest changed during task execution.')
            return False
    expected_manifest_digest = None
    budget = Budget()
    spec, paths, hashes, digest = read_fragle_task_manifest(path, cancel_event=budget)
    expected_manifest_digest = digest
    _require_grant(trusted_resources, spec, paths, workspace)
    _owned_snapshot(path, workspace, digest, hashes, trusted_resources)
    _inspect_material(spec, paths, budget)
    result = core.run_fragment_length_tumor_fraction(path, output, cancel_event=budget, progress_callback=progress_callback)
    generated = verify_fragle_outputs(output, expected_manifest_sha256=digest)
    findings = [f"Produced research diagnostics for {result['samples']} samples; {result['point_estimates_available']} TF research points passed declared coverage/range screens."]
    limits = ['Uncalibrated research only; no independently labelled TF accuracy, uncertainty interval, clinical calibration or MRD LoD.',
              'Original CC-BY-NC-SA resources remain external and non-default; rights came from a separate host grant, never task JSON.',
              'A low-coverage or out-of-range raw score is retained only for internal conformity, not a qualified TF estimate.',
              'This original-resource route does not train or load an independent own model. Independent training and inference use separate qualified input contracts and separately reviewed host scopes.']
    return {**result, 'report_path': str(output / 'report.md'), 'generated_files': generated,
            'validation_level': 'V1', 'scientific_result_available': result['point_estimates_available'] > 0,
            'findings': findings, 'limitations': limits}
