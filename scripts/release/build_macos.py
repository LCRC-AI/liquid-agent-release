#!/usr/bin/env python3
"""Build and assemble the native early-access macOS application.

Run this script with the dedicated release virtual environment. It intentionally
does not install dependencies, build the frontend, publish, or touch user data.
Those are separate, reviewable steps; --compile-only and --assemble-only make
large native builds resumable without recompilation.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from release_paths import build_tool_root, build_work_root
from compiler_output import record_compiler_output


REPO = Path(__file__).resolve().parents[2]
APP_NAME = "LIQUID-Agent.app"
BUNDLE_ID = "ai.lcrc.liquid-agent"
EXTRAS = "web,docs,ml,assay-tables,tools,skills,local"
# Explicit dynamic metadata queries in resources/install lifecycle, table
# provenance and prediction_study, plus keyring entry-point discovery. Other
# static third-party metadata queries are detected by Nuitka automatically.
RUNTIME_METADATA = (
    "liquidbiopsy-agent", "numpy", "pandas", "scipy", "statsmodels",
    "matplotlib", "pydeseq2", "scikit-learn", "joblib", "keyring",
)
# The optional research-model weights and training stack are separately installed.
# Test/notebook/compiler packages are not required in the delivered application.
NOFOLLOW = (
    "torch", "torchvision", "transformers", "tokenizers", "enformer_pytorch",
    "tensorflow", "jax", "jaxlib", "cupy", "numba", "llvmlite", "pytest",
    "IPython", "jupyter", "notebook", "tkinter", "setuptools", "distutils",
    "nuitka", "pip", "uv", "coverage", "sphinx", "Cython", "unittest",
    # These scientific-library test suites are not runtime code. A blanket
    # *.tests rule is unsafe: jinja2.tests supplies production template tests.
    "numpy.tests", "numpy.*.tests", "pandas.tests", "scipy.tests", "scipy.*.tests",
    "matplotlib.tests", "statsmodels.tests", "statsmodels.*.tests",
    "sklearn.tests", "sklearn.*.tests", "pyarrow.tests", "numcodecs.tests",
)
FORBIDDEN_SUFFIXES = {".py", ".pyc", ".pyo", ".ts", ".tsx", ".map"}
FORBIDDEN_COMPONENTS = {
    ".git", "node_modules", "__pycache__", ".liquid-agent-memory", "user",
    ".env", ".DS_Store",
}
IGNORED_RESOURCE_NAMES = {".DS_Store", "__pycache__", ".git", "user"}


def run(command: list[str], *, timeout: int | None = None) -> subprocess.CompletedProcess:
    print("+ " + " ".join(command), flush=True)
    return subprocess.run(command, check=True, cwd=REPO, timeout=timeout)


def output(command: list[str]) -> str:
    return subprocess.check_output(command, cwd=REPO, text=True).strip()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def source_fingerprint() -> dict:
    """Fingerprint tracked and nonignored source without copying its contents."""
    names = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"], cwd=REPO,
    ).split(b"\0")
    files = {}
    for encoded in sorted(set(names)):
        if not encoded:
            continue
        relative = os.fsdecode(encoded)
        parts = Path(relative).parts
        if any(part in {".release-build", "release-artifacts", ".DS_Store", "__pycache__", "node_modules"} for part in parts):
            continue
        path = REPO / relative
        if path.is_symlink():
            # A source symlink is a source entry, not authority to read private
            # target data outside the checkout.
            files[relative] = {"type": "symlink", "sha256": hashlib.sha256(os.readlink(path).encode()).hexdigest()}
        elif path.is_file():
            files[relative] = {"type": "file", "sha256": sha256(path)}
    serialized = json.dumps(files, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    status = output(["git", "status", "--porcelain", "--untracked-files=all"]).splitlines()
    source_status = [row for row in status if not any(token in row[3:] for token in (".release-build/", "release-artifacts/", "node_modules/", "__pycache__/"))]
    compiled_files = {name: item for name, item in files.items() if name.startswith("src/") or name in {
        "scripts/release/entry.py", "scripts/release/pandas_runtime_compat.py", "pyproject.toml",
    }}
    return {
        "base_commit": output(["git", "rev-parse", "HEAD"]),
        "dirty_source": bool(source_status), "source_status": source_status,
        "source_tree_sha256": hashlib.sha256(serialized).hexdigest(), "files": files,
        "compilation_inputs_sha256": hashlib.sha256(json.dumps(compiled_files, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
    }


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def release_version() -> str:
    import tomllib
    with (REPO / "pyproject.toml").open("rb") as stream:
        return str(tomllib.load(stream)["project"]["version"])


def dependency_records() -> list[dict]:
    records = {}
    for dist in importlib.metadata.distributions():
        name = dist.metadata.get("Name", "")
        if not name:
            continue
        canonical = re.sub(r"[-_.]+", "-", name).lower()
        if canonical in records:
            if records[canonical]["version"] != dist.version:
                raise RuntimeError(f"Conflicting installed versions of {name}; use a clean release environment.")
            continue
        records[canonical] = {
            "name": name,
            "version": dist.version,
            "license_expression": dist.metadata.get("License-Expression", ""),
            "license_summary": dist.metadata.get("License", "")[:4000],
            "homepage": dist.metadata.get("Home-page", ""),
            "license_files": [],
        }
    return sorted(records.values(), key=lambda row: row["name"].lower())


def collect_native_notices(destination: Path, notice_source: Path | None) -> dict:
    """Record Python's native provenance separately from pip's inventory.

    Matching PBS or official Windows NuGet notices are optional input, not
    authority to copy sources or binaries. These original notice inputs cannot
    replace native linkage/license review for each actual release target.
    """
    report = {
        "schema": 1, "python_version": platform.python_version(),
        "build_platform": platform.system(), "architecture": platform.machine(),
        "builtin_modules": sorted(sys.builtin_module_names),
        "pip_metadata_is_not_complete_native_license_inventory": True,
        "per_target_native_linkage_audit_required": True,
        "upstream_native_notices_preserved": False, "files": [],
    }
    if notice_source and notice_source.is_dir():
        manifest_path = notice_source / "native-runtime-notices.json"
        if not manifest_path.is_file() or manifest_path.is_symlink():
            raise RuntimeError("Native notice input requires verified native-runtime-notices.json.")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        expected_target = {
            ("Darwin", "arm64"): "aarch64-apple-darwin",
            ("Linux", "x86_64"): "x86_64-unknown-linux-gnu",
            ("Linux", "aarch64"): "aarch64-unknown-linux-gnu",
            ("Windows", "AMD64"): "x86_64-pc-windows-msvc",
            ("Windows", "ARM64"): "aarch64-pc-windows-msvc",
        }.get((platform.system(), platform.machine()))
        target = manifest.get("target_triple", "")
        if manifest.get("python_version") != platform.python_version() or (expected_target and target not in {expected_target, expected_target.replace("-gnu", "-musl")}):
            raise RuntimeError("Native notices do not match the release interpreter and target.")
        distribution_kind = manifest.get("distribution_kind", "python-build-standalone")
        license_files = manifest.get("license_files", {})
        if distribution_kind == "python-build-standalone":
            metadata_file = "PBS-PYTHON.json"
        elif distribution_kind == "cpython-windows-nuget":
            if platform.system() != "Windows" or not expected_target:
                raise RuntimeError("CPython NuGet notices require a supported Windows release interpreter.")
            metadata_file = "CPython-NUGET.nuspec"
            if not isinstance(license_files, dict):
                raise RuntimeError("CPython NuGet notices require a hashed original license file map.")
            for required in (metadata_file, "CPython-LICENSE.txt"):
                entry = license_files.get(required)
                if not isinstance(entry, dict) or not re.fullmatch(r"[0-9a-fA-F]{64}", str(entry.get("sha256", ""))):
                    raise RuntimeError(f"CPython NuGet notices require a SHA256-bound original: {required}")
            for field in ("base_interpreter_sha256", "nupkg_sha256"):
                if not re.fullmatch(r"[0-9a-fA-F]{64}", str(manifest.get(field, ""))):
                    raise RuntimeError(f"CPython NuGet notices require a valid {field}.")
            if not isinstance(manifest.get("source_url"), str) or not manifest["source_url"].strip():
                raise RuntimeError("CPython NuGet notices require their original package source URL.")
            base_interpreter = Path(sys._base_executable)
            if not base_interpreter.is_file() or sha256(base_interpreter) != manifest["base_interpreter_sha256"].lower():
                raise RuntimeError("CPython NuGet notices do not match the actual base interpreter SHA256.")
        else:
            raise RuntimeError(f"Unknown native Python distribution kind: {distribution_kind}")
        selected = {metadata_file, "native-runtime-notices.json", *license_files}
        originals = []
        for relative in sorted(selected):
            path = Path(relative)
            if path.is_absolute() or ".." in path.parts or path.suffix.lower() in FORBIDDEN_SUFFIXES:
                raise RuntimeError(f"Unsafe native notice filename: {relative}")
            original = notice_source / path
            if not original.is_file() or original.is_symlink() or original.stat().st_size > 4 * 1024 * 1024:
                raise RuntimeError(f"Native notice is not a small regular file: {relative}")
            expected_hash = license_files.get(relative, {}).get("sha256")
            if expected_hash and sha256(original) != expected_hash:
                raise RuntimeError(f"Native upstream notice changed: {relative}")
            original.read_text(encoding="utf-8")
            originals.append((path, original))
        if distribution_kind == "cpython-windows-nuget":
            import xml.etree.ElementTree as ET
            try:
                metadata = ET.parse(notice_source / metadata_file).getroot()
            except ET.ParseError as exc:
                raise RuntimeError("CPython NuGet original nuspec is not valid XML.") from exc
            metadata_node = metadata.find("{*}metadata")
            if metadata.tag.rsplit("}", 1)[-1] != "package" or metadata_node is None:
                raise RuntimeError("CPython NuGet original nuspec has no package metadata.")
            package_id = metadata_node.findtext("{*}id", default="").strip()
            package_version = metadata_node.findtext("{*}version", default="").strip()
            if package_id != "python" or package_version != platform.python_version():
                raise RuntimeError("CPython NuGet nuspec identity/version does not match the release interpreter.")
            report["upstream_nupkg_sha256"] = manifest["nupkg_sha256"].lower()
            report["base_interpreter_sha256"] = manifest["base_interpreter_sha256"].lower()
            report["upstream_metadata_sha256"] = sha256(notice_source / metadata_file)
            report["upstream_package_id"] = package_id
            report["upstream_package_version"] = package_version
        for path, original in originals:
            copied = destination / "third-party-licenses" / "CPython-native" / path
            copied.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(original, copied)
            report["files"].append({"file": copied.relative_to(destination).as_posix(), "sha256": sha256(copied)})
        report["upstream_native_notices_preserved"] = True
        report["distribution_kind"] = distribution_kind
        report["upstream_archive_sha256"] = manifest.get("nupkg_sha256") if distribution_kind == "cpython-windows-nuget" else manifest.get("archive_sha256")
        report["upstream_source_url"] = manifest.get("source_url")
        report["upstream_target_triple"] = target
        report["missing_upstream_license_references"] = manifest.get("missing_upstream_license_references", [])
    try:
        import readline
        report["readline_backend_description"] = readline.__doc__
    except ImportError:
        report["readline_backend_description"] = "Not available in build interpreter; inspect built-in/static native linkage separately."
    if sys.platform == "darwin":
        native = destination / "native"
        candidates = sorted(native.glob("libpython*.dylib"))
        report["libpython_dynamic_dependencies"] = {}
        for library in candidates:
            # LC_ID_DYLIB is the library's identity, not a dependency. Keep the
            # two distinct instead of interpreting otool -L's first row as one.
            report["libpython_dynamic_dependencies"][library.name] = macho_commands(library)["dependencies"]
    write_json(destination / "native-runtime-inventory.json", report)
    return report


def collect_frontend_notices(destination: Path) -> dict:
    """Preserve installed production npm graph notices, not npm source files."""
    frontend = REPO / "frontend"
    lock_path = frontend / "package-lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    packages = lock.get("packages")
    if lock.get("lockfileVersion", 0) < 2 or not isinstance(packages, dict):
        raise RuntimeError("Frontend license inventory requires a package-lock v2/v3 production graph.")
    selected = {name: (item, "production dependency graph") for name, item in packages.items() if name and not item.get("dev") and not item.get("devOptional")}
    bundles = sorted((destination / "frontend" / "dist" / "assets").glob("*.js"))
    # Vite is installed as a dev dependency, but this generated polyfill is
    # shipped runtime code. Other build-only npm tools remain excluded.
    includes_vite_runtime = any(all(token in bundle.read_text(encoding="utf-8") for token in ("modulepreload", "MutationObserver", "relList")) for bundle in bundles)
    if includes_vite_runtime:
        vite = packages.get("node_modules/vite")
        if not vite:
            raise RuntimeError("A Vite runtime polyfill was detected without locked upstream metadata.")
        selected["node_modules/vite"] = (vite, "modulepreload runtime polyfill detected in production bundle")
    records = []
    for location, (locked, reason) in sorted(selected.items()):
        relative = Path(location)
        if relative.is_absolute() or ".." in relative.parts or relative.parts[0] != "node_modules":
            raise RuntimeError(f"Unsafe frontend dependency path: {location}")
        package = frontend / relative
        resolved = package.resolve()
        if not resolved.is_relative_to((frontend / "node_modules").resolve()) or package.is_symlink():
            raise RuntimeError(f"Frontend dependency is outside the verified installation: {location}")
        metadata_path = package / "package.json"
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if metadata.get("version") != locked.get("version"):
            raise RuntimeError(f"Frontend installed/locked version mismatch: {location}; run npm ci.")
        name = metadata.get("name", "")
        if not name:
            raise RuntimeError(f"Frontend dependency has no package identity: {location}")
        record = {"name": name, "version": locked["version"], "selection_reason": reason, "license_metadata": metadata.get("license", locked.get("license", "")), "lock_integrity": locked.get("integrity", ""), "lock_resolved_url": locked.get("resolved", ""), "notice_files": []}
        safe_name = re.sub(r"[^A-Za-z0-9_.@+-]+", "-", name) + "@" + locked["version"]
        for original in sorted(package.rglob("*")):
            path = original.relative_to(package)
            if "node_modules" in path.parts or not re.match(r"^(license|licence|copying|notice)([._-].*)?$", original.name, re.I):
                continue
            if not original.is_file() or original.is_symlink() or original.suffix.lower() in FORBIDDEN_SUFFIXES or original.stat().st_size > 4 * 1024 * 1024:
                raise RuntimeError(f"Frontend license is not a small regular text resource: {name}/{path}")
            original.read_text(encoding="utf-8")
            copied = destination / "third-party-licenses" / "frontend" / safe_name / path
            copied.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(original, copied)
            record["notice_files"].append({"file": copied.relative_to(destination).as_posix(), "sha256": sha256(copied), "bytes": copied.stat().st_size})
        if not record["notice_files"]:
            raise RuntimeError(f"Frontend production package has no original LICENSE/NOTICE: {name}; review before release.")
        records.append(record)
    inventory = {
        "schema": 1, "package_lock_sha256": sha256(lock_path),
        "selection": "installed production npm lock graph plus detected shipped dev-tool runtime",
        "legal_clearance_claimed": False, "packages": records,
        "compiled_js_sha256": {bundle.relative_to(destination).as_posix(): sha256(bundle) for bundle in bundles},
        "excluded_dev_only_packages": sorted(name for name, item in packages.items() if name and (item.get("dev") or item.get("devOptional")) and name not in selected),
    }
    write_json(destination / "frontend-runtime-inventory.json", inventory)
    return inventory


def verify_tool_notices(destination: Path) -> None:
    tools = destination / "tools"
    vendor = tools / "codex-vendor"
    if not vendor.is_dir():
        return
    ledger_path = tools / "TOOLS-runtime-notices.json"
    if not ledger_path.is_file():
        raise RuntimeError("Bundled Codex auxiliary tools require exact original tool notices and TOOLS-runtime-notices.json.")
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    metadata = json.loads((vendor / "codex-package.json").read_text(encoding="utf-8"))
    if ledger.get("schema") != 1 or ledger.get("target") != metadata.get("target") or ledger.get("codex_version") != metadata.get("version"):
        raise RuntimeError("Tool notices do not match this public Codex platform/version.")
    components = {row["name"]: row for row in ledger.get("components", [])}
    expected = {"ripgrep"}
    if (vendor / "codex-resources/zsh/bin/zsh").is_file():
        expected.add("zsh")
    if not expected.issubset(components):
        raise RuntimeError("Codex auxiliary executable notices are incomplete.")
    for row in components.values():
        relative = Path(row["binary"])
        if relative.is_absolute() or ".." in relative.parts:
            raise RuntimeError("Unsafe tool notice binary path.")
        binary = vendor / relative
        if not binary.is_file() or sha256(binary) != row.get("upstream_binary_sha256"):
            raise RuntimeError(f"Tool binary differs from reviewed notice inventory: {row['name']}")
        for notice in row.get("notices", []):
            relative_notice = Path(notice["file"])
            if relative_notice.is_absolute() or len(relative_notice.parts) != 1:
                raise RuntimeError("Tool notice must be a selected ordinary sidecar file.")
            path = tools / relative_notice
            if not path.is_file() or path.is_symlink() or sha256(path) != notice.get("sha256"):
                raise RuntimeError(f"Original upstream tool notice is missing or changed: {notice['file']}")


def original_distribution_notice(item: object) -> bool:
    """Select original metadata license texts even when their names vary."""
    path = Path(str(item))
    if re.match(r"^(license|copying|notice|authors)([._-].*)?$", path.name, re.I):
        return True
    # Wheel metadata can retain upstream names such as dragon4_LICENSE.txt or
    # COPYRIGHT. All files in the dedicated metadata licenses tree are notices.
    return any(part.lower().endswith(".dist-info") and index + 1 < len(path.parts)
               and path.parts[index + 1].lower() == "licenses"
               for index, part in enumerate(path.parts))


def collect_cpython_license(license_root: Path) -> Path:
    """Keep the original interpreter license, including Windows/NuGet layouts."""
    import sysconfig

    # Unix distributions commonly retain the license in the standard library;
    # official Windows runtimes keep it at the interpreter installation root.
    directories = (Path(sysconfig.get_path("stdlib")), Path(sys.base_prefix), Path(sys.prefix))
    for directory in dict.fromkeys(directories):
        for name in ("LICENSE.txt", "LICENSE", "LICENSE.rst"):
            candidate = directory / name
            if candidate.is_file():
                target = license_root / "CPython-LICENSE.txt"
                shutil.copy2(candidate, target)
                return target
    raise RuntimeError("The original CPython runtime license is missing; review the interpreter before release.")


def collect_method_notices(license_root: Path) -> None:
    """Copy the same scientific method notices included in the release wheel."""
    import tomllib

    with (REPO / "pyproject.toml").open("rb") as stream:
        patterns = tomllib.load(stream)["project"]["license-files"]
    for pattern in patterns:
        sources = sorted(REPO.glob(pattern))
        if not sources:
            raise RuntimeError(f"Missing scientific method notices for {pattern}")
        for source in sources:
            target = license_root / "methods" / source.parent.name / source.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)


def collect_notices(destination: Path, records: list[dict], native_notices_dir: Path | None = None) -> None:
    """Retain upstream notices and their exact license files, without source."""
    license_root = destination / "third-party-licenses"
    license_root.mkdir(parents=True, exist_ok=True)
    verify_tool_notices(destination)
    collect_method_notices(license_root)
    by_name = {row["name"].lower(): row for row in records}
    for dist in importlib.metadata.distributions():
        name = dist.metadata.get("Name", "")
        record = by_name.get(name.lower())
        if record is None:
            continue
        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "-", name)
        for item in dist.files or ():
            # Metadata license files and well-known root LICENSE/COPYING names.
            # Avoid collecting third-party examples or sources by extension.
            if not original_distribution_notice(item):
                continue
            original = Path(dist.locate_file(item))
            if not original.is_file() or original.suffix.lower() in FORBIDDEN_SUFFIXES:
                continue
            relative = Path(safe_name) / re.sub(r"[^A-Za-z0-9_.-]+", "-", str(item))
            target = license_root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(original, target)
            record["license_files"].append(str(Path("third-party-licenses") / relative))
    bundled = REPO / "skills" / "_sources" / "K-Dense-MIT.txt"
    if bundled.is_file():
        shutil.copy2(bundled, license_root / "K-Dense-MIT.txt")
    font_license = destination / "frontend/dist/IBM-Plex-Sans-OFL.txt"
    if font_license.is_file():
        shutil.copy2(font_license, license_root / "IBM-Plex-Sans-OFL.txt")
    for notice in (destination / "tools").glob("*") if (destination / "tools").is_dir() else ():
        if notice.is_file() and re.search(r"license|notice", notice.name, re.I):
            shutil.copy2(notice, license_root / notice.name)
    collect_cpython_license(license_root)
    native_inventory = collect_native_notices(destination, native_notices_dir)
    frontend_inventory = collect_frontend_notices(destination)
    paragraphs = [
        "LIQUID-Agent early-access third-party notices",
        "",
        "The application includes third-party components. Their licenses remain "
        "in effect; LIQUID-Agent's distribution terms do not replace those licenses.",
        "This inventory records the complete build environment. Some optional "
        "build tools are not present in the application itself. Nuitka's report "
        "identifies the compiled and copied modules.",
        "pip/distribution metadata is not a complete license inventory for "
        "CPython/PBS, native wheels, or statically linked libraries. See "
        "native-runtime-inventory.json and preserved upstream native notices. "
        "Each actual native target still requires linkage and license review.",
        "Nuitka is a build-time compiler and is not shipped as an installed "
        "compiler in this app. Its generated runtime support is covered by "
        "the Runtime Library Exception to its compiler license; the exact "
        "LICENSE-RUNTIME.txt is retained with the Nuitka license files. "
        "That exception permits distribution of closed-source target code.",
        "",
    ]
    paragraphs.extend([
        "Bundled runtime resources:",
        "- OpenAI Codex native runtime: tools/CODEX-LICENSE.txt and tools/CODEX-NOTICE.txt, when included.",
        "- Codex auxiliary ripgrep/PCRE2 and core zsh: original tool license "
        "texts and version/source evidence in tools/TOOLS-runtime-notices.json.",
        "- IBM Plex Sans: frontend/dist/IBM-Plex-Sans-OFL.txt.",
        "- Frontend JavaScript npm runtime dependencies: frontend-runtime-inventory.json "
        "and original license texts in third-party-licenses/frontend/.",
        "- Research methods: license and provenance files in third-party-licenses/methods/.",
        "- K-Dense derived skills: skills/_sources/K-Dense-MIT.txt.",
        "- CPython runtime: third-party-licenses/CPython-LICENSE.txt.",
        "- CPython/PBS native provenance: native-runtime-inventory.json; " + ("matching full-distribution notices in third-party-licenses/CPython-native/." if native_inventory["upstream_native_notices_preserved"] else "additional upstream native notices were not supplied to this build."),
        "",
    ])
    paragraphs.append("Production frontend npm components (metadata is not a legal-clearance claim):")
    for row in frontend_inventory["packages"]:
        paragraphs.extend([f"- {row['name']} {row['version']}: {row['license_metadata']} ({row['selection_reason']})"])
        paragraphs.extend("  File: " + item["file"] for item in row["notice_files"])
    paragraphs.append("")
    for row in records:
        paragraphs.append(f"{row['name']} {row['version']}")
        license_name = row["license_expression"] or row["license_summary"] or "See upstream metadata and license files."
        paragraphs.append("License: " + license_name)
        if row["homepage"]:
            paragraphs.append("Upstream: " + row["homepage"])
        paragraphs.extend("File: " + item for item in row["license_files"])
        paragraphs.append("")
    (destination / "THIRD-PARTY-NOTICES.txt").write_text("\n".join(paragraphs), encoding="utf-8")
    write_json(destination / "build-dependencies.json", records)


def compile_application(args: argparse.Namespace, metadata_dir: Path) -> Path:
    native_dir = args.work_dir / "nuitka"
    native_dir.mkdir(parents=True, exist_ok=True)
    snapshot = source_fingerprint()
    snapshot["capture_phase"] = "before_compilation"
    snapshot["captured_at"] = datetime.now(timezone.utc).isoformat()
    write_json(metadata_dir / "compile-source-fingerprint.json", snapshot)
    binary_name = getattr(args, "binary_name", "liquid-agent")
    compiler_arguments = ["--msvc=latest"] if os.name == "nt" else (["--clang"] if sys.platform == "darwin" else [])
    command = [
        sys.executable, "-m", "nuitka", "--standalone", *compiler_arguments,
        "--assume-yes-for-downloads", f"--jobs={args.jobs}",
        f"--output-dir={native_dir}", f"--output-filename={binary_name}",
        f"--report={metadata_dir / 'nuitka-report.xml'}",
        "--include-package=liquidbiopsy_agent",
        # These packages export production classes through __getattr__/string
        # module maps. Merely including their top-level modules leaves hidden
        # embeddings/messages/runnables and graph stores absent in standalone.
        "--include-package=langchain_core",
        "--include-package=langgraph",
        "--include-package=pydantic",
        # Compiled codec/scientific modules may import decorators indirectly.
        "--include-package=deprecated",
        "--include-package=wrapt",
        "--include-package=pydeseq2",
        "--include-package=anndata",
        "--include-package=formulaic",
        "--include-package=numcodecs",
        "--include-package=keyring.backends",
        "--include-package-data=pydeseq2",
        "--enable-plugin=dill-compat",
        "--noinclude-default-mode=nofollow",
        # pyarrow.compute imports vendored docscrape, which uses pydoc at
        # runtime. Suppressing pydoc breaks pandas/table functionality.
        "--noinclude-pydoc-mode=allow",
        "--include-module=pydoc",
        "--include-module=jinja2.tests",
        "--nofollow-import-to=" + ",".join(NOFOLLOW),
    ]
    if os.name == "nt":
        # statsmodels imports pandas.testing's real assertion functions at
        # module initialization. Preserve that API while retaining the normal
        # anti-bloat policy and exclusions for pytest and package test suites.
        command.append("--user-plugin=" + str(REPO / "scripts/release/pandas_runtime_compat.py"))
    # The installation doctor intentionally loads these names dynamically.
    command.extend("--include-module=" + name for name in (
        "numpy", "pandas", "pyarrow", "fastapi", "uvicorn", "langgraph", "cryptography", "jinja2",
        "langgraph.store.memory", "langchain_core.embeddings.embeddings",
    ))
    # Never include every build-environment distribution's metadata: absent
    # docs/test/optional modules make Nuitka reject unrelated metadata, and
    # adding those modules would unnecessarily enlarge the shipped runtime.
    for name in RUNTIME_METADATA:
        command.append("--include-distribution-metadata=" + name)
    command.append(str(REPO / "scripts" / "release" / "entry.py"))
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO / "src")
    env["MPLBACKEND"] = "Agg"
    ccache = getattr(args, "tool_root", build_tool_root(REPO)) / "tools" / "ccache-4.14.1-darwin" / "ccache"
    if sys.platform == "darwin" and ccache.is_file():
        env["NUITKA_CCACHE_BINARY"] = str(ccache)
        env["CCACHE_DIR"] = str(args.work_dir / "ccache-cache")
        # Compilation contains application source. Never inherit a configured
        # remote compiler cache when using this task's build-only local cache.
        env["CCACHE_REMOTE_STORAGE"] = ""
        env.pop("CCACHE_REMOTE_ONLY", None)
        env["CCACHE_NOREMOTE_ONLY"] = "true"
    write_json(metadata_dir / "compiler-environment.json", {
        "ccache_enabled": "NUITKA_CCACHE_BINARY" in env,
        "ccache_binary": env.get("NUITKA_CCACHE_BINARY"),
        "ccache_directory": env.get("CCACHE_DIR"),
        "task_cache_remote_storage_disabled": ccache.is_file() and sys.platform == "darwin",
    })
    write_json(metadata_dir / "compile-command.json", command)
    print("+ " + " ".join(command), flush=True)
    subprocess.run(command, cwd=REPO, env=env, check=True)
    dist = native_dir / "entry.dist"
    if not dist.is_dir():
        raise RuntimeError(f"Expected Nuitka standalone directory is missing: {dist}")
    binary = dist / binary_name
    if not binary.is_file():
        raise RuntimeError(f"Expected compiled application is missing: {binary}")
    record_compiler_output(args.work_dir, dist, metadata_dir)
    return dist


def source_resource_hashes() -> dict[str, str]:
    values = {}
    for relative in ("frontend/dist", "skills", "templates", "configs", "ref", "docs"):
        source = REPO / relative
        if not source.exists():
            continue
        for path in sorted(source.rglob("*")):
            if not path.is_file() or any(item in IGNORED_RESOURCE_NAMES for item in path.relative_to(source).parts):
                continue
            if path.suffix.lower() in FORBIDDEN_SUFFIXES:
                continue
            values[path.relative_to(REPO).as_posix()] = sha256(path)
    return values


def protected_portal_hashes(portal: Path) -> dict[str, str]:
    """Read destination policy implementations without building/writing them."""
    protected = (
        "docs/release-terms.md", "docs/getting-started/installation.md",
        "frontend/src/LiquidPortal.tsx", "mkdocs.yml",
    )
    values = {}
    for relative in protected:
        path = portal / relative
        if not path.is_file():
            raise RuntimeError(f"Protected portal implementation is missing: {path}")
        values[relative] = sha256(path)
    return values


def copy_resources(root: Path) -> None:
    frontend = REPO / "frontend" / "dist"
    if not (frontend / "index.html").is_file():
        raise RuntimeError("Build frontend/dist before assembling the application.")
    for relative in ("frontend/dist", "skills", "templates", "configs", "ref", "docs"):
        source = REPO / relative
        if not source.is_dir():
            continue
        def ignore(directory: str, names: list[str]) -> set[str]:
            return {
                name for name in names
                if name in IGNORED_RESOURCE_NAMES or Path(name).suffix.lower() in FORBIDDEN_SUFFIXES
            }
        shutil.copytree(source, root / relative, ignore=ignore, symlinks=False)


def write_launcher(app: Path) -> None:
    launcher = app / "Contents" / "MacOS" / "liquid-agent"
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.write_text('''#!/bin/sh
set -eu
APP_CONTENTS=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
RESOURCE_ROOT="$APP_CONTENTS/Resources/liquid-agent"
export LIQUID_AGENT_RESOURCE_ROOT="$RESOURCE_ROOT"
export LIQUID_AGENT_PACKAGED_ROOT="$RESOURCE_ROOT"
export LIQUID_AGENT_PACKAGED=1
export LIQUID_AGENT_GUI_LAUNCH=1
export MPLBACKEND=Agg
exec "$RESOURCE_ROOT/native/liquid-agent" "$@"
''', encoding="utf-8")
    launcher.chmod(0o755)


def create_app_icon(app: Path, work_dir: Path) -> None:
    """Use the existing project logo; do not invent a replacement brand asset."""
    logo = REPO / "frontend/public/liquid-agent-drop-logo-v3.png"
    if not logo.is_file():
        raise RuntimeError(f"Existing project logo is missing: {logo}")
    stage = work_dir / ("app-icon-" + str(int(time.time())))
    iconset = stage / "LIQUID-Agent.iconset"
    iconset.mkdir(parents=True)
    try:
        for dimension, scale in (
            (16, 1), (16, 2), (32, 1), (32, 2), (128, 1),
            (128, 2), (256, 1), (256, 2), (512, 1), (512, 2),
        ):
            pixels = dimension * scale
            suffix = "@2x" if scale == 2 else ""
            destination = iconset / f"icon_{dimension}x{dimension}{suffix}.png"
            run(["sips", "-z", str(pixels), str(pixels), str(logo), "--out", str(destination)])
        run(["iconutil", "-c", "icns", "-o", str(app / "Contents/Resources/LIQUID-Agent.icns"), str(iconset)])
    finally:
        shutil.rmtree(stage)


def macho_files(root: Path) -> list[Path]:
    native_files = []
    for path in root.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        with path.open("rb") as stream:
            magic = stream.read(4)
        if magic in {
            b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xcf",
            b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca",
            b"\xca\xfe\xba\xbf", b"\xbf\xba\xfe\xca",
        }:
            native_files.append(path)
    return native_files


def macho_commands(path: Path) -> dict:
    """Read identities, true dependencies, RPATHs and OS minimum separately."""
    text = subprocess.check_output(["otool", "-l", str(path)], text=True)
    result = {"dylib_ids": [], "dependencies": [], "rpaths": [], "minimum_macos": []}
    for block in re.split(r"(?m)^Load command \d+\s*$", text)[1:]:
        command = re.search(r"(?m)^\s*cmd\s+(LC_\S+)", block)
        if not command:
            continue
        kind = command.group(1)
        if kind.endswith("_DYLIB"):
            name = re.search(r"(?m)^\s*name\s+(.+?)\s+\(offset \d+\)", block)
            if name:
                if kind == "LC_ID_DYLIB":
                    result["dylib_ids"].append(name.group(1))
                else:
                    result["dependencies"].append({"command": kind, "path": name.group(1)})
        elif kind == "LC_RPATH":
            name = re.search(r"(?m)^\s*path\s+(.+?)\s+\(offset \d+\)", block)
            if name:
                result["rpaths"].append(name.group(1))
        elif kind == "LC_BUILD_VERSION":
            target = re.search(r"(?m)^\s*platform\s+(\S+)", block)
            minimum = re.search(r"(?m)^\s*minos\s+([0-9.]+)", block)
            if minimum and target and target.group(1) in {"1", "MACOS", "macos"}:
                result["minimum_macos"].append(minimum.group(1))
        elif kind == "LC_VERSION_MIN_MACOSX":
            minimum = re.search(r"(?m)^\s*version\s+([0-9.]+)", block)
            if minimum:
                result["minimum_macos"].append(minimum.group(1))
    return result


def audit_macos_linkage(app: Path, report_directory: Path, *, normalize_ids: bool = True) -> dict:
    """Refuse external absolute runtime linkage before signing/exporting."""
    system_prefixes = ("/usr/lib/", "/System/Library/")
    report = {"schema": 1, "files": {}, "normalized_dylib_ids": [], "removed_unused_build_rpaths": [], "issues": [], "minimum_macos_from_binary_headers": None}
    minima = []
    images = sorted(macho_files(app))
    before_commands = {path: macho_commands(path) for path in images}
    # Dyld may inherit an RPATH along a dependency chain. Require the entire
    # packaged native load graph to have no @rpath load before pruning these
    # build-directory entries, not merely the individual image's direct loads.
    graph_has_rpath_load = any(item["path"].startswith("@rpath/") for commands in before_commands.values() for item in commands["dependencies"])
    report["packaged_load_graph_has_rpath_load_commands"] = graph_has_rpath_load
    for path in images:
        relative = path.relative_to(app).as_posix()
        before = before_commands[path]
        for identity in dict.fromkeys(before["dylib_ids"]):
            if identity.startswith("/") and not identity.startswith(system_prefixes) and normalize_ids:
                replacement = "@rpath/" + path.name
                run(["install_name_tool", "-id", replacement, str(path)])
                report["normalized_dylib_ids"].append({"file": relative, "original": identity, "replacement": replacement})
        # No @rpath load anywhere in this graph can use a build-directory
        # entry. Needed/unproven entries are left intact and fail the audit.
        for name in dict.fromkeys(before["rpaths"]):
            if normalize_ids and not graph_has_rpath_load and name.startswith("/") and not name.startswith(system_prefixes):
                run(["install_name_tool", "-delete_rpath", name, str(path)])
                report["removed_unused_build_rpaths"].append({"file": relative, "original": name, "reason": "entire packaged load graph has no @rpath load dependency"})
        changed = any(item["file"] == relative for item in report["normalized_dylib_ids"]) or any(item["file"] == relative for item in report["removed_unused_build_rpaths"])
        current = macho_commands(path) if changed else before
        for dependency in current["dependencies"]:
            name = dependency["path"]
            if name.startswith("/") and not name.startswith(system_prefixes):
                report["issues"].append({"file": relative, "kind": "non-system absolute dependency", "path": name})
        for name in current["rpaths"]:
            if name.startswith("/") and not name.startswith(system_prefixes):
                report["issues"].append({"file": relative, "kind": "non-system absolute RPATH", "path": name})
        current["sha256_before_signing"] = sha256(path)
        report["files"][relative] = current
        minima.extend(current["minimum_macos"])
    if minima:
        report["minimum_macos_from_binary_headers"] = max(minima, key=lambda value: tuple(int(component) for component in value.split(".")) + (0,) * (4 - len(value.split("."))))
    report["native_image_count"] = len(report["files"])
    report["status"] = "failed" if report["issues"] else "passed"
    report_directory.mkdir(parents=True, exist_ok=True)
    write_json(report_directory / "macos-linkage-audit.json", report)
    if report["issues"]:
        raise RuntimeError("Packaged Mach-O external dependency/RPATH audit failed; inspect macos-linkage-audit.json.")
    return report


def code_sign(app: Path, identity: str) -> None:
    # Sign native children before their containing application. Do not use
    # --deep to paper over missing inner signatures.
    native_files = macho_files(app)
    for path in sorted(native_files, key=lambda item: len(item.parts), reverse=True):
        run(["codesign", "--force", "--sign", identity, str(path)])
    run(["codesign", "--force", "--sign", identity, str(app)])
    run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", str(app)])


def audit_payload(app: Path, destination: Path) -> dict:
    issues = []
    count = 0
    total_size = 0
    for path in app.rglob("*"):
        relative = path.relative_to(app)
        if any(item in FORBIDDEN_COMPONENTS for item in relative.parts):
            issues.append({"path": relative.as_posix(), "reason": "forbidden directory or private state"})
        if path.is_file():
            count += 1
            total_size += path.stat().st_size
            if path.suffix.lower() in FORBIDDEN_SUFFIXES:
                issues.append({"path": relative.as_posix(), "reason": "source, bytecode or source map"})
        if path.is_symlink():
            resolved = path.resolve()
            if not resolved.is_relative_to(app.resolve()):
                issues.append({"path": relative.as_posix(), "reason": "symlink leaves application bundle"})
    result = {"passed": not issues, "files": count, "bytes": total_size, "issues": issues}
    write_json(destination / "payload-audit.json", result)
    if issues:
        raise RuntimeError(f"Payload audit failed; see {destination / 'payload-audit.json'}")
    return result


def write_user_files(destination: Path, version: str) -> None:
    (destination / "READ-ME-FIRST.txt").write_text(f'''LIQUID-Agent {version} — macOS Apple Silicon 早鸟测试安装套件

安装与使用
  1. 此套件适用于 Apple Silicon Mac（M 系列），其它平台需另行构建。
  2. 打开 DMG 或解压 ZIP，把 LIQUID-Agent.app 拖到 Applications。
     也可双击 Install.command，安装到个人 ~/Applications 文件夹。
  3. 启动 LIQUID-Agent.app，首次选择独立的数据存储位置；应用会在
     该位置创建 LIQUID-Agent Data 子目录，然后打开本地浏览器工作区。
  4. 关闭最后一个应用网页后，本地服务会在几秒后自行结束；必要时可
     在“活动监视器”中结束 LIQUID-Agent 进程。

本测试包使用 ad-hoc 本地签名，尚未使用 Apple Developer ID 正式签名和
Apple 公证。校验 SHA256SUMS 后，如果 macOS 拦截启动，可到“系统设置 >
隐私与安全性”使用系统提供的“仍要打开”。不需要关闭系统安全检查。

主应用已编译并包含必要运行依赖，用户无需预装 Python、Node、npm 或
conda。可选科研外部工具、本地模型运行器及模型权重需按对应功能另装。
GPT/Gemini 使用用户自己的账户或凭证，保持既有数据隐私和服务商协议。

应用与用户数据分开存放。升级时先结束运行中的应用，再用新版本替换；
卸载默认只将个人 Applications 中的 LIQUID-Agent.app 移到废纸篓，保留
研究数据、对话、模型和凭证。外接磁盘中的数据目录使用时须保持已连接。
当前原生版本使用成品包替换升级，已停用旧的源码下载/重建更新方式。
Install.command 和 Uninstall.command 支持 --destination 指定独立验收路径。

EARLY-ACCESS-AGREEMENT.md 为现有早鸟使用协议的双语原文，本安装套件沿用
既有 waitlist 和准入策略。THIRD-PARTY-NOTICES.txt 与 third-party-licenses/
保留第三方许可。后端源码未随包交付，但浏览器资源及运行所需 Markdown
skills 可读取；编译不能保证无法逆向。兼容范围以 manifest.json 的实际
构建、测试系统为准，尚未声称兼容其它未测试的 macOS 版本。

English installation notes

Install
  1. Open the DMG (or unzip the ZIP).
  2. Drag LIQUID-Agent.app to Applications, or double-click Install.command.
  3. Open LIQUID-Agent.app. It starts a local server and opens your browser.
  4. Closing the last application page lets its local service stop shortly
     afterwards. If necessary, stop the LIQUID-Agent process in Activity Monitor.

This test build is ad-hoc signed, not Developer ID signed or Apple notarized.
macOS may initially block it. After verifying the supplied SHA-256 checksum,
use System Settings > Privacy & Security > Open Anyway if macOS offers it.
Developer ID signing/notarization is an optional trust improvement for .app
distribution, not a requirement for this user-installed CLI-style release.
The installer never disables global Gatekeeper or removes quarantine.

The backend is compiled; no developer Python, Node, npm, or conda installation
is needed for the included main application. Optional external scientific
tools and local model runtimes/weights are separate and may require installs.
API-provider access uses your own account or credentials. The packaged Codex
runtime uses its existing provider protocol and privacy restrictions.

Data and credentials live in your user directory, separately from the app.
Replacing or uninstalling the application preserves those files. Use the
application's data-management UI for deliberate deletion of research data.

Quit a running copy before upgrading. Keep the previous installer for rollback.
Updates for this first native release are installed by replacing the app;
the old source-based update workflow is disabled in the packaged application.

This binary build does not make client-side assets secret or prevent reverse
engineering. Markdown skills and browser assets remain runtime resources.
Check manifest.json for the build platform; older macOS releases have not
been claimed as supported unless separately tested.

EARLY-ACCESS-AGREEMENT.md is the original bilingual early-access agreement.
Its policy is preserved from the existing portal, alongside the existing
waitlist and admission process. See THIRD-PARTY-NOTICES.txt and
third-party-licenses/ for upstream licenses.
''', encoding="utf-8")
    (destination / "Install.command").write_text('''#!/bin/sh
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SOURCE="$HERE/LIQUID-Agent.app"
DESTINATION="$HOME/Applications/LIQUID-Agent.app"
if [ "$#" -gt 0 ]; then
  if [ "$#" -ne 2 ] || [ "$1" != '--destination' ]; then
    printf '%s\\n' 'Usage: Install.command [--destination /absolute/dedicated/LIQUID-Agent.app]' >&2
    exit 1
  fi
  DESTINATION="$2"
fi
case "$DESTINATION" in
  /*/LIQUID-Agent.app) ;;
  *) printf '%s\\n' 'Choose an absolute destination ending in LIQUID-Agent.app.' >&2; exit 1 ;;
esac
if [ -L "$DESTINATION" ]; then
  printf '%s\\n' 'The application destination must not be a symbolic link.' >&2
  exit 1
fi
TARGET_PARENT=$(dirname -- "$DESTINATION")
if [ "$TARGET_PARENT" = '/' ] || [ "$TARGET_PARENT" = "$HOME" ]; then
  printf '%s\\n' 'Choose a dedicated application destination.' >&2
  exit 1
fi
if [ ! -d "$SOURCE/Contents/Resources/liquid-agent" ] || [ -L "$SOURCE" ]; then
  printf '%s\\n' 'LIQUID-Agent.app is missing beside this installer.' >&2
  exit 1
fi
SOURCE_ID=$(/usr/libexec/PlistBuddy -c 'Print CFBundleIdentifier' "$SOURCE/Contents/Info.plist")
if [ "$SOURCE_ID" != 'ai.lcrc.liquid-agent' ]; then
  printf '%s\\n' 'Source bundle identity did not match. Nothing was installed.' >&2
  exit 1
fi
if [ -e "$DESTINATION" ]; then
  IDENTIFIER=$(/usr/libexec/PlistBuddy -c 'Print CFBundleIdentifier' "$DESTINATION/Contents/Info.plist")
  if [ "$IDENTIFIER" != 'ai.lcrc.liquid-agent' ]; then
    printf '%s\\n' 'Existing bundle identity did not match. Nothing was replaced.' >&2
    exit 1
  fi
fi
mkdir -p "$TARGET_PARENT"
TARGET_PARENT=$(CDPATH= cd -- "$TARGET_PARENT" && pwd -P)
DESTINATION="$TARGET_PARENT/LIQUID-Agent.app"
STAGING=$(/usr/bin/mktemp -d "$TARGET_PARENT/.liquid-agent-install.XXXXXX")
NEW_APP="$STAGING/LIQUID-Agent.app"
OLD_APP="$STAGING/Previous-LIQUID-Agent.app"
INSTALLED=0
cleanup() {
  if [ "$INSTALLED" -eq 0 ] && [ -d "$OLD_APP" ] && [ ! -e "$DESTINATION" ]; then
    /bin/mv "$OLD_APP" "$DESTINATION" || true
    printf '%s\\n' 'Installation failed; the previous application was restored.' >&2
  fi
  /bin/rmdir "$STAGING" 2>/dev/null || true
  if [ -d "$STAGING" ]; then
    printf '%s\\n' "Recoverable installation files remain in: $STAGING"
  fi
}
trap cleanup 0
trap 'exit 1' 1 2 15
# Stage and verify the complete signed app before moving an existing version.
/usr/bin/ditto "$SOURCE" "$NEW_APP"
/usr/bin/codesign --verify --deep --strict --verbose=2 "$NEW_APP"
STAGED_ID=$(/usr/libexec/PlistBuddy -c 'Print CFBundleIdentifier' "$NEW_APP/Contents/Info.plist")
if [ "$STAGED_ID" != 'ai.lcrc.liquid-agent' ]; then
  printf '%s\\n' 'Copied bundle identity did not match. Previous application was preserved.' >&2
  exit 1
fi
if [ -e "$DESTINATION" ]; then
  # Re-check after staging to avoid adopting a changed destination.
  if [ -L "$DESTINATION" ]; then
    printf '%s\\n' 'Destination changed into a symbolic link. Nothing was replaced.' >&2
    exit 1
  fi
  IDENTIFIER=$(/usr/libexec/PlistBuddy -c 'Print CFBundleIdentifier' "$DESTINATION/Contents/Info.plist")
  if [ "$IDENTIFIER" != 'ai.lcrc.liquid-agent' ]; then
    printf '%s\\n' 'Destination identity changed. Nothing was replaced.' >&2
    exit 1
  fi
  /bin/mv "$DESTINATION" "$OLD_APP"
fi
/bin/mv "$NEW_APP" "$DESTINATION"
INSTALLED=1
if [ -d "$OLD_APP" ]; then
  if ! /usr/bin/osascript - "$OLD_APP" <<'APPLESCRIPT'
on run argv
  tell application "Finder" to delete POSIX file (item 1 of argv)
end run
APPLESCRIPT
  then
    printf '%s\\n' "Installed successfully; previous version is retained for recovery: $OLD_APP"
  fi
fi
printf '%s\\n' "Installed at: $DESTINATION" 'Research data and credentials were preserved.'
# --destination is also used for unattended acceptance in a disposable folder.
if [ "$#" -eq 0 ]; then
  /usr/bin/open -R "$DESTINATION"
fi
''', encoding="utf-8")
    (destination / "Uninstall.command").write_text('''#!/bin/sh
set -eu
DESTINATION="$HOME/Applications/LIQUID-Agent.app"
if [ "$#" -gt 0 ]; then
  if [ "$#" -ne 2 ] || [ "$1" != '--destination' ]; then
    printf '%s\\n' 'Usage: Uninstall.command [--destination /absolute/dedicated/LIQUID-Agent.app]' >&2
    exit 1
  fi
  DESTINATION="$2"
fi
case "$DESTINATION" in
  /*/LIQUID-Agent.app) ;;
  *) printf '%s\\n' 'Choose an absolute destination ending in LIQUID-Agent.app.' >&2; exit 1 ;;
esac
if [ -L "$DESTINATION" ]; then
  printf '%s\\n' 'The application destination must not be a symbolic link.' >&2
  exit 1
fi
if [ ! -d "$DESTINATION" ]; then
  printf '%s\\n' 'No LIQUID-Agent.app exists at the selected destination.'
  exit 0
fi
IDENTIFIER=$(/usr/libexec/PlistBuddy -c 'Print CFBundleIdentifier' "$DESTINATION/Contents/Info.plist")
if [ "$IDENTIFIER" != 'ai.lcrc.liquid-agent' ]; then
  printf '%s\\n' 'Bundle identity did not match. Nothing was removed.' >&2
  exit 1
fi
/usr/bin/osascript - "$DESTINATION" <<'APPLESCRIPT'
on run argv
  tell application "Finder" to delete POSIX file (item 1 of argv)
end run
APPLESCRIPT
printf '%s\\n' 'LIQUID-Agent.app moved to Trash. Your research data and credentials were preserved.'
''', encoding="utf-8")
    for name in ("Install.command", "Uninstall.command"):
        (destination / name).chmod(0o755)


def assemble(args: argparse.Namespace, dist: Path, metadata_dir: Path) -> Path:
    if not (dist / "liquid-agent").is_file():
        raise RuntimeError(f"Compiled executable is missing: {dist / 'liquid-agent'}")
    from audit_nuitka_modules import audit as audit_module_inclusion
    audit_module_inclusion(metadata_dir / "nuitka-report.xml", metadata_dir / "nuitka-lazy-module-audit.json")
    protected_before = protected_portal_hashes(args.portal_path)
    write_json(metadata_dir / "protected-portal-before.json", protected_before)
    app = args.output_dir / APP_NAME
    if app.exists():
        # Only retire this tool's previously generated bundle in its explicit
        # artifact directory. Preserve the previous build for recoverability.
        previous = args.output_dir / (APP_NAME + ".previous-" + str(int(time.time())))
        app.rename(previous)
    root = app / "Contents" / "Resources" / "liquid-agent"
    root.mkdir(parents=True)
    shutil.copytree(dist, root / "native", symlinks=True)
    copy_resources(root)
    agreement = args.portal_path / "docs" / "release-terms.md"
    shutil.copy2(agreement, root / "EARLY-ACCESS-AGREEMENT.md")
    if args.codex_bin or args.codex_vendor:
        tools = root / "tools"
        tools.mkdir()
        if args.codex_vendor:
            vendor = args.codex_vendor.resolve()
            public_metadata = json.loads((vendor / "codex-package.json").read_text(encoding="utf-8"))
            if public_metadata.get("target") != "aarch64-apple-darwin":
                raise RuntimeError("The public Codex vendor does not match macOS arm64.")
            selected = (
                "bin/codex", "bin/codex-code-mode-host", "codex-path/rg",
                "codex-resources/zsh/bin/zsh", "codex-package.json",
            )
            for relative in selected:
                source = vendor / relative
                if not source.is_file():
                    raise RuntimeError(f"Required public Codex runtime resource is missing: {source}")
                target = tools / "codex-vendor" / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
                if source.suffix != ".json":
                    target.chmod(0o755)
            # Keep public vendor paths intact for the sibling code-mode host,
            # ripgrep and shell resources. The runtime's existing lookup path
            # remains Resources/liquid-agent/tools/codex.
            (tools / "codex").symlink_to("codex-vendor/bin/codex")
            sidecar_directory = getattr(args, "tool_root", build_tool_root(REPO)) / "tools"
        else:
            codex = args.codex_bin.resolve()
            if not codex.is_file():
                raise RuntimeError(f"Codex runtime is missing: {codex}")
            shutil.copy2(codex, tools / "codex")
            (tools / "codex").chmod(0o755)
            sidecar_directory = codex.parent
        # Sidecar upstream licenses/metadata are explicitly selected, never
        # mirrored from npm node_modules or a desktop app installation.
        for sidecar in sidecar_directory.iterdir():
            if sidecar.is_file() and sidecar.name != "codex" and re.search(r"license|notice|runtime.*json", sidecar.name, re.I):
                shutil.copy2(sidecar, tools / sidecar.name)
    timestamp = int(os.environ.get("SOURCE_DATE_EPOCH", str(int(time.time()))))
    source = source_fingerprint()
    write_json(root / "source-fingerprint.json", source)
    write_json(metadata_dir / "assembled-source-fingerprint.json", source)
    compile_snapshot = metadata_dir / "compile-source-fingerprint.json"
    compile_source = json.loads(compile_snapshot.read_text(encoding="utf-8")) if compile_snapshot.is_file() else {}
    if compile_source and compile_source.get("compilation_inputs_sha256") != source["compilation_inputs_sha256"]:
        raise RuntimeError("Compiled application source changed after compilation. Recompile before exporting.")
    build_info = {
        "name": "LIQUID-Agent", "version": args.version,
        "built_at": datetime.fromtimestamp(timestamp, timezone.utc).isoformat(),
        "base_commit": source["base_commit"], "dirty_source": source["dirty_source"],
        "source_changes": source["source_status"], "source_tree_sha256": source["source_tree_sha256"],
        "compilation_inputs_sha256": source["compilation_inputs_sha256"],
        "compile_source_snapshot_available": bool(compile_source),
        "source_inventory": "source-fingerprint.json",
        "platform": "macos-arm64", "build_macos_version": platform.mac_ver()[0],
        "python": platform.python_version(), "extras": EXTRAS.split(","),
        "compiled_backend": "Nuitka standalone", "bundled_codex": bool(args.codex_bin or args.codex_vendor),
        "compiled_native_input_sha256": sha256(dist / "liquid-agent"),
        "signing": "ad-hoc" if args.sign_identity == "-" else "Developer ID identity; notarization not performed by this script",
        "optional_model_weights_included": False,
    }
    write_json(root / "build-info.json", build_info)
    write_json(metadata_dir / "resource-hashes.json", source_resource_hashes())
    plist = {
        "CFBundleName": "LIQUID-Agent", "CFBundleDisplayName": "LIQUID-Agent",
        "CFBundleIdentifier": BUNDLE_ID, "CFBundleExecutable": "liquid-agent",
        "CFBundlePackageType": "APPL", "CFBundleShortVersionString": args.version,
        "CFBundleVersion": str(timestamp), "LSUIElement": True,
        "CFBundleIconFile": "LIQUID-Agent.icns",
        "NSHighResolutionCapable": True,
    }
    with (app / "Contents" / "Info.plist").open("wb") as stream:
        plistlib.dump(plist, stream)
    write_launcher(app)
    create_app_icon(app, args.work_dir)
    linkage = audit_macos_linkage(app, metadata_dir)
    minimum_macos = linkage["minimum_macos_from_binary_headers"]
    if minimum_macos:
        plist["LSMinimumSystemVersion"] = minimum_macos
        with (app / "Contents" / "Info.plist").open("wb") as stream:
            plistlib.dump(plist, stream)
    build_info_path = root / "build-info.json"
    build_info = json.loads(build_info_path.read_text(encoding="utf-8"))
    build_info["minimum_macos_from_binary_headers"] = minimum_macos
    build_info["macos_linkage_audit"] = {"status": linkage["status"], "native_image_count": linkage["native_image_count"], "non_system_absolute_dependency_count": len(linkage["issues"])}
    write_json(build_info_path, build_info)
    collect_notices(root, dependency_records(), args.native_notices_dir)
    audit_payload(app, metadata_dir)
    code_sign(app, args.sign_identity)
    # Verify the signed copy, not the build-tree executable.
    check = subprocess.run(
        [str(app / "Contents" / "MacOS" / "liquid-agent"), "--self-check"],
        cwd=args.output_dir, capture_output=True, text=True, timeout=180,
    )
    (metadata_dir / "packaged-self-check.stdout.txt").write_text(check.stdout, encoding="utf-8")
    (metadata_dir / "packaged-self-check.stderr.txt").write_text(check.stderr, encoding="utf-8")
    if check.returncode:
        raise RuntimeError("Packaged self-check failed. See build reports; no installer was exported.")
    write_json(metadata_dir / "packaged-self-check.json", json.loads(check.stdout))
    write_user_files(args.output_dir, args.version)
    for name in ("THIRD-PARTY-NOTICES.txt", "build-dependencies.json", "EARLY-ACCESS-AGREEMENT.md"):
        shutil.copy2(root / name, args.output_dir / name)
    shutil.copytree(root / "third-party-licenses", args.output_dir / "third-party-licenses", dirs_exist_ok=True)
    protected_after = protected_portal_hashes(args.portal_path)
    write_json(metadata_dir / "protected-portal-after.json", protected_after)
    if protected_after != protected_before:
        raise RuntimeError("Protected portal files changed during assembly; inspect before/after records.")
    return app


def export_archives(args: argparse.Namespace, app: Path, metadata_dir: Path) -> list[Path]:
    stem = f"LiquidAgent-v{args.version}-macos-arm64"
    archives = []
    # Both archives contain the same self-contained, human-readable install kit.
    # ditto preserves executable bits, symlinks and signatures in the app ZIP.
    zip_path = args.output_dir / (stem + ".zip")
    stage_parent = args.work_dir / ("archive-stage-" + str(int(time.time())))
    stage = stage_parent / stem
    stage.mkdir(parents=True)
    try:
        run(["ditto", str(app), str(stage / APP_NAME)])
        for name in ("READ-ME-FIRST.txt", "Install.command", "Uninstall.command", "THIRD-PARTY-NOTICES.txt", "EARLY-ACCESS-AGREEMENT.md"):
            shutil.copy2(args.output_dir / name, stage / name)
        shutil.copytree(args.output_dir / "third-party-licenses", stage / "third-party-licenses")
        run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(stage), str(zip_path)])
        archives.append(zip_path)
        if not args.no_dmg:
            (stage / "Applications").symlink_to("/Applications")
            dmg_path = args.output_dir / (stem + ".dmg")
            run(["hdiutil", "create", "-volname", f"LIQUID-Agent {args.version}", "-srcfolder", str(stage), "-format", "UDZO", "-ov", str(dmg_path)], timeout=args.dmg_timeout)
            run(["hdiutil", "verify", str(dmg_path)], timeout=args.dmg_timeout)
            archives.append(dmg_path)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        if not archives:
            raise
        (metadata_dir / "dmg-export-error.txt").write_text(str(error) + "\n", encoding="utf-8")
        print("DMG creation/verification did not complete. App ZIP remains available.", flush=True)
    finally:
        # stage_parent is our explicit disposable artifact, not a workspace/user dir.
        shutil.rmtree(stage_parent)
    return archives


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--compile-only", action="store_true")
    mode.add_argument("--assemble-only", action="store_true")
    parser.add_argument("--work-dir", type=Path, default=build_work_root(REPO), help="External project build cache")
    parser.add_argument("--output-dir", type=Path, help="Private intermediate app/build output; use package_macos.py for final distribution")
    parser.add_argument("--dist-dir", type=Path)
    parser.add_argument("--version", default=release_version())
    codex_mode = parser.add_mutually_exclusive_group()
    codex_mode.add_argument("--codex-bin", type=Path)
    codex_mode.add_argument("--codex-vendor", type=Path)
    parser.add_argument("--portal-path", type=Path, default=REPO.parent / "liquid-agent-wiki")
    parser.add_argument("--native-notices-dir", type=Path, help="Verified matching CPython/PBS native notice input")
    parser.add_argument("--jobs", type=int, default=min(os.cpu_count() or 4, 4))
    parser.add_argument("--sign-identity", default="-")
    parser.add_argument("--no-dmg", action="store_true")
    parser.add_argument("--no-app-archives", action="store_true", help="Assemble an internal app for CLI-kit extraction only")
    parser.add_argument("--dmg-timeout", type=int, default=300)
    args = parser.parse_args()
    if sys.platform != "darwin" or platform.machine() != "arm64":
        parser.error("This build is specifically for macOS Apple Silicon; build other targets on their own runners.")
    if sys.version_info[:2] != (3, 12):
        parser.error("Use the dedicated release Python 3.12 virtual environment.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", args.version):
        parser.error("Version must be a safe filename component.")
    for path in (args.work_dir.absolute(), (args.output_dir or args.work_dir / "artifacts" / ("v" + args.version) / "macos-arm64").absolute()):
        if any(parent.is_symlink() for parent in (path, *path.parents)):
            parser.error("Work/build paths must not have symbolic-link ancestors.")
    args.work_dir = args.work_dir.resolve()
    args.tool_root = build_tool_root(REPO)
    args.native_notices_dir = (args.native_notices_dir or args.tool_root / "native-notices" / "macos-arm64").resolve()
    args.portal_path = args.portal_path.resolve()
    args.output_dir = (args.output_dir or args.work_dir / "artifacts" / ("v" + args.version) / "macos-arm64").resolve()
    if any(path.is_relative_to(REPO) or REPO.is_relative_to(path) for path in (args.work_dir, args.output_dir)):
        parser.error("Tools and intermediate build output must stay outside the project; use package_macos.py to export final installers.")
    if args.output_dir in {Path("/"), REPO, Path.home()} or args.work_dir in {Path("/"), REPO, Path.home()}:
        parser.error("Work/output directory must be a dedicated child directory.")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    metadata_dir = args.output_dir / "build-reports"
    metadata_dir.mkdir(exist_ok=True)
    (metadata_dir / "requirements.lock.txt").write_text("\n".join(
        f"{row['name']}=={row['version']}" for row in dependency_records()
        if row["name"].lower() != "liquidbiopsy-agent"
    ) + "\n", encoding="utf-8")
    write_json(metadata_dir / "build-environment.json", {
        "python": platform.python_version(), "os": platform.platform(),
        "architecture": platform.machine(), "nuitka": importlib.metadata.version("nuitka"),
        "compiler": output(["clang", "--version"]),
    })
    dist = args.dist_dir.resolve() if args.dist_dir else args.work_dir / "nuitka" / "entry.dist"
    if not args.assemble_only:
        dist = compile_application(args, metadata_dir)
    if args.compile_only:
        print(f"Compiled standalone application: {dist}")
        return
    app = assemble(args, dist, metadata_dir)
    archives = [] if args.no_app_archives else export_archives(args, app, metadata_dir)
    checksums = [f"{sha256(path)}  {path.name}" for path in archives]
    (args.output_dir / "SHA256SUMS").write_text("\n".join(checksums) + "\n", encoding="utf-8")
    write_json(args.output_dir / "manifest.json", {
        "name": "LIQUID-Agent", "version": args.version, "platform": "macos-arm64",
        "build_macos_version": platform.mac_ver()[0], "minimum_macos_tested": platform.mac_ver()[0],
        "minimum_macos_from_binary_headers": json.loads((app / "Contents" / "Resources" / "liquid-agent" / "build-info.json").read_text(encoding="utf-8")).get("minimum_macos_from_binary_headers"),
        "native_linkage_audit": "build-reports/macos-linkage-audit.json",
        "signing": "ad-hoc" if args.sign_identity == "-" else "Developer ID identity",
        "notarized": False,
        "compiled_native_input_sha256": sha256(dist / "liquid-agent"),
        "files": [{"name": path.name, "bytes": path.stat().st_size, "sha256": sha256(path)} for path in archives],
        "native_app": APP_NAME, "payload_audit": "build-reports/payload-audit.json",
        "self_check": "build-reports/packaged-self-check.json",
        "build_lock": "build-reports/requirements.lock.txt",
        "early_access_agreement": {"file": "EARLY-ACCESS-AGREEMENT.md", "sha256": sha256(args.output_dir / "EARLY-ACCESS-AGREEMENT.md")},
        "protected_portal_before": "build-reports/protected-portal-before.json",
        "protected_portal_after": "build-reports/protected-portal-after.json",
        "optional_model_weights_included": False,
    })
    print(f"Private native build candidates (not final distribution): {args.output_dir}")


if __name__ == "__main__":
    main()
