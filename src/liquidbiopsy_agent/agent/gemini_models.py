"""Reviewed Gemini model choices; billing belongs to the user's project.

Reviewed 2026-10-13 against Google's model, pricing and migration documentation:
https://ai.google.dev/gemini-api/docs/models
https://ai.google.dev/gemini-api/docs/pricing
https://ai.google.dev/gemini-api/docs/changelog

3.8 Flash remains the latest stable Flash. Offer the latest Pro, 3.1 Preview,
stable 3.6 Flash and the latest stable Flash-Lite, 3.5, as explicit alternatives.
Availability varies by project and provider capacity. All four support LOW
thinking and native function calls. Pro Preview requires paid API access.
Never choose an alternative automatically or replace a saved model pin.
"""

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
CATALOG_REVIEWED_AT = "2026-10-13"
MODEL_CHOICES = ({
    "provider": "gemini", "model": "gemini-3.1-pro-preview",
    "resolved_model": "gemini-3.1-pro-preview",
    "label": "Gemini 3.1 Pro Preview",
}, {
    "provider": "gemini", "model": DEFAULT_GEMINI_MODEL,
    "resolved_model": DEFAULT_GEMINI_MODEL,
    "label": "Gemini 3.8 Flash",
}, {
    "provider": "gemini", "model": "gemini-3.6-flash",
    "resolved_model": "gemini-3.6-flash",
    "label": "Gemini 3.6 Flash",
}, {
    "provider": "gemini", "model": "gemini-3.5-flash-lite",
    "resolved_model": "gemini-3.5-flash-lite",
    "label": "Gemini 3.5 Flash-Lite",
},)
GEMINI_NOTICE = (
    "API billing, quotas and availability depend on your Google project. "
    "Gemini 3.1 Pro Preview requires paid API access; model selection does not enable billing. "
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
