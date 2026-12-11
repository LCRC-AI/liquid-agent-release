from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any


TOOLS_ROOT_ENV = "LIQUID_BIOPSY_EXTERNAL_TOOLS_ROOT"
CORE_BOOTSTRAP_TOOL_KEYS = (
    "cnvkit",
    "finaletoolkit",
    "purecn",
    "facets",
    "dorado_modkit",
)


@dataclass(frozen=True)
class ExternalToolSpec:
    key: str
    title: str
    signal_family: str
    method_keys: tuple[str, ...]
    runtime_kind: str
    maturity: str
    auto_installable: bool
    install_strategy: str
    install_commands: tuple[tuple[str, ...], ...] = ()
    smoke_commands: tuple[tuple[str, ...], ...] = ()
    executable_checks: tuple[str, ...] = ()
    python_module_checks: tuple[str, ...] = ()
    r_package_checks: tuple[str, ...] = ()
    conda_env: str | None = None
    source_url: str | None = None
    source_dir: str | None = None
    model_or_reference_requirements: tuple[str, ...] = ()
    run_notes: tuple[str, ...] = ()
    cannot_auto_install_reason: str | None = None
    reimplementation_candidate: bool = False
    compatibility_proxy_key: str | None = None
    compatibility_proxy_api: str | None = None
    compatibility_proxy_cli: str | None = None
    compatibility_proxy_scope: str | None = None
    references: tuple[str, ...] = ()


@dataclass(frozen=True)
class ExternalToolCheck:
    name: str
    kind: str
    available: bool
    detail: str


@dataclass(frozen=True)
class ExternalToolStatus:
    key: str
    title: str
    signal_family: str
    runtime_kind: str
    maturity: str
    auto_installable: bool
    install_strategy: str
    ready: bool
    installed: bool
    checks: tuple[ExternalToolCheck, ...]
    missing: tuple[str, ...]
    install_commands: tuple[tuple[str, ...], ...]
    smoke_commands: tuple[tuple[str, ...], ...]
    cannot_auto_install_reason: str | None = None
    reimplementation_candidate: bool = False
    compatibility_proxy_key: str | None = None
    compatibility_proxy_api: str | None = None
    compatibility_proxy_cli: str | None = None
    compatibility_proxy_scope: str | None = None
    run_notes: tuple[str, ...] = ()
    references: tuple[str, ...] = ()


def get_external_tools_root() -> Path:
    raw = os.getenv(TOOLS_ROOT_ENV)
    if raw:
        return Path(raw).expanduser().resolve()
    return (Path.home() / ".liquidbiopsy_agent" / "external_tools").resolve()


def _conda_available() -> bool:
    return shutil.which("conda") is not None


@lru_cache(maxsize=1)
def _conda_env_names() -> tuple[str, ...]:
    if not _conda_available():
        return ()
    try:
        result = subprocess.run(
            ["conda", "env", "list", "--json"],
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
    except Exception:
        return ()
    if result.returncode != 0:
        return ()
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        return ()
    return tuple(Path(env_path).name for env_path in payload.get("envs", []))


def _conda_env_exists(env_name: str) -> bool:
    return env_name in _conda_env_names()


def _conda_run(env_name: str, command: tuple[str, ...], *, timeout: int = 20) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["conda", "run", "-n", env_name, *command],
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _check_executable(name: str, env_name: str | None = None) -> ExternalToolCheck:
    if env_name:
        if not _conda_env_exists(env_name):
            return ExternalToolCheck(name=name, kind="executable", available=False, detail=f"conda env not found: {env_name}")
        quoted = shlex.quote(name)
        try:
            result = _conda_run(env_name, ("sh", "-lc", f"command -v {quoted} || true"))
        except Exception as exc:
            return ExternalToolCheck(name=name, kind="executable", available=False, detail=str(exc))
        path = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else ""
        return ExternalToolCheck(name=name, kind="executable", available=bool(path), detail=path or f"not found in {env_name}")
    path = shutil.which(name)
    return ExternalToolCheck(name=name, kind="executable", available=path is not None, detail=path or "not found on PATH")


def _check_python_module(name: str, env_name: str | None = None) -> ExternalToolCheck:
    if env_name:
        if not _conda_env_exists(env_name):
            return ExternalToolCheck(name=name, kind="python_module", available=False, detail=f"conda env not found: {env_name}")
        code = f"import importlib.util; raise SystemExit(0 if importlib.util.find_spec({name!r}) else 1)"
        try:
            result = _conda_run(env_name, ("python", "-c", code))
        except Exception as exc:
            return ExternalToolCheck(name=name, kind="python_module", available=False, detail=str(exc))
        return ExternalToolCheck(
            name=name,
            kind="python_module",
            available=result.returncode == 0,
            detail=f"importable in {env_name}" if result.returncode == 0 else f"not importable in {env_name}",
        )
    try:
        import importlib.util

        spec = importlib.util.find_spec(name)
    except Exception as exc:
        return ExternalToolCheck(name=name, kind="python_module", available=False, detail=str(exc))
    return ExternalToolCheck(name=name, kind="python_module", available=spec is not None, detail="importable" if spec else "not importable")


def _check_r_package(name: str, env_name: str | None = None) -> ExternalToolCheck:
    code = f"suppressPackageStartupMessages(library({name!r}, character.only=TRUE)); cat(as.character(packageVersion({name!r})))"
    command = ("Rscript", "-e", code)
    if env_name:
        if not _conda_env_exists(env_name):
            return ExternalToolCheck(name=name, kind="r_package", available=False, detail=f"conda env not found: {env_name}")
        try:
            result = _conda_run(env_name, command, timeout=90)
        except Exception as exc:
            return ExternalToolCheck(name=name, kind="r_package", available=False, detail=str(exc))
        detail = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else result.stderr.strip()
        return ExternalToolCheck(
            name=name,
            kind="r_package",
            available=result.returncode == 0,
            detail=detail or (f"available in {env_name}" if result.returncode == 0 else f"not available in {env_name}"),
        )
    if shutil.which("Rscript") is None:
        return ExternalToolCheck(name=name, kind="r_package", available=False, detail="Rscript not found on PATH")
    try:
        result = subprocess.run(command, check=False, capture_output=True, text=True, timeout=20)
    except Exception as exc:
        return ExternalToolCheck(name=name, kind="r_package", available=False, detail=str(exc))
    detail = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else result.stderr.strip()
    return ExternalToolCheck(name=name, kind="r_package", available=result.returncode == 0, detail=detail or "not available")


def _check_source_dir(spec: ExternalToolSpec) -> ExternalToolCheck | None:
    if not spec.source_dir:
        return None
    path = get_external_tools_root() / "src" / spec.source_dir
    return ExternalToolCheck(
        name=spec.source_dir,
        kind="source_dir",
        available=path.exists(),
        detail=str(path) if path.exists() else f"missing source checkout: {path}",
    )


def _check_model_resource(name: str) -> ExternalToolCheck:
    return ExternalToolCheck(name=name, kind="manual_resource", available=False, detail="manual model/reference resource not configured")


def _tool_specs() -> tuple[ExternalToolSpec, ...]:
    root = str(get_external_tools_root())
    return (
        ExternalToolSpec(
            key="methylbert",
            title="MethylBERT",
            signal_family="methylation",
            method_keys=("methylbert_read_level_deconvolution",),
            runtime_kind="isolated_conda_python",
            maturity="formal_python_tool_candidate",
            auto_installable=True,
            install_strategy="Create isolated conda env because methylbert pins torch/numpy/pandas/scipy/transformers versions.",
            conda_env="liquid_tool_methylbert",
            install_commands=(
                ("conda", "create", "-y", "-n", "liquid_tool_methylbert", "python=3.11", "pip"),
                ("conda", "run", "--no-capture-output", "-n", "liquid_tool_methylbert", "python", "-m", "pip", "install", "methylbert==2.0.2"),
            ),
            smoke_commands=(("python", "-c", "import importlib.metadata; print(importlib.metadata.version('methylbert'))"),),
            executable_checks=("methylbert",),
            python_module_checks=("methylbert",),
            model_or_reference_requirements=("trained MethylBERT model/checkpoint", "read-level methylation inputs"),
            run_notes=("Do not install into the main project kernel because package pins conflict with the project runtime.",),
            references=("https://github.com/CompEpigen/methylbert",),
        ),
        ExternalToolSpec(
            key="cfdecon",
            title="cfDecon",
            signal_family="methylation",
            method_keys=("cfdecon_deep_methylation_deconvolution",),
            runtime_kind="source_checkout",
            maturity="source_research_tool",
            auto_installable=True,
            install_strategy="Clone source repository; execution depends on repository-specific scripts and reference resources.",
            source_url="https://github.com/Susanxuan/cfDecon.git",
            source_dir="cfDecon",
            install_commands=(("git", "clone", "https://github.com/Susanxuan/cfDecon.git", f"{root}/src/cfDecon"),),
            model_or_reference_requirements=("reference methylation profiles", "method-specific deep-learning inputs"),
            run_notes=("Formal agent support can check out the repository and report missing resources; real execution requires compatible cfDecon inputs.",),
            references=("https://github.com/Susanxuan/cfDecon",),
        ),
        ExternalToolSpec(
            key="celfie_ish",
            title="CelFiE-ISH",
            signal_family="methylation",
            method_keys=("celfie_ish_haplotype_deconvolution",),
            runtime_kind="manual_publication_code",
            maturity="publication_method_without_stable_installer",
            auto_installable=False,
            install_strategy="No stable package/repository installer is registered.",
            cannot_auto_install_reason="The publication describes code availability, but no stable pip/conda/GitHub install target is registered in this project yet.",
            model_or_reference_requirements=("single-molecule methylation haplotypes", "reference methylation atlas"),
            references=("https://genomebiology.biomedcentral.com/articles/10.1186/s13059-024-03275-x",),
        ),
        ExternalToolSpec(
            key="celfeer",
            title="CelFEER",
            signal_family="methylation",
            method_keys=("celfeer_read_level_deconvolution",),
            runtime_kind="source_checkout",
            maturity="source_research_tool",
            auto_installable=True,
            install_strategy="Clone source repository; execution requires marker/reference resources and repository scripts.",
            source_url="https://github.com/pi-zz-a/CelFEER.git",
            source_dir="CelFEER",
            install_commands=(("git", "clone", "https://github.com/pi-zz-a/CelFEER.git", f"{root}/src/CelFEER"),),
            model_or_reference_requirements=("read-level methylation inputs", "marker/reference resources"),
            references=("https://github.com/pi-zz-a/CelFEER",),
        ),
        ExternalToolSpec(
            key="uxm",
            title="UXM",
            signal_family="methylation",
            method_keys=("uxm_fragment_level_deconvolution",),
            runtime_kind="source_checkout_with_binary_dependency",
            maturity="source_research_tool",
            auto_installable=True,
            install_strategy="Clone UXM repository; wgbstools remains a separate binary/runtime dependency.",
            source_url="https://github.com/nloyfer/UXM_deconv.git",
            source_dir="UXM_deconv",
            install_commands=(("git", "clone", "https://github.com/nloyfer/UXM_deconv.git", f"{root}/src/UXM_deconv"),),
            model_or_reference_requirements=("wgbstools binary", "UXM reference atlas", "fragment-level methylation states"),
            run_notes=("The repository can be checked out automatically. On the tested macOS arm64 runtime, wgbstools is not available from the default conda channels and remains an explicit resource.",),
            references=("https://github.com/nloyfer/UXM_deconv",),
        ),
        ExternalToolSpec(
            key="methatlas",
            title="MethAtlas",
            signal_family="methylation",
            method_keys=("methatlas_tissue_deconvolution",),
            runtime_kind="source_checkout",
            maturity="source_research_tool",
            auto_installable=True,
            install_strategy="Clone atlas/source repository; execution depends on bundled or configured reference resources.",
            source_url="https://github.com/nloyfer/meth_atlas.git",
            source_dir="meth_atlas",
            install_commands=(("git", "clone", "https://github.com/nloyfer/meth_atlas.git", f"{root}/src/meth_atlas"),),
            model_or_reference_requirements=("MethAtlas reference atlas", "methylation ratio matrix"),
            references=("https://github.com/nloyfer/meth_atlas",),
        ),
        ExternalToolSpec(
            key="cfnome",
            title="cfNOMe",
            signal_family="methylation",
            method_keys=("cfnome_tissue_and_nucleosome_workflow",),
            runtime_kind="source_checkout",
            maturity="source_research_tool",
            auto_installable=True,
            install_strategy="Clone source repository; execution requires NOMe/cfNOMe-compatible assay outputs.",
            source_url="https://github.com/FlorianErger/cfNOMe.git",
            source_dir="cfNOMe",
            install_commands=(("git", "clone", "https://github.com/FlorianErger/cfNOMe.git", f"{root}/src/cfNOMe"),),
            model_or_reference_requirements=("cfNOMe-compatible methylation outputs", "marker resources"),
            references=("https://github.com/FlorianErger/cfNOMe",),
        ),
        ExternalToolSpec(
            key="metdecode",
            title="MetDecode",
            signal_family="methylation",
            method_keys=("metdecode_multicancer_deconvolution",),
            runtime_kind="source_checkout_python",
            maturity="source_python_tool",
            auto_installable=True,
            install_strategy="Clone source repository and install into isolated conda Python env if repository dependencies are compatible.",
            conda_env="liquid_tool_metdecode",
            source_url="https://github.com/JorisVermeeschLab/MetDecode.git",
            source_dir="MetDecode",
            install_commands=(
                ("git", "clone", "https://github.com/JorisVermeeschLab/MetDecode.git", f"{root}/src/MetDecode"),
                ("conda", "create", "-y", "-n", "liquid_tool_metdecode", "python=3.11", "pip"),
                ("conda", "run", "--no-capture-output", "-n", "liquid_tool_metdecode", "python", "-m", "pip", "install", "-r", f"{root}/src/MetDecode/requirements.txt"),
                ("conda", "run", "--no-capture-output", "-n", "liquid_tool_metdecode", "python", "-m", "pip", "install", "-e", f"{root}/src/MetDecode"),
            ),
            python_module_checks=("metdecode",),
            smoke_commands=(("python", "-c", "import importlib.metadata; print(importlib.metadata.version('metdecode'))"),),
            model_or_reference_requirements=("marker-region methylated/total CpG counts", "MetDecode reference panel"),
            references=("https://github.com/JorisVermeeschLab/MetDecode",),
        ),
        ExternalToolSpec(
            key="cpgpt",
            title="CpGPT",
            signal_family="methylation",
            method_keys=("cpgpt_methylation_foundation_model",),
            runtime_kind="source_checkout_model",
            maturity="source_foundation_model_watchlist",
            auto_installable=True,
            install_strategy="Clone source repository and install into isolated Python env; pretrained checkpoints remain explicit model resources.",
            conda_env="liquid_tool_cpgpt",
            source_url="https://github.com/lucascamillomd/CpGPT.git",
            source_dir="CpGPT",
            install_commands=(
                ("git", "clone", "https://github.com/lucascamillomd/CpGPT.git", f"{root}/src/CpGPT"),
                ("conda", "create", "-y", "-n", "liquid_tool_cpgpt", "python=3.11", "pip"),
                ("conda", "run", "--no-capture-output", "-n", "liquid_tool_cpgpt", "python", "-m", "pip", "install", "-e", f"{root}/src/CpGPT"),
            ),
            python_module_checks=("cpgpt",),
            smoke_commands=(("python", "-c", "import cpgpt; print('cpgpt import ok')"),),
            model_or_reference_requirements=("CpGPT small/large checkpoints", "CpGPT-compatible methylation matrix"),
            references=("https://github.com/lucascamillomd/CpGPT",),
        ),
        ExternalToolSpec(
            key="methylgpt",
            title="MethylGPT",
            signal_family="methylation",
            method_keys=("methylgpt_methylome_foundation_model",),
            runtime_kind="source_checkout_model",
            maturity="source_foundation_model_watchlist",
            auto_installable=True,
            install_strategy="Clone source repository and install into isolated Python env; model/data resources remain explicit manual resources.",
            conda_env="liquid_tool_methylgpt",
            source_url="https://github.com/albert-ying/MethylGPT.git",
            source_dir="MethylGPT",
            install_commands=(
                ("git", "clone", "https://github.com/albert-ying/MethylGPT.git", f"{root}/src/MethylGPT"),
                ("conda", "create", "-y", "-n", "liquid_tool_methylgpt", "python=3.11", "pip"),
                ("conda", "run", "--no-capture-output", "-n", "liquid_tool_methylgpt", "python", "-m", "pip", "install", "-e", f"{root}/src/MethylGPT"),
                ("conda", "run", "--no-capture-output", "-n", "liquid_tool_methylgpt", "python", "-m", "pip", "install", "torch==2.3.1", "torchtext==0.18.0", "scib", "IPython"),
            ),
            python_module_checks=("methylgpt",),
            smoke_commands=(("python", "-c", "import methylgpt; print(methylgpt.__version__)"),),
            model_or_reference_requirements=("MethylGPT model resources", "compatible methylation profile"),
            references=("https://github.com/albert-ying/MethylGPT",),
        ),
        ExternalToolSpec(
            key="methformer",
            title="MethFormer",
            signal_family="methylation",
            method_keys=("methformer_methylation_transformer",),
            runtime_kind="huggingface_model_resource",
            maturity="model_watchlist",
            auto_installable=False,
            install_strategy="Requires explicit Hugging Face model/resource download and compatible tensor preparation.",
            cannot_auto_install_reason="A stable project-level executable is not registered; only a model resource is known, so automatic execution would be unsafe without input-format code.",
            python_module_checks=("transformers",),
            model_or_reference_requirements=("MethFormer Hugging Face model", "regional methylation tensors"),
            references=("https://huggingface.co/CChahrour/Methformer",),
        ),
        ExternalToolSpec(
            key="cfmethylpre",
            title="cfMethylPre",
            signal_family="methylation",
            method_keys=("cfmethylpre_transfer_learning_detection",),
            runtime_kind="literature_only",
            maturity="watchlist_without_stable_code",
            auto_installable=False,
            install_strategy="No stable code/checkpoint package is registered.",
            cannot_auto_install_reason="The method is currently tracked as literature guidance; no stable public installer or checkpoint workflow is registered.",
            references=("https://pmc.ncbi.nlm.nih.gov/articles/PMC12206449/",),
        ),
        ExternalToolSpec(
            key="dorado_modkit",
            title="Dorado + modkit",
            signal_family="methylation",
            method_keys=("dorado_modkit_nanopore_methylation",),
            runtime_kind="isolated_conda_system_binary",
            maturity="formal_system_tool_candidate",
            auto_installable=True,
            install_strategy="Install modkit in an isolated conda env; Dorado itself remains a user-provided Oxford Nanopore binary/resource.",
            conda_env="liquid_tool_modkit",
            install_commands=(
                ("conda", "create", "-y", "-n", "liquid_tool_modkit", "-c", "bioconda", "-c", "conda-forge", "ont-modkit"),
            ),
            executable_checks=("modkit",),
            model_or_reference_requirements=(
                "Dorado system binary for basecalling",
                "ONT chemistry-specific modified-base model",
                "nanopore raw/modified-base inputs",
            ),
            smoke_commands=(("modkit", "--version"),),
            run_notes=("The agent can call modkit from the isolated env; Dorado basecalling is exposed only after the Dorado binary/model is configured.",),
            references=("https://github.com/nanoporetech/dorado", "https://github.com/nanoporetech/modkit"),
        ),
        ExternalToolSpec(
            key="copywriter",
            title="CopywriteR",
            signal_family="copy number variation",
            method_keys=("copywriter_offtarget_cnv",),
            runtime_kind="legacy_r_reimplementation_candidate",
            maturity="legacy_r_tool",
            auto_installable=False,
            install_strategy="Prefer the internal off-target CNV compatibility proxy or a modern maintained CNV route; the archived Bioconductor package is not automatically installable on the tested macOS arm64 runtime.",
            install_commands=(
                ("conda", "create", "-y", "-n", "liquid_tool_copywriter", "-c", "bioconda", "-c", "conda-forge", "bioconductor-copywriter"),
            ),
            cannot_auto_install_reason=(
                "Tested conda solve fails on osx-arm64 because available CopywriteR builds depend on old r-base/S4Vectors stacks. "
                "Use CNVkit/PureCN/FACETS when appropriate, or Liquid Agent's internal off-target bin-count/segmentation proxy."
            ),
            reimplementation_candidate=True,
            compatibility_proxy_key="copywriter_like_cnv_proxy",
            compatibility_proxy_api="liquidbiopsy_agent.analysis.run_copywriter_like_cnv_proxy",
            compatibility_proxy_cli="liquid-agent copywriter-proxy --input <interval_or_bin_dir> --output-dir <output_dir> --exclude-regions <targets.bed>",
            compatibility_proxy_scope=(
                "Modern Python first-pass off-target/bin-count CNV screening proxy: bin counting, optional target/peak "
                "exclusion, depth normalisation, robust gain/loss calls, and simple segment summaries. It is not a full "
                "CopywriteR port."
            ),
            model_or_reference_requirements=("BAM files", "target/peak intervals to exclude", "genome/bin resources"),
            run_notes=("The agent should not ask ordinary users to debug this install path; route to CNVkit/PureCN/FACETS when appropriate or to the internal CopywriteR-like proxy for first-pass off-target/bin-count screening.",),
            references=("https://github.com/PeeperLab/CopywriteR",),
        ),
        ExternalToolSpec(
            key="facets",
            title="FACETS / facetsSuite",
            signal_family="copy number variation",
            method_keys=("facets_allele_specific_cnv",),
            runtime_kind="isolated_conda_r_partial",
            maturity="formal_r_tool_candidate",
            auto_installable=True,
            install_strategy="Install core FACETS R package in isolated conda env; full facetsSuite/snp-pileup execution needs extra platform-specific resources.",
            conda_env="liquid_tool_facets",
            install_commands=(
                ("conda", "create", "-y", "-n", "liquid_tool_facets", "-c", "bioconda", "-c", "conda-forge", "r-facets"),
            ),
            executable_checks=("Rscript",),
            r_package_checks=("facets",),
            model_or_reference_requirements=("tumor-normal SNP pileup", "snp-pileup binary or precomputed pileups", "matched-normal/normal-strategy resources"),
            smoke_commands=(("Rscript", "-e", "suppressPackageStartupMessages(library(facets)); cat(as.character(packageVersion('facets')))"),),
            run_notes=("The conda package provides core FACETS. On osx-arm64, facetsSuite and snp-pileup may need Docker, source build, or precomputed pileups.",),
            references=("https://github.com/mskcc/facets-suite",),
        ),
        ExternalToolSpec(
            key="purecn",
            title="PureCN",
            signal_family="copy number variation",
            method_keys=("purecn_targeted_copy_number",),
            runtime_kind="isolated_conda_r",
            maturity="formal_r_tool_candidate",
            auto_installable=True,
            install_strategy="Create isolated R/Bioconductor conda env for PureCN and keep panel/reference resources explicit.",
            conda_env="liquid_tool_purecn",
            install_commands=(
                ("conda", "create", "-y", "-n", "liquid_tool_purecn", "-c", "bioconda", "-c", "conda-forge", "bioconductor-purecn"),
            ),
            executable_checks=("Rscript",),
            r_package_checks=("PureCN",),
            model_or_reference_requirements=("interval coverage tables", "normal database or panel of normals", "VCF/panel resources when used"),
            smoke_commands=(("Rscript", "-e", "suppressPackageStartupMessages(library(PureCN)); cat(as.character(packageVersion('PureCN')))"),),
            references=("https://www.bioconductor.org/packages/release/bioc/html/PureCN.html",),
        ),
        ExternalToolSpec(
            key="bayescnv",
            title="BayesCNV",
            signal_family="copy number variation",
            method_keys=("bayescnv_targeted_panel_cnv",),
            runtime_kind="source_checkout_python",
            maturity="source_python_watchlist",
            auto_installable=True,
            install_strategy="Clone source repository and install into isolated JAX/numpyro environment if compatible.",
            conda_env="liquid_tool_bayescnv",
            source_url="https://github.com/Pillar-Biosciences-Inc/BayesCNV.git",
            source_dir="BayesCNV",
            install_commands=(
                ("git", "clone", "https://github.com/Pillar-Biosciences-Inc/BayesCNV.git", f"{root}/src/BayesCNV"),
                ("conda", "create", "-y", "-n", "liquid_tool_bayescnv", "python=3.11", "pip"),
                ("conda", "run", "--no-capture-output", "-n", "liquid_tool_bayescnv", "python", "-m", "pip", "install", "jax", "jaxlib", "numpyro"),
                ("conda", "run", "--no-capture-output", "-n", "liquid_tool_bayescnv", "python", "-m", "pip", "install", "-e", f"{root}/src/BayesCNV"),
            ),
            python_module_checks=("jax", "numpyro"),
            smoke_commands=(("python", "-c", "import jax, numpyro; print('jax', jax.__version__); print('numpyro', numpyro.__version__)"),),
            model_or_reference_requirements=("targeted-panel feature table", "validation design"),
            references=("https://github.com/Pillar-Biosciences-Inc/BayesCNV",),
        ),
        ExternalToolSpec(
            key="cfdna_uniflow",
            title="cfDNA UniFlow",
            signal_family="cfDNA WGS workflow",
            method_keys=("cfdna_uniflow_wgs_workflow",),
            runtime_kind="snakemake_workflow",
            maturity="formal_workflow_candidate",
            auto_installable=True,
            install_strategy="Clone Snakemake workflow and install Snakemake into isolated env.",
            conda_env="liquid_tool_uniflow",
            source_url="https://github.com/kircherlab/cfDNA-UniFlow.git",
            source_dir="cfDNA-UniFlow",
            install_commands=(
                ("git", "clone", "https://github.com/kircherlab/cfDNA-UniFlow.git", f"{root}/src/cfDNA-UniFlow"),
                ("conda", "create", "-y", "-n", "liquid_tool_uniflow", "python=3.11", "pip"),
                ("conda", "run", "--no-capture-output", "-n", "liquid_tool_uniflow", "python", "-m", "pip", "install", "snakemake"),
            ),
            executable_checks=("snakemake",),
            model_or_reference_requirements=("workflow config", "reference genome resources"),
            smoke_commands=(("snakemake", "--help"),),
            references=("https://github.com/kircherlab/cfDNA-UniFlow",),
        ),
        ExternalToolSpec(
            key="cfdnafe",
            title="cfDNAFE",
            signal_family="cfDNA fragmentomics",
            method_keys=("cfdnafe_multiomics_features",),
            runtime_kind="source_checkout_python",
            maturity="source_python_tool",
            auto_installable=True,
            install_strategy="Clone source repository; no PyPI package is available under cfDNAFE/cfdnafe.",
            source_url="https://github.com/Cuiwanxin1998/cfDNAFE.git",
            source_dir="cfDNAFE",
            install_commands=(("git", "clone", "https://github.com/Cuiwanxin1998/cfDNAFE.git", f"{root}/src/cfDNAFE"),),
            smoke_commands=(("python", "src/cfDNAFE.py"),),
            model_or_reference_requirements=("cfDNAFE-supported fragment/WGS/WGBS inputs", "genome annotation resources"),
            run_notes=("The original conda environment file is Linux/Python-3.7/R-heavy; on macOS the agent uses the source CLI where possible and reports unavailable subcommands explicitly.",),
            references=("https://github.com/Cuiwanxin1998/cfDNAFE",),
        ),
        ExternalToolSpec(
            key="cfdnaanalyzer",
            title="cfDNAanalyzer",
            signal_family="cfDNA fragmentomics",
            method_keys=("cfdnaanalyzer_feature_suite",),
            runtime_kind="source_workflow",
            maturity="source_workflow_tool",
            auto_installable=False,
            install_strategy="Requires project-specific shell/R/Python workflow setup from tutorial.",
            cannot_auto_install_reason="No stable package installer is registered; workflow setup needs reference resources and repository-specific configuration.",
            executable_checks=("bash", "Rscript"),
            model_or_reference_requirements=("BAM manifest", "reference resources", "feature-specific configuration"),
            references=("https://liymlab.github.io/cfDNAanalyzer/Tutorial/",),
        ),
        ExternalToolSpec(
            key="emit",
            title="EMIT",
            signal_family="cfDNA fragmentomics",
            method_keys=("emit_end_motif_transformer",),
            runtime_kind="source_checkout_python",
            maturity="source_python_research_tool",
            auto_installable=True,
            install_strategy="Clone source repository; execution uses existing torch/transformers or an isolated env if needed.",
            source_url="https://github.com/nglaz0v/EMIT.git",
            source_dir="EMIT",
            install_commands=(("git", "clone", "https://github.com/nglaz0v/EMIT.git", f"{root}/src/EMIT"),),
            python_module_checks=("torch", "transformers"),
            smoke_commands=(("python", "-c", "from pathlib import Path; print(Path('model/config.json').exists()); print(Path('model/pytorch_model.bin').exists())"),),
            model_or_reference_requirements=("EMIT-format end-motif data",),
            references=("https://github.com/nglaz0v/EMIT",),
        ),
        ExternalToolSpec(
            key="deepfrag",
            title="DeepFRAG",
            signal_family="cfDNA fragmentomics",
            method_keys=("deepfrag_fragmentomics_detection",),
            runtime_kind="source_checkout_model",
            maturity="source_watchlist_tool",
            auto_installable=True,
            install_strategy="Clone source repository; real execution requires supervised cohort labels and repository-specific environment.",
            source_url="https://github.com/andreykoch/DeepFRAG.git",
            source_dir="DeepFRAG",
            install_commands=(("git", "clone", "https://github.com/andreykoch/DeepFRAG.git", f"{root}/src/DeepFRAG"),),
            model_or_reference_requirements=("fragment-size tables", "case/control labels", "trained model resources"),
            references=("https://github.com/andreykoch/DeepFRAG",),
        ),
        ExternalToolSpec(
            key="finaletoolkit",
            title="FinaleToolkit",
            signal_family="cfDNA fragmentomics",
            method_keys=("finaletoolkit_fragmentomics",),
            runtime_kind="isolated_conda_python",
            maturity="formal_python_tool_candidate",
            auto_installable=True,
            install_strategy="Create isolated conda env because FinaleToolkit currently pulls numpy/pandas/scipy versions that conflict with the main kernel.",
            conda_env="liquid_tool_finaletoolkit",
            install_commands=(
                ("conda", "create", "-y", "-n", "liquid_tool_finaletoolkit", "python=3.12", "pip"),
                ("conda", "run", "--no-capture-output", "-n", "liquid_tool_finaletoolkit", "python", "-m", "pip", "install", "finaletoolkit==0.12.0"),
            ),
            executable_checks=("finaletoolkit",),
            python_module_checks=("finaletoolkit",),
            smoke_commands=(("finaletoolkit", "--help"),),
            model_or_reference_requirements=("paired-end BAM/CRAM or indexed fragment files",),
            references=("https://github.com/epifluidlab/FinaleToolkit",),
        ),
        ExternalToolSpec(
            key="cnvkit",
            title="CNVkit",
            signal_family="copy number variation",
            method_keys=("cnvkit_copy_number",),
            runtime_kind="isolated_conda_python",
            maturity="formal_python_tool_candidate",
            auto_installable=True,
            install_strategy="Create isolated conda env because CNVkit requires numpy>=2.2 while the main kernel currently uses numpy 1.26.",
            conda_env="liquid_tool_cnvkit",
            install_commands=(
                ("conda", "create", "-y", "-n", "liquid_tool_cnvkit", "python=3.12", "pip"),
                ("conda", "run", "--no-capture-output", "-n", "liquid_tool_cnvkit", "python", "-m", "pip", "install", "cnvkit==0.9.13"),
            ),
            executable_checks=("cnvkit.py",),
            python_module_checks=("cnvlib",),
            smoke_commands=(("cnvkit.py", "--help"),),
            model_or_reference_requirements=("BAM files", "reference FASTA", "target/off-target BED or WGS mode"),
            references=("https://cnvkit.readthedocs.io/",),
        ),
    )


def list_external_tool_specs() -> list[ExternalToolSpec]:
    return list(_tool_specs())


def get_external_tool_spec(key: str) -> ExternalToolSpec:
    normalised = key.lower().replace("_", "-")
    for spec in _tool_specs():
        aliases = {spec.key.lower(), spec.key.lower().replace("_", "-"), *[method_key.lower() for method_key in spec.method_keys]}
        if normalised in aliases or key.lower() in aliases:
            return spec
    raise KeyError(f"Unknown external tool: {key}")


def get_external_tool_spec_for_method(method_key: str) -> ExternalToolSpec | None:
    for spec in _tool_specs():
        if method_key in spec.method_keys:
            return spec
    return None


@lru_cache(maxsize=128)
def external_tool_status(key: str) -> ExternalToolStatus:
    spec = get_external_tool_spec(key)
    checks: list[ExternalToolCheck] = []

    if spec.conda_env:
        checks.append(
            ExternalToolCheck(
                name=spec.conda_env,
                kind="conda_env",
                available=_conda_env_exists(spec.conda_env),
                detail=f"conda env exists: {spec.conda_env}" if _conda_env_exists(spec.conda_env) else f"conda env missing: {spec.conda_env}",
            )
        )
    source_check = _check_source_dir(spec)
    if source_check is not None:
        checks.append(source_check)
    checks.extend(_check_executable(name, spec.conda_env if spec.conda_env else None) for name in spec.executable_checks)
    checks.extend(_check_python_module(name, spec.conda_env if spec.conda_env else None) for name in spec.python_module_checks)
    checks.extend(_check_r_package(name, spec.conda_env if spec.conda_env else None) for name in spec.r_package_checks)
    checks.extend(_check_model_resource(name) for name in spec.model_or_reference_requirements)
    if spec.cannot_auto_install_reason and not checks:
        checks.append(
            ExternalToolCheck(
                name="stable installer/executable",
                kind="unsupported",
                available=False,
                detail=spec.cannot_auto_install_reason,
            )
        )

    # Model/reference resources intentionally do not prevent the runtime from
    # being installed; they prevent data-specific real execution.
    runtime_checks = [item for item in checks if item.kind != "manual_resource"]
    missing = tuple(item.name for item in checks if not item.available)
    installed = bool(runtime_checks) and all(item.available for item in runtime_checks)
    ready = bool(checks) and all(item.available for item in checks)
    if spec.cannot_auto_install_reason:
        installed = installed and not missing
        ready = False

    return ExternalToolStatus(
        key=spec.key,
        title=spec.title,
        signal_family=spec.signal_family,
        runtime_kind=spec.runtime_kind,
        maturity=spec.maturity,
        auto_installable=spec.auto_installable,
        install_strategy=spec.install_strategy,
        ready=ready,
        installed=installed,
        checks=tuple(checks),
        missing=missing,
        install_commands=spec.install_commands,
        smoke_commands=spec.smoke_commands,
        cannot_auto_install_reason=spec.cannot_auto_install_reason,
        reimplementation_candidate=spec.reimplementation_candidate,
        compatibility_proxy_key=spec.compatibility_proxy_key,
        compatibility_proxy_api=spec.compatibility_proxy_api,
        compatibility_proxy_cli=spec.compatibility_proxy_cli,
        compatibility_proxy_scope=spec.compatibility_proxy_scope,
        run_notes=spec.run_notes,
        references=spec.references,
    )


def list_external_tool_statuses() -> list[ExternalToolStatus]:
    return [external_tool_status(spec.key) for spec in _tool_specs()]


def external_tool_bootstrap_keys(profile: str = "core") -> tuple[str, ...]:
    normalised = (profile or "core").strip().lower()
    if normalised == "core":
        return CORE_BOOTSTRAP_TOOL_KEYS
    if normalised == "all":
        return tuple(spec.key for spec in _tool_specs() if spec.auto_installable)
    raise ValueError("profile must be 'core' or 'all'")


def _run_command(command: tuple[str, ...], *, timeout: int = 1800, cwd: str | Path | None = None) -> dict[str, Any]:
    result = subprocess.run(command, check=False, capture_output=True, text=True, timeout=timeout, cwd=str(cwd) if cwd else None)
    return {
        "command": list(command),
        "returncode": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "cwd": str(cwd) if cwd else None,
    }


def install_external_tool(key: str, *, execute: bool = False, timeout: int = 1800) -> dict[str, Any]:
    spec = get_external_tool_spec(key)
    if not spec.auto_installable:
        return {
            "tool": spec.key,
            "executed": False,
            "installable": False,
            "reason": spec.cannot_auto_install_reason or "No automatic installer is registered.",
            "install_commands": [list(cmd) for cmd in spec.install_commands],
        }
    commands = [list(cmd) for cmd in spec.install_commands]
    if not execute:
        return {
            "tool": spec.key,
            "executed": False,
            "installable": True,
            "install_commands": commands,
            "note": "Pass execute=True or CLI --execute to run these commands.",
        }
    get_external_tools_root().mkdir(parents=True, exist_ok=True)
    (get_external_tools_root() / "src").mkdir(parents=True, exist_ok=True)
    results = []
    for command in spec.install_commands:
        if command and command[0] == "git" and "clone" in command:
            target = Path(command[-1]).expanduser()
            if target.exists():
                results.append({"command": list(command), "returncode": 0, "stdout": "", "stderr": f"source already exists: {target}"})
                continue
        if command and command[0] == "conda" and len(command) >= 5 and command[1] == "create" and "-n" in command:
            env_name = command[command.index("-n") + 1]
            if _conda_env_exists(env_name):
                results.append({"command": list(command), "returncode": 0, "stdout": "", "stderr": f"conda env already exists: {env_name}"})
                continue
        results.append(_run_command(command, timeout=timeout))
        if results[-1]["returncode"] != 0:
            break
    _conda_env_names.cache_clear()
    external_tool_status.cache_clear()
    return {
        "tool": spec.key,
        "executed": True,
        "installable": True,
        "results": results,
        "status_after": asdict(external_tool_status(spec.key)),
    }


def bootstrap_external_tools(
    *,
    profile: str = "core",
    execute: bool = False,
    timeout: int = 1800,
    smoke: bool = True,
) -> dict[str, Any]:
    keys = external_tool_bootstrap_keys(profile)
    installs = []
    smokes = []
    for key in keys:
        try:
            result = install_external_tool(key, execute=execute, timeout=timeout)
        except Exception as exc:
            result = {"tool": key, "executed": execute, "installable": False, "error": str(exc)}
        installs.append(result)
        if not execute or not smoke:
            continue
        try:
            status_payload = result.get("status_after") if isinstance(result, dict) else None
            installed = bool((status_payload or {}).get("installed"))
            spec = get_external_tool_spec(key)
            if installed and spec.smoke_commands:
                smokes.append(smoke_external_tool(key, timeout=min(timeout, 300)))
        except Exception as exc:
            smokes.append({"tool": key, "executed": False, "error": str(exc)})

    final_status = [asdict(external_tool_status(key)) for key in keys]
    return {
        "profile": profile,
        "execute": execute,
        "smoke": bool(smoke and execute),
        "tool_count": len(keys),
        "tools": list(keys),
        "install_results": installs,
        "smoke_results": smokes,
        "installed_count": sum(1 for item in final_status if item.get("installed")),
        "ready_count": sum(1 for item in final_status if item.get("ready")),
        "reimplementation_candidates": [item["key"] for item in final_status if item.get("reimplementation_candidate")],
        "final_status": final_status,
        "note": (
            "Dry run only. Add --execute to create isolated runtimes."
            if not execute
            else "Bootstrap completed. Users still do not need to activate these envs manually; Liquid Agent calls them through wrappers."
        ),
    }


def smoke_external_tool(key: str, *, timeout: int = 120) -> dict[str, Any]:
    spec = get_external_tool_spec(key)
    status = external_tool_status(spec.key)
    if not spec.smoke_commands:
        return {
            "tool": spec.key,
            "executed": False,
            "reason": "No smoke command is registered for this tool yet.",
            "status": asdict(status),
        }
    results = []
    cwd = get_external_tools_root() / "src" / spec.source_dir if spec.source_dir else None
    for command in spec.smoke_commands:
        run_command = command
        if spec.conda_env:
            if not _conda_env_exists(spec.conda_env):
                return {
                    "tool": spec.key,
                    "executed": False,
                    "reason": f"conda env missing: {spec.conda_env}",
                    "status": asdict(status),
                }
            run_command = ("conda", "run", "--no-capture-output", "-n", spec.conda_env, *command)
        results.append(_run_command(run_command, timeout=timeout, cwd=cwd if cwd and cwd.exists() else None))
    return {"tool": spec.key, "executed": True, "results": results, "status": asdict(external_tool_status(spec.key))}


def run_external_tool_command(key: str, args: tuple[str, ...], *, timeout: int = 3600) -> dict[str, Any]:
    spec = get_external_tool_spec(key)
    if not args:
        return smoke_external_tool(key, timeout=min(timeout, 120))
    status = external_tool_status(spec.key)
    if spec.conda_env and not _conda_env_exists(spec.conda_env):
        return {"tool": spec.key, "executed": False, "reason": f"conda env missing: {spec.conda_env}", "status": asdict(status)}
    command = args
    cwd = get_external_tools_root() / "src" / spec.source_dir if spec.source_dir else None
    if spec.conda_env:
        command = ("conda", "run", "--no-capture-output", "-n", spec.conda_env, *args)
    return {
        "tool": spec.key,
        "executed": True,
        "result": _run_command(command, timeout=timeout, cwd=cwd if cwd and cwd.exists() else None),
        "status": asdict(external_tool_status(spec.key)),
    }


def write_external_tool_status_report(output_dir: str | Path) -> dict[str, Any]:
    out_dir = Path(output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    statuses = [asdict(status) for status in list_external_tool_statuses()]
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "tools_root": str(get_external_tools_root()),
        "tools": statuses,
    }
    json_path = out_dir / "liquid_biopsy_external_tool_status.json"
    md_path = out_dir / "liquid_biopsy_external_tool_status.md"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = ["# Liquid-Biopsy External Tool Status", "", f"Tools root: `{get_external_tools_root()}`", ""]
    lines.append("| Tool | Family | Runtime | Auto-install | Reimplement? | Installed | Ready | Missing / reason |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for item in statuses:
        reason = item.get("cannot_auto_install_reason") or ", ".join(item.get("missing") or []) or "none"
        lines.append(
            f"| {item['title']} | {item['signal_family']} | {item['runtime_kind']} | {item['auto_installable']} | {item.get('reimplementation_candidate', False)} | {item['installed']} | {item['ready']} | {reason} |"
        )
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"summary_json": str(json_path), "summary_md": str(md_path), "tool_count": len(statuses)}
