"""Reviewed Ollama downloads for macOS, Windows and Linux.

Parameter counts describe total size, never just MoE active parameters.
"""
from __future__ import annotations

from copy import deepcopy


def _preset(identifier: str, model: str, name: str, parameters_b: float, *,
            ollama_tag: str,
            options: dict | None = None, recipe: str = "", note: str = "",
            max_context: int = 262144, context_tokens: int = 65536,
            reviewed_on: str = "2026-10-10", min_ollama_version: str = "",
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
        "estimate_context_tokens": context_tokens,
        "context_tokens": context_tokens, "max_context": max_context, "max_output_tokens": 8192,
        "timeout_seconds": 900, "request_options": options or {},
        # OpenAI-compatible template options belong to external profiles,
        # not Ollama's /v1 implementation. Engine-native sampling is registered
        # on the managed Ollama alias instead.
        "ollama_request_options": {key: value for key, value in (options or {}).items()
                                   if key in {"temperature", "top_p"}},
        "ollama_parameters": ollama_parameters or {},
        "model_card": card, "runtime_recipe": recipe or "https://ollama.com/library/" + ollama_tag,
        "min_ollama_version": min_ollama_version,
        "reviewed_on": reviewed_on, "note": note or (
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
    # November additions stay within the October desktop/workstation size range.
    # Weight estimates include bundled projectors and draft layers. Ministral
    # uses full attention, so budget for its KV cache at the configured context.
    *(_preset(f"local-ministral3-{size}b", f"mistralai/Ministral-3-{size}B-Instruct-2512",
              f"Ministral 3 {size}B Instruct", total_params,
              ollama_tag=f"ministral-3:{size}b-instruct-2512-q4_K_M",
              weights_gib=weights, working_gib=working, context_tokens=context,
              options={"temperature": 0.05}, reviewed_on="2026-11-28")
      for size, total_params, weights, working, context in (
          (3, 3.85, 2.8, 8.0, 32768),
          (8, 8.92, 5.7, 17, 65536),
          (14, 13.95, 8.5, 22, 65536),
      )),
    _preset("local-mimo-v26-distill-9b", "XiaomiMiMo/MiMo-V2.6-Distill-Qwen-9B",
            "MiMo V2.6 Distill Qwen 9B", 9.41, ollama_tag="mimo-v2.6:9b-q4_K_M",
            weights_gib=6.2, working_gib=13, options={"temperature": 0.6, "top_p": 0.95},
            min_ollama_version="0.40.15", reviewed_on="2026-11-28"),
    _preset("local-inkling2-mini", "thinkingmachines/Inkling-2-Mini", "Inkling 2 Mini", 26.4,
            ollama_tag="inkling-2-mini:26b-a5b-iq4_NL", max_context=1048576,
            weights_gib=17.8, working_gib=32,
            min_ollama_version="0.40.18", reviewed_on="2026-11-28"),
    _preset("local-lfm3-omni-2b", "LiquidAI/LFM3-Omni-2B", "LFM3 Omni 2B", 2.17,
            ollama_tag="lfm3-omni:2b-q4_K_M", max_context=128000,
            weights_gib=2.0, working_gib=5.5, options={"temperature": 0.0},
            min_ollama_version="0.40.13", reviewed_on="2026-11-28"),
    *(_preset(f"local-bonsai2-{size}b", f"prism-ml/Ternary-Bonsai-2-{size}B-gguf",
              f"Ternary Bonsai 2 {size}B", total_params, ollama_tag=f"bonsai-2:{size}b-q2_0",
              weights_gib=weights, working_gib=working, min_ollama_version="0.40.6",
              options={"temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0,
                       "presence_penalty": 1.0, "repetition_penalty": 1.0},
              reviewed_on="2026-11-28")
      for size, total_params, weights, working in (
          (4, 4.54, 1.5, 7),
          (9, 9.41, 3.0, 11),
      )),
)


def connection_presets() -> list[dict]:
    """Return independent mutable rows, avoiding shared request-option changes."""
    return deepcopy(list(CONNECTION_PRESETS))


def connection_preset(identifier: str) -> dict | None:
    return next((deepcopy(row) for row in CONNECTION_PRESETS if row["id"] == identifier), None)


def preset_for_tag(tag: str) -> dict | None:
    return next((deepcopy(row) for row in CONNECTION_PRESETS if row["model"] == tag), None)


def managed_parameters(spec: dict) -> float:
    return {"qwen3.5:4b": 4.0, "qwen3.5:9b": 9.0,
            "qwen3.8:27b": 27.0, "muse-glimmer:30b-q4_K_M": 30.0}[spec["model"]]
