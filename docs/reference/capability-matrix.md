<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Liquid-Biopsy Capability Matrix

This page is the single overview of the current user-facing Liquid Agent capability surface. It maps callable models, tools, methods, and workflow blocks to the liquid-biopsy data types they handle.

## Status Semantics

| Status | Meaning |
| --- | --- |
| Internal executable | Liquid Agent can run this through the Python kernel, scripts, shell, Web API, or autopilot when required inputs exist. |
| Internal model / encoder | The model or deterministic encoder is registered in the blood-signal encoding layer. |
| External runtime wrapper | Liquid Agent can check, install/prepare where possible, smoke-test, and call the runtime through `liquid-agent tools`. Real analysis may still need model files, references, manifests, or compatible input files. |
| LLM engine | Used for conversation, planning support, documentation context, result explanation, and recovery suggestions. It is not a biomedical signal model. |

## Workflow and result features

| Feature | Status | Data or question type | User-facing entrypoints |
| --- | --- | --- | --- |
| Frozen prediction studies | Internal executable | Explicit binary train/validation contracts; logistic, SVM and forest candidates; training-only preprocessing and threshold selection; ROC/PR/calibration and frozen probabilities | Natural-language Web/CLI tools; see [prediction studies](../guides/prediction-studies.md). Not a separate Plan-button entry or automatic clinical cohort design. |
| Paired prediction comparisons | Internal executable | Two to six completed feature-set studies with matching cohorts and unchanged inputs/probabilities; paired AUROC differences without parent refitting | Natural-language Web/CLI tools and owned Results reports; exploratory intervals, not multiplicity-adjusted or clinical validation |
| Liquid-biopsy method advisor registry | Internal executable | Method/tool questions across fragmentomics, methylation, copy-number, variants, cfRNA, small RNA, CTC tables, and proteomics | `/methods`, `liquid-agent methods`, `scripts/run_liquid_biopsy_method_advisor.py`, Web Method advice button, Python API |
| Named-tool ranking | Internal executable | Questions that explicitly name tools such as cfDNAPro, WisecondorX, FinaleMe, or cfTools | Natural language, `/methods`, CLI, Web API |
| Dependency and manual-resource status | Internal executable | External methods that require executables, R packages, Python modules, Java, reference panels, model files, or code bundles | Method-advice JSON/Markdown reports |
| External runtime manager | Internal executable | Selected non-kernel Python, R/Bioconductor, source, Snakemake, and system-binary tools | `liquid-agent tools status/install/smoke/run`, external-tool status reports |
| Supplied signal-matrix analysis | Internal executable | Processed CNV, methylation, EPIC-like methylated/unmethylated, or other liquid-biopsy numeric matrices | `scripts/run_cfdna_analysis_suite.py`, `scripts/run_cfdna_plot_suite.py`, `/plan`, `/autopilot`, Web results |
| Metadata profile scanner | Internal executable | CSV, TSV, Excel, Parquet, JSON, JSONL, and NDJSON metadata or label tables | `/metadata`, Web Metadata card, Web scan/plan responses, planner inputs |
| Label-aware planning | Internal executable | Datasets with candidate sample labels, groups, response/status columns, or user-selected labels | `/plan`, `/metadata use`, Web Change/Ignore controls; chooses unsupervised, grouped, or exploratory supervised mode |
| Exploratory supervised modeling | Internal executable when backend is available | Labeled feature stores, embeddings, or processed signal matrices with adequate matched labels | Standard cfDNA analysis task; `sklearn_logistic_regression` by default, optional `pytorch_linear_probe` for larger labeled cohorts |
| Markdown-first result reports | Internal executable | Completed runs, generated tables, static figures, method-advice reports, and result evaluations | Web Results panel, `liquid-agent results`, autopilot reports; hides backend JSON/TXT/HTML clutter from the default user view |
| Agent planning integration | Internal executable | Dataset folders with blood raw candidates, fragmentomics outputs, CNV inputs, coverage tracks, variant inputs, region-signal tables, or browser-track style inputs | `/plan`, `/autopilot`, Web scan/plan |
| Source-aware Web method advice | Internal executable | Single-source or multi-source Web sessions | `POST /api/session/{session_id}/methods/advice` |
| Documentation and prompt examples for method advice | Documentation | Natural-language examples and reproducible command forms | README, docs site, script cookbook |

## Available workflow blocks

### Explicit Assay Contracts

These operations use a validated `*.assay.json` declaration or the controller's
`configure_assay` tool. They are not inferred from a filename or started by loading
a skill. See [schemas and limits](../guides/assay-tables.md).

| Operation | Implemented engine | Boundary |
| --- | --- | --- |
| Digital-PCR accepted partitions | Occupancy concentration and transformed exact-binomial 95% intervals | Accepted partition counts with supplied volume and dilution |
| CTC accepted counts/volume | Cells per mL and exact Poisson 95% intervals | Accepted cell counts with supplied sample volume |
| RNA, protein, metabolite and EV processed matrices | Missingness, distributions, sample/feature QC, bounded PCA and heatmaps | Processed matrix with declared measurement units and scale |
| Methylation beta matrices | Range validation, missingness and sample/probe displays | Supplied methylation beta matrix |
| Independent-group RNA raw counts | PyDESeq2, Wald tests and adjusted p-values | Explicit independent-group raw-count request; review biological replication |

Every completed operation produces a Markdown report, actual PNG/CSV outputs and
provenance. Optional dependencies are checked when used.

### Existing Workflow Blocks

| Workflow block | Status | Main data types | Main entrypoints | Typical outputs |
| --- | --- | --- | --- | --- |
| Dataset/source scanning | Internal executable | Folders, files, multiple attached liquid-biopsy sources | `/use`, `/sources`, Web source manager, `scan_project_profile(...)` | Detected signal candidates, labels, outputs, source inventory |
| Blood-signal preprocessing | Internal executable | BED/BED.GZ, peak files, BAM/CRAM, VCF/MAF, CSV/TSV/parquet variant tables | `/preprocess`-style natural language, autopilot, `scripts/preprocess_*_signal.py`, Python API | Cleaned intervals, region-signal tables, bin counts, segments, arm burden, normalized variant tables, summaries |
| Blood-signal encoding | Internal executable | cfChIP/cfMeDIP/MeDIP intervals or alignments, LPWGS/ULPWGS intervals or CNV tables, VCF/MAF variant tables, continuous tracks | `/blood`, natural language, `scripts/encode_*_features.py`, Python API | Feature stores, encoder summaries, reusable per-sample vectors |
| Standard cfDNA analysis | Internal executable | Feature stores, fragmentomics summaries, methylation-proxy tables, CNV directories, region-signal tables, supplied CNV/methylation/signal matrices, labels | `scripts/run_cfdna_analysis_suite.py`, autopilot, Python API | Distance/correlation/outlier summaries, grouped metrics, supplied-matrix summaries, module summaries |
| Standard cfDNA visualization | Internal executable | Feature stores, metadata/labels, fragmentomics summaries, methylation-proxy tables, CNV directories, supplied CNV/methylation/signal matrices | `scripts/run_cfdna_plot_suite.py`, autopilot, Python API | UMAP/t-SNE/PCA scatter, heatmaps, grouped plots, supplied-matrix PNG outputs, static figures for markdown reports, optional Plotly HTML files from Python |
| Raw-signal visualization | Internal executable | Fragment directories, CNV/bin directories, coverage tracks, region-signal tables, variant inputs, end-motif tables, loci tables | `scripts/run_cfdna_raw_signal_suite.py`, autopilot, Python API | Fragment-length plots, genomewide profiles, sample/bin heatmaps, region metaprofiles, VAF plots, motif plots, browser-track inventories, optional Plotly HTML files from Python |
| Raw-signal numeric analysis | Internal executable | Fragment directories, CNV/bin directories, coverage tracks, region-signal tables, variant inputs, end-motif tables, sample-time tables, browser-track files | `scripts/run_cfdna_raw_signal_analysis_suite.py`, autopilot, Python API | Fragmentomics metrics, CNV summaries, arm burden, VAF summaries, longitudinal summaries, browser-track summaries, numeric report JSON |
| Method/tool advice | Internal executable | Dataset folders and natural-language method questions | `/methods`, CLI, Web API, Python API | `liquid_biopsy_method_advice.json`, `liquid_biopsy_method_advice.md` |
| Result review and report summary | Internal executable | Existing Liquid Agent outputs and reports | `/review`, autopilot final pass, Python API | Consolidated review JSON/TXT, next actions |
| Closed-loop agent ledger and result evaluation | Internal executable | Dataset scans, generated summaries, content-derived result signals, result-driven analysis concepts, pending/actioned/blocked concept lifecycle records, method-advice content, tables, figures, reports, failures, and run records | `/plan`, `/autopilot`, Web plan/run/results, `PlanLedger`, `PlanLedger.concept_memory()`, `PlanLedger.write_concept_book()`, `evaluate_project_results(...)` | `assistant/ledger/plan_*.json`, `run_*.json`, `result_evaluation_*.json`, `analysis_concept_book.json`, planner evidence notes, plan-level concept-memory snapshots and deltas, concept verification and blocker status, concept-memory-grounded next actions, audit-style autopilot reports |
| FeatureBook-based signal verification | Internal executable | Common liquid-biopsy signal families and generated artifacts | Internal planner/evaluator, `list_feature_specs(...)`, `compile_user_analysis_idea(...)` | Feature contracts, compiled user idea, plan novelty evidence, report-level satisfied/pending status |

## Preprocessing Profiles

| Signal family | Supported inputs | Default profile | Other callable profiles | Main data products |
| --- | --- | --- | --- | --- |
| `cfchip_seq` | BED/BED.GZ, narrowPeak/broadPeak/gappedPeak, BAM/CRAM | `cfchip_interval_cleanup` | `cfchip_panel_summary`, `cfchip_background_aware` | Cleaned intervals, optional region-panel summaries, optional background-normalized summaries |
| `cfmedip_seq` | BED/BED.GZ, narrowPeak/broadPeak/gappedPeak, BAM/CRAM | `cfmedip_interval_cleanup` | `cfmedip_panel_summary`, `cfmedip_scale_normalized_panel` | Cleaned intervals, methylation-panel summaries, optional scale-normalized summaries |
| `medip_seq` | BED/BED.GZ, narrowPeak/broadPeak/gappedPeak, BAM/CRAM | `medip_interval_cleanup` | `medip_panel_summary`, `medip_scale_normalized_panel` | Same route as cfMeDIP-style methylation enrichment |
| `lpwgs` | BED/BED.GZ, BAM/CRAM | `lpwgs_interval_cleanup` | `lpwgs_cleanup_only`, `lpwgs_gc_corrected` | Cleaned intervals, genome bins, corrected bins when annotations exist, segments, arm burden |
| `ulpwgs` | BED/BED.GZ, BAM/CRAM | `ulpwgs_interval_cleanup` | `ulpwgs_cleanup_only`, `ulpwgs_gc_corrected` | Same route as LPWGS, tuned for ultra-low-pass data |
| `ctdna_variant` | VCF/VCF.GZ, MAF/MAF.GZ, MAF TSV, CSV/TSV/parquet tables | `variant_table_qc` | `variant_strict_somatic`, `variant_matched_normal` | Normalized variant tables, conservative filters, matched-normal overlap filtering when supplied |
| `variant` | VCF/VCF.GZ, MAF/MAF.GZ, MAF TSV, CSV/TSV/parquet tables | `variant_table_qc` | `variant_strict_somatic`, `variant_matched_normal` | Same route as ctDNA variant preprocessing |

## Internal Encoders And Models

| Signal family | Data types | Default encoder/model | Optional encoders/models | Status |
| --- | --- | --- | --- | --- |
| `cfchip_seq` | BED/BED.GZ, peak files, BAM/CRAM, bedGraph/WIG/bigWig | `ntv2` | `dnabert2`, `hyenadna`, `caduceus`, `epibert`, `epcot`, `enformer`, `coverage_profile` | Internal model / encoder |
| `cfmedip_seq` | BED/BED.GZ, peak files, BAM/CRAM, bedGraph/WIG/bigWig | `epibert` | `ntv2`, `dnabert2`, `hyenadna`, `caduceus`, `epcot`, `enformer`, `coverage_profile` | Internal model / encoder |
| `medip_seq` | BED/BED.GZ, peak files, BAM/CRAM, bedGraph/WIG/bigWig | `epibert` | `ntv2`, `dnabert2`, `hyenadna`, `caduceus`, `epcot`, `enformer`, `coverage_profile` | Internal model / encoder |
| `lpwgs` | BED/BED.GZ, BAM/CRAM, `cnv_parquet`, bedGraph/WIG/bigWig | `lpwgs_cnv_profile` | `coverage_profile`, `ntv2`, `dnabert2`, `hyenadna`, `caduceus`, `epibert`, `epcot`, `enformer` | Internal model / encoder |
| `ulpwgs` | BED/BED.GZ, BAM/CRAM, `cnv_parquet`, bedGraph/WIG/bigWig | `lpwgs_cnv_profile` | `coverage_profile`, DNA foundation encoders listed above | Internal model / encoder |
| `ctdna_variant` | VCF/VCF.GZ, MAF/MAF.GZ, MAF TSV | `vcf_signature` | `variant_effect_profile` when CADD, SpliceAI, DeepSEA, or similar effect scores exist | Internal model / encoder |
| `variant` | VCF/VCF.GZ, MAF/MAF.GZ, MAF TSV | `vcf_signature` | `variant_effect_profile` | Internal model / encoder |

## External Method Advisor Registry

| Method/tool | Status | Primary data types | Best used for |
| --- | --- | --- | --- |
| FinaleToolkit | External runtime wrapper | Paired-end cfDNA WGS BAM/CRAM or indexed fragment files | Fragment length, coverage, WPS, DELFI-style features, end motifs, cleavage profiles |
| DELFI-style features | Implemented feature subset | Low-pass paired-end cfDNA WGS fragments | Genomewide fragmentome features and cancer-monitoring style feature matrices |
| cfDNA UniFlow | External runtime wrapper | cfDNA WGS FASTQ/BAM plus workflow configuration | Standardized WGS preprocessing, QC, GC-bias correction, copy-number state estimation, and region signal extraction |
| cfDNAFE | External runtime wrapper | cfDNA WGS/WGBS intermediate files or fragment files | Multi-signal feature extraction across fragmentation, WPS, OCF, CNV, and methylation-derived features |
| EMIT | External runtime wrapper / research | cfDNA end-motif tables | Transformer-based end-motif representation learning and linear-probe cancer-detection experiments |
| DeepFRAG | External runtime wrapper | cfDNA fragment-size distributions with labels | Deep fragment-size probability modeling for supervised cancer-detection experiments |
| CNVkit | External runtime wrapper | Targeted DNA, WES, WGS BAM files | Read-depth CNV detection and visualization |
| CopywriteR-like CNV proxy | Internal executable subset | Interval/bin-count tables with declared exclusions | First-pass depth-normalized CNV screening and segment summaries |
| FACETS / facetsSuite | External runtime wrapper, core FACETS installed separately from pileup resources | Paired tumor-normal WGS/WES/targeted SNP pileups | Allele-specific copy number, purity, ploidy, and LOH |
| PureCN | External runtime wrapper | Targeted short-read DNA or WES BAM/coverage plus optional VCF | Targeted-panel copy number, purity/ploidy, LOH, and SNV classification support |
| BayesCNV | External runtime wrapper | Targeted cfDNA panel coverage/features | Bayesian somatic amplification detection in low-tumor-content targeted cfDNA settings |
| MethylBERT | External runtime wrapper / research | Read-level WGBS or Dorado-called methylation patterns | Transformer-based read classification and methylation deconvolution |
| cfDecon | External runtime wrapper / research source checkout | cfDNA methylation reads or method-specific feature tables | Deep autoencoder-based cell-type deconvolution |
| CelFEER | External runtime wrapper / research source checkout | Read-level cfDNA WGBS methylation | Benchmark-supported read-level methylation deconvolution |
| UXM | External runtime wrapper with binary/resource gaps | Fragment-level methylation states plus atlas resources | Unmethylated-fragment deconvolution of cfDNA tissue fractions |
| MethAtlas | External runtime wrapper / research source checkout | Methylation ratio matrices plus atlas resources | Fast interpretable atlas-based tissue deconvolution |
| cfNOMe | External runtime wrapper / research source checkout | NOMe/cfNOMe-compatible methylation outputs | Tissue-of-origin deconvolution plus nucleosome occupancy summaries |
| MetDecode | External runtime wrapper / research | Marker-region methylated/total CpG counts | Methylation-based cfDNA deconvolution for multi-cancer typing |
| CpGPT / MethylGPT | External runtime wrappers | Compatible methylation matrices and checkpoints | Registered runtime use under the supplied model and assay contract |
| Dorado + modkit | External runtime wrapper for modkit; Dorado remains explicit system/model resource | Nanopore cfDNA POD5/FAST5 or modified-base BAM | Modified-base calling and methylation coordinate extraction |

## LLM Engines For Agent Interaction

These engines are used for natural-language understanding and user assistance. They do not replace the deterministic legality checks, method registry, or local analysis code.

| Backend | Selection | Use |
| --- | --- | --- |
| OpenAI GPT | `auto` (currently `gpt-6.1-terra`) | Default GPT-6.1 Terra choice |
| OpenAI GPT | `gpt-6.2-astra`, `gpt-6.2-sol` | General-purpose agent models |
| OpenAI Healthcare | Explicit Healthcare model ID | Optional configuration for research literature and evidence questions |
| Gemini | Explicit Gemini ID or `/llm use gemini` | Native tool calling. Gemini defaults to `gemini-3.8-flash`. |
| OpenAI GPT | `gpt-6-luna` | Explicit GPT-6 Luna choice |
| Offline diagnostics | `/llm off` | No model calls; not conversational intelligence |

The providers share the workbench conversation and local scientific tools.
GPT-5.6 is absent from the current catalog. Historical explicit GPT-5.6 IDs remain
stored, but requests require a manual supported-model choice; no automatic model
replacement or conversation deletion occurs.
See [OpenAI configuration](../guides/openai-configuration.md) for the current policy.

## Practical Reading Order

- Use this page for a global capability inventory.
- Use [Blood-Signal Encoding](../guides/blood-encoding.md) for encoder defaults and accepted input formats.
- Use [Liquid-Biopsy Method Advisor](liquid-biopsy-methods.md) for external method selection details and references.
- Use [CLI Entrypoints](cli.md) or [Python API](python-api.md) for reproducible command/API calls.

## Current Web interaction guide

For the maintained interaction contract and screenshots, use the [workspace walkthrough](../getting-started/workspace-walkthrough.md), [image/result controls](../guides/images-and-result-actions.md) and [reviewed skills](../guides/professional-skills.md). They distinguish inspection, proposed follow-up, authorized execution and reviewed preferences. The GSE291318 and GSE174302 examples establish their declared input and task scope; each new study retains its own validation requirements.

## Configured experimental method routes

The catalog now has **62 registered methods**: the older 48 advisory/external/proxy entries plus fourteen `implemented_experimental` entries across thirteen upgrade workstreams. The **44 skills** are guidance packages, not 44 engines. “Implemented experimental” means a declared numerical subset has a typed product route; inputs, dependencies, resources/rights, identity, budgets and branch gates still determine readiness.

| Scope | Stable method ID | Required representation | Declared level |
| --- | --- | --- | --- |
| D1 | `cfrna_peak_calling` | Transcript-forward cfRNA alignments | V1; core/CLAM V2 scoped |
| D2 | `cfdna_size_deconvolution` | 1 bp molecular-length histogram | V2 scoped |
| D3 | `cfrna_exai` | Exact original smRNA feature namespace | V1 |
| D4 | `lcms_feature_extraction` | Centroid MS1 mzML plus acquisition roles | V1 |
| D5 | `proteomics_feature_statistics` | DDA/DIA feature-long table and design | V1 submitted assays; pipeline/model references scoped V2 |
| D6 | `ddpcr_clustering` | Two-channel amplitudes; measured controls for target calibration | V1 |
| D7 | `ctdna_read_error_model` | Registered cfDNA BAM/FASTA/background and SNVs | V1 |
| D8 | `cfrna_genellm` | Bounded selected cfRNA reads and exact resources | V1 |
| D9 | `fragmentation_cell_origin` | Molecular fragments and expression reference | V1 |
| D10a | `multiomics_factor_model` | Paired Gaussian molecular views | V2 scoped |
| D10b | `multiomics_supervised_integration` | Complete paired views and training labels | Legacy V1; explicit source profile V2 scoped |
| D11 | `cfrna_target_sequence_detection` | Stranded paired reads and versioned target libraries | V1 |
| D12 | `fragment_length_tumor_fraction` | Qualified region-filtered lengths or own-model counts | V1 |
| D13 | `tumor_informed_cna_monitoring` | Same-patient baseline/query matched bins or BAM | V1 |

The levels apply to specific tested branches, not every upstream feature or clinical validity. Scoped V2 evidence covers D2, the stated Gaussian MOFA branches, the explicit D1 core/CLAM source-profile, the explicit DIABLO source-initialization profile, and D5 eight default/two sharper-control same-model pipeline references. The D1 default/submitted-assay route and submitted D5 assays remain V1; unchanged-default D5 paired/time p/q failures and legacy DIABLO distance failures remain recorded. These scopes do not establish all upstream features or clinical validity. D12 additionally supports a safe persisted independently trained model contract under separate host train/infer scope, with synthetic V1 engineering evidence and no real trained/calibrated model claim. See [exact inputs/outputs/setup/gates](upgrade-method-contracts.md) and [research validation](research-validation.md). D4's diagnostic/filter/drift policy is separate from extraction. D6 can cluster amplitudes without controls; measured-control calibration is required for automatic target-label suggestions and remains unresolved when controls are absent or ambiguous. Suggestions are not human review: accepted partitions require a separate explicit operator-review record. Configuration is not execution.

<!-- BEGIN CHINESE TRANSLATION -->

---

<a id="chinese"></a>

# 液体活检能力矩阵（中文）

本页统一概览当前面向用户的 Liquid Agent 能力，将可调用模型、工具、方法和工作流模块映射到它们处理的液体活检数据类型。

## 状态含义

| 状态 | 含义 |
| --- | --- |
| 内部可执行 | 所需输入存在时，Liquid Agent 可以通过 Python 内核、脚本、Shell、Web API 或自动执行来运行该功能。 |
| 内部模型/编码器 | 模型或确定性编码器已在血液信号编码层注册。 |
| 外部运行时封装 | Liquid Agent 可以通过 `liquid-agent tools` 检查、在可行时安装/准备、冒烟测试和调用该运行时。真实分析仍可能需要模型文件、参考资源、清单或兼容输入文件。 |
| LLM 引擎 | 用于对话、辅助规划、文档上下文、结果解释和恢复建议，不是生物医学信号模型。 |

## 工作流与结果功能

| 功能 | 状态 | 数据或问题类型 | 用户入口 |
| --- | --- | --- | --- |
| 液体活检方法顾问注册表 | 内部可执行 | 片段组学、甲基化、拷贝数、变异、cfRNA、小 RNA、CTC 表格和蛋白质组学的方法/工具问题 | `/methods`、`liquid-agent methods`、`scripts/run_liquid_biopsy_method_advisor.py`、Web Method advice 按钮、Python API |
| 指定工具排名 | 内部可执行 | 明确提及 cfDNAPro、WisecondorX、FinaleMe 或 cfTools 等工具的问题 | 自然语言、`/methods`、CLI、Web API |
| 依赖和手动资源状态 | 内部可执行 | 需要可执行程序、R 包、Python 模块、Java、参考面板、模型文件或代码包的外部方法 | 方法建议 JSON/Markdown 报告 |
| 外部运行时管理器 | 内部可执行 | 选定的内核外 Python、R/Bioconductor、源码、Snakemake 和系统二进制工具 | `liquid-agent tools status/install/smoke/run`、外部工具状态报告 |
| 已提供信号矩阵分析 | 内部可执行 | 已处理 CNV、甲基化、EPIC 类甲基化/未甲基化矩阵，或其他液体活检数值矩阵 | `scripts/run_cfdna_analysis_suite.py`、`scripts/run_cfdna_plot_suite.py`、`/plan`、`/autopilot`、Web 结果 |
| 元数据概况扫描器 | 内部可执行 | CSV、TSV、Excel、Parquet、JSON、JSONL 和 NDJSON 元数据或标签表 | `/metadata`、Web Metadata 卡片、Web 扫描/规划响应、规划器输入 |
| 标签感知规划 | 内部可执行 | 有候选样本标签、分组、响应/状态列或用户选定标签的数据集 | `/plan`、`/metadata use`、Web Change/Ignore 控件；选择无监督、分组或探索性监督模式 |
| 探索性监督建模 | 后端可用时内部可执行 | 具有足够匹配标签的带标签特征存储、嵌入或已处理信号矩阵 | 标准 cfDNA 分析任务；默认 `sklearn_logistic_regression`，较大带标签队列可选 `pytorch_linear_probe` |
| Markdown 优先结果报告 | 内部可执行 | 已完成运行、生成表格、静态图形、方法建议报告和结果评估 | Web Results 面板、`liquid-agent results`、自动执行报告；默认隐藏后端 JSON/TXT/HTML 冗余产物 |
| 智能体规划集成 | 内部可执行 | 含候选血液原始数据、片段组学输出、CNV 输入、覆盖度轨道、变异输入、区域信号表或浏览器轨道类输入的数据集目录 | `/plan`、`/autopilot`、Web 扫描/规划 |
| 感知数据源的 Web 方法建议 | 内部可执行 | 单源或多源 Web 会话 | `POST /api/session/{session_id}/methods/advice` |
| 方法建议文档和提示词示例 | 文档 | 自然语言示例和可复现命令形式 | README、文档站点、脚本手册 |

## 可用工作流模块

### 显式检测契约

这些操作使用经过验证的 `*.assay.json` 声明或控制器的 `configure_assay` 工具，不会仅凭文件名推断，也不会因为加载技能就自动启动。参见[结构定义与限制](../guides/assay-tables.md)。

| 操作 | 已实现引擎 | 边界 |
| --- | --- | --- |
| 数字 PCR 已接受分区 | 占据率浓度和变换后的精确二项分布 95% 区间 | 不进行原始液滴门控、双重检测拟合或临床检出阈值判定 |
| CTC 已接受计数/体积 | 每 mL 细胞数和精确泊松 95% 区间 | 不进行基于图像的身份判定或富集校正 |
| RNA、蛋白质、代谢物和 EV 已处理矩阵 | 缺失情况、分布、样本/特征 QC、有界 PCA 和热图 | 不进行原始仪器信号鉴定或生物来源验证 |
| 甲基化 beta 矩阵 | 范围验证、缺失情况和样本/探针展示 | 不进行 IDAT 归一化、转化 QC 或 DMR 拟合 |
| 独立组 RNA 原始计数 | PyDESeq2、Wald 检验和校正后的 p 值 | 需要单独明确请求；不支持配对/批次/时间设计；需要实验重复 |

每项完成的操作都会产生 Markdown 报告、真实 PNG/CSV 输出和来源记录。可选依赖在使用时检查。

### 现有工作流模块

| 工作流模块 | 状态 | 主要数据类型 | 主要入口 | 典型输出 |
| --- | --- | --- | --- | --- |
| 数据集/数据源扫描 | 内部可执行 | 目录、文件、多个已附加液体活检数据源 | `/use`、`/sources`、Web 数据源管理器、`scan_project_profile(...)` | 检测到的信号候选、标签、输出和数据源清单 |
| 血液信号预处理 | 内部可执行 | BED/BED.GZ、峰文件、BAM/CRAM、VCF/MAF、CSV/TSV/parquet 变异表 | `/preprocess` 风格自然语言、自动执行、`scripts/preprocess_*_signal.py`、Python API | 清理后的区间、区域信号表、分箱计数、分段、染色体臂负荷、规范化变异表和摘要 |
| 血液信号编码 | 内部可执行 | cfChIP/cfMeDIP/MeDIP 区间或比对文件、LPWGS/ULPWGS 区间或 CNV 表、VCF/MAF 变异表、连续轨道 | `/blood`、自然语言、`scripts/encode_*_features.py`、Python API | 特征存储、编码器摘要和可复用样本向量 |
| 标准 cfDNA 分析 | 内部可执行 | 特征存储、片段组学摘要、甲基化代理表、CNV 目录、区域信号表、已提供 CNV/甲基化/信号矩阵、标签 | `scripts/run_cfdna_analysis_suite.py`、自动执行、Python API | 距离/相关性/离群点摘要、分组指标、已提供矩阵摘要和模块摘要 |
| 标准 cfDNA 可视化 | 内部可执行 | 特征存储、元数据/标签、片段组学摘要、甲基化代理表、CNV 目录、已提供 CNV/甲基化/信号矩阵 | `scripts/run_cfdna_plot_suite.py`、自动执行、Python API | UMAP/t-SNE/PCA 散点图、热图、分组图、已提供矩阵 PNG 输出、Markdown 报告静态图形，以及 Python 可选 Plotly HTML 文件 |
| 原始信号可视化 | 内部可执行 | 片段目录、CNV/分箱目录、覆盖度轨道、区域信号表、变异输入、末端基序表、位点表 | `scripts/run_cfdna_raw_signal_suite.py`、自动执行、Python API | 片段长度图、全基因组概况、样本/分箱热图、区域元曲线、VAF 图、基序图、浏览器轨道清单，以及 Python 可选 Plotly HTML 文件 |
| 原始信号数值分析 | 内部可执行 | 片段目录、CNV/分箱目录、覆盖度轨道、区域信号表、变异输入、末端基序表、样本时间表、浏览器轨道文件 | `scripts/run_cfdna_raw_signal_analysis_suite.py`、自动执行、Python API | 片段组学指标、CNV 摘要、染色体臂负荷、VAF 摘要、纵向摘要、浏览器轨道摘要和数值报告 JSON |
| 方法/工具建议 | 内部可执行 | 数据集目录和自然语言方法问题 | `/methods`、CLI、Web API、Python API | `liquid_biopsy_method_advice.json`、`liquid_biopsy_method_advice.md` |
| 结果审阅和报告摘要 | 内部可执行 | 已有 Liquid Agent 输出和报告 | `/review`、自动执行最终阶段、Python API | 汇总审阅 JSON/TXT 和后续操作 |

## 预处理配置

| 信号类型 | 支持的输入 | 默认配置 | 其他可调用配置 | 主要数据产物 |
| --- | --- | --- | --- | --- |
| `cfchip_seq` | BED/BED.GZ、narrowPeak/broadPeak/gappedPeak、BAM/CRAM | `cfchip_interval_cleanup` | `cfchip_panel_summary`、`cfchip_background_aware` | 清理后的区间、可选区域面板摘要、可选背景归一化摘要 |
| `cfmedip_seq` | BED/BED.GZ、narrowPeak/broadPeak/gappedPeak、BAM/CRAM | `cfmedip_interval_cleanup` | `cfmedip_panel_summary`、`cfmedip_scale_normalized_panel` | 清理后的区间、甲基化面板摘要、可选尺度归一化摘要 |
| `medip_seq` | BED/BED.GZ、narrowPeak/broadPeak/gappedPeak、BAM/CRAM | `medip_interval_cleanup` | `medip_panel_summary`、`medip_scale_normalized_panel` | 与 cfMeDIP 类甲基化富集相同的路径 |
| `lpwgs` | BED/BED.GZ、BAM/CRAM | `lpwgs_interval_cleanup` | `lpwgs_cleanup_only`、`lpwgs_gc_corrected` | 清理后的区间、全基因组分箱、有注释时的校正分箱、分段和染色体臂负荷 |
| `ulpwgs` | BED/BED.GZ、BAM/CRAM | `ulpwgs_interval_cleanup` | `ulpwgs_cleanup_only`、`ulpwgs_gc_corrected` | 与 LPWGS 相同的路径，针对超低深度数据调整 |
| `ctdna_variant` | VCF/VCF.GZ、MAF/MAF.GZ、MAF TSV、CSV/TSV/parquet 表 | `variant_table_qc` | `variant_strict_somatic`、`variant_matched_normal` | 规范化变异表、保守过滤，以及提供匹配正常样本时的重叠过滤 |
| `variant` | VCF/VCF.GZ、MAF/MAF.GZ、MAF TSV、CSV/TSV/parquet 表 | `variant_table_qc` | `variant_strict_somatic`、`variant_matched_normal` | 与 ctDNA 变异预处理相同的路径 |

## 内部编码器和模型

| 信号类型 | 数据类型 | 默认编码器/模型 | 可选编码器/模型 | 状态 |
| --- | --- | --- | --- | --- |
| `cfchip_seq` | BED/BED.GZ、峰文件、BAM/CRAM、bedGraph/WIG/bigWig | `ntv2` | `dnabert2`、`hyenadna`、`caduceus`、`epibert`、`epcot`、`enformer`、`coverage_profile` | 内部模型/编码器 |
| `cfmedip_seq` | BED/BED.GZ、峰文件、BAM/CRAM、bedGraph/WIG/bigWig | `epibert` | `ntv2`、`dnabert2`、`hyenadna`、`caduceus`、`epcot`、`enformer`、`coverage_profile` | 内部模型/编码器 |
| `medip_seq` | BED/BED.GZ、峰文件、BAM/CRAM、bedGraph/WIG/bigWig | `epibert` | `ntv2`、`dnabert2`、`hyenadna`、`caduceus`、`epcot`、`enformer`、`coverage_profile` | 内部模型/编码器 |
| `lpwgs` | BED/BED.GZ、BAM/CRAM、`cnv_parquet`、bedGraph/WIG/bigWig | `lpwgs_cnv_profile` | `coverage_profile`、`ntv2`、`dnabert2`、`hyenadna`、`caduceus`、`epibert`、`epcot`、`enformer` | 内部模型/编码器 |
| `ulpwgs` | BED/BED.GZ、BAM/CRAM、`cnv_parquet`、bedGraph/WIG/bigWig | `lpwgs_cnv_profile` | `coverage_profile`、上面列出的 DNA 基础编码器 | 内部模型/编码器 |
| `ctdna_variant` | VCF/VCF.GZ、MAF/MAF.GZ、MAF TSV | `vcf_signature` | 存在 CADD、SpliceAI、DeepSEA 或类似效应得分时使用 `variant_effect_profile` | 内部模型/编码器 |
| `variant` | VCF/VCF.GZ、MAF/MAF.GZ、MAF TSV | `vcf_signature` | `variant_effect_profile` | 内部模型/编码器 |

## 外部方法顾问注册表

| 方法/工具 | 状态 | 主要数据类型 | 最适用途 |
| --- | --- | --- | --- |
| FinaleToolkit | 外部运行时封装 | 双端 cfDNA WGS BAM/CRAM 或已索引片段文件 | 片段长度、覆盖度、WPS、DELFI 类特征、末端基序和切割概况 |
| DELFI 类特征 | 已实现特征子集 | 低深度双端 cfDNA WGS 片段 | 全基因组片段组特征和癌症监测类特征矩阵 |
| cfDNA UniFlow | 外部运行时封装 | cfDNA WGS FASTQ/BAM 和工作流配置 | 标准化 WGS 预处理、QC、GC 偏倚校正、拷贝数状态估计和区域信号提取 |
| cfDNAFE | 外部运行时封装 | cfDNA WGS/WGBS 中间文件或片段文件 | 片段化、WPS、OCF、CNV 和甲基化衍生特征的多信号提取 |
| EMIT | 外部运行时封装/研究 | cfDNA 末端基序表 | 基于 Transformer 的末端基序表征学习和线性探针癌症检测实验 |
| DeepFRAG | 外部运行时封装 | 带标签的 cfDNA 片段长度分布 | 用于监督癌症检测实验的深度片段长度概率建模 |
| CNVkit | 外部运行时封装 | 靶向 DNA、WES、WGS BAM 文件 | 读取深度 CNV 检测和可视化 |
| CopywriteR-like CNV 代理 | 内部可执行子集 | 明确排除区域的区间/分箱计数表 | 首轮深度归一化 CNV 筛查及分段摘要 |
| FACETS / facetsSuite | 外部运行时封装，核心 FACETS 与 pileup 资源分别安装 | 配对肿瘤-正常 WGS/WES/靶向 SNP pileup | 等位基因特异性拷贝数、纯度、倍性和 LOH |
| PureCN | 外部运行时封装 | 靶向短读长 DNA 或 WES BAM/覆盖度，可选 VCF | 靶向面板拷贝数、纯度/倍性、LOH 和 SNV 分类支持 |
| BayesCNV | 外部运行时封装 | 靶向 cfDNA 面板覆盖度/特征 | 低肿瘤含量靶向 cfDNA 条件下的贝叶斯体细胞扩增检测 |
| MethylBERT | 外部运行时封装/研究 | 读段级 WGBS 或 Dorado 检测的甲基化模式 | 基于 Transformer 的读段分类和甲基化去卷积 |
| cfDecon | 外部运行时封装/研究源码检出 | cfDNA 甲基化读段或方法特定特征表 | 基于深度自编码器的细胞类型去卷积 |
| CelFEER | 外部运行时封装/研究源码检出 | 读段级 cfDNA WGBS 甲基化 | 有基准测试支持的读段级甲基化去卷积 |
| UXM | 外部运行时封装，存在二进制/资源缺口 | 片段级甲基化状态和图谱资源 | 基于未甲基化片段的 cfDNA 组织比例去卷积 |
| MethAtlas | 外部运行时封装/研究源码检出 | 甲基化比例矩阵和图谱资源 | 快速、可解释的基于图谱的组织去卷积 |
| cfNOMe | 外部运行时封装/研究源码检出 | NOMe/cfNOMe 兼容甲基化输出 | 组织来源去卷积和核小体占据摘要 |
| MetDecode | 外部运行时封装/研究 | 标记区域甲基化/总 CpG 计数 | 用于多癌种分类的甲基化 cfDNA 去卷积 |
| CpGPT / MethylGPT | 外部运行时封装 | 兼容的甲基化矩阵及检查点 | 在提供的模型及 assay 契约内调用已登记运行时 |
| Dorado + modkit | modkit 有外部运行时封装；Dorado 仍是需明确提供的系统/模型资源 | Nanopore cfDNA POD5/FAST5 或修饰碱基 BAM | 修饰碱基检测和甲基化坐标提取 |

## 智能体交互 LLM 引擎

这些引擎用于自然语言理解和用户辅助，不替代确定性的合法性检查、方法注册表或本地分析代码。

| 后端 | 选择 | 用途 |
| --- | --- | --- |
| OpenAI GPT | `auto`（当前为 `gpt-6.1-terra`） | 默认选择 GPT-6.1 Terra |
| OpenAI GPT | `gpt-6.2-astra`、`gpt-6.2-sol` | 通用智能体模型 |
| OpenAI Healthcare | 显式 Healthcare 模型 ID | 用于科研文献和证据问题的可选配置 |
| Gemini | 显式 Gemini ID 或 `/llm use gemini` | 支持原生工具调用，Gemini 默认使用 `gemini-3.8-flash`。 |
| OpenAI GPT | `gpt-6-luna` | 明确选择 GPT-6 Luna |
| 离线诊断 | `/llm off` | 不调用模型；不提供智能对话 |

两个服务商共用工作台对话和本地科研工具。GPT-5.6 不再列入当前目录；历史显式 GPT-5.6 ID 保留，但需用户手动选择支持的模型后才能请求，不会自动替换模型或删除对话。当前策略参见 [OpenAI 配置](../guides/openai-configuration.md)。

## 建议阅读顺序

- 使用本页了解完整能力清单。
- 使用[血液信号编码](../guides/blood-encoding.md)了解编码器默认设置和可接受输入格式。
- 使用[液体活检方法顾问](liquid-biopsy-methods.md)了解外部方法选择细节和参考资料。
- 使用 [CLI 入口](cli.md)或 [Python API](python-api.md)查阅可复现的命令/API 调用。

## 当前 Web 交互指南

具体交互约定和截图见[工作区图文操作](../getting-started/workspace-walkthrough.md)、[图片与结果按钮](../guides/images-and-result-actions.md)、[技能审阅](../guides/professional-skills.md)，明确区分查看、提出后续建议、授权执行和审阅偏好。GSE291318／GSE174302 的真实多步骤证据见长程任务验证，不能据此推断全部数据集或临床使用均已验证。

## 配置后的实验性方法路径

目录现有 **62 个注册方法**：既有 48 个建议/外部/代理条目，加上 13 项升级工作中的 14 个 `implemented_experimental` 条目。**44 个技能**是指导包，不是 44 个引擎。“实验性已实现”指声明数值子集拥有类型化产品入口；输入、依赖、资源/权利、身份、预算和分支门槛仍决定就绪。

| 范围 | 稳定 method ID | 输入表示要求 | 声明级别 |
| --- | --- | --- | --- |
| D1 | `cfrna_peak_calling` | 转录本正向 cfRNA 比对 | V1；core/CLAM限定V2 |
| D2 | `cfdna_size_deconvolution` | 1 bp 分子长度直方图 | V2 scoped |
| D3 | `cfrna_exai` | 精确原 smRNA 特征命名空间 | V1 |
| D4 | `lcms_feature_extraction` | 质心 MS1 mzML 与采集角色 | V1 |
| D5 | `proteomics_feature_statistics` | DDA/DIA 特征长表及设计 | 提交检测 V1；流程/模型参考限定 V2 |
| D6 | `ddpcr_clustering` | 双通道幅度；靶标校准要求实测控制 | V1 |
| D7 | `ctdna_read_error_model` | 注册 cfDNA BAM/FASTA/背景与 SNV | V1 |
| D8 | `cfrna_genellm` | 有界选择 cfRNA 读段与精确资源 | V1 |
| D9 | `fragmentation_cell_origin` | 分子片段与表达参考 | V1 |
| D10a | `multiomics_factor_model` | 配对 Gaussian 分子视图 | V2 scoped |
| D10b | `multiomics_supervised_integration` | 完整配对视图与训练标签 | 旧默认 V1；明确源 profile 限定 V2 |
| D11 | `cfrna_target_sequence_detection` | 有向配对读段与版本化靶库 | V1 |
| D12 | `fragment_length_tumor_fraction` | 合格区域过滤长度或自主模型计数 | V1 |
| D13 | `tumor_informed_cna_monitoring` | 同患者 baseline/query 匹配 bin 或 BAM | V1 |

级别仅针对测试分支，不代表原方法所有功能或临床有效。限定V2证据包括D2、明确的Gaussian MOFA分支、D1显式core/CLAM source-profile、DIABLO 明确源初始化 profile 及 D5 八个默认/两个更精确控制相同原模型流程参考。D1 默认/提交检测路径和任意提交 D5 检测仍为 V1，D5 配对/时间原默认 p/q 失败及 DIABLO 旧默认距离失败保留；这些范围不代表所有上游功能或临床有效。D12 另支持安全持久自主模型契约，训练/推断分别审查，目前仅合成 V1 工程证据，不声称已有真实训练/校准模型。参见[精确输入/输出/配置/门槛](upgrade-method-contracts.md)和[研究验证](research-validation.md)。D4诊断/过滤/漂移策略与提取分开。D6无控制时仍可对幅度聚类；自动靶标标签建议要求实测控制校准，缺控制或歧义时保持未确定。建议不等于人工审阅：接受分区须另有明确操作员复核记录。配置不执行。
