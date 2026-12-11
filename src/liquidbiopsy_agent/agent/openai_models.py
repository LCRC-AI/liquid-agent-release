"""Reviewed GPT catalog. Automatic selection never changes an explicitly pinned model."""

OPENAI_BASE_URL = "https://api.openai.com/v1"
CATALOG_REVIEWED_AT = "2026-11-28"
# Auto follows the owner's selected default. Explicit historical pins are never
# silently migrated to it when a model leaves the selectable catalog.
DEFAULT_GPT_MODEL = "gpt-6.1-terra"
MODEL_CHOICES = (
    {"model": "auto", "resolved_model": DEFAULT_GPT_MODEL, "label": "GPT-6.1 Terra"},
) + tuple(
    {"model": model, "resolved_model": model, "label": label}
    for model, label in (
        ("gpt-6.2-astra", "GPT-6.2 Astra"),
        ("gpt-6.2-sol", "GPT-6.2 Sol"),
        ("gpt-6-luna", "GPT-6 Luna"),
        ("gpt-6.2-astra-healthcare", "GPT-6.2 Astra Healthcare"),
        ("gpt-6.2-sol-healthcare", "GPT-6.2 Sol Healthcare"),
        ("gpt-6-astra-healthcare", "GPT-6 Astra Healthcare"),
        ("gpt-6.1-sol-healthcare", "GPT-6.1 Sol Healthcare"),
    )
)
CATALOG_SOURCES = (
    "https://developers.openai.com/api/docs/models",
    "https://developers.openai.com/api/docs/pricing",
    "https://developers.openai.com/api/docs/guides/latest-model",
    "https://developers.openai.com/api/docs/models/gpt-6-luna",
    "https://developers.openai.com/api/docs/models/gpt-6.2-astra",
    "https://developers.openai.com/api/docs/models/gpt-6.2-sol",
    "https://help.openai.com/en/articles/20001656-healthcare-model-configurations-in-the-openai-api",
    "https://developers.openai.com/api/docs/models/gpt-6.1-terra",
    "https://developers.openai.com/api/docs/changelog",
)


def is_retired_model(model: str) -> bool:
    import re

    return bool(re.match(r"gpt-5\.6(?:$|[-.])", str(model).strip().lower()))


def retired_model_notice(model: str) -> str:
    return (f"{str(model).strip()} is no longer selectable in LiquidBiopsy Agent. "
            "Your saved choice is preserved. Choose a current model explicitly to continue.")


def validate_model_selection(model: str, *, allow_retired: bool = False) -> str:
    import re

    selection = str(model or "auto").strip()
    if selection != "auto" and not re.fullmatch(r"gpt-[a-zA-Z0-9][a-zA-Z0-9._-]*", selection):
        raise ValueError("Choose auto or an OpenAI GPT model ID (gpt-*).")
    if is_retired_model(selection) and not allow_retired:
        raise ValueError(retired_model_notice(selection))
    return selection


def resolve_model(selection: str) -> str:
    selection = validate_model_selection(selection)
    return DEFAULT_GPT_MODEL if selection == "auto" else selection
