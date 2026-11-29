"""The shipped CPython notice must come from the actual build interpreter."""
from pathlib import Path
import hashlib
import json
import sys
import sysconfig

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "release"))
import build_macos


@pytest.mark.parametrize("relative", [
    "numpy-2.4.6.dist-info/licenses/numpy/_core/src/multiarray/dragon4_LICENSE.txt",
    "example-1.0.dist-info/licenses/COPYRIGHT",
    "example/NOTICE.txt",
])
def test_original_metadata_notice_names_are_preserved(relative):
    assert build_macos.original_distribution_notice(relative)


@pytest.mark.parametrize("relative", ["example/module.py", "example/docs/index.html"])
def test_unrelated_distribution_files_are_not_notices(relative):
    assert not build_macos.original_distribution_notice(relative)


def test_scientific_method_notices_preserve_upstream_files(tmp_path):
    build_macos.collect_method_notices(tmp_path)
    sources = [
        "third_party/cfdna-size-deconvolution/LICENSE",
        "third_party/dreams/LICENSE", "third_party/dreams/LICENSE-APACHE-2.0", "third_party/dreams/NOTICE.md",
        "third_party/fastneo/LICENSE", "third_party/fastneo/NOTICE", "third_party/genellm/NOTICE.md",
        "third_party/msstats/LICENSE", "third_party/msstats/NOTICE",
        "src/liquidbiopsy_agent/analysis/licenses/spectra/MPL-2.0.txt",
        "src/liquidbiopsy_agent/analysis/licenses/spectra/NOTICE.txt",
    ]
    expected = {}
    for relative in sources:
        source = build_macos.REPO / relative
        expected[Path(source.parent.name) / source.name] = source.read_bytes()
    root = tmp_path / "methods"
    copied = {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
    assert copied == expected


def license_layout(tmp_path, monkeypatch):
    base = tmp_path / "official-python"
    stdlib = base / "Lib"
    venv = tmp_path / "release-venv"
    output = tmp_path / "licenses"
    for directory in (stdlib, venv, output):
        directory.mkdir(parents=True)
    monkeypatch.setattr(sysconfig, "get_path", lambda name: str(stdlib))
    monkeypatch.setattr(build_macos.sys, "base_prefix", str(base))
    monkeypatch.setattr(build_macos.sys, "prefix", str(venv))
    return base, stdlib, output


def test_windows_venv_preserves_original_base_interpreter_license(tmp_path, monkeypatch):
    base, _, output = license_layout(tmp_path, monkeypatch)
    original = b"Synthetic original CPython license fixture\r\n"
    (base / "LICENSE.txt").write_bytes(original)
    copied = build_macos.collect_cpython_license(output)
    assert copied.name == "CPython-LICENSE.txt"
    assert copied.read_bytes() == original


def test_standard_library_license_remains_preferred(tmp_path, monkeypatch):
    base, stdlib, output = license_layout(tmp_path, monkeypatch)
    (base / "LICENSE.txt").write_text("Base fixture license", encoding="utf-8")
    original = b"Synthetic standard-library license fixture\n"
    (stdlib / "LICENSE.rst").write_bytes(original)
    assert build_macos.collect_cpython_license(output).read_bytes() == original


def test_missing_original_interpreter_license_blocks_collection(tmp_path, monkeypatch):
    _, _, output = license_layout(tmp_path, monkeypatch)
    with pytest.raises(RuntimeError, match="original CPython runtime license is missing"):
        build_macos.collect_cpython_license(output)
    assert not (output / "CPython-LICENSE.txt").exists()


@pytest.fixture
def nuget_notice_layout(tmp_path, monkeypatch):
    """Synthetic fixtures exercise identity checks without changing a runtime."""
    source = tmp_path / "nuget-notices"
    source.mkdir()
    destination = tmp_path / "release"
    base_interpreter = tmp_path / "official-python.exe"
    base_interpreter.write_bytes(b"Synthetic base interpreter identity fixture")
    monkeypatch.setattr(build_macos.sys, "_base_executable", str(base_interpreter))
    monkeypatch.setattr(build_macos.platform, "python_version", lambda: "3.12.10")
    monkeypatch.setattr(build_macos.platform, "system", lambda: "Windows")
    monkeypatch.setattr(build_macos.platform, "machine", lambda: "AMD64")
    metadata = b'''<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://schemas.microsoft.com/packaging/2013/05/nuspec.xsd">
  <metadata><id>python</id><version>3.12.10</version></metadata>
</package>
'''
    originals = {
        "CPython-NUGET.nuspec": metadata,
        "CPython-LICENSE.txt": b"Synthetic original CPython fixture\r\n",
        "wheels/sqlite-vec/LICENSE-MIT.txt": b"Synthetic original wheel notice fixture\n",
    }
    for name, data in originals.items():
        original = source / name
        original.parent.mkdir(parents=True, exist_ok=True)
        original.write_bytes(data)
    manifest = {
        "distribution_kind": "cpython-windows-nuget",
        "python_version": "3.12.10",
        "target_triple": "x86_64-pc-windows-msvc",
        "base_interpreter_sha256": build_macos.sha256(base_interpreter),
        "nupkg_sha256": hashlib.sha256(b"Synthetic nupkg identity fixture").hexdigest(),
        "source_url": "https://api.nuget.org/v3-flatcontainer/python/3.12.10/python.3.12.10.nupkg",
        "license_files": {name: {"sha256": hashlib.sha256(data).hexdigest()} for name, data in originals.items()},
    }

    def save():
        (source / "native-runtime-notices.json").write_text(json.dumps(manifest), encoding="utf-8")

    save()
    return source, destination, base_interpreter, originals, manifest, save


def test_official_nuget_notices_use_original_metadata_and_preserve_wheel_notices(nuget_notice_layout):
    source, destination, _, originals, manifest, _ = nuget_notice_layout
    report = build_macos.collect_native_notices(destination, source)
    assert report["distribution_kind"] == "cpython-windows-nuget"
    assert report["upstream_nupkg_sha256"] == manifest["nupkg_sha256"]
    assert report["upstream_archive_sha256"] == manifest["nupkg_sha256"]
    assert report["base_interpreter_sha256"] == manifest["base_interpreter_sha256"]
    assert report["upstream_metadata_sha256"] == manifest["license_files"]["CPython-NUGET.nuspec"]["sha256"]
    assert report["upstream_package_id"] == "python"
    assert report["upstream_package_version"] == "3.12.10"
    assert report["upstream_source_url"] == manifest["source_url"]
    assert report["per_target_native_linkage_audit_required"]
    for name, data in originals.items():
        assert (destination / "third-party-licenses" / "CPython-native" / name).read_bytes() == data
    assert not (destination / "third-party-licenses" / "CPython-native" / "PBS-PYTHON.json").exists()


@pytest.mark.parametrize("field,value", [
    ("python_version", "3.12.9"),
    ("target_triple", "aarch64-pc-windows-msvc"),
])
def test_nuget_interpreter_version_and_target_must_match(nuget_notice_layout, field, value):
    source, destination, _, _, manifest, save = nuget_notice_layout
    manifest[field] = value
    save()
    with pytest.raises(RuntimeError, match="release interpreter and target"):
        build_macos.collect_native_notices(destination, source)


def test_nuget_base_interpreter_change_is_rejected(nuget_notice_layout):
    source, destination, base_interpreter, _, _, _ = nuget_notice_layout
    base_interpreter.write_bytes(b"Different synthetic base interpreter")
    with pytest.raises(RuntimeError, match="actual base interpreter SHA256"):
        build_macos.collect_native_notices(destination, source)
    assert not (destination / "third-party-licenses").exists()


def test_nuget_original_metadata_change_is_rejected(nuget_notice_layout):
    source, destination, _, _, _, _ = nuget_notice_layout
    with (source / "CPython-NUGET.nuspec").open("ab") as stream:
        stream.write(b"\n<!-- changed metadata -->\n")
    with pytest.raises(RuntimeError, match="Native upstream notice changed: CPython-NUGET.nuspec"):
        build_macos.collect_native_notices(destination, source)
    assert not (destination / "third-party-licenses").exists()


@pytest.mark.parametrize("old,new", [(b"<id>python</id>", b"<id>other-python</id>"), (b"<version>3.12.10</version>", b"<version>3.12.9</version>")])
def test_nuget_metadata_identity_and_version_are_checked(nuget_notice_layout, old, new):
    source, destination, _, _, manifest, save = nuget_notice_layout
    metadata = source / "CPython-NUGET.nuspec"
    metadata.write_bytes(metadata.read_bytes().replace(old, new))
    manifest["license_files"][metadata.name]["sha256"] = build_macos.sha256(metadata)
    save()
    with pytest.raises(RuntimeError, match="nuspec identity/version"):
        build_macos.collect_native_notices(destination, source)


@pytest.mark.parametrize("name", ["CPython-NUGET.nuspec", "CPython-LICENSE.txt"])
def test_nuget_requires_hashes_for_original_metadata_and_cpython_license(nuget_notice_layout, name):
    source, destination, _, _, manifest, save = nuget_notice_layout
    manifest["license_files"][name] = {}
    save()
    with pytest.raises(RuntimeError, match="SHA256-bound original"):
        build_macos.collect_native_notices(destination, source)


def test_nuget_distribution_requires_windows(nuget_notice_layout, monkeypatch):
    source, destination, _, _, manifest, save = nuget_notice_layout
    monkeypatch.setattr(build_macos.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(build_macos.platform, "machine", lambda: "arm64")
    manifest["target_triple"] = "aarch64-apple-darwin"
    save()
    with pytest.raises(RuntimeError, match="supported Windows"):
        build_macos.collect_native_notices(destination, source)


def test_unknown_native_distribution_kind_is_rejected(nuget_notice_layout):
    source, destination, _, _, manifest, save = nuget_notice_layout
    manifest["distribution_kind"] = "unreviewed-python-distribution"
    save()
    with pytest.raises(RuntimeError, match="Unknown native Python distribution kind"):
        build_macos.collect_native_notices(destination, source)


@pytest.mark.parametrize("relative", ["../outside.txt", "source.py"])
def test_nuget_keeps_original_notice_path_guards(nuget_notice_layout, relative):
    source, destination, _, _, manifest, save = nuget_notice_layout
    manifest["license_files"][relative] = {"sha256": "0" * 64}
    save()
    with pytest.raises(RuntimeError, match="Unsafe native notice filename"):
        build_macos.collect_native_notices(destination, source)


def test_legacy_pbs_layout_without_distribution_kind_still_works(nuget_notice_layout):
    source, destination, _, _, manifest, save = nuget_notice_layout
    manifest.pop("distribution_kind")
    manifest["license_files"].pop("CPython-NUGET.nuspec")
    manifest["archive_sha256"] = hashlib.sha256(b"Synthetic legacy PBS archive fixture").hexdigest()
    original_metadata = b'{"fixture": "Original PBS metadata"}\n'
    (source / "PBS-PYTHON.json").write_bytes(original_metadata)
    save()
    report = build_macos.collect_native_notices(destination, source)
    assert report["distribution_kind"] == "python-build-standalone"
    assert report["upstream_archive_sha256"] == manifest["archive_sha256"]
    assert (destination / "third-party-licenses" / "CPython-native" / "PBS-PYTHON.json").read_bytes() == original_metadata
    assert not (destination / "third-party-licenses" / "CPython-native" / "CPython-NUGET.nuspec").exists()
