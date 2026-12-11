"""Installer file-download bridge tests; no real keys, daemon or model weights."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest

from liquidbiopsy_agent import local_model_downloads as downloads
from liquidbiopsy_agent import local_setup as setup
from liquidbiopsy_agent import user_storage

RAW_METADATA = setup._download_profile_metadata


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    root = tmp_path / "Synthetic Data 用户"
    root.mkdir(mode=0o700)
    state = {"version": 1, "profiles": {}, "managed": {}}
    calls = {"created": [], "started": [], "shutdown": [], "failure": None, "interrupt": False}
    monkeypatch.setattr(user_storage, "config_root", lambda: root)
    monkeypatch.setattr(setup.lm, "read_config", lambda: state)
    monkeypatch.setattr(setup, "_download_profile_metadata", lambda: {"profiles": dict.fromkeys(state["profiles"]), "managed": state["managed"]})
    monkeypatch.setattr(setup, "detect_hardware", lambda: {
        "system": "Darwin", "runtime_supported": True, "memory_gib": 1, "available_gib": 0,
        "gpus": [], "unified_memory": True,
    })
    monkeypatch.setattr(setup, "disk_free", lambda _: 1000)
    monkeypatch.setattr(setup, "make_plan", lambda *_, **__: pytest.fail("No inference admission during downloads"))
    monkeypatch.setattr(downloads.LocalModelDownloadManager, "ensure_ready", lambda *_: pytest.fail("No inference load"))
    monkeypatch.setattr(setup.lm, "probe_profile", lambda *_: pytest.fail("No model probe"))
    catalog = downloads._catalog_specs()

    class FakeManager:
        def __init__(self, *, test_mode):
            assert test_mode is False
            calls["created"].append(test_mode)
            self.root = root / "models"
            self.status = {}

        def start(self, identifier):
            calls["started"].append(identifier)
            partial = self.root / ".downloads" / identifier / "model.part"
            partial.parent.mkdir(parents=True)
            partial.write_bytes(b"small synthetic partial, not model weights")
            if calls["interrupt"]:
                raise KeyboardInterrupt
            if identifier == calls["failure"]:
                self.status[identifier] = "failed"
            else:
                self.status[identifier] = "installed"
                state["profiles"][identifier] = {"id": identifier, "model": "synthetic-managed-alias", "runtime": "ollama"}

        def catalog(self):
            return {"models": [{"id": spec["id"], "status": self.status.get(spec["id"], "not_installed"),
                                "installed": spec["id"] in state["profiles"], "completed_bytes": 20, "total_bytes": 20}
                               for spec in catalog]}

        def shutdown(self):
            calls["shutdown"].append(True)

    monkeypatch.setattr(downloads, "LocalModelDownloadManager", FakeManager)
    return root, state, calls, catalog


def records(capsys):
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def test_full_reviewed_catalog_dry_run_is_download_only_with_low_memory_and_no_side_effects(isolated, capsys):
    root, state, calls, catalog = isolated
    assert setup.download_reviewed_models([row["model"] for row in catalog], str(root / "models"), dry_run=True) == 0
    plan, = records(capsys)
    assert len(plan["models"]) == len(catalog) and all(row["eligible"] for row in plan["models"])
    assert [(row["model"], row["id"]) for row in plan["models"]] == [(row["model"], row["id"]) for row in catalog]
    assert plan["memory_admission_performed"] is False and plan["inference_started"] is False
    assert not calls["created"] and not calls["started"] and not (root / "models").exists()
    assert state == {"version": 1, "profiles": {}, "managed": {}}


@pytest.mark.parametrize("tag", [
    "gemma4:e2b-it-q4_K_M", "gemma4:e4b-it-q4_K_M", "gemma4:12b-it-q4_K_M",
    "gemma4:26b-a4b-it-q4_K_M", "gemma4:31b-it-q4_K_M",
    "qwen3.6:35b-a3b-q4_K_M", "nemotron3:33b-q4_K_M",
])
def test_new_seven_cli_tags_use_stable_catalog_ids(isolated, capsys, tag):
    root, state, calls, catalog = isolated
    spec = next(row for row in catalog if row["model"] == tag)
    assert setup.main(["download", "--models-dir", str(root / "models"), "--model", tag, "--yes"]) == 0
    output = records(capsys)
    assert output[0]["models"][0]["id"] == spec["id"]
    assert output[-1]["installed"] == [{"id": spec["id"], "model": tag}]
    assert output[-1]["failed"] == [] and output[-1]["inference_started"] is False
    assert calls["started"] == [spec["id"]] and calls["created"] == [False] and calls["shutdown"] == [True]


def test_existing_alias_and_external_profile_are_skipped_without_overwrite_or_disclosure(isolated, capsys):
    root, state, calls, catalog = isolated
    existing, missing = catalog[1], catalog[-1]
    profile = {"id": existing["id"], "model": "private-custom-alias", "runtime": "compatible", "api_key": "synthetic-private-value"}
    state["profiles"][existing["id"]] = deepcopy(profile)
    assert setup.download_reviewed_models([existing["model"], missing["model"]], str(root / "models"), yes=True) == 0
    output = records(capsys)
    assert state["profiles"][existing["id"]] == profile
    assert calls["started"] == [missing["id"]]
    assert output[-1]["skipped"] == 1 and output[-1]["already_registered"] == [{"id": existing["id"], "model": existing["model"]}]
    assert "synthetic-private-value" not in json.dumps(output) and "private-custom-alias" not in json.dumps(output)


def test_all_existing_profiles_skip_unsupported_platform_and_disk_and_manager(isolated, monkeypatch, capsys):
    root, state, calls, catalog = isolated
    for row in catalog:
        state["profiles"][row["id"]] = {"id": row["id"], "model": "custom-alias"}
    before = deepcopy(state)
    monkeypatch.setattr(setup, "detect_hardware", lambda: {"system": "Other", "runtime_supported": False})
    monkeypatch.setattr(setup, "disk_free", lambda _: 0)
    assert setup.download_reviewed_models([row["model"] for row in catalog], str(root / "models"), yes=True) == 0
    assert records(capsys)[-1]["skipped"] == len(catalog) and state == before
    assert not calls["created"] and not calls["started"]


@pytest.mark.parametrize("kind", ["unsupported", "cumulative-disk"])
def test_whole_selection_is_rejected_before_any_manager_or_download(isolated, monkeypatch, capsys, kind):
    root, _, calls, catalog = isolated
    if kind == "unsupported":
        monkeypatch.setattr(setup, "detect_hardware", lambda: {"system": "Darwin", "runtime_supported": False})
    else:
        # Every individual largest download would fit, but the combined set cannot.
        monkeypatch.setattr(setup, "disk_free", lambda _: 80)
    with pytest.raises(ValueError, match="complete selected"):
        setup.download_reviewed_models([row["model"] for row in catalog], str(root / "models"), yes=True)
    assert not any(row["eligible"] for row in records(capsys)[0]["models"])
    assert not calls["created"] and not (root / "models").exists()


@pytest.mark.parametrize("models", [[], ["unreviewed:model"], ["qwen3.5:4b", "qwen3.5:4b"], [False], [{}]])
def test_unknown_duplicate_or_malformed_model_input_has_no_side_effects(isolated, models):
    root, _, calls, _ = isolated
    with pytest.raises(ValueError):
        setup.reviewed_download_plan(models, str(root / "models"))
    assert not calls["created"] and not (root / "models").exists()


@pytest.mark.parametrize("kind", ["relative", "other", "legacy-store", "dotdot", "symlink", "file"])
def test_wrong_or_linked_model_root_is_never_adopted(isolated, tmp_path, kind):
    root, _, calls, catalog = isolated
    target = root / "models"
    if kind == "relative": target = Path("models")
    elif kind == "other": target = tmp_path / "foreign-models"
    elif kind == "legacy-store": target = root / "models/ollama"
    elif kind == "dotdot": target = root / "other/../models"
    elif kind == "symlink":
        outside = tmp_path / "outside"; outside.mkdir()
        (outside / "sentinel").write_text("owner content")
        target.symlink_to(outside, target_is_directory=True)
    else: target.write_text("owner file")
    with pytest.raises(ValueError): setup.reviewed_download_plan([catalog[0]["model"]], str(target))
    assert not calls["created"]
    if kind == "symlink": assert (tmp_path / "outside/sentinel").read_text() == "owner content"
    if kind == "file": assert target.read_text() == "owner file"


def test_missing_authorization_and_testmode_environment_do_not_enable_fake_downloads(isolated, monkeypatch, capsys):
    root, _, calls, catalog = isolated
    with pytest.raises(ValueError, match="--yes"):
        setup.download_reviewed_models([catalog[0]["model"]], str(root / "models"))
    assert not calls["created"]
    monkeypatch.setenv("LIQUID_AGENT_LOCAL_MODEL_TEST_MODE", "1")
    assert setup.download_reviewed_models([catalog[0]["model"]], str(root / "models"), yes=True) == 0
    assert calls["created"] == [False]
    records(capsys)


@pytest.mark.parametrize("interrupt", [False, True])
def test_failure_or_interrupt_stops_owned_manager_and_preserves_profiles_partials(isolated, capsys, interrupt):
    root, state, calls, catalog = isolated
    first, failed, never_started = catalog[:3]
    state["profiles"][first["id"]] = {"id": first["id"], "model": "keep-alias"}
    before = deepcopy(state["profiles"])
    calls["failure"] = failed["id"]
    calls["interrupt"] = interrupt
    code = setup.download_reviewed_models([row["model"] for row in (first, failed, never_started)], str(root / "models"), yes=True)
    assert code == (130 if interrupt else 1)
    final = records(capsys)[-1]
    assert final["failed"] and final["partial_downloads_preserved"] is True
    assert state["profiles"] == before and calls["started"] == [failed["id"]] and calls["shutdown"] == [True]
    assert (root / "models/.downloads" / failed["id"] / "model.part").exists()


def test_foreign_or_legacy_managed_runtime_is_preserved_and_not_migrated(isolated):
    root, state, calls, catalog = isolated
    state["managed"] = {"binary": str(root / "models/ollama/runtime/v0.34.2/ollama"),
                        "models_dir": str(root / "models/ollama"), "port": 11435, "runtime_version": "v0.34.2"}
    before = deepcopy(state)
    with pytest.raises(ValueError, match="was preserved"):
        setup.reviewed_download_plan([catalog[-1]["model"]], str(root / "models"))
    assert state == before and not calls["created"]


@pytest.mark.parametrize("value", [None, False, ""])
def test_malformed_model_directory_value_is_refused_without_adopting_storage(isolated, value):
    _, _, calls, catalog = isolated
    with pytest.raises(ValueError): setup.reviewed_download_plan([catalog[0]["model"]], value)
    assert not calls["created"]


def test_malformed_managed_binary_metadata_is_refused_as_preserved(isolated):
    root, state, calls, catalog = isolated
    state["managed"] = {"binary": {}, "models_dir": str(root / "models/ollama"), "port": 11435, "runtime_version": "v0.34.2"}
    before = deepcopy(state)
    with pytest.raises(ValueError, match="was preserved"):
        setup.reviewed_download_plan([catalog[0]["model"]], str(root / "models"))
    assert state == before and not calls["created"]


def test_download_parser_does_not_accept_setup_inference_or_arbitrary_spec_flags(isolated):
    root, _, calls, catalog = isolated
    for flag in ("--interactive", "--install-runtime", "--models-list", "--download-only"):
        with pytest.raises(SystemExit):
            setup.parser().parse_args(["download", "--models-dir", str(root / "models"), "--model", catalog[0]["model"], flag])
    assert not calls["created"]


def test_real_metadata_dry_run_never_decrypts_migrates_or_uses_vault(isolated, monkeypatch, capsys):
    from liquidbiopsy_agent.agent import credential_vault
    root, _, calls, catalog = isolated
    path = root / "local_models.json"
    existing = catalog[1]
    raw = {"version": 1, "profiles": {existing["id"]: {"id": existing["id"], "model": "private-alias",
           "api_key": "synthetic-plaintext-secret"}}, "managed": {}}
    path.write_text(json.dumps(raw)); path.chmod(0o600)
    before = path.read_bytes(), path.stat().st_mtime_ns, path.stat().st_ino
    monkeypatch.setattr(setup, "_download_profile_metadata", RAW_METADATA)
    monkeypatch.setattr(setup.lm, "config_path", lambda: path)
    for name in ("read_config", "write_config"):
        monkeypatch.setattr(setup.lm, name, lambda *_, **__: pytest.fail("No decrypt/config write before authorization"))
    monkeypatch.setattr(credential_vault, "unseal", lambda *_: pytest.fail("No vault use during dry-run"))
    monkeypatch.setattr(credential_vault, "seal", lambda *_: pytest.fail("No vault write during dry-run"))
    assert setup.download_reviewed_models([existing["model"], catalog[-1]["model"]], str(root / "models"), dry_run=True) == 0
    output = records(capsys)
    assert output[0]["models"][0]["already_registered"] is True
    with pytest.raises(ValueError, match="--yes"):
        setup.download_reviewed_models([catalog[-1]["model"]], str(root / "models"))
    output += records(capsys)
    assert (path.read_bytes(), path.stat().st_mtime_ns, path.stat().st_ino) == before
    assert "synthetic-plaintext-secret" not in json.dumps(output) and "private-alias" not in json.dumps(output)
    assert not calls["created"] and not (root / "models").exists()


@pytest.mark.parametrize("kind", ["malformed", "symlink", "hardlink", "wrong-version", "wrong-profile-id", "public-permissions"])
def test_raw_metadata_refuses_unknown_or_linked_configuration_without_rewriting(isolated, monkeypatch, tmp_path, kind):
    root, _, calls, catalog = isolated
    path = root / "local_models.json"
    raw = {"version": 1, "profiles": {}, "managed": {}}
    if kind == "wrong-version": raw["version"] = 2
    if kind == "wrong-profile-id": raw["profiles"] = {"saved-id": {"id": "other-id"}}
    path.write_text("not JSON" if kind == "malformed" else json.dumps(raw))
    path.chmod(0o600)
    if kind == "public-permissions": path.chmod(0o644)
    outside = tmp_path / "protected-config"
    if kind == "symlink":
        path.rename(outside); path.symlink_to(outside)
    elif kind == "hardlink":
        import os
        os.link(path, outside)
    before = path.read_bytes()
    monkeypatch.setattr(setup, "_download_profile_metadata", RAW_METADATA)
    monkeypatch.setattr(setup.lm, "config_path", lambda: path)
    with pytest.raises(ValueError): setup.reviewed_download_plan([catalog[0]["model"]], str(root / "models"))
    assert path.read_bytes() == before and not calls["created"]
