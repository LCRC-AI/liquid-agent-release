#!/usr/bin/env python3
"""Check production lazy-import modules in a completed Nuitka build report."""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
from pathlib import Path
import xml.etree.ElementTree as ET


REQUIRED = {
    "liquidbiopsy_agent.packaged", "liquidbiopsy_agent.resources",
    "langgraph.store.memory", "langchain_core.embeddings.embeddings",
    "langchain_core.load.dump", "langchain_core.outputs.chat_generation",
    "langchain_core.outputs.generation", "langchain_core.outputs.llm_result",
    "langchain_core.outputs.run_info", "deprecated", "deprecated.classic",
    "deprecated.params", "wrapt", "anndata", "pydeseq2.dds", "formulaic",
    "numcodecs", "jinja2", "jinja2.defaults", "jinja2.tests", "pydoc",
    "numpy", "pandas", "pyarrow.compute", "fastapi", "uvicorn", "cryptography",
}


def lazy_module_targets(package_root: Path, package: str) -> set[str]:
    """Read documented string export maps without executing upstream modules."""
    targets = set()
    maps = 0
    for path in sorted(package_root.rglob("__init__.py")):
        relative = path.relative_to(package_root).parent
        parent = ".".join((package, *relative.parts))
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in tree.body:
            if not isinstance(node, ast.Assign) or not any(
                isinstance(target, ast.Name) and target.id == "_dynamic_imports" for target in node.targets
            ):
                continue
            values = ast.literal_eval(node.value)
            if not isinstance(values, dict):
                raise ValueError("Upstream lazy export map is not a literal mapping; review its new format.")
            maps += 1
            for name, module in values.items():
                if not isinstance(name, str) or not (module is None or isinstance(module, str)):
                    raise ValueError("Upstream lazy export map changed its target format; review required modules.")
                target = name if module in {None, "__module__"} else module
                targets.add(parent + "." + target)
    if not maps:
        raise ValueError("LangChain Core lazy export maps were not found; review this installed version.")
    return targets


def audit(report: Path, destination: Path, *, package_root: Path | None = None) -> dict:
    if not report.is_file() or report.is_symlink():
        raise RuntimeError("A completed ordinary Nuitka XML report is required for assembly.")
    root = ET.parse(report).getroot()
    if root.tag != "nuitka-compilation-report" or root.get("completion") != "yes":
        raise RuntimeError("Nuitka report is incomplete; no release candidate may be assembled.")
    if package_root is None:
        spec = importlib.util.find_spec("langchain_core")
        if not spec or not spec.submodule_search_locations:
            raise RuntimeError("Build environment is missing LangChain Core; lazy module audit cannot run.")
        package_root = Path(next(iter(spec.submodule_search_locations)))
    lazy = lazy_module_targets(package_root, "langchain_core")
    actual = {module.get("name") for module in root.findall("module")}
    required = REQUIRED | lazy
    missing = sorted(required - actual)
    result = {
        "schema_version": 1, "status": "failed" if missing else "passed",
        "nuitka_version": root.get("nuitka_version"), "completed_report": True,
        "required_module_count": len(required), "langchain_lazy_target_count": len(lazy),
        "required_modules": sorted(required), "missing_modules": missing,
        "scope": "module inclusion only; not a substitute for actual compiled scientific/Web acceptance",
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if missing:
        raise RuntimeError("Nuitka report is missing production lazy/runtime modules: " + ", ".join(missing))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.report, args.output)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
