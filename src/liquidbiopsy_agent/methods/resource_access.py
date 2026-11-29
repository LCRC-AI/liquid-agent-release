"""Host-reviewed research resource scope, separate from scientific tool input.

This is an integrity and workflow boundary, not a license determination or an
automatic permission grant. Only a host operator can register a previously
reviewed internal-reference purpose. No model tool writes this registry.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat

REVIEWED_METHODS = frozenset({"cfrna_exai", "cfrna_genellm", "fragment_length_tumor_fraction", "cfrna_peak_cnn"})
REVIEWED_PURPOSES = {
    "internal_original_conformity": (
        REVIEWED_METHODS,
        "unchanged_local_internal_reference_only_no_redistribution_no_clinical_use"),
    "internal_independent_length_training": (
        frozenset({"fragment_length_tumor_fraction"}),
        "local_internal_independent_length_training_with_reviewed_region_rights_no_redistribution_no_clinical_use"),
    "internal_independent_length_inference": (
        frozenset({"fragment_length_tumor_fraction"}),
        "local_internal_independent_length_inference_with_reviewed_region_rights_no_redistribution_no_clinical_use"),
}


@dataclass(frozen=True)
class ReviewedResourceGrant:
    method_id: str
    purpose: str
    grant_id: str
    license: str
    resource_sha256: tuple[tuple[str, str], ...]
    registry_sha256: str


def reviewed_resource_grant(method_id: str, hashes: dict[str, str], *,
                            purpose: str = "internal_original_conformity") -> ReviewedResourceGrant | None:
    """Read one exact host scope; model-supplied manifests cannot authorize it.

    Missing/invalid/unsafe registries fail closed. The scientific controller
    still checks actual bytes, compatible inputs and execution authorization.
    Registered scope never enables redistribution, adaptation or clinical use.
    """
    policy = REVIEWED_PURPOSES.get(purpose)
    if policy is None or method_id not in policy[0]:
        return None
    if not isinstance(hashes, dict) or not 1 <= len(hashes) <= 64 or any(
            not isinstance(k, str) or not re.fullmatch(r"[A-Za-z0-9_./-]{1,160}", k)
            or not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{64}", v) for k, v in hashes.items()):
        return None
    configured = os.environ.get("LIQUID_AGENT_REVIEWED_RESOURCE_GRANTS")
    path = Path(configured).expanduser() if configured else Path.home() / ".config/liquid-agent/reviewed-scientific-resources.json"
    try:
        # Preserve raw path evidence before resolve; host registry cannot be an
        # uploaded-source symlink or group/world-writable shared capability.
        if not path.is_absolute() or any(p.is_symlink() for p in (path, *path.parents)):
            return None
        before = path.stat()
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= 64000:
            return None
        if os.name != "nt" and (before.st_uid != os.getuid() or stat.S_IMODE(before.st_mode) & 0o077):
            return None
        payload = path.read_bytes()
        after = path.stat()
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
            return None
        body = json.loads(payload)
        if not isinstance(body, dict) or set(body) != {"version", "grants"} or body["version"] != 1:
            return None
        grants = body["grants"]
        if not isinstance(grants, list) or not 1 <= len(grants) <= 32:
            return None
        matches = []
        for grant in grants:
            if not isinstance(grant, dict) or set(grant) != {"method_id", "purpose", "grant_id", "license", "resource_sha256", "reviewed_scope"}:
                return None
            if grant["method_id"] != method_id or grant["purpose"] != purpose or grant["resource_sha256"] != hashes:
                continue
            if grant["reviewed_scope"] != policy[1]:
                continue
            if not isinstance(grant["grant_id"], str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", grant["grant_id"]):
                continue
            if not isinstance(grant["license"], str) or not 1 <= len(grant["license"]) <= 160:
                continue
            matches.append(grant)
        if len(matches) != 1:
            return None
        grant = matches[0]
        return ReviewedResourceGrant(method_id, purpose, grant["grant_id"], grant["license"],
            tuple(sorted(hashes.items())), hashlib.sha256(payload).hexdigest())
    except (OSError, ValueError, TypeError, RuntimeError):
        return None
