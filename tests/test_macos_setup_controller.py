"""Synthetic controller safety tests; no actual Applications, GUI or DMG access.

Native installation ownership is mocked only to focus on cleanup/privacy guards.
The separately required actual installed runtime and desktop acceptance remain
independent release gates, never inferred from these small filesystem fixtures.
"""
from pathlib import Path
import base64
import hashlib
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
from types import SimpleNamespace

import pytest


pytestmark = pytest.mark.skipif(os.name != "posix" or sys.platform not in {"darwin", "linux"},
                               reason="Native POSIX cleanup/ownership guards")


@pytest.fixture
def controller():
    scripts = Path(__file__).resolve().parents[1] / "scripts/release"
    sys.path.insert(0, str(scripts))
    try:
        spec = importlib.util.spec_from_file_location("macos_setup_controller_fixtures", scripts / "accept_macos_setup.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    return module


def private_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    path.chmod(0o600)


@pytest.fixture
def disposable(controller, tmp_path, monkeypatch):
    work = tmp_path.resolve() / "candidate-work"
    work.mkdir(mode=0o700)
    mount = work / "mounted-dmg"
    mount.mkdir()
    mounted = mount / "LIQUID-Agent Installer synthetic.app"
    mounted.mkdir()
    (mounted / "synthetic-not-executable").write_bytes(b"Synthetic fixture only; never executed\n")
    reports = work / "build-reports"
    reports.mkdir()
    parent = tmp_path.resolve() / "synthetic Applications"
    parent.mkdir()
    root = parent / "LIQUID-Agent"
    root.mkdir(mode=0o700)
    data, temporary = root / "Data", root / "Temp"
    data.mkdir(mode=0o700)
    temporary.mkdir(mode=0o700)
    (data / "credentials").mkdir(mode=0o700)
    private_json(data / ".liquid-agent-user-data.json", {"schema_version": 1, "path": str(data)})
    private_json(data / ".liquid-agent-installation.json", {"schema_version": 1, "installation_id": "a" * 32})
    private_json(data / "credentials/llm_config.json", {"providers": {"gemini": {"api_key": ""}}})
    lock = temporary / ".liquid-agent-program.lock"
    lock.write_bytes(b"")
    lock.chmod(0o600)
    home = tmp_path.resolve() / "synthetic-home"
    home.mkdir(mode=0o700)
    original = b"# synthetic owner settings\nexport SYNTHETIC_KEEP=1\n"
    block = b"# >>> LIQUID-Agent PATH fixture >>>\n# synthetic fixture only\n# <<< LIQUID-Agent PATH fixture <<<\n"
    existing = home / ".zshrc"
    new = home / ".zprofile"
    existing.write_bytes(original + block)
    new.write_bytes(block)
    existing.chmod(0o600)
    new.chmod(0o600)
    profiles = [{"path": str(existing), "existed": True, "sha256": hashlib.sha256(original).hexdigest(), "mode": 0o600},
                {"path": str(new), "existed": False}]
    state = {"schema_version": 1, "run_id": "f" * 32, "root_was_absent": True,
             "installed_root_identity": controller.entity(root), "profiles": profiles, "mountpoint": str(mount)}
    record = {key: "a" * 64 for key in ("dmg_sha256", "payload_sha256", "manifest_sha256", "config_sha256",
                                        "native_sha256", "launcher_sha256")}
    record.update(installer_inventory=controller.setup.inventory(mounted), installer_app=str(mounted),
                  native_original_build_info={"version": "0.1.0", "platform": "macos-arm64"})
    binding = controller.setup.setup_artifact_binding(record)
    for name in ("gui", "lifecycle"):
        private_json(reports / (name + "-acceptance.json"), {"artifact_binding": binding, "temporary_data_removed": False})
    receipt = {"path_blocks": [{"path": str(path), "bytes": base64.b64encode(block).decode()} for path in (existing, new)]}
    receipt.update(schema=1, product="LIQUID-Agent", platform="macos-arm64",
                   nonce="01234567-89AB-CDEF-0123-456789ABCDEF", root=str(root), root_identity=controller.entity(root),
                   native_sha256=record["native_sha256"], launcher_sha256=record["launcher_sha256"],
                   manifest_sha256=record["manifest_sha256"], confirmed_command_conflicts=[])
    private_json(root / ".liquid-agent-installation.json", receipt)
    private_json(work / controller.STATE_NAME, state)
    monkeypatch.setattr(controller, "ROOT", root)
    real_load = controller.load
    monkeypatch.setattr(controller, "load", lambda _, **kwargs: (work, record, state, mounted))
    monkeypatch.setattr(controller, "installed", lambda *_, **kwargs: receipt)
    calls = []
    mount_state = {"mounted": True, "returncodes": []}
    monkeypatch.setattr(controller.os.path, "ismount", lambda path: Path(path) == mount and mount_state["mounted"])
    def command(argv, **kwargs):
        calls.append(list(map(str, argv)))
        assert list(map(str, argv)) == ["/usr/bin/hdiutil", "detach", str(mount)]
        code = mount_state["returncodes"].pop(0) if mount_state["returncodes"] else 0
        if not code:
            # Simulate only the disappearance of this tmp fixture's mounted
            # contents. No actual DMG, OS command or Applications access occurs.
            shutil.rmtree(mounted)
            mount_state["mounted"] = False
        return subprocess.CompletedProcess(argv, code, stdout="", stderr="synthetic busy mount" if code else "")
    monkeypatch.setattr(controller, "command", command)
    outside = parent / "protected-parent-sentinel.txt"
    outside.write_bytes(b"Never delete parent/outside files\n")
    return SimpleNamespace(work=work, root=root, data=data, temp=temporary, lock=lock, home=home,
                           existing=existing, new=new, original=original, block=block, state=state,
                           record=record, reports=reports, mount=mount, mounted=mounted, outside=outside,
                           calls=calls, mount_state=mount_state, real_load=real_load, receipt=receipt)


def synthetic_gui_binding(controller, disposable):
    """Explicitly synthetic prerequisites for report-shape/privacy tests only."""
    disposable.state.update(installation_nonce=disposable.receipt["nonce"],
        initial_install_method=controller.GUI_INSTALL_METHOD,
        gui_install_binding={"status": "bound", "actual_gui_install_observed": True,
            "full_gui_acceptance_passed": False, "artifact_binding": controller.setup.setup_artifact_binding(disposable.record),
            "root": str(disposable.root), "root_identity": controller.entity(disposable.root),
            "installation_nonce": disposable.receipt["nonce"], "observations": {name: True for name in controller.GUI_BIND_OBSERVATIONS},
            "observation_evidence": ["Synthetic prerequisite only; no actual desktop was inspected"],
            "confirmed_command_conflicts": [], "command_conflicts_explicitly_confirmed": False})


def test_clean_environment_drops_real_credentials_proxies_and_runtime_flags(controller, disposable, monkeypatch):
    for key in ("OPENAI_API_KEY", "GEMINI_API_KEY", "HF_TOKEN", "HTTPS_PROXY", "NODE_OPTIONS", "PYTHONPATH", "CODEX_HOME"):
        monkeypatch.setenv(key, "synthetic-private-value")
    env = controller.clean_env(disposable.work)
    assert env["PATH"] == "/usr/bin:/bin:/usr/sbin:/sbin"
    assert env["LIQUID_AGENT_NO_OPEN"] == "1"
    assert all(key not in env for key in ("OPENAI_API_KEY", "GEMINI_API_KEY", "HF_TOKEN", "HTTPS_PROXY",
                                          "NODE_OPTIONS", "PYTHONPATH", "CODEX_HOME"))


def native_download_plan_fixture(controller, disposable, monkeypatch, mutate=None, *, hardware=None):
    rows = controller.setup.models()
    calls = []
    hardware = hardware or {"system": "Darwin", "runtime_supported": True, "memory_gib": 1, "available_gib": 0}
    def planned(argv, **kwargs):
        calls.append(list(map(str, argv)))
        if argv == [disposable.root / "bin/liquid-agent", "local-models", "hardware"]:
            return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(hardware), stderr="")
        assert argv[:3] == [disposable.root / "bin/liquid-agent", "local-models", "download"]
        assert argv[4] == disposable.root / "Data/models" and argv[-1] == "--dry-run"
        row = next(item for item in rows if item["tag"] == argv[6])
        plan = {"type": "plan", "operation": "download_only", "memory_admission_performed": False,
                "inference_started": False, "models_dir": str(disposable.root / "Data/models"),
                "models": [{"id": row["id"], "model": row["tag"], "eligible": True, "already_registered": False}],
                "required_free_gib": round(6 + float(row["weights_gib"]) * 1.2, 3), "disk_free_gib": 100}
        if mutate:
            mutate(plan)
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(plan), stderr="")
    monkeypatch.setattr(controller, "command", planned)
    return rows, calls


def test_actual_native_download_plan_gate_checks_every_identity_without_loading_models(controller, disposable, monkeypatch):
    rows, calls = native_download_plan_fixture(controller, disposable, monkeypatch)
    report = controller.reviewed_download_plans(rows, {})
    assert len(report) == 11 and len(calls) == 12
    assert [item["id"] for item in report] == [row["id"] for row in rows]
    assert all(item["inference_started"] is False and item["memory_admission_performed"] is False for item in report)
    assert all(item["eligible"] is True and item["platform_supported"] is True for item in report)


@pytest.mark.parametrize("kind", ("memory", "inference", "wrong-id", "wrong-tag", "wrong-root"))
def test_actual_native_download_plan_gate_refuses_wrong_admission_or_identity(controller, disposable, monkeypatch, kind):
    def mutate(plan):
        if kind == "memory": plan["memory_admission_performed"] = True
        elif kind == "inference": plan["inference_started"] = True
        elif kind == "wrong-id": plan["models"][0]["id"] = "local-unreviewed"
        elif kind == "wrong-tag": plan["models"][0]["model"] = "unreviewed:tag"
        else: plan["models_dir"] = str(disposable.outside)
    rows, _ = native_download_plan_fixture(controller, disposable, monkeypatch, mutate)
    with pytest.raises(ValueError):
        controller.reviewed_download_plans(rows, {})


def test_actual_native_download_plan_gate_detects_private_state_mutation(controller, disposable, monkeypatch):
    path = disposable.data / "local_model_downloads.json"
    private_json(path, {"models": {}})
    def mutate(_):
        path.write_text('{"models":{"unexpected":{}}}')
    rows, _ = native_download_plan_fixture(controller, disposable, monkeypatch, mutate)
    with pytest.raises(ValueError, match="modified local profiles or download state"):
        controller.reviewed_download_plans(rows, {})


@pytest.mark.parametrize("kind", ("ram-ineligible", "eligible-integer", "registered-integer", "negative-disk", "nan-disk", "infinite-required", "boolean-disk", "wrong-required"))
def test_actual_native_download_plan_gate_rejects_bad_platform_disk_evidence(controller, disposable, monkeypatch, kind):
    def mutate(plan):
        if kind == "ram-ineligible": plan["models"][0]["eligible"] = False
        elif kind == "eligible-integer": plan["models"][0]["eligible"] = 1
        elif kind == "registered-integer": plan["models"][0]["already_registered"] = 0
        elif kind == "negative-disk": plan["disk_free_gib"] = -1
        elif kind == "nan-disk": plan["disk_free_gib"] = float("nan")
        elif kind == "infinite-required": plan["required_free_gib"] = float("inf")
        elif kind == "boolean-disk": plan["disk_free_gib"] = True
        else: plan["required_free_gib"] = 1
    rows, _ = native_download_plan_fixture(controller, disposable, monkeypatch, mutate)
    with pytest.raises(ValueError):
        controller.reviewed_download_plans(rows, {})


@pytest.mark.parametrize("kind", ("timestamp", "mode", "same-bytes-rewrite"))
def test_actual_native_download_plan_gate_detects_metadata_only_writes(controller, disposable, monkeypatch, kind):
    path = disposable.data / "local_models.json"
    private_json(path, {"version": 1, "profiles": {}, "managed": {}})
    before = path.read_bytes()
    def mutate(_):
        info = path.stat()
        if kind == "mode": path.chmod(0o400)
        elif kind == "same-bytes-rewrite": path.write_bytes(before)
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000_000))
    rows, _ = native_download_plan_fixture(controller, disposable, monkeypatch, mutate)
    with pytest.raises(ValueError, match="modified local profiles or download state"):
        controller.reviewed_download_plans(rows, {})


@pytest.mark.parametrize("kind", ("platform", "disk", "already-registered"))
def test_actual_native_download_plan_gate_allows_only_genuine_download_constraints(controller, disposable, monkeypatch, kind):
    hardware = {"system": "Darwin", "runtime_supported": kind not in {"platform", "already-registered"}, "memory_gib": 0, "available_gib": 0}
    def mutate(plan):
        if kind == "already-registered":
            plan["models"][0].update(already_registered=True, eligible=True)
            plan.update(required_free_gib=0, disk_free_gib=0)
        else:
            plan["models"][0]["eligible"] = False
            if kind == "disk": plan["disk_free_gib"] = 0
    rows, _ = native_download_plan_fixture(controller, disposable, monkeypatch, mutate, hardware=hardware)
    evidence = controller.reviewed_download_plans(rows, {})
    assert len(evidence) == 11
    assert all(row["eligible"] is (kind == "already-registered") for row in evidence)


@pytest.mark.parametrize("kind", ("missing", "duplicate-id", "unknown-tag", "wrong-order"))
def test_actual_native_download_plan_gate_requires_exact_catalog_before_calls(controller, disposable, monkeypatch, kind):
    rows, calls = native_download_plan_fixture(controller, disposable, monkeypatch)
    if kind == "missing": rows.pop()
    elif kind == "duplicate-id": rows[1]["id"] = rows[0]["id"]
    elif kind == "unknown-tag": rows[-1]["tag"] = "unreviewed:tag"
    else: rows.reverse()
    with pytest.raises(ValueError, match="complete reviewed catalog"):
        controller.reviewed_download_plans(rows, {})
    assert not calls


def test_cleanup_restores_only_exact_owned_blocks_and_removes_only_disposable_container(controller, disposable):
    icon = disposable.root / "Icon\r"
    icon.write_bytes(b"synthetic Finder custom icon")
    icon.chmod(0o600)
    controller.cleanup(disposable.work)
    assert not disposable.root.exists()
    assert disposable.existing.read_bytes() == disposable.original
    assert stat.S_IMODE(disposable.existing.stat().st_mode) == 0o600
    assert not disposable.new.exists() and not disposable.mount.exists()
    assert disposable.outside.read_bytes() == b"Never delete parent/outside files\n"
    assert disposable.calls == [["/usr/bin/hdiutil", "detach", str(disposable.mount)]]
    state = json.loads((disposable.work / controller.STATE_NAME).read_text())
    assert state["cleanup"]["installed_test_container_removed"] is True
    for name in ("gui", "lifecycle"):
        report = json.loads((disposable.reports / (name + "-acceptance.json")).read_text())
        assert report["temporary_data_removed"] is True
        assert report["controller_cleanup_sha256"] == controller.setup.digest(disposable.work / controller.STATE_NAME)


def test_web_smoke_never_substitutes_for_gui_or_fresh_shell_acceptance(controller, disposable, monkeypatch):
    for name in ("gui", "lifecycle"):
        (disposable.reports / (name + "-acceptance.json")).unlink()
    calls = []
    checks = {name: True for name in ("auto_free_port_excludes_8765", "cli_and_web_same_installation",
                                      "active_launch_refuses_reinstall", "page_close_protocol")}
    def smoke(work, receipt, base, env):
        calls.append((work, base, env))
        return checks
    monkeypatch.setattr(controller, "web_lifecycle", smoke)
    controller.web_smoke(disposable.work)
    report = json.loads((disposable.reports / "web-launcher-smoke.json").read_text())
    assert report["status"] == "passed" and report["checks"] == checks
    assert report["actual_browser_observed"] is False
    assert report["fresh_shell_path_verified"] is False
    assert report["temporary_data_removed"] is False
    assert report["model_generation_requests_sent"] == 0
    assert report["artifact_binding"] == controller.setup.setup_artifact_binding(disposable.record)
    assert "not full lifecycle or GUI acceptance" in report["scope"]
    assert calls[0][0] == disposable.work
    assert calls[0][1][0] == disposable.mounted / "Contents/Resources/bin/install-engine"
    assert calls[0][2]["LIQUID_AGENT_NO_OPEN"] == "1"
    assert not (disposable.reports / "gui-acceptance.json").exists()
    assert not (disposable.reports / "lifecycle-acceptance.json").exists()


def test_web_lifecycle_always_closes_owned_socket_on_reserved_port_refusal(controller, disposable, monkeypatch):
    class Socket:
        closed = False
        def bind(self, address):
            assert address == ("127.0.0.1", 0)
        def listen(self):
            pass
        def getsockname(self):
            return "127.0.0.1", 8765
        def close(self):
            self.closed = True
    owned = Socket()
    monkeypatch.setattr(controller.socket, "socket", lambda: owned)
    with pytest.raises(ValueError, match="reserved ephemeral port"):
        controller.web_lifecycle(disposable.work, {}, [], {})
    assert owned.closed
    assert not (disposable.data / "web-port.json").exists()


@pytest.mark.parametrize("missing", [("gui",), ("lifecycle",), ("gui", "lifecycle")])
def test_cleanup_before_desktop_acceptance_removes_test_data_without_creating_pass_reports(controller, disposable, missing):
    for name in missing:
        (disposable.reports / (name + "-acceptance.json")).unlink()
    controller.cleanup(disposable.work)
    assert not disposable.root.exists() and not disposable.mount.exists()
    assert disposable.existing.read_bytes() == disposable.original and not disposable.new.exists()
    assert disposable.outside.read_bytes() == b"Never delete parent/outside files\n"
    assert disposable.state["cleanup"]["temporary_data_removed"] is True
    assert disposable.state["cleanup"]["actual_dmg_detached"] is True
    for name in missing:
        assert not (disposable.reports / (name + "-acceptance.json")).exists()


def test_builder_still_refuses_missing_gui_report_after_successful_cleanup(controller, disposable, monkeypatch):
    # Only the report-availability contract is under test here. Original native
    # provenance verification has independent tests and is not performed by this
    # tiny synthetic fixture; this fixture never produces an accepted release.
    disposable.record["build_dir"] = str(disposable.work)
    disposable.state["build_owner_run"] = "d" * 32
    monkeypatch.setattr(controller.setup, "validate_build_binding", lambda *_: None)
    monkeypatch.setattr(controller.setup, "build_owner", lambda *_: {"run_id": "d" * 32})
    for name in ("native", "installed", "lifecycle"):
        report = controller.report_base(disposable.record)
        report["temporary_data_removed"] = True
        if name == "lifecycle":
            report["checks"] = {key: True for key in controller.setup.LIFECYCLE_CHECKS}
            report.update(model_download_dry_runs_preserved_private_metadata=True,
                reviewed_model_download_plans=[{"id": row["id"], "tag": row["tag"],
                    "models_dir": str(controller.setup.APPLICATION_ROOT / "Data/models"), "eligible": True,
                    "already_registered": False, "platform_system": "Darwin", "runtime_supported": True,
                    "platform_supported": True, "required_free_gib": round(6 + float(row["weights_gib"]) * 1.2, 3),
                    "disk_free_gib": 100, "memory_admission_performed": False, "inference_started": False}
                    for row in controller.setup.models()])
        private_json(disposable.reports / (name + "-acceptance.json"), report)
    missing = disposable.reports / "gui-acceptance.json"
    missing.unlink()
    controller.cleanup(disposable.work)
    args = SimpleNamespace(**{name + "_report": disposable.reports / (name + "-acceptance.json")
                              for name in ("native", "installed", "lifecycle", "gui")})
    with pytest.raises(FileNotFoundError) as exc:
        controller.setup.verified_acceptance(args, disposable.record,
                                             controller.setup.setup_artifact_binding(disposable.record))
    assert exc.value.filename == str(missing)
    assert not missing.exists()


@pytest.mark.parametrize("relative,key", [("credentials/llm_config.json", "api_key"),
    ("credentials/llm_config.json", "api_key_encrypted"), ("llm_config.json", "access_token"),
    ("llm_config.json", "refresh_token")])
def test_cleanup_refuses_actual_saved_credentials_and_leaves_everything(controller, disposable, relative, key):
    config = disposable.data / relative
    secret = "synthetic-secret-must-never-be-output"
    private_json(config, {"profiles": [{"nested": {key: secret}}]})
    before = config.read_bytes()
    profiles = [path.read_bytes() for path in (disposable.existing, disposable.new)]
    with pytest.raises(AssertionError, match="refuses saved provider credentials") as exc:
        controller.cleanup(disposable.work)
    assert secret not in str(exc.value) and config.read_bytes() == before
    assert disposable.root.is_dir() and disposable.mount.is_dir() and not disposable.calls
    assert [path.read_bytes() for path in (disposable.existing, disposable.new)] == profiles
    assert not (disposable.root / ".setup-test-owner.json").exists()


@pytest.mark.parametrize("kind", ["permission", "edited", "hardlink", "symlink"])
def test_cleanup_refuses_shell_changes_without_overwriting_or_deleting(controller, disposable, kind):
    path = disposable.existing
    outside = disposable.home / "protected-original-profile"
    if kind == "permission":
        path.chmod(0o640)
    elif kind == "edited":
        path.write_bytes(path.read_bytes() + b"# owner's new edit\n")
    elif kind == "hardlink":
        os.link(path, outside)
    else:
        path.rename(outside)
        path.symlink_to(outside.name)
    before = path.read_bytes()
    mode = path.stat().st_mode
    with pytest.raises(ValueError):
        controller.cleanup(disposable.work)
    assert path.read_bytes() == before and path.stat().st_mode == mode
    assert disposable.root.is_dir() and disposable.new.exists() and disposable.mount.is_dir()
    assert not disposable.calls
    if outside.exists():
        assert outside.read_bytes() == before


def test_cleanup_never_adopts_replaced_root_entity(controller, disposable):
    disposable.state["installed_root_identity"] = "0:0"
    with pytest.raises(ValueError, match="non-controller-owned"):
        controller.cleanup(disposable.work)
    assert disposable.root.is_dir() and disposable.mount.is_dir() and not disposable.calls


@pytest.mark.parametrize("kind", ["permission", "hardlink", "symlink", "active-lock"])
def test_cleanup_refuses_unknown_or_active_lock_before_mutations(controller, disposable, kind):
    outside = disposable.home / "protected-lock"
    held = None
    if kind == "permission":
        disposable.lock.chmod(0o644)
    elif kind == "hardlink":
        os.link(disposable.lock, outside)
    elif kind == "symlink":
        disposable.lock.rename(outside)
        disposable.lock.symlink_to(outside)
    else:
        import fcntl
        held = disposable.lock.open("r+")
        fcntl.flock(held, fcntl.LOCK_SH | fcntl.LOCK_NB)
    current = [path.read_bytes() for path in (disposable.existing, disposable.new)]
    try:
        with pytest.raises((ValueError, OSError)):
            controller.cleanup(disposable.work)
    finally:
        if held is not None:
            held.close()
    assert disposable.root.is_dir() and disposable.mount.is_dir() and not disposable.calls
    assert [path.read_bytes() for path in (disposable.existing, disposable.new)] == current
    if outside.exists():
        assert outside.read_bytes() == b""


def test_gui_report_cannot_pass_missing_desktop_observations(controller, disposable):
    before = (disposable.reports / "gui-acceptance.json").read_bytes()
    with pytest.raises(ValueError, match="Every required GUI observation"):
        controller.gui(disposable.work, list(controller.GUI_CHECKS[:-1]), ["synthetic nonexecuted observation"])
    assert (disposable.reports / "gui-acceptance.json").read_bytes() == before
    with pytest.raises(ValueError, match="actual desktop observation evidence"):
        controller.gui(disposable.work, list(controller.GUI_CHECKS), [])
    assert (disposable.reports / "gui-acceptance.json").read_bytes() == before


def test_gui_pass_still_reports_pending_cleanup_with_exact_candidate_binding(controller, disposable):
    synthetic_gui_binding(controller, disposable)
    cli = controller.report_base(disposable.record)
    cli.update(actual_pty=True, cli_help_command_processed=True, cli_exit_command_processed=True,
               agent_owned_services_stopped=True, temporary_data_removed=True)
    cli_path = disposable.reports / "interactive-cli-acceptance.json"
    private_json(cli_path, cli)
    controller.gui(disposable.work, list(controller.GUI_CHECKS), ["synthetic desktop-report structure fixture, not real acceptance"])
    report = json.loads((disposable.reports / "gui-acceptance.json").read_text())
    assert report["artifact_binding"] == controller.setup.setup_artifact_binding(disposable.record)
    assert report["dmg_sha256"] == disposable.record["dmg_sha256"]
    assert report["manifest_sha256"] == disposable.record["manifest_sha256"]
    assert report["temporary_data_removed"] is False
    assert report["real_api_credentials_used"] is False
    assert report["model_generation_requests_sent"] == 0
    assert report["real_model_weights_downloaded"] is False
    assert report["real_model_inference_tested"] is False
    assert report["interactive_cli_report_sha256"] == controller.setup.digest(cli_path)


def fail_detach(controller, disposable):
    disposable.mount_state["returncodes"] = [16]
    with pytest.raises(ValueError, match="close this installer and retry cleanup"):
        controller.cleanup(disposable.work)
    assert not disposable.root.exists()
    assert disposable.existing.read_bytes() == disposable.original
    assert not disposable.new.exists()
    state = json.loads((disposable.work / controller.STATE_NAME).read_text())
    assert state["cleanup_progress"]["phase"] == "detaching_dmg"
    assert "cleanup" not in state
    for name in ("gui", "lifecycle"):
        report = json.loads((disposable.reports / (name + "-acceptance.json")).read_text())
        assert report["temporary_data_removed"] is False
    return state


def test_cleanup_busy_detach_retry_never_rewrites_profiles_or_adopts_installation(controller, disposable, monkeypatch):
    fail_detach(controller, disposable)
    profile_before = controller.stable_stat_identity(disposable.existing.stat())
    monkeypatch.setattr(controller, "installed", lambda *_: pytest.fail("Removed installation must not be re-adopted"))
    controller.cleanup(disposable.work)
    assert controller.stable_stat_identity(disposable.existing.stat()) == profile_before
    assert not disposable.mount.exists()
    assert len(disposable.calls) == 2
    state = json.loads((disposable.work / controller.STATE_NAME).read_text())
    assert state["cleanup_progress"]["phase"] == "completed"
    assert state["cleanup"]["actual_dmg_detached"] is True


@pytest.mark.parametrize("kind", ["profile-edit", "profile-mode", "new-profile", "new-installation"])
def test_cleanup_retry_preserves_new_owner_changes(controller, disposable, kind):
    fail_detach(controller, disposable)
    if kind == "profile-edit":
        disposable.existing.write_bytes(disposable.original + b"# new owner edit\n")
    elif kind == "profile-mode":
        disposable.existing.chmod(0o640)
    elif kind == "new-profile":
        disposable.new.write_bytes(b"# new owner's profile\n")
    else:
        disposable.root.mkdir(mode=0o700)
        (disposable.root / "owner-content").write_bytes(b"New unrelated installation\n")
    profile = disposable.existing.read_bytes()
    with pytest.raises(ValueError, match="preserved"):
        controller.cleanup(disposable.work)
    assert disposable.existing.read_bytes() == profile
    assert len(disposable.calls) == 1 and disposable.mount.is_dir()
    if kind == "new-profile":
        assert disposable.new.read_bytes() == b"# new owner's profile\n"
    elif kind == "new-installation":
        assert (disposable.root / "owner-content").read_bytes() == b"New unrelated installation\n"


def test_cleanup_retry_accepts_already_detached_mount_without_command(controller, disposable, monkeypatch):
    fail_detach(controller, disposable)
    shutil.rmtree(disposable.mounted)
    disposable.mount_state["mounted"] = False
    monkeypatch.setattr(controller, "command", lambda *_: pytest.fail("Already detached mount must not be detached again"))
    controller.cleanup(disposable.work)
    assert not disposable.mount.exists()
    assert disposable.state["cleanup"]["actual_dmg_detached"] is True


def test_cleanup_completed_retry_is_idempotent(controller, disposable, monkeypatch):
    controller.cleanup(disposable.work)
    profile_before = controller.stable_stat_identity(disposable.existing.stat())
    monkeypatch.setattr(controller, "installed", lambda *_: pytest.fail("Completed cleanup cannot inspect a removed install"))
    monkeypatch.setattr(controller, "command", lambda *_: pytest.fail("Completed cleanup cannot detach again"))
    controller.cleanup(disposable.work)
    assert controller.stable_stat_identity(disposable.existing.stat()) == profile_before
    assert disposable.state["cleanup_progress"]["phase"] == "completed"


def test_cleanup_retry_rejects_stale_candidate_checkpoint(controller, disposable):
    fail_detach(controller, disposable)
    disposable.state["cleanup_progress"]["artifact_binding"]["dmg_sha256"] = "b" * 64
    with pytest.raises(ValueError, match="another run, candidate or installation"):
        controller.cleanup(disposable.work)
    assert disposable.mount.is_dir() and len(disposable.calls) == 1


def test_cleanup_profile_replacement_crash_resumes_from_exact_baseline(controller, disposable, monkeypatch):
    real_checkpoint = controller.cleanup_checkpoint
    armed = {"value": True}
    def interrupted(work, state, phase, **fields):
        if phase == "restoring_profiles" and fields.get("profiles_restored") and armed["value"]:
            armed["value"] = False
            raise OSError("Synthetic crash after profile restore, before checkpoint")
        return real_checkpoint(work, state, phase, **fields)
    monkeypatch.setattr(controller, "cleanup_checkpoint", interrupted)
    with pytest.raises(OSError, match="Synthetic crash"):
        controller.cleanup(disposable.work)
    assert disposable.root.is_dir() and disposable.existing.read_bytes() == disposable.original
    first_restored_info = controller.stable_stat_identity(disposable.existing.stat())
    # Re-read the persisted checkpoint to simulate a fresh controller process.
    disposable.state.clear()
    disposable.state.update(json.loads((disposable.work / controller.STATE_NAME).read_text()))
    controller.cleanup(disposable.work)
    assert controller.stable_stat_identity(disposable.existing.stat()) == first_restored_info
    assert not disposable.root.exists() and not disposable.mount.exists()


def stat_namespace(info):
    return SimpleNamespace(**{name: getattr(info, name) for name in dir(info) if name.startswith("st_")})


def test_cleanup_ignores_only_own_read_access_time_updates(controller, disposable, monkeypatch):
    actual_lstat = Path.lstat
    calls = {"value": 0}
    def access_time_updated(path, *args, **kwargs):
        info = actual_lstat(path, *args, **kwargs)
        if path != disposable.existing:
            return info
        calls["value"] += 1
        changed = stat_namespace(info)
        changed.st_atime += calls["value"]
        changed.st_atime_ns += calls["value"] * 1_000_000_000
        return changed
    monkeypatch.setattr(Path, "lstat", access_time_updated)
    controller.cleanup(disposable.work)
    assert calls["value"] > 1 and disposable.existing.read_bytes() == disposable.original
    assert not disposable.root.exists() and not disposable.mount.exists()


@pytest.mark.parametrize("field", ["st_dev", "st_ino", "st_mode", "st_uid", "st_gid", "st_nlink",
                                  "st_size", "st_mtime_ns", "st_ctime_ns", "st_flags"])
def test_stable_stat_identity_keeps_all_meaningful_change_guards(controller, disposable, field):
    before = stat_namespace(disposable.existing.stat())
    changed = stat_namespace(disposable.existing.stat())
    setattr(changed, field, getattr(changed, field, 0) + 1)
    assert controller.stable_stat_identity(before) != controller.stable_stat_identity(changed)


def load_fixture(controller, disposable):
    """Write enough synthetic candidate metadata to exercise the real loader."""
    dmg = disposable.work / "synthetic-never-attached.dmg"
    dmg.write_bytes(b"Not a real disk image\n")
    disposable.record.update(dmg=str(dmg), dmg_sha256=controller.setup.digest(dmg))
    disposable.state["build_owner_run"] = "d" * 32
    owner = {"root": str(disposable.work), "device": disposable.work.stat().st_dev,
             "inode": disposable.work.stat().st_ino, "run_id": "d" * 32}
    private_json(disposable.work / "setup-build.json", disposable.record)
    private_json(disposable.work / ".setup-build-owner.json", owner)
    private_json(disposable.work / controller.STATE_NAME, disposable.state)


@pytest.mark.parametrize("phase", [None, "restoring_profiles", "profiles_restored", "container_removed", "detaching_dmg", "completed"])
def test_real_loader_allows_unmounted_candidate_only_for_late_cleanup_resume(controller, disposable, phase):
    if phase:
        disposable.state["cleanup_progress"] = {"phase": phase}
    load_fixture(controller, disposable)
    disposable.mount_state["mounted"] = False
    with pytest.raises(ValueError, match="not mounted"):
        disposable.real_load(disposable.work)
    if phase in {"container_removed", "detaching_dmg", "completed"}:
        assert disposable.real_load(disposable.work, require_mounted=False)[0] == disposable.work
    else:
        with pytest.raises(ValueError, match="not mounted"):
            disposable.real_load(disposable.work, require_mounted=False)


def test_real_loader_rejects_mountpoint_outside_owned_candidate(controller, disposable):
    disposable.state["mountpoint"] = str(disposable.home)
    load_fixture(controller, disposable)
    with pytest.raises(ValueError, match="escaped"):
        disposable.real_load(disposable.work, require_mounted=False)


def test_real_loader_rejects_changed_mounted_installer(controller, disposable):
    load_fixture(controller, disposable)
    (disposable.mounted / "synthetic-not-executable").write_bytes(b"Changed synthetic installer\n")
    with pytest.raises(ValueError, match="installer bytes changed"):
        disposable.real_load(disposable.work, require_mounted=False)


@pytest.mark.parametrize("kind", ["not-pty", "no-help", "no-exit", "unclean", "real-credential", "stale-candidate"])
def test_gui_report_refuses_missing_or_untrusted_interactive_cli_proof(controller, disposable, kind):
    synthetic_gui_binding(controller, disposable)
    cli = controller.report_base(disposable.record)
    cli.update(actual_pty=True, cli_help_command_processed=True, cli_exit_command_processed=True,
               agent_owned_services_stopped=True, temporary_data_removed=True)
    changed = {"not-pty": "actual_pty", "no-help": "cli_help_command_processed",
               "no-exit": "cli_exit_command_processed", "unclean": "temporary_data_removed"}
    if kind in changed:
        cli[changed[kind]] = False
    elif kind == "real-credential":
        cli["real_api_credentials_used"] = True
    else:
        cli["artifact_binding"]["native_sha256"] = "b" * 64
    private_json(disposable.reports / "interactive-cli-acceptance.json", cli)
    before = (disposable.reports / "gui-acceptance.json").read_bytes()
    with pytest.raises(ValueError, match="interactive CLI evidence missing or stale"):
        controller.gui(disposable.work, list(controller.GUI_CHECKS), ["Synthetic report-only fixture; no GUI observed"])
    assert (disposable.reports / "gui-acceptance.json").read_bytes() == before


def ready_gui_bind(controller, disposable):
    disposable.state["installed_root_identity"] = None
    disposable.state.pop("installation_nonce", None)
    event = {"type": "result", "status": "success", "application_installed": True,
             "nonce": disposable.receipt["nonce"], "installation_root": str(disposable.root)}
    log = disposable.temp / "install-01234567-89AB-CDEF-0123-456789ABCDEF.log"
    event["log_path"] = str(log)
    log.write_bytes((json.dumps(event) + "\n").encode())
    log.chmod(0o600)
    (disposable.reports / "gui-acceptance.json").unlink()
    return log


def test_bind_gui_install_records_only_explicit_initial_binding_not_full_gui_pass(controller, disposable):
    log = ready_gui_bind(controller, disposable)
    controller.bind_gui_install(disposable.work, list(controller.GUI_BIND_OBSERVATIONS), ["Synthetic click/success fixture, not actual UI acceptance"])
    binding = disposable.state["gui_install_binding"]
    assert binding["status"] == "bound" and binding["full_gui_acceptance_passed"] is False
    assert binding["engine_success_log"]["sha256"] == controller.setup.digest(log)
    assert binding["receipt_sha256"] == controller.setup.digest(disposable.root / ".liquid-agent-installation.json")
    assert binding["artifact_binding"] == controller.setup.setup_artifact_binding(disposable.record)
    assert disposable.state["initial_install_method"] == controller.GUI_INSTALL_METHOD
    assert not (disposable.reports / "gui-acceptance.json").exists()


@pytest.mark.parametrize("kind", ["missing-observation", "no-evidence", "cli-method", "already-bound", "pending", "wrong-nonce", "partial-log"])
def test_bind_gui_install_refuses_unobserved_cli_partial_or_stale_installation(controller, disposable, kind):
    log = ready_gui_bind(controller, disposable)
    observations, evidence = list(controller.GUI_BIND_OBSERVATIONS), ["Synthetic observation fixture"]
    if kind == "missing-observation": observations.pop()
    elif kind == "no-evidence": evidence = []
    elif kind == "cli-method": disposable.state["initial_install_method"] = "actual mounted production engine CLI (not GUI evidence)"
    elif kind == "already-bound": disposable.state["installed_root_identity"] = controller.entity(disposable.root)
    elif kind == "pending": disposable.receipt["pending"] = True
    elif kind == "wrong-nonce": disposable.receipt["nonce"] = "Invalid-not-production-nonce"
    else:
        event = json.loads(log.read_text()); event["status"] = "partial"; private_json(log, event)
    before = (disposable.work / controller.STATE_NAME).read_bytes()
    with pytest.raises(ValueError): controller.bind_gui_install(disposable.work, observations, evidence)
    assert (disposable.work / controller.STATE_NAME).read_bytes() == before
    assert not disposable.state.get("gui_install_binding")
    assert not (disposable.reports / "gui-acceptance.json").exists()


def external_conflict(disposable):
    target = disposable.home / "existing-cli-implementation"
    target.write_bytes(b"Synthetic existing CLI only; never executed\n"); target.chmod(0o755)
    entry = disposable.home / "liquid-agent"; entry.symlink_to(target.name)
    info = target.stat()
    return {"path": str(target), "command_paths": [str(entry)], "identity": f"{info.st_dev}:{info.st_ino}",
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest(), "mode": info.st_mode,
            "uid": info.st_uid, "size": info.st_size, "nlink": info.st_nlink}


def test_conflict_replay_requires_gui_affirmative_observation_and_exact_unchanged_snapshot(controller, disposable):
    ready_gui_bind(controller, disposable)
    row = external_conflict(disposable)
    disposable.receipt["confirmed_command_conflicts"] = [row]
    private_json(disposable.root / ".liquid-agent-installation.json", disposable.receipt)
    with pytest.raises(ValueError, match="command-conflict approval"):
        controller.bind_gui_install(disposable.work, list(controller.GUI_BIND_OBSERVATIONS), ["Synthetic fixture"])
    observations = list(controller.GUI_BIND_OBSERVATIONS) + ["command_conflict_confirmed"]
    controller.bind_gui_install(disposable.work, observations, ["Synthetic actual-option structure fixture; not real UI"])
    arguments = controller.confirmed_conflict_arguments(disposable.receipt, disposable.state, disposable.record)
    assert arguments[0] == "--confirmed-command-conflicts" and json.loads(arguments[1]) == [row["path"]]
    Path(row["path"]).write_bytes(b"Owner's changed existing CLI\n")
    with pytest.raises(ValueError, match="changed"):
        controller.confirmed_conflict_arguments(disposable.receipt, disposable.state, disposable.record)


def test_conflict_replay_never_implicitly_confirms_cli_only_initial_install(controller, disposable):
    row = external_conflict(disposable)
    disposable.receipt["confirmed_command_conflicts"] = [row]
    disposable.state["initial_install_method"] = "actual mounted production engine CLI (not GUI evidence)"
    with pytest.raises(ValueError, match="GUI installation binding"):
        controller.confirmed_conflict_arguments(disposable.receipt, disposable.state, disposable.record)


def test_gui_report_rejects_missing_initial_gui_binding_even_with_all_observations(controller, disposable):
    with pytest.raises(ValueError, match="initial GUI installation binding"):
        controller.gui(disposable.work, list(controller.GUI_CHECKS), ["Synthetic report-only fixture"])


def ready_never_installed(disposable):
    # Synthetic private fixture preparation only; never an Applications path.
    shutil.rmtree(disposable.root)
    disposable.existing.write_bytes(disposable.original)
    disposable.new.unlink()
    disposable.state["installed_root_identity"] = None
    for key in ("installation_nonce", "initial_install_method", "gui_install_binding"):
        disposable.state.pop(key, None)
    for name in ("gui", "lifecycle"):
        (disposable.reports / (name + "-acceptance.json")).unlink()


def test_cleanup_cancel_before_any_install_detaches_only_owned_mount_not_profiles(controller, disposable, monkeypatch):
    ready_never_installed(disposable)
    before = controller.stable_stat_identity(disposable.existing.stat())
    monkeypatch.setattr(controller, "installed", lambda *_, **kwargs: pytest.fail("No installation exists to bind or remove"))
    controller.cleanup(disposable.work)
    assert not disposable.root.exists() and not disposable.mount.exists()
    assert controller.stable_stat_identity(disposable.existing.stat()) == before
    assert not disposable.new.exists()
    cleanup = disposable.state["cleanup"]
    assert cleanup["never_installed"] is True and cleanup["installation_absent"] is True
    assert cleanup["installed_test_container_removed"] is False and cleanup["full_gui_acceptance_passed"] is False
    assert disposable.state["cleanup_progress"]["root_identity"] is None
    assert not (disposable.reports / "gui-acceptance.json").exists()
    assert not (disposable.reports / "lifecycle-acceptance.json").exists()


def test_cleanup_never_installed_busy_detach_resume_is_safe(controller, disposable):
    ready_never_installed(disposable)
    disposable.mount_state["returncodes"] = [16]
    with pytest.raises(ValueError, match="retry cleanup"):
        controller.cleanup(disposable.work)
    assert disposable.state["cleanup_progress"]["never_installed"] is True
    assert disposable.state["cleanup_progress"]["phase"] == "detaching_dmg"
    assert "cleanup" not in disposable.state
    controller.cleanup(disposable.work)
    assert disposable.state["cleanup"]["never_installed"] is True
    assert not disposable.mount.exists() and len(disposable.calls) == 2


@pytest.mark.parametrize("kind", ["profile-edited", "profile-mode", "new-profile", "new-root"])
def test_cleanup_never_installed_refuses_baseline_or_root_changes(controller, disposable, kind):
    ready_never_installed(disposable)
    if kind == "profile-edited": disposable.existing.write_bytes(disposable.original + b"# owner's new edit\n")
    elif kind == "profile-mode": disposable.existing.chmod(0o640)
    elif kind == "new-profile": disposable.new.write_bytes(b"# new owner's settings\n")
    else:
        disposable.root.mkdir(mode=0o700)
        (disposable.root / "owner-file").write_bytes(b"Unknown new installation\n")
    before = disposable.existing.read_bytes()
    with pytest.raises((ValueError, OSError)):
        controller.cleanup(disposable.work)
    assert disposable.existing.read_bytes() == before
    assert disposable.mount.is_dir() and not disposable.calls
    if kind == "new-root": assert (disposable.root / "owner-file").read_bytes() == b"Unknown new installation\n"


@pytest.mark.parametrize("shell", ["zsh", "bash"])
def test_fresh_shell_checks_both_modes_and_retains_only_verified_command_path(controller, disposable, monkeypatch, shell):
    calls = []
    expected = str(disposable.root / "bin/liquid-agent")
    def resolution(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="Synthetic private startup diagnostic\n" + expected + "\n", stderr="")
    monkeypatch.setattr(controller, "command", resolution)
    checks, paths = controller.fresh_shell_paths(shell, {})
    assert calls == [["/bin/" + shell, flags, "command -v liquid-agent"] for flags in ("-lic", "-ic")]
    assert all(checks.values()) and set(paths.values()) == {expected}
    assert "private startup" not in json.dumps(paths)


@pytest.mark.parametrize("stdout", ["/synthetic/developer/bin/liquid-agent\n", "liquid-agent: aliased to synthetic-secret-value\n",
                                     "liquid-agent () {\n synthetic-secret-value\n}\n"])
def test_fresh_shell_refuses_foreign_command_alias_or_function_without_dumping_contents(controller, disposable, monkeypatch, stdout):
    monkeypatch.setattr(controller, "command", lambda argv, **kwargs: subprocess.CompletedProcess(argv, 0, stdout=stdout, stderr=""))
    with pytest.raises(ValueError) as exc: controller.fresh_shell_paths("zsh", {})
    assert "synthetic-secret-value" not in str(exc.value)


def test_confirmation_snapshot_reads_existing_hardlinked_target_without_modifying_it(controller, disposable):
    row = external_conflict(disposable)
    os.link(row["path"], disposable.home / "existing-command-hardlink")
    row["nlink"] = Path(row["path"]).stat().st_nlink
    assert controller.confirmed_command_conflicts({"confirmed_command_conflicts": [row]}) == [row]
    assert Path(row["path"]).stat().st_nlink == 2
