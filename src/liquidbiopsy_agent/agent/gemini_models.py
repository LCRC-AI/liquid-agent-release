"""Reviewed Gemini model choices; billing belongs to the user's project.

Reviewed 2026-11-28 against the Gemini Developer API documentation:
https://aistudio.google.com/docs/changelog
https://aistudio.google.com/docs/deprecations
https://aistudio.google.com/docs/pricing

All listed models support native function calls and LOW thinking.
Keep the default and explicit pins independent of catalog display order.
"""

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
ARGON_MODEL = "gemini-4-argon"
CATALOG_REVIEWED_AT = "2026-11-28"
MODEL_CHOICES = tuple(
    {"provider": "gemini", "model": model, "resolved_model": model, "label": label}
    for model, label in (
        ("gemini-4-carbon", "Gemini 4 Carbon"),
        ("gemini-4-neon", "Gemini 4 Neon"),
        ("gemini-4-hydrogen", "Gemini 4 Hydrogen"),
        (ARGON_MODEL, "Gemini 4 Argon"),
        ("gemini-3.1-pro-preview", "Gemini 3.1 Pro Preview"),
        (DEFAULT_GEMINI_MODEL, "Gemini 3.8 Flash"),
        ("gemini-3.6-flash", "Gemini 3.6 Flash"),
        ("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite"),
    )
)
GEMINI_NOTICE = (
    "API billing, quotas and availability depend on your Google project. "
    "Gemini 4 Carbon, Neon, Argon and Gemini 3.1 Pro Preview require paid API access. "
    "Selecting a model does not enable billing. "
    "Unpaid inputs and outputs may be used to improve Google products. Regional restrictions apply, including "
    "paid-service requirements for API clients in the EEA, Switzerland and UK. "
    "No automatic provider switch or paid upgrade."
)


def validate_model_selection(model: str) -> str:
    selection = str(model or DEFAULT_GEMINI_MODEL).strip()
    if selection == "auto":
        return DEFAULT_GEMINI_MODEL
    if selection not in {choice["model"] for choice in MODEL_CHOICES}:
        raise ValueError("Choose a reviewed Gemini model: " + ", ".join(choice["model"] for choice in MODEL_CHOICES) + ".")
    return selection
