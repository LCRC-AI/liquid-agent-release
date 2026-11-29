<a id="english"></a>

[English](#english) | [简体中文](#chinese)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/images/liquid-agent-lockup-dark.svg" />
    <img src="assets/images/liquid-agent-lockup-light.svg" alt="LIQUID-Agent" width="580" />
  </picture>
</p>

# LIQUID-Agent

<p align="center">
  <a href="frontend/public/assets/liquid-agent-demo.gif?v=20260916-borderless">
    <img src="frontend/public/assets/liquid-agent-demo.gif?v=20260916-borderless" alt="LIQUID-Agent real-data demo: analysis plans, mapped figure questions, two-image follow-ups, skill review and linked-task reports" width="1280" />
  </a>
</p>

LiquidBiopsy Agent is a local-first, agent-oriented liquid-biopsy workflow system. The user-facing experience is npm/Node based, while the Python package remains the analysis kernel for preprocessing, encoding, analysis, visualization, reporting, and professional skill memory.

[Project repository](https://github.com/LCRC-AI/liquid-agent-release) ·
[Public portal and documentation](https://lcrc-ai.github.io/liquid-agent-wiki/)

It currently focuses on:

- blood-signal preprocessing for interval, alignment, and variant inputs
- blood-signal encoding across cfChIP, cfMeDIP/MeDIP, LPWGS/ULPWGS, and variant tables
- cfDNA downstream analysis and visualization
- raw-signal cfDNA visualization and numeric summaries
- explicit assay-table quantification and QC for dPCR, CTC enumeration, cfRNA,
  small RNA, protein/metabolite abundance, EV cargo and methylation beta values;
  separately requested independent-group RNA contrasts use PyDESeq2
- method/tool advice for mature and research-tracked fragmentomics, methylation, copy-number, variant, cfRNA, small-RNA, CTC-table, and plasma-proteomics workflows
- metadata and label-aware planning, grouped summaries, and exploratory supervised modeling when labels are usable
- a professional skill library for liquid-biopsy, genetics, genomics, and cancer-research knowledge
- an npm-native terminal shell with assistant, blood, and chat modes
- a local browser UI for dataset-scoped conversations, task execution, and result inspection
- [linked tasks and quiet multi-level memory](docs/guides/linked-tasks-and-memory.md): select multiple conversations, review their handoffs together, and let the agent carry versioned task context and explicit user preferences across sessions without a separate memory-management screen

## V0.2 and current capabilities

[V0.2 technical release notes](docs/releases/v0.2.md) list the scientific methods, continuing memory and behavior learning, figure/export changes, and model updates. The [V0.1 history](docs/releases/v0.1.md) keeps its original scope and defaults.

Use [available capabilities and research subsets](docs/reference/capability-status.md) for the implemented scope and short input-review reminders.

V0.2 includes 44 maintained scientific skills and fourteen configured research routes across thirteen workstreams. The 62-entry method catalog includes guidance and external methods; it is not 62 installed execution engines. See [upgraded methods](docs/guides/upgraded-methods.md), [input contracts](docs/reference/upgrade-method-contracts.md) and [validation scope](docs/reference/research-validation.md) for the actual routes, resources and limits.

The portal stays English-only. Workbench and Docs default to English, retain an explicitly selected Chinese option while portal visits preserve that preference, and never tell the LLM to change its response language because of the interface locale.

For the current feature map and dated evidence, see [Current state and validation](docs/reference/current-state.md). It covers image/region questions, linked tasks, reviewed skill learning, quiet user/task memory, cloud/local models, frozen prediction studies, and platform-specific limits. Historical screenshots show real captured operations; their old labels and model names are not the current menu.

See the [capability matrix](docs/reference/capability-matrix.md) for supported
inputs, scientific tasks and prerequisites, and the
[illustrated workspace walkthrough](docs/getting-started/workspace-walkthrough.md)
for image/region questions, linked tasks, reviewed skill learning and task memory.
Historical screenshots show actual captured operations; their earlier labels and
model names may differ from the current menu. Successful installation or a short
local-model chat does not establish support for a complete scientific workflow.

## Current Product Shape

- [Local behavior learning](docs/guides/behavior-learning.md) supplies conditional advisory experience, with pause, inspect, forget and user-controlled package sharing.
- [Scientific figures and export](docs/guides/scientific-figure-style.md) preserve stored numerical meaning and offer PNG/SVG/PDF at 300/600/900 DPI.
- [OpenAI runtime setup](docs/getting-started/installation.md#openai-conversation-runtime) covers the required executable and configuration.

- `liquid-agent` is the primary user command. It opens the local Web workspace in your browser. Use `liquid-agent cli` for the terminal shell.
- Python is still the computational core. Internal source installs use the npm launcher and captured Python environment; the macOS early-access package bundles the compiled kernel and complete Web + CLI runtime, without requiring developer Python or Node installations.
- `liquid-agent web` opens the local Web workspace directly. The separately hosted public portal provides project information and Docs; its **Try it** button opens the early-access installation and waitlist page.
- `liquid-agent wiki` (also `liquid-agt wiki` or `liq wiki`) opens the separately hosted public homepage and Docs. Inside the CLI, type `wiki` or `/wiki`; the CLI stays available.
- `liquid-agent client` starts the local Web agent client directly at `/#/agent`.
- `liquid-web`, `liquid-portal`, `liquid-client`, and `liquidbiopsy-agent` are npm compatibility aliases. The old Python-installed console scripts have been retired.
- Optional [local language models](docs/guides/local-models.md): hardware-aware Ollama setup, explicit compatible Hugging Face profiles, multiple named profiles, and shared CLI/Web tools. Constrained contexts discover complete scientific configuration contracts on demand, without changing stored budgets or execution authorization.
- OpenAI GPT remains the default online LLM backend. `auto` uses `gpt-6.1-terra`. The Web and CLI also offer GPT-6.2 and Gemini 4. See the [cloud model guide](docs/guides/openai-configuration.md) for model IDs and billing requirements. GPT-5.6 is removed from the current menu. Historical GPT-5.6 pins retain their IDs but block requests until manual reselection; other supported pins and conversation history remain unchanged. API errors are reported without switching providers.

## Documentation

**Real-data walkthrough:** [GSE174302, API-backed screenshots and operations](docs/getting-started/workspace-walkthrough.md).

Open **Docs** on the [public homepage](https://lcrc-ai.github.io/liquid-agent-wiki/)
for the searchable, multi-page English/Chinese documentation. Start with
[installation](docs/getting-started/installation.md) and
[your first analysis](docs/getting-started/quickstart.md). The sources remain
bilingual in [`docs/`](docs/); the website displays one language at a time.


If you do not know what to ask the shell first, start here:

- **Prompt examples:** [`docs/getting-started/natural-language-examples.md`](docs/getting-started/natural-language-examples.md)
- **Tested workflows with screenshots and real output figures:** [User tutorials](docs/getting-started/tested-workflows.md), with [current input and validation scope](docs/reference/capability-status.md).

Key entry points:

- docs site source: [`docs/`](docs/)
- docs config: [`mkdocs.yml`](mkdocs.yml)
- natural-language prompt examples: [`docs/getting-started/natural-language-examples.md`](docs/getting-started/natural-language-examples.md)
- capability matrix: [`docs/reference/capability-matrix.md`](docs/reference/capability-matrix.md)
- component and method reference: [`docs/reference/components-and-methods.md`](docs/reference/components-and-methods.md)
- liquid-biopsy method advisor: [`docs/reference/liquid-biopsy-methods.md`](docs/reference/liquid-biopsy-methods.md)
- public liquid-biopsy dataset inventory: [`docs/reference/public-liquid-biopsy-datasets.md`](docs/reference/public-liquid-biopsy-datasets.md)
- metadata and label-aware planning: [`docs/guides/metadata-label-aware-planning.md`](docs/guides/metadata-label-aware-planning.md)
- professional skill library: [`docs/guides/professional-skills.md`](docs/guides/professional-skills.md)
- skill catalog, selection cues and manual use: [`docs/reference/skill-catalog.md`](docs/reference/skill-catalog.md)
- local-data / external-model boundary: [`docs/guides/local-data-privacy.md`](docs/guides/local-data-privacy.md)
- assay-table contracts and scientific limits: [`docs/guides/assay-tables.md`](docs/guides/assay-tables.md)
- fixed training/validation prediction studies and paired comparisons: [`docs/guides/prediction-studies.md`](docs/guides/prediction-studies.md)

## Highlights

- code-only repository: datasets, checkpoints, and run artifacts live outside git under one data root
- Codex conversation loop: context-aware tool selection shared by CLI and Web, with LangGraph retained for bounded scientific execution and recovery
- source-aware joint analysis: one selected folder remains one visible source, while the analysis kernel can inspect its subsets; users can also attach/remove multiple explicit sources
- npm-owned terminal shell: `liquid-agent cli` launches a richer top-level shell with LLM control, session state, and a Node-rendered banner
- public website: an English-only portal and bilingual Docs for visitors before installation; **Try it** links to early-access installation and the waitlist. Local `liquid-agent web` opens the agent workspace directly.
- browser agent console: `liquid-agent client` opens dataset workspaces, source management, conversations, run controls, result previews, and local UI persistence directly
- colour themes: choose Soft sage, Soft rose, Light blue, or Warm stone in the workspace header; the browser remembers the palette without changing the layout, analysis behaviour, or scientific figure colours
- Web interface language: select English or Simplified Chinese in the workspace header; the choice is remembered without reloading or interrupting a run. CLI remains English. The public portal stays English. Conversations, scientific reports, identifiers, commands, and skill documents retain their original content; see [language settings](docs/getting-started/web-ui.md#interface-language).
- browser method advice: after a source is attached, the Web agent console can write a method-advice report and refresh the artifact list from the same assistant backend
- markdown-first Results: run reports consolidate readable findings, key tables, and embedded static figures; backend JSON/TXT/HTML artifacts are hidden from the default user view unless they are needed for audit or follow-up
- public portal: Home, Explore and Our story introduce the project; detailed installation, scientific methods and usage guides are available in Docs
- hierarchical professional skills: maintained packages under `skills/orchestration/`, `skills/shared/`, and `skills/assays/`; GPT selects full guidance and references as needed, rather than following a fixed pipeline
- reviewed skill learning: a peer reflection skill judges reusable feedback and drafts private red/green revisions; users accept or reject each change in Web or CLI before it becomes active
- image conversations: explicitly attach up to four images with text through the Web file chooser, paste or drop, or use `/image` in the CLI; [image and result follow-ups](docs/guides/images-and-result-actions.md) explain scope and limits
- local-data privacy gateway: GPT requests local analysis and receives aggregate evidence, not raw records or table/report previews; full tables and figures are embedded locally for the user
- private skill memory: user-learned notes and preferences use `skills/` under the selected personal-information directory, independent of the data disk; inspect the location with `liquid-agent skills root`
- evidence lookup: bounded Europe PMC searches return dated publication metadata and abstracts, with explicit reading limits and citations
- conversation ownership: new chats do not inherit another chat's results; Trash, restore, and permanent deletion operate on the conversation's own plans, results, uploads, and checkpoints, never the original dataset
- npm skill commands: `liquid-agent skills ingest`, `liquid-agent skills remember`, and `liquid-agent skills preference` expose literature, expert-practice, and personal-preference learning without opening the shell
- preprocessing is a first-class liquid-biopsy function block
- standard cfDNA downstream tasks can consume preprocessing-derived `region_signal`, `arm_burden`, and `segments`
- standard cfDNA downstream tasks can also consume supplied processed CNV, methylation, EPIC-like, or generic signal matrices
- metadata/label-aware planning detects CSV/TSV/XLSX/Parquet/JSON/JSONL tables, selects sample and label columns, chooses unsupervised/grouped/supervised exploratory mode, and documents that choice in reports
- raw-signal cfDNA suites exist alongside standard feature-space suites
- raw-signal visualization can write PNG/CSV outputs and may generate Plotly HTML files when Plotly is installed; the current Web Results panel intentionally lists markdown reports, key tables, JSON audit summaries, and static figures while filtering HTML by default to avoid cached external pages
- browser-track raw-signal analysis can compare track distributions, chromosome summaries, representative density profiles, and focused follow-up reports for compatible raw-signal datasets
- method advisor checks external methods, local dependency/resource status, and safe internal fallback routes before or during agent runs

## Conversation and task continuity

CLI and Web share the conversation controller, scientific tools and task state.
The agent checks prerequisites, runs the selected feasible tasks and returns
measured outputs. Multi-source work retains the context and outputs of each source
before producing a traceable joint report. See
[runtime setup and limits](docs/guides/codex-runtime.md) and
[planning and execution](docs/getting-started/quickstart.md).

Completed checkpoints remain available after an intentional stop. Moving a
conversation to Trash hides its results and stops its workers; restoring it
recovers that conversation. Permanent deletion removes its owned outputs and
associated checkpoints, while original datasets remain untouched. A new
conversation does not inherit another conversation's results. See
[linked tasks and local memory](docs/guides/linked-tasks-and-memory.md).

## Quick Install

Early access uses a compiled backend rather than distributing the private
development source. Any future open-source release is a separate owner decision.
Availability and early-access information remain on the
[installation page](https://lcrc-ai.github.io/liquid-agent-wiki/docs/en/getting-started/installation/).

### macOS Apple Silicon packaged installation

The macOS installer contains the full local Web workspace and terminal CLI;
developer Python, Node and conda are not prerequisites. Only after fresh native,
installed-runtime and GUI acceptance does the local export contain two files:
`LIQUID-Agent-<VERSION>-macos-arm64.dmg` and `INSTALL.md`, under
`release-artifacts/v<VERSION>/macos-arm64-setup/`. Read the accompanying
installation instructions; this local build path is not a public download link.

Open the DMG, then the LIQUID-Agent Installer app. It installs only into
`/Applications/LIQUID-Agent`, with the real app, `Data`, `Temp` and `Data/models`
inside that container. There is no directory selector or Uninstall button.
The eleven optional local models match the Web catalog's ascending total
parameter order and are all initially unchecked. Only the model list scrolls;
the installation controls stay visible. Selecting models requests downloads
only: supported platform and available disk, including the combined selection,
are checked first. Memory admission happens when a model is explicitly selected
for inference, not while acquiring its files. Checked models are downloaded
automatically after the core installation into
`/Applications/LIQUID-Agent/Data/models` (managed Ollama files use its `ollama`
subdirectory). If none are checked, install them later from the Web Models page.
No model weights are bundled.

After installation, open a new terminal and run `liquid-agent` for Web or
`liquid-agent cli` for the full CLI. If another command exists, explicitly review
the installer's command-priority confirmation; the developer executable and
unrelated shell settings are retained. The absolute release command is
`/Applications/LIQUID-Agent/bin/liquid-agent`.

To remove this installation, quit LIQUID-Agent and delete the complete
`/Applications/LIQUID-Agent` folder in Finder. This also deletes its Data, Temp,
saved settings and downloaded models: back up anything needed first. For an
update, stop the application and run the newer installer; the managed program
is replaced while existing Data/Temp stay outside it. This early-access package
uses ad-hoc signing, not Apple notarization; follow standard per-app macOS
approval prompts, never disable global Gatekeeper or strip quarantine globally.

### Internal development: source installation

The private source checkout remains available to authorized internal developers
and testers. The commands below are source installers, not the packaged macOS
flow or a claim that new Windows/Linux native installers have passed acceptance.

From a local checkout, choose your OS:

```bash
cd /path/to/liquid-agent-release
./install_liquid_agent.command --user-data-dir "$HOME/Liquid Agent Data"  # macOS
bash install_liquid_agent_linux.sh --user-data-dir "$HOME/Liquid Agent Data"  # Linux
```

On Windows PowerShell or Command Prompt:

```powershell
.\install_liquid_agent_windows.cmd -UserDataDir "D:\Liquid Agent Data"
```

Start the terminal shell:

```bash
liquid-agent cli
```

Open the local Web workspace:

```bash
liquid-agent web
```

Start the Web agent client directly:

```bash
liquid-agent client
```

Short alias:

```bash
liq
```

The installer captures the active non-base conda environment when possible. Users do not need to manually activate that environment before running `liquid-agent`.

See the [installation guide](docs/getting-started/installation.md) for environment preparation, personal storage and platform-specific requirements.

## Optional Python Extras

Install only what you need into the Python kernel environment:

- `python -m pip install -e ".[web]"` for the FastAPI web backend
- `python -m pip install -e ".[docs]"` for MkDocs documentation tooling
- `python -m pip install -e ".[blood-models,blood-io,skills,tools,speedups]"` for common liquid-biopsy file IO, PDF skill ingestion, and local speedups
- `python -m pip install -e ".[report,ml,local,llm-openai,blood-models,blood-io,skills,tools,speedups]"` for broad macOS / Linux liquid-biopsy coverage

For a new machine, use Python `>=3.11`; Python `3.12.x` is the recommended deployment target. Prefer `python -m pip ...` so the installer matches the active interpreter.

Important install notes:

- `python -m pip install -e .` installs the Python kernel but no longer installs the user-facing console command
- `scripts/install_liquid_agent_cli.sh` installs global command shims for `liquid-agent`, `liquid-agt`, `liq`, `liquid-web`, `liquid-portal`, `liquid-client`, and the compatibility alias `liquidbiopsy-agent`
- the shims call the captured conda env through `conda run`, so users do not need to activate that env first
- non-conda Python installs can use `LIQUID_AGENT_PYTHON=/path/to/python`
- base install is OS-aware: macOS / Linux install `pyranges` by default, while Windows skips it automatically
- `blood-io` currently depends on `pysam` and `pyBigWig`; on Windows + Python 3.12, these packages may require source builds
- on Windows, optional compiled packages may still require Microsoft Visual C++ Build Tools

## Quick Start

Terminal:

```bash
liquid-agent cli
```

Web workspace:

```bash
liquid-agent web
```

Direct Web agent console:

```bash
liquid-agent client
```

`liquid-agent web` and `liquid-agent client` both open the local Web workspace directly at `/#/agent`. Use `liquid-agent wiki` (also `liquid-agt wiki` or `liq wiki`) to open the separately hosted public homepage and Docs. The public portal is a static site; **Try it** opens its early-access installation and waitlist page. Scientific analysis runs in the installed local workspace.

In the workspace, begin with natural language:

```text
I want to use this dataset folder: <dataset_or_subdir>
```

The agent identifies the attached source and inspects its available inputs. Describe the analysis you want in natural language, review or adjust the proposed plan, and explicitly authorize execution. The selected tasks depend on your request, actual inputs and supported methods; there is no compulsory preprocessing-to-report pipeline.

The explicit `/autopilot` command remains available for a bounded workflow. When you choose it, the shell runs feasible steps in sequence, checks their prerequisites and records skipped or blocked steps in a consolidated report. Preprocessing, encoding, analysis, visualization and review are included only where appropriate for the dataset and authorized task.

For joint analysis, `/use <parent_folder>` can automatically detect multiple child datasets. You can also attach sources explicitly:

```text
/use <dataset_a> <dataset_b>
/sources add <dataset_c>
/sources remove <index|name|path>
```

Removing a source only detaches it from the current task; it does not delete files. In multi-source mode, autopilot processes each source with its own safe preprocessing and analysis needs, then writes a joint source inventory and report.

For BED-style cohort folders, plain `.bed` and `.bed.gz` files are both accepted. A user metadata file such as `metadata.csv` can be detected for grouped summaries and coloured plots when it contains a sample identifier column such as `sample_id`. Sequence-foundation encoding still needs a reference FASTA; if it is missing, autopilot records that blocker and continues with cohort statistics and raw-signal outputs that do not require the FASTA.

Metadata is now profiled during scan rather than only during plotting. If labels
are absent or unreliable, plans emphasize unsupervised QC, sample structure,
outliers, and raw-signal summaries. If labels exist but are small or imbalanced,
plans use grouped summaries and group-coloured plots. If labels pass the
exploratory threshold, plans can add supervised modeling with a lightweight
scikit-learn logistic regression backend or a PyTorch linear probe when PyTorch
is available and the cohort is large enough.

You can then continue with:

```text
I want to encode this batch of blood-biopsy data, prioritising the most accurate and stable default scheme.
```

```text
Focus on cfDNA analysis first.
```

```text
Run the full analysis end to end.
```

```text
What mature tools should I consider for fragmentomics, methylation, and CNV in this dataset?
```

```text
Compare MethylBERT, CelFEER, UXM, MethAtlas, cfNOMe, and MetDecode for methylation deconvolution.
```

```text
For targeted ctDNA copy number, compare PureCN, FACETS, BayesCNV, CopywriteR, and CNVkit.
```

External tools can be checked and prepared through the same agent CLI:

```bash
liquid-agent tools status
liquid-agent tools bootstrap --execute
liquid-agent tools install purecn --execute
liquid-agent tools smoke purecn
```

This external-runtime layer keeps strict Python, R/Bioconductor, workflow, source-code, and system-binary dependencies outside the main agent kernel. Users do not manually switch envs; Liquid Agent calls isolated runtimes through wrappers. It reports whether a runtime is installed, whether real analysis resources are ready.

For legacy methods whose original dependency stack is not suitable for ordinary users, Liquid Agent can expose a tested internal compatibility proxy when the method surface is small enough to reproduce safely. Current example:

```bash
liquid-agent copywriter-proxy --input <interval_or_bin_dir> --output-dir <output_dir> --exclude-regions <targets_or_peaks.bed>
```

This CopywriteR-like route is a first-pass off-target/bin-count CNV screening proxy, not a full port of the original R/Bioconductor workflow.

The shell can:

- set the active path from natural language
- manage multiple data sources for one joint analysis task
- accept both absolute paths and data-root-relative dataset names such as `<dataset_or_subdir>` in natural-language path requests
- scan a dataset and generate a human-readable analysis plan
- auto-run preprocessing before downstream blood tasks when needed
- run autopilot in workflow order instead of only executing one isolated task
- re-evaluate remaining feasible tasks after each finished or skipped step
- inspect generated result content after each task and use that evaluation to guide the next plan
- read ranked effect tables, grouped summaries, and outlier tables as conservative content-derived result signals
- read raw-signal and browser-track summaries as result evidence for follow-up plans
- turn those result signals into focused method-advice queries when a follow-up method report is the safest next step
- parse method-advice reports back into the result evaluation, including top methods, resource limits, and internal fallback routes
- recommend assay-appropriate external methods and write method-advice reports without blocking feasible internal analysis
- manage callable external tool runtimes for selected liquid-biopsy methods
- keep going with remaining safe tasks if one step still fails after automatic recovery, then capture the blocker in the final report
- print live human-readable working notes during autopilot
- explain finished results in natural language using hard summary facts plus the configured LLM when available
- suggest concrete next steps after a task finishes
- manage OpenAI and Gemini credentials locally, with named key libraries and one default per provider configurable in Web, encrypted atomic owner-only configuration writes, and effective deletion
- select models by name in Web, with key status alongside each name; CLI supports `auto` or an explicit model ID, and explicit choices stay pinned
- report API failures explicitly without switching provider or presenting a local template as a live GPT answer; explicit diagnostic commands remain available
- explain project capabilities using the user documentation and professional skill library
- explain supported functions and available encoders when you ask capability questions such as `what exactly can you do?` or `what encoder models do you provide?`
- ingest papers, notes, directories, or URLs into reusable local skills with `/skills ingest <path_or_url>`
- store expert workflow observations with `/skills remember <note>`
- store private user display/workflow preferences with `/skills preference <note>`
- inspect matched professional skill context with `/skills context <query>`
- inspect machine-readable skill workflow influence with `/skills explain-plan`

Primary shell commands:

- `/use <path>`
- `/sources`
- `/metadata`
- `/mode <assistant|blood|chat>`
- `/plan`
- `/autopilot`
- `/run`
- `/review`
- `/methods`
- `/llm`
- `/skills`
- `/output`
- `/help`
- plain-language leave intents such as `bye bye` or `see you later` can exit the shell directly, with confirmation for ambiguous cases

## Data Root Policy

Runtime data, checkpoints, caches, and outputs resolve under one data root.

Resolution priority:

1. `LIQUID_BIOPSY_DATA_ROOT`
2. `LIQUID_BIOPSY_DATA_ROOT_UBUNTU`
3. `LIQUID_BIOPSY_DATA_ROOT_MACOS`
4. `LIQUID_BIOPSY_DATA_ROOT_WINDOWS`
5. OS defaults: a mounted demo data disk when present, otherwise a local user application-data folder

Example:

```bash
export LIQUID_BIOPSY_DATA_ROOT=/your/fixed/server/path/liquid-agent-data
```

## Blood-Signal Support Summary

| Signal family | Default encoder | Notes |
| --- | --- | --- |
| `cfchip_seq` | `ntv2` | Foundation encoder by default; continuous tracks use `coverage_profile` instead |
| `cfmedip_seq` / `medip_seq` | `epibert` | Keeps methylation-enrichment semantics intact |
| `lpwgs` / `ulpwgs` | `lpwgs_cnv_profile` | Correctness-first production route |
| `ctdna_variant` / `variant` | `vcf_signature` | `variant_effect_profile` remains optional and annotation-dependent |

## Main Function Blocks

### 1. Npm User Interface

- terminal entrypoint: `liquid-agent cli`
- short terminal alias: `liq cli`
- Web workspace entrypoint: `liquid-agent web`
- explicit portal alias: `liquid-agent portal`
- browser agent entrypoint: `liquid-agent client`
- compatibility aliases: `liquid-web`, `liquid-portal`, `liquid-client`, `liquidbiopsy-agent`
- Node owns the user-facing launcher; Python owns analysis execution

### 2. Interactive Agent Shell

- assistant, blood, and chat modes
- OpenAI Responses API by default, Gemini native adapter, economical automatic model selection, and explicit GPT tier selection
- short recent conversation memory and session runtime state for follow-up actions

### 3. Local Browser UI

- dataset-scoped workspaces and conversations
- folder picker plus manual path binding
- automatic workspace creation when a chat message identifies a dataset path
- compact Sources, Metadata, and Skills cards in the workspace panel
- live workflow progress, safe stop controls, transient reasoning summaries, and bounded working-note streams during long runs
- markdown-first result reports with embedded static figures and key tables
- archived plan/result history that keeps previous reports and plans collapsed instead of overwriting them
- artifact previews for generated tables, summaries, and figures when a report links to them
- local conversation/result UI persistence across app restarts

### 4. Blood-Signal Preprocessing

- `scripts/preprocess_epigenomic_signal.py`
- `scripts/preprocess_lpwgs_signal.py`
- `scripts/preprocess_variant_signal.py`

### 5. Blood-Signal Encoding

- `scripts/encode_cfdna_foundation_features.py`
- `scripts/encode_epigenomic_signal_features.py`
- `scripts/encode_lpwgs_features.py`
- `scripts/encode_variant_features.py`

### 6. cfDNA Downstream Analysis and Visualization

- `scripts/run_cfdna_plot_suite.py`
- `scripts/run_cfdna_analysis_suite.py`
- `scripts/run_cfdna_raw_signal_suite.py`
- `scripts/run_cfdna_raw_signal_analysis_suite.py`

The standard analysis/plot suites accept feature stores, derived summaries, and
processed supplied matrices:

```bash
python scripts/run_cfdna_analysis_suite.py \
  --cnv_matrix_table <cnv_matrix.tsv.gz> \
  --output_dir <analysis_output_dir>

python scripts/run_cfdna_plot_suite.py \
  --methylation_matrix_table <methylation_matrix.tsv.gz> \
  --output_dir <visualisation_output_dir>
```

For other processed liquid-biopsy tables, use `--signal_matrix_table`. When
Plotly is available, matrix visualisation can also write HTML artifacts. The
current Web Results panel is deliberately conservative: it lists reports, CSV/TSV
tables, JSON summaries, text reports, and static figures, and filters HTML by
default so downloaded landing pages or external mini-sites do not appear as
analysis outputs.

Raw-signal visualization writes reviewable PNG/CSV artifacts for genome-wide
profiles, sample/bin heatmaps, and VAF distributions. Plotly HTML files may also
be generated by the Python suites when Plotly is installed, but they are not
shown in the default Web Results list until a stricter generated-HTML whitelist is
added. The PNG/CSV route has been locally validated on `GSE171434` using a
representative bigWig track and on `msk_access_2021` using a public
MSK-ACCESS-style cfDNA mutation subset.

### 7. Professional Skill Library

- default skills in `skills/`
- user-learned skills under the personal-information directory’s `skills/` child (separate from research inputs)
- `/skills tree` and `/skills load default:genomic-tracks` for metadata discovery and full hierarchical guidance
- `/skills ingest <path_or_url>` for papers, notes, or directories
- `/skills remember <note>` for expert/professional habits
- `/skills preference <note>` for private user workflow preferences

## Docs Map

- [History Versions / V0.2](docs/releases/v0.2.md)
- [Long-term memory](docs/guides/linked-tasks-and-memory.md)
- [Local behavior learning](docs/guides/behavior-learning.md)
- [Scientific figures and export](docs/guides/scientific-figure-style.md)

Use the docs site source for detailed guides:

- [Getting Started / Installation](docs/getting-started/installation.md)
- [Getting Started / Interactive Shell](docs/getting-started/interactive-shell.md)
- [Getting Started / Natural-Language Examples](docs/getting-started/natural-language-examples.md)
- [Getting Started / Web UI](docs/getting-started/web-ui.md)
- [Guides / Blood-Signal Preprocessing](docs/guides/preprocessing.md)
- [Guides / Blood-Signal Encoding](docs/guides/blood-encoding.md)
- [Guides / cfDNA Analysis and Raw Signals](docs/guides/cfdna-analysis.md)
- [Guides / Professional Skill Library](docs/guides/professional-skills.md)
- [Getting Started / Planning and Execution](docs/getting-started/quickstart.md)
- [Reference / Capability Matrix](docs/reference/capability-matrix.md)
- [Reference / Components and Methods](docs/reference/components-and-methods.md)
- [Reference / CLI Entrypoints](docs/reference/cli.md)
- [Reference / Python API](docs/reference/python-api.md)

## Supported workflows and limits

Current functionality includes:

- agent shell
- local web UI backend integration
- blood preprocessing
- blood encoding
- cfDNA raw-signal suites
- standard cfDNA analysis / visualization
- professional skill ingestion and memory

Research routes retain their actual input and validation requirements. See [capabilities and research subsets](docs/reference/capability-status.md) for concise practical-test reminders.

## LLM Configuration

See [OpenAI GPT Configuration](docs/guides/openai-configuration.md) for key management, model choices, configuration migration and privacy. The frontend and CLI use the same backend model catalog and LangGraph runtime. Model updates do not replace domain knowledge, skills, tool validation, or human review between analysis steps.

Switching a model or provider continues the same conversation, retaining its safe context and completed results. Relevant older task evidence can be retrieved from checkpoints; this does not guarantee that every earlier message fits verbatim in the new model's context.

## Illustrated workspace guide

The [current workspace walkthrough](docs/getting-started/workspace-walkthrough.md) follows a newly executed GSE174302 study with real API answers and full-interface screenshots, covering:

- default Web startup, explicit CLI, and public wiki;
- task spinners, unread completion dots and running-source highlights;
- Plan execution, Results explanation/follow-up, zoom and region questions;
- up to four images per message and source-aware figure comparisons;
- skill drafts in conversation history, right-aligned review actions, and private accepted guidance;
- local key management, Stop/Guide and recovery.

<!-- BEGIN CHINESE TRANSLATION -->

---

<a id="chinese"></a>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/images/liquid-agent-lockup-dark.svg" />
    <img src="assets/images/liquid-agent-lockup-light.svg" alt="LIQUID-Agent" width="580" />
  </picture>
</p>

# LiquidBiopsy Agent（中文）

<p align="center">
  <a href="frontend/public/assets/liquid-agent-demo.gif?v=20260916-borderless">
    <img src="frontend/public/assets/liquid-agent-demo.gif?v=20260916-borderless" alt="LIQUID-Agent 真实数据演示：分析计划、图中选区追问、双图提问、技能审阅与任务链接报告" width="1280" />
  </a>
</p>

LiquidBiopsy Agent 是一个本地优先、以智能体为核心的液体活检工作流系统。面向用户的体验基于 npm/Node，Python 包则作为预处理、编码、分析、可视化、报告和专业 skill 记忆的分析内核。

[项目仓库](https://github.com/LCRC-AI/liquid-agent-release) ·
[公开门户与文档](https://lcrc-ai.github.io/liquid-agent-wiki/)

当前重点包括：

- 对区间、比对和变异输入进行血液信号预处理
- 对 cfChIP、cfMeDIP/MeDIP、LPWGS/ULPWGS 和变异表格进行血液信号编码
- cfDNA 下游分析与可视化
- cfDNA 原始信号可视化与数值汇总
- 对 dPCR、CTC 计数、cfRNA、小 RNA、蛋白/代谢物丰度、EV 载荷和甲基化 beta 值进行显式检测表格定量与 QC；单独请求的独立组 RNA 对比使用 PyDESeq2
- 面向片段组学、甲基化、拷贝数、变异、cfRNA、小 RNA、CTC 表格和血浆蛋白组学工作流的成熟方法及研究跟踪方法建议
- 元数据与标签感知规划、分组汇总，以及标签可用时的探索性监督建模
- 涵盖液体活检、遗传学、基因组学和癌症研究知识的专业 skill 库
- 支持 assistant、blood 和 chat 模式的 npm 原生终端 Shell
- 用于数据集范围内的对话、任务执行和结果查看的本地浏览器界面

## V0.2 与当前功能

[V0.2 技术版本记录](docs/releases/v0.2.md)列出科学方法、持续记忆与行为学习、图表/导出和模型更新。[V0.1 历史](docs/releases/v0.1.md)保留原范围与默认值。已实现范围及简短输入复核提醒见[可用功能与研究子集](docs/reference/capability-status.md)。

## 当前产品形态

- [本地行为学习](docs/guides/behavior-learning.md)提供有条件的建议性经验，支持暂停、查看、遗忘及用户控制的贡献包分享。
- [科研图表与导出](docs/guides/scientific-figure-style.md)保留保存的数值含义，提供 300/600/900 DPI 的 PNG/SVG/PDF。
- [OpenAI 运行时设置](docs/getting-started/installation.md)说明所需可执行文件与配置。

V0.2 包含 44 项维护中的科学技能，并在十三个工作项中提供十四条已配置研究路线。62 条方法目录包含指导和外部方法，不等于 62 个已安装执行引擎。实际入口、资源与限制见[升级方法](docs/guides/upgraded-methods.md)、[输入契约](docs/reference/upgrade-method-contracts.md)与[验证范围](docs/reference/research-validation.md)。门户仅英文；工作台和 Docs 默认英文并保存明确选择的中文，门户访问保留该偏好，不因界面语言给 LLM 注入回答语言指令。

- `liquid-agent` 是主要用户命令，默认在浏览器中打开本地 Web 工作台；使用 `liquid-agent cli` 进入终端交互。
- Python 仍然是计算核心。内部源码安装使用 npm 启动器和安装时记录的 Python 环境；macOS 早鸟安装包内含编译后的内核及完整 Web + CLI 运行环境，不要求用户安装开发用 Python 或 Node。
- `liquid-agent wiki`（或 `liquid-agt wiki`、`liq wiki`）打开单独托管的公开项目主页和 Docs。CLI 交互模式中输入 `wiki` 或 `/wiki` 也能打开主页，CLI 仍可继续使用。
- `liquid-agent web` 直接打开本地 Web 工作台。单独托管的公开门户提供项目介绍和 Docs，**Try it** 打开早鸟安装与 waitlist 申请页面。
- `liquid-agent client` 直接在 `/#/agent` 启动本地 Web 智能体客户端。
- `liquid-web`、`liquid-portal`、`liquid-client` 和 `liquidbiopsy-agent` 是 npm 兼容别名。旧的 Python 安装型控制台脚本已停用。
- 可选[本地语言模型](docs/guides/local-models.md)：硬件感知的 Ollama 安装、明确的兼容 Hugging Face 路径、多模型配置及 CLI/Web 共用工具。受限上下文按需发现完整科学配置契约，不改变保存预算或执行授权；实机要求见[本地模型指南](docs/guides/local-models.md)。
- OpenAI GPT 仍是默认在线 LLM 后端，`auto` 使用 `gpt-6.1-terra`。Web 和 CLI 也可选择 GPT-6.2 和 Gemini 4。各型号 ID 和计费条件见[云端模型配置指南](docs/guides/openai-configuration.md)。GPT-5.6 已从当前菜单移除；历史固定 ID 保留，但会阻止请求，直到用户手动重选。其他受支持的固定型号及对话历史不变。API 错误会明确报告，不切换提供商。

## 文档

在[公开首页](https://lcrc-ai.github.io/liquid-agent-wiki/)点击 **Docs（文档）**，即可进入支持搜索的英中双语多页面文档站。建议先阅读[安装](docs/getting-started/installation.md)与[第一次分析](docs/getting-started/quickstart.md)。[`docs/`](docs/) 中的源文件仍保留双语，网站一次只显示一种语言。

如果不知道首先该向 Shell 提什么问题，可以从这里开始：

- **提示词示例：**[`docs/getting-started/natural-language-examples.md`](docs/getting-started/natural-language-examples.md)
- **包含截图和真实输出图形的操作示例：**[工作区图文教程](docs/getting-started/workspace-walkthrough.md)。

主要入口：

- 文档站点源文件：[`docs/`](docs/)
- 文档配置：[`mkdocs.yml`](mkdocs.yml)
- 自然语言提示词示例：[`docs/getting-started/natural-language-examples.md`](docs/getting-started/natural-language-examples.md)
- 能力矩阵：[`docs/reference/capability-matrix.md`](docs/reference/capability-matrix.md)
- 组件与方法参考：[`docs/reference/components-and-methods.md`](docs/reference/components-and-methods.md)
- 液体活检方法顾问：[`docs/reference/liquid-biopsy-methods.md`](docs/reference/liquid-biopsy-methods.md)
- 公开液体活检数据集清单：[`docs/reference/public-liquid-biopsy-datasets.md`](docs/reference/public-liquid-biopsy-datasets.md)
- 元数据与标签感知规划：[`docs/guides/metadata-label-aware-planning.md`](docs/guides/metadata-label-aware-planning.md)
- 专业 skill 库：[`docs/guides/professional-skills.md`](docs/guides/professional-skills.md)
- skills 目录、选择线索和手动使用：[`docs/reference/skill-catalog.md`](docs/reference/skill-catalog.md)
- 本地数据与外部模型边界：[`docs/guides/local-data-privacy.md`](docs/guides/local-data-privacy.md)
- 检测表格契约与科学限制：[`docs/guides/assay-tables.md`](docs/guides/assay-tables.md)

## 亮点

- 代码型仓库：数据集、检查点和运行产物位于 Git 之外，统一存放在一个数据根目录下
- Codex 对话循环：CLI 和 Web 共用上下文感知工具选择，保留 LangGraph 用于有界科学执行与恢复
- 数据源感知联合分析：一个选定文件夹在界面中仍是一个数据源，分析内核可检查其子集；用户也可以显式添加或移除多个数据源
- npm 管理的终端 Shell：`liquid-agent cli` 启动更丰富的顶层 Shell，支持 LLM 控制、会话状态和 Node 渲染的横幅
- 公开网站：为安装前的访客提供英文门户与双语 Docs；**Try it** 链接至早鸟安装与 waitlist 申请页面。本地 `liquid-agent web` 直接打开智能体工作台。
- 浏览器智能体控制台：`liquid-agent client` 直接打开数据集工作区、数据源管理、对话、运行控制、结果预览和本地 UI 持久化
- 颜色主题：在工作区标题栏选择 Soft sage、Soft rose、Light blue 或 Warm stone；浏览器会记住配色，不改变布局、分析行为或科学图形颜色
- Web 界面语言：在工作区标题栏选择英语或简体中文，浏览器记住选择，切换无需刷新，也不会中断运行。CLI 保持英语，公开门户保持英文。对话、科学报告、标识符、命令和技能文档保留原始内容；参见[语言设置](docs/getting-started/web-ui.md#interface-language)。
- 浏览器方法建议：添加数据源后，Web 智能体控制台可通过同一助手后端写入方法建议报告，并刷新产物列表
- Markdown 优先的 Results：运行报告整合可读发现、关键表格和嵌入式静态图形；后端 JSON/TXT/HTML 产物默认不向用户展示，除非审计或后续分析需要
- 公开门户：Home、Explore 和 Our story 介绍项目，详细安装、科学方法和使用指南位于 Docs
- 分层专业 skills：在 `skills/orchestration/`、`skills/shared/` 和 `skills/assays/` 下维护专业指导包；GPT 根据需要选择完整指导和参考资料，而非遵循固定流水线
- 可审阅的 skill 学习：与总调度并列的复盘 skill 判断可复用反馈，草拟个人红绿修改；用户在 Web 或 CLI 中逐条接受或拒绝，接受后才生效
- 图片对话：Web 支持文件选择、粘贴或拖拽，每条消息可显式附带最多四张图片及文字；CLI 使用 `/image`。适用范围与限制见[图片及结果追问](docs/guides/images-and-result-actions.md)
- 本地数据隐私网关：GPT 请求本地分析并接收汇总证据，而非原始记录或表格/报告预览；完整表格与图形在本地嵌入供用户查看
- 私有 skill 记忆：用户学习笔记和偏好保存在所选个人信息目录的 `skills/` 子目录，与数据盘无关；使用 `liquid-agent skills root` 查看位置
- 证据查询：有界的 Europe PMC 检索返回带日期的出版物元数据和摘要，并明确阅读限制与引用
- 对话所有权：新对话不会继承其他对话的结果；回收站、恢复和永久删除操作针对该对话自有的计划、结果、上传和检查点，绝不针对原始数据集
- npm skill 命令：`liquid-agent skills ingest`、`liquid-agent skills remember` 和 `liquid-agent skills preference` 无需打开 Shell 即可进行文献、专家实践和个人偏好学习
- 预处理是液体活检的一等功能模块
- 标准 cfDNA 下游任务可使用预处理产生的 `region_signal`、`arm_burden` 和 `segments`
- 标准 cfDNA 下游任务也可使用用户提供的已处理 CNV、甲基化、EPIC 类或通用信号矩阵
- 元数据/标签感知规划检测 CSV/TSV/XLSX/Parquet/JSON/JSONL 表格，选择样本和标签列，选择无监督/分组/监督探索模式，并在报告中记录选择
- cfDNA 原始信号套件与标准特征空间套件并存
- 原始信号可视化可以写入 PNG/CSV 输出，安装 Plotly 后还可能生成 Plotly HTML 文件；当前 Web Results 面板有意列出 Markdown 报告、关键表格、JSON 审计汇总和静态图形，并默认过滤 HTML，以避免缓存的外部网页混入结果
- 浏览器轨道原始信号分析可针对兼容数据集比较轨道分布、染色体汇总、代表性密度概览，并生成聚焦的后续报告
- 方法顾问可在智能体运行前或运行期间检查外部方法、本地依赖/资源状态和安全内部回退路径

## 对话与任务接续

CLI 与 Web 共用对话控制器、科学工具和任务状态。智能体检查前提条件，运行选定的可行任务，
返回实测输出。多源分析先保留每个来源的上下文与结果，再生成可追溯的联合报告。
参见[运行时设置与限制](docs/guides/codex-runtime.md)和
[规划与执行](docs/getting-started/quickstart.md)。

主动停止后，已完成检查点仍可使用。将对话移入回收站会隐藏其结果并停止工作进程；恢复操作会
恢复该对话。永久删除移除对话自有输出和关联检查点，原始数据集保持不变。新对话不会继承另一
对话的结果。参见[任务链接与本地记忆](docs/guides/linked-tasks-and-memory.md)。

## 快速安装

早鸟版本使用编译后的后端，不分发私有开发源码。未来是否开源由项目所有者另行决定。
安装包可用情况与早鸟申请信息仍见
[安装页面](https://lcrc-ai.github.io/liquid-agent-wiki/docs/zh/getting-started/installation/)。

### macOS Apple Silicon 打包安装

macOS 安装包包含完整本地 Web 工作台与终端 CLI，不要求预装开发用 Python、Node 或 conda。
只有新的原生程序、安装后运行环境和 GUI 验收全部通过后，才会导出两个本地交付文件：
`LIQUID-Agent-<VERSION>-macos-arm64.dmg` 与 `INSTALL.md`，目录为
`release-artifacts/v<VERSION>/macos-arm64-setup/`。请先阅读随包安装说明；此本地构建路径不是公开下载链接。

打开 DMG，再打开 LIQUID-Agent Installer。安装位置固定为 `/Applications/LIQUID-Agent`，
真实应用、`Data`、`Temp` 和 `Data/models` 都位于这个容器内，不提供目录选择器或卸载按钮。
十一项可选本地模型与 Web 目录一致，按总参数量从小到大排列，默认全部不勾选。
只有模型列表滚动，安装操作区域始终可见。勾选模型只请求下载：先检查支持的平台和磁盘空间，
包括整组选择所需的空间；只有明确选择模型进行推理时才检查内存准入，不在获取文件时加载模型。
勾选的模型会在核心程序安装完成后自动下载到 `/Applications/LIQUID-Agent/Data/models`
（受管理的 Ollama 文件位于其 `ollama` 子目录）；未勾选任何模型时，可日后在 Web 模型页面另行安装。
安装包不包含模型权重。

安装后打开新终端，运行 `liquid-agent` 打开 Web，或运行 `liquid-agent cli` 使用完整 CLI。
如果已有同名命令，请明确审阅安装器的命令优先级确认；开发版可执行文件和无关 Shell 配置会保留。
发布版命令的完整路径为 `/Applications/LIQUID-Agent/bin/liquid-agent`。

移除时先退出 LIQUID-Agent，再在 Finder 中删除整个 `/Applications/LIQUID-Agent` 文件夹。
这会一并删除其中的 Data、Temp、保存的设置及已下载模型，请先备份所需内容。
更新时停止应用，再运行新版安装器；只替换受管理的程序区域，保留位于程序区域之外的 Data/Temp。
早鸟包采用 ad-hoc 签名而非 Apple 公证；如 macOS 提示安全审批，请按单个应用的标准流程操作，
不要全局关闭 Gatekeeper 或全局移除隔离属性。

### 内部开发：源码安装

私有源码检出目录继续供获授权的内部开发和测试人员使用。下面是源码安装命令，
不是 macOS 打包版的安装流程，也不表示新的 Windows/Linux 原生安装器已经通过验收。

从本地仓库检出目录按系统选择命令：

```bash
cd /path/to/liquid-agent-release
./install_liquid_agent.command --user-data-dir "$HOME/Liquid Agent Data"  # macOS
bash install_liquid_agent_linux.sh --user-data-dir "$HOME/Liquid Agent Data"  # Linux
```

Windows PowerShell 或命令提示符：

```powershell
.\install_liquid_agent_windows.cmd -UserDataDir "D:\Liquid Agent Data"
```

启动终端 Shell：

```bash
liquid-agent cli
```

打开本地 Web 工作台：

```bash
liquid-agent web
```

直接启动 Web 智能体客户端：

```bash
liquid-agent client
```

简短别名：

```bash
liq
```

安装程序尽可能记录当前激活的非 base conda 环境。用户以后运行 `liquid-agent` 前无需手动激活该环境。

环境准备、个人存储和各平台要求见[安装指南](docs/getting-started/installation.md)。

## Python 可选依赖

仅向 Python 内核环境安装所需内容：

- `python -m pip install -e ".[web]"`：FastAPI Web 后端
- `python -m pip install -e ".[docs]"`：MkDocs 文档工具
- `python -m pip install -e ".[blood-models,blood-io,skills,tools,speedups]"`：常见液体活检文件 IO、PDF skill 导入和本地加速
- `python -m pip install -e ".[report,ml,local,llm-openai,blood-models,blood-io,skills,tools,speedups]"`：广泛的 macOS / Linux 液体活检覆盖

新机器使用 Python `>=3.11`；推荐部署版本为 Python `3.12.x`。优先使用 `python -m pip ...`，使安装程序匹配当前解释器。

重要安装说明：

- `python -m pip install -e .` 安装 Python 内核，但不再安装面向用户的控制台命令
- `scripts/install_liquid_agent_cli.sh` 为 `liquid-agent`、`liquid-agt`、`liq`、`liquid-web`、`liquid-portal`、`liquid-client` 和兼容别名 `liquidbiopsy-agent` 安装全局命令包装器
- 包装器通过 `conda run` 调用记录的 conda 环境，因此用户不必先激活该环境
- 非 conda Python 安装可使用 `LIQUID_AGENT_PYTHON=/path/to/python`
- 基础安装具有操作系统感知能力：macOS / Linux 默认安装 `pyranges`，Windows 自动跳过
- `blood-io` 目前依赖 `pysam` 和 `pyBigWig`；在 Windows + Python 3.12 上可能需要从源码构建这些包
- Windows 上的可选编译包仍可能需要 Microsoft Visual C++ Build Tools

## 快速开始

终端：

```bash
liquid-agent cli
```

Web 工作台：

```bash
liquid-agent web
```

直接进入 Web 智能体控制台：

```bash
liquid-agent client
```

`liquid-agent web` 和 `liquid-agent client` 都直接在 `/#/agent` 打开本地 Web 工作台。使用 `liquid-agent wiki`（或 `liquid-agt wiki`、`liq wiki`）打开单独托管的公开主页与 Docs。公开门户是静态站点，**Try it** 打开早鸟安装与 waitlist 申请页面；科学分析在安装后的本地工作台中运行。

在工作台中，以自然语言开始：

```text
I want to use this dataset folder: <dataset_or_subdir>
```

智能体识别附加的数据源并检查可用输入。用自然语言说明希望进行的分析，查看或调整提出的计划，再明确授权执行。所选任务取决于你的要求、实际输入和受支持的方法，不强制套用从预处理到报告的固定流水线。

显式 `/autopilot` 命令仍可用于有界工作流。主动选择它后，Shell 按顺序运行可行步骤，检查前提条件，并在整合报告中记录跳过或受阻步骤。只有适合该数据集和已授权任务时，才会纳入预处理、编码、分析、可视化和审阅。

对于联合分析，`/use <parent_folder>` 可自动检测多个子数据集，也可以显式添加数据源：

```text
/use <dataset_a> <dataset_b>
/sources add <dataset_c>
/sources remove <index|name|path>
```

移除数据源只会将其从当前任务解绑，不会删除文件。多源模式下，自动运行按照每个数据源自身的安全预处理与分析需求逐一处理，再写入联合数据源清单和报告。

BED 类队列文件夹同时接受普通 `.bed` 和 `.bed.gz` 文件。如果 `metadata.csv` 等用户元数据文件包含 `sample_id` 之类的样本标识列，可自动检测并用于分组汇总和着色图形。序列基础模型编码仍需要参考 FASTA；若缺失，自动运行记录该阻碍，并继续执行不需要 FASTA 的队列统计和原始信号输出。

元数据现在在扫描阶段就进行剖析，而不是仅在绘图阶段处理。如果标签缺失或不可靠，计划侧重无监督 QC、样本结构、离群值和原始信号汇总。如果存在标签但规模较小或类别不平衡，计划采用分组汇总和按组着色图。如果标签达到探索性阈值，计划可加入轻量级 scikit-learn 逻辑回归监督建模；如果 PyTorch 可用且队列足够大，也可使用 PyTorch 线性探针。

之后可以继续输入：

```text
I want to encode this batch of blood-biopsy data, prioritising the most accurate and stable default scheme.
```

```text
Focus on cfDNA analysis first.
```

```text
Run the full analysis end to end.
```

```text
What mature tools should I consider for fragmentomics, methylation, and CNV in this dataset?
```

```text
Compare MethylBERT, CelFEER, UXM, MethAtlas, cfNOMe, and MetDecode for methylation deconvolution.
```

```text
For targeted ctDNA copy number, compare PureCN, FACETS, BayesCNV, CopywriteR, and CNVkit.
```

可通过同一个智能体 CLI 检查和准备外部工具：

```bash
liquid-agent tools status
liquid-agent tools bootstrap --execute
liquid-agent tools install purecn --execute
liquid-agent tools smoke purecn
```

外部运行环境层将严格的 Python、R/Bioconductor、工作流、源代码和系统二进制依赖保留在主智能体内核之外。用户无需手动切换环境；Liquid Agent 通过包装器调用隔离运行环境。它报告环境是否已安装、真实分析资源是否就绪，以及某个既有工具是否应视为重新实现候选。

对于原始依赖栈不适合普通用户的既有方法，如果方法范围足够小、可以安全复现，Liquid Agent 可提供经过测试的内部兼容替代实现。当前示例：

```bash
liquid-agent copywriter-proxy --input <interval_or_bin_dir> --output-dir <output_dir> --exclude-regions <targets_or_peaks.bed>
```

此类似 CopywriteR 的路径是非靶向区域/分箱计数 CNV 的初步筛查替代实现，不是原始 R/Bioconductor 工作流的完整移植。

Shell 可以：

- 从自然语言设置当前路径
- 为一个联合分析任务管理多个数据源
- 在自然语言路径请求中同时接受绝对路径和相对于数据根目录的数据集名称，例如 `<dataset_or_subdir>`
- 扫描数据集并生成可读分析计划
- 必要时在下游血液任务前自动运行预处理
- 按工作流顺序自动运行，而不只是执行一个孤立任务
- 每完成或跳过一步后，重新评估剩余可行任务
- 每个任务后检查生成结果的内容，并用该评估指导下一份计划
- 读取排序效应表、分组汇总和离群值表，作为保守的内容衍生结果信号
- 将原始信号和浏览器轨道汇总作为后续计划的结果证据
- 当后续方法报告是最安全下一步时，将这些结果信号转换为聚焦的方法建议查询
- 将方法建议报告解析回结果评估，包括优先方法、资源限制和内部回退路径
- 推荐适合检测类型的外部方法并写入方法建议报告，而不阻塞可行的内部分析
- 管理选定液体活检方法的可调用外部运行环境
- 如果某一步在自动恢复后仍失败，继续其他安全任务，并在最终报告中记录阻碍
- 自动运行期间打印实时、可读的工作记录
- 利用可靠汇总事实，以及可用时已配置的 LLM，以自然语言解释已完成结果
- 任务完成后建议具体下一步
- 在本地管理 OpenAI 和 Gemini 凭据；Web 可配置具名密钥库及各家默认项，采用加密、原子写入、仅所有者可访问的配置，并支持有效删除
- Web 按模型名称选择，同一行显示密钥状态；CLI 支持 `auto` 或具体模型 ID，显式选择的模型保持固定
- 明确报告 API 失败，不切换提供商，也不将本地模板冒充实时 GPT 回答；显式诊断命令仍可使用
- 根据用户文档和专业 skill 库解释项目能力
- 回答 `what exactly can you do?` 或 `what encoder models do you provide?` 等能力问题，说明受支持的功能与可用编码器
- 使用 `/skills ingest <path_or_url>` 将论文、笔记、目录或 URL 导入可复用本地 skills
- 使用 `/skills remember <note>` 存储专家工作流观察
- 使用 `/skills preference <note>` 存储用户私有的显示/工作流偏好
- 使用 `/skills context <query>` 查看匹配的专业 skill 上下文
- 使用 `/skills explain-plan` 查看机器可读 skill 工作流的影响

主要 Shell 命令：

- `/use <path>`
- `/sources`
- `/metadata`
- `/mode <assistant|blood|chat>`
- `/plan`
- `/autopilot`
- `/run`
- `/review`
- `/methods`
- `/llm`
- `/skills`
- `/output`
- `/help`
- `bye bye` 或 `see you later` 等自然语言退出意图可直接退出 Shell；含义不明确时先确认

## 数据根目录策略

运行时数据、检查点、缓存和输出统一在一个数据根目录下解析。

解析优先级：

1. `LIQUID_BIOPSY_DATA_ROOT`
2. `LIQUID_BIOPSY_DATA_ROOT_UBUNTU`
3. `LIQUID_BIOPSY_DATA_ROOT_MACOS`
4. `LIQUID_BIOPSY_DATA_ROOT_WINDOWS`
5. 操作系统默认位置：存在已挂载演示数据盘时使用该盘，否则使用本地用户应用数据目录

示例：

```bash
export LIQUID_BIOPSY_DATA_ROOT=/your/fixed/server/path/liquid-agent-data
```

## 血液信号支持概览

| 信号家族 | 默认编码器 | 说明 |
| --- | --- | --- |
| `cfchip_seq` | `ntv2` | 默认使用基础模型编码器；连续轨道改用 `coverage_profile` |
| `cfmedip_seq` / `medip_seq` | `epibert` | 保留甲基化富集语义 |
| `lpwgs` / `ulpwgs` | `lpwgs_cnv_profile` | 正确性优先的生产路径 |
| `ctdna_variant` / `variant` | `vcf_signature` | `variant_effect_profile` 仍是依赖注释的可选项 |

## 主要功能模块

### 1. Npm 用户界面

- 终端入口：`liquid-agent cli`
- 终端短别名：`liq cli`
- Web 工作台入口：`liquid-agent web`
- 显式门户别名：`liquid-agent portal`
- 浏览器智能体入口：`liquid-agent client`
- 兼容别名：`liquid-web`、`liquid-portal`、`liquid-client`、`liquidbiopsy-agent`
- Node 负责面向用户的启动器；Python 负责分析执行

### 2. 交互式智能体 Shell

- assistant、blood 和 chat 模式
- 默认使用 OpenAI Responses API，Gemini 原生适配器、经济型自动模型选择和显式 GPT 档位选择
- 用于后续操作的短期近期对话记忆和会话运行时状态

### 3. 本地浏览器界面

- 数据集范围内的工作区与对话
- 文件夹选择器与手动路径绑定
- 聊天消息识别出数据集路径时自动创建工作区
- 工作区面板中的紧凑 Sources、Metadata 和 Skills 卡片
- 长时间运行中的实时工作流进度、安全停止控制、临时推理摘要和有界工作记录流
- Markdown 优先的结果报告，嵌入静态图形和关键表格
- 归档的计划/结果历史保留之前的报告和计划，默认折叠而非覆盖
- 报告链接到生成的表格、汇总和图形时，支持产物预览
- 应用重启后仍保留本地对话/结果 UI 状态

### 4. 血液信号预处理

- `scripts/preprocess_epigenomic_signal.py`
- `scripts/preprocess_lpwgs_signal.py`
- `scripts/preprocess_variant_signal.py`

### 5. 血液信号编码

- `scripts/encode_cfdna_foundation_features.py`
- `scripts/encode_epigenomic_signal_features.py`
- `scripts/encode_lpwgs_features.py`
- `scripts/encode_variant_features.py`

### 6. cfDNA 下游分析与可视化

- `scripts/run_cfdna_plot_suite.py`
- `scripts/run_cfdna_analysis_suite.py`
- `scripts/run_cfdna_raw_signal_suite.py`
- `scripts/run_cfdna_raw_signal_analysis_suite.py`

标准分析/绘图套件接受特征存储、衍生汇总和用户提供的已处理矩阵：

```bash
python scripts/run_cfdna_analysis_suite.py \
  --cnv_matrix_table <cnv_matrix.tsv.gz> \
  --output_dir <analysis_output_dir>

python scripts/run_cfdna_plot_suite.py \
  --methylation_matrix_table <methylation_matrix.tsv.gz> \
  --output_dir <visualisation_output_dir>
```

其他已处理液体活检表格使用 `--signal_matrix_table`。Plotly 可用时，矩阵可视化也可写入 HTML 产物。当前 Web Results 面板刻意采用保守策略：列出报告、CSV/TSV 表格、JSON 汇总、文本报告和静态图形，默认过滤 HTML，避免下载的落地页或外部小站被当成分析输出。

原始信号可视化为全基因组概览、样本/分箱热图和 VAF 分布写入可审阅的 PNG/CSV 产物。安装 Plotly 时 Python 套件还可能生成 Plotly HTML 文件，但在加入更严格的生成 HTML 白名单前，这些文件不会出现在默认 Web Results 列表中。PNG/CSV 路径已在 `GSE171434` 的代表性 bigWig 轨道和 `msk_access_2021` 的公开 MSK-ACCESS 类 cfDNA 突变子集上完成本地验证。

### 7. 专业 Skill 库

- 默认 skills 位于 `skills/`
- 用户学习 skills 位于个人信息目录的 `skills/` 子目录，与研究输入分开
- `/skills tree` 和 `/skills load default:genomic-tracks` 用于元数据发现和完整分层指导
- `/skills ingest <path_or_url>` 用于论文、笔记或目录
- `/skills remember <note>` 用于专家/专业习惯
- `/skills preference <note>` 用于用户私有工作流偏好

## 文档导航

- [历史版本 / V0.2](docs/releases/v0.2.md)
- [长期记忆](docs/guides/linked-tasks-and-memory.md)
- [本地行为学习](docs/guides/behavior-learning.md)
- [科研图表与导出](docs/guides/scientific-figure-style.md)

详细指南见文档站点源文件：

- [入门 / 安装](docs/getting-started/installation.md)
- [入门 / 交互式 Shell](docs/getting-started/interactive-shell.md)
- [入门 / 自然语言示例](docs/getting-started/natural-language-examples.md)
- [入门 / Web 界面](docs/getting-started/web-ui.md)
- [指南 / 血液信号预处理](docs/guides/preprocessing.md)
- [指南 / 血液信号编码](docs/guides/blood-encoding.md)
- [指南 / cfDNA 分析与原始信号](docs/guides/cfdna-analysis.md)
- [指南 / 专业 Skill 库](docs/guides/professional-skills.md)
- [入门 / 规划与执行](docs/getting-started/quickstart.md)
- [参考 / 能力矩阵](docs/reference/capability-matrix.md)
- [参考 / 组件与方法](docs/reference/components-and-methods.md)
- [参考 / CLI 入口](docs/reference/cli.md)
- [参考 / Python API](docs/reference/python-api.md)

## 支持的工作流与限制

当前功能包括：

- 智能体 Shell
- 本地 Web 界面后端集成
- 血液预处理
- 血液编码
- cfDNA 原始信号套件
- 标准 cfDNA 分析 / 可视化
- 专业 skill 导入与记忆

研究路线保留实际输入与验证要求；简短实测提醒见[功能与研究子集](docs/reference/capability-status.md)。

## LLM 配置

密钥管理、模型选择、配置迁移与隐私参见 [OpenAI GPT 配置](docs/guides/openai-configuration.md)。前端和 CLI 使用同一后端模型目录和 LangGraph 运行时。模型更新不会替代领域知识、skills、工具验证或分析步骤之间的人工审阅。

切换模型或提供商会继续同一个对话，保留安全上下文和已完成结果。较早的相关任务证据可从检查点取回，但不保证新模型的上下文能逐字容纳全部历史消息。

## 工作区图文操作

新增[任务链接与静默多层记忆](docs/guides/linked-tasks-and-memory.md)：选择多个对话，生成各自交接摘要，在综合对话中继续提问；智能体在后台维护带版本的任务记忆与用户明确表达的长期偏好，无需单独的记忆管理界面。

[新版工作区操作指南](docs/getting-started/workspace-walkthrough.md)提供完整界面截图和步骤，覆盖默认 Web／显式 CLI／公开 wiki、任务运行圆圈与完成蓝点、运行数据源高亮、Plan 执行、Results 解释与下一步、缩放与选区追问、最多四图联合输入、保留在对话历史中的技能草案、Skills 右侧审阅按钮、私有指导、密钥管理以及 Stop／Guide 和恢复。
