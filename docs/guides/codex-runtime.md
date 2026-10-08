<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Codex Conversation Runtime

LIQUID-Agent uses the open-source Codex runtime for its default OpenAI conversation
route in both the Web workspace and terminal shell. The selected GPT model helps
inspect an attached dataset, propose supported steps, interpret local tool
results, and prepare scientific reports. You can review a plan, change direction,
or stop a run; an ordinary message is not a fixed analysis pipeline.

Gemini and compatible local-model profiles use their own provider connections
with the same application tools and privacy boundary. They do not send their
requests through Codex. See [cloud configuration](openai-configuration.md) and
[local model setup](local-models.md).

## Installation and Configuration

For a source installation, make an official Codex runtime available as `codex`
on `PATH`, or set `LIQUID_AGENT_CODEX_BIN` to its absolute executable path. Use a
runtime version compatible with your LIQUID-Agent installation; replacing the
runtime independently can cause a protocol or tool error. Read the
[installation guide](../getting-started/installation.md) for the application
prerequisites and launch commands.

The OpenAI route uses your configured API key and selected GPT model. It does not
use a ChatGPT subscription login or select another provider or a more expensive
model automatically. Missing credentials or runtime errors are reported instead
of being replaced with a template answer. Configure the key and model through
the workbench model menu or the [terminal interface](../getting-started/interactive-shell.md).
The runtime keeps its application conversation state in private local storage;
it does not load your personal Codex configuration, authentication file, or plugins.

For offline diagnostics, `LIQUIDBIOPSY_LLM_PROVIDER=none` disables online model
use. This is a diagnostic mode, not a replacement scientific conversation model.

## Using the Conversation

1. Attach the intended source and describe your scientific question, measurements,
   and permitted next step.
2. Review the proposed plan and its input, resource, and method prerequisites.
3. Run a supported step when ready, then inspect the registered figures, tables,
   and report. Configuration and planning do not themselves run an analysis.
4. Ask follow-up questions or use **Guide** while a turn is active to adjust later
   decisions. Guidance does not change the inputs of a numerical computation
   already running; use **Stop** to cancel it.

Stop cancels the current turn and its scientific work, while the Web service
remains available. Some direct prediction fits can stop only between numerical
phases. Interrupted work is not reported as a successful analysis. Completed
results remain available for review and continuation. See
[the first-analysis guide](../getting-started/quickstart.md),
[prediction studies](prediction-studies.md), and
[linked tasks and memory](linked-tasks-and-memory.md).

Switching GPT models, providers, or local profiles within the same conversation
preserves safe conversation context, attachments, the current plan, completed
results, and task memory. Earlier relevant decisions can be retrieved from task
checkpoints when they fall outside recent context. This does not promise that
all old messages fit verbatim in every model's prompt; provider privacy rules
still apply. Editing history invalidates context superseded by that edit.

Conversations own their results and history. Trash stops work while preserving
recoverable results; Restore reactivates the same conversation. Permanent deletion
removes that conversation's owned results, uploads, and runtime history, while
preserving original input files and unrelated conversations.

## Tools and Permissions

The model can use LIQUID-Agent's supported tools to inspect attached sources,
configure explicit measurement contracts, propose plans, run validated scientific
steps, review registered results, consult skills and literature abstracts, and
publish reports. Required units, labels, reference resources, and method inputs
must be supplied rather than guessed. A requested method remains unavailable
until its implemented tool and prerequisites support it.

This route does not expose general shell commands, unrestricted filesystem reads,
browser automation, external apps/plugins, image generation, or multi-agent
execution. Arbitrary model-written Python scripts are not enabled. Registered
scientific tools remain responsible for validating their inputs and access.
Unsupported requests should receive an explanation rather than invented output.

## Privacy and Research Limits

Ordinary scientific tool results keep records, matrices, file previews, and figure
pixels local; the remote model receives permitted measurement semantics, status,
and statistical summaries. Explicit image attachments and selected figure crops
are sent to the selected vision-capable model. Review
[local data and privacy](local-data-privacy.md) and
[image questions](images-and-result-actions.md) before sharing sensitive material.

Successful tool execution does not establish clinical validity or guarantee that
the model interpreted every detail correctly. Read the report's methods,
provenance, diagnostics, and limitations. If report publication fails after an
analysis, a completed scientific report must not be assumed to exist.

<!-- BEGIN CHINESE TRANSLATION -->

---

<a id="chinese"></a>

# Codex 对话运行时

LIQUID-Agent 的默认 OpenAI 对话路径使用开源 Codex 运行时，Web 工作区与终端
Shell 共用这一路径。选定的 GPT 模型协助检查已添加数据集、提出受支持的步骤、
解释本地工具结果并编写科研报告。您可以审阅计划、改变方向或停止任务；普通消息
并不对应一条固定分析流水线。

Gemini 与兼容的本地模型配置使用各自的服务连接，并沿用同一套应用工具和隐私
边界；它们不会通过 Codex 发送请求。参见[云端配置](openai-configuration.md)
与[本地模型设置](local-models.md)。

## 安装与配置

源码安装时，使官方 Codex 运行时以 `codex` 命令出现在 `PATH` 中，或把
`LIQUID_AGENT_CODEX_BIN` 设置为该程序的绝对路径。使用与您的 LIQUID-Agent
安装版本兼容的运行时；独立替换运行时可能造成协议或工具错误。
[安装指南](../getting-started/installation.md)列出了应用前提条件和启动命令。

OpenAI 路径使用您配置的 API key 和选定的 GPT 模型，不使用 ChatGPT 订阅登录，
不会自动改用其他提供方或更昂贵的模型。缺少凭据或运行时出错会直接报告，
不会用模板回答代替。可通过工作台模型菜单或[终端界面](../getting-started/interactive-shell.md)
设置密钥与模型。应用的运行时对话状态保存在本地私有存储中，不加载您个人的
Codex 配置、认证文件或插件。

离线诊断可以设置 `LIQUIDBIOPSY_LLM_PROVIDER=none`，禁用在线模型调用。
这是诊断模式，不是另一种科研对话模型。

## 使用对话

1. 添加目标数据源，说明科研问题、测量含义和允许的下一步操作。
2. 审阅建议计划及输入、资源和方法前提条件。
3. 准备好后执行受支持的步骤，再检查已登记的图形、表格和报告。
   配置与规划本身不会执行分析。
4. 继续追问，或在轮次活跃时用 **Guide** 调整后续决定。
   指导消息不改变已运行数值计算的输入；取消该计算应使用 **Stop**。

Stop 取消当前轮次及其科研工作，但 Web 服务继续可用。部分直接预测拟合只能在
数值阶段之间停止。中断的工作不会被报告为分析成功，已完成结果仍可审阅和续接。
参见[首次分析](../getting-started/quickstart.md)、[预测研究](prediction-studies.md)
与[任务链接和记忆](linked-tasks-and-memory.md)。

在同一对话内切换 GPT 型号、提供方或本地配置，会保留安全对话上下文、附件、
当前计划、已完成结果和任务记忆。较早的相关决定超出近期上下文时，可从任务
检查点检索；这不承诺每个模型都能逐字容纳全部旧消息，提供方隐私规则仍然适用。
修改历史会使被该编辑替代的上下文失效。

对话拥有各自的结果与历史。移入 Trash 会停止工作并保留可恢复结果；Restore
恢复同一个对话。永久删除会移除该对话所属的结果、上传内容和运行时历史，
原始输入文件及无关对话仍予保留。

## 工具与权限

模型可以通过 LIQUID-Agent 已支持的工具检查数据源、配置明确的测量契约、
提出计划、运行有效科研步骤、审阅登记结果、查阅技能与文献摘要，并发布报告。
必须提供所需单位、标签、参考资源和方法输入，不能由模型猜测。
只有实际实现的工具和前提条件支持某项方法时，它才可执行。

这一路径不开放通用 Shell 命令、不受限制的文件读取、浏览器自动化、外部
应用或插件、图像生成或多智能体执行，也不允许执行模型临时编写的任意 Python
脚本。登记的科研工具仍负责验证输入与访问权限。对于不受支持的请求，应解释
限制，而不是编造输出。

## 隐私与科研限制

常规科研工具的记录、矩阵、文件预览和图像像素留在本地；远程模型接收允许的
测量语义、状态和统计汇总。显式图片附件及图形选区会发送给选定的视觉模型。
分享敏感材料前，请阅读[本地数据与隐私](local-data-privacy.md)
及[图片提问](images-and-result-actions.md)。

工具成功执行不证明临床有效，也不保证模型正确理解每个细节。请检查报告的
方法、来源、诊断和限制。若分析之后报告发布失败，不能假定已经存在完整科研报告。
