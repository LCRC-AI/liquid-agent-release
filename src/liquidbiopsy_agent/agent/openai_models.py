"""Reviewed GPT catalog. Automatic selection never changes an explicitly pinned model."""

OPENAI_BASE_URL = "https://api.openai.com/v1"
CATALOG_REVIEWED_AT = "2026-09-24"
# Auto follows the least expensive suitable text/tool-capable tier in the newest
# reviewed GPT generation. Explicit pins remain untouched by resolve_model().
DEFAULT_GPT_MODEL = "gpt-6-luna"
MODEL_CHOICES = (
    {"model": "auto", "resolved_model": DEFAULT_GPT_MODEL, "label": "GPT-6 Luna (auto)"},
    {"model": "gpt-6-sol", "resolved_model": "gpt-6-sol", "label": "GPT-6 Sol"},
    {"model": "gpt-6-astra", "resolved_model": "gpt-6-astra", "label": "GPT-6 Astra"},
)
CATALOG_SOURCES = (
    "https://developers.openai.com/api/docs/models",
    "https://developers.openai.com/api/docs/pricing",
    "https://developers.openai.com/api/docs/guides/latest-model",
    "https://developers.openai.com/api/docs/models/gpt-6-luna",
    "https://developers.openai.com/api/docs/models/gpt-6-sol",
    "https://developers.openai.com/api/docs/models/gpt-6-astra",
    "https://developers.openai.com/api/docs/changelog",
)


def validate_model_selection(model: str) -> str:
    import re

    selection = str(model or "auto").strip()
    if selection != "auto" and not re.fullmatch(r"gpt-[a-zA-Z0-9][a-zA-Z0-9._-]*", selection):
        raise ValueError("Choose auto or an OpenAI GPT model ID (gpt-*).")
    return selection


def resolve_model(selection: str) -> str:
    selection = validate_model_selection(selection)
    return DEFAULT_GPT_MODEL if selection == "auto" else selection
