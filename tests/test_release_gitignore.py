"""Keep installers local without hiding the source needed to build them."""

from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def ignore_repository(tmp_path: Path) -> Path:
    if shutil.which("git") is None:
        pytest.skip("Git is required to verify the actual ignore rules")
    subprocess.run(
        ["git", "-c", "init.templateDir=", "init", "--quiet", str(tmp_path)],
        check=True, capture_output=True,
    )
    (tmp_path / ".gitignore").write_text(
        (ROOT / ".gitignore").read_text(encoding="utf-8"), encoding="utf-8",
    )
    return tmp_path


def ignored(repository: Path, path: str) -> bool:
    result = subprocess.run(
        ["git", "-c", "core.excludesFile=", "-C", str(repository),
         "check-ignore", "--no-index", "--quiet", "--", path],
        capture_output=True,
    )
    assert result.returncode in {0, 1}, result.stderr.decode()
    return result.returncode == 0


@pytest.mark.parametrize("path", [
    "release-artifacts/v0.1.0/macos-arm64/manifest.json",
    "release-artifacts/v0.1.0/windows-x64/LiquidAgent-v0.1.0-windows-x64-cli.zip",
    "release-artifacts/v0.1.0/linux-x64/LiquidAgent-v0.1.0-linux-x64-kit.tar.gz",
    "copies/release-artifacts/native-resources/native/liquid-agent",
    ".release-build/venv/bin/python",
    ".release-build/nuitka/entry.dist/liquid-agent",
    "copies/.release-build/entry.build/module.c",
    "copies/lcrc-release-tools/python/macos-arm64/venv/bin/python",
    "copies/.release-tools/ccache/bin/ccache",
    "copies/venv/bin/python",
    "copies/node_modules/@openai/codex/bin/codex.js",
    "copies/node-v22.23.3-darwin-arm64/bin/node",
    "copies/powershell-7.6.6/pwsh",
    "copies/ccache-4.14.1-darwin/ccache",
    "copies/entry.build/module.c",
    "copies/entry.dist/liquid-agent",
    "copies/LIQUID-Agent-v0.1.0-windows-x64.zip",
    "copies/LIQUID-Agent-v0.1.0-windows-x64-cli/runtime/native/liquid-agent.exe",
    "LIQUID-Agent.app/Contents/MacOS/liquid-agent",
    "copies/LIQUID-Agent.app.previous-123/Contents/MacOS/liquid-agent",
    "copies/LiquidAgent-v0.1.0-macos-arm64-kit/runtime/native/liquid-agent",
    "copies/LiquidAgent-v0.1.0-windows-x64-cli/runtime/native/liquid-agent.exe",
    "LiquidAgent-v0.1.0-macos-arm64.zip",
    "copies/LiquidAgent-v0.1.0-macos-arm64-kit.zip",
    "copies/LiquidAgent-v0.1.0-linux-x64-kit.tar.gz",
    "copies/LiquidAgent-v0.1.0-linux-arm64-kit.tar.xz",
    *[f"copies/LiquidAgent-v0.1.0-installer.{extension}"
      for extension in ("dmg", "pkg", "exe", "msi", "AppImage", "deb", "rpm")],
])
def test_installers_and_build_outputs_are_ignored(ignore_repository: Path, path: str):
    assert ignored(ignore_repository, path)


@pytest.mark.parametrize("path", [
    "src/liquidbiopsy_agent/packaged.py",
    "src/liquidbiopsy_agent/resources.py",
    "frontend/src/UpdateControl.tsx",
    "scripts/release/build_cli_kit.py",
    "scripts/release/build_native.py",
    "scripts/release/requirements-macos-arm64.lock",
    "scripts/release/README.md",
    "scripts/release/release_paths.py",
    "tests/test_release_gitignore.py",
    "tests/fixtures/scientific-example.zip",
    "tests/fixtures/scientific-example.tar.gz",
    "docs/installer-guide.md",
    "README.md",
])
def test_source_and_unrelated_archives_remain_syncable(ignore_repository: Path, path: str):
    assert not ignored(ignore_repository, path)
