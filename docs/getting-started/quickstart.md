<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Your First Analysis

Start after [installation](installation.md). You do not need to write Python
code to use the Web workbench.

For a complete real-data example, use the [GSE174302 illustrated workflow](workspace-walkthrough.md): actual API answers, result-region questions, multi-image input and reviewed skill learning.

## 1. Open the Application

If the workbench is already open after setup, continue to the model menu. To return later, open the folder you extracted and use the launcher for your computer.

| Computer | Open the workbench |
| --- | --- |
| Mac | Double-click `start_liquid_web.command`. |
| Windows | Double-click `start_liquid_web_windows.cmd`. |
| Linux | Open a new terminal and run `liquid-agent`. |

Keep the launch window open while you work. The browser shows a local address. On the empty conversation screen, **Portal guide** opens the installation article in the selected language, even offline. For the terminal interface, run `liquid-agent cli`.

## 2. Configure GPT

If you prefer a local model, follow [local model setup](../guides/local-models.md) and continue to step 3.

Use the model selector and **Manage keys** to enter your OpenAI API key. Start
with `auto`, which selects `gpt-6.1-terra`. Select a specific model, such as `gpt-6.2-sol`, to pin it.
The menu shows model names and key status. If authentication
fails, inspect the error and key configuration rather than treating a failed
response as a successful analysis. See [GPT configuration](../guides/openai-configuration.md).

## 3. Attach a Dataset

Choose **New chat**, select a local dataset folder, and wait for the scan to
finish. Keep your data disk mounted while working. Scanning identifies available
inputs; it does not mean an analysis has run.

If you want to practise first, the [illustrated examples](tested-workflows.md) use small synthetic inputs. For your own study, review the [assay input requirements](../guides/assay-tables.md) before choosing a folder.

## 4. Ask, Review, Then Authorize

Begin with a focused request such as:

> Inspect these data locally. Explain what they measure, which inputs are
> missing, and propose one useful QC analysis with a figure and a table.
> Do not run it yet.

Review the proposed inputs, prerequisites and plan. If it fits your question:

> Run that QC analysis only. Include the figure, table and a short scientific
> interpretation in the report. Do not start a further analysis yet.

The precise plan depends on your files. A prerequisite question is not a failure:
unsupported or ambiguous data must be clarified, not silently reinterpreted.

## 5. Inspect Results and Continue

Open **Results** and read the report, embedded images, tables and limitations.
Then ask a question grounded in the output, for example:

> Based on this QC, what should I examine next? Explain the evidence first and
> propose a new focused plan. Do not repeat the completed analysis.

New reports and plans retain earlier history. You decide whether to authorize
the next analysis. See the [Web guide](web-ui.md) for report history, changing a
plan, editing a message and stopping an active task.

## Before You Leave

**Stop** interrupts the active job, not the service. Closing the last local Web
page or pressing `Ctrl+C` in the launching terminal can shut down the service.
Keep a page open during a run. Deleting a conversation sends its owned records
to Trash; restoring it is distinct from starting a fresh conversation.

The [CLI guide](interactive-shell.md) provides the equivalent terminal workflow.
CLI interface text remains English even when the website is Chinese.

## If you use a local model

A cloud key is not required for a configured local profile. Use **Manage local models**, select its human-readable name, and check that its server is running. Follow [local-model setup](../guides/local-models.md); installed weights and a successful tool probe do not establish scientific accuracy for every workflow.

## Choose the correct input contract

For a new research method, first ask: “Inspect the attached files and explain the measured representation, missing assay/reference requirements and supported method. Do not run analysis or download resources.” The model can then prepare an owned typed contract when the necessary information is actually supplied. Review the exact discovered task before authorizing it.

A protein matrix is not a proteomic feature-long export; a gene matrix is not a FASTQ stream; track width is not molecular fragment length. Original-resource models stay blocked without the separate host review. An independent length model needs its own reviewed train/infer purpose, true independent labels and subject-disjoint splits; synthetic engineering does not supply a usable clinical model. See [configured methods](../guides/upgraded-methods.md).

When a visit table is attached, a numerical timeline request should retain every declared visit, measured zero, reported missing/QC states and assay/threshold changes. No plot is implied by requesting a numeric summary. Missing values are not zero or negative; reported detection status is not clinical truth.

<!-- BEGIN CHINESE TRANSLATION -->

---

<a id="chinese"></a>

# 第一次分析

请先完成[安装](installation.md)。使用 Web 工作台不需要编写 Python 代码。

完整真实数据实操见 [GSE174302 图文流程](workspace-walkthrough.md)，包含实际 API 回答、图中选区追问、多图输入和技能审阅。

## 1. 打开应用

如果安装后已经打开工作台，可直接进入下一步。以后再次使用时，打开之前解压的文件夹，按系统选择启动方式。

| 电脑 | 打开工作台 |
| --- | --- |
| Mac | 双击 `start_liquid_web.command`。 |
| Windows | 双击 `start_liquid_web_windows.cmd`。 |
| Linux | 新开终端，运行 `liquid-agent`。 |

使用期间请保持启动窗口打开。浏览器会显示本机地址。在空白对话页点击**使用指南**可打开当前界面语言的本地安装文章，离线也能阅读。如需终端对话，运行 `liquid-agent cli`。

## 2. 配置 GPT

如果选择本地模型，请按[本地模型指南](../guides/local-models.md)完成配置后，直接进入第 3 步。

通过模型选择器中的 **Manage keys（管理密钥）**输入 OpenAI API key。默认 `auto` 选择 `gpt-6.1-terra`，也可手动选择并固定型号，例如 `gpt-6.2-sol`；菜单直接显示模型名和密钥状态。如果身份验证失败，应检查报错与密钥配置，不能将失败回复当成成功分析。详见 [GPT 配置](../guides/openai-configuration.md)。

## 3. 添加数据集

选择 **New chat（新对话）**，添加本地数据集文件夹，等待扫描完成。工作期间请保持数据盘挂载。扫描用于识别可用输入，不意味着已经执行分析。

想先练习时，可以使用[图文示例](tested-workflows.md)中的小型合成数据。使用自己的研究数据时，请先核对[检测数据格式要求](../guides/assay-tables.md)，再选择文件夹。

## 4. 先提问、审阅，再授权

可以从一个聚焦的请求开始：

> 在本地检查这些数据，解释测量的含义、缺少哪些输入，并提出一项有用的质控分析，包含一张图和一张表。先不要执行。

审阅输入、前置条件及计划。如果符合您的问题，再回复：

> 只执行刚才那项质控分析。在报告里加入图、表和简短的科学解释。暂时不要启动后续分析。

具体计划取决于您的文件。询问前置条件不等于失败：对于不受支持或语义不明的数据，系统应澄清，而不是擅自重新解释。

## 5. 查看结果并继续

打开 **Results（结果）**，阅读报告、嵌入的图像、表格及局限性。然后根据结果提出问题，例如：

> 根据这次质控，下一步应该检查什么？先解释依据，再提出一个新的聚焦计划，不要重复已完成的分析。

生成新报告和计划时会保留此前历史。是否授权下一步由您决定。报告历史、调整计划、编辑消息和停止任务等操作详见 [Web 指南](web-ui.md)。

## 离开之前

**Stop（停止）**中断当前任务，而不是关闭服务。关闭最后一个本地 Web 页面，或在启动服务的终端按 `Ctrl+C`，可能会关闭服务。运行期间请保持页面打开。删除对话会将其自有记录送入回收站；恢复旧对话与新建对话是两种不同操作。

[CLI 指南](interactive-shell.md)提供等效的终端工作方式。即使网站选择中文，CLI 界面仍保持英语。

## 使用本地模型时

已配置的本地模型不需要云端密钥。通过 **Manage local models（管理本地模型）**下载后按名称选择，系统会自动配置并启动所需的托管服务。详见[本地模型配置](../guides/local-models.md)；权重安装、工具探测通过与完整科研流程验收是不同阶段。

## 选择正确的输入契约

新研究方法应先请求：“Inspect the attached files and explain the measured representation, missing assay/reference requirements and supported method. Do not run analysis or download resources.” 只有所需信息真实提供后，模型才能准备对话自有的类型化契约。授权前审阅实际发现的任务。

蛋白矩阵不等于蛋白特征长表；基因矩阵不是 FASTQ；轨道宽度不是分子片段长度。原资源模型需要独立的本地主机审查，否则保持阻止。自主长度模型需要其训练/推断专用审查范围、真实独立标签和受试者互斥划分；合成工程验证不提供可用的临床模型。参见[已配置方法](../guides/upgraded-methods.md)。

添加访视表后，数值时间线应保留每个声明访视、测得的零值、报告的缺失/QC 状态以及检测版本/阈值变化。请求数值汇总不意味着授权画图。缺失不是零或阴性；报告的检出状态不等于临床真相。
