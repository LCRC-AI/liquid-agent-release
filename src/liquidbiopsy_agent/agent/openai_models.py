"""Reviewed GPT catalog. Automatic selection never changes an explicitly pinned model."""

OPENAI_BASE_URL = "https://api.openai.com/v1"
CATALOG_REVIEWED_AT = "2026-10-04"
# Keep the reviewed default stable when adding optional model choices.
# Explicit pins remain untouched by resolve_model().
DEFAULT_GPT_MODEL = "gpt-6-luna"
MODEL_CHOICES = (
    {"model": "gpt-6.1-sol", "resolved_model": "gpt-6.1-sol", "label": "GPT-6.1 Sol"},
    {"model": "gpt-6-astra", "resolved_model": "gpt-6-astra", "label": "GPT-6 Astra"},
    {"model": "gpt-6-sol", "resolved_model": "gpt-6-sol", "label": "GPT-6 Sol"},
    {"model": "auto", "resolved_model": DEFAULT_GPT_MODEL, "label": "GPT-6 Luna"},
    {"model": "gpt-5.6-sol", "resolved_model": "gpt-5.6-sol", "label": "GPT-5.6 Sol"},
    {"model": "gpt-5.6-terra", "resolved_model": "gpt-5.6-terra", "label": "GPT-5.6 Terra"},
    {"model": "gpt-5.6-luna", "resolved_model": "gpt-5.6-luna", "label": "GPT-5.6 Luna"},
)
CATALOG_SOURCES = (
    "https://developers.openai.com/api/docs/models",
    "https://developers.openai.com/api/docs/pricing",
    "https://developers.openai.com/api/docs/guides/latest-model",
    "https://developers.openai.com/api/docs/models/gpt-6-luna",
    "https://developers.openai.com/api/docs/models/gpt-6-sol",
    "https://developers.openai.com/api/docs/models/gpt-6-astra",
    "https://developers.openai.com/api/docs/models/gpt-6.1-sol",
    "https://developers.openai.com/api/docs/models/gpt-5.6-luna",
    "https://developers.openai.com/api/docs/models/gpt-5.6-terra",
    "https://developers.openai.com/api/docs/models/gpt-5.6-sol",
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
