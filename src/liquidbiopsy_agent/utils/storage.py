from __future__ import annotations

import os
import platform
import re
from pathlib import Path


DATA_ROOT_ENV = "LIQUID_BIOPSY_DATA_ROOT"
# Optional OS-specific env vars (fallbacks when LIQUID_BIOPSY_DATA_ROOT is not set).
DATA_ROOT_ENV_UBUNTU = "LIQUID_BIOPSY_DATA_ROOT_UBUNTU"
DATA_ROOT_ENV_MACOS = "LIQUID_BIOPSY_DATA_ROOT_MACOS"
DATA_ROOT_ENV_WINDOWS = "LIQUID_BIOPSY_DATA_ROOT_WINDOWS"

# Standard subdirectories under data root.
MODELS_DIR_NAME = "models"
EXPERIMENTS_DIR_NAME = "experiments"
VISUALISATION_DIR_NAME = "visualisation"
ANALYSIS_DIR_NAME = "analysis"
PREPROCESSING_DIR_NAME = "preprocessed"

MODELS_ROOT_ENV = "LIQUID_BIOPSY_MODELS_ROOT"
EXPERIMENTS_ROOT_ENV = "LIQUID_BIOPSY_EXPERIMENTS_ROOT"
VISUALISATION_ROOT_ENV = "LIQUID_BIOPSY_VISUALISATION_ROOT"
VISUALIZATION_ROOT_ENV = "LIQUID_BIOPSY_VISUALIZATION_ROOT"
ANALYSIS_ROOT_ENV = "LIQUID_BIOPSY_ANALYSIS_ROOT"
PREPROCESSING_ROOT_ENV = "LIQUID_BIOPSY_PREPROCESSING_ROOT"

# Current known top-level dataset folders under data root.
KNOWN_DATASET_DIRS = ("GSE243474", "TCGA-BRCA")

_PUBLIC_ACCESSION_RE = re.compile(
    r"^(?:"
    r"GSE|GSM|SRP|SRA|ERP|DRP|PRJNA|PRJEB|PRJDB|EGAS|EGAD|phs|"
    r"TCGA|CPTAC|TARGET|HCMI"
    r")[A-Za-z0-9_.-]*\d[A-Za-z0-9_.-]*$",
    re.IGNORECASE,
)
_DATASET_CONTAINER_NAMES = {
    "dataset",
    "datasets",
    "geo",
    "sra",
    "ena",
    "project",
    "projects",
    "public",
    "rawdata",
    "raw_data",
}
_DATASET_PAYLOAD_DIR_NAMES = {
    "suppl",
    "supplementary",
    "raw",
    "matrix",
    "metadata",
    "manifests",
    "landing_pages",
    "soft",
    "processed",
    "fastq",
    "ena_fastq",
}
_GENERATED_OUTPUT_DIR_NAMES = {
    "analysis",
    "assistant",
    "experiments",
    "features",
    "models",
    "preprocessed",
    "preprocessing",
    "qc",
    "reports",
    "runs",
    "visualisation",
    "visualization",
}


def _select_os_default_data_root() -> Path:
    system = platform.system()
    if system == "Windows":
        local_root = Path(os.getenv("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "liquidbiopsy_agent" / "liquid-agent-data"
    elif system == "Darwin":
        local_root = Path.home() / "Library" / "Application Support" / "liquidbiopsy_agent" / "liquid-agent-data"
    else:
        local_root = Path(os.getenv("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / "liquidbiopsy_agent" / "liquid-agent-data"
    return local_root


def _select_os_data_root_env() -> str | None:
    system = platform.system()
    if system == "Windows":
        return DATA_ROOT_ENV_WINDOWS
    if system == "Darwin":
        return DATA_ROOT_ENV_MACOS
    if system == "Linux":
        return DATA_ROOT_ENV_UBUNTU
    return None


def get_data_root() -> Path:
    """Return the canonical data root directory for the current OS."""
    raw_global = os.getenv(DATA_ROOT_ENV)
    if raw_global:
        return Path(raw_global).expanduser().resolve()

    os_env_name = _select_os_data_root_env()
    if os_env_name:
        raw_os = os.getenv(os_env_name)
        if raw_os:
            return Path(raw_os).expanduser().resolve()

    return _select_os_default_data_root().expanduser().resolve()


def ensure_within_data_root(path: Path, *, path_kind: str = "path") -> Path:
    """Validate that a path is inside the configured data root."""
    root = get_data_root()
    resolved = path.expanduser().resolve()
    try:
        resolved.relative_to(root)
    except ValueError as e:
        raise ValueError(
            f"{path_kind} must be inside data root '{root}', got '{resolved}'. "
            f"Set {DATA_ROOT_ENV} (or OS-specific env vars: "
            f"{DATA_ROOT_ENV_UBUNTU}/{DATA_ROOT_ENV_MACOS}/{DATA_ROOT_ENV_WINDOWS}) if the root is different. "
            f"Current expected dataset dirs under root: {', '.join(KNOWN_DATASET_DIRS)}."
        ) from e
    return resolved


def resolve_data_path(
    path_value: str | Path,
    *,
    path_kind: str = "path",
    must_exist: bool = False,
) -> Path:
    """Resolve a local data path.

    Relative paths are resolved under the configured data root.
    Absolute paths are treated as explicit local paths. The data root is a
    convenience default, not a restriction for the local desktop agent.
    """
    if path_value is None:
        raise ValueError(f"{path_kind} cannot be None")

    root = get_data_root()
    path = Path(path_value).expanduser()
    if path.is_absolute():
        resolved = path.resolve()
    else:
        resolved = (root / path).resolve()
    if must_exist and not resolved.exists():
        if path.is_absolute():
            raise FileNotFoundError(f"{path_kind} does not exist: {resolved}")
        raise FileNotFoundError(f"{path_kind} does not exist: {resolved} (resolved under data root '{root}')")
    return resolved


def _looks_like_public_accession(name: str) -> bool:
    return bool(_PUBLIC_ACCESSION_RE.match(str(name or "").strip()))


def _dataset_root_for_path_outside_data_root(path: Path) -> Path:
    if path.is_file():
        return path.parent.resolve()
    if path.name.lower() in _GENERATED_OUTPUT_DIR_NAMES | _DATASET_PAYLOAD_DIR_NAMES:
        return path.parent.resolve()
    return path.resolve()


def dataset_root_from_path(path_value: str | Path) -> Path:
    """Infer a safe dataset-level root for inputs and default outputs.

    Public liquid-biopsy data disks often use nested layouts such as
    ``datasets/geo/GSE186573/suppl``.  The root for scanning and generated
    outputs should be the accession/project directory, not the broad
    ``datasets`` container.  For arbitrary local folders outside the configured
    data root, keep outputs next to the selected folder instead of silently
    falling back to the global data root.
    """
    root = get_data_root()
    raw_path = Path(path_value).expanduser()
    resolved = raw_path.resolve() if raw_path.is_absolute() else (root / raw_path).resolve()
    for candidate in (resolved, *resolved.parents):
        if (candidate.name == "workspace" and candidate.parent.parent.name == "sources"
                and re.fullmatch(r"[0-9a-f]{64}", candidate.parent.parent.parent.name)
                and (candidate.parent.parent.parent / ".owner.json").is_file()):
            return candidate
    try:
        rel = resolved.relative_to(root)
    except ValueError:
        return _dataset_root_for_path_outside_data_root(resolved)
    if not rel.parts:
        return root

    parts = rel.parts
    for idx, part in enumerate(parts):
        if _looks_like_public_accession(part):
            return (root.joinpath(*parts[: idx + 1])).resolve()

    if len(parts) >= 3 and parts[0].lower() in _DATASET_CONTAINER_NAMES and parts[1].lower() in _DATASET_CONTAINER_NAMES:
        return (root / parts[0] / parts[1] / parts[2]).resolve()
    if len(parts) >= 2 and parts[0].lower() in _DATASET_CONTAINER_NAMES:
        return (root / parts[0] / parts[1]).resolve()

    if parts[-1].lower() in _DATASET_PAYLOAD_DIR_NAMES | _GENERATED_OUTPUT_DIR_NAMES and len(parts) >= 2:
        return (root.joinpath(*parts[:-1])).resolve()
    return (root / parts[0]).resolve()


def resolve_preferred_data_path(
    *,
    explicit: str | Path | None = None,
    env_names: tuple[str, ...] = (),
    default_path: str | Path,
    path_kind: str = "path",
    must_exist: bool = False,
) -> Path:
    """Resolve a path with precedence: explicit > env override > default."""
    default = Path(default_path).expanduser()
    owned_workspace = next((p for p in default.parents if p.name == "workspace"
                            and p.parent.parent.name == "sources"
                            and (p.parent.parent.parent / ".owner.json").is_file()), None)
    if owned_workspace is not None:
        # Global output overrides must not mix files from different chats.
        if explicit is not None:
            target = resolve_data_path(explicit, path_kind=path_kind, must_exist=must_exist)
            if not target.is_relative_to(owned_workspace):
                raise ValueError("Conversation outputs must stay inside the conversation workspace.")
            return target
        if must_exist and not default.exists():
            raise FileNotFoundError(f"{path_kind} does not exist: {default}")
        return default.resolve()
    if explicit is not None:
        return resolve_data_path(explicit, path_kind=path_kind, must_exist=must_exist)

    for env_name in env_names:
        raw = os.getenv(env_name)
        if raw:
            return resolve_data_path(raw, path_kind=path_kind, must_exist=must_exist)

    default = Path(default_path).expanduser()
    if default.is_absolute():
        resolved = default.resolve()
        if must_exist and not resolved.exists():
            raise FileNotFoundError(f"{path_kind} does not exist: {resolved}")
        return resolved
    return resolve_data_path(default, path_kind=path_kind, must_exist=must_exist)


def get_models_root(*, must_exist: bool = False) -> Path:
    """Return the canonical models root under the configured data root."""
    return resolve_preferred_data_path(
        env_names=(MODELS_ROOT_ENV,),
        default_path=MODELS_DIR_NAME,
        path_kind="models root",
        must_exist=must_exist,
    )


def get_experiments_root(
    dataset_root: str | Path | None = None,
    *,
    explicit: str | Path | None = None,
    must_exist: bool = False,
) -> Path:
    base_default = (
        dataset_root_from_path(dataset_root) / EXPERIMENTS_DIR_NAME
        if dataset_root is not None
        else get_data_root() / EXPERIMENTS_DIR_NAME
    )
    return resolve_preferred_data_path(
        explicit=explicit,
        env_names=(EXPERIMENTS_ROOT_ENV,),
        default_path=base_default,
        path_kind="experiments root",
        must_exist=must_exist,
    )


def get_visualisation_root(
    dataset_root: str | Path | None = None,
    *,
    explicit: str | Path | None = None,
    must_exist: bool = False,
) -> Path:
    base_default = (
        dataset_root_from_path(dataset_root) / VISUALISATION_DIR_NAME
        if dataset_root is not None
        else get_data_root() / VISUALISATION_DIR_NAME
    )
    return resolve_preferred_data_path(
        explicit=explicit,
        env_names=(VISUALISATION_ROOT_ENV, VISUALIZATION_ROOT_ENV),
        default_path=base_default,
        path_kind="visualisation root",
        must_exist=must_exist,
    )


def get_analysis_root(
    dataset_root: str | Path | None = None,
    *,
    explicit: str | Path | None = None,
    must_exist: bool = False,
) -> Path:
    base_default = (
        dataset_root_from_path(dataset_root) / ANALYSIS_DIR_NAME
        if dataset_root is not None
        else get_data_root() / ANALYSIS_DIR_NAME
    )
    return resolve_preferred_data_path(
        explicit=explicit,
        env_names=(ANALYSIS_ROOT_ENV,),
        default_path=base_default,
        path_kind="analysis root",
        must_exist=must_exist,
    )


def get_preprocessing_root(
    dataset_root: str | Path | None = None,
    *,
    explicit: str | Path | None = None,
    must_exist: bool = False,
) -> Path:
    base_default = (
        dataset_root_from_path(dataset_root) / PREPROCESSING_DIR_NAME
        if dataset_root is not None
        else get_data_root() / PREPROCESSING_DIR_NAME
    )
    return resolve_preferred_data_path(
        explicit=explicit,
        env_names=(PREPROCESSING_ROOT_ENV,),
        default_path=base_default,
        path_kind="preprocessing root",
        must_exist=must_exist,
    )
