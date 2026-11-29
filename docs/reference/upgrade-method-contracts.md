<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Upgrade method contracts

The available research catalogue includes 14 registered routes across 13 method families; MOFA+ and DIABLO are separate routes. The catalog also retains older advisory/external methods. A catalog entry is not an installed dependency, an available reference, permission to use resources or evidence of clinical validation. The independently trained length model is an additional branch of the existing fragment-length method, not another counted workstream.

V1 denotes engineering/analytic evidence; V2 denotes scoped original-reference numerical correspondence. Read the [validation reference](research-validation.md) before interpreting these levels. CPU is the supported upgrade baseline; these routes do not execute an R/TensorFlow/old-environment algorithm fallback.

## Methods and primary sources

| Stable method ID | Implemented route/source baseline | Current declared level |
| --- | --- | --- |
| `cfrna_peak_calling` | Independent core with an explicit source-core/CLAM profile; [paper](https://doi.org/10.1186/s13059-025-03590-x), [fixed source](https://github.com/lulab/cfPeak/tree/2525d38e47ef60dfd8b9ccdb27486cc00e2b17af) | Submitted assays V1; source-core/CLAM numerical subsets scoped V2 |
| `cfdna_size_deconvolution` | Author Lorentzian port; [fixed MIT source](https://github.com/nrlab-CRUK/cfDNA_size_deconvolution/tree/4222ad723fcd4cc8e9f805ae83ce6677931ade66) | V2 on scoped author histograms |
| `cfrna_exai` | Original CPU Exai smRNA representation; [paper](https://www.nature.com/articles/s42256-025-01148-x), [source](https://github.com/exai-oss/exai-1/tree/8d044e5a46d22b0aae128f90d7f96cc7f6d6e7b1) | V1; original-resource/reference scope |
| `lcms_feature_extraction` | Native asari-metabolomics 1.18.5 adapter; [paper](https://doi.org/10.1038/s41467-023-39889-1), [release](https://pypi.org/project/asari-metabolomics/1.18.5/) | V1; technical real-material scope separate |
| `proteomics_feature_statistics` | MSstats-derived Python statistics; [4.0 paper](https://doi.org/10.1021/acs.jproteome.2c00834), [4.0.1 source](https://github.com/Vitek-Lab/MSstats/tree/afa9e582440e4f400953e760d8e7a1e6e0cd7435) | Submitted assays V1; eight default and two sharper-control same-model references scoped V2 |
| `ddpcr_clustering` | Independent two-channel ensemble suggestions; [paper](https://doi.org/10.1093/bioinformatics/bty136), [ddPCRclust 1.0.1 source](https://github.com/bgbrink/ddPCRclust/tree/24dbdce3b357a2863a1e281a8cc35bbe84343f09) | V1; human review required |
| `ctdna_read_error_model` | DREAMS-derived PyTorch error/registered SNV core; [paper](https://doi.org/10.1186/s13059-023-02920-1), [source](https://github.com/JakobSkouPedersenLab/dreams/tree/7b71930bc013a848977f35c5d345316414b94de7) | V1; original assay/clinical calibration pending |
| `cfrna_genellm` | Source-specific CPU GeneLLM encoder/occupancy; [paper](https://doi.org/10.1038/s41467-026-74411-3), [original archive](https://zenodo.org/records/18822017) | V1; explicit score-aggregation repair |
| `fragmentation_cell_origin` | Independent WPS/FFT/reference-ranking mathematics; [paper](https://doi.org/10.1038/s41467-024-46435-0), [source](https://github.com/JorisVermeeschLab/cfDNA_cell_of_origin/tree/fe3d5a647f2397dfa7aab40a2495a70bd28959de) | V1; full WGS/reference oracle pending |
| `multiomics_factor_model` | Native mofapy2 0.7.5, Gaussian single-group MOFA+; [paper](https://doi.org/10.1186/s13059-020-02015-1), [source](https://github.com/bioFAM/mofapy2) | Training V2 for two Gaussian reference branches; optional frozen held-out extension V1 |
| `multiomics_supervised_integration` | Independent DIABLO block sparse PLS-DA; [paper](https://doi.org/10.1093/bioinformatics/bty1054), [mixOmics source](https://github.com/mixOmicsTeam/mixOmics/tree/985acdcb148cb18a153196cc7567c8a23df8a77e) | Legacy default V1; explicit source-compatible majority profile scoped V2; training-weighted extension V1 |
| `cfrna_target_sequence_detection` | Source-derived stranded target evidence; [fixed FastNeo source](https://github.com/yashumayank/FastNeo/tree/57556da3c64eaeb8037df822a142fb0caf475435) | V1; final fixture columns agree, historical stages differ |
| `fragment_length_tumor_fraction` | Non-default original Fragle research; separate own-model train/infer; [paper](https://www.nature.com/articles/s41551-025-01370-3), [source](https://github.com/skandlab/FRAGLE/tree/3212220151e4250cd8eeb5f26f50c17b878a55da) | V1; own persistence tested with synthetic data only |
| `tumor_informed_cna_monitoring` | Independent paper-derived CNA normalization/segmentation/similarity; [paper](https://link.springer.com/article/10.1038/s44321-026-00399-4) | V1; normalization, segmentation and patient-matched similarity |

## Actual input and result boundaries

**cfRNA peaks.** Require transcript-forward single-end cfRNA fragments or BAM, matching transcript FASTA/annotation, explicit alignment/strand/duplicate/multimap policies and biological sample roles. Default version1 remains the independent V1 route. Version2 requires `algorithm_profile:cfpeak_source_core_2525d38_v2` and explicit `assignment_strategy:already_unit_assigned` or `clam_source_window_2525d38_v2`. CLAM requires complete declared candidate tables; primary BAM cannot supply missing alternate hits. Expected assignment probabilities and independent per-candidate Bernoulli selections are separate: a read may select zero or multiple alignments. Supervised discovery uses training patients only. The source profile freezes exact deduplicated discovered intervals and declares all-overlap counting; this is not original recurrent consensus. Outputs retain sample peaks, counts, QC, actual sample figures and coordinate/assignment provenance. The executable profile retains its declared source-core and assignment scope.

**Size decomposition.** Require actual molecular lengths in adjacent 1 bp bins with declared bp/counts-or-frequency units. Ordinary, width-constrained and author residual-offset L2 fits return components, local fit uncertainty, full curves, residuals and identifiability warnings. Areas are mathematical fitted quantities, not tumour fractions or cell composition. Coverage/centre tracks and RNA fragment lengths are incompatible.

**Exai and GeneLLM.** Exai requires the original ordered 7,349 smRNA features and author log1p-CPM conditioning namespace. GeneLLM instead consumes declared processed human plasma cfRNA FASTQ streams with fixed stored orientation/mate policy, bounded selected reads, original vocabulary/resources and batch layout. Its last padded-position pooling is retained; read length/order/batch changes may change the representation. Default output is a representation. Optional qualified scores use an explicitly repaired ensemble mean-Softmax path because the released wrapper has an invalid dimension operation; they are not an unchanged working-wrapper oracle or calibrated probabilities. Unknown physical assay/overlap remains reference-only; no fake `get_seq` biomarker attribution is produced.

**LC-MS.** Require centroid mzML MS1 spectra, explicit plasma/serum, one polarity/chromatography/batch, injection order and biological/blank/pooled-QC roles. Outputs are full/preferred unidentified feature tables, TIC/EIC, alignment/QC diagnostics, report and hashes. Extraction does not implicitly identify compounds, convert vendor RAW, blank-filter or correct drift. A separate declared `lcms-qc` policy can inspect an actual completed extraction; correction requires enough eligible same-pool QC injections and interior order support. The independent LOWESS policy is not original asari or exact Dunn QC-RLSC conformity.

**Proteomics.** Require feature-level long tables or supported MaxQuant precursor/Spectronaut fragment exports or the explicit bounded OpenSWATH transition-area export, physical runs, biological subjects, linear intensity and named contrasts. Declare `complete_only`, `observed_only` or `censored_aft`; zero/missing/censor provenance is retained. Log2 processing, selected median normalization/Tukey median polish, AFT and independent/paired/categorical time-course variance/contrast branches are implemented at V1. Never drop subjects/time or replace unsupported designs with a generic matrix t-test/MixedLM. Non-estimable contrasts remain unavailable; controlled mixtures support technical, not population, inference.

The explicitly selected controlled-mixture branch requires one declared source label per condition and at least two physical technical injections per condition; a shared original source label does not become multiple patients. The original median-polish kernel has a separate early receipt. Later fixed MSstats 4.0.1/Convert 1.2.2 references cover eight unchanged-default cases, including converter axes/intensities, normalization, Gaussian AFT, summaries and complete contrast/SE/DF/BH families. Paired/time technical designs have a separately declared same-original-model reference with sharper public lme4 controls; their default strict p/q failures remain preserved. Unequal-repeat and whole-condition-missing policy branches are outside this correspondence claim. Product execution remains Python-only. Aggregate protein intensity matrices can use existing generic QC, but cannot substitute for canonical feature-level input.

**ddPCR.** Require actual ordered two-channel amplitude exports, Bio-Rad QX100/QX200 identity and well/material declarations. Clustering can run without controls, retaining unknown calibration and unresolved labels. Actual negative/single-positive controls and target patterns are required for measured-control calibration and automatic target-label suggestions. Outputs retain three clustering-family suggestions, rain/ambiguity, QC and an unsigned review template. Operator-reviewed immutable decisions are required before accepted partition counts. Concentration conversion needs separately known effective volume/dilution and uncertainty; clustering or a claimed reviewer name cannot establish clinical MRD status.

The Web **Review droplets** action resolves the exact current-conversation classification artifact and both its file and content hashes. Saving requires an explicit operator confirmation, evidence, event decisions and a consecutive prior-review hash. It publishes a new immutable review/count/Poisson/report result; model-provided permission flags cannot authorize this action. Known effective partition volume and dilution must already be present in the frozen well declaration. See the [local review sequence](../getting-started/web-ui.md#ddpcr-human-review).

**Read errors.** Require indexed cfDNA BAM, FASTA, panel/exclusions, actual patient/molecule registration and known assay/UMI conventions. Training and validation patients/molecules remain separate; unsampled validation evaluates background calibration. Inference uses a registered frozen numeric model with matching architecture, feature and assay provenance. Product scope is registered SNV evidence with a matching assay model; likelihood/mixture parameters retain their research interpretation.

**Fragmentation origin.** Require real molecular BED intervals or proper-paired WGS BAM, build/annotation-matched gene windows and expression reference with explicit scale/transform/partitions. Outputs include WPS/spectra, reference correlation ranks and conditional gene-resampling diagnostics. Gene resampling is not independent patient validation; ranks are not calibrated tissue percentages, contamination diagnosis, tumour primary site or metastasis.

**MOFA+ and DIABLO.** Require an actual patient/draw/aliquot pairing table, per-view assay/scale/transform, explicit completed QC/batch review and train/held-out roles. Row order never establishes pairing. MOFA Gaussian single-group discovery retains missing cells/views and exports factors/loadings/variance/reconstruction; explicit `infer_heldout_factors: true` additionally freezes and reloads training preprocessing, W posterior moments and noise precision to infer declared held-out factors without updating the model (independent V1). Missing observations are not zero; mean-field variance is not clinical uncertainty. DIABLO requires complete views and categorical training labels, explicit design/keepX, and freezes preprocessing/features before held-out projection. Optional tuning uses patient-group training folds only. DIABLO defaults to `legacy_numpy_positive_svd_v1` (V1). Explicit `initialization_profile: mixomics_6_32_spectra_0_16_k1_no_restart_v1` selects source-compatible first-expansion initialization; `convergence_tolerance` defaults to `1e-6`, while the three original V2 references used `1e-12`, two components, keepX 8 and two/three views. The selected source-compatible first-expansion profile retains its fixed numerical contract. Majority voting remains default. Explicit `prediction_vote: training_correlation_weighted` uses training component correlations only, rejects negative/degenerate weights and retains tied/ambiguous abstention (independent V1, not complete original weighted-vote parity). Conservative abstention differs from native ambiguous tokens. Its selected features, centroid votes/distances and confusion are not calibrated probabilities; neither route is replaced with generic CCA.

New MOFA/DIABLO configurations declare `view_order`, listing every molecular view exactly once. DIABLO design and tuning matrices follow that explicit row/column order; reordering JSON object keys cannot change it. Block order can affect sequential optimization and must not be chosen using held-out performance. Owned snapshots and task identities bind the order. Historical manifests without this field preserve their stored block order and previous results.

**Target reads.** Require actual stranded paired cfRNA FASTQ (R1-forward/R2-reverse) and versioned nullomer/annotation/native mapper index resources. Separate read, read-pair, both-mate, reference-homology and ambiguity evidence is retained. Coordinate duplicate removal is not UMI consensus, and multiple overlapping hits are not independent molecules. Empty valid output means no reportable support under those references/filters, not absence of cancer. HLA binding, antigen presentation and immunogenicity are not inferred.

**Length TF branches.** Original Fragle uses exact external HT/LT/selector resources and assembly-region-filtered paired fragment lengths; low coverage withholds its primary fraction. Own training instead uses explicit 350 integer length-bin count columns, actual reviewed assembly regions, exact sample/subject registration, independent 0–1 fraction labels and complete subject-disjoint train/validation sets. The fixed own architecture is saved as inert JSON/numeric NPY arrays; no generic saved executable or original weights are loaded. Restart predictions agree in synthetic tests. Inference requires its immutable own-model SHA and compatible assay/source kind/regions/normalization; actual same-workspace models can be selected with an explicit owned model/owner-manifest reference. Synthetic scores are never qualified TF points. Real independent training labels, external accuracy, propagated reference uncertainty/CI and clinical MRD LoD are still missing.

**CNA monitoring.** Require an informative patient-matched baseline, separately drawn query plasma, reviewed genome/bin/GC/mappability/replication/neutral references, depth, batch and clone-evolution assumptions. Both actual BAM/bin-count preparation and explicitly reviewed processed-bin scopes are distinct. Outputs include independent normalization/segmentation diagnostics, similarity, eight descriptive significance features and a conditional fraction only with an assessed reference fraction. Neutral query and noninformative baseline are different cases. Ambiguous original defaults are explicit independent choices, not original informCNA conformity. The outputs are descriptive patient-matched research summaries; a paper's reported point is not an MRD LoD.

## Setup and controlled execution

The optional extras are `cfpeak`, `size-deconvolution`, `cfrna-exai`, `metabolomics`, `proteomics-statistics`, `ddpcr-clustering`, `ctdna-error-model`, `cfrna-genellm`, `fragmentation-origin`, `multiomics-mofa`, `multiomics-diablo`, `cfrna-targets`, `fragment-length-tf` and `cna-monitoring`. Install only the compatible extras you need in the agent runtime; dependency presence does not fetch or authorize references/weights. Python 3.11+ is the project baseline; absent optional Torch blocks neural execution instead of a hidden fallback.

| CLI entry | Contract |
| --- | --- |
| `cfrna-peaks`, `size-deconvolution`, `lcms-features`, `proteomics-statistics`, `ddpcr-clustering`, `dreams-research`, `fragmentation-origin`, `multiomics`, `cfrna-targets`, `cna-monitoring` | Explicit method manifest and `--output <new-run>`; supported source inputs are snapshotted according to that adapter |
| `exai-reference`, `genellm-research`, `fragle-research` | Already controller-owned manifest, reviewed original resource scope, new output inside its owner workspace |
| `length-model` | Already owned independent train/infer manifest, `--workspace <owner>`, purpose-specific reviewed scope, `--output <new-owner-analysis/methods-run>` |
| `ddpcr-review` | Exact unchanged classification and actual reviewed decision; `--confirm-human-review` is an operator action, not automatic acceptance |
| `lcms-qc` | Owned policy selecting an exact completed extraction, `--workspace <owner>` and a new owner output |

All routes preserve inputs/previous runs, hash actual declared roles, validate supported representations, expose cancel/deadline/resource bounds and require complete hashed artifacts before reuse. Check the method's own limits; cooperative array/byte/time bounds are not universal OS RSS enforcement. Configuration and readiness start no analysis. A blocked or unscored result is distinct from a biological negative result.

## Code, models and data rights are separate

Original-resource Exai, GeneLLM and Fragle paths are blocked without an existing host-reviewed exact resource/configuration scope. Exai's GPL software and NC-ND archive are separate. GeneLLM's paper MIT statement, CC-BY archive metadata and missing archive LICENSE are recorded separately. Fragle's NC-SA source/regions/weights remain restricted external inputs; owning new network weights does not erase those regional-resource rights. Independent length training and inference require different host purposes, neither borrowed from original conformity.

cfPeak GPL/CLIPper restrictions, DREAMS GPL, MSstats/ddPCRclust Artistic terms, mofapy2 LGPL, mixOmics GPL and FastNeo Apache provenance remain attached to their actual scopes; software terms do not automatically cover participant cohorts, public examples or database redistribution. informCNA academic-only algorithm/model was not used in the independent mathematical implementation. A public record with no payload is not an available dilution reference. Missing rights/resources remain gates; this page grants no permission or clinical-use authorization.


## 18 October capability extensions

See the [available capabilities and research subsets](capability-status.md). Gaussian MOFA now optionally infers declared held-out factors from a saved/reloaded frozen training model; complete-view DIABLO optionally uses training-correlation-weighted centroid votes. Both new extensions have independent V1 scope; default training/majority routes and historical results remain.

OpenSWATH aggregate exports now have an explicit bounded `dia_openswath` / `openswath` converter: matched annotation/area vectors, declared physical Run/Condition/BioReplicate and target `m_score <= 0.01`. It preserves filtered/missing observations and opaque transition IDs; it does not infer product charge, patients or fractions. This converter has independent V1 scope, separate from the older converter reference claims.

<!-- BEGIN CHINESE TRANSLATION -->

---
<a id="chinese"></a>
# 升级方法契约

截至 2026 年 10 月 3 日，升级包括 13 个工作项和 14 个注册实验性路径；MOFA+ 与 DIABLO 是两个独立路径。目录还保留旧的指导/外部方法。目录条目不等于依赖已安装、参考可用、资源有使用许可或方法已临床验证。独立自有长度模型是现有片段长度方法的另一分支，不另算工作项。

V1 表示工程/解析证据，V2 表示明确范围的原参考数值符合。解释前阅读[验证参考](research-validation.md)。升级以 CPU 为基线，不通过 R/TensorFlow/旧环境包装器执行算法。正式标识与命令保持英文。

## 方法与主要来源

| 稳定 method ID | 实现与来源基线 | 当前声明级别 |
| --- | --- | --- |
| `cfrna_peak_calling` | 独立核心与明确源核心/CLAM profile；[论文](https://doi.org/10.1186/s13059-025-03590-x)、[固定来源](https://github.com/lulab/cfPeak/tree/2525d38e47ef60dfd8b9ccdb27486cc00e2b17af) | 提交 assay 为 V1；源核心/CLAM 数值子集限定 V2 |
| `cfdna_size_deconvolution` | 作者 Lorentzian 移植；[固定 MIT 来源](https://github.com/nrlab-CRUK/cfDNA_size_deconvolution/tree/4222ad723fcd4cc8e9f805ae83ce6677931ade66) | V2，限定作者直方图 |
| `cfrna_exai` | 原 CPU smRNA 表示；[论文](https://www.nature.com/articles/s42256-025-01148-x)、[固定代码](https://github.com/exai-oss/exai-1/tree/8d044e5a46d22b0aae128f90d7f96cc7f6d6e7b1) | V1，原资源参考范围 |
| `lcms_feature_extraction` | asari 1.18.5 原生适配；[论文](https://doi.org/10.1038/s41467-023-39889-1)、[发布版本](https://pypi.org/project/asari-metabolomics/1.18.5/) | V1，技术材料证据单列 |
| `proteomics_feature_statistics` | MSstats-derived Python；[论文](https://doi.org/10.1021/acs.jproteome.2c00834)、[4.0.1 固定代码](https://github.com/Vitek-Lab/MSstats/tree/afa9e582440e4f400953e760d8e7a1e6e0cd7435) | 提交检测 V1；八个默认及两个更精确控制相同原模型参考限定 V2 |
| `ddpcr_clustering` | 独立双通道 ensemble；[论文](https://doi.org/10.1093/bioinformatics/bty136)、[1.0.1 固定代码](https://github.com/bgbrink/ddPCRclust/tree/24dbdce3b357a2863a1e281a8cc35bbe84343f09) | V1，需人工复核 |
| `ctdna_read_error_model` | DREAMS-derived PyTorch；[论文](https://doi.org/10.1186/s13059-023-02920-1)、[固定代码](https://github.com/JakobSkouPedersenLab/dreams/tree/7b71930bc013a848977f35c5d345316414b94de7) | V1，原 assay/临床校准待补 |
| `cfrna_genellm` | CPU encoder/occupancy；[论文](https://doi.org/10.1038/s41467-026-74411-3)、[原归档](https://zenodo.org/records/18822017) | V1，明确评分聚合修复 |
| `fragmentation_cell_origin` | 独立 WPS/FFT/参考排序；[论文](https://doi.org/10.1038/s41467-024-46435-0)、[固定代码](https://github.com/JorisVermeeschLab/cfDNA_cell_of_origin/tree/fe3d5a647f2397dfa7aab40a2495a70bd28959de) | V1，完整 WGS/参考 oracle 待补 |
| `multiomics_factor_model` | 原生 mofapy2 0.7.5 Gaussian 单组；[论文](https://doi.org/10.1186/s13059-020-02015-1)、[代码](https://github.com/bioFAM/mofapy2) | V2，两个 Gaussian 参考分支 |
| `multiomics_supervised_integration` | 独立 DIABLO block sparse PLS-DA；[论文](https://doi.org/10.1093/bioinformatics/bty1054)、[固定 mixOmics](https://github.com/mixOmicsTeam/mixOmics/tree/985acdcb148cb18a153196cc7567c8a23df8a77e) | 旧默认 V1；明确源初始化第一轮分支限定 V2 |
| `cfrna_target_sequence_detection` | 有链向靶序列证据；[固定 FastNeo](https://github.com/yashumayank/FastNeo/tree/57556da3c64eaeb8037df822a142fb0caf475435) | V1，最终列符合但历史 stage 不同 |
| `fragment_length_tumor_fraction` | 原 Fragle 与独立自有 train/infer；[论文](https://www.nature.com/articles/s41551-025-01370-3)、[固定代码](https://github.com/skandlab/FRAGLE/tree/3212220151e4250cd8eeb5f26f50c17b878a55da) | V1，自有保存仅合成工程 |
| `tumor_informed_cna_monitoring` | 独立论文数学；[原论文](https://link.springer.com/article/10.1038/s44321-026-00399-4) | V1，归一化、分段及患者匹配相似度 |

## 实际输入与输出边界

**cfRNA 峰：**需要转录本正向的单端 cfRNA 片段/BAM、匹配 FASTA/注释和明确比对、链向、重复/多重比对策略。默认 v1 保持独立 V1。v2 必须明确 `algorithm_profile:cfpeak_source_core_2525d38_v2` 和 `assignment_strategy:already_unit_assigned` 或 `clam_source_window_2525d38_v2`。CLAM 要完整已声明候选表，primary BAM 不能补出缺失的多重命中。概率与逐候选独立 Bernoulli 实现分开，一条读段可能选择零个或多个位置。监督发现只用训练患者。源 profile 冻结准确去重的发现区间并声明 all-overlap 计数，不等于原 recurrent consensus。输出保留峰、计数、QC、实际样本图及坐标/归属来源。可执行 profile 保留声明的源核心及归属范围。

**长度分解：**需要连续 1 bp 分箱的真实分子长度，并声明 bp 和计数/频率。普通、宽度约束及作者残差偏移 L2 拟合提供组分、局部不确定性、曲线、残差和可辨识性警告。组分面积不是 TF 或细胞组成；覆盖/中心轨道及 RNA 长度不兼容。

**Exai 与 GeneLLM：**Exai 要求原始顺序的 7,349 个 smRNA 特征和作者 log1p-CPM conditioning。GeneLLM 使用已声明、预处理的人血浆 cfRNA FASTQ，固定原存储方向/mate、有限读段、原词表资源和批次布局。保留最后 padding 位置 pooling，因此读长、顺序和 batch 可改变表示。默认不出分类评分；可选评分明确修复发布 wrapper 的 Softmax 维度问题，不宣称完整 wrapper 原样运行或临床概率。未知 assay/训练重叠仅限参考；不使用假 `get_seq` 序列声称 biomarker。

**LC-MS：**要求 centroid mzML MS1、血浆/血清、一致极性/色谱/batch、注射顺序及生物/blank/pooled-QC 角色。输出未鉴定特征、TIC/EIC、对齐/QC、报告和哈希。提取不会自动鉴定化合物、转换厂商 RAW、扣 blank 或校正漂移。独立 `lcms-qc` 只接实际完成的提取；校正需足够同池 QC 和内部顺序支持。该 LOWESS 策略不是 asari 或精确原版 Dunn QC-RLSC。

**蛋白组：**需要特征层长表或支持的 MaxQuant/Spectronaut 导出、实际运行与生物受试者、线性强度和命名对比。明确 `complete_only`、`observed_only` 或 `censored_aft`，保留零/缺失/删失来源。Log2、指定中位数归一化/Tukey median polish、AFT 及独立/配对/分类时间点分支已按 V1 实现；不能丢 subject/time，也不能用通用矩阵 t 检验/MixedLM 冒充。不可估对比保持不可用；混合材料仅支持技术推断。

明确选择的 controlled-mixture 分支要求每条件一个来源标签及至少两个实际技术注射，共用原来源标签不代表多个患者。早期原 median-polish 内核参考与后续流程对照分开。八个原 MSstats 4.0.1/Convert 1.2.2 默认案例在转换轴/强度、归一化、Gaussian AFT、汇总及完整对比/SE/DF/BH 上符合；配对/分类时间技术设计使用另行声明的更精确公开 lme4 控制、相同原模型后符合，原默认严格 p/q 失败仍保留。非等量重复及整条件缺失策略不在符合声明内；产品计算仍仅 Python。汇总蛋白矩阵可使用既有通用 QC，不能替代规范特征层输入。

**ddPCR：**需要实际顺序双通道幅度、QX100/QX200 及 well/材料声明。没有对照时仍可聚类，但校准未知、标签待定；基于实测对照的校准与自动靶标标签建议需要真实阴性/单阳性对照和靶标模式。三聚类家族输出建议、rain/歧义、QC 和无签名模板。接受分区计数前需操作者真实复核；浓度另需有效体积、稀释及不确定性。聚类或填入复核者姓名不能证明临床 MRD 状态。

Web 的**复核液滴**操作核对当前会话的确切分类产物、文件及内容哈希。保存需操作者明确确认、证据、事件决定及连续的上一版复核哈希。系统发布新的不可变复核、计数、Poisson 和报告结果；模型提供的权限布尔值不能授权此操作。冻结的样本孔声明必须已包含实际有效液滴体积和稀释倍数。见[本地复核步骤](../getting-started/web-ui.md#ddpcr-human-review)。

**读段错误：**需要索引 cfDNA BAM、FASTA、panel/排除位点、真实患者/分子登记及已知 assay/UMI。训练和验证患者/分子隔离，未抽样验证用于背景校准检查。推理只用已登记且架构/特征/assay 匹配的冻结数值模型。产品提供具有匹配 assay 模型的登记 SNV 证据；似然/混合参数保留研究解释。

**片段来源：**需要真实分子 BED 或正确配对 WGS BAM、匹配 build/注释的基因窗口及明确尺度/转换/划分的表达参考。输出 WPS/频谱、参考排序和条件基因重抽样；重抽样不是独立患者验证，排序不是组织比例、污染诊断、原发部位或转移。

**MOFA+ 与 DIABLO：**要求实际 patient/draw/aliquot 配对表、每视图 assay/尺度/转换、已完成 QC/batch 审查及训练/保留角色；行顺序不能证明配对。MOFA 保留缺失，输出因子/载荷/方差/重建，明确设置 `infer_heldout_factors: true` 可冻结并重新载入训练预处理、载荷后验矩与噪声精度，对已声明保留受试者推断因子（独立 V1），不更新模型；缺失不填零，均值场方差不是临床不确定性。DIABLO 要求完整视图、分类训练标签、design/keepX，保留集投影前冻结处理与特征。调参仅在训练患者折内。DIABLO 默认 `legacy_numpy_positive_svd_v1` 为 V1；明确选择 `initialization_profile: mixomics_6_32_spectra_0_16_k1_no_restart_v1` 启用限定 V2 源初始化第一轮分支。`convergence_tolerance` 默认 `1e-6`；三个原版 V2 参考使用 `1e-12`、两组件、keepX 8、两/三视图。所选源兼容第一轮 profile 保留固定数值契约。平局保守不分类与原版歧义字符串策略不同；投票/距离不是概率，两个方法都不能用 CCA 代替。

新的 MOFA/DIABLO 配置需声明 `view_order`，将每个分子视图恰好列出一次。DIABLO 的 design 和调参设计矩阵均按此明确顺序排列行列，JSON 对象键的重排不会改变顺序。分块顺序可能影响顺序优化，不能依据保留集性能选择顺序。控制器快照与任务身份绑定该顺序；没有此字段的历史契约保留原存储顺序及既有结果。

**靶读段：**要求实际有链向配对 cfRNA（R1 正向、R2 反向）及版本化 nullomer/注释/本地索引。分别记录 read、read-pair、双 mate、同源性和歧义证据。坐标去重不是 UMI consensus，重叠命中不是独立分子。合法空表仅表示该参考/过滤下无可报告支持；不能推断 HLA 结合、抗原呈递或免疫原性。

**长度 TF：**原版 Fragle 使用确切外部 HT/LT/selector 及区域过滤的配对分子长度，低覆盖不提供主比例。独立训练使用 350 整数长度分箱、实际已审核区域、确切样本/受试者登记、独立 0–1 标签和完整受试者隔离划分。固定自有网络保存为惰性 JSON/数值 NPY，不执行通用保存对象或原权重；合成测试重启预测一致。推理绑定模型 SHA、assay/source-kind/区域/归一化，同工作区模型可明确引用其实际训练输出和 owner manifest。合成分数不变成合格 TF。真实独立标签、外部准确度、传播参考误差/CI 和临床 MRD LoD 仍缺。

**CNA：**要求信息充分的同患者基线、另次血浆采集、明确 genome/bin/GC/mappability/replication/neutral、深度、batch 和克隆演化审查。实际 BAM/计数准备与审核后的已处理 bins 是不同范围。输出独立归一化/分段、相似性、八个描述特征；只有经过评估的基线比例才能产生条件比例。中性 query 与无信息 baseline 分开处理；原版默认值不清楚处明确自有选择，不宣称 informCNA 符合。输出属于描述性的患者匹配研究摘要；论文报告点不是 MRD LoD。

## 安装、执行与权利

确切 extras 为 `cfpeak`、`size-deconvolution`、`cfrna-exai`、`metabolomics`、`proteomics-statistics`、`ddpcr-clustering`、`ctdna-error-model`、`cfrna-genellm`、`fragmentation-origin`、`multiomics-mofa`、`multiomics-diablo`、`cfrna-targets`、`fragment-length-tf`、`cna-monitoring`。只在 Agent 运行环境安装所需兼容依赖；依赖不会自动下载或授权资源。Python 3.11+ 为项目基线，缺可选 Torch 时阻断神经网络，不隐藏回退。

普通 CLI 包括 `cfrna-peaks`、`size-deconvolution`、`lcms-features`、`proteomics-statistics`、`ddpcr-clustering`、`dreams-research`、`fragmentation-origin`、`multiomics`、`cfrna-targets`、`cna-monitoring`，使用明确 manifest 和新 `--output`。`exai-reference`、`genellm-research`、`fragle-research` 需要已存在的控制器工作区 manifest 和原资源主机范围。`length-model` 另需 `--workspace` 及训练/推理分别审核的范围，输出在 owner 的 `analysis/methods`。`ddpcr-review --confirm-human-review` 是操作者动作，不是算法自动接受。`lcms-qc` 只引用实际已完成提取。

所有路径保留输入和旧结果，验证实际哈希、表示和完整输出；缺资源或未评分不等于生物阴性。配置/就绪检查不执行分析。各方法的字节/数组/时间限制不同，协作限制不是通用 OS RSS 强制限制。

外部 Exai、GeneLLM、Fragle 默认没有资源授权。Exai GPL 代码与 NC-ND 归档分别记录；GeneLLM 论文 MIT 声明、CC-BY 元数据及归档无 LICENSE 分开记录；Fragle NC-SA 资源保持外部，拥有新网络也不能消除原区域权利。独立长度训练/推理使用不同主机目的，不能借用原版符合范围。

cfPeak/CLIPper、DREAMS、MSstats/ddPCRclust、mofapy2、mixOmics、FastNeo 的代码许可保留对应范围，不能自动覆盖队列、示例或数据库再分发。独立 CNA 未使用 academic-only 原算法/模型。无文件的公共记录不等于可用稀释数据。缺权利/资源保持阻断，本页不授予许可或临床使用授权。

## 10 月 18 日能力补全

见[可用功能及研究子集](capability-status.md)。Gaussian MOFA 可明确选择保存/重载冻结训练模型后推断已声明保留受试者的因子；完整视图 DIABLO 可明确选择只由训练成分相关性确定的质心加权投票。两项新扩展均属独立 V1，旧默认训练/多数投票及历史结果保留。

OpenSWATH 聚合导出新增有界 `dia_openswath` / `openswath` 转换：展开匹配的 annotation/area 向量，要求明确 physical Run/Condition/BioReplicate，采用 target `m_score <= 0.01`；保留过滤/缺失与原 transition ID，不推断产物电荷、患者或 fraction。转换器是独立 V1，不继承旧转换器的原方法对照等级。
