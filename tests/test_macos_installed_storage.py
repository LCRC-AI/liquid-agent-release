"""POSIX selected storage belongs only to an explicitly disposable container."""
from pathlib import Path
import importlib.util
import json
import os
import shutil
import sys

import pytest


pytestmark = pytest.mark.skipif(os.name != "posix" or sys.platform not in {"darwin", "linux"},
                               reason="Native macOS/Linux selected-storage validation")


@pytest.fixture
def acceptance():
    path = Path(__file__).resolve().parents[1] / "scripts/release_acceptance.py"
    spec = importlib.util.spec_from_file_location("posix_installed_storage_acceptance_fixture", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def private_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    path.chmod(0o600)


@pytest.fixture
def owned_storage(tmp_path):
    parent = tmp_path.resolve() / "Applications with spaces 中文"
    parent.mkdir()
    root = parent / "LIQUID-Agent"
    root.mkdir(mode=0o700)
    data, temp = root / "Data", root / "Temp"
    data.mkdir(mode=0o700)
    temp.mkdir(mode=0o700)
    (data / "credentials").mkdir(mode=0o700)
    info = root.stat()
    owner = {"schema_version": 1, "owner": "liquid-agent.setup-ui-acceptance", "root": str(root),
             "run_id": "f" * 32, "device": info.st_dev, "inode": info.st_ino}
    private_json(root / ".setup-test-owner.json", owner)
    private_json(data / ".liquid-agent-user-data.json", {"schema_version": 1, "path": str(data)})
    private_json(data / ".liquid-agent-installation.json", {"schema_version": 1, "installation_id": "e" * 32})
    return root, data, temp, owner


def test_selected_container_identity_and_all_cache_environment(acceptance, owned_storage):
    root, data, temp, owner = owned_storage
    before = (root / ".setup-test-owner.json").read_bytes()
    storage = acceptance.validate_installed_acceptance_storage(data, temp)
    assert storage == {"root": root, "data": data, "temporary": temp, "owner": owner, "storage_layout": "nested"}
    assert storage["root"] != root.parent
    original = {"PATH": "restricted OS runtime", "TMPDIR": "old", "MPLCONFIGDIR": "old-mpl",
                "XDG_CACHE_HOME": "old-cache", "JOBLIB_TEMP_FOLDER": "old-joblib",
                "LIQUIDBIOPSY_LLM_PROVIDER": "none", "LIQUID_AGENT_VAULT_KEY": "synthetic-vault-key"}
    env = acceptance.environment_for_installed_storage(original, storage)
    assert original["TMPDIR"] == "old" and original["MPLCONFIGDIR"] == "old-mpl"
    assert all(env[name] == str(temp) for name in ("TEMP", "TMP", "TMPDIR"))
    assert env["MPLCONFIGDIR"] == str(temp / "matplotlib-cache")
    assert env["XDG_CACHE_HOME"] == str(temp / "cache")
    assert env["JOBLIB_TEMP_FOLDER"] == str(temp / "joblib-cache")
    assert env["LIQUID_AGENT_USER_DATA_DIR"] == env["LIQUIDBIOPSY_CONFIG_DIR"] == str(data)
    assert env["LIQUID_AGENT_USER_MEMORY_ROOT"] == str(data / "memory")
    assert env["LIQUID_BIOPSY_SKILLS_ROOT"] == str(data / "skills")
    assert env["PATH"] == original["PATH"]
    assert env["LIQUIDBIOPSY_LLM_PROVIDER"] == "none"
    assert env["LIQUID_AGENT_VAULT_KEY"] == original["LIQUID_AGENT_VAULT_KEY"]
    assert (root / ".setup-test-owner.json").read_bytes() == before


@pytest.mark.parametrize("field,value", [("owner", "ordinary-installation"), ("root", "/Applications"),
    ("device", -1), ("inode", -1), ("run_id", "invalid"), ("schema_version", 2),
    ("schema_version", True), ("run_id", 12345678901234567890123456789012), ("inode", True)])
def test_wrong_owner_and_entity_are_refused_without_changes(acceptance, owned_storage, field, value):
    root, data, temp, owner = owned_storage
    owner[field] = value
    marker = root / ".setup-test-owner.json"
    private_json(marker, owner)
    before = marker.read_bytes()
    with pytest.raises(AssertionError):
        acceptance.validate_installed_acceptance_storage(data, temp)
    assert marker.read_bytes() == before and data.is_dir() and temp.is_dir()


@pytest.mark.parametrize("kind", ["missing-owner", "owner-on-parent", "other-temp-parent", "wrong-data-name",
    "relative", "dotdot", "data-marker", "installation-marker", "inside-managed-runtime"])
def test_unowned_mismatched_or_managed_storage_is_refused(acceptance, owned_storage, kind):
    root, data, temp, owner = owned_storage
    if kind == "missing-owner":
        (root / ".setup-test-owner.json").unlink()
    elif kind == "owner-on-parent":
        (root / ".setup-test-owner.json").rename(root.parent / ".setup-test-owner.json")
    elif kind == "other-temp-parent":
        temp = root.parent / "Temp"
        temp.mkdir(mode=0o700)
    elif kind == "wrong-data-name":
        data = root / "model-user-data"
        data.mkdir(mode=0o700)
    elif kind == "relative":
        data = Path("LIQUID-Agent/Data")
    elif kind == "dotdot":
        data = root / "Temp/../Data"
    elif kind == "data-marker":
        private_json(data / ".liquid-agent-user-data.json", {"schema_version": 1, "path": "/outside"})
    elif kind == "installation-marker":
        private_json(data / ".liquid-agent-installation.json", {"schema_version": 1, "installation_id": "wrong"})
    else:
        managed = root / "share/liquid-agent/versions/fixture/runtime/LIQUID-Agent"
        managed.mkdir(parents=True, mode=0o700)
        data, temp = managed / "Data", managed / "Temp"
        data.mkdir(mode=0o700)
        temp.mkdir(mode=0o700)
    with pytest.raises((AssertionError, OSError)):
        acceptance.validate_installed_acceptance_storage(data, temp)
    assert temp.is_dir()


@pytest.mark.parametrize("place", ["root", "data", "temp", "credentials", "owner", "data-marker", "installation-marker"])
def test_symlinks_in_storage_and_settings_are_refused(acceptance, owned_storage, place):
    root, data, temp, owner = owned_storage
    paths = {"root": root, "data": data, "temp": temp, "credentials": data / "credentials",
             "owner": root / ".setup-test-owner.json", "data-marker": data / ".liquid-agent-user-data.json",
             "installation-marker": data / ".liquid-agent-installation.json"}
    original = paths[place]
    target = original.with_name(original.name + "-protected-original")
    original.rename(target)
    original.symlink_to(target.name, target_is_directory=target.is_dir())
    before = target.read_bytes() if target.is_file() else None
    with pytest.raises((AssertionError, OSError)):
        acceptance.validate_installed_acceptance_storage(data, temp)
    assert original.is_symlink() and target.exists()
    if before is not None:
        assert target.read_bytes() == before


def test_symlink_ancestor_is_refused_even_when_it_resolves_to_valid_storage(acceptance, owned_storage):
    root, data, temp, owner = owned_storage
    alias = root.parent.with_name("linked-parent")
    alias.symlink_to(root.parent.name, target_is_directory=True)
    with pytest.raises((AssertionError, OSError)):
        acceptance.validate_installed_acceptance_storage(alias / "LIQUID-Agent/Data", alias / "LIQUID-Agent/Temp")
    assert alias.is_symlink() and data.is_dir()


@pytest.mark.parametrize("place", ["root", "data", "temp", "credentials", "owner", "data-marker", "installation-marker"])
def test_broad_permissions_are_refused_and_preserved(acceptance, owned_storage, place):
    root, data, temp, owner = owned_storage
    path = {"root": root, "data": data, "temp": temp, "credentials": data / "credentials",
            "owner": root / ".setup-test-owner.json", "data-marker": data / ".liquid-agent-user-data.json",
            "installation-marker": data / ".liquid-agent-installation.json"}[place]
    path.chmod(0o755 if path.is_dir() else 0o644)
    before = path.stat().st_mode
    with pytest.raises(AssertionError, match="private"):
        acceptance.validate_installed_acceptance_storage(data, temp)
    assert path.stat().st_mode == before


@pytest.mark.parametrize("place", ["owner", "data-marker", "installation-marker", "credentials"])
def test_hardlinked_settings_are_refused_without_following_or_unlinking(acceptance, owned_storage, place):
    root, data, temp, owner = owned_storage
    path = {"owner": root / ".setup-test-owner.json", "data-marker": data / ".liquid-agent-user-data.json",
            "installation-marker": data / ".liquid-agent-installation.json",
            "credentials": data / "credentials/llm_config.json"}[place]
    if place == "credentials":
        private_json(path, {"providers": {}})
    alias = root.parent / (place + "-outside-hardlink")
    os.link(path, alias)
    before = alias.read_bytes()
    with pytest.raises(AssertionError, match="singly linked"):
        acceptance.validate_installed_acceptance_storage(data, temp)
    assert alias.read_bytes() == before and path.stat().st_nlink == 2


@pytest.mark.parametrize("file,key", [("credentials/llm_config.json", "api_key"),
    ("credentials/llm_config.json", "api_key_encrypted"), ("llm_config.json", "access_token"),
    ("llm_config.json", "refresh_token")])
def test_saved_credentials_are_refused_without_decrypting_or_logging(acceptance, owned_storage, file, key):
    root, data, temp, owner = owned_storage
    path = data / file
    secret = "synthetic-secret-must-not-be-output"
    private_json(path, {"profiles": [{"nested": {key: secret}}]})
    before = path.read_bytes()
    with pytest.raises(AssertionError, match="refuses saved provider credentials") as exc:
        acceptance.validate_installed_acceptance_storage(data, temp)
    assert secret not in str(exc.value) and path.read_bytes() == before


@pytest.mark.parametrize("contents", ["[1, 2]", "not JSON", '{"padding":"' + "x" * 262144 + '"}'])
def test_invalid_or_oversized_controller_json_is_refused(acceptance, owned_storage, contents):
    root, data, temp, owner = owned_storage
    marker = root / ".setup-test-owner.json"
    marker.write_text(contents)
    marker.chmod(0o600)
    before = marker.read_bytes()
    with pytest.raises(AssertionError):
        acceptance.validate_installed_acceptance_storage(data, temp)
    assert marker.read_bytes() == before


def test_only_native_supported_posix_platforms_are_accepted(acceptance, owned_storage, monkeypatch):
    root, data, temp, owner = owned_storage
    monkeypatch.setattr(acceptance.sys, "platform", "freebsd13")
    with pytest.raises(AssertionError, match="only on macOS and Linux"):
        acceptance.validate_posix_installed_acceptance_storage(data, temp)


def test_real_home_root_is_never_adopted(acceptance, owned_storage, monkeypatch):
    root, data, temp, owner = owned_storage
    monkeypatch.setattr(acceptance.Path, "home", lambda: root)
    with pytest.raises(AssertionError, match="disposable container"):
        acceptance.validate_posix_installed_acceptance_storage(data, temp)


def test_different_current_uid_cannot_adopt_private_storage(acceptance, owned_storage, monkeypatch):
    root, data, temp, owner = owned_storage
    actual_uid = os.geteuid()
    monkeypatch.setattr(acceptance.os, "geteuid", lambda: actual_uid + 1)
    with pytest.raises(AssertionError, match="current-user-owned"):
        acceptance.validate_posix_installed_acceptance_storage(data, temp)


def test_controller_file_changed_during_read_is_refused_and_preserved(acceptance, owned_storage, monkeypatch):
    root, data, temp, owner = owned_storage
    marker = root / ".setup-test-owner.json"
    loads = acceptance.json.loads
    modified = []
    def change_after_parse(contents):
        value = loads(contents)
        if not modified:
            marker.write_bytes(marker.read_bytes() + b" ")
            modified.append(marker.read_bytes())
        return value
    monkeypatch.setattr(acceptance.json, "loads", change_after_parse)
    with pytest.raises(AssertionError, match="modified ownership/settings"):
        acceptance.validate_posix_installed_acceptance_storage(data, temp)
    assert marker.read_bytes() == modified[0]


def test_container_replaced_during_read_is_refused_without_removing_either(acceptance, owned_storage, monkeypatch):
    root, data, temp, owner = owned_storage
    original = root.with_name("LIQUID-Agent-protected-original")
    loads = acceptance.json.loads
    replaced = []
    def replace_after_parse(contents):
        value = loads(contents)
        if not replaced:
            root.rename(original)
            shutil.copytree(original, root)
            replaced.append(True)
        return value
    monkeypatch.setattr(acceptance.json, "loads", replace_after_parse)
    with pytest.raises(AssertionError, match="storage entity or permissions changed"):
        acceptance.validate_posix_installed_acceptance_storage(data, temp)
    assert root.is_dir() and original.is_dir() and data.is_dir()


@pytest.mark.parametrize("api_key", ["OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY",
                                      "LIQUID_AGENT_INHERITED_OPENAI_API_KEY"])
def test_selected_environment_never_inherits_provider_keys(acceptance, owned_storage, api_key):
    root, data, temp, owner = owned_storage
    with pytest.raises(AssertionError, match="cannot inherit"):
        acceptance.environment_for_installed_storage({api_key: "synthetic-secret"}, {"data": data, "temporary": temp})
