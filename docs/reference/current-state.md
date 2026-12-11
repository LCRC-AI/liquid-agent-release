<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Current Capabilities and Validation

The [V0.2 technical record](../releases/v0.2.md) summarizes the current functional update. Use Liquid Agent to inspect local liquid-biopsy inputs, review an analysis, work with registered results and continue research across conversations. [Available capabilities and research subsets](capability-status.md) separates established workflows from implemented research routes that need additional real-input review. The [research bibliography](bibliography.md) provides literature context.

## Research capabilities

V0.2 includes **44 maintained skills** (5 orchestration, 20 shared methods, 19 assay specialists). The method advisor contains **62** entries, including **14** experimental upgrade routes across **13** workstreams; catalog size is not an installed engine count or clinical validation claim.

V0.2 preserves existing scientific workflows. Source inspection recognizes scored intervals and interval-signal matrices without transmitting sample/region identities or raw values. Explicit uploaded-file review is bound to one current message and its opaque, verified attachment receipt; it does not attach the surrounding directory or start analysis. Numeric longitudinal analysis preserves all registered visits, observed zero, missing collection and QC exclusions; it does not infer a hazard ratio or treatment advice.

Method correspondence is scoped. Explicit cfPeak source-core/CLAM profiles coexist with historical v1; MSstats-derived statistics now have eight original-default converter/AFT/full-contrast references and two separately declared sharper-control same-original-model design references. Original-default p/q failures and arbitrary-assay V1 limits remain visible. DIABLO retains its V1 legacy default and adds an explicitly selected source-compatible first-expansion profile with scoped original-method V2 comparisons. Original resources, independent length models, LC-MS postprocessing and paired multiomics each retain their own contract, rights, provenance and scientific limits. See [upgraded methods](../guides/upgraded-methods.md), [contracts](upgrade-method-contracts.md) and [validation](research-validation.md).

Constrained local contexts discover complete configuration contracts on demand and retain their configured budgets. Protocol checks use synthetic model replies and do not certify real small-model reasoning, image understanding, hardware fit or sustained scientific tasks. A demonstrated required-call capacity limit stops that dependent step and offers a capable local or online model under the user's choice; ordinary input, tool or server errors are diagnosed separately. No automatic provider change occurs. See [local models](../guides/local-models.md).

## What is available

| Area | Current behavior | Detailed guide |
| --- | --- | --- |
| Research workflow | Inspect inputs, propose a plan, run authorized steps, review figures/tables, continue from registered results and export reports. Prediction workflows separate training from frozen validation. | [Capability matrix](capability-matrix.md) |
| Data and assays | Local cfDNA signals and supported liquid-biopsy inputs; declared cfRNA, variant, methylation, proteomics and other assay tables route to their implemented methods. Optional tools and input prerequisites are checked. | [Supported data](capability-matrix.md) |
| Results and images | Ask and Use for next step preserve result context. Upload, paste, drop or stage up to four images. Select figure regions; exact underlying data are available only when a registered figure map supports them. A screenshot alone does not establish a sample identity. | [Image and result actions](../guides/images-and-result-actions.md) |
| Linked tasks | Select at least two conversations, create separate handoff snapshots and open a new synthesis conversation. Its long summaries, tables, figures and reports can appear in Results like other tasks. | [Linked tasks and memory](../guides/linked-tasks-and-memory.md) |
| Skills | 44 maintained packages span orchestration, shared methods and liquid-biopsy assays. Relevant skills are loaded as needed. Proposed personal changes remain reviewable additions/deletions until accepted; remembering a preference does not accept a skill edit. | [Professional skills](../guides/professional-skills.md) |
| Continuity and learning | Persisted task state, compact summaries and checkpoints survive reopening. Explicit user preferences span tasks; local behavior learning adds applicable advisory experience. Current instructions override old memory and experience. | [Task and user memory](../guides/linked-tasks-and-memory.md), [behavior learning](../guides/behavior-learning.md) |
| Models | The shared cloud menu includes GPT-6.2 Astra/Sol, optional Healthcare configurations and Gemini 4 models. `auto` defaults to GPT-6.1 Terra. GPT-5.6 is removed; historical explicit IDs are retained but blocked until manual reselection. Other supported pins remain fixed. Compatible local profiles use readable model names, with hardware and tool/multimodal checks. | [Cloud configuration](../guides/openai-configuration.md), [local models](../guides/local-models.md) |
| Interface | Compact resizable panels, per-task running indicators, unread completion dots, Sources highlighting, Trash/restore, and reviewed changes at their original conversation turn. | [Web workbench](../getting-started/web-ui.md) |

## Installation, storage and privacy

`liquid-agent` opens the Web workbench; `liquid-agent cli` enters the terminal interface. `web` remains an alias. The source folder includes setup scripts for macOS, Linux and Windows. During setup, choose a **personal data directory** separate from research inputs. Local-model weights use its `models/` child. See [installation](../getting-started/installation.md).

Private configuration, credentials, user memory and skill amendments belong to personal storage. User memory normally uses `memory/preferences.sqlite3`; task memory and handoffs belong to task-owned output folders. Without the installation's explicit storage setting, the runtime uses its OS configuration root. `liquid-agent skills root` reports the effective skill directory. Moving to Trash is reversible; permanently deleting a task removes its owned state, not its original datasets or independently retained linked-task snapshots.

The memory curator considers explicit intent, stable cross-task relevance, corrections and sensitive-data boundaries. Adaptive context gradually loses retrieval weight; its age bands progress from recent to monthly, quarterly and yearly. Consolidation is guided at meaningful task boundaries, **not a scheduled background summarizer**. Active durable preferences stay precise until corrected or forgotten. Memory does not preserve hidden reasoning traces or guarantee perfect recall.

Local computation does not mean cloud requests contain no information: configured cloud models receive permitted summaries and deliberately submitted images/text. Local inference can avoid cloud model requests when configured accordingly; model installation still needs downloads. There is no blanket claim that every third-party runtime is offline. See [local model privacy and validation](../guides/local-models.md).

<!-- BEGIN CHINESE TRANSLATION -->

---
<a id="chinese"></a>

# 当前功能与验证状态

[V0.2 技术记录](../releases/v0.2.md)汇总当前功能更新。使用 Liquid Agent 检查本地液体活检输入、审阅分析、读取登记结果，并在对话之间接续研究。[可用功能及研究子集](capability-status.md)区分稳定流程与需要进一步真实输入复核的已实现研究路线。[研究文献目录](bibliography.md)提供文献背景。

## 研究功能

V0.2 的维护技能目录共 **44** 项（5 统筹、20 共享方法、19 检测专家）。方法顾问有 **62** 条目，其中 **14** 条实验性升级路径对应 **13** 个工作项；目录数量不代表已安装引擎或临床验证。

V0.2 保留既有科学流程。结构化输入检查识别带分数区间与区间信号矩阵，原始样本/区域身份和数值留在本地。附件审查绑定当前消息明确选择的、凭据验证的单个文件，不附加其所在目录或自动分析。数值纵向分析保留全部已登记访视、实测零、未采集和 QC 排除，不推断风险比或治疗建议。

原方法符合仅限已对照范围。明确的 cfPeak 源码核心/CLAM profile 与旧 v1 并存；MSstats-derived 统计已有八个原默认转换/AFT/完整对比参考，以及两个另行声明的更精确控制相同原模型设计参考；原默认 p/q 失败和任意检测 V1 限制保留。DIABLO 旧默认仍为 V1，新增明确选择的源初始化第一轮 profile 具有限定原方法 V2 对照。原资源、自有长度模型、LC-MS 后处理及配对多组学分别保留契约、使用条件、溯源与科学限制。见[升级方法](../guides/upgraded-methods.md)、[契约](upgrade-method-contracts.md)和[验证](research-validation.md)。

受限本地上下文按需发现完整配置契约并保留配置预算。协议测试使用合成模型回复，不证明真实小模型推理、读图、硬件适配或长期科研任务已经通过。只有必要调用的容量限制已确证时，才停止依赖步骤，由用户选择有能力的本地或线上模型；普通输入、工具和服务错误分别排查，不自动切换 provider。见[本地模型](../guides/local-models.md)。

## 当前可用功能

| 范围 | 当前行为 | 详细指引 |
| --- | --- | --- |
| 研究流程 | 检查输入、制定计划、执行已授权步骤、查看图表、基于登记结果继续并导出报告。预测工作流分离训练与冻结验证。 | [能力矩阵](capability-matrix.md) |
| 数据与检测类型 | 本地 cfDNA 信号及已支持的液体活检输入；已声明类型的 cfRNA、变异、甲基化、蛋白组等表格路由至已有算法，并检查可选工具和输入前提。 | [支持的数据](capability-matrix.md) |
| 结果与图片 | Ask 与 Use for next step 保留结果上下文。支持上传、粘贴、拖入或暂存最多四张图片；可选择图中区域。只有已登记的数据映射才能提供精确原始数据，截图本身不能确定样本身份。 | [图片与结果操作](../guides/images-and-result-actions.md) |
| 链接任务 | 选择至少两个对话，生成各自的交接快照，开启综合对话。较长总结、表格、图形和报告可以像普通任务一样出现在 Results。 | [链接任务与记忆](../guides/linked-tasks-and-memory.md) |
| 技能 | 44 个维护中的技能包，覆盖总调度、通用方法和液体活检检测类型，按需加载。个人技能草案可逐项审阅增删，接受后才应用；记住偏好不等于接受技能修改。 | [专业技能库](../guides/professional-skills.md) |
| 接续与学习 | 持久化任务状态、精简总结和检查点支持重新打开；用户偏好可跨任务延续，本地行为学习提供适用的建议性经验。当前指令优先于旧记忆与经验，任务删除与链接快照有明确归属规则。 | [任务与用户记忆](../guides/linked-tasks-and-memory.md)、[行为学习](../guides/behavior-learning.md) |
| 模型 | 云端菜单可选择 GPT-6.2 Astra／Sol、可选的 Healthcare 配置和 Gemini 4 等模型；`auto` 默认 GPT-6.1 Terra。GPT-5.6 已移除，历史显式 ID 保留但阻止请求，需用户手动重选；其他受支持的固定型号不变。本地兼容配置显示可读模型名，并检查硬件、工具与多模态条件。 | [云端配置](../guides/openai-configuration.md)、[本地模型](../guides/local-models.md) |
| 界面 | 紧凑可调宽面板、任务运行指示、未读完成蓝点、Sources 高亮、回收站与恢复；技能修改卡片保留在发起轮次。 | [Web 工作台](../getting-started/web-ui.md) |

## 安装、存储与隐私

`liquid-agent` 打开 Web 工作台，`liquid-agent cli` 进入终端；`web` 别名继续可用。源码文件夹提供 macOS、Linux 与 Windows 的安装脚本。安装时选择独立于研究输入的**个人数据目录**，本地模型权重使用其 `models/` 子目录。详见[安装指南](../getting-started/installation.md)。

私有配置、凭据、用户记忆与技能修改属于个人存储。用户记忆通常使用 `memory/preferences.sqlite3`；任务记忆与交接文件位于任务专属输出目录。没有安装器明确指定的目录时，使用操作系统配置根目录。`liquid-agent skills root` 显示实际技能路径。移入回收站可恢复；彻底删除任务会清理其专属状态，不删除原始数据或链接任务独立保留的快照。

记忆管理考虑明确意愿、稳定的跨任务价值、纠正和敏感信息边界。适应性记忆逐渐降低检索权重，时间层级从近期过渡为月度、季度和年度。语义整理在有意义的任务边界受技能指导进行，**不是定时后台摘要服务**。有效的持久偏好在纠正或遗忘前保持精确；记忆不保存隐藏推理轨迹，也不保证永不遗漏。

本地计算不代表云端请求完全没有信息：云端模型会接收允许的摘要及用户主动提交的图片／文字。正确配置的本地推理可以避免云端模型请求，但模型安装仍需下载；不能笼统保证所有第三方运行时都离线。参见[本地模型隐私与验证](../guides/local-models.md)。
