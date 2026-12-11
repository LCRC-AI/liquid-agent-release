<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Advanced liquid-biopsy research methods

The agent can prepare and run evidence-scoped research tasks for cfDNA, cfRNA, digital PCR, feature-level proteomics, LC-MS and explicitly paired molecular views. A method being listed, a skill being loaded or a directory being present does not make a scientific analysis ready. Each task checks its actual files, measurement scale, assay, references, resources and supported design.

This guide describes the available research scope. See the [method contracts](../reference/upgrade-method-contracts.md) for exact routes and the [validation reference](../reference/research-validation.md) for what the evidence supports. The 44 maintained skills provide research guidance; they are not 44 execution engines.

## Choose by the measurement you actually have

| Actual input | Research route | What the result means |
| --- | --- | --- |
| Transcript-aligned single-end cfRNA fragments/BAM and matched transcript reference | cfRNA peak discovery and frozen quantification | Experimental regions and counts within the explicitly selected profile; not a cancer score |
| Adjacent 1 bp molecular cfDNA length histogram | Size decomposition | Fitted mathematical components and residuals; component areas are not TF |
| Exact original 7,349-feature smRNA log1p-CPM table | Exai reference representation | External-model embeddings/reconstruction within separately reviewed scope |
| Actual processed human plasma cfRNA FASTQ reads | GeneLLM read representation | A bounded selected-read representation; not a whole-sample clinical assay |
| Centroid mzML MS1 injections with acquisition metadata | asari LC-MS extraction | Unidentified m/z/retention-time features and acquisition QC |
| MaxQuant/Spectronaut feature-level linear intensities and run annotation | Proteomics statistics | Declared contrasts, uncertainty and multiplicity-adjusted results within the supported design |
| Two-channel droplet amplitudes and actual controls/targets | ddPCR clustering | Suggestions requiring operator review before accepted partition counts |
| Indexed plasma cfDNA BAM, FASTA, panel and molecule/patient registration | Read-error training or registered SNV research | Assay-specific SNV background and likelihood evidence within the declared panel |
| Molecular fragment intervals or proper-paired WGS BAM, gene windows and expression reference | Fragmentation cell-reference ranking | Conditional correlation ranks, not cell percentages or tumour primary site |
| Actual patient/draw/aliquot-paired molecular feature matrices | Single-group Gaussian MOFA+ discovery with optional frozen held-out factors; complete-view DIABLO centroid majority or training-weighted votes | Factors/loadings and research class votes/distances within these declared scopes |
| Stranded paired cfRNA FASTQ and versioned target/index resources | Target sequence evidence | Filtered read/pair support, not antigen presentation or treatment suitability |
| Original assembly-region-filtered cfDNA fragments, or independently labeled 350-bin count tables | Original Fragle research or a separate own-model train/infer branch | Restricted reference output or uncalibrated own-model research; permissions and scope differ |
| Informative patient-matched CNA baseline and separately drawn plasma queries | CNA monitoring | Similarity and conditional reference fraction under explicit assumptions |

Coverage tracks, fragment-centre files, gene/protein matrices and normalized values cannot silently stand in for different measurement types. For example, a bigWig does not contain molecular fragment lengths, and two similarly named views do not establish patient pairing.

## Inspect, configure, then authorize execution

1. Attach the source folder and ask the agent to inspect its actual files. Start with an English request such as: “Inspect these files and identify which methods are compatible. Do not run an analysis yet.” Describe the specimen, library/platform, scale, reference version and biological/technical units you know; leave genuinely unknown information explicit.
2. Resolve the reported missing roles. Actual FASTQ, indexed BAM, matching references, independent labels, controls or pairing tables may be required. A metadata-only download, processed track or archive filename is insufficient evidence of another role.
3. Ask for the compatible typed configuration. The controller hashes and snapshots actual inputs. Configuration checks readiness and prepares a task; it performs no fitting and does not grant permission to execute. Original-resource rights must be reviewed separately by the host operator, never supplied as an LLM-facing checkbox or JSON boolean.
4. Inspect the workspace again and review the exact available task, parameters, supported scope and expected output. Then explicitly authorize that task. A missing resource, incompatible assay or unsupported design should remain a readable blocked state rather than be replaced with a convenient generic analysis.
5. Review the local numeric tables, actual QC figures, report, limitations and provenance. Existing results are retained; new runs require new outputs. Cancellation, failure or an incomplete directory does not count as a completed scientific result.

CLI users can inspect the English command help without an LLM. For an already reviewed contract, for example:

```bash
liquid-agent size-deconvolution input.method.json --output new-size-run
liquid-agent proteomics-statistics input.method.json --output new-protein-run
liquid-agent multiomics input.method.json --output new-integration-run
```

External-model and own-model commands require their existing controller-owned workspace contracts and separate host scope. See the [CLI reference](../reference/cli.md); the examples above do not install dependencies, fetch data or authorize restricted resources.

### Review droplet suggestions before quantification

After an authorized ddPCR clustering run, select its amplitude plot or report in **Results** and choose **Review droplets**. Inspect actual events, use explicit accepted/excluded decisions and target labels, provide review evidence, and confirm **Save review and quantify**. Calibration is required for automatic core-label suggestions; manual review remains a human action. Unknown partition volume or dilution blocks quantification.

Saving publishes a new immutable review, accepted-count table and digital-PCR report. A correction requires the preceding review digest and a new consecutive revision; previous results remain. Only accepted partitions enter the denominator. Zero positives does not establish MRD negativity, and saturated wells have no finite concentration estimate. See the [complete local review sequence](../getting-started/web-ui.md#ddpcr-human-review).

## Preserve the scientific unit and unavailable observations

Keep technical injections separate from biological subjects. Paired and time-course statistics retain the actual subject/time structure. Peak discovery, preprocessing, feature selection, tuning and model normalization learn only from training patients; held-out data cannot tune a reported external result.

For a longitudinal VAF plot, supply explicit patient, sample and visit/time identities. Missing, uncollected, unmeasured, QC-failed and unevaluable visits remain visible; they are not filled with zero or called negative. Reported statuses, assay versions, thresholds and treatment metadata remain provenance rather than clinical truth. Lines break across unavailable visits and assay/threshold changes. A measured zero VAF is an observed value, not proof of an MRD-negative patient.

## Interpret representations and model outputs cautiously

Exai and GeneLLM are separate physical input contracts; neither accepts a generic RNA matrix as an automatic substitute. A GeneLLM prefix can change with mate selection, orientation, read lengths and batch padding; record those choices. Its optional research scores remain uncalibrated and are off by default.

Original Fragle resources and the independently trained length regressor are different branches. Own training needs actual independent fraction labels, a subject-disjoint split, compatible assay and separate reviewed rights over the regional resources and training inputs. Its inert saved model can be reused after restart; that engineering capability does not supply missing real training labels. Synthetic own-model inference withholds qualified TF points.

The independent CNA route provides normalization, segmentation and patient-matched similarity under declared references and assumptions. MOFA factors, DIABLO votes, fragment-reference ranks, size-component areas, transcript peaks and read hits do not become diagnoses by appearing together in a report. The [validation reference](../reference/research-validation.md) separates source conformity, real-material usability and independent patient performance.

<!-- BEGIN CHINESE TRANSLATION -->

---
<a id="chinese"></a>
# 高级液体活检研究方法

Agent 可以为 cfDNA、cfRNA、数字 PCR、特征层蛋白组、LC-MS 和明确配对的分子视图准备并执行有证据边界的研究任务。方法被列出、技能已加载或目录存在，都不代表科学分析已就绪。每个任务需要核查实际文件、测量尺度、assay、参考资源和支持的设计。

本页介绍可用的研究范围。具体入口见[方法契约](../reference/upgrade-method-contracts.md)，证据含义见[验证参考](../reference/research-validation.md)。44 个维护技能提供研究指导，不是 44 个执行引擎。

## 根据实际测量选择方法

| 实际输入 | 研究路径 | 输出含义 |
| --- | --- | --- |
| 转录本比对的单端 cfRNA 片段/BAM 和匹配参考 | cfRNA 峰发现与冻结定量 | 明确所选 profile 范围的实验性区域和计数，不是癌症评分 |
| 连续 1 bp 分箱的 cfDNA 分子长度直方图 | 长度分解 | 数学拟合组分和残差；面积不是 TF |
| 原始 7,349 个 smRNA 特征及 log1p-CPM 尺度 | Exai 参考表示 | 在独立审核范围内的外部模型表示和重建 |
| 实际预处理的人血浆 cfRNA FASTQ | GeneLLM 读段表示 | 有界选定读段的表示，不是全样本临床 assay |
| 含采集元数据的 centroid mzML MS1 注射 | asari LC-MS 提取 | 未鉴定的 m/z/保留时间信号和采集 QC |
| MaxQuant/Spectronaut 特征层线性强度及运行注释 | 蛋白组统计 | 支持设计内的对比、不确定性与多重检验结果 |
| 双通道液滴幅度及实际对照/靶标 | ddPCR 聚类 | 建议分类；接受分区计数前必须人工复核 |
| 索引血浆 cfDNA BAM、FASTA、panel、分子/患者登记 | 读段错误训练或已登记 SNV 研究 | 声明 panel 范围内的 SNV 背景及似然证据 |
| 分子片段区间或正确配对 WGS BAM、基因窗口与表达参考 | 片段化细胞参考排序 | 条件相关性排序，不是细胞百分比或原发部位 |
| 明确 patient/draw/aliquot 配对的分子特征矩阵 | 单组 Gaussian MOFA+ 发现及可选冻结保留集因子；完整视图 DIABLO 质心多数或训练加权投票 | 声明范围内的因子/载荷及研究类别投票/距离 |
| 有链向的配对 cfRNA FASTQ、版本化靶标和索引 | 靶序列证据 | 过滤后的读段/读对支持，不是抗原呈递或治疗适合性 |
| 原版区域过滤 cfDNA 片段，或有独立标签的 350 分箱计数 | 原版 Fragle 研究或独立自有模型训练/推理 | 受限参考输出或未校准自有研究模型；许可与范围不同 |
| 信息充分的同患者 CNA 基线及另一次采集的血浆查询 | CNA 监测 | 明确假设下的相似性及条件参考比例 |

覆盖轨道、片段中心、基因/蛋白矩阵和归一化数值不能暗中替换成另一种测量。bigWig 不含分子片段长度；相似命名的视图不能证明患者配对。

## 先检查和配置，再授权执行

1. 添加源目录，要求检查实际文件。主要英文路径可使用：“Inspect these files and identify which methods are compatible. Do not run an analysis yet.” 提供已知标本、平台/建库、尺度、参考版本及生物/技术单位；未知信息保持明确未知。
2. 补齐报告缺少的文件角色。FASTQ、索引 BAM、匹配参考、独立标签、对照或配对表可能是必需输入。仅元数据、已处理轨道或压缩包文件名不能证明其他角色存在。
3. 请求兼容的类型化配置。控制器计算实际哈希并创建输入快照。配置只检查和准备任务，不拟合，也不代表执行授权。外部资源权利由主机操作者独立审核，不能通过 LLM 的复选框或 JSON 布尔值授予。
4. 再次检查工作区，核对确切任务、参数、支持范围和预期输出，随后明确授权。缺少资源、assay 不匹配或设计不支持时，应保持可读的阻断状态。
5. 检查本地数值表、实际 QC 图、报告、限制和来源。保留旧结果，新运行使用新输出；取消、失败或未完成目录不能算科学完成。

CLI 使用者可以无 LLM 查看英文帮助。已经审核的契约可使用上述英文区的命令示例；外部模型和自有模型仍需要已存在的控制器工作区契约及独立主机范围。见 [CLI 参考](../reference/cli.md)。这些命令不会授权受限资源。

### 量化前先复核液滴建议

授权的 ddPCR 聚类完成后，在**结果**中选择相应幅度图或报告，再点击**复核液滴**。检查实际事件，明确接受/排除及阳性靶标，提供复核证据，主动确认**保存复核并量化**。自动核心标签建议需要实测对照校准，人工复核仍是操作者行为；未知体积或稀释倍数会阻断量化。

保存会发布新的不可变复核、接受计数表和数字 PCR 报告。修正需上一版复核摘要及连续的新版本，历史结果保留。只有接受分区进入分母；零阳性不能证明 MRD 阴性，饱和孔没有有限浓度估计。见[完整本地复核步骤](../getting-started/web-ui.md#ddpcr-human-review)。

## 保留科学单位与不可用观察

技术注射不等于独立生物受试者。配对和时间序列统计保留实际 subject/time 结构。峰发现、预处理、特征选择、调参及归一化只从训练患者学习，不能用保留集调出所谓外部性能。

纵向 VAF 图需要明确患者、样本和访视/时间身份。缺失、未采集、未测量、QC 失败和不可评估访视都保留，不补零，不叫阴性。报告状态、assay 版本、检测阈值和治疗元数据作为来源记录，不作为临床真相。不可用访视和 assay/阈值变化处断线。实测零 VAF 也不能证明患者 MRD 阴性。

## 解释模型输出

Exai 与 GeneLLM 有不同的实际输入契约，不会自动把一般 RNA 矩阵转换成所需输入。GeneLLM 前缀受到 mate、方向、读长和批次 padding 影响，必须记录选择；可选研究评分默认关闭且未校准。

原版 Fragle 与独立自有长度模型是不同分支。独立训练需要实际独立比例标签、受试者隔离划分、兼容 assay，以及区域资源和训练输入的独立权利审核。惰性数值保存允许重启复用，但工程能力不会补齐真实训练标签；合成模型推理不提供合格 TF 点值。

独立 CNA 路径在声明参考和假设下提供归一化、分段及患者匹配相似度。MOFA 因子、DIABLO 投票、参考排序、拟合面积、转录本峰和读段命中共同出现在报告中，也不会变成诊断。[验证参考](../reference/research-validation.md)区分原方法符合、真实材料可用和独立患者性能。
