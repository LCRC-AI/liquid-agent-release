<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Introduction

## Liquid-biopsy analysis, guided by conversation

Liquid Agent helps you inspect liquid-biopsy datasets, choose an appropriate
analysis, and review locally generated figures, tables and reports. Describe
your question in ordinary language; the agent uses professional skills and local
tools to help carry it out. You can review a plan, change direction or stop a run.
There is no mandatory one-click pipeline.

For your first session, follow the installation guide for your computer. It takes you from the source download to a working browser window. Choose a model when you are ready to begin a conversation.

## Start Here

1. [Download and install](getting-started/installation.md): extract the ZIP and run the guided setup for macOS, Windows or Linux.
2. [Your first analysis](getting-started/quickstart.md): open the Web application,
   configure GPT, attach data, review a plan, and inspect a report.
3. [Explore illustrated use cases](getting-started/tested-workflows.md): short
   tasks and progressive analyses, with screenshots and locally produced figures.

## Source and license

From V0.2, the project's own code is available under [GNU GPL version 3 only](https://github.com/LCRC-AI/liquid-agent-release/blob/main/LICENSE). See the [source repository](https://github.com/LCRC-AI/liquid-agent-release) and [third-party notices](https://github.com/LCRC-AI/liquid-agent-release/blob/main/THIRD_PARTY.md).

## Choose your documentation

Open **History Versions → V0.2** for the [technical changes and supported scope](releases/v0.2.md). The [V0.1 history](releases/v0.1.md) retains the earlier feature set, model defaults and Capability Atlas.

The [workspace capability gallery](getting-started/capability-atlas.md), including a bilingual PDF, remains under **Getting Started**. Its dated captures illustrate the expanded workspace and retain their original input and evidence labels.

## What You Can Work With

- cfDNA genomic tracks, intervals, fragment signals and supported variant or
  copy-number inputs, with assay-specific prerequisites.
- Declared RNA, protein, metabolite, extracellular-vesicle and methylation
  tables for supported QC and exploratory analysis.
- Accepted digital-PCR partition counts and circulating-tumour-cell counts.
- Feature encoding when the required inputs, references and model dependencies
  are present.

The [capability matrix](reference/capability-matrix.md) distinguishes implemented
tools from method guidance and optional integrations. A skill's presence does not
mean every analysis for that modality is implemented or clinically validated.
This is a research tool, not a diagnostic service.

## Your Data and Your Decisions

Inspection and analysis run on your workstation or controlled server. GPT
receives useful summaries through the local privacy boundary, rather than raw
measurement tables. See [data privacy](guides/local-data-privacy.md) for the exact
scope. Web and the English-only CLI share the same backend agent; the browser
is not a separate, fixed decision tree.

Plans and reports belong to conversations. New outputs retain earlier history;
you can ask follow-up questions without repeating an analysis. The
[Web workbench guide](getting-started/web-ui.md) explains history, editing,
interruption and Trash.

## Find What You Need

Use the left-hand navigation, on-page contents list, or search. The language
control opens the corresponding English or Chinese page; it does not change
analysis settings. Markdown source files on GitHub remain bilingual for
contributors, while this website presents one language at a time.

## Using the current workspace

Start with the [illustrated workspace walkthrough](getting-started/workspace-walkthrough.md) for a newly executed GSE174302 study with real API calls, mapped figure questions, two-image follow-ups and reviewed skill changes. Synthetic practice examples and real-study examples remain separately labelled; operation success does not establish clinical validity.

## What is current

Use [Current state and validation](reference/current-state.md) for a compact map of the workspace and its scoped research evidence. Start with the GPT-6.1 Terra default or configure a compatible [local model](guides/local-models.md). Continue from [figure questions](guides/images-and-result-actions.md), [linked tasks and multi-level memory](guides/linked-tasks-and-memory.md), or [frozen prediction studies](guides/prediction-studies.md).

The public homepage is an English-only research introduction with a native water video; detailed operation stays in Docs. Your installed workbench retains its three-column layout, model choices and task history. A documentation or design refresh is not a new scientific validation run.

## Configured research methods

The current catalog contains **44 maintained skills** and **62 method registrations**. These are different inventories: skills provide guidance; a catalog entry can be implemented, external, advisory or conditional. V0.2 includes thirteen workstreams with fourteen configured research routes, because MOFA+ and DIABLO are distinct. It does not make every catalog entry runnable.

Use the [configured-method guide](guides/upgraded-methods.md), [exact contracts](reference/upgrade-method-contracts.md) and [research validation](reference/research-validation.md) to choose by actual input representation. They distinguish processed tables, instrument/read inputs, original-resource permissions and independently trained models. Inspection and configuration do not authorize execution; missing assay/reference/identity information remains a gate. Reports are research outputs, not diagnostic decisions.

<!-- BEGIN CHINESE TRANSLATION -->

---

<a id="chinese"></a>

# 项目介绍

## 通过对话开展液体活检分析

Liquid Agent 帮助您检查液体活检数据、选择合适的分析，并查看在本地生成的图形、表格和报告。您用自然语言描述问题，智能体借助专业技能和本地工具协助完成。您可以审阅计划、改变方向或停止任务；系统不强制执行一键式固定流程。

第一次使用时，先按照对应系统的步骤下载源码、打开安装文件。看到浏览器中的工作台后，再选择模型开始对话。

## 从这里开始

1. [下载与安装](getting-started/installation.md)：解压 ZIP，按照 macOS、Windows 或 Linux 的引导完成安装。
2. [第一次分析](getting-started/quickstart.md)：打开 Web 应用、配置 GPT、添加数据、审阅计划、查看报告。
3. [图文使用案例](getting-started/tested-workflows.md)：包含短任务和递进分析，以及截图和本地生成的结果图。

## 源码与许可证

自 V0.2 起，项目自有代码采用 [GNU GPL 第 3 版](https://github.com/LCRC-AI/liquid-agent-release/blob/main/LICENSE)。详见[源码仓库](https://github.com/LCRC-AI/liquid-agent-release)和[第三方声明](https://github.com/LCRC-AI/liquid-agent-release/blob/main/THIRD_PARTY.md)。

## 选择对应版本的文档

打开**历史版本 → V0.2**，查看[技术变化与支持范围](releases/v0.2.md)。[V0.1 历史](releases/v0.1.md)保留较早版本的功能、模型默认值及功能画廊。

[工作区功能图库](getting-started/capability-atlas.md)及其双语 PDF 保留在**快速入门**栏目下，以带日期截图展示扩展后的工作区，并保留原输入与证据标注。

## 可以处理哪些内容

- cfDNA 基因组轨道、区间、片段信号及受支持的变异或拷贝数输入；具体要求取决于检测类型。
- 显式声明的 RNA、蛋白、代谢物、细胞外囊泡及甲基化表格，可用于受支持的质控与探索性分析。
- 已接受的数字 PCR 分区计数与循环肿瘤细胞计数。
- 在输入、参考资源及模型依赖齐备时进行特征编码。

[能力矩阵](reference/capability-matrix.md)区分了已实现工具、方法指导和可选集成。存在某项 skill，并不意味着该模态的所有分析都已实现或经过临床验证。本项目是科研工具，不是诊断服务。

## 您的数据，由您决定

数据检查与分析在您的工作站或受控服务器中运行。GPT 通过本地隐私边界接收有用的汇总信息，而不是原始测量表格；具体范围参见[数据隐私](guides/local-data-privacy.md)。Web 与仅使用英语的 CLI 共用同一后台智能体；浏览器并非另一个固定决策树。

计划和报告归属于对话。新输出保留此前历史；您可以追问，而不必重复分析。[Web 工作台指南](getting-started/web-ui.md)说明了历史记录、编辑、中断和回收站的使用方式。

## 如何查找内容

使用左侧分类导航、页内目录或搜索。语言按钮会打开对应的英文或中文页面，不会改变分析设置。GitHub 上的 Markdown 源文件仍保留双语，方便维护；网页版一次只显示一种语言。

## 使用当前工作区

[工作区图文操作](getting-started/workspace-walkthrough.md)包含新执行的 GSE174302 研究、真实 API、选区追问、双图对话和技能审阅。合成练习与真实研究示例分别标明，操作成功不等于临床有效。

## 当前功能入口

[当前状态与验证](reference/current-state.md)集中列出工作区功能及限定范围的研究证据。可从默认 GPT-6.1 Terra 开始，也可配置兼容的[本地模型](guides/local-models.md)，进一步使用[图像追问](guides/images-and-result-actions.md)、[任务链接与多层记忆](guides/linked-tasks-and-memory.md)或[冻结预测研究](guides/prediction-studies.md)。

公开门户是仅英文科研介绍，使用原生水面视频，详细操作留在 Docs；已安装工作台保留三栏布局、模型选择和任务历史。文档或视觉更新不等于新增科研验证。

## 已配置的研究方法

当前目录包含 **44 个维护技能**和 **62 个方法注册项**，两者口径不同：技能提供指导；方法条目可能是已实现、外部、建议或条件性路径。V0.2 包含 13 项工作、14 条已配置研究路线，因为 MOFA+ 与 DIABLO 是两个独立入口，并不意味着每个目录条目均可执行。

按真实输入表示阅读[配置方法指南](guides/upgraded-methods.md)、[精确契约](reference/upgrade-method-contracts.md)和[研究验证](reference/research-validation.md)，区分已处理表格、仪器/读段输入、原资源权限与自主训练模型。检查和配置不等于执行授权；检测、参考或身份信息缺失仍是门槛。报告是研究结果，不是诊断决策。
