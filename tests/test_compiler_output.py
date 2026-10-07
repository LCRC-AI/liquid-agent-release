"""Tiny ownership fixtures; never compile or execute a native application."""

from __future__ import annotations

import importlib
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/release"))
try:
    COMPILER = importlib.import_module("compiler_output")
    from fixture_paths import directory_link, file_symlink
finally:
    sys.path.pop(0)


@pytest.fixture
def compiler_tree(tmp_path):
    work = tmp_path / "external-work"
    root = work / "nuitka"
    build, dist = root / "entry.build", root / "entry.dist"
    build.mkdir(parents=True)
    dist.mkdir()
    (build / "module.fixture.c").write_text("Synthetic generated C fixture.\n")
    (dist / "liquid-agent").write_text("Synthetic native fixture; never execute.\n")
    (dist / "libfixture.so").write_text("Synthetic library fixture.\n")
    if not file_symlink(dist / "alias.so", "libfixture.so"):
        # The ordinary-copy fixture still exercises exact inventory/hashing.
        # Tests specifically requiring file symlinks probe that capability.
        (dist / "alias.so").write_bytes((dist / "libfixture.so").read_bytes())
    metadata = tmp_path / "external-metadata"
    metadata.mkdir()
    for name in ("compile-command.json", "compile-source-fingerprint.json", "nuitka-report.xml"):
        (metadata / name).write_text("Synthetic compiler metadata fixture.\n")
    return work, root, dist, metadata


def record(tree):
    work, _, dist, metadata = tree
    return COMPILER.record_compiler_output(work, dist, metadata)


def test_owned_output_is_removed_after_matching_accepted_hash(compiler_tree):
    work, root, dist, metadata = compiler_tree
    tools = work / "tools/python/venv"
    tools.mkdir(parents=True)
    (tools / "pyvenv.cfg").write_text("Reusable synthetic environment.\n")
    cache = work / "ccache-cache"
    cache.mkdir()
    (cache / "reusable.o").write_text("Reusable compiler cache fixture.\n")
    marker = record(compiler_tree)
    assert marker["status"] == "recorded"
    assert marker["project"]["repository"] == str(ROOT)
    assert marker["compiler_metadata"]["compile-command.json"] == COMPILER.digest(metadata / "compile-command.json")
    alias = next(row for row in marker["inventory"] if row["path"] == "entry.dist/alias.so")
    if (dist / "alias.so").is_symlink():
        assert alias["type"] == "symlink" and alias["target"] == "libfixture.so"
    else:
        assert alias["type"] == "file" and alias["sha256"] == COMPILER.digest(dist / "libfixture.so")
    result = COMPILER.cleanup_compiler_output(work, COMPILER.digest(dist / "liquid-agent"))
    assert result["status"] == "removed" and result["bytes_removed"] > 0
    assert not root.exists()
    assert (tools / "pyvenv.cfg").exists() and (cache / "reusable.o").exists()
    assert metadata.exists()


def test_external_explicit_dist_and_markerless_output_are_preserved(compiler_tree, tmp_path):
    work, root, _, metadata = compiler_tree
    outside = tmp_path / "explicit-dist"
    outside.mkdir()
    (outside / "liquid-agent").write_text("Explicit source fixture.\n")
    result = COMPILER.record_compiler_output(work, outside, metadata)
    assert result["status"] == "skipped" and not (root / COMPILER.MARKER).exists()
    result = COMPILER.cleanup_compiler_output(work, "a" * 64)
    assert result["status"] == "skipped" and root.exists() and outside.exists()


def test_windows_native_executable_name_is_supported(compiler_tree):
    work, root, dist, _ = compiler_tree
    (dist / "liquid-agent").rename(dist / "liquid-agent.exe")
    marker = record(compiler_tree)
    assert marker["binary"] == "entry.dist/liquid-agent.exe"
    COMPILER.cleanup_compiler_output(work, marker["native_sha256"])
    assert not root.exists()


@pytest.mark.parametrize("mutation", ["native", "library", "extra-file", "extra-directory", "mode", "symlink", "directory-link"])
def test_changed_tree_refuses_all_deletion(compiler_tree, mutation):
    work, root, dist, _ = compiler_tree
    marker = record(compiler_tree)
    if mutation == "native":
        (dist / "liquid-agent").write_text("Changed native fixture.\n")
    elif mutation == "library":
        (dist / "libfixture.so").write_text("Changed library fixture.\n")
    elif mutation == "extra-file":
        (root / "entry.build/research-data.csv").write_text("Private fixture must survive.\n")
    elif mutation == "extra-directory":
        (dist / "unexpected-empty-directory").mkdir()
    elif mutation == "mode":
        # Windows supports the write-protection bit, rather than POSIX execute
        # bits. Mutate an actual recorded mode on either host.
        (dist / "libfixture.so").chmod(0o444 if os.name == "nt" else 0o755)
    elif mutation == "directory-link":
        external = work / "outside-directory"
        external.mkdir()
        directory_link(dist / "directory-link", external)
    else:
        (dist / "alias.so").unlink()
        if not file_symlink(dist / "alias.so", "liquid-agent"):
            pytest.skip("Windows account cannot create file symlinks; real directory reparse rejection is tested separately.")
    try:
        with pytest.raises(ValueError, match="changed|accepted|junction|escaping"):
            COMPILER.cleanup_compiler_output(work, marker["native_sha256"])
    finally:
        if mutation == "mode":
            (dist / "libfixture.so").chmod(0o666)
    assert root.exists() and (root / COMPILER.MARKER).exists()


def test_mismatched_accepted_hash_refuses_deletion(compiler_tree):
    work, root, _, _ = compiler_tree
    record(compiler_tree)
    with pytest.raises(ValueError, match="accepted native"):
        COMPILER.cleanup_compiler_output(work, "0" * 64)
    assert root.exists()


def test_unowned_root_entry_blocks_marker_and_cleanup(compiler_tree):
    work, root, _, _ = compiler_tree
    marker = record(compiler_tree)
    (root / "unrelated.txt").write_text("Unrelated fixture is preserved.\n")
    with pytest.raises(ValueError, match="unowned root entries"):
        record(compiler_tree)
    with pytest.raises(ValueError, match="unowned root entries"):
        COMPILER.cleanup_compiler_output(work, marker["native_sha256"])
    assert (root / "unrelated.txt").exists()


def test_escaping_symlink_is_never_adopted(compiler_tree, tmp_path):
    _, root, dist, _ = compiler_tree
    outside = tmp_path / "unrelated-private.txt"
    outside.write_text("Private fixture is preserved.\n")
    if not file_symlink(dist / "escaping-link", outside):
        pytest.skip("Windows account cannot create file symlinks; directory reparse rejection is tested separately.")
    with pytest.raises(ValueError, match="escaping"):
        record(compiler_tree)
    assert outside.read_text() == "Private fixture is preserved.\n"
    assert not (root / COMPILER.MARKER).exists()


def test_nuitka_support_source_links_are_recorded_without_traversing_targets(compiler_tree, tmp_path, monkeypatch):
    work, root, _, _ = compiler_tree
    package = tmp_path / "installed-nuitka"
    source = package / "build/static_src"
    source.mkdir(parents=True)
    generated = root / "entry.build/static_src"
    generated.mkdir()
    names = ("MainProgram.c", "CompiledFunctionType.c")
    for name in names:
        (source / name).write_text("Installed Nuitka source fixture.\n")
        if not file_symlink(generated / name, source / name):
            pytest.skip("Nuitka file-symlink support exception requires actual OS file-symlink capability.")
    monkeypatch.setattr(COMPILER.importlib.util, "find_spec", lambda name: SimpleNamespace(submodule_search_locations=[str(package)]))
    original_digest = COMPILER.digest
    def confined_digest(path):
        assert not path.is_relative_to(source), "Never read external support source contents."
        return original_digest(path)
    monkeypatch.setattr(COMPILER, "digest", confined_digest)
    marker = record(compiler_tree)
    links = [row for row in marker["inventory"] if row.get("nuitka_static_source")]
    assert {row["target"] for row in links} == {str(source / name) for name in names}
    assert all(row["type"] == "symlink" and "sha256" not in row for row in links)
    COMPILER.cleanup_compiler_output(work, marker["native_sha256"])
    assert not root.exists()
    assert all((source / name).read_text() == "Installed Nuitka source fixture.\n" for name in names)


@pytest.mark.parametrize("link_path,target_path", [
    ("entry.build/static_src/MainProgram.c", "other-package/MainProgram.c"),
    ("entry.build/unrelated.c", "installed-nuitka/build/static_src/MainProgram.c"),
    ("entry.dist/MainProgram.c", "installed-nuitka/build/static_src/MainProgram.c"),
    ("entry.build/static_src/directory-link", "installed-nuitka/build/static_src"),
])
def test_unrelated_external_compiler_links_remain_rejected(compiler_tree, tmp_path, monkeypatch, link_path, target_path):
    _, root, _, _ = compiler_tree
    source = tmp_path / "installed-nuitka/build/static_src"
    source.mkdir(parents=True)
    (source / "MainProgram.c").write_text("Installed support source fixture.\n")
    target = tmp_path / target_path
    if target != source:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("Unrelated source fixture.\n")
    link = root / link_path
    link.parent.mkdir(parents=True, exist_ok=True)
    if target == source:
        directory_link(link, target)
    elif not file_symlink(link, target):
        pytest.skip("Windows account cannot create file symlinks; real directory reparse rejection is tested separately.")
    monkeypatch.setattr(COMPILER, "nuitka_static_source_root", lambda: source)
    with pytest.raises(ValueError, match="escaping or broken symbolic link|junction"):
        record(compiler_tree)
    assert target.exists() and not (root / COMPILER.MARKER).exists()


def test_symlink_marker_refuses_cleanup(compiler_tree, tmp_path):
    work, root, _, _ = compiler_tree
    marker = record(compiler_tree)
    path = root / COMPILER.MARKER
    outside = tmp_path / "marker-backup.json"
    path.rename(outside)
    if not file_symlink(path, outside):
        pytest.skip("Windows account cannot create file symlinks; ordinary marker ownership checks remain active.")
    with pytest.raises(ValueError, match="ordinary file"):
        COMPILER.cleanup_compiler_output(work, marker["native_sha256"])
    assert outside.exists() and root.exists()


def test_symlink_work_ancestor_is_rejected(compiler_tree, tmp_path):
    work, root, _, _ = compiler_tree
    linked = tmp_path / "linked-work"
    directory_link(linked, work)
    with pytest.raises(ValueError, match="symlink/junction ancestors"):
        COMPILER.cleanup_compiler_output(linked, "a" * 64)
    assert root.exists()


@pytest.mark.parametrize("field", ["product", "root", "schema_version", "project"])
def test_invalid_ownership_record_refuses_cleanup(compiler_tree, field):
    work, root, _, _ = compiler_tree
    marker = record(compiler_tree)
    path = root / COMPILER.MARKER
    value = json.loads(path.read_text())
    value[field] = "Unowned fixture."
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="ownership, project or recipe identity"):
        COMPILER.cleanup_compiler_output(work, marker["native_sha256"])
    assert root.exists()


def test_repository_work_directory_is_rejected():
    with pytest.raises(ValueError, match="outside the project workspace"):
        COMPILER.cleanup_compiler_output(ROOT / ".release-build", "a" * 64)
