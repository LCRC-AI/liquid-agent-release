"""Non-mutating tests for the real compiled native installer frontend.

These validate bundle/brand/catalog metadata and argument boundaries. They do
not stand in for the separate real-GUI click and installation acceptance gate.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
TAGS = ("qwen3.5:4b", "qwen3.5:9b", "qwen3.8:27b", "muse-glimmer:30b-q4_K_M")
pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Native AppKit frontend requires macOS")


@pytest.fixture(scope="module")
def compiled_frontend(tmp_path_factory):
    compiler = shutil.which("swiftc")
    if compiler is None:
        pytest.skip("System Swift compiler is unavailable")
    directory = tmp_path_factory.mktemp("macos-setup-frontend-compiler")
    executable = directory / "LIQUID-AgentInstaller"
    result = subprocess.run(
        [compiler, "-swift-version", "5", "-module-cache-path", str(directory / "module-cache"),
         "-framework", "AppKit", "-framework", "CryptoKit",
         str(ROOT / "scripts/release/macos_setup.swift"), "-o", str(executable)],
        text=True, capture_output=True, timeout=90,
    )
    assert result.returncode == 0, result.stderr
    return executable


@pytest.fixture
def bundle(tmp_path, compiled_frontend):
    app = tmp_path / "LIQUID-Agent Installer.app"
    binary = app / "Contents/MacOS/LIQUID-AgentInstaller"
    binary.parent.mkdir(parents=True)
    shutil.copy2(compiled_frontend, binary)
    resources = app / "Contents/Resources"
    resources.mkdir()
    (resources / "bin").mkdir()
    # Describe never executes this fixture engine or tries to unpack payloads.
    (resources / "bin/install-engine").write_text("#!/bin/sh\nexit 99\n")
    (resources / "bin/install-engine").chmod(0o700)
    (resources / "runtime.tar.gz").write_bytes(b"fixture payload: not installable")
    (resources / "payload-manifest.json").write_text("{}")
    for name in ("liquid-agent-drop-logo-v3.png", "liquid-agent-wordmark.png"):
        shutil.copy2(ROOT / "assets/images" / name, resources / name)
    config = {
        "product": "LIQUID-Agent", "platform": "macos-arm64", "version": "0.1.0-test",
        "models": [{"tag": tag, "name": tag, "weights_gib": weights, "working_gib": memory}
                   for tag, weights, memory in zip(TAGS, (3.5, 7, 18, 17), (7, 12, 24, 22))],
    }
    (resources / "installer-config.json").write_text(json.dumps(config))
    # Bundle.main requires standard bundle metadata, even for CLI describe.
    (app / "Contents/Info.plist").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0"><dict><key>CFBundleExecutable</key>'
        '<string>LIQUID-AgentInstaller</string><key>CFBundlePackageType</key>'
        '<string>APPL</string></dict></plist>\n'
    )
    return binary, resources, config


def describe(bundle):
    binary, _, _ = bundle
    return subprocess.run([str(binary), "--describe"], text=True, capture_output=True, timeout=15)


def test_real_frontend_description_has_macos_only_contract(bundle):
    result = describe(bundle)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["installation_root"] == "/Applications/LIQUID-Agent"
    assert data["operations"] == ["Install"]
    assert data["default_language"] == "English"
    assert data["models_default_selected"] == []
    assert {row["tag"] for row in data["models"]} == set(TAGS)
    assert data["automatic_path"] is True
    for forbidden in ("directory_selector", "uninstall_control", "complete_uninstall_control", "launch_control"):
        assert data[forbidden] is False
    assert data["logo_sha256"] == "222509ad46862c6ca174719f525358e0498bc4a8ef9de688e67c859d9c302b02"
    assert data["wordmark_sha256"] == "43f85fa46f2b4a17a3d668e89801115fb14247d94c72517492285fb0f9ba9e19"
    assert data["command_conflict_prompt"] == {
        "conditional": True, "default_button": "Cancel",
        "confirmation_button": "Use Release Command",
        "existing_command_retained": True, "conda_configuration_retained": True,
        "aliases_or_functions_overridden": False, "automatic_confirmation": False,
        "cancel_changes_path_or_installs": False,
    }


def test_native_installer_keeps_original_brand_on_scoped_light_appearance():
    # This is a source regression guard, not a claim that a real installer
    # window or the final DMG was visually observed on an unlocked desktop.
    source = (ROOT / "scripts/release/macos_setup.swift").read_text(encoding="utf-8")
    create_window = source.split("private func createWindow() {", 1)[1].split("@objc private func install()", 1)[0]
    assert re.search(r"window\.appearance\s*=\s*NSAppearance\(named:\s*\.aqua\)", create_window)
    assert re.search(
        r"window\.effectiveAppearance\.performAsCurrentDrawingAppearance\s*\{\s*"
        r"content\.layer\?\.backgroundColor\s*=\s*NSColor\.windowBackgroundColor\.cgColor\s*\}",
        create_window,
    )
    # The application/window choice must not become a system appearance write
    # or recoloring of the original black/transparent wordmark image.
    assert "AppleInterfaceStyle" not in source
    assert not re.search(r"(?:NSApp|NSApplication\.shared)\.appearance\s*=", source)
    assert "wordmark.contentTintColor" not in source
    assert "original.write" not in source


@pytest.fixture(scope="module")
def compiled_conflict_policy(tmp_path_factory):
    """Run the exact Foundation-only production policy without opening AppKit.

    This deliberately adds no test/approval flag to the distributed installer.
    The policy is extracted verbatim; only the test executable's main is new.
    """
    compiler = shutil.which("swiftc")
    if compiler is None:
        pytest.skip("System Swift compiler is unavailable")
    directory = tmp_path_factory.mktemp("macos-conflict-policy-compiler")
    source = (ROOT / "scripts/release/macos_setup.swift").read_text(encoding="utf-8")
    policy = "private struct EngineEvent" + source.split("private struct EngineEvent", 1)[1].split(
        "private struct InstallerResources", 1)[0]
    harness = directory / "conflict-policy.swift"
    harness.write_text(
        "import Foundation\n" + policy + r'''
private func failure(_ message: String) -> NSError {
    return NSError(domain: "test", code: 1, userInfo: [NSLocalizedDescriptionKey: message])
}
do {
    let data = Data(CommandLine.arguments[1].utf8)
    let event = try JSONDecoder().decode(EngineEvent.self, from: data)
    let code = Int32(CommandLine.arguments[2])!
    let error: String? = CommandLine.arguments[3] == "none" ? nil : "process failure"
    var result: [String: Any] = ["valid": false]
    if let conflict = CommandConflict(event: event, exitCode: code, error: error) {
        result = ["valid": true, "paths": conflict.paths,
                  "explanation": conflict.explanation,
                  "confirmation_arguments": try conflict.confirmationArguments(),
                  "cancel_label": CommandConflict.cancelLabel,
                  "affirmative_label": CommandConflict.affirmativeLabel]
    }
    let output = try JSONSerialization.data(withJSONObject: result, options: [.sortedKeys])
    FileHandle.standardOutput.write(output)
} catch {
    FileHandle.standardError.write(Data(error.localizedDescription.utf8))
    exit(1)
}
''', encoding="utf-8")
    executable = directory / "conflict-policy"
    result = subprocess.run(
        [compiler, "-swift-version", "5", "-module-cache-path", str(directory / "module-cache"),
         str(harness), "-o", str(executable)],
        text=True, capture_output=True, timeout=90,
    )
    assert result.returncode == 0, result.stderr
    return executable


def conflict_event():
    return {"type": "result", "status": "failure", "application_installed": False,
            "code": "command_conflict", "command_conflicts": ["/opt/conda/bin/liquid-agent"]}


def evaluate_conflict(compiled_conflict_policy, event, exit_code=1, error="none"):
    result = subprocess.run(
        [str(compiled_conflict_policy), json.dumps(event), str(exit_code), error],
        text=True, capture_output=True, timeout=15,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_conflict_confirmation_preserves_exact_paths_as_one_json_argument(compiled_conflict_policy):
    event = conflict_event()
    event["command_conflicts"] = [
        "/opt/conda/My Environment/bin/liquid-agent",
        "/tmp/中文-$(`never execute`)-'quoted'/liquid-agent",
    ]
    data = evaluate_conflict(compiled_conflict_policy, event)
    assert data["valid"] is True
    assert data["paths"] == event["command_conflicts"]
    args = data["confirmation_arguments"]
    assert len(args) == 2
    assert args[0] == "--confirmed-command-conflicts"
    assert json.loads(args[1]) == event["command_conflicts"]
    assert data["cancel_label"] == "Cancel"
    assert data["affirmative_label"] == "Use Release Command"
    explanation = data["explanation"]
    for path in event["command_conflicts"]:
        assert path in explanation
    for phrase in (
        "newly opened terminals", "/Applications/LIQUID-Agent/bin/liquid-agent",
        "existing developer executable and Conda configuration are retained",
        "Later Conda environment activation may change command precedence",
        "Shell aliases and functions are not overridden",
        "does not install the application or change PATH in this attempt",
    ):
        assert phrase in explanation


@pytest.mark.parametrize("mutation", (
    "wrong-type", "success-status", "generic-failure", "installed", "unknown-installed",
    "empty-list", "missing-list", "duplicate-paths", "relative-path", "dotdot-path",
    "newline-path", "control-path", "alias-description", "function-description",
    "overlong-path", "too-many-paths", "too-many-bytes", "successful-exit", "process-error",
))
def test_only_verified_pre_mutation_exact_command_conflicts_allow_prompt(compiled_conflict_policy, mutation):
    event = conflict_event()
    exit_code, error = 1, "none"
    if mutation == "wrong-type":
        event["type"] = "progress"
    elif mutation == "success-status":
        event["status"] = "success"
    elif mutation == "generic-failure":
        event["code"] = "payload_corrupt"
    elif mutation == "installed":
        event["application_installed"] = True
    elif mutation == "unknown-installed":
        del event["application_installed"]
    elif mutation == "empty-list":
        event["command_conflicts"] = []
    elif mutation == "missing-list":
        del event["command_conflicts"]
    elif mutation == "duplicate-paths":
        event["command_conflicts"] *= 2
    elif mutation == "relative-path":
        event["command_conflicts"] = ["conda/bin/liquid-agent"]
    elif mutation == "dotdot-path":
        event["command_conflicts"] = ["/opt/conda/../bin/liquid-agent"]
    elif mutation == "newline-path":
        event["command_conflicts"] = ["/opt/conda\n/bin/liquid-agent"]
    elif mutation == "control-path":
        event["command_conflicts"] = ["/opt/conda\x7f/bin/liquid-agent"]
    elif mutation == "alias-description":
        event["command_conflicts"] = ["liquid-agent: aliased to python /opt/development.py"]
    elif mutation == "function-description":
        event["command_conflicts"] = ["liquid-agent is a shell function"]
    elif mutation == "overlong-path":
        event["command_conflicts"] = ["/" + "x" * 4096]
    elif mutation == "too-many-paths":
        event["command_conflicts"] = [f"/opt/{index}/liquid-agent" for index in range(129)]
    elif mutation == "too-many-bytes":
        event["command_conflicts"] = [f"/opt/{index}/" + "x" * 4000 for index in range(9)]
    elif mutation == "successful-exit":
        exit_code = 0
    elif mutation == "process-error":
        error = "error"
    assert evaluate_conflict(compiled_conflict_policy, event, exit_code, error) == {"valid": False}


def test_conflict_alert_requires_explicit_second_button_and_preserves_model_choices():
    source = (ROOT / "scripts/release/macos_setup.swift").read_text(encoding="utf-8")
    prompt = source.split("private func requestCommandConflictConfirmation", 1)[1].split(
        "private func restoreAfterCommandConflict", 1)[0]
    assert prompt.index("withTitle: CommandConflict.cancelLabel") < prompt.index(
        "withTitle: CommandConflict.affirmativeLabel")
    assert 'cancel.keyEquivalent = "\\r"' in prompt
    assert 'useRelease.keyEquivalent = ""' in prompt
    assert "alert.beginSheetModal(for: window)" in prompt
    assert "if response == .alertSecondButtonReturn" in prompt
    assert "self.beginInstall(models: self.attemptModels, confirmedConflict: conflict)" in prompt
    assert "self.restoreAfterCommandConflict(\"Installation cancelled." in prompt
    assert "did not install the application or configure PATH" in prompt
    assert "The existing command was kept" in prompt
    assert "checkboxes" not in prompt  # Selection remains frozen through consent.
    assert "Installation complete" not in prompt
    assert "completed = true" not in prompt
    assert ".alertFirstButtonReturn" not in prompt
    assert "runModal" not in prompt

    retry = source.split("private func restoreAfterCommandConflict", 1)[1].split(
        "@objc private func openLog", 1)[0]
    for statement in ("completed = false", "close.isEnabled = true", "start.isHidden = false",
                      "start.isEnabled = true", "checkboxes.forEach { $0.isEnabled = true }"):
        assert statement in retry
    assert "Installation complete" not in retry

    install = source.split("@objc private func install()", 1)[1].split("private func receive", 1)[0]
    assert "beginInstall(models: selected, confirmedConflict: nil)" in install
    assert "attemptModels = models" in install
    assert "engine.executableURL = resources.engine" in install
    assert "engine.arguments = try resources.arguments(models: models, confirmedConflict: confirmedConflict)" in install
    assert "engine.standardInput = FileHandle.nullDevice" in install
    assert "--force" not in source
    assert "--confirmed-command-conflicts" in source
    assert not re.search(r"(?:/bin/(?:ba|z)?sh|AppleScript|osascript|UserDefaults|defaults write)", source)


def test_changed_command_conflict_is_not_automatically_reconfirmed():
    source = (ROOT / "scripts/release/macos_setup.swift").read_text(encoding="utf-8")
    finish = source.split("private func finish(exitCode", 1)[1].split(
        "private func requestCommandConflictConfirmation", 1)[0]
    assert "if confirmedConflict == nil" in finish
    assert "requestCommandConflictConfirmation(conflict)" in finish
    assert "The command environment changed or could not be safely confirmed" in finish
    assert "did not install the application or configure PATH" in finish
    assert finish.index("return\n") < finish.index("completed = true")


@pytest.mark.parametrize("arguments", (
    ["--uninstall"], ["--complete-uninstall"], ["--install-root", "/tmp/other"],
    ["--gui", "/tmp/other"], ["--confirmed-command-conflicts", '["/opt/conda/bin/liquid-agent"]'],
    ["--force"],
))
def test_frontend_does_not_expose_directory_or_uninstall_actions(bundle, arguments):
    binary, _, _ = bundle
    result = subprocess.run([str(binary), *arguments], text=True, capture_output=True, timeout=15)
    assert result.returncode == 1
    assert "fixed at /Applications/LIQUID-Agent" in result.stderr


@pytest.mark.parametrize("mutation", ("wrong-platform", "missing-model", "duplicate-model", "unknown-model", "invalid-estimate"))
def test_frontend_rejects_unreviewed_catalog_or_platform(bundle, mutation):
    _, resources, config = bundle
    if mutation == "wrong-platform":
        config["platform"] = "windows-x86_64"
    elif mutation == "missing-model":
        config["models"].pop()
    elif mutation == "duplicate-model":
        config["models"][3] = config["models"][0]
    elif mutation == "unknown-model":
        config["models"][0]["tag"] = "unknown:latest"
    else:
        config["models"][0]["weights_gib"] = -1
    (resources / "installer-config.json").write_text(json.dumps(config))
    result = describe(bundle)
    assert result.returncode == 1
    assert "reviewed macOS release and local model catalog" in result.stderr


@pytest.mark.parametrize("name", ("liquid-agent-drop-logo-v3.png", "liquid-agent-wordmark.png"))
def test_frontend_rejects_modified_original_branding(bundle, name):
    _, resources, _ = bundle
    with (resources / name).open("ab") as handle:
        handle.write(b"altered")
    result = describe(bundle)
    assert result.returncode == 1
    assert "integrity check" in result.stderr


@pytest.mark.parametrize("name", ("bin/install-engine", "runtime.tar.gz", "payload-manifest.json"))
def test_frontend_rejects_incomplete_bundle(bundle, name):
    _, resources, _ = bundle
    (resources / name).unlink()
    result = describe(bundle)
    assert result.returncode == 1
    assert "embedded installation engine or complete runtime payload is missing" in result.stderr
