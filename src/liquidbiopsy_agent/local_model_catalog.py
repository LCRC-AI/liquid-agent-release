"""Reviewed Ollama downloads for macOS, Windows and Linux.

Parameter counts describe total size, never just MoE active parameters.
"""
from __future__ import annotations

from copy import deepcopy


def _preset(identifier: str, model: str, name: str, parameters_b: float, *,
            ollama_tag: str,
            options: dict | None = None, recipe: str = "", note: str = "",
            max_context: int = 262144,
            weights_gib: float = 0, working_gib: float = 0,
            ollama_parameters: dict | None = None) -> dict:
    card = "https://huggingface.co/" + model
    return {
        "id": identifier, "model": ollama_tag, "hf_model": model,
        "display_name": name, "parameters_b": parameters_b,
        "setup_mode": "install", "vision": True,
        "runtime": "ollama",
        "expanded_managed": True, "accepts_external_profile": True,
        "weights_gib": weights_gib, "working_gib": working_gib,
        "estimate_context_tokens": 65536,
        "context_tokens": 65536, "max_context": max_context, "max_output_tokens": 8192,
        "timeout_seconds": 900, "request_options": options or {},
        # OpenAI-compatible template options belong to external profiles,
        # not Ollama's /v1 implementation. Engine-native sampling is registered
        # on the managed Ollama alias instead.
        "ollama_request_options": {key: value for key, value in (options or {}).items()
                                   if key in {"temperature", "top_p"}},
        "ollama_parameters": ollama_parameters or {},
        "model_card": card, "runtime_recipe": recipe or card,
        "reviewed_on": "2026-10-10", "note": note or (
            "Download model files without loading the model. Selection checks the local runtime and available memory; "
            "image and long-task quality require separate inference validation."
        ),
    }


_GEMMA_OPTIONS = {
    "temperature": 1.0, "top_p": 0.95, "top_k": 64,
    "chat_template_kwargs": {"enable_thinking": True},
}

CONNECTION_PRESETS = (
    _preset("local-gemma4-e2b", "google/gemma-4-E2B-it", "Gemma 4 E2B", 5.1,
            options=_GEMMA_OPTIONS, max_context=131072, ollama_tag="gemma4:e2b-it-q4_K_M",
            weights_gib=4, working_gib=11, ollama_parameters={"top_k": 64}),
    _preset("local-gemma4-e4b", "google/gemma-4-E4B-it", "Gemma 4 E4B", 8.0,
            options=_GEMMA_OPTIONS, max_context=131072, ollama_tag="gemma4:e4b-it-q4_K_M",
            weights_gib=6, working_gib=14, ollama_parameters={"top_k": 64}),
    _preset("local-gemma4-12b", "google/gemma-4-12B-it", "Gemma 4 12B", 11.95,
            options=_GEMMA_OPTIONS, ollama_tag="gemma4:12b-it-q4_K_M",
            weights_gib=9, working_gib=20, ollama_parameters={"top_k": 64}),
    _preset("local-gemma4-26b-a4b", "google/gemma-4-26B-A4B-it", "Gemma 4 26B-A4B", 25.2,
            options=_GEMMA_OPTIONS, ollama_tag="gemma4:26b-a4b-it-q4_K_M",
            weights_gib=16, working_gib=26, ollama_parameters={"top_k": 64}),
    _preset("local-gemma4-31b", "google/gemma-4-31B-it", "Gemma 4 31B", 30.7,
            options=_GEMMA_OPTIONS, ollama_tag="gemma4:31b-it-q4_K_M",
            weights_gib=21, working_gib=36, ollama_parameters={"top_k": 64}),
    _preset("local-qwen36-35b-a3b", "Qwen/Qwen3.6-35B-A3B", "Qwen 3.6 35B-A3B", 35.0,
            options={"temperature": 1.0, "top_p": 0.95, "top_k": 20,
                     "presence_penalty": 1.5,
                     "chat_template_kwargs": {"enable_thinking": True, "preserve_thinking": True}},
            ollama_tag="qwen3.6:35b-a3b-q4_K_M", weights_gib=24, working_gib=36,
            ollama_parameters={"top_k": 20, "presence_penalty": 1.5}),
    _preset("local-nemotron3-nano-omni", "nvidia/Nemotron-3-Nano-Omni-30B-A3B-Reasoning-BF16",
            "Nemotron 3 Nano Omni 30B-A3B", 31.0,
            options={"temperature": 0.6, "top_p": 0.95,
                     "chat_template_kwargs": {"enable_thinking": True, "reasoning_budget": 4096}},
            ollama_tag="nemotron3:33b-q4_K_M", weights_gib=25, working_gib=38),
)


def connection_presets() -> list[dict]:
    """Return independent mutable rows, avoiding shared request-option changes."""
    return deepcopy(list(CONNECTION_PRESETS))


def connection_preset(identifier: str) -> dict | None:
    return next((row for row in connection_presets() if row["id"] == identifier), None)


def managed_parameters(spec: dict) -> float:
    return {"qwen3.5:4b": 4.0, "qwen3.5:9b": 9.0,
            "qwen3.8:27b": 27.0, "muse-glimmer:30b-q4_K_M": 30.0}[spec["model"]]
