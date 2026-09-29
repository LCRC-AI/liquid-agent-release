---
name: local-model-setup
description: Help install, size, select and verify local language models for liquid-biopsy tasks without changing cloud credentials.
metadata:
  title: Local Model Setup
  skill_id: local-model-setup
  tier: shared
  parent: liquid-biopsy-analysis
  source_type: default_skill
  updated_at: "2026-09-23"
---

# Local Model Setup

Use for local inference setup, hardware fit, model switching and deployment troubleshooting. It does not select scientific workflows or grant shell/network tools. Before any model exists, the installer follows the deterministic hardware planner in `liquidbiopsy_agent.local_setup`; bootstrapping must never require a cloud key or an LLM.

1. Obtain OS, architecture, RAM, currently available GPU memory and a user-chosen absolute storage location with `liquid-agent local-models hardware` and `setup --models-dir <directory> --dry-run`. Reserve memory for the scientific workload. Each requested model needs an independent capacity check; a mixture-of-experts model's total weights, not only active parameters, determine storage/memory needs.
2. Prefer Ollama for reviewed model tags. Explicit Hugging Face repository IDs without a reviewed Ollama mapping route to the official Transformers server. Inspect the pinned model card/config and file sizes; do not execute scraped model-card code or silently enable `trust_remote_code`. Device-specific kernels, unsupported quantization and custom-code models need a separately reviewed official local server recipe. That server connects via the same compatible profile API.
3. Show the installation plan, chosen runtime, immutable HF revision, capacity estimates, missing information and skip reasons. Unknown memory requirements require an explicit estimate before downloading. Capacity estimates are not a guarantee of load success or scientific reasoning quality. Do not replace an unavailable model with a different model or cloud provider.
4. Installation is opt-in. Store weights in the specified directory, scientific dependencies in the user's chosen environment, and the optional HF dependencies in that selected Python environment. Keep existing model pins, keys, datasets, tasks and skill overlays intact. A named profile enables multiple local models without simultaneous loading requirements.
5. Screen the supported catalog using official model cards: require multimodal/multiple-image input, conversation, long-horizon/long-context operation and tool use. Keep Qwen3.5 4B/9B, Qwen3.8 27B and Muse Glimmer 30B; the old text-only Qwen3 GGUF menu is retired. This is documentary screening, not real-model verification; do not introduce a mandatory acceptance gate or alter existing profiles. Keep the existing small tool/result probe. On the target hardware, separately test two/four images, multi-turn follow-up, dependent tools, cancellation, compaction, a short task and a staged long scientific task. Use `docs/development/local-model-handoff.md` (including the existing Muse instructions) for all handoff evidence.
6. Explain the boundary precisely: managed Ollama disables cloud; the managed HF server starts offline with telemetry disabled; HTTP clients ignore proxy environment variables and do not follow redirects. This is not proof of zero network activity by the whole application. For sensitive deployments, predownload assets, restrict OS egress, and verify with network observation. Literature retrieval and other explicitly networked tools need separate controls.

Reviewed optional model: `meta-models/Muse-Glimmer-30B` maps to Ollama `muse-glimmer:30b-q4_K_M`, including its vision projector. Use `configs/local-models-muse.json` for a named `muse` profile. At 64K context, setup estimates 17 GiB of files and 22 GiB working memory; 16GB machines are skipped. The 64K context reserves space for the full scientific tool catalog, workspace, images and 8K reasoning/output budget. A sufficiently free 32GB device is only a capacity candidate. Stable Ollama 0.32.7+ is required before download. Explicit HF revisions or `runtime: transformers` keep the original, much larger BF16 checkpoint. Do not substitute the 3B assistant/drafter, advertise real-model validation based on simulations, or change automatic recommendations simply because this option exists.

See `docs/guides/local-models.md` and `docs/development/local-model-handoff.md` for installation and acceptance procedures. Never record private keys in reports, terminal output or project files.
