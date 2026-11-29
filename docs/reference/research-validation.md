<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Research validation and interpretation

Software checks, original-method correspondence, real-material usability and independent patient performance answer different questions. LiquidBiopsy Agent records the scope instead of promoting every completed task to a validated clinical assay. This page summarizes the upgrade evidence as of 3 October 2026, including the remaining method-specific reference, resource and independent-validation conditions.

## Evidence levels

| Level | Required evidence | What it supports |
| --- | --- | --- |
| V0: guidance/specification | Traceable sources, declared inputs/outputs and correct refusal boundaries | Research guidance, not execution |
| V1: engineering | Meaningful synthetic/analytic fixtures, actual formats, deterministic behavior, error/cancel/resource and ownership checks | Software behavior in the declared subset, not paper performance |
| V2: method correspondence | Fixed-version author examples or trustworthy reference results; intermediate and final comparisons with predeclared tolerances | Numerical correspondence in the tested branch, not usefulness on another assay/cohort |
| V3: real-material usability | Actual assay material, QC, complete supported analysis/report and a matched baseline where required | Research usability within that tested material/platform scope |
| V4: independent research validation | Nonoverlapping external patients, frozen preprocessing/parameters, appropriate uncertainty and calibration | Specific measured independent research performance; not clinical-use approval |

Levels apply to a branch and dataset, not to every function sharing its name. Downloaded weights, a successful fit, a readable figure, a high correlation, a source-only review or many passing tests cannot establish a higher level on their own. A trustworthy statistical oracle must use the same package version, design, transform, missingness and contrast population; an old final-results table is not necessarily a current-version intermediate reference.

## Current method evidence

| Route | Established scope | Still missing |
| --- | --- | --- |
| cfRNA peak core | Default independent V1; explicit source-core/CLAM profile has scoped V2 comparisons: 44 core and 40 CLAM cases, plus two bounded genuine-read CLI checks | Broader assay/reference/preparation coverage and independent-patient performance |
| cfDNA size decomposition | V2: four fixed author-example comparisons; additional actual processed pooled-plasma usability below | Complete published-parameter reproduction, broader assay metadata/read-level and independent-patient validation |
| Exai reference | Actual fixed original resources and source-shaped CPU reference/feature checks within V1 | Independent domain/assay generalization, resolved broader resource-use rights and clinical validation |
| asari LC-MS | V1 native API/engineering; latest 15-run technical plasma-pool QC/blank extraction and gated LOWESS Web exercise | Biological cohort analysis, chemically confirmed identities and independent-patient performance; validated correction is separate |
| MSstats-derived feature statistics | Submitted assays V1; scoped V2: eight original-default 4.0.1/Convert 1.2.2 cases including converters, AFT and full contrasts; two paired/time technical designs match separately declared sharper-control original models | Unchanged-default p/q parity for those two designs, unequal-repeat/all-missing policy branches, canonical real-plasma features and independent patients |
| ddPCR clustering | V1 mathematics, actual public amplitude/reference fixtures, controls and ownership behavior; two actual Web review revisions and accepted-partition Poisson reports on synthetic inputs | Full expert-label oracle, assay-specific sensitivity and independent clinical performance |
| DREAMS-derived SNV route | V1 feature/network/loss/likelihood tests and actual-format synthetic BAM train/registered inference | Assay-matched background calibration and held-out patient performance |
| GeneLLM | V1 safe actual released resource loading, source-shaped comparisons and bounded released-read-prefix inference | Complete original wrapper/whole-assay/CUDA oracle, independent calibration and clinical performance |
| Fragmentation origin | V1 WPS/FFT/rank/identity tests and scoped source/reference-table checks | Full original WGS/456-cell correspondence and independent-patient cell-origin validation |
| MOFA+ | V2 native mofapy2 0.7.5 numerical correspondence for two Gaussian single-group branches; actual 35-subject study-reference paired-RNA QC and training fit below | Source-issued draw/aliquot and batch provenance and independent patient performance |
| DIABLO | Legacy default V1; explicit source-compatible first-expansion profile has scoped V2 on three complete original mixOmics 6.32.0 references, including frozen projections and distances; actual study-reference exercise below | Complete physical/batch provenance and external patient performance for the selected complete-view centroid profile |
| cfRNA target evidence | V1; six published candidate output columns match the tested public fixture | Historical intermediate-stage differences, full original conformity and antigen/clinical validation |
| Original Fragle / own length model | V1 original-resource/BAM reference checks; separately V1 synthetic own train/save/restart/infer engineering | Actual independent TF labels for own training, external accuracy, reference-error propagation, CI/calibration and MRD LoD |
| Independent CNA monitoring | V1 normalization/segmentation/scalar-fit/significance and synthetic dilution tests | Matched real baseline/query material, reference correspondence and independent clinical validation |

Size decomposition and the stated MOFA branches declare V2 for their execution contract. Explicit cfRNA source-core/CLAM and DIABLO source-initialization profiles have scoped V2 receipts; MSstats-derived statistics have the separately qualified model/pipeline references above. Legacy DIABLO and arbitrary submitted proteomics assays remain experimental V1. Partial source-shaped checks do not promote other branches. The [contract reference](upgrade-method-contracts.md) provides primary sources, inputs, versions and rights gates.

## Real-material examples and their limits

The size-decomposition check uses the real processed Figure 1g histogram from the [published Source Data](https://www.nature.com/articles/s41467-026-72925-4#Sec23). The study describes a **pool of 19 plasma samples**. It is one pooled histogram, not 19 independent patient predictions. The author code and port, given the same initialization/data/current numerical environment, agree in parameters, curve and objective. A separately predeclared comparison against published fit parameters **failed**; its published residual comparison passed. The report records weak component identifiability and parameter correlations. This establishes scoped processed-material fit/usability and current-author-code correspondence, not complete reproduction of paper parameter values, raw-read processing or TF/clinical accuracy. The method-level contract remains V2; broader V3/V4 obligations are not marked complete.

The earlier LC-MS check contains **three actual commercial plasma-pool QC injections and one blank**, not four plasma patients or a case/control cohort. Native extraction produced actual feature tables/plots. A separate real-data QC run was diagnostic only: no blank filtering, no corrected table and no drift correction were applied. Three QC injections cannot satisfy a policy requiring at least five eligible same-pool QCs for correction. These observations support scoped technical material usability, not biological filtering validity, chemical identification, a validated correction effect or population discrimination. The route's declared level remains V1.

The cfRNA check uses the first 5,000 actual R1 records from each of two acquired human-plasma QIAseq runs. Declared common-sequence/insert handling and six versioned rRNA candidates yield 30 and 136 retained unit records. The actual CLI reports 0 and 15 peaks, matching the pinned original core on the same derived inputs. This establishes bounded source-core usability on the recorded derived inputs; broader preparation and patient-level validation remain separate.

The original median-polish C++ function, executed unchanged through a bounded numeric shim, agrees on 30 declared cases and six author DDA proteins. The actual DDA example contains controlled mixtures and technical injections, not independent patients. The kernel receipt is separate from the later fixed-version pipeline/model references: eight original-default cases pass after a same-likelihood Gaussian AFT convergence correction. Two paired/time technical-design default p/q comparisons failed from native optimizer precision and remain recorded; the unchanged model, frame, factor levels, fixed/random design and DF agree under separately predeclared sharper public lme4 controls, with the original complete-family contrast/BH helpers. Those references use a reviewed current dependency closure, not a recreated 2021 environment. R is a temporary reference generator, never a product dependency. Separately, 20 actual individual-plasma aggregate protein intensity columns pass the existing generic QC workflow; its five numeric tables remain byte-identical after plot-label repairs. Aggregate protein tables lack the canonical peptide/charge/physical-run features required for the upgraded feature-statistics route. Encoded zero completeness does not prove biological detection coverage.

The [GSE186607 paired-RNA study](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186607) and its [author metadata](https://pmc.ncbi.nlm.nih.gov/articles/PMC10694666/) support a separate, bounded study-reference exercise: 35 QC-eligible subjects with long-RNA and miRNA measurements from the study's split pretreatment-plasma design. Author subject/data identifiers determine pairing; the registry clearly marks derived draw/aliquot aliases because source-issued physical identifiers and extraction/run batches are unavailable. Both complete count views underwent registered QC. A patient-level 26-training/9-held-out split was frozen before QC/selection; CPM, log transformation, variance selection of at most 256 features per view and fitted scaling respect the training boundary.

MOFA+ completed a native training fit; its training reconstruction is not held-out factor inference. The independent DIABLO route classified **2 of 9** held-out subjects correctly, left **5 vote ties unclassified**, and had balanced accuracy **0.333**. Matched single-view logistic baselines each had balanced accuracy **0.361**. These poor results are retained without tuning against the holdout. This establishes actual registered processing within the declared study-reference pairing scope, without an integration advantage, complete physical/batch provenance, independent clinical validation. The separate source-compatible profile now has scoped original-method V2 evidence. One registered replay on the same frozen study inputs, 26/9 split, training-only selection, baselines and tolerance 1e-6 converged without restart and retained the same 2/9 accuracy, five abstentions and 0.333 balanced accuracy. The historical legacy outputs remain unchanged. Neither result establishes integration superiority or clinical validity.

No route is called V3 merely because it read a public H5, reference FASTA, exemplar BAM, selected original sequence prefix or author-generated synthetic matrix.

## Missingness, identity and scientific validity

- Preserve unavailable observations. Missing visits/intensities/views, QC failure and uncovered loci are not zeros or negative diagnoses. A measured zero is distinct from missing data.
- Preserve biological units. Technical injections and dilution mixtures are not independent patients. Patient/draw/aliquot pairing must be explicit; subject leakage invalidates supervised holdout claims.
- Keep train-only decisions frozen. Peak sets, vocabularies, normalization, feature selection, batch policies and tuning cannot learn from an advertised external test set. Gene resampling or a reused fitted-QC CV is not independent patient validation.
- Interpret uncertainty at its actual level. Local nonlinear-fit standard errors, model-based proteomic intervals, digital-PCR counting uncertainty and fixed-nuisance likelihood intervals do not supply clinical calibration. A reference error retained in metadata is not propagated prediction uncertainty.
- Retain supported-empty versus failed states. A valid target evidence table with no reportable support is different from missing index resources; an informative baseline with a neutral query is different from nonidentifiable baseline; a qualified low-coverage gate is different from an MRD-negative result.

## Models, rights and reporting

Original model resources remain external, non-default and bound to a separately reviewed host scope. Model JSON cannot grant rights. Code, weights, examples, patient data and reference-region terms are audited separately. A public record license without payload does not provide data; original-conformity review does not authorize independent model training or commercial redistribution.

The new own length-regressor persistence executes no unsafe saved Python object. Synthetic engineering tests demonstrate deterministic restart predictions, actual source/split/normalization binding, same-workspace reuse, tamper refusal, cancellation/deadline/RSS-stop and exact publication. They do not demonstrate a real trained TF estimator. Qualified TF points are withheld for synthetic inference; external labels and calibration remain prerequisites for later research evidence.

Scientific outputs are local. Local reports retain input/parameter/resource hashes and detailed provenance; reviewed model-visible summaries contain only permitted aggregate evidence and interpretation limits. Raw patient tables, sequences, identifiers, credentials and personal paths are not automatically forwarded. An image explicitly attached by the user follows the separately supported image-input path. UI/Docs language selection never changes scientific data, old reports or the model's chosen response language.

Clinical sensitivity/specificity, tumour fraction accuracy, MRD negativity/positivity and detection limits require appropriate independently validated evidence. Paper performance belongs to that paper's assay and cohort; it is not the agent's performance.


## Latest practical evidence — 17–18 October 2026

The earlier dated exercises below remain historical. The LC-MS positive Web path now includes 15 complete mzML runs (12 same-pool technical QC injections and 3 blanks), extraction, filtering and LOWESS correction: 5,990 retained features, 2,977 corrected. The eligible positive-signal technical CV median changed from 16.5753% to 8.9317%; this is fitting/internal technical evidence, not independent biological or clinical validation. Exai's 18 author-processed samples and GeneLLM's bounded two-read author prefix also completed English GPT-6 Luna Web representation/report checks. A real 1,639 × 8 aggregate protein matrix passed QC/PCA; it does not validate feature-level patient contrasts. A complete Fragle author BAM produced 281 features but insufficient qualifying coverage and no qualified TF estimate. A real ddPCR well correctly stopped for missing experimental declarations; no real-well quantification is claimed.

The bounded real PXD001064 OpenSWATH Web run converted 2,484 source rows into 13,968 feature/run rows across six author individuals, twelve physical runs and five complete selected proteins. Four Visit2–Visit1 contrasts were estimable; one had insufficient residual degrees of freedom after missingness and was withheld without imputation or a model substitution. This is a real paired research subset, not a disease-cohort or complete original-converter validation.

The 18 October additions extend the Gaussian model with frozen held-out inference and DIABLO with training-only correlation weights; their independent V1 scope must not be confused with existing native/reference V2 checks. The fixed 26-training/9-held-out weighted DIABLO exercise correctly classified 3/9, balanced accuracy 0.444; no rule or parameter search was performed against these results. Poor prediction is reported, not hidden. Consult [capability readiness](capability-status.md) for the supported scope and real-input review reminders.

<!-- BEGIN CHINESE TRANSLATION -->

---
<a id="chinese"></a>
# 研究验证与解释

软件检查、原方法符合、真实材料可用和独立患者性能回答不同问题。LiquidBiopsy Agent 记录实际范围，不把每个完成任务升级成临床 assay。本页汇总截至 2026 年 10 月 3 日的升级证据，并保留各方法仍需满足的原版参照、资源和独立验证条件。

## 证据等级

| 等级 | 所需证据 | 能支持的结论 |
| --- | --- | --- |
| V0：指导/规格 | 可追溯来源、输入输出和正确拒绝边界 | 研究指导，不代表执行 |
| V1：工程正确 | 有意义的合成/解析 fixture、真实格式、确定性、错误/取消/资源/归属检查 | 声明子集的软件行为，不是论文性能 |
| V2：方法符合 | 固定版本作者示例或可信参考；按预定容差对照中间和最终结果 | 测试分支的数值符合，不代表其他 assay/队列可用 |
| V3：真实材料可用 | 实际 assay、QC、完整支持分析/报告及所需同条件基线 | 测试材料/平台范围内的研究可用性 |
| V4：独立研究验证 | 患者无重叠外部队列、冻结参数、适当区间与校准 | 确切独立研究性能，仍不等于临床批准 |

等级针对分支和数据，不自动覆盖同名函数。权重下载、拟合成功、图可读、高相关、只读源码审查或很多测试通过，都不能单独证明更高等级。统计 oracle 需相同版本、设计、变换、缺失和对比集合；旧最终结果不一定是当前版本中间参考。

## 当前方法证据

目前长度分解和明确的 MOFA 分支声明 V2；明确选择的 cfRNA 源核心/CLAM、DIABLO 源初始化分支另有限定 V2。蛋白组具有下述限定模型/流程原版对照；旧 DIABLO 和任意提交的蛋白组 assay 仍为实验性 V1。部分源结构比较不能提升其他分支。

- cfRNA 峰默认独立 V1；明确源核心/CLAM 分支有 44 项核心和 40 项 CLAM 原函数符合，以及两份实际读段小规模 CLI 对照。更广检测/参考/输入准备覆盖及独立患者验证仍需核查。
- Exai 有固定原资源和 CPU 特征/表示参考检查，但独立 assay 泛化、广泛使用权和临床验证仍缺。GeneLLM 有安全原资源、源结构数值和有限原读段推理，但整个 wrapper/assay/CUDA oracle 与校准仍缺。
- 蛋白组提交检测仍为 V1；八个原 MSstats 4.0.1/Convert 1.2.2 默认流程案例在转换、AFT、汇总与完整对比上通过限定 V2。配对/分类时间技术重复的两个默认 p/q 严格对照失败保留；相同原模型使用另行预声明的更精确公开优化控制后符合。非等量重复、整条件缺失策略、规范实际血浆 feature 与独立患者仍未验证。
- ddPCR 有数学、公开幅度、对照/归属检查，且合成输入的两版实际 Web 复核与接受分区 Poisson 报告已通过；不代表完整专家标签、assay 敏感度或独立临床性能。
- DREAMS 的 SNV 子集已有特征/网络/损失/似然和实际格式合成 BAM 生命周期检查；目标 assay 背景校准及保留患者性能仍需核查。
- 片段来源有 WPS/FFT/排序与身份和局部参考检查，不代表完整 WGS/456-cell 或独立患者验证。MOFA V2 仅两 Gaussian 单组分支；下述实际配对 RNA 检查已完成，但原始物理采血/分装及 batch 信息与独立患者验证仍缺。DIABLO 旧默认保持 V1；明确源初始化 profile 在三个完整原 mixOmics 6.32.0 数学参考上通过限定 V2，包括冻结投影与距离，不代表外部患者性能。
- 靶序列公开 fixture 的六个最终候选列符合，但历史中间阶段仍有差异，不代表完整原版、抗原或临床验证。
- 原版 Fragle 的实际资源/BAM 检查和独立模型的合成训练/保存/重启/推理均保持 V1；真实独立 TF 标签、外部准确度、误差传播/CI/校准/MRD LoD 仍缺。
- 独立 CNA 已有归一化/分段/拟合/显著性与合成稀释检查；目标真实基线/查询材料、参考符合及独立临床验证仍需核查。

来源、版本、输入和权利见[方法契约](upgrade-method-contracts.md)。

## 真实材料与实际限制

长度分解使用[公开 Source Data](https://www.nature.com/articles/s41467-026-72925-4#Sec23) 的 Figure 1g 真正已处理长度直方图。它是 **19 份血浆混合池**的一个直方图，不是 19 个独立患者预测。在相同输入、初始化和当前环境下，作者代码与移植的参数、曲线和目标一致；另一个预定的论文参数比较**失败**，公开残差比较通过。报告保留弱可辨识性与参数相关。这里只验证特定已处理材料可用及当前作者代码符合，不代表完整论文参数、原读段或临床/TF 准确度。方法契约保持 V2，不把广泛 V3/V4 标为完成。

早期 LC-MS 实际检查是 **三次商业血浆池 QC 注射加一次 blank**，不是四位血浆患者或病例/对照队列。原生提取生成实际表/图；独立真实 QC 仅诊断，没有 blank filtering、校正表或漂移校正。三次 QC 达不到至少五个合格同池 QC 的校正要求。支持的是限定技术材料可用性，不是生物过滤、化合物鉴定、校正效应或人群判别；声明仍 V1。

cfRNA 对照使用两份已获取的人血浆 QIAseq 数据各前 5,000 个实际 R1 记录。明确 common sequence/insert 处理及六个版本化 rRNA 候选产生 30/136 个单位记录，实际 CLI 得到 0/15 个峰，与同输入的固定原核心一致。这里确立记录中派生输入的有界源核心可用性；更广输入准备与患者级验证分别核查。

未修改的原 median-polish C++ 函数经有界数值适配执行，在 30 个固定例和六个实际作者 DDA 蛋白上符合。DDA 是混合材料与技术注射，不是独立患者；早期内核对照与后续原版流程/模型对照分开记录：八个原默认案例通过；两个配对/分类时间技术设计使用相同原模型、更精确的公开 lme4 控制后通过，原默认 p/q 失败没有改写。临时 R 只生成参考，不进入产品；依赖闭包是已审查的当前环境，不是重建 2021 环境。另有 20 个实际个体血浆的汇总蛋白强度列完成既有通用 QC，修正图标签后五份数值表逐字节一致。汇总表缺少升级特征统计所需 peptide/charge/physical-run 结构；编码零的完整性不代表生物检测覆盖率。

[GSE186607 配对 RNA 研究](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186607)及其[作者元数据](https://pmc.ncbi.nlm.nih.gov/articles/PMC10694666/)支持一次限定的研究登记配对实操：35 位 QC 合格受试者的 long-RNA 与 miRNA，来自原研究治疗前血浆分装设计。配对依据作者 subject/data ID；因原始物理采血/分装编号和 extraction/run batch 未提供，登记中明确标注派生别名，不冒充原始编号。两份完整计数视图完成实际注册 QC。26 位训练/9 位保留集的患者级划分在 QC 和选择前冻结；CPM、log 变换、每视图至多 256 项训练方差选择及拟合缩放遵守训练边界。

MOFA+ 完成原生训练拟合，训练重建不代表保留集因子推断。独立 DIABLO 路径在 9 位保留受试者中正确 **2 位**，**5 位投票平局未分类**，balanced accuracy **0.333**；同条件两个单视图 logistic 基线均为 **0.361**。保留这些较差结果，没有对保留集调参。它证明声明研究登记配对范围内的实际注册处理，不证明整合优势、完整物理/batch 溯源、独立临床验证；新的源初始化 profile 另有限定原方法 V2 对照；在相同冻结输入、26/9 划分、仅训练集特征选择、基线及 1e-6 容差下，一次注册重放无重启收敛，仍为 2/9 正确、五次弃判及 0.333 balanced accuracy。旧默认输出保持不变，两者均不证明整合优势或临床有效。

不能仅因读取公开 H5、FASTA、示例 BAM、原序列前缀或作者合成矩阵，就宣称 V3。

## 科学有效性与报告

- 缺失访视/强度/视图、QC 失败和无覆盖位点不是零，也不是阴性诊断；实测零和缺失不同。
- 技术注射及稀释混合物不是独立患者。patient/draw/aliquot 配对必须明确，subject 泄漏使监督保留集结论失效。
- 峰集、词表、归一化、特征选择、batch 策略及调参只能用训练数据。基因重抽样或拟合 QC 的 CV 不是独立患者验证。
- 局部拟合误差、蛋白组模型区间、数字 PCR 计数误差及固定 nuisance 似然区间不是临床校准；元数据保留参考误差不代表预测误差已传播。
- 合法空靶结果不同于缺索引；信息充分基线的中性 query 不同于不可辨识基线；低覆盖阻断不同于 MRD 阴性。

原模型资源保持外部/非默认，并由独立主机审核确切范围。JSON 不授予权利。代码、权重、示例、患者数据和区域参考分别审核；公共记录有许可但没 payload 也不提供数据；原版符合不能授权独立训练或商业再分发。

独立长度模型不用不安全保存对象。合成测试证明重启一致、来源/划分/归一化绑定、同工作区复用、防篡改、取消/时间/RSS 停止及完整发布，不代表真实 TF 模型。合成推理不输出合格 TF 点值，真实标签与校准仍是后续证据前提。

科学输出保留本地。本地报告记录哈希与详细溯源；模型可见摘要仅含经审阅允许的汇总与解释限制，不自动外传原患者表、序列、身份、凭据和个人路径。用户明确附加的图片使用独立支持的图像输入路径。UI/Docs 语言不能改变科学数据、旧报告或模型自主选择的回答语言。

临床敏感度/特异度、TF 准确度、MRD 阴阳性和检出限需要相应独立证据。论文性能属于其 assay/队列，不是 Agent 性能。

## 最新实操证据——2026 年 10 月 17–18 日

下方早期记录保留原日期。LC-MS 真实 Web 正向链已扩展为 15 个完整 mzML（12 次同池技术 QC＋3 blank），完成提取、过滤和 LOWESS：保留 5,990 特征、校正 2,977 特征。合格正信号技术 CV 中位数由 16.5753% 变为 8.9317%，仅属拟合/内部技术证据，不是独立生物或临床验证。Exai 的 18 个作者处理样本、GeneLLM 的两条作者处理序列有界前缀也完成英文 GPT-6 Luna Web 表征/报告检查。真实 1,639 × 8 汇总蛋白矩阵已通过 QC/PCA，不能替代患者 feature 级统计对比。完整作者 Fragle BAM 生成 281 特征，但合格覆盖不足，没有可用 TF 点值；真实 ddPCR 孔仅通过缺实验声明拦截，不宣称真实孔定量成功。

有界真实 PXD001064 OpenSWATH Web 已将 2,484 源记录转换为 13,968 特征/运行记录，覆盖 6 位作者个体、12 物理运行及完整选定 5 蛋白。4 个 Visit2–Visit1 对比可估计，另 1 个在缺失后残差自由度不足而保留为空，未插补或更换模型。这是真实配对研究子集，不是疾病队列或完整原转换器验证。

10 月 18 日增加 Gaussian 冻结保留集推断、DIABLO 训练相关性加权，两者是独立 V1 扩展，不继承已有原生/原参考 V2。固定 26 训练/9 保留的 DIABLO 加权实测正确 3/9，balanced accuracy 0.444，没有根据结果搜索规则或参数；弱预测如实保留。支持范围及真实输入复核提醒见[功能及研究子集](capability-status.md)。
