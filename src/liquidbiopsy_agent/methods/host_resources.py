"""Resolve reviewed research capabilities from host settings, never tool JSON."""
from __future__ import annotations

import os
from pathlib import Path


def trusted_exai_resources(source: str | Path, workspace: str | Path, spec=None):
    """Revalidate the unchanged original source and exact internal Exai scope."""
    from liquidbiopsy_agent.analysis.exai_task_adapter import (
        TrustedExaiResearchResources, _safe_path, _files, _hash, read_exai_task_manifest,
    )
    from liquidbiopsy_agent.analysis.cfrna_exai import ORIGINAL_CODE_HASHES
    from .resource_access import reviewed_resource_grant
    configured = os.environ.get("LIQUID_AGENT_EXAI_RESOURCE_ROOT")
    code_root = os.environ.get("LIQUID_AGENT_EXAI_SOURCE_ROOT")
    if not configured or not code_root:
        return None
    try:
        declared, code_declared = Path(configured).expanduser(), Path(code_root).expanduser()
        if not declared.is_absolute() or not code_declared.is_absolute():
            return None
        curated, code, owner, source = map(_safe_path, (declared, code_declared, workspace, source))
        if not curated.is_dir() or not code.is_dir() or owner.is_relative_to(curated) or owner.is_relative_to(code):
            return None
        if spec is None:
            spec, paths, hashes, _ = read_exai_task_manifest(source)
        else:
            paths = _files(source.parent if source.is_file() else source, spec)
            hashes = {role: _hash(paths[role]) for role in ("architecture", "weights")}
        resource_hashes = {role: hashes[role] for role in ("architecture", "weights")}
        if any(not (path.is_relative_to(curated) or path.is_relative_to(owner / "method_inputs")) for path in paths.values()):
            return None
        for relative, expected in ORIGINAL_CODE_HASHES.items():
            path = _safe_path(code / relative)
            if not path.is_file() or path.stat().st_nlink != 1 or _hash(path) != expected:
                return None
            resource_hashes["source/" + relative] = expected
        grant = reviewed_resource_grant("cfrna_exai", resource_hashes)
        if grant is None or grant.license != "CC-BY-NC-ND-4.0":
            return None
        return TrustedExaiResearchResources(grant.grant_id, curated, owner, code,
            grant.resource_sha256, grant.registry_sha256, grant.purpose, grant.license)
    except (OSError, ValueError, RuntimeError, TypeError):
        return None


def trusted_genellm_resources(workspace: str | Path):
    """Only a host setting selects the separately reviewed GeneLLM originals."""
    configured = os.environ.get("LIQUID_AGENT_GENELLM_RESOURCE_ROOT")
    if not configured:
        return None
    try:
        from liquidbiopsy_agent.analysis.genellm_task_adapter import trusted_genellm_resources as resolve
        declared = Path(configured).expanduser()
        if not declared.is_absolute():
            return None
        return resolve(declared, workspace)
    except (OSError, ValueError, RuntimeError, TypeError):
        return None


def trusted_fragle_resources(source: str | Path, workspace: str | Path, spec=None):
    """Reconstruct an exact, revocable host scope for one owned workspace.

    Neither uploaded JSON nor an LLM selects this curated root or registers a
    grant. Absence and invalid settings remain blocked; this never writes rights.
    """
    from liquidbiopsy_agent.analysis.ddpcr_task_adapter import _safe_path
    from liquidbiopsy_agent.analysis.fragle_task_adapter import (
        RESOURCE_ROLES, TrustedFragleResearchResources, _paths, _hash, read_fragle_task_manifest,
    )
    from .resource_access import reviewed_resource_grant
    configured = os.environ.get("LIQUID_AGENT_FRAGLE_RESOURCE_ROOT")
    if not configured:
        return None
    try:
        declared = Path(configured).expanduser()
        if not declared.is_absolute():
            return None
        curated, owner, source = map(_safe_path, (declared, workspace, source))
        if not curated.is_dir():
            return None
        if spec is None:
            spec, paths, hashes, _ = read_fragle_task_manifest(source)
        else:
            if source.is_file():
                source = source.parent
            paths = _paths(source, spec)
            hashes = {role: _hash(paths[role]) for role in RESOURCE_ROLES}
        resource_hashes = {role: hashes[role] for role in RESOURCE_ROLES}
        if any(not (paths[role].is_relative_to(curated) or paths[role].is_relative_to(owner / "method_inputs")) for role in RESOURCE_ROLES):
            return None
        grant = reviewed_resource_grant("fragment_length_tumor_fraction", resource_hashes)
        if grant is None or grant.license != "CC-BY-NC-SA-4.0":
            return None
        return TrustedFragleResearchResources(grant.grant_id, curated, owner, grant.resource_sha256,
            grant.registry_sha256, grant.purpose, grant.license)
    except (OSError, ValueError, RuntimeError, TypeError):
        return None


def trusted_independent_length_resources(source: str | Path, workspace: str | Path, spec=None):
    """Resolve exact own-model input rights from the host, never scientific JSON.

    Training and inference use different reviewed purposes. Each resolution
    hashes the actual files and original configuration and issues a bounded
    workspace/source capability. A saved receipt alone cannot supply rights.
    """
    import hashlib
    import time
    from liquidbiopsy_agent.analysis.independent_length_task_adapter import (
        IndependentLengthConfiguration, TrustedIndependentLengthResources,
        TRAIN_PURPOSE, INFER_PURPOSE, METHOD_ID, _paths,
    )
    from liquidbiopsy_agent.analysis.independent_length_model import _json_bytes, _json_read
    from liquidbiopsy_agent.analysis.ddpcr_task_adapter import _safe_path, _hash
    from .resource_access import reviewed_resource_grant
    try:
        owner, source = map(_safe_path, (workspace, source))
        if not owner.is_dir():
            return None
        if spec is None:
            if not source.is_relative_to(owner / "method_inputs"):
                return None
            receipt = _json_read(source.parent / ".snapshot.json")
            if receipt.get("workspace_root") != str(owner):
                return None
            spec = IndependentLengthConfiguration.model_validate(_json_read(source))
            original = IndependentLengthConfiguration.model_validate(receipt["original_configuration"])
            original_source = _safe_path(receipt["source_root"])
            paths = _paths(source.parent, spec, owner)
            original_paths = _paths(original_source, original, owner)
            hashes = {role: _hash(path) for role, path in paths.items()}
            if hashes != {role: _hash(path) for role, path in original_paths.items()}:
                return None
        else:
            if not isinstance(spec, IndependentLengthConfiguration) or not source.is_dir():
                return None
            original, original_source = spec, source
            hashes = {role: _hash(path) for role, path in _paths(source, spec, owner).items()}
        hashes["configuration"] = hashlib.sha256(_json_bytes(original.model_dump())).hexdigest()
        purpose = TRAIN_PURPOSE if spec.operation == "train" else INFER_PURPOSE
        grant = reviewed_resource_grant(METHOD_ID, hashes, purpose=purpose)
        if grant is None:
            return None
        issued = time.time()
        return TrustedIndependentLengthResources(grant, original_source, owner, issued, issued + 600)
    except (OSError, ValueError, RuntimeError, TypeError, KeyError):
        return None
