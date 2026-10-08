<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Introduction

## Liquid-biopsy analysis, guided by conversation

Liquid Agent helps you inspect liquid-biopsy datasets, choose an appropriate
analysis, and review locally generated figures, tables and reports. Describe
your question in ordinary language; the agent uses professional skills and local
tools to help carry it out. You can review a plan, change direction or stop a run.
There is no mandatory one-click pipeline.

These docs are for researchers using the application. Start with installation
and the first-analysis guide, then use the task-specific guides and references
for inputs, supported operations, and research limitations. The
[public dataset catalog](reference/public-liquid-biopsy-datasets.md) provides
reference cohorts and data-format guidance; the
[conversation runtime guide](guides/codex-runtime.md) explains source-runtime
configuration and tool permissions.

## Start Here

1. [Download and install](getting-started/installation.md): obtain the GitHub
   repository, prepare the environment, and install the launcher.
2. [Your first analysis](getting-started/quickstart.md): open the Web application,
   configure GPT, attach data, review a plan, and inspect a report.
3. [Explore the illustrated walkthrough](getting-started/workspace-walkthrough.md):
   a complete cfRNA example, with screenshots and locally produced figures.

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

<!-- BEGIN CHINESE TRANSLATION -->

---

<a id="chinese"></a>

# 项目介绍

## 通过对话开展液体活检分析

Liquid Agent 帮助您检查液体活检数据、选择合适的分析，并查看在本地生成的图形、表格和报告。您用自然语言描述问题，智能体借助专业技能和本地工具协助完成。您可以审阅计划、改变方向或停止任务；系统不强制执行一键式固定流程。

本文档面向使用应用的研究人员。建议先阅读安装与首次分析指南，再按任务查阅输入格式、受支持的操作及科研限制。
[公共数据目录](reference/public-liquid-biopsy-datasets.md)提供参考队列和格式说明，
[对话运行时指南](guides/codex-runtime.md)说明源码运行时配置及工具权限。

## 从这里开始

1. [下载与安装](getting-started/installation.md)：获取 GitHub 代码库、准备环境、安装启动器。
2. [第一次分析](getting-started/quickstart.md)：打开 Web 应用、配置 GPT、添加数据、审阅计划、查看报告。
3. [工作区图文教程](getting-started/workspace-walkthrough.md)：完整的 cfRNA 实操，包含截图和本地生成的结果图。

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
