<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Tested User Workflows

These examples demonstrate user-directed work, not a mandatory pipeline. Start
with an inspection, decide what to run, and change direction whenever the result
or your scientific question warrants it. All figures on this page were produced
by the local analysis engine from **synthetic inputs**, not generated illustrations
or clinical datasets. Exact GPT wording and tool order can vary.

Use the [capability scope](../reference/capability-status.md) for current workflows and input-review guidance.

## Start with a real study

The [GSE174302 illustrated walkthrough](workspace-walkthrough.md) is the current full-interface example: real API calls, two count matrices, six scientific tasks, PCA-region questions, a joint PCA/heatmap question, selected-data tables, skill accept/reject and report revision. Use it for the recent interactions. This page instead supplies small synthetic inputs for practicing additional assay types without downloading a patient cohort.

## Prepare Reproducible Examples

From a source installation, run the example generator in the Python environment used by Liquid Agent:

```bash
python scripts/create_user_examples.py /tmp/liquid-tutorial-inputs
liquid-agent
```

Use a new destination. The generator creates eight small assay folders, each
with an explicit `input.assay.json` contract. It does not download data or modify
an existing study. See [assay tables](../guides/assay-tables.md) for the input
schemas, units, optional dependencies and statistical prerequisites.

In Web, choose **New chat** and attach one example folder. Wait for the visible
scan to finish. A scan is not an analysis. In CLI, start
`liquid-agent cli --input /tmp/liquid-tutorial-inputs/digital-pcr`.



## A Short Task: Inspect Without Executing

Attach `cell-free-rna` and ask:

> Inspect the attached synthetic assay locally. What measurement type and units
> are declared, and can I run QC without a group comparison? Do not run analysis.
> Keep rows local.

In the live CLI check, GPT loaded guidance, inspected the workspace and identified
cell-free RNA, `raw_counts`, reads and the declared synthetic independent-sample
design. It explained that QC was available separately from differential
expression. No analysis was executed. This tests understanding, not a fixed
keyword-to-pipeline shortcut.

## Several Turns: Digital-PCR Quantification

Attach `digital-pcr` in a new conversation. Use three separate turns:

1. **Discuss and plan:** "These are synthetic accepted digital-PCR partition
   counts. Load the relevant guidance and propose focused quantification and QC
   with uncertainty intervals. Do not run it yet."
2. **Authorize:** "Run it. Include the concentration table and uncertainty plot
   in a scientific report. Do not start another analysis."
3. **Interpret existing results:** "Use local tools to summarize the existing
   results. Explain zero-positive and saturated QC categories, then publish a
   concise report using the existing table and figure. Do not rerun analysis."

Review the plan before the execution turn. After execution, Results should open.
Publishing an interpretation of existing outputs should add a report, not a new
quantification run. Select an older report in Results history to review it;
selecting it does not rerun a task or delete the latest report.

The five observations included one zero-positive well, one saturated well and
three with finite, nonzero concentration estimates. The captured run labelled
those three `quantifiable`. Current reports state that the limit of quantification
was not assessed. The count model retains an upper uncertainty
bound for zero positives and cannot give a finite upper concentration for an
all-positive well. Dilution/repeat-measurement advice is a limitation of these
measurements, not an instruction to invent a replacement value.

![Actual local quantification figure](../assets/acceptance/digital-pcr-quantification.png)

The linear axis makes low values visually close together; use the numerical
table for their uncertainty intervals. Saturation is explicitly annotated rather
than plotted as a finite estimate. These intervals do not validate fluorescence
gating, inhibition, blank limits or clinical performance.



The model receives local statistical summaries and artifact IDs. The renderer
embeds the actual table and figure locally. Detailed records are not needed in
the API request to display those results to the user.

## Progressive Work: RNA QC Then Contrast

The same example can be run deterministically through the npm CLI:

```bash
liquid-agent assay /tmp/liquid-tutorial-inputs/cell-free-rna/input.assay.json --output /tmp/rna-qc-first
```

Inspect `report.md`: it contains sample/feature QC, distributions, missingness,
variable-feature profiles and an exploratory projection. This command does
**not** run a contrast even though the input manifest declares one.

After reviewing QC, a separate explicit request produces a second output folder:

```bash
liquid-agent assay /tmp/liquid-tutorial-inputs/cell-free-rna/input.assay.json --output /tmp/rna-contrast-second --differential
```

![Actual synthetic RNA contrast figure](../assets/acceptance/rna-differential-expression.png)

The contrast uses the declared case/control direction. Results include measured
log2 fold changes and adjusted p-values. The example has eight synthetic samples
and deliberately introduced expression differences; detecting them tests the
engine, not biomarker validity. Do not treat this as a clinical conclusion or
evidence that a paired/multifactor design is supported by the single-factor wrapper.

In conversation, express the same review boundary in your own words: ask for QC,
review it, then request the declared contrast. The actual Web live-model scenario
in this release was the dPCR conversation above; the RNA contrast here was
verified through the real npm CLI, not a claimed live-model Web replay.

## Change the Question: Missingness Before Comparison

Attach `plasma-proteomics` and request processed-matrix QC, not identification
from raw mass spectra. The local CLI equivalent is:

```bash
liquid-agent assay /tmp/liquid-tutorial-inputs/plasma-proteomics/input.assay.json --output /tmp/protein-qc
```

![Actual protein abundance and completeness figure](../assets/acceptance/protein-distributions.png)

The example preserves missing measurements in the first sample. Missing is not
zero; complete-feature projection is exploratory. A useful follow-up question is
"Which missingness or batch information should we review before interpreting
separation?" rather than "Run the same QC again." The latter requires an explicit
rerun and a fresh output directory.

## Other Assays and Shared Guidance

The automated CLI acceptance also executes small-RNA QC/contrast, CTC
enumeration, EV cargo, metabolite abundance and beta-matrix QC. Each creates real
tables, figures and a Markdown report. The [skill catalog](../reference/skill-catalog.md)
provides a question for every specialist and shared method, including raw reads,
genomic tracks, encoding, fragmentomics, variants, copy number, methylation,
cohort design, reporting and literature review. Loading a skill tests discovery
and content availability; it is not proof of an implemented or validated engine.

For example, "Can I encode these intervals without a reference genome?" should
elicit a prerequisite discussion, not execution of the next unrelated plan step.
"Search recent public cfRNA methods" can invoke public literature search, but
must not send study identifiers or claim that an abstract is a full-text review.

## Review, Interrupt and Start Fresh

Use **Stop** to interrupt the active task, not to close the server. A stopped run
may retain completed checkpoints; its interrupted output is not evidence of a
successful completion. Ask what completed before deciding whether to continue.
The stop/recovery and conversation-deletion contracts are exercised by automated
runtime/API tests; this tutorial does not claim a new long-running Web stop test
for every assay.

Deleting a conversation moves its owned results, plans and checkpoints with it
to Trash. Reattaching the original source in a new conversation must not adopt
those old results. Restoring the old conversation is a separate explicit action.
Never delete source inputs merely to start a fresh conversation.

Choose **Soft sage**, **Soft rose**, **Light blue** or **Warm stone** in the colour
selector. Colours do not change scientific figures or analysis choices. On a
narrow screen, scroll to Results and scroll wide tables horizontally within the
report. The image should remain within the panel.

## Current interface examples

The scientific figures above remain evidence of their dated runs. For the current compact sidebar, task indicators, reviewed skill cards and image composer, use the [workspace walkthrough](workspace-walkthrough.md). Its screenshots document the 14 September real OpenAI/GSE174302 workflow (with later branding updates); they are not fixture conversation screenshots.

## Scope of these tutorials

The synthetic tutorials and dated public-cohort examples below retain their original scope. They do not establish full acceptance of all upgraded methods. For the current 44-skill library and fourteen experimental method routes, use the [configured-method guide](../guides/upgraded-methods.md) and [scoped validation reference](../reference/research-validation.md).

Configuration/readiness checks and actual scientific execution are separate. When a result is already completed and current, read its registered tables/report rather than rerun because `ready=false`. For longitudinal examples, inspect unavailable visits and assay/threshold changes, not only rows with a measured VAF.

<!-- BEGIN CHINESE TRANSLATION -->

---

<a id="chinese"></a>

# 已测试的用户工作流（中文）

这些示例展示用户主导的工作，不是强制流水线。从检查开始，自行决定运行什么，并在结果或科学问题需要时随时改变方向。本页所有图形均由本地分析引擎根据**合成输入**生成，不是生成式插画或临床数据集。GPT 的具体措辞与工具顺序可能变化。

当前流程范围及输入复核建议见[功能说明](../reference/capability-status.md)。

## 先看真实研究实操

[GSE174302 图文教程](workspace-walkthrough.md)提供当前完整界面：真实 API、两种计数矩阵、六项科学任务、PCA 选区追问、PCA＋热图综合提问、选区表、技能接受／拒绝及报告修订。新交互请先看该页；本页提供小型合成输入，方便不下载患者队列就练习其他检测类型。

## 准备可复现示例

在开发检出目录、Liquid Agent 所用 Python 环境中执行：

```bash
python scripts/create_user_examples.py /tmp/liquid-tutorial-inputs
liquid-agent
```

使用新的目标目录。生成器创建八个小型检测文件夹，每个都有显式 `input.assay.json` 契约。它不下载数据，也不修改已有研究。输入格式、单位、可选依赖和统计前提见[检测表格](../guides/assay-tables.md)。

Web 中选择 **New chat** 并添加一个示例文件夹，等待可见的扫描完成。扫描不等于分析。CLI 中启动 `liquid-agent cli --input /tmp/liquid-tutorial-inputs/digital-pcr`。



## 短任务：只检查，不执行

添加 `cell-free-rna` 并询问：

> 在本地检查附加的合成检测数据。声明的测量类型和单位是什么？能否只运行 QC、不做组间比较？不要运行分析，数据行留在本地。

真实 CLI 检查中，GPT 加载指导、检查工作区，识别游离 RNA、`raw_counts`、reads 及声明的合成独立样本设计，并解释 QC 与差异表达可独立执行。没有执行分析。此测试验证理解能力，而不是固定关键词到流水线的捷径。

## 多轮对话：数字 PCR 定量

在新对话中添加 `digital-pcr`，分三轮操作：

1. **讨论与规划：**“这些是合成的、已接受的数字 PCR 分区计数。加载相关指导，提出包含不确定性区间的聚焦定量与 QC。先不要执行。”
2. **授权：**“运行它。在科学报告中包含浓度表和不确定性图。不要启动其他分析。”
3. **解释已有结果：**“用本地工具汇总现有结果。解释零阳性和饱和 QC 类别，再使用已有表格与图形发布简洁报告。不要重新运行分析。”

执行轮次前先审阅计划。执行后 Results 应展开。解释已有输出时应新增报告，而不是新建定量运行。在 Results 历史中选择旧报告可查看它；选择不会重新运行任务，也不会删除最新报告。

五个观测中有一个零阳性孔、一个饱和孔，另三个孔得到有限的非零浓度估计。当时的报告将这三个孔标记为 `quantifiable`，当前报告注明定量限尚未评估。计数模型为零阳性孔保留不确定性上界，全阳性孔没有有限的浓度上界。稀释或重复测量建议反映这些测量的限制。

![实际本地定量图](../assets/acceptance/digital-pcr-quantification.png)

线性坐标使低值在视觉上靠得较近；请用数值表查看不确定性区间。饱和情况被明确标注，而不是绘为有限估计。这些区间不能验证荧光设门、抑制、空白限或临床性能。



模型接收本地统计汇总和产物 ID。渲染器在本地嵌入真实表格和图形。向用户显示这些结果，无需在 API 请求中包含详细记录。

## 递进工作：RNA QC 后再对比

同一示例可通过 npm CLI 确定性运行：

```bash
liquid-agent assay /tmp/liquid-tutorial-inputs/cell-free-rna/input.assay.json --output /tmp/rna-qc-first
```

检查 `report.md`：它包含样本/特征 QC、分布、缺失率、高变特征概览和探索性投影。即使输入清单声明了对比，该命令也**不会**运行对比。

审阅 QC 后，独立的显式请求生成第二个输出文件夹：

```bash
liquid-agent assay /tmp/liquid-tutorial-inputs/cell-free-rna/input.assay.json --output /tmp/rna-contrast-second --differential
```

![实际合成 RNA 对比图](../assets/acceptance/rna-differential-expression.png)

对比采用声明的 case/control 方向。结果包含实测 log2 倍数变化和校正后 p 值。示例有八个合成样本，刻意引入表达差异；检测这些差异是在测试引擎，不是在验证生物标志物。不要将其视为临床结论，或视为单因素包装器支持配对/多因素设计的证据。

对话中可用自己的话表达相同审阅边界：先请求 QC、审阅，再请求声明的对比。本次发布真实 Web 在线模型场景是上面的 dPCR 对话；这里的 RNA 对比通过真实 npm CLI 验证，不声称已用在线模型在 Web 重放。

## 改变问题：比较前先看缺失情况

添加 `plasma-proteomics` 并请求已处理矩阵 QC，而不是从原始质谱进行鉴定。本地 CLI 等效命令为：

```bash
liquid-agent assay /tmp/liquid-tutorial-inputs/plasma-proteomics/input.assay.json --output /tmp/protein-qc
```

![实际蛋白丰度与完整性图](../assets/acceptance/protein-distributions.png)

示例保留第一个样本中的缺失测量。缺失不等于零；完整特征投影属于探索性结果。有用的后续问题是“解释分离前应审阅哪些缺失或批次信息？”，而不是“再运行同样的 QC”。后者需要显式重新运行和全新输出目录。

## 其他检测类型与共享指导

自动化 CLI 验收还执行小 RNA QC/对比、CTC 计数、EV 载荷、代谢物丰度和 beta 矩阵 QC。每项都创建真实表格、图形和 Markdown 报告。[Skill 目录](../reference/skill-catalog.md) 为每个专家和共享方法提供问题，涵盖原始 reads、基因组轨道、编码、片段组学、变异、拷贝数、甲基化、队列设计、报告和文献审阅。加载 skill 测试的是发现与内容可用性，不证明引擎已实现或已验证。

例如，“没有参考基因组能否编码这些区间？”应引发前提条件讨论，而不是执行下一条不相关计划步骤。“检索近期公开 cfRNA 方法”可调用公开文献检索，但不能发送研究标识符，也不能声称摘要阅读等于全文审阅。

## 审阅、中断与重新开始

使用 **Stop** 中断当前任务，而不是关闭服务器。停止的运行可能保留已完成检查点；被中断的输出不能证明成功完成。决定继续前，先询问已完成什么。停止/恢复和对话删除契约由自动化运行时/API 测试覆盖；本教程不声称为每种检测类型新增长时间 Web 停止测试。

删除对话会将其自有结果、计划和检查点一起移入回收站。在新对话中重新添加原始数据源，不得接管这些旧结果。恢复旧对话是独立、显式的操作。绝不要仅为开始新对话而删除源输入。

在颜色选择器中选择 **Soft sage**、**Soft rose**、**Light blue** 或 **Warm stone**。颜色不改变科学图形或分析选择。窄屏上滚动到 Results，并在报告内横向滚动宽表格。图像应保持在面板内部。

## 当前界面的操作示例

上面的科学图仍是各次历史运行的验证材料。当前紧凑侧栏、任务提示、技能审阅卡片和图片输入框见[工作区图文操作](workspace-walkthrough.md)；其中截图记录 9 月 14 日的真实 OpenAI／GSE174302 流程（之后更新过品牌图像），不是预置对话。

## 教程证据范围

以下合成教程与带日期的公开队列示例保留原范围，不代表所有升级方法均已完整验收。当前 44 技能库和 14 个实验性方法路径见[配置方法指南](../guides/upgraded-methods.md)及[限定验证参考](../reference/research-validation.md)。

配置/就绪检查与实际科学执行是两回事。结果已完成且仍有效时，应读取注册表格/报告，不因 `ready=false` 重跑。纵向示例应检查不可评估访视及检测版本/阈值变化，而不只看有 VAF 的行。
