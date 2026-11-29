<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Codex Conversation Runtime

> Maintainer reference. Excluded from the user documentation site.

Liquid Agent uses the open-source Codex app-server as its default natural-language
controller. Both the terminal shell and Web messages use this controller. GPT
chooses scientific tools, observes their results, and answers the user; a fixed
intent classifier no longer decides every natural-language interaction.

The Gemini backend reuses this application's conversation
controller, privacy gateway and scientific tools through `gemini_transport.py`.
It does **not** route Gemini through Codex or expose Codex's general-purpose
tools. Provider changes reconnect with the retained privacy-reviewed application
context, not another provider's native transcript. See
[Gemini configuration and data-use terms](openai-configuration.md).

The optional local backend also uses this controller and validated tool boundary.
Its configured Ollama or Hugging Face profile runs through the local transport;
it does not use the Codex app-server for local inference. See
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

## Method configuration tools

The current controller adds typed setup for the experimental routes:

- `configure_cfrna_peaks`, `configure_size_deconvolution`
- `configure_exai_representation`, `configure_genellm_representation`
- `configure_lcms_features`, with the separate `configure_lcms_qc` policy
- `configure_proteomics_statistics`, `configure_ddpcr_clustering`
- `configure_read_error_model`, `configure_fragmentation_origin`
- `configure_multiomics` (MOFA+ or DIABLO), `configure_cfrna_targets`
- `configure_fragment_length_tf` (original resources or a separate independent train/infer contract), `configure_cna_monitoring`

These tools validate/snapshot bounded inputs; they do not execute analysis, accept resource terms or grant access. Original-resource review and independent training/inference are distinct host scopes and cannot be supplied by a tool-JSON boolean. Inspect again and execute only an exact returned task key after the user's authorization. `completion_status=complete` can coexist with `ready=false`; use the registered outputs instead of treating that as an unfinished task. Unknown assay/patient/control/reference declarations remain unknown.

A supported explicit current-message attachment inspection reviews that single upload structurally without registering a dataset source or scanning its parent. Source-intake metadata is also a bounded structural audit, not a model-created assay or validated provenance. See [setup](upgraded-methods.md), [privacy](local-data-privacy.md) and [exact contracts](../reference/upgrade-method-contracts.md).

## Local configure-contract discovery

For constrained local profiles, configure-contract discovery is rebuilt from the current code on resume. Saved activation is bound to the conversation, profile and catalog/schema digests; stale activation is reset rather than replaying saved schemas. Discovery is a read-only protocol step and cannot grant execution or resource permission. Complete older history groups can be summarized by the same local model. If a necessary call genuinely remains blocked by context or tool capacity after diagnosing other causes, preserve results/history and offer a capable local or online model under user choice, with no automatic provider change. The cloud tool catalog is unchanged. See [Local Language Models](local-models.md).


## Biweekly Maintenance

The project owner's Codex task has a biweekly maintenance schedule. This is a
development automation on that machine, not a background updater installed in
every Liquid Agent client. It needs that Codex host and project to be available.

Each maintenance run should:

1. Verify official model availability, pricing, deprecations, and Responses API changes.
2. Update only the reviewed catalog and necessary adapter changes; preserve pinned models and keys.
3. Run configuration, request-shape, shared-runtime, and Web regression tests in `yang_mac`.
4. Use only small synthetic live requests if needed. Do not submit real datasets or run paid scientific workloads.
5. Report verified changes, failures, and unavailable account access. Do not auto-commit, push, or claim success after failed tests.

Do not infer the cheapest model by alphabetically sorting `/models`, or blindly
rewrite a user's pinned model. The catalog's review date and source URLs make
the decision auditable.


<!-- BEGIN CHINESE TRANSLATION -->

---

<a id="chinese"></a>

# Codex 对话运行时（中文）

> 维护者资料，不随用户文档站点发布。

Liquid Agent 使用开源 Codex app-server 作为默认自然语言控制器。终端 Shell 和 Web 消息均使用该控制器。GPT 选择科学工具、观察结果并回答用户；不再由固定意图分类器决定每次自然语言交互。

Gemini 后端通过 `gemini_transport.py` 复用本应用的对话控制器、隐私网关和科学工具，**不**将 Gemini 请求交给 Codex，也不开放 Codex 通用工具。切换服务商时，使用保留的、经隐私网关处理的应用上下文重新连接，不复用另一家服务商的原生记录。参见 [Gemini 配置与数据使用条款](openai-configuration.md)。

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

协议参考：[Codex App Server](https://learn.chatgpt.com/docs/app-server)。

## 方法配置工具

当前控制器为实验性路径提供类型化配置：

- `configure_cfrna_peaks`, `configure_size_deconvolution`
- `configure_exai_representation`, `configure_genellm_representation`
- `configure_lcms_features` 及独立 `configure_lcms_qc` 策略
- `configure_proteomics_statistics`, `configure_ddpcr_clustering`
- `configure_read_error_model`, `configure_fragmentation_origin`
- `configure_multiomics`（MOFA+ 或 DIABLO）, `configure_cfrna_targets`
- `configure_fragment_length_tf`（原资源或独立的自主 train/infer 契约）, `configure_cna_monitoring`

这些工具只验证/快照有界输入，不执行分析、接受资源条款或授权访问。原资源审查与自主训练/推断属于不同本地主机范围，工具 JSON 布尔值不能提供授权。配置后重新检查，仅在用户授权后执行精确返回的任务键。`completion_status=complete` 可以与 `ready=false` 同时存在，应使用注册结果，不当成未完成任务。未知检测/患者/控制/参考仍保持未知。

对受支持的明确当前消息上传进行检查，只审查该单文件结构，不注册数据源或扫描父目录。来源元数据审查同样是有界结构检查，不是模型生成的检测或已验证出处。参见[配置](upgraded-methods.md)、[隐私](local-data-privacy.md)和[契约](../reference/upgrade-method-contracts.md)。

## 本地配置契约发现

受限本地配置在恢复时从当前代码重建契约发现状态。保存的激活状态绑定对话、配置及目录/schema 摘要；过期状态会重置，不重放保存的 schema。发现是只读协议步骤，不能授予执行或资源权限。较早的完整历史组可由同一本地模型概括。排除其他原因后，必要调用仍确实因上下文或工具能力无法进行时，保留结果/历史，由用户选择有能力的本地或线上模型，不自动切换 provider。云端工具目录保持不变。见[本地语言模型](local-models.md)。

## 每两周维护

项目所有者的 Codex 任务有每两周维护计划。这是该机器上的开发自动化，不是安装到每个 Liquid Agent 客户端的后台更新器，需要对应 Codex 主机与项目可用。

每次维护应：

1. 验证官方模型可用性、价格、弃用和 Responses API 变化。
2. 仅更新审查后的目录和必要适配器，保留固定模型与密钥。
3. 在 `yang_mac` 中运行配置、请求结构、共享运行时和 Web 回归测试。
4. 必要时仅使用小型合成实时请求，不提交真实数据集或运行付费科学工作负载。
5. 报告已验证变化、失败和不可用账户访问；不自动提交、推送，也不在测试失败后声称成功。

不要通过对 `/models` 按字母排序来推断最便宜模型，也不要盲目重写用户固定的模型。目录的审阅日期与来源 URL 使决策可审计。
