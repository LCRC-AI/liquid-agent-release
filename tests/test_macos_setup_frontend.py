"""Non-mutating tests for the real compiled native installer frontend.

These validate bundle/brand/catalog metadata and argument boundaries. They do
not stand in for the separate real-GUI click and installation acceptance gate.
"""
from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
MODEL_FIELDS = ("id", "tag", "name", "parameters_b", "weights_gib", "working_gib")
MODELS = tuple(dict(zip(MODEL_FIELDS, row)) for row in (
    ("local-ce16d112f076", "qwen3.5:4b", "Qwen 3.5 4B", 4, 3.5, 7),
    ("local-gemma4-e2b", "gemma4:e2b-it-q4_K_M", "Gemma 4 E2B", 5.1, 4, 11),
    ("local-gemma4-e4b", "gemma4:e4b-it-q4_K_M", "Gemma 4 E4B", 8, 6, 14),
    ("local-888f03bdc663", "qwen3.5:9b", "Qwen 3.5 9B", 9, 7, 12),
    ("local-gemma4-12b", "gemma4:12b-it-q4_K_M", "Gemma 4 12B", 11.95, 9, 20),
    ("local-gemma4-26b-a4b", "gemma4:26b-a4b-it-q4_K_M", "Gemma 4 26B-A4B", 25.2, 16, 26),
    ("local-ed7293edc50a", "qwen3.8:27b", "Qwen 3.8 27B", 27, 18, 24),
    ("local-f4d9ad83e73c", "muse-glimmer:30b-q4_K_M", "Muse Glimmer 30B", 30, 17, 22),
    ("local-gemma4-31b", "gemma4:31b-it-q4_K_M", "Gemma 4 31B", 30.7, 21, 36),
    ("local-nemotron3-nano-omni", "nemotron3:33b-q4_K_M", "Nemotron 3 Nano Omni 30B-A3B", 31, 25, 38),
    ("local-qwen36-35b-a3b", "qwen3.6:35b-a3b-q4_K_M", "Qwen 3.6 35B-A3B", 35, 24, 36),
))
TAGS = tuple(row["tag"] for row in MODELS)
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
        "models": [dict(row) for row in MODELS],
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
    assert data["models"] == list(MODELS)
    assert [row["tag"] for row in data["models"]] == list(TAGS)
    assert data["models_order"] == "total_parameters_ascending"
    assert data["model_size_order_matches_web"] is True
    assert data["model_selection_scrolls"] is True
    assert data["model_scrollbar_always_visible"] is True
    assert data["controls_outside_scroll_view"] is True
    assert len(data["model_labels"]) == 11
    assert data["model_labels"][4].startswith("Gemma 4 12B · 11.95B total;")
    assert data["model_labels"][5].startswith("Gemma 4 26B-A4B · 25.2B total;")
    assert data["model_labels"][9].startswith("Nemotron 3 Nano Omni 30B-A3B · 31B total;")
    assert data["model_labels"][10].startswith("Qwen 3.6 35B-A3B · 35B total;")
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


def test_reviewed_eleven_rows_equal_actual_backend_and_web_total_parameter_order():
    # Evaluate only literals and the catalog's pure declarations, not imports of
    # the runtime manager: no saved profiles, hardware probes or network calls.
    tree = ast.parse((ROOT / "src/liquidbiopsy_agent/local_setup.py").read_text(encoding="utf-8"))
    assignments = {target.id: node.value for node in tree.body if isinstance(node, ast.Assign)
                   for target in node.targets if isinstance(target, ast.Name)}
    muse_tag = ast.literal_eval(assignments["MUSE_MODEL"])

    class LiteralMuseTag(ast.NodeTransformer):
        def visit_Name(self, node):
            assert node.id == "MUSE_MODEL", "Unexpected nonliteral reviewed model metadata"
            return ast.Constant(muse_tag)

    managed = ast.literal_eval(assignments["RECOMMENDATIONS"])
    managed.append(ast.literal_eval(LiteralMuseTag().visit(assignments["MUSE_SPEC"])))
    display_function = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                            and node.name == "display_name")
    display_return = next(node for node in display_function.body if isinstance(node, ast.Return))
    display_names = ast.literal_eval(LiteralMuseTag().visit(display_return.value.func.value))
    catalog = runpy.run_path(str(ROOT / "src/liquidbiopsy_agent/local_model_catalog.py"))
    expected = [
        {"id": "local-" + hashlib.sha256(row["model"].encode()).hexdigest()[:12],
         "tag": row["model"], "name": display_names[row["model"]],
         "parameters_b": catalog["managed_parameters"](row),
         "weights_gib": row["weights_gib"], "working_gib": row["working_gib"]}
        for row in managed
    ]
    expected.extend({"id": row["id"], "tag": row["model"], "name": row["display_name"],
                     "parameters_b": row["parameters_b"], "weights_gib": row["weights_gib"],
                     "working_gib": row["working_gib"]} for row in catalog["connection_presets"]())
    assert sorted(expected, key=lambda row: (row["parameters_b"], row["name"])) == list(MODELS)
    web = (ROOT / "frontend/src/LocalModels.tsx").read_text(encoding="utf-8")
    assert "(left.parameters_b ?? Infinity) - (right.parameters_b ?? Infinity)" in web


def test_all_eleven_model_checkboxes_scroll_with_draggable_bar_and_controls_outside():
    # This guards the layout source, not a claim of actual DMG visual acceptance.
    source = (ROOT / "scripts/release/macos_setup.swift").read_text(encoding="utf-8")
    window = source.split("private func createWindow() {", 1)[1].split("@objc private func install()", 1)[0]
    model_area = window.split("let modelsScroll = NSScrollView()", 1)[1].split(
        'root.addArrangedSubview(label("PATH is configured automatically;', 1)[0]
    for statement in (
        "modelsScroll.hasVerticalScroller = true", "modelsScroll.hasHorizontalScroller = false",
        "modelsScroll.autohidesScrollers = false", "modelsScroll.scrollerStyle = .legacy",
        "modelsScroll.documentView = modelsDocument", "modelsDocument.addSubview(models)",
        "modelsScroll.setContentHuggingPriority(.defaultLow, for: .vertical)",
        "models.distribution = .fill", "row.distribution = .fill",
        "modelsDocument.widthAnchor.constraint(equalTo: modelsScroll.contentView.widthAnchor)",
        "modelsScroll.heightAnchor.constraint(greaterThanOrEqualToConstant: 64)",
        "for option in resources.config.models", "checkbox.state = .off",
        "checkboxWithTitle: option.selectionLabel", "label(option.capacityLabel",
        "checkboxes.append(checkbox)", "models.addArrangedSubview(row)",
    ):
        assert statement in model_area
    assert "override var isFlipped: Bool { return true }" in source
    assert "root.addArrangedSubview(models)" not in window
    assert "root.addArrangedSubview(brand)" in window
    assert "root.addArrangedSubview(location)" in window
    for control in ("status", "progress", "actions"):
        assert f"root.addArrangedSubview({control})" in window
        assert f"models.addArrangedSubview({control})" not in window
    assert "window.minSize = NSSize(width: 660, height: 620)" in window
    assert "root.distribution = .fill" in window
    assert "root.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -16)" in window
    assert "status.heightAnchor.constraint(equalToConstant: 44)" in window
    assert "status.maximumNumberOfLines = 3" in window
    assert "All 11 models are optional and initially unselected" in window
    assert "Downloads check platform and disk space; selecting a model for use checks memory" in window


@pytest.mark.parametrize(("insertion", "activation"), (
    ("root.addArrangedSubview(location)",
     "location.widthAnchor.constraint(equalTo: root.widthAnchor).isActive = true"),
    ("row.addArrangedSubview(capacity)",
     "capacity.widthAnchor.constraint(equalTo: row.widthAnchor).isActive = true"),
    ("root.addArrangedSubview(modelsScroll)",
     "NSLayoutConstraint.activate([\n            modelsDocument.widthAnchor"),
))
def test_cross_view_constraints_activate_only_after_common_ancestor_insertion(insertion, activation):
    # The real GUI launch exposed NSGenericException in NSLayoutConstraint
    # activation: each view must join its parent before a cross-view constraint
    # is activated. This ordering guard does not replace actual GUI acceptance.
    source = (ROOT / "scripts/release/macos_setup.swift").read_text(encoding="utf-8")
    window = source.split("private func createWindow() {", 1)[1].split("@objc private func install()", 1)[0]
    assert window.count(insertion) == 1
    assert window.count(activation) == 1
    assert window.index(insertion) < window.index(activation)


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


@pytest.mark.parametrize("mutation", (
    "wrong-platform", "missing-model", "duplicate-model", "unknown-model", "invalid-estimate",
    "wrong-order", "wrong-id", "wrong-name", "wrong-parameters", "moe-active-parameters",
    "altered-weights", "altered-working-memory", "duplicate-id", "old-four-only",
    "linux-only-recipe",
))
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
    elif mutation == "invalid-estimate":
        config["models"][0]["weights_gib"] = -1
    elif mutation == "wrong-order":
        config["models"].reverse()
    elif mutation == "wrong-id":
        config["models"][1]["id"] = "local-" + hashlib.sha256(config["models"][1]["tag"].encode()).hexdigest()[:12]
    elif mutation == "wrong-name":
        config["models"][0]["name"] = "Unreviewed display name"
    elif mutation == "wrong-parameters":
        config["models"][1]["parameters_b"] = 2
    elif mutation == "moe-active-parameters":
        config["models"][-1]["parameters_b"] = 3
    elif mutation == "altered-weights":
        config["models"][1]["weights_gib"] = 3
    elif mutation == "altered-working-memory":
        config["models"][1]["working_gib"] = 10
    elif mutation == "duplicate-id":
        config["models"][1]["id"] = config["models"][0]["id"]
    elif mutation == "old-four-only":
        config["models"] = [row for row in config["models"] if row["tag"].startswith(("qwen3.5:", "qwen3.8:", "muse-"))]
    elif mutation == "linux-only-recipe":
        config["models"][1]["tag"] = "linux-wsl2-only:latest"
    (resources / "installer-config.json").write_text(json.dumps(config))
    result = describe(bundle)
    assert result.returncode == 1
    assert "reviewed macOS release and local model catalog" in result.stderr


@pytest.mark.parametrize("field", MODEL_FIELDS)
def test_frontend_requires_every_reviewed_catalog_identity_and_estimate(bundle, field):
    _, resources, config = bundle
    del config["models"][1][field]
    (resources / "installer-config.json").write_text(json.dumps(config))
    result = describe(bundle)
    assert result.returncode == 1
    assert not result.stdout.strip()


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
