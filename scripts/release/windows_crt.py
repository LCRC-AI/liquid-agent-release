"""Normalize only two shared Windows CRT copies from reviewed original inputs."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import sys
import time
import xml.etree.ElementTree as ET

import compiler_output


# This exact record was independently prepared from the official signed VS2022
# redistributable, original Microsoft notices, headers, exports and version data.
# Paths alone never authorize a source. A different reviewed profile requires a
# deliberate update of this pinned identity rather than an arbitrary CLI hash.
REVIEWED_INPUT_SHA256 = "a3ac2ba9140c828b54846be97982cbe4f2f7413554a852e54c99204759420e5c"
SHARED_NAMES = {"vcruntime140.dll", "vcruntime140_1.dll"}


def ordinary(path: Path, *, directory: bool = False) -> Path:
    if not path.is_absolute():
        raise ValueError(f"Windows CRT inputs must use absolute paths: {path}")
    for ancestor in (path, *path.parents):
        if ancestor.is_symlink() or (hasattr(ancestor, "is_junction") and ancestor.is_junction()):
            raise ValueError(f"Windows CRT path contains a reparse alias: {ancestor}")
    mode = path.lstat().st_mode
    if not (stat.S_ISDIR(mode) if directory else stat.S_ISREG(mode)):
        raise ValueError(f"Windows CRT input is not ordinary: {path}")
    return path.resolve()


def pe_amd64(path: Path) -> None:
    with ordinary(path).open("rb") as stream:
        header = stream.read(64)
        if len(header) != 64 or header[:2] != b"MZ":
            raise ValueError(f"Windows CRT input is not a PE image: {path}")
        stream.seek(struct.unpack_from("<I", header, 60)[0])
        image = stream.read(26)
        if (len(image) != 26 or image[:4] != b"PE\0\0"
                or struct.unpack_from("<H", image, 4)[0] != 0x8664
                or struct.unpack_from("<H", image, 24)[0] != 0x20B):
            raise ValueError(f"Windows CRT input must be an AMD64 PE32+ image: {path}")


def file_version(path: Path) -> tuple[int, int, int, int]:
    """Read the actual fixed Win32 version resource without loading the binary."""
    if os.name != "nt":
        raise ValueError("Windows CRT normalization requires native Windows.")
    ordinary(path)
    api = ctypes.WinDLL("version", use_last_error=True)
    api.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    api.GetFileVersionInfoSizeW.restype = wintypes.DWORD
    api.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID]
    api.GetFileVersionInfoW.restype = wintypes.BOOL
    api.VerQueryValueW.argtypes = [wintypes.LPCVOID, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT)]
    api.VerQueryValueW.restype = wintypes.BOOL
    ignored = wintypes.DWORD()
    size = api.GetFileVersionInfoSizeW(str(path), ctypes.byref(ignored))
    if not size:
        raise ValueError(f"Windows CRT input has no version resource: {path}")
    data = ctypes.create_string_buffer(size)
    pointer, length = ctypes.c_void_p(), wintypes.UINT()
    if (not api.GetFileVersionInfoW(str(path), 0, size, data)
            or not api.VerQueryValueW(data, "\\", ctypes.byref(pointer), ctypes.byref(length))
            or length.value < 52):
        raise ValueError(f"Windows CRT fixed version resource is invalid: {path}")
    values = struct.unpack("<13I", ctypes.string_at(pointer, 52))
    if values[0] != 0xFEEF04BD:
        raise ValueError(f"Windows CRT fixed version signature is invalid: {path}")
    return (values[2] >> 16, values[2] & 0xFFFF, values[3] >> 16, values[3] & 0xFFFF)


def compiler_record(source_dir: Path) -> dict:
    vc = source_dir.parents[4]
    versions = ordinary(vc / "Tools/MSVC", directory=True)
    toolchains = [path for path in versions.iterdir() if re.fullmatch(r"\d+\.\d+\.\d+", path.name)]
    if not toolchains:
        raise ValueError("The reviewed VS CRT tree has no actual MSVC compiler.")
    selected = max(toolchains, key=lambda path: tuple(map(int, path.name.split("."))))
    compiler = ordinary(selected / "bin/Hostx64/x64/cl.exe")
    pe_amd64(compiler)
    version = file_version(compiler)
    if version[0] != 19:
        raise ValueError("This reviewed CRT profile supports the MSVC19 toolchain only.")
    return {"path": str(compiler), "sha256": compiler_output.digest(compiler), "file_version": ".".join(map(str, version)), "minimum_crt_version": [14, max(44, version[1])]}


def normalize_windows_shared_crt(*, source_dir: Path, evidence: Path, dist: Path,
                                 root: Path, metadata_dir: Path,
                                 native_notices_dir: Path, target: str) -> dict:
    if os.name != "nt" or target != "windows-x64":
        raise ValueError("Reviewed shared CRT normalization requires native Windows x64.")
    source_dir = ordinary(source_dir, directory=True)
    evidence = ordinary(evidence)
    if compiler_output.digest(evidence) != REVIEWED_INPUT_SHA256:
        raise ValueError("Windows CRT source evidence is not the exact independently reviewed profile.")
    profile = json.loads(evidence.read_text(encoding="utf-8"))
    if profile.get("schema") != 1 or profile.get("owner") != "liquid-agent-release/shared-vcrt-normalization-input-evidence":
        raise ValueError("Windows CRT evidence has an unexpected owner or schema.")
    candidates = profile["replacement_candidates"]
    if {Path(row["target_relative_path"]).name for row in candidates} != SHARED_NAMES or len(candidates) != 2:
        raise ValueError("Windows CRT evidence must select exactly two shared VCRT files.")
    dist, root = ordinary(dist, directory=True), ordinary(root, directory=True)
    destination = ordinary(root / "native", directory=True)
    metadata_dir = ordinary(metadata_dir, directory=True)
    if (dist == destination or source_dir.is_relative_to(dist) or source_dir.is_relative_to(root)
            or root.is_relative_to(source_dir) or dist.is_relative_to(root) or root.is_relative_to(dist)):
        raise ValueError("Windows CRT originals and copied resource roots must remain separate.")
    marker_path = ordinary(dist.parent / compiler_output.MARKER)
    marker = compiler_output.read_marker(marker_path)
    if (marker.get("schema_version") != 1 or marker.get("product") != compiler_output.PRODUCT
            or marker.get("root") != str(dist.parent) or marker.get("project") != compiler_output.project_identity()
            or marker.get("binary") != "entry.dist/liquid-agent.exe"
            or compiler_output.digest(dist / "liquid-agent.exe") != marker.get("native_sha256")):
        raise ValueError("Windows CRT replacement requires the unchanged project-owned native output.")
    for name in ("compile-command.json", "compile-source-fingerprint.json", "nuitka-report.xml"):
        if compiler_output.digest(ordinary(metadata_dir / name)) != marker.get("compiler_metadata", {}).get(name):
            raise ValueError(f"Original Nuitka compiler metadata changed: {name}")
    command = json.loads((metadata_dir / "compile-command.json").read_text(encoding="utf-8"))
    report_path = metadata_dir / "nuitka-report.xml"
    report = ET.parse(report_path).getroot()
    if (report.get("completion") != "yes" or report.get("mode") != "standalone"
            or "--msvc=latest" not in command
            or not any(node.get("c_compiler") == "MSVC" for node in report.iter("scons_environment"))):
        raise ValueError("Shared CRT replacement requires completed original native MSVC standalone compilation.")
    compiler = compiler_record(source_dir)
    license_binding = profile["license_binding"]
    receipt = ordinary(Path(license_binding["original_provenance_receipt"]))
    if compiler_output.digest(receipt) != license_binding["original_provenance_receipt_sha256"]:
        raise ValueError("Reviewed Microsoft source/license provenance changed.")
    native_notices_dir = ordinary(native_notices_dir, directory=True)
    notices_map = json.loads(ordinary(native_notices_dir / "native-runtime-notices.json").read_text(encoding="utf-8"))
    for notice in license_binding["original_files"]:
        name = notice["file"]
        if Path(name).name != name or notices_map.get("license_files", {}).get(name, {}).get("sha256") != notice["sha256"]:
            raise ValueError("Reviewed Microsoft originals are not bound in the native-notice input.")
        if compiler_output.digest(ordinary(native_notices_dir / name)) != notice["sha256"]:
            raise ValueError("A reviewed original Microsoft notice changed.")
    recorded_files = {row["path"]: row for row in marker["inventory"]}
    replacements = []
    for candidate in candidates:
        name = Path(candidate["target_relative_path"]).name
        if candidate["target_relative_path"] != "native/" + name:
            raise ValueError("Windows CRT normalization can target only the two top-level shared files.")
        original = ordinary(source_dir / name)
        if original != ordinary(Path(candidate["replacement_original_path"])):
            raise ValueError("Explicit Windows CRT directory differs from the reviewed original source paths.")
        pe_amd64(original)
        version = file_version(original)
        if (compiler_output.digest(original) != candidate["replacement_sha256"]
                or original.stat().st_size != candidate["replacement_bytes"]
                or ".".join(map(str, version)) != candidate["replacement_file_version"]
                or tuple(version[:2]) < tuple(compiler["minimum_crt_version"])):
            raise ValueError("Original Windows CRT SHA256/version does not meet this native compiler.")
        old, copied = ordinary(dist / name), ordinary(destination / name)
        pe_amd64(old)
        old_hash = compiler_output.digest(old)
        old_version = file_version(old)
        recorded = recorded_files.get("entry.dist/" + name, {})
        if (recorded.get("type") != "file" or recorded.get("sha256") != old_hash
                or recorded.get("bytes") != old.stat().st_size or compiler_output.digest(copied) != old_hash):
            raise ValueError("Shared CRT differs from the original owned Nuitka copy.")
        if old_hash not in {candidate["original_sha256"], candidate["replacement_sha256"]} or old_version > version:
            raise ValueError("Unreviewed original shared CRT or an attempted runtime downgrade was preserved.")
        origins = [node for node in report.iter("included_dll") if node.get("dest_path", "").replace("\\", "/").lower() == name and node.get("ignored") == "no"]
        if len(origins) != 1:
            raise ValueError("Original shared CRT has no unique Nuitka included-DLL source.")
        origin_path = origins[0].get("source_path", "").replace("${sys.real_prefix}", sys.base_prefix).replace("${sys.prefix}", sys.prefix)
        if "${" in origin_path:
            raise ValueError("Current Nuitka CRT source contains an unverified path placeholder.")
        origin = ordinary(Path(origin_path))
        if compiler_output.digest(origin) != old_hash:
            raise ValueError("Current Nuitka original CRT source differs from the owned dist bytes.")
        replacements.append({"runtime_path": "native/" + name, "old_dist_path": str(old), "old_sha256": old_hash, "old_file_version": ".".join(map(str, old_version)), "nuitka_source": dict(origins[0].attrib), "resolved_nuitka_source_path": str(origin), "original_replacement_path": str(original), "replacement_sha256": candidate["replacement_sha256"], "replacement_bytes": candidate["replacement_bytes"], "replacement_file_version": candidate["replacement_file_version"], "architecture": "AMD64 PE32+"})
    nonce = str(time.time_ns())
    external_report = metadata_dir / ("windows-crt-replacement-" + nonce + ".json")
    runtime_report = root / "windows-crt-replacement.json"
    explanation = root / "WINDOWS-CRT-RUNTIME.txt"
    if any(path.exists() for path in (external_report, runtime_report, explanation)):
        raise ValueError("Existing CRT provenance files were preserved.")
    # Validate everything before mutation. Stage both verified originals first;
    # failed staging remains in the failed resource root for diagnosis.
    staged = []
    for row in replacements:
        name = Path(row["runtime_path"]).name
        path = destination / ("." + name + ".crt-staging-" + nonce)
        with path.open("xb") as stream, Path(row["original_replacement_path"]).open("rb") as original:
            shutil.copyfileobj(original, stream)
        if compiler_output.digest(path) != row["replacement_sha256"]:
            raise ValueError("Original CRT changed during staging; failed resources were preserved.")
        staged.append((path, destination / name))
    for stage, copied in staged:
        ordinary(copied)
        os.replace(stage, copied)
    for row in replacements:
        if compiler_output.digest(root / row["runtime_path"]) != row["replacement_sha256"]:
            raise ValueError("Copied Windows CRT hash differs after replacement.")
    result = {"schema": 1, "scope": "Two shared CRT copies normalized during normal Windows assembly; original compiler output and privately named wheel runtimes are unchanged.", "accepted_runtime_claimed": False, "target": target, "profile": {"file": str(evidence), "sha256": REVIEWED_INPUT_SHA256}, "compiler": compiler, "original_nuitka_report": {"file": str(report_path), "sha256": compiler_output.digest(report_path)}, "original_compiler_marker_sha256": compiler_output.digest(marker_path), "replacements": replacements, "license_binding": {"receipt_sha256": license_binding["original_provenance_receipt_sha256"], "packaged_originals": [{"file": "third-party-licenses/CPython-native/" + row["file"], "sha256": row["sha256"]} for row in license_binding["original_files"]]}, "external_build_report": str(external_report)}
    text = json.dumps(result, indent=2) + "\n"
    with external_report.open("x", encoding="utf-8") as stream:
        stream.write(text)
    with runtime_report.open("x", encoding="utf-8") as stream:
        stream.write(text)
    with explanation.open("x", encoding="utf-8") as stream:
        stream.write("Microsoft Visual C++ shared runtime\n\nThe two shared vcruntime140 DLLs use the exact reviewed official MSVC14.44 originals to meet the native compiler runtime floor. Their original source, versions and SHA256 are recorded in windows-crt-replacement.json. Original Microsoft runtime terms and the release REDIST list are preserved under third-party-licenses/CPython-native/. Complete native and installed acceptance is recorded separately.\n")
    return result
