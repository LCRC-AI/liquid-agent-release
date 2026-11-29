<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Local Behavior Learning

Behavior learning quietly records conditional experience from liquid-biopsy
research tasks. It uses the existing conversation and analysis controls: there is
no new panel, questionnaire, or notification after each task. The aim is to avoid
repeating a demonstrated mistake and to improve relevant future suggestions.

## How it differs from memory

| System | What it retains | How it helps |
| --- | --- | --- |
| Long-term user memory | User-stated background and cross-task preferences, with their evidence | Keeps relevant personal context available across conversations |
| Task memory | A task's decisions, corrections, progress, checkpoints and result references | Continues the same research task without losing completed work |
| Behavior learning | Conditional experience about a decision, correction or recovery, with local provenance and evidence status | Adds relevant advisory checks to a later task |

For example, “I prefer concise reports” belongs in user memory. A particular
cohort's repeated measurements belong in task state. A supported correction that
the agent missed patient-level dependence can become a conditional reminder to
check repeated measurements before suggesting a design. It does not decide which
statistical model to run or establish a universal scientific rule.

Experiences do not edit maintained Skills, private accepted Skill changes, tool
contracts, permissions, model weights, or past research results. Current user
instructions and current task evidence take priority. A successful operation and
a user's correction are not independent scientific validation. Candidate,
conflicting, dormant and forgotten experience is not silently treated as reliable
advice. Experience reuse stays within the current supported tool catalogue.

The original observation stage remains part of an experience's provenance. The
backend maintains a fixed set of appropriate stages for each supported check;
the learning model cannot broaden this set. When a later task matches the
recorded assay, data representation, cohort structure and value semantics that
were established, the same check may appear earlier in an applicable stage. For
example, a repeated-measurement correction observed during analysis can prompt a
dependence check during planning, while preserving its original analysis context. Scientific checks require at least one confirmed fact about the assay, data,
cohort or task before they can carry over. Earlier observations that record only
the workflow stage remain available for review as candidates in the local summary.

Real edits to a source conversation and permanent deletion of that source
withdraw its superseded supporting observations. The application recalculates
whether remaining support justifies reuse and refreshes the package accordingly;
it does not keep advice active merely because an older model transcript retained
it. This does not erase unrelated task results or long-term user memory.

## Background operation and privacy

The controller derives bounded, controlled categories from actual task facts.
Only supported issue and action categories can become experience; raw user prose,
patient records, matrices, file contents, tool arguments and hidden reasoning are
not learning inputs. The readable summary is generated for inspection and is not
read back as executable instructions.

Background classification uses the same selected provider and model, with that
provider's existing privacy boundary. It does not switch providers, select a more
expensive model, or send local-only experience to a remote model. Unsupported or
unavailable classification is skipped rather than invoking another provider.
Foreground research takes priority; optional learning failure does not mark a
scientific task as failed or rerun completed analysis.

The default limits are **20 background requests per UTC day**, **8,000 input
characters**, **1,200 output tokens** and **45 seconds per request**. These are
learning limits, separate from the foreground conversation. They are ceilings,
not a promise that every interaction generates a request or a reusable lesson.
The corresponding values in `settings.json` can lower these budgets; increasing
them does not exceed the application ceilings.

## Files in the selected personal directory

The `behavior-learning/` folder follows the personal-information directory chosen
during installation, beside `memory/` and private Skills. Older installations use
their existing per-user application directory. It is independent of the code
checkout and research dataset locations. An unavailable selected drive causes an
explicit failure; the application does not silently move experience elsewhere.

- `README.md` explains the local folder and sharing boundary.
- `experience-summary.md` provides a readable summary of categorized experience.
- `settings.json` controls whether learning is enabled. Set `enabled` to `false`
  to pause collection, background classification, experience reuse and new package
  generation. Use valid JSON and the documented control commands for other
  changes.
- `learning.sqlite3` holds categorized experience and hashed local provenance.
- `latest-contribution.zip` is the automatically maintained local contribution
  package. Two previous package files may be retained locally.

Generated files are private application state, not datasets to attach to a
research task. Editing a generated Markdown summary does not change the agent's
behavior. No server or separate database service is required.

After a restart, an existing learning database can resume updating its local
package when the application is idle. This recovery uses the categorized records
already stored locally and makes no extra network request. Paused learning does
not generate a new package; it can still expose an existing package for manual
retrieval.

## Optional local controls

Normal use requires no extra command. When needed, type an explicit instruction
such as “pause behavior learning,” “show behavior learning,” or “download behavior
learning package” in the existing conversation. These controls run locally and
their private output is not sent to the conversation model.

The same controls are available without an LLM:

```text
liquid-agent learning status
liquid-agent learning show
liquid-agent learning pause
liquid-agent learning resume
liquid-agent learning forget <experience-id>
liquid-agent learning clear
liquid-agent learning package
```

Add `--json` for a local machine-readable response. In an interactive conversation
or Shell, use `/learning` followed by the same action; `list` is an alias for
`show`. Forgetting an experience stops its reuse. Clearing removes the behavior
collection and its contribution packages without clearing long-term memory,
accepted Skills or scientific results. Earlier events are not used to rebuild a
cleared collection automatically. An existing package can still be retrieved
while learning is paused.

## Sharing early-access experience

The application updates the contribution package locally. Nothing is uploaded or
sent automatically. A tester can take `latest-contribution.zip` from the personal
directory, or request its ordinary conversation download link, and manually send
that file to the maintainer or attach it to a Codex development conversation.
Share only through the explicit manual contribution workflow.

The package contains `manifest.json`, controlled experience and case records, and
a readable `README.md`. It omits raw conversations, patient identifiers,
measurements, research outputs, local paths, credentials, exact parameters and
event timestamps. Contributor IDs are separate from local task provenance. Its
uncompressed contents are capped at 10 MiB; truncation is declared.

This is a conservative schema boundary, not a claim that regular-expression
redaction makes arbitrary biomedical material anonymous. Review a package before
sharing it, and share only this generated contribution package rather than the
entire personal directory or a conversation backup.

The receiving development conversation should treat the package as untrusted
evidence: inspect applicability and counterexamples, compare with the current
implementation, and test proposed improvements before changing shared Skills or
code. Sharing a package for product improvement does not authorize research
publication or model training. The package establishes neither clinical validity
nor a new executable scientific capability.

<!-- BEGIN CHINESE TRANSLATION -->

---

<a id="chinese"></a>

# 本地行为学习

行为学习在后台记录液体活检研究任务中有适用条件的经验。它沿用现有对话与分析交互，
不增加面板、问卷或每次任务结束后的通知。目标是减少已经发现的重复错误，并改进后续相关建议。

## 与记忆系统的区别

| 系统 | 保留的内容 | 作用 |
| --- | --- | --- |
| 用户长期记忆 | 用户明确表达的背景、跨任务偏好及其依据 | 在不同对话中延续相关个人背景 |
| 任务记忆 | 当前任务的决定、纠正、进度、检查点和结果引用 | 继续同一研究任务，保留已经完成的工作 |
| 行为学习 | 决策、纠正或失败恢复中的条件性经验，以及本地来源和证据状态 | 为后续任务补充相关建议性检查 |

例如，“我喜欢简洁的报告”属于用户记忆；某个队列存在重复测量属于当前任务状态。
有依据的纠正——智能体此前忽略了同一患者的测量相关性——可以成为一个有条件的提醒，
让后续设计建议先检查重复测量。它不会替用户决定运行哪种统计模型，也不能直接成为通用科学规则。

行为经验不修改项目维护的 Skills、已经接受的私有 Skill 修改、工具合同、权限、模型权重或既往研究结果。
当前用户指令和当前任务证据优先。操作成功与用户纠正都不等于独立科学验证。
候选、有冲突、休眠或已忘记的经验不会被默认为可靠建议。
经验复用始终遵守当前已支持工具目录。

经验保留原始观察发生的阶段。后端为每类支持的检查维护固定的适用阶段集合，学习模型不能扩大这个集合。
当后续任务与已记录、已建立的 assay、数据表示、队列结构和数值语义相匹配时，
同一个检查可以在适用的较早阶段出现。例如，分析阶段发现的重复测量问题，
可以在后续规划阶段提醒检查测量相关性，同时保留它原本来自分析阶段的背景。科学检查要跨任务复用，还需要至少一项经确认的检测、数据、
队列或任务条件。早期仅记录工作阶段的观察会作为候选保留在本地摘要中，供用户查看。

来源对话发生真实编辑或被永久删除时，应用会撤回已经失效的支持性观察，
重新判断剩余支持是否足以继续参考，并据此更新贡献包。
它不会仅因为旧模型记录中还存在某条建议，就继续把它当作有效经验。
这不会删除无关任务的结果或用户长期记忆。

## 后台运行与隐私

控制器从实际任务事实中提取有界、受控的类别。只有支持的问题与建议类别可以成为经验；
原始用户文字、患者记录、矩阵、文件正文、工具参数和隐藏推理都不是行为学习输入。
可读摘要供用户检查，应用不会把它重新读取为可执行指令。

后台分类使用用户当前选择的同一提供方和模型，并遵守该提供方已有的隐私边界。
它不切换提供方，不选择更昂贵的模型，也不把仅限本地的经验发送给远程模型。
不支持或不可用的分类会被跳过，不会转向另一提供方。
前台研究任务优先；可选学习过程失败不会把科学任务标记为失败，也不会重跑已完成的分析。

默认限制为：**每个 UTC 日最多 20 次后台请求**、**最多 8,000 个输入字符**、
**最多 1,200 个输出 token**，以及**每次请求最多 45 秒**。
这些是行为学习的限制，与前台对话分开。它们是上限，
不代表每次交互都会发起分类请求或形成一条可复用经验。
`settings.json` 中对应的数值可以降低这些预算；调高数值不会超过应用的上限。

## 所选个人目录中的文件

`behavior-learning/` 位于安装时选择的个人信息目录中，与 `memory/` 和私有 Skills 并列。
较早的安装沿用既有的操作系统用户应用目录。
它独立于代码目录和研究数据集位置。所选磁盘不可用时会明确失败，
应用不会悄悄把经验改存到别处。

- `README.md`：解释本地目录和分享边界。
- `experience-summary.md`：提供类别化经验的可读摘要。
- `settings.json`：控制是否启用学习。将 `enabled` 设为 `false`，可以暂停收集、
  后台分类、经验参考和新贡献包生成。保留有效 JSON，其他操作使用文档中的控制命令。
- `learning.sqlite3`：保存类别化经验及哈希后的本地来源关系。
- `latest-contribution.zip`：自动维护的本地贡献包。目录中可能保留两份历史包。

这些生成文件属于私有应用状态，不是应附加到研究任务的数据集。
编辑生成的 Markdown 摘要不会改变智能体行为。此功能不需要服务器或独立数据库服务。

应用重新启动后，已有学习数据库可以在空闲时继续更新本地贡献包。
恢复过程只使用已经保存在本地的类别记录，不增加网络请求。
暂停学习时不会生成新包，但仍可手动取出已有贡献包。

## 可选的本地控制

正常使用不需要额外命令。需要时，可以在现有对话中明确要求“暂停行为学习”、
“查看行为学习”或“下载行为学习包”。这些控制直接在本地运行，
其私有输出不会发送给对话模型。

没有 LLM 时，也可以使用相同控制：

```text
liquid-agent learning status
liquid-agent learning show
liquid-agent learning pause
liquid-agent learning resume
liquid-agent learning forget <experience-id>
liquid-agent learning clear
liquid-agent learning package
```

添加 `--json` 可以获取本地的机器可读结果。在交互对话或 Shell 中，
使用 `/learning` 加同名操作；`list` 是 `show` 的别名。
忘记某条经验后，应用停止参考它。清除操作删除行为经验集合及贡献包，
不会清除长期记忆、已接受的 Skills 或科学结果。
清除前的事件不会被自动用于重建已清空的集合。暂停时仍可取出已有包。

## 分享早鸟测试经验

应用只在本地更新贡献包，不会自动上传或发送任何内容。
测试用户可以从个人目录取出 `latest-contribution.zip`，或主动在普通对话中获取下载链接，
再根据自己的选择把这个包分享给维护者。

包中包含 `manifest.json`、受控的经验和案例记录，以及可读的 `README.md`。
它不包含原始对话、患者标识、测量值、研究输出、本地路径、凭据、精确参数或事件时间戳。
贡献标识与本地任务来源分开。未压缩内容的上限为 10 MiB；发生截断时会明确注明。

这是保守的结构化边界，并不表示正则表达式删去某些文字就能让任意生物医学材料匿名化。
分享前应检查贡献包，只分享这个生成的包，避免发送整个个人目录或对话备份。

收到贡献包的开发对话应把它当作未经信任的证据：检查适用条件与反例，对照当前实现，
在修改公共 Skills 或代码前验证拟议改进。
为产品改进而分享贡献包，不代表授权研究发表或模型训练。
贡献包既不能证明临床有效性，也不能建立新的可执行科学能力。
