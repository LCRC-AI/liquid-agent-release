"""Explicit installed-storage acceptance adopts only owned disposable Windows tests."""
from pathlib import Path
import importlib.util
import json
import os
import subprocess

import pytest


@pytest.fixture
def acceptance():
    path = Path(__file__).resolve().parents[1] / "scripts/release_acceptance.py"
    spec = importlib.util.spec_from_file_location("installed_storage_acceptance_fixtures", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(params=["nested", "legacy-siblings"])
def owned_storage(tmp_path, request):
    root = tmp_path / "disposable-owned-installation"
    root.mkdir()
    if request.param == "nested":
        prefix = root / "LIQUID-Agent"
        prefix.mkdir()
        data, temp = prefix / "Data", prefix / "Temp"
    else:
        data, temp = root / "LIQUID-Agent-Data", root / "LIQUID-Agent-Temp"
    data.mkdir(); temp.mkdir()
    info = root.stat()
    owner = {"owner": "liquid-agent.setup-ui-acceptance", "root": str(root), "run_id": "f" * 32,
             "device": info.st_dev, "inode": info.st_ino}
    (root / ".setup-test-owner.json").write_text(json.dumps(owner))
    (data / ".liquid-agent-user-data.json").write_text(json.dumps({"schema_version": 1, "path": str(data)}))
    (data / ".liquid-agent-installation.json").write_text(json.dumps({"schema_version": 1, "installation_id": "e" * 32}))
    (data / "credentials").mkdir()
    return root, data, temp, owner


@pytest.mark.skipif(os.name != "nt", reason="Native Windows installed-storage validation")
def test_exact_owned_layouts_use_production_paths_without_changing_original_env(acceptance, owned_storage):
    root, data, temp, owner = owned_storage
    marker = (root / ".setup-test-owner.json").read_bytes()
    selected = acceptance.validate_installed_acceptance_storage(data, temp)
    original = {"PATH": "restricted OS runtime", "TEMP": "old-test-temp", "TMPDIR": "old-test-temp",
                "LIQUIDBIOPSY_LLM_PROVIDER": "none", "LIQUID_AGENT_VAULT_KEY": "synthetic-vault-key"}
    env = acceptance.environment_for_installed_storage(original, selected)
    assert original["TEMP"] == "old-test-temp" and original["TMPDIR"] == "old-test-temp"
    assert all(env[key] == str(temp) for key in ("TEMP", "TMP", "TMPDIR"))
    assert env["LIQUID_AGENT_USER_DATA_DIR"] == env["LIQUIDBIOPSY_CONFIG_DIR"] == str(data)
    assert env["LIQUID_AGENT_USER_MEMORY_ROOT"] == str(data / "memory")
    assert env["LIQUID_BIOPSY_SKILLS_ROOT"] == str(data / "skills")
    assert env["PATH"] == original["PATH"] and env["LIQUIDBIOPSY_LLM_PROVIDER"] == "none"
    assert (root / ".setup-test-owner.json").read_bytes() == marker
    assert selected["owner"] == owner
    assert selected["root"] == root
    assert selected["storage_layout"] == ("nested" if data.name == "Data" else "legacy-siblings")


@pytest.mark.skipif(os.name != "nt", reason="Native Windows owner identity")
@pytest.mark.parametrize("field,value", [("owner", "ordinary-user-install"), ("root", "D:\\outside"),
    ("inode", 1), ("device", 1), ("run_id", "invalid"), ("schema_version", 2)])
def test_wrong_owner_or_entity_is_refused_and_preserved(acceptance, owned_storage, field, value):
    root, data, temp, owner = owned_storage
    owner[field] = value
    path = root / ".setup-test-owner.json"
    path.write_text(json.dumps(owner))
    before = path.read_bytes()
    with pytest.raises(AssertionError):
        acceptance.validate_installed_acceptance_storage(data, temp)
    assert path.read_bytes() == before and data.is_dir() and temp.is_dir()


@pytest.mark.skipif(os.name != "nt", reason="Native Windows selected storage binding")
@pytest.mark.parametrize("kind", ["missing-owner", "wrong-data-name", "other-parent", "relative", "wrong-app-marker",
                                  "inside-managed-runtime"])
def test_unowned_or_mismatched_storage_is_refused(acceptance, owned_storage, tmp_path, kind):
    root, data, temp, owner = owned_storage
    if kind == "missing-owner":
        (root / ".setup-test-owner.json").unlink()
    elif kind == "wrong-data-name":
        data = data.parent / "model-user-data"
        data.mkdir()
    elif kind == "other-parent":
        other = tmp_path / "other-installation"
        other.mkdir()
        temp = other / temp.name
        temp.mkdir()
    elif kind == "relative":
        data = Path(data.name)
    elif kind == "inside-managed-runtime":
        parent = root / "LIQUID-Agent/share/liquid-agent/versions/fake/runtime"
        parent.mkdir(parents=True)
        data, temp = parent / "Data", parent / "Temp"
        data.mkdir(); temp.mkdir()
    else:
        (data / ".liquid-agent-user-data.json").write_text('{"schema_version":1,"path":"D:\\\\outside"}')
    with pytest.raises((AssertionError, FileNotFoundError)):
        acceptance.validate_installed_acceptance_storage(data, temp)
    assert temp.is_dir()


@pytest.mark.skipif(os.name != "nt", reason="Native Windows saved-key refusal")
@pytest.mark.parametrize("file,key", [("credentials/llm_config.json", "api_key"),
                                      ("credentials/llm_config.json", "api_key_encrypted"),
                                      ("llm_config.json", "api_key")])
def test_saved_keys_are_refused_without_reading_vault_or_mutating_settings(acceptance, owned_storage, file, key):
    root, data, temp, owner = owned_storage
    path = data / file
    path.write_text(json.dumps({"providers": {"gemini": {key: "synthetic-secret-must-be-preserved"}}}))
    before = path.read_bytes()
    with pytest.raises(AssertionError, match="refuses saved provider credentials"):
        acceptance.validate_installed_acceptance_storage(data, temp)
    assert path.read_bytes() == before


def test_explicit_environment_refuses_inherited_real_credentials(acceptance, tmp_path):
    with pytest.raises(AssertionError, match="cannot inherit"):
        acceptance.environment_for_installed_storage({"GEMINI_API_KEY": "synthetic-secret"},
                                                     {"data": tmp_path, "temporary": tmp_path})


@pytest.mark.skipif(os.name != "nt", reason="Real Windows fixture junctions")
@pytest.mark.parametrize("place", ["data", "temp", "credentials"])
def test_reparse_storage_or_credentials_alias_preserves_target(acceptance, owned_storage, tmp_path, place):
    root, data, temp, owner = owned_storage
    outside = tmp_path / "protected-outside"
    outside.mkdir()
    target_file = outside / ("llm_config.json" if place == "credentials" else "protected.txt")
    target_file.write_text('{"providers":{"gemini":{"api_key":"private-fixture"}}}')
    alias = data if place == "data" else temp if place == "temp" else data / "credentials"
    if place == "data":
        for marker in alias.iterdir():
            if marker.is_file(): marker.unlink()
        (alias / "credentials").rmdir()
    alias.rmdir()
    shell = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    code = "New-Item -ItemType Junction -Path '" + str(alias).replace("'", "''") + "' -Target '" + str(outside).replace("'", "''") + "' | Out-Null"
    subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", code], capture_output=True, check=True)
    before = target_file.read_bytes()
    with pytest.raises(AssertionError, match="reparse"):
        acceptance.validate_installed_acceptance_storage(data, temp)
    assert target_file.read_bytes() == before and alias.is_junction()
    os.rmdir(alias)


@pytest.mark.parametrize("reported_temp_matches", [True, False])
def test_release_gate_binds_explicit_storage_and_rejects_substituted_scope(tmp_path, monkeypatch, reported_temp_matches):
    source = Path(__file__).resolve().parents[1] / "scripts/release/release_gate.py"
    spec = importlib.util.spec_from_file_location("installed_storage_release_gate_fixture", source)
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    fake_repo = tmp_path / "fixture-repository"
    (fake_repo / "scripts").mkdir(parents=True)
    (fake_repo / "scripts/release_acceptance.py").write_text("Synthetic nonexecuted runner fixture.")
    monkeypatch.setattr(gate, "REPO", fake_repo)
    data, temp = tmp_path / "LIQUID-Agent/Data", tmp_path / "LIQUID-Agent/Temp"
    calls = []
    def run(command, **kwargs):
        calls.append(command)
        assert command[command.index("--installed-user-data-dir") + 1] == str(data)
        assert command[command.index("--installed-temp-dir") + 1] == str(temp)
        report = Path(command[command.index("--report") + 1])
        report.write_text(json.dumps({"status": "passed", "model_generation_requests_sent": 0,
            "real_api_credentials_used": False, "temporary_data_removed": True,
            "agent_owned_services_stopped": True, "installed_storage": {
                "user_data": str(data), "temporary": str(temp) if reported_temp_matches else "D:\\substituted-temp"}}))
    monkeypatch.setattr(gate.subprocess, "run", run)
    arguments = dict(binary=tmp_path / "fixture-native.exe", resources=tmp_path / "fixture-runtime",
                     installed_user_data_dir=data, installed_temp_dir=temp)
    if reported_temp_matches:
        assert gate.require_runtime_acceptance(tmp_path / "reports", **arguments).is_file()
    else:
        with pytest.raises(RuntimeError, match="explicitly selected installed storage"):
            gate.require_runtime_acceptance(tmp_path / "reports", **arguments)
    assert len(calls) == 1
