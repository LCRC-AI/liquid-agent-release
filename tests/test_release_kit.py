"""Release-kit installer tests with synthetic resources and a shell fixture.

These exercise packaging and ownership boundaries, not native compilation or
scientific functionality. The actual executable has separate acceptance tests.
"""
from __future__ import annotations

import importlib.util
import json
import os
import platform
from pathlib import Path
import subprocess
import sys
import tarfile
from types import SimpleNamespace
import zipfile

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/release"))
try:
    from fixture_paths import directory_link, file_symlink, posix_syntax_run
finally:
    sys.path.pop(0)
SPEC = importlib.util.spec_from_file_location("liquid_release_cli_kit", ROOT / "scripts/release/build_cli_kit.py")
assert SPEC and SPEC.loader
KIT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(KIT)
MAC_INSTALLER = pytest.mark.skipif(
    platform.system() != "Darwin" or platform.machine() != "arm64",
    reason="This macOS kit fixture must match the installer's real host check; no native platform is spoofed.",
)


@pytest.fixture
def application_resources(tmp_path, monkeypatch):
    if os.name == "nt":
        monkeypatch.setattr(KIT, "subprocess", SimpleNamespace(run=posix_syntax_run))
    app = tmp_path / "LIQUID-Agent.app"
    resources = app / "Contents/Resources/liquid-agent"
    files = {
        "native/liquid-agent": '#!/bin/sh\nprintf "synthetic-v1 %s\\n" "$*"\n',
        "frontend/dist/index.html": "<html>Synthetic complete workbench fixture</html>",
        "frontend/dist/assets/workbench.js": "// Synthetic production browser asset\n",
        "frontend/dist/docs/en/index.html": "<html>Synthetic documentation fixture</html>",
        "frontend/dist/docs/zh/index.html": "<html>Synthetic Chinese documentation fixture</html>",
        "skills/example/SKILL.md": "# Synthetic public skill fixture\n",
        "configs/default.yaml": "synthetic_fixture: true\n",
        "templates/report.html.j2": "<html>{{ synthetic_fixture }}</html>\n",
        "ref/region_sets/synthetic.bed": "chr1\t0\t100\n",
        "EARLY-ACCESS-AGREEMENT.md": "Synthetic agreement fixture; no production terms are replaced.\n",
        "THIRD-PARTY-NOTICES.txt": "Synthetic license notice fixture.\n",
        "tools/vendor with spaces/codex": "Synthetic bundled tool fixture.\n",
        "tools/vendor with spaces/codex-other": "Synthetic bundled tool fixture.\n",
        "build-info.json": json.dumps({"version": "0.1.0", "platform": "macos-arm64", "synthetic_fixture": True}),
    }
    for relative, content in files.items():
        target = resources / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    (resources / "native/liquid-agent").chmod(0o755)
    if not file_symlink(resources / "tools/codex", "vendor with spaces/codex"):
        (resources / "tools/codex").write_bytes((resources / "tools/vendor with spaces/codex").read_bytes())
    return app, resources


@pytest.fixture
def create_kit(tmp_path, application_resources):
    app, resources = application_resources
    sequence = 0

    def build(*, version="0.1.0", platform_name="macos-arm64", no_tar=True, minimum_macos="15.0"):
        nonlocal sequence
        sequence += 1
        (resources / "build-info.json").write_text(json.dumps({
            "version": version, "platform": platform_name, "synthetic_fixture": True,
            "minimum_macos_from_binary_headers": minimum_macos,
            "build_macos_version": platform.mac_ver()[0],
        }), encoding="utf-8")
        report = KIT.create_kit(app, tmp_path / f"kit-output-{sequence}", no_tar=no_tar)
        return Path(report["kit"]), report

    return build


def invoke(kit, script, prefix, *arguments):
    return subprocess.run(
        ["/bin/sh", str(kit / script), "--prefix", str(prefix), *arguments],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
    )


def install(kit, prefix):
    result = invoke(kit, "install.sh", prefix)
    assert result.returncode == 0, result.stdout + result.stderr
    return prefix / "bin/liquid-agent"


def command_output(command, *arguments):
    return subprocess.check_output([str(command), *arguments], text=True, timeout=10).strip()


def test_complete_web_cli_resources_and_both_archives(create_kit):
    kit, report = create_kit(no_tar=False)
    for relative in (
        "bin/liquid-agent", "runtime/native/liquid-agent", "runtime/frontend/dist/index.html",
        "runtime/frontend/dist/assets/workbench.js", "runtime/frontend/dist/docs/en/index.html",
        "runtime/frontend/dist/docs/zh/index.html", "runtime/skills/example/SKILL.md",
        "runtime/configs/default.yaml", "runtime/templates/report.html.j2",
        "runtime/ref/region_sets/synthetic.bed", "runtime/EARLY-ACCESS-AGREEMENT.md",
        "runtime/THIRD-PARTY-NOTICES.txt",
        "RUNTIME-INVENTORY", "runtime/tools/codex",
    ):
        assert (kit / relative).is_file(), relative
    manifest = json.loads((kit / "manifest.json").read_text())
    assert manifest["product_interfaces"] == ["full production Web", "full scientific CLI"]
    assert manifest["developer_runtime_required"] is False
    assert manifest["minimum_macos_from_binary_headers"] == "15.0"
    assert "最低版本推导不等于" in (kit / "READ-ME-FIRST.txt").read_text(encoding="utf-8")
    expected = "L\ttools/codex\tvendor with spaces/codex\n" if (kit / "runtime/tools/codex").is_symlink() else "F\ttools/codex\n"
    assert expected in (kit / "RUNTIME-INVENTORY").read_text()
    for script in ("install.sh", "uninstall.sh", "bin/liquid-agent"):
        posix_syntax_run(["/bin/sh", "-n", str(kit / script)], check=True)
    archives = {Path(name).suffix: kit.parent / name for name in report["archives"]}
    with zipfile.ZipFile(archives[".zip"]) as stream:
        assert any(name.endswith("runtime/frontend/dist/index.html") for name in stream.namelist())
    with tarfile.open(archives[".gz"]) as stream:
        assert any(name.endswith("runtime/frontend/dist/index.html") for name in stream.getnames())


@MAC_INSTALLER
def test_install_upgrade_rollback_and_full_interfaces_with_spaced_prefix(tmp_path, create_kit, application_resources):
    prefix = tmp_path / "isolated prefix with spaces"
    first, _ = create_kit()
    command = install(first, prefix)
    current = prefix / "share/liquid-agent/current"
    first_release = current.read_text().strip()
    owner = (prefix / "share/liquid-agent/.liquid-agent-cli-owner").read_text()
    assert not current.is_symlink()
    assert command_output(command) == "synthetic-v1"
    assert command_output(command, "web", "--port", "19457") == "synthetic-v1 web --port 19457"
    assert command_output(command, "cli") == "synthetic-v1 shell"
    assert command_output(command, "client", "--no-open") == "synthetic-v1 web --no-open"
    assert command_output(command, "assistant", "plan", "/synthetic data", "--goal", "QC first") == (
        "synthetic-v1 assistant --input /synthetic data --goal QC first --print-only"
    )
    assert command_output(command, "assistant", "run", "/synthetic data", "--no-execute") == (
        "synthetic-v1 assistant --input /synthetic data --print-only"
    )
    assert command_output(command, "portal", "--no-open") == "https://lcrc-ai.github.io/liquid-agent-wiki/"
    _, resources = application_resources
    (resources / "native/liquid-agent").write_text('#!/bin/sh\nprintf "synthetic-v2 %s\\n" "$*"\n')
    (resources / "native/liquid-agent").chmod(0o755)
    second, _ = create_kit(version="0.1.1")
    install(second, prefix)
    assert current.read_text().strip() != first_release
    assert command_output(command, "--version") == "synthetic-v2 --version"
    assert (prefix / "share/liquid-agent/versions" / first_release).is_dir()
    assert (prefix / "share/liquid-agent/.liquid-agent-cli-owner").read_text() == owner
    result = subprocess.run([str(command), "update", "--rollback"], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert current.read_text().strip() == first_release
    assert command_output(command, "web") == "synthetic-v1 web"


@MAC_INSTALLER
def test_unrelated_command_and_symlink_prefix_are_preserved(tmp_path, create_kit):
    kit, _ = create_kit()
    prefix = tmp_path / "foreign-prefix"
    (prefix / "bin").mkdir(parents=True)
    foreign = prefix / "bin/liquid-agent"
    foreign.write_text("Synthetic command owned by a different product.\n")
    before = foreign.read_bytes()
    assert invoke(kit, "install.sh", prefix).returncode != 0
    assert foreign.read_bytes() == before
    link = tmp_path / "prefix-link"
    link.symlink_to(prefix, target_is_directory=True)
    assert invoke(kit, "install.sh", link).returncode != 0
    assert foreign.read_bytes() == before
    assert invoke(kit, "install.sh", kit / "runtime/recursive-install").returncode != 0


@MAC_INSTALLER
def test_modified_shim_is_rejected(tmp_path, create_kit):
    kit, _ = create_kit()
    prefix = tmp_path / "owned-prefix"
    command = install(kit, prefix)
    command.write_bytes(command.read_bytes() + b"# unrelated manual edit\n")
    changed = command.read_bytes()
    assert invoke(kit, "install.sh", prefix).returncode != 0
    assert invoke(kit, "uninstall.sh", prefix).returncode != 0
    assert command.read_bytes() == changed
    assert (prefix / "share/liquid-agent/current").is_file()


@MAC_INSTALLER
def test_foreign_version_ownership_is_rejected(tmp_path, create_kit):
    kit, _ = create_kit()
    prefix = tmp_path / "owned-prefix"
    command = install(kit, prefix)
    root = prefix / "share/liquid-agent"
    release = (root / "current").read_text().strip()
    version_owner = root / "versions" / release / ".liquid-agent-cli-installation"
    original = version_owner.read_text()
    foreign = "installation_id=" + "f" * 32 + "\n"
    assert original != foreign
    version_owner.write_text(foreign)
    assert invoke(kit, "install.sh", prefix).returncode != 0
    assert invoke(kit, "uninstall.sh", prefix).returncode != 0
    assert version_owner.read_text() == foreign
    assert command.is_file() and (root / "current").read_text().strip() == release


@MAC_INSTALLER
def test_symlinked_installed_pointer_is_rejected(tmp_path, create_kit):
    kit, _ = create_kit()
    prefix = tmp_path / "owned-prefix"
    command = install(kit, prefix)
    pointer = prefix / "share/liquid-agent/current"
    separate_pointer = tmp_path / "separate-pointer.txt"
    content = pointer.read_bytes()
    separate_pointer.write_bytes(content)
    pointer.unlink()
    pointer.symlink_to(separate_pointer)
    assert invoke(kit, "install.sh", prefix).returncode != 0
    assert invoke(kit, "uninstall.sh", prefix).returncode != 0
    assert pointer.is_symlink() and separate_pointer.read_bytes() == content
    assert command.is_file()


@MAC_INSTALLER
def test_relative_cli_inputs_preserve_callers_working_directory(tmp_path, create_kit, application_resources):
    # This is a shell fixture, not a real assay implementation/native binary.
    # It proves that both launchers pass relative paths and cwd unchanged.
    _, resources = application_resources
    executable = resources / "native/liquid-agent"
    executable.write_text(
        '#!/bin/sh\nset -eu\n'
        '[ "$1" = assay ]\n'
        'printf "cwd:%s\\nresources:%s\\n" "$PWD" "$LIQUID_AGENT_RESOURCE_ROOT"\n'
        'cat "$2"\n'
    )
    executable.chmod(0o755)
    kit, _ = create_kit()
    command = install(kit, tmp_path / "isolated prefix")
    caller = tmp_path / "research input with spaces"
    caller.mkdir()
    (caller / "input.assay.json").write_text('{"synthetic_fixture":true}\n')
    current = (tmp_path / "isolated prefix/share/liquid-agent/current").read_text().strip()
    for launcher, runtime in (
        (kit / "bin/liquid-agent", kit / "runtime"),
        (command, tmp_path / "isolated prefix/share/liquid-agent/versions" / current / "runtime"),
    ):
        result = subprocess.run(
            [str(launcher), "assay", "./input.assay.json"], cwd=caller,
            capture_output=True, text=True, timeout=10,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert result.stdout == (
            f"cwd:{caller}\nresources:{runtime}\n" + '{"synthetic_fixture":true}\n'
        )


@MAC_INSTALLER
def test_same_native_version_with_revised_launcher_gets_distinct_immutable_release(tmp_path, create_kit, monkeypatch):
    first, first_report = create_kit()
    prefix = tmp_path / "owned-prefix"
    command = install(first, prefix)
    original_launcher = KIT.LAUNCHER
    assert command_output(command, "web") == "synthetic-v1 web"
    monkeypatch.setattr(KIT, "LAUNCHER", original_launcher.replace(
        'exec "$NATIVE" "$@"\n', 'exec "$NATIVE" revised-launcher "$@"\n',
    ))
    second, second_report = create_kit()
    assert first_report["release_id"] != second_report["release_id"]
    install(second, prefix)
    assert command_output(command, "web") == "synthetic-v1 revised-launcher web"
    result = subprocess.run([str(command), "update", "--rollback"], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr
    assert command_output(command, "web") == "synthetic-v1 web"


@MAC_INSTALLER
def test_version_user_data_prevents_uninstall_and_external_data_survives(tmp_path, create_kit):
    kit, _ = create_kit()
    prefix = tmp_path / "owned-prefix"
    command = install(kit, prefix)
    root = prefix / "share/liquid-agent"
    release = (root / "current").read_text().strip()
    embedded = root / "versions" / release / "unexpected-research-data"
    embedded.mkdir()
    payload = embedded / "preserve.txt"
    payload.write_text("Synthetic fixture; never a real participant record.\n")
    assert invoke(kit, "uninstall.sh", prefix).returncode != 0
    assert payload.is_file() and command.is_file()
    payload.unlink()
    embedded.rmdir()
    separate = tmp_path / "independent-user-data"
    separate.mkdir()
    preserved = separate / "research.txt"
    preserved.write_text("Synthetic independent storage.\n")
    result = subprocess.run([str(command), "uninstall"], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert preserved.is_file()
    assert not command.exists() and not root.exists()
    backups = list((prefix / "share").glob(".liquid-agent-cli-uninstalled.*"))
    assert len(backups) == 1 and (backups[0] / "liquid-agent/versions" / release).is_dir()


@MAC_INSTALLER
def test_immutable_installed_version_is_not_overwritten(tmp_path, create_kit):
    kit, _ = create_kit()
    prefix = tmp_path / "owned-prefix"
    command = install(kit, prefix)
    root = prefix / "share/liquid-agent"
    release = (root / "current").read_text().strip()
    altered = root / "versions" / release / "runtime/frontend/dist/index.html"
    altered.write_text("Synthetic manual edit.\n")
    assert invoke(kit, "install.sh", prefix).returncode != 0
    assert altered.read_text() == "Synthetic manual edit.\n"
    assert command.is_file() and (root / "current").read_text().strip() == release


@MAC_INSTALLER
@pytest.mark.parametrize("tamper", [
    "nested-user-file", "empty-directory", "modified-native", "symlinked-runtime",
    "escaping-link", "changed-internal-link", "symlinked-versions",
])
def test_all_retained_versions_are_validated_before_any_lifecycle_mutation(tmp_path, create_kit, tamper):
    first, _ = create_kit()
    prefix = tmp_path / "owned prefix"
    command = install(first, prefix)
    root = prefix / "share/liquid-agent"
    previous_id = (root / "current").read_text().strip()
    second, _ = create_kit(version="0.1.1")
    install(second, prefix)
    third, third_report = create_kit(version="0.1.2")
    old_runtime = root / "versions" / previous_id / "runtime"
    preserved = None
    if tamper == "nested-user-file":
        preserved = old_runtime / "private research" / "preserve.txt"
        preserved.parent.mkdir()
        preserved.write_text("Synthetic test data, not a real research record.\n")
    elif tamper == "empty-directory":
        preserved = old_runtime / "unexpected empty directory"
        preserved.mkdir()
    elif tamper == "modified-native":
        preserved = old_runtime / "native/liquid-agent"
        preserved.write_text("Synthetic modified executable; must not run.\n")
    elif tamper == "symlinked-runtime":
        preserved = tmp_path / "preserved external runtime"
        old_runtime.rename(preserved)
        old_runtime.symlink_to(preserved, target_is_directory=True)
    elif tamper == "symlinked-versions":
        preserved = tmp_path / "preserved external versions"
        (root / "versions").rename(preserved)
        (root / "versions").symlink_to(preserved, target_is_directory=True)
    else:
        link = old_runtime / "tools/codex"
        link.unlink()
        if tamper == "escaping-link":
            preserved = tmp_path / "preserved external tool.txt"
            preserved.write_text("Synthetic external target.\n")
            link.symlink_to(preserved)
        else:
            # Same target bytes, different path: SHA alone would miss this.
            link.symlink_to("vendor with spaces/codex-other")
            preserved = link
    current_before = (root / "current").read_bytes()
    previous_before = (root / "previous").read_bytes()
    shim_before = command.read_bytes()
    owner_before = (root / ".liquid-agent-cli-owner").read_bytes()
    content_before = preserved.read_bytes() if preserved.is_file() else None
    for kit, script, arguments in (
        (third, "install.sh", ()), (second, "install.sh", ()),
        (second, "install.sh", ("--rollback",)), (second, "uninstall.sh", ()),
    ):
        result = invoke(kit, script, prefix, *arguments)
        assert result.returncode != 0, result.stdout + result.stderr
        assert (root / "current").read_bytes() == current_before
        assert (root / "previous").read_bytes() == previous_before
        assert command.read_bytes() == shim_before
        assert (root / ".liquid-agent-cli-owner").read_bytes() == owner_before
        assert preserved.exists()
        if content_before is not None:
            assert preserved.read_bytes() == content_before
        assert not (root / "versions" / third_report["release_id"]).exists()
        assert not list((prefix / "share").glob(".liquid-agent-cli-uninstalled.*"))


@MAC_INSTALLER
@pytest.mark.parametrize("extra_type", ["file", "empty-directory"])
def test_downloaded_kit_inventory_rejects_extra_nested_data(tmp_path, create_kit, extra_type):
    kit, _ = create_kit()
    extra = kit / "runtime/frontend/dist" / "unexpected research data"
    if extra_type == "file":
        extra.write_text("Synthetic downloaded fixture.\n")
    else:
        extra.mkdir()
    prefix = tmp_path / "uninstalled-prefix"
    result = invoke(kit, "install.sh", prefix)
    assert result.returncode != 0
    assert extra.exists()
    assert not (prefix / "share/liquid-agent").exists()


@MAC_INSTALLER
def test_multiline_and_traversal_version_pointers_are_rejected(tmp_path, create_kit):
    kit, _ = create_kit()
    prefix = tmp_path / "owned-prefix"
    command = install(kit, prefix)
    pointer = prefix / "share/liquid-agent/current"
    original = pointer.read_text().strip()
    for unsafe in (original + "\n" + original, "../../" + original, original + "\n../../elsewhere"):
        pointer.write_text(unsafe + "\n")
        result = subprocess.run([str(command), "--version"], capture_output=True, text=True, timeout=10)
        assert result.returncode != 0
        assert invoke(kit, "install.sh", prefix).returncode != 0
        assert invoke(kit, "uninstall.sh", prefix).returncode != 0
        assert pointer.read_text() == unsafe + "\n"
        assert command.is_file()


@MAC_INSTALLER
def test_binary_header_floor_is_enforced_without_claiming_older_os_was_tested(tmp_path, create_kit):
    kit, _ = create_kit(minimum_macos="999.0")
    result = invoke(kit, "install.sh", tmp_path / "unsupported-os-prefix")
    assert result.returncode != 0
    assert "requires macOS 999.0 or newer" in result.stderr
    assert not (tmp_path / "unsupported-os-prefix/share/liquid-agent").exists()


@pytest.mark.parametrize("filename", ["newline\nfile.txt", "tab\tfile.txt"])
def test_inventory_audit_rejects_control_character_paths(tmp_path, application_resources, filename, monkeypatch):
    app, resources = application_resources
    if os.name == "nt":
        # Win32 forbids creating these names. Inject the path into the audit
        # iterator so its portable inventory rule is still exercised.
        real_rglob = Path.rglob
        contents = list(resources.rglob("*")) + [resources / filename]
        monkeypatch.setattr(Path, "rglob", lambda path, pattern: iter(contents) if path == resources else real_rglob(path, pattern))
    else:
        (resources / filename).write_text("Synthetic invalid path fixture.\n")
    with pytest.raises(ValueError, match="control characters"):
        KIT.create_kit(app, tmp_path / "rejected-output")


@pytest.mark.parametrize("relative", ["native/source.py", "frontend/dist/leak.js.map", "llm_config.json", "skills/user/SKILL.md"])
def test_source_and_private_state_audit_rejects_leaks(tmp_path, application_resources, relative):
    app, resources = application_resources
    candidate = resources / relative
    candidate.parent.mkdir(parents=True, exist_ok=True)
    candidate.write_text("Synthetic forbidden development/private fixture.\n")
    with pytest.raises(ValueError, match="source|private/development"):
        KIT.create_kit(app, tmp_path / "rejected-output")
    assert not (tmp_path / "rejected-output").exists()


def test_runtime_external_symlink_is_rejected(tmp_path, application_resources):
    app, resources = application_resources
    external = tmp_path / "external-fixture.txt"
    external.write_text("Synthetic external file.\n")
    if not file_symlink(resources / "external-link", external):
        pytest.skip("Windows account cannot create file symlinks; actual directory reparse rejection is covered separately.")
    with pytest.raises(ValueError, match="symlink leaves"):
        KIT.create_kit(app, tmp_path / "rejected-output")
    assert external.is_file()


def test_runtime_external_directory_reparse_is_rejected(tmp_path, application_resources):
    app, resources = application_resources
    external = tmp_path / "external-directory"
    external.mkdir()
    sentinel = external / "preserve.txt"
    sentinel.write_text("Synthetic external data must survive.\n")
    directory_link(resources / "external-directory-link", external)
    with pytest.raises(ValueError, match="symlink leaves|junction"):
        KIT.create_kit(app, tmp_path / "rejected-output")
    assert sentinel.is_file() and not (tmp_path / "rejected-output").exists()


def test_version_platform_conflicts_and_linux_resource_input(tmp_path, application_resources):
    app, resources = application_resources
    with pytest.raises(ValueError, match="version must match"):
        KIT.create_kit(app, tmp_path / "wrong-version", version="0.1.1")
    with pytest.raises(ValueError, match="platform does not match"):
        KIT.create_kit(app, tmp_path / "wrong-platform", platform_name="linux-x64")
    (resources / "build-info.json").write_text(json.dumps({
        "version": "0.1.0", "platform": "linux-x64", "synthetic_fixture": True,
    }))
    report = KIT.create_kit(None, tmp_path / "linux-output", resources=resources, platform_name="linux-x64", no_tar=True)
    kit = Path(report["kit"])
    assert kit.name.endswith("linux-x64-kit")
    assert (kit / "runtime/frontend/dist/index.html").is_file()
    assert json.loads((kit / "manifest.json").read_text())["platform"] == "linux-x64"
    # Generation is metadata/layout QA only. Never pretend that this fixture
    # is a Linux native executable or run it on an incompatible host.
    if platform.system() == "Darwin":
        assert invoke(kit, "install.sh", tmp_path / "wrong-host").returncode != 0


def test_missing_full_product_resources_are_rejected(tmp_path, application_resources):
    app, resources = application_resources
    (resources / "frontend/dist/index.html").unlink()
    with pytest.raises(ValueError, match="Complete compiled application resource is missing"):
        KIT.create_kit(app, tmp_path / "incomplete-output")


def test_existing_kit_is_preserved(tmp_path, application_resources):
    app, _ = application_resources
    output = tmp_path / "output"
    report = KIT.create_kit(app, output, no_tar=True)
    marker = Path(report["kit"]) / "manifest.json"
    before = marker.read_bytes()
    with pytest.raises(FileExistsError, match="Existing kit preserved"):
        KIT.create_kit(app, output, no_tar=True)
    assert marker.read_bytes() == before
