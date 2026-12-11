import json
import pytest
from liquidbiopsy_agent.methods.resource_access import reviewed_resource_grant


def registry(tmp_path, monkeypatch):
    path = tmp_path / "host-reviewed.json"
    hashes = {"weights": "a" * 64, "architecture": "b" * 64}
    grant = {"method_id": "cfrna_exai", "purpose": "internal_original_conformity", "grant_id": "audited-reference",
        "license": "CC-BY-NC-ND-4.0", "resource_sha256": hashes,
        "reviewed_scope": "unchanged_local_internal_reference_only_no_redistribution_no_clinical_use"}
    path.write_text(json.dumps({"version": 1, "grants": [grant]})); path.chmod(0o600)
    monkeypatch.setenv("LIQUID_AGENT_REVIEWED_RESOURCE_GRANTS", str(path))
    return path, hashes, grant


def test_exact_host_method_hash_and_purpose_scope_only(tmp_path, monkeypatch):
    path, hashes, _ = registry(tmp_path, monkeypatch)
    result = reviewed_resource_grant("cfrna_exai", hashes)
    assert result and result.grant_id == "audited-reference" and len(result.registry_sha256) == 64
    assert reviewed_resource_grant("cfrna_exai", {**hashes, "weights": "c" * 64}) is None
    assert reviewed_resource_grant("cfrna_genellm", hashes) is None
    assert reviewed_resource_grant("cfrna_exai", hashes, purpose="commercial_inference") is None
    assert reviewed_resource_grant("unknown_method", hashes) is None
    path.unlink()
    assert reviewed_resource_grant("cfrna_exai", hashes) is None


@pytest.mark.parametrize("change", ["duplicate", "model_bool", "invalid_scope", "invalid_hash", "oversize", "world_readable", "symlink"])
def test_unsafe_or_ambiguous_resource_grants_fail_closed(tmp_path, monkeypatch, change):
    path, hashes, grant = registry(tmp_path, monkeypatch)
    if change == "duplicate":
        path.write_text(json.dumps({"version": 1, "grants": [grant, grant]}))
    elif change == "model_bool":
        grant["research_permission_confirmed"] = True
        path.write_text(json.dumps({"version": 1, "grants": [grant]}))
    elif change == "invalid_scope":
        grant["reviewed_scope"] = "anything_allowed"
        path.write_text(json.dumps({"version": 1, "grants": [grant]}))
    elif change == "invalid_hash":
        hashes["weights"] = "not-a-hash"
    elif change == "oversize":
        path.write_text(" " * 64001)
    elif change == "world_readable":
        path.chmod(0o644)
    else:
        link = tmp_path / "uploaded.json"; link.symlink_to(path)
        monkeypatch.setenv("LIQUID_AGENT_REVIEWED_RESOURCE_GRANTS", str(link))
    assert reviewed_resource_grant("cfrna_exai", hashes) is None


@pytest.mark.parametrize("purpose", ["internal_independent_length_training", "internal_independent_length_inference"])
def test_independent_length_requires_its_separate_exact_host_scope(tmp_path, monkeypatch, purpose):
    from liquidbiopsy_agent.methods.resource_access import REVIEWED_PURPOSES
    path, hashes, grant = registry(tmp_path, monkeypatch)
    grant["method_id"] = "fragment_length_tumor_fraction"
    path.write_text(json.dumps({"version": 1, "grants": [grant]}))
    assert reviewed_resource_grant(grant["method_id"], hashes)
    assert reviewed_resource_grant(grant["method_id"], hashes, purpose=purpose) is None
    grant.update(purpose=purpose, reviewed_scope=REVIEWED_PURPOSES[purpose][1])
    path.write_text(json.dumps({"version": 1, "grants": [grant]}))
    actual = reviewed_resource_grant(grant["method_id"], hashes, purpose=purpose)
    assert actual and actual.purpose == purpose
    assert reviewed_resource_grant(grant["method_id"], hashes) is None
    other = "internal_independent_length_inference" if purpose.endswith("training") else "internal_independent_length_training"
    assert reviewed_resource_grant(grant["method_id"], hashes, purpose=other) is None
    assert reviewed_resource_grant("cfrna_exai", hashes, purpose=purpose) is None
    assert reviewed_resource_grant(grant["method_id"], {**hashes, "configuration": "d" * 64}, purpose=purpose) is None
