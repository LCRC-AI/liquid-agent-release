"""No compiler or application execution is needed to verify path isolation."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/release"))
try:
    from fixture_paths import directory_link
finally:
    sys.path.pop(0)
SPEC = importlib.util.spec_from_file_location("liquid_release_paths", ROOT / "scripts/release/release_paths.py")
assert SPEC and SPEC.loader
PATHS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PATHS)


@pytest.fixture(autouse=True)
def machine_paths(tmp_path, monkeypatch):
    # On macOS /var is a symlink to /private/var; use a canonical fixture root.
    root = tmp_path.resolve()
    monkeypatch.setattr(PATHS, "_home_directory", lambda: root / "home")
    monkeypatch.delenv(PATHS.TOOLS_ENV, raising=False)
    monkeypatch.delenv(PATHS.WORK_ENV, raising=False)
    return root


def test_defaults_share_tools_but_isolate_checkout_work(machine_paths):
    first = machine_paths / "home/workspaces/a/liquid-agent-release"
    second = machine_paths / "home/workspaces/b/liquid-agent-release"
    tools = machine_paths / "home/.local/share/lcrc-release-tools"
    assert PATHS.build_tool_root(first) == PATHS.build_tool_root(second) == tools
    first_work = PATHS.build_work_root(first)
    second_work = PATHS.build_work_root(second)
    assert first_work != second_work
    assert first_work.parent == second_work.parent == machine_paths / "home/.cache/lcrc-release-build"
    assert first_work.name.startswith("liquid-agent-release-")
    assert not first_work.is_relative_to(first)
    assert not tools.exists()
    assert not first_work.exists()


def test_checkout_key_normalizes_aliases_and_keeps_names_safe(machine_paths):
    repo = machine_paths / "home/workspaces/my project !"
    assert PATHS.project_cache_key(repo) == PATHS.project_cache_key(repo / "sub/..")
    assert PATHS.project_cache_key(repo).startswith("my-project-")
    assert "/" not in PATHS.project_cache_key(repo)
    assert " " not in PATHS.project_cache_key(repo)


def test_target_directory_and_environment_are_shared_by_platform(machine_paths):
    repo = machine_paths / "workspace"
    work = PATHS.build_work_root(repo)
    assert PATHS.build_work_root(repo, "linux-x64") == work / "linux-x64"
    assert PATHS.default_release_environment(repo) == PATHS.build_tool_root(repo) / "python/macos-arm64/venv"
    assert PATHS.default_release_environment(repo, "windows-arm64") == PATHS.build_tool_root(repo) / "python/windows-arm64/venv"


def test_overrides_are_exact_external_roots(machine_paths, monkeypatch):
    repo = machine_paths / "workspace"
    tools = machine_paths / "computer-tools"
    work = machine_paths / "private work"
    monkeypatch.setenv(PATHS.TOOLS_ENV, str(tools))
    monkeypatch.setenv(PATHS.WORK_ENV, str(work))
    assert PATHS.build_tool_root(repo) == tools
    assert PATHS.build_work_root(repo) == work
    assert PATHS.build_work_root(repo, "macos-arm64") == work / "macos-arm64"
    assert PATHS.default_release_environment(repo) == tools / "python/macos-arm64/venv"


@pytest.mark.parametrize("name", [PATHS.TOOLS_ENV, PATHS.WORK_ENV])
@pytest.mark.parametrize("relative", [".", "tools", "release-artifacts/v0.1.0/macos-arm64"])
def test_override_cannot_live_in_the_workspace(machine_paths, monkeypatch, name, relative):
    repo = machine_paths / "workspace"
    monkeypatch.setenv(name, str(repo / relative))
    with pytest.raises(ValueError, match="outside the project workspace"):
        (PATHS.build_tool_root if name == PATHS.TOOLS_ENV else PATHS.build_work_root)(repo)


@pytest.mark.parametrize("name", [PATHS.TOOLS_ENV, PATHS.WORK_ENV])
def test_override_cannot_be_workspace_ancestor_or_empty(machine_paths, monkeypatch, name):
    repo = machine_paths / "home/workspace"
    function = PATHS.build_tool_root if name == PATHS.TOOLS_ENV else PATHS.build_work_root
    for value in (str(machine_paths / "home"), str(machine_paths), "", "  "):
        monkeypatch.setenv(name, value)
        with pytest.raises(ValueError):
            function(repo)


@pytest.mark.parametrize("name", [PATHS.TOOLS_ENV, PATHS.WORK_ENV])
@pytest.mark.parametrize("relative", ["public", "public/tools", "."])
def test_override_separate_from_custom_public_output(machine_paths, monkeypatch, name, relative):
    repo = machine_paths / "workspace"
    public = machine_paths / "external-public/public"
    value = machine_paths / "external-public" / relative
    monkeypatch.setenv(name, str(value))
    with pytest.raises(ValueError, match="separate from the public"):
        (PATHS.build_tool_root if name == PATHS.TOOLS_ENV else PATHS.build_work_root)(repo, public_dir=public)


@pytest.mark.parametrize("name", [PATHS.TOOLS_ENV, PATHS.WORK_ENV])
def test_symlink_ancestor_rejected_before_dotdot_normalization(machine_paths, monkeypatch, name):
    actual = machine_paths / "actual"
    actual.mkdir()
    alias = machine_paths / "alias"
    directory_link(alias, actual)
    monkeypatch.setenv(name, str(alias / "../new-tools"))
    with pytest.raises(ValueError, match="symbolic-link ancestors"):
        (PATHS.build_tool_root if name == PATHS.TOOLS_ENV else PATHS.build_work_root)(machine_paths / "workspace")


def test_descendant_environment_symlink_is_rejected(machine_paths, monkeypatch):
    tools = machine_paths / "tools"
    (tools / "python").mkdir(parents=True)
    other = machine_paths / "other"
    other.mkdir()
    directory_link(tools / "python/macos-arm64", other)
    monkeypatch.setenv(PATHS.TOOLS_ENV, str(tools))
    with pytest.raises(ValueError, match="symbolic-link ancestors"):
        PATHS.default_release_environment(machine_paths / "workspace")


@pytest.mark.parametrize("target", ["", "..", ".", "../macos-arm64", "macos/arm64", "/windows-x64", "macos arm64"])
def test_target_cannot_escape_its_directory(machine_paths, target):
    with pytest.raises(ValueError, match="safe single directory component"):
        PATHS.build_work_root(machine_paths / "workspace", target)
    with pytest.raises(ValueError, match="safe single directory component"):
        PATHS.default_release_environment(machine_paths / "workspace", target)


def test_override_file_is_not_a_tool_or_work_directory(machine_paths, monkeypatch):
    file = machine_paths / "not-a-directory"
    file.write_text("Fixture.\n", encoding="utf-8")
    for name, function in ((PATHS.TOOLS_ENV, PATHS.build_tool_root), (PATHS.WORK_ENV, PATHS.build_work_root)):
        monkeypatch.setenv(name, str(file))
        with pytest.raises(ValueError, match="must be a directory"):
            function(machine_paths / "workspace")
