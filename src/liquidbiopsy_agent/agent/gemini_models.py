"""Reviewed Gemini testing choices; billing belongs to the user's project.

Reviewed 2026-09-09 against Google's model, pricing and migration documentation:
https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash
https://ai.google.dev/gemini-api/docs/pricing
https://ai.google.dev/gemini-api/docs/latest-model

3.8 Flash is the recommended free-tier-eligible text/tool model for this agent,
based on Google's capability guidance, not model-ID ordering or a local benchmark.
Keep the previously supported Flash-Lite selectable so saved pins remain intact.
"""

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
CATALOG_REVIEWED_AT = "2026-09-09"
MODEL_CHOICES = ({
    "provider": "gemini", "model": DEFAULT_GEMINI_MODEL,
    "resolved_model": DEFAULT_GEMINI_MODEL,
    "label": "Gemini 3.8 Flash (recommended testing)",
}, {
    "provider": "gemini", "model": "gemini-3.5-flash-lite",
    "resolved_model": "gemini-3.5-flash-lite",
    "label": "Gemini 3.5 Flash-Lite (testing)",
},)
TESTING_NOTICE = (
    "Free-tier eligible, not guaranteed free: billing and quotas depend on your Google project. "
    "For free-only testing, use a separate Free Tier project with billing disabled in Google AI Studio. "
    "Model selection cannot verify billing. Use public or synthetic data only; unpaid inputs and "
    "outputs may be used to improve Google products. Regional restrictions apply, including "
    "paid-service requirements for API clients in the EEA, Switzerland and UK. "
    "No automatic provider switch or paid upgrade."
)


def validate_model_selection(model: str) -> str:
    selection = str(model or DEFAULT_GEMINI_MODEL).strip()
    if selection == "auto":
        return DEFAULT_GEMINI_MODEL
    if selection not in {choice["model"] for choice in MODEL_CHOICES}:
        raise ValueError("Choose a reviewed Gemini testing model: " + ", ".join(choice["model"] for choice in MODEL_CHOICES) + ".")
    return selection
