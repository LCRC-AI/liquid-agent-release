<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Web UI

The project has a public static homepage and bilingual Docs, plus an installed
**local single-user** agent workspace. The workspace uses the same agent logic as
the terminal shell. Scientific computation runs locally; configured model requests and explicitly requested external retrieval can use the network.

`liquid-agent`, `liquid-agent web` and `liquid-agent client` all open the local agent workspace
directly at `/#/agent`.

- **Public website:** browse the separately published homepage and Docs before
  installation. **Try it** opens the Docs installation page, where early-access
  visitors can select **Join the Waitlist**. It does not probe or start a local
  workspace.
- **Local application:** launch the installed workspace with `liquid-agent web`.
  Use `liquid-agent wiki` (also `liquid-agt wiki` or `liq wiki`) to open the separately deployed public homepage and Docs. In the interactive CLI, type `wiki` or `/wiki`; `portal` remains a compatible alias.

## Public Portal and Documentation

The [public portal](https://lcrc-ai.github.io/liquid-agent-wiki/) has **Home**,
**Explore**, and **Our story** pages, with a **Docs** link for installation,
features, and usage guidance. The shared footer also links to documentation and
the usage agreement. **Try it** leads to the Docs early-access waitlist page;
start an installed workspace separately with `liquid-agent` or `liquid-agent web`.

The portal is English-only. For practical examples, use the
[illustrated workspace walkthrough](workspace-walkthrough.md) and
[scenario prompts](natural-language-examples.md) in Docs. These explain how to
attach data, review a plan, run a supported step, and inspect local results.

## Interface Language

Select **English** or **Chinese** using the globe selector in the workspace
header, next to **Colour theme**. Expand the left workspace panel first if it is
collapsed. Docs has its own language selector. A fresh workbench or language-neutral
Docs entry starts in English, even with a Chinese browser or operating system.
Chinese is an explicit option; your choice is remembered across reloads.
The public portal stays English-only and does not overwrite an explicitly chosen
workbench or documentation language. A hosted website and the localhost app have
separate browser preferences.

Switching the **workbench** interface language does not reload its page, create a
new conversation, clear a draft, change the GPT model, or interrupt a running task.
Docs language controls navigate between the English and Chinese documentation
pages. If browser storage is blocked, workbench switching still works for the
current page. CLI output stays English.

This setting translates interface copy, navigation, dialogs, built-in skill names,
status labels and controls, not scientific content. It does not set the Agent's
response language or add a language instruction to model requests. The model
chooses its language from the conversation and your instructions. User messages, GPT responses,
report text, tables, figure labels, runtime skill documents, file paths and commands
remain unchanged. You may ask GPT to answer in Chinese independently of this
setting; no automatic translation call or extra data upload is performed.


## Colour Themes

Use **Colour theme** alongside **LIQUID-Agent** in the workspace header.
The available palettes are **Soft sage** (default), **Soft rose**, **Light blue**,
and **Warm stone**. Expand the left workspace panel to reach the selector when
the panel is collapsed. This control changes the workbench theme.

Only interface colours change: backgrounds, borders, text accents, and controls.
Panel layout, conversation state, analysis settings, and the colours encoded in
scientific figures do not change. Selecting a theme makes no LLM request and
does not restart the service or run an analysis.

The preference is stored in this browser for the current site address, survives
reloads, and synchronises between open tabs on that same address. Different
browsers, ports, and devices have separate preferences. Clearing site storage
restores Soft sage; if storage is disabled, a selection still works for the current
page but cannot be remembered after a reload. Local font assets are bundled with
the interface rather than downloaded from an external font service.

## Sidebar and Trash

The workspace heading is **LIQUID-Agent**. Compact language and colour selectors sit alongside it at the default desktop width and wrap when the sidebar is too narrow. Trash is a compact disclosure card: open it to restore a conversation or request permanent deletion. There is no separate idle/status footer.

Skills use compact, single-line rows. The small group arrow expands the hierarchy;
the name opens the full guidance. Long names pan on hover or keyboard focus only
when they overflow; widening the sidebar removes the need to pan. The full name
also remains in the tooltip. Reduced-motion preferences disable this animation.

Selecting a skill opens a separate reading column between the workspace and the
conversation, with a sliding transition. On desktop, the conversation and results
narrow proportionally without changing their saved widths. Close with the upper
right cross or Escape. Small buttons below the document open its references
or ask GPT to discuss the selected skill. The guidance page shows no reload/overview
button; **Back to skill guidance** appears only when a reference document is open.
The current reference never links to itself; only other references remain available.
Reading a skill or its references is local and does not run an analysis or call GPT. Discussion
is a normal model-backed conversation turn, not permission to execute the skill.
On phones, the reader is a sliding sheet instead of four unreadably narrow columns.

**Save a reusable note** stores a user-authored method rule or personal preference
for later tasks, separately from the maintained project skills. **Learn from a
file, folder, or URL** extracts reusable guidance from reference documents; it does
not install an analysis engine or analyse a dataset. Use non-sensitive reference
material rather than patient measurements. These optional controls are not needed
to use the built-in skills.

Desktop Sources, Skills and Plan expand upwards, so a closed panel shows an up
arrow and an open panel shows a down arrow. Results expand downwards and use the
opposite arrows. On mobile, Sources and Skills follow downward document flow and
their arrows adapt accordingly.

Conversation indices are stored at `<data-root>/.liquid-agent/conversation-index/`:

```text
active/<chat-hash>.json
trash/<chat-hash>.json
deleted/<chat-hash>.json
```

Moving to Trash transfers the full index, including its saved UI snapshot, from
`active` to `trash`. After active writers stop, the entire conversation-owned output
tree (including intermediate files, reports, figures and uploads) moves to
`<data-root>/.liquid-agent/trash/conversations/<chat-hash>/`. With a custom output
root, Trash sits alongside that root under `trash/conversations/` on the same disk.
Original dataset files and other conversations stay in place. Restore moves the
owned tree back to its original paths and restores the index. Permanent deletion removes the full index,
owned results/uploads and runtime history; `deleted` retains only a hash-named
guard with no messages, titles, paths or results to reject delayed requests.

Private Codex history and LangGraph checkpoints also live under
`<data-root>/.liquid-agent/`. Restart the local service after upgrading; do not run
old and new service versions concurrently during migration. Existing configuration-
directory indices and runtime state migrate without relocating raw inputs or
existing output directories. Skills and API-key configuration do not move to the
data disk. `LIQUID_BIOPSY_TASK_STATE_ROOT` can explicitly override the state root.
Without an explicit data-root override, a small configuration pointer remembers
the chosen disk; if that disk disappears, reconnect it instead of silently creating
a second local task store. Offline storage returns a readable, retryable error.
On reopening or refocusing the page, cached task IDs are reconciled with disk
Trash/deletion records so removed tasks cannot return from an old browser cache.
If a dataset cannot be restored, cached results and plans are not shown as active.

## Agent Console

Run `liquid-agent web` to open the agent console directly. The console is
designed around three lightweight regions:

- a left workspace panel for chats, attached Sources, the compact Metadata card,
  and local Skills/preferences
- a central conversation panel for natural-language interaction, live workflow
  status, and final run summaries
- a right workspace panel for Results and Plan history, including readable
  reports, embedded figures, key markdown tables, generated artifacts, and
  archived plan versions

The side panels are resizable. Conversations and lightweight UI state are saved in
browser local storage, so reopening the app restores the local chat/workspace view
when possible.

After **Run next step** completes, the client refreshes result artifacts and
regenerates the next plan automatically. The preview area is markdown-first: the
selected run report is the main user-facing artifact, with key result tables and
static PNG figures rendered inside the report when available. Backend JSON/TXT
artifacts and generated HTML pages are hidden from the default user view unless
they are needed for audit, follow-up, or developer inspection. Ledger artifacts
such as plan records, result evaluations, and `analysis_concept_book.json`
remain available to the backend and CLI follow-up path, but they do not create
extra UI modes.

Plan and result follow-up answers summarize plan state, task execution,
verification, QC, findings, follow-ups, and backend recommendation audits in
plain language instead of exposing raw JSON. When the LLM is disabled or
temporarily unavailable, local fallback guidance chooses the next suggested
action from artifact type and scan state.

## Install

Recommended local install:

```bash
./install_liquid_agent.command --user-data-dir "$HOME/Liquid Agent Data"
```

Equivalent terminal form:

```bash
./scripts/install_liquid_agent_cli.sh --user-data-dir "$HOME/Liquid Agent Data"
```

Then run:

```bash
liquid-agent web
liquid-agent client
```

The [Docs installation guide](installation.md) covers these source-installation
and workspace-launch choices:

| Path | Use it when | Command |
| --- | --- | --- |
| Source installer on macOS | open the repository script from Finder and enter the user data directory when prompted | `./install_liquid_agent.command` |
| Terminal install | a workstation or remote shell needs explicit setup logs | `./scripts/install_liquid_agent_cli.sh --user-data-dir "$HOME/Liquid Agent Data"` |
| Web workspace | an installed user wants to chat, attach data, and analyse | `liquid-agent web` |
| Direct work | a returning user wants the agent workspace immediately | `liquid-agent client` |

The launcher calls the same Python analysis kernel behind the scenes. The
installer captures the active user environment, so users do not need to activate
that environment before running `liquid-agent web` or `liquid-agent client`. Use `LIQUID_AGENT_ENV=<env>`
only if you intentionally want another conda environment.

## One-Click Launcher

On macOS, the repository also includes:

```bash
start_liquid_web.command
```

Double-clicking that file starts the local server through the same npm launcher
and opens the browser. The server is configured for local use and shuts down
after the browser page is closed.

Stopping a task is different from closing the page: a stop request terminates
the active scientific child process group and leaves the local service available
for the next message or an explicit resume. Closing the final local client page
shuts down the service and its active jobs so no analysis process is left behind.

## Browser Commands

```bash
liquid-web
liquid-client
```

`liquid-web` aliases `liquid-agent web`; `liquid-portal` aliases `liquid-agent portal`.
`liquid-client` is an npm alias for `liquid-agent client`. By default the local app listens on
`http://127.0.0.1:8765` with API routes under `/api/...`. Both browser commands
open the browser automatically unless `--no-open` is passed or
`LIQUID_AGENT_NO_OPEN=1` is set.

Use a different port when needed:

```bash
liquid-agent web --port 8771
liquid-agent client --port 8771
```

## How To Work In The Agent Console

After installation, run `liquid-agent web` or `liquid-agent client`. The browser
opens the workspace directly. Start from **New chat**; the app asks whether to
bind a dataset immediately:

- choose a folder with the native folder picker when the data path is known
- paste a path manually when the folder picker is not available
- choose **Set up later** for pure chat or orientation questions

If a later chat message clearly identifies a dataset path, the UI creates or
updates the corresponding dataset workspace and associates the conversation with
that workspace.

The left **Sources** card shows the data folders explicitly attached by the
user. Selecting a parent folder is displayed as one user source; the kernel may
still inspect internal subfolders or sub-cohorts for analysis planning without
turning the sidebar into a confusing list of internal partitions. Explicit
multi-source analysis is still supported by adding multiple folders. Removing a
source detaches it from the session and never deletes source data.

Adding a source performs a lightweight scan and writes a short chat summary:
what was attached, how many files were scanned, whether metadata labels were
selected, and whether a plan has already been started. The user can then ask for
a plan, type `/plan`, or continue naturally. A run cannot be started until a
real plan exists.

After a source is attached and scanned, the conversation header exposes
**Method advice**. This writes a method-advice report for the current source set,
refreshes the result artifacts, and adds a short chat summary with the top
matched methods and the report path.

The compact **Metadata** card appears below Sources when metadata or label state
is known. It shows the selected label, coverage, planning mode, backend,
confidence, and Change/Ignore controls. The card intentionally does not show a
full spreadsheet; detailed label selection belongs in the Change dialog or the
CLI `/metadata` command.

Existing conversations can be selected, deleted, or rebound to a dataset. The
bind action is intentionally small and appears with the other hover actions on a
conversation row.

## LLM Selection

The composer lists the same models as the CLI, including GPT-6.2 and Gemini 4. OpenAI defaults to GPT-6.1 Terra (`auto`). If you select Gemini without specifying a model, its default is Gemini 3.8 Flash. GPT-5.6 is no longer listed; historical pins require manual
reselection before another request and are not silently replaced. The current
model cannot be changed while an operation is busy.
Manage keys opens a provider-selectable dialog for adding, replacing, or deleting the
key. A failed save keeps the dialog open and shows the error.

Credentials are kept in an owner-only local file, never in browser storage.
Deletion disables subsequent requests, including from existing clients, without
falling back to an environment key. An already submitted OpenAI request cannot
be retroactively unsent. Gemini has a separate key and a free-tier/privacy notice before activation; use public or non-sensitive synthetic data only. See [OpenAI configuration](../guides/openai-configuration.md).

## Conversation Behavior

- `Enter` submits a prompt.
- During Chinese/Japanese/Korean IME composition, `Enter` first confirms the
  composed text instead of submitting the prompt.
- `Shift+Enter` or `Ctrl+Enter` inserts a newline.
- While the assistant is responding, the send button becomes a stop button and
  new submissions are blocked.
- User messages can be edited. **Save and resend** truncates later messages and
  asks the assistant again from that edited point; it is not a local-only save.
  The editor receives keyboard focus and uses readable theme colours. **Cancel**
  or `Escape` discards the draft without changing the original message; blank
  edits cannot be submitted.
- The UI shows transformed progress summaries and loading indicators. It does
  not expose private model chain-of-thought.
- When a plan or long run is active, the status card stays near the bottom of
  the conversation area. Recent working notes are shown as a bounded, transient
  live feed instead of accumulating as permanent chat bubbles.
- The stop control requests cancellation through the backend job endpoint. The
  current safe checkpoint can finish before the run exits, and the completed
  report records whether the run stopped, completed, or blocked.

## Results Panel

The right panel stays compact until needed. After scanning or running a task it
can show:

- result history grouped by run or report
- the selected markdown report with embedded key tables and static figures
- plan history from `assistant/ledger/plan_*.json`
- the current runnable plan and archived previous plans
- generated artifacts when the report links to them or the user needs audit
- image previews for generated figures
- result history, hide/restore, and safe deletion for generated output files
- method-advice reports when the user asks which tools, research methods, or assay-specific routes fit the dataset

Deleting a generated report from Results also removes the associated generated
files recorded in the report metadata when those files are inside recognized
Liquid Agent output folders. It does not delete original source data.

The panel can be dragged wider when inspecting tables or plots.

Figures in reports and individual image results have an embedded image viewer.
Use **Zoom in** / **Zoom out**, or click the percentage to reset the zoom.
The top-right **Fit to width / Fit to height** button switches between a detailed
width-filling view and a height-filling overview with a smooth transition.
Scroll or drag enlarged figures to inspect them. With the image area focused,
`+` / `-` zoom, `0` resets, and `F` switches the fit. Reduced-motion preferences
are respected. **Choose folder** opens a folder browser at the configured data root.
Double-click a folder (or use its arrow) to browse inside; select a folder and
click **Open** to attach it. **System folder picker…** remains available for
locations outside the data root. Cancelling leaves the conversation unchanged.

<a id="ddpcr-human-review"></a>

### Review droplet suggestions before quantification

After an explicitly authorized ddPCR clustering task completes, select its amplitude plot or report in **Results** and choose **Review droplets**. The dialog is bound to that conversation's actual classification. If several classifications exist, first select the plot or report belonging to the intended result. It shows the original amplitude plot, status counts and paginated droplets; filters and page changes retain the current review draft.

1. Inspect the sample well and its recorded partition volume and dilution. If either value is unknown for any sample well, quantification remains unavailable. Supply the actual values in a fresh clustering contract and run that configured task; the old classification is preserved. The interface does not guess a volume or edit the old metadata.
2. The default policy excludes unedited droplets from accepted counts. **Accept calibrated core suggestions** is available only when actual control calibration supports those labels, and selecting it is still a human decision. Rain, ambiguity, rejected and unresolved events are not silently accepted by that policy. Without calibration, use explicit manual event decisions supported by your own evidence.
3. Open a droplet, choose its **Manual decision**, and accept or exclude it. When accepting, select its actual positive targets; no selected targets means a deliberately accepted negative droplet. Record a reason for each override. The original amplitudes and algorithm labels remain unchanged.
4. Enter the **Reviewer** and **Label evidence**, then actively confirm that you reviewed the decisions. **Save review and quantify** records those operator declarations and runs the existing digital-PCR partition calculation on accepted partitions only. It does not authenticate the reviewer's identity or infer expert agreement.
5. Results opens the newly registered review report. Inspect the accepted-count table, per-event lineage, quantitative table and warnings. Reopening the same classification loads the previous decisions for a new consecutive review revision; confirmation is required again. Earlier review records and reports remain unchanged. A changed classification, mismatched prior revision, active job or foreign conversation cannot be reviewed as that result.

Only accepted partitions enter the quantitative denominator. Exclusions can change occupancy estimates. Poisson/binomial intervals do not include all volume, gating, rain or false-positive uncertainty. Zero positives has a nonzero upper interval and does not establish MRD negativity; saturated wells do not receive a finite concentration estimate. No clinical threshold or MRD conclusion is assigned. This interaction stays local and makes no model call; it does not promote the independent clustering method beyond its stated validation scope.



## Data root

Paths are resolved the same way as the CLI: set `LIQUID_BIOPSY_DATA_ROOT` (or use
the optional `data_root` field when creating a session via the API) for stable
defaults. Absolute user-selected folders can also be attached directly; relative
dataset names are resolved under the configured data root.

For example, a user may point the data root at any mounted folder:

```text
/path/to/your/liquid-agent-data
```

On ordinary user machines without that disk, Liquid Agent falls back to a local
application-data folder unless `LIQUID_BIOPSY_DATA_ROOT` is set.

The UI also supports working without the data disk for pure chat, orientation,
LLM setup, and documentation-style questions.

## Local state and stopping

The browser and terminal share the same scientific execution service. Use **Stop** to request cancellation; an in-progress safe checkpoint can finish before work stops. Completed results remain available. Removing a source detaches it without deleting its original files.

Browser preferences belong to the current browser profile. Task-owned conversations and results remain in their configured local storage; clearing browser preferences is not a research-data deletion command.


## Task activity and reviewed skills

A spinning circle beside a task means it is running. If it finishes while you are in another conversation, a blue dot remains until you open that conversation. The dot means that the task needs your attention, not necessarily that it succeeded: read the final response for failure or cancellation. Sources attached to a running task have an accent border; this does not imply that every attached dataset is being computed at that instant.

**Skill changes** stays at the turn that produced the draft, including after acceptance or rejection. Later messages scroll it into history. Pending changes also have small green check/red cross actions at the **right end** of the corresponding Skills row. Click the skill name to review the diff. These indicators apply to the selected conversation; open the relevant task to review its drafts.

See the [illustrated workspace walkthrough](workspace-walkthrough.md) for current full-interface screenshots, key management, multi-image questions, and the workflow from Plan to Results.


## Follow a real operation, not just a feature list

The [GSE174302 walkthrough](workspace-walkthrough.md) follows one study through folder selection, metadata checking, skill reading, plan approval, six scientific jobs, Results actions, mapped PCA questions, a two-figure follow-up, skill accept/reject and corrected reporting. A separate image-only chat demonstrates uploading two real PNGs; it also supplies the Trash/restore example. Every new screenshot comes from that actual API-backed browser session.

For individual steps, use [image and selection screenshots](../guides/images-and-result-actions.md#live-example-two-figure-follow-up) and [skill-review screenshots](../guides/professional-skills.md#live-review-example). Additional assay prompts in the [scenario collection](natural-language-examples.md) are labelled as templates where they were not executed here.

## Compact sidebar states

The expanded left sidebar shows the LIQUID-Agent logo button. Collapsing it replaces the logo with an expand-panel icon; beneath it a single **+** starts a new task. Task selection controls are hidden in this narrow state. Clicking **Trash** expands the sidebar to show the full recycle-bin list. Expand the sidebar to select and link tasks. The sidebar widths remain your saved widths across refreshes.

## Configured methods and retained evidence

The workbench exposes 44 maintained skills and a catalog of 62 method registrations; these are not counts of clinically validated or universally executable engines. The [method guide](../guides/upgraded-methods.md) describes thirteen upgrade workstreams and fourteen conditional research routes. Inspection/configuration does not run them. Inputs, optional engines, reviewed original resources and ownership determine actual readiness.

A current completed task can be `complete` while its next-run readiness is false. Read registered results or authorize a genuine rerun separately. Results **Ask** can inspect fixed aggregate measurement/availability diagnostics and supporting artifact IDs; it cannot read raw patient records, sequences or arbitrary report prose. A report in another output folder can still reference its registered supporting artifacts. Legacy reports without the saved relation remain unverified.

When explicitly selected, a supported current-message tabular upload can receive a bounded one-file structural review; that does not attach its parent folder or grant analysis readiness. Longitudinal numeric summaries retain declared unavailable visits and assay changes. Figures require the appropriate explicit request/task. See [privacy limits](../guides/local-data-privacy.md).

<!-- BEGIN CHINESE TRANSLATION -->

---

<a id="chinese"></a>

# Web 用户界面（中文）

项目包含公开的静态首页和双语 Docs，以及安装后的**本地单用户**智能体工作台。工作台与终端 Shell 使用同一套智能体逻辑，科学计算在本地运行，配置的模型请求和用户明确要求的外部资料检索可以使用网络。

`liquid-agent web` 和 `liquid-agent client` 都直接在 `/#/agent` 打开本地智能体工作台。

- **公开网站：**安装前可以浏览单独发布的主页和 Docs。**Try it** 打开文档安装页，早鸟访客可点击 **Join the Waitlist** 申请；它不探测或启动本地工作台。
- **本地应用：**使用 `liquid-agent web` 启动已安装的工作台。使用 `liquid-agent wiki`（也可用 `liquid-agt wiki` 或 `liq wiki`）打开单独部署的公开主页和 Docs。在 CLI 中输入 `wiki` 或 `/wiki` 也可打开主页；`portal` 保留为兼容入口。

## 公开门户与文档

[公开门户](https://lcrc-ai.github.io/liquid-agent-wiki/)包含 **Home**、**Explore**
和 **Our story** 页面，通过 **Docs** 进入安装、功能和使用指南。
共享页脚也提供文档及使用协议入口。**Try it** 跳转到文档中的早鸟申请页面；
已安装的工作台需另行通过 `liquid-agent` 或 `liquid-agent web` 启动。

门户只使用英语。具体操作示例位于 Docs 的[工作区图文教程](workspace-walkthrough.md)
和[场景提问示例](natural-language-examples.md)，说明如何添加数据、审阅计划、
运行受支持的步骤及检查本地结果。

## 界面语言

通过工作区标题栏中、主题颜色旁的地球图标选择 **English** 或**简体中文**。
如果左侧工作区已收起，请先展开。Docs 有独立的语言选择器。即使浏览器或
操作系统为中文，首次打开工作台或不指定语言的文档入口仍使用英语；
中文需主动选择，刷新后继续保留。公开门户始终使用英语，访问门户不会覆盖
您明确选择的工作台或文档语言。公开网站与本地应用属于不同来源，浏览器偏好分别保存。

切换**工作台**界面语言不会刷新其页面、创建新对话、清空草稿、更换 GPT 模型或中断任务。
Docs 语言控件导航到对应英文或中文文档页面。浏览器禁用存储时，工作台当前页面
仍可切换。CLI 输出保持英语。

此设置翻译界面文案、导航、弹窗、内置技能名称、状态和控件，不翻译科学内容。
界面语言不会决定 Agent 的回答语言，也不会向模型请求附加语言指令；模型根据
对话上下文和用户指令自行选择回答语言。
用户消息、GPT 回复、报告正文、表格、图形标签、运行时技能文档、文件路径和命令
保持原样。您可独立要求 GPT 用中文回答；界面切换不会自动调用翻译服务，也不会
额外上传数据。


## 颜色主题

在工作区标题区域 **LIQUID-Agent** 旁边使用 **Colour theme**。可选配色包括 **Soft sage**（默认，柔和鼠尾草绿）、**Soft rose**（淡玫瑰红）、**Light blue**（浅蓝）和 **Warm stone**（暖石色）。如果左侧工作区面板已折叠，需要先展开面板才能使用该选择器。此控件调整工作台主题。

主题只改变界面颜色，包括背景、边框、文本强调色和控件。面板布局、对话状态、分析设置以及科学图形中编码的颜色均不会改变。选择主题不会发起 LLM 请求，不会重启服务，也不会执行分析。

偏好设置按当前网站地址保存在本浏览器中，刷新后仍然有效，并在同一地址的已打开标签页之间同步。不同浏览器、端口和设备各自保存偏好。清除站点存储会恢复 Soft sage；如果禁用了存储，主题选择仍会在当前页面生效，但刷新后无法保留。字体资源随界面本地打包，不会从外部字体服务下载。

## 侧栏与回收站

工作区标志与标题顶部对齐，语言和颜色控件等宽。回收站是紧凑的折叠卡片，展开后
可以恢复对话或请求彻底删除。它与对话列表共用滚动区域；现已移除单独的 idle／底部状态栏。

技能使用紧凑的单行列表。小箭头展开分组，名称按钮打开完整指导。只有名称超宽时，
悬停或键盘聚焦才会滚动文字；拉宽侧栏后若能完整容纳，则不再滚动。完整名称也保留
在提示中。系统的减少动态效果偏好会禁用滚动动画。

点击技能会在工作区和对话之间滑出独立阅读栏。桌面端的对话和结果栏按比例变窄，
不覆盖用户保存的宽度；点击右上角叉号或按 Escape 可收回。正文底部的小按钮用于
阅读参考资料或请 GPT 讨论当前技能。正文页不显示刷新/概览按钮；只有打开参考资料
后才出现“返回技能正文”。参考资料页面不显示当前文件自身的阅读按钮，只保留其他
参考资料入口。阅读正文和参考资料只访问本地，不执行分析或调用 GPT；
“讨论此技能”是正常的模型对话，不代表授权执行技能。
手机端采用滑入阅读面板，避免四列挤在窄屏上。

**保存可复用笔记**用于保存自己编写的方法规则或个人偏好，供后续任务参考，并与
项目维护的技能分开。**从文件、文件夹或网址学习**用于从参考文档提炼可复用指导，
不会安装分析引擎，也不是数据集分析入口。应使用非敏感参考资料，而非患者测量数据。
这两个入口都是可选功能，不使用它们也能正常使用内置技能。

桌面端 Sources、Skills 和 Plan 向上展开，因此收起时箭头向上，展开后箭头向下。
Results 向下展开，箭头相反。手机端 Sources 和 Skills 随页面内容向下展开，箭头
会适配这个方向。

对话索引保存在 `<data-root>/.liquid-agent/conversation-index/`：

```text
active/<chat-hash>.json
trash/<chat-hash>.json
deleted/<chat-hash>.json
```

移入回收站时，将含有已保存 UI 快照的完整索引从 `active` 转移到 `trash`。
等待写入任务停止后，该对话自有的结果、图表、报告、上传附件及中间处理文件整棵目录
搬到 `<data-root>/.liquid-agent/trash/conversations/<chat-hash>/`；自定义输出根目录
使用同盘相邻的 `trash/conversations/`。原始数据集和其他对话保持不动。恢复时将
文件搬回原路径并恢复索引。彻底删除会移除完整索引、该对话自有的
结果/上传附件及运行历史；`deleted` 仅保留以哈希命名的防复活标记，不含消息、标题、
路径或结果，用于拒绝延迟请求。

私有 Codex 历史和 LangGraph 检查点也保存在 `<data-root>/.liquid-agent/`。
升级后需重启本地服务，迁移期间不要同时运行新旧版本。旧配置目录中的索引和运行状态
会迁移，但不搬动原始输入或已有输出目录。Skills 和 API key 配置不会迁入数据盘。
`LIQUID_BIOPSY_TASK_STATE_ROOT` 可显式指定状态根目录。未显式指定数据根目录时，
本机配置中只保存一个位置指针，用来记住选定数据盘；数据盘断开时需要重新连接，
不会悄悄切换到另一套本机任务存储。

## 智能体控制台

运行 `liquid-agent web` 直接打开智能体控制台。控制台由三个轻量区域组成：

- 左侧工作区面板用于对话、已附加的 Sources、紧凑的 Metadata 卡片，以及本地 Skills/偏好设置。
- 中央对话面板用于自然语言交互、实时工作流状态和最终运行摘要。
- 右侧工作区面板用于 Results 和 Plan 历史，包括可读报告、嵌入图形、关键 Markdown 表格、生成产物和已归档的计划版本。

侧边面板可以调整大小。对话和轻量 UI 状态保存在浏览器本地存储中，因此重新打开应用时，会尽可能恢复本地对话/工作区视图。

**Run next step** 完成后，客户端会自动刷新结果产物并重新生成下一轮计划。预览区以 Markdown 为主：选中的运行报告是主要面向用户的产物；如有关键结果表格和静态 PNG 图形，则在报告内显示。后端 JSON/TXT 产物和生成的 HTML 页面默认不向用户展示，除非审计或后续分析需要。计划记录、结果评估和 `analysis_concept_book.json` 等台账产物仍可供后端和 CLI 后续分析路径使用，但不会额外增加界面模式。

计划和结果的后续回答会用自然语言概括计划状态、任务执行、验证、QC、发现、后续方向和后端建议审计，而不是展示原始 JSON。当 LLM 被禁用或暂时不可用时，本地备用指引会根据产物类型和扫描状态选择下一步建议。

## 安装

推荐的本地安装方式：

```bash
./install_liquid_agent.command --user-data-dir "$HOME/Liquid Agent Data"
```

等价的终端形式：

```bash
./scripts/install_liquid_agent_cli.sh --user-data-dir "$HOME/Liquid Agent Data"
```

然后运行：

```bash
liquid-agent web
liquid-agent client
```

[Docs 安装指南](installation.md)介绍以下源码安装和工作台启动方式：

| 路径 | 适用情况 | 命令 |
| --- | --- | --- |
| macOS 源码安装器 | 从 Finder 打开仓库脚本并按提示输入用户信息目录 | `./install_liquid_agent.command` |
| 终端安装 | 工作站或远程 Shell 需要明确的安装日志 | `./scripts/install_liquid_agent_cli.sh --user-data-dir "$HOME/Liquid Agent Data"` |
| Web 工作台 | 已安装的用户准备对话、添加数据并分析 | `liquid-agent web` |
| 直接工作 | 返回的用户希望立即进入智能体工作区 | `liquid-agent client` |

启动器在后台调用相同的 Python 分析内核。安装程序会记录用户当前启用的环境，因此运行 `liquid-agent web` 或 `liquid-agent client` 前无需再激活该环境。只有明确希望使用另一个 conda 环境时，才使用 `LIQUID_AGENT_ENV=<env>`。

## 一键启动器

在 macOS 上，仓库还提供：

```bash
start_liquid_web.command
```

双击该文件会通过同一个 npm 启动器启动本地服务并打开浏览器。服务按本地使用方式配置，并在浏览器页面关闭后退出。

停止任务和关闭页面是两种不同操作：停止请求会终止当前科学分析子进程组，但保留本地服务，以便继续发送消息或明确恢复任务。关闭最后一个本地客户端页面时，服务及其活动任务会一并退出，避免遗留分析进程。

## 浏览器命令

```bash
liquid-web
liquid-client
```

`liquid-web` 是 `liquid-agent web` 的别名；`liquid-portal` 是 `liquid-agent portal` 的别名。`liquid-client` 是 `liquid-agent client` 的 npm 别名。本地应用默认监听 `http://127.0.0.1:8765`，API 路由位于 `/api/...`。除非传入 `--no-open` 或设置 `LIQUID_AGENT_NO_OPEN=1`，两种浏览器命令都会自动打开浏览器。

需要时可以使用其他端口：

```bash
liquid-agent web --port 8771
liquid-agent client --port 8771
```

## 如何使用智能体控制台

安装后运行 `liquid-agent web` 或 `liquid-agent client`，浏览器会直接打开工作台。从 **New chat** 开始，应用会询问是否立即绑定数据集：

- 已知数据路径时，使用系统原生文件夹选择器选择目录。
- 文件夹选择器不可用时，手动粘贴路径。
- 如果只想进行纯对话或了解操作方式，选择 **Set up later**。

如果后续消息明确指出数据集路径，UI 会创建或更新相应的数据集工作区，并将对话与该工作区关联。

左侧 **Sources** 卡片显示用户明确附加的数据目录。选择父目录时，界面只显示一个用户数据源；内核仍可检查内部子目录或子队列，用于分析规划，但不会让侧边栏变成令人困惑的内部分区列表。通过添加多个目录，仍可进行明确的多源分析。移除数据源会将其从会话中解除关联，绝不会删除源数据。

添加数据源会进行轻量扫描，并在对话中写入简短摘要：附加了什么、扫描了多少文件、是否选择了元数据标签，以及是否已经启动计划。之后用户可以要求生成计划、输入 `/plan`，或继续自然交流。在真实计划存在之前，不能启动运行。

附加并扫描数据源后，对话标题区域会提供 **Method advice**。它会为当前数据源集合写出方法建议报告、刷新结果产物，并在对话中添加简短摘要，列出最匹配的方法和报告路径。

已知元数据或标签状态时，紧凑的 **Metadata** 卡片会显示在 Sources 下方。卡片展示选中标签、覆盖率、规划模式、后端、置信度，以及 Change/Ignore 控件。卡片有意不显示完整电子表格；详细标签选择应在 Change 对话框或 CLI `/metadata` 命令中完成。

现有对话可以被选择、删除或重新绑定到数据集。绑定操作刻意保持小巧，与对话行上的其他悬停操作一起显示。

## LLM 选择

输入框的模型菜单与 CLI 共用同一份目录，可选择 GPT-6.2 和 Gemini 4 等型号。OpenAI 默认使用 GPT-6.1 Terra（`auto`）。选择 Gemini 时，未指定型号则默认使用 3.8 Flash。GPT-5.6 已不再列出，历史固定配置需手动重选后才能请求，不会被静默替换。操作忙碌时不能切换当前模型。Manage keys 会打开可选择服务商的密钥对话框，用于添加、替换或删除密钥。如果保存失败，对话框会保持打开并显示错误。

**Manage local models** 在任何安装模式下都可用。它显示经过审核且按本机资源筛查的
多模态模型，每个模型独立下载，并支持暂停、续传和放弃；放弃会清除该模型的未完成
文件。管理框关闭后，模型菜单继续显示下载进度与控制。完成标记会在第一次选择该模型
后同步消失，Web 会按需启动安装所拥有的本地运行时。模型权重位于安装时指定的用户
信息目录下的 `models/` 子目录，系统自动配置，无需填写参数；既有兼容私有服务器仍可通过 CLI/API 管理。

凭据保存在仅文件所有者可访问的本地文件中，绝不存入浏览器存储。删除密钥后，包括现有客户端在内的后续请求都会被禁用，也不会退回使用环境变量中的密钥。已经提交的 OpenAI 请求无法被追溯撤回。Gemini 使用独立密钥，启用前会显示免费层及隐私提示；仅使用公开或不敏感的合成数据。参见 [OpenAI 配置](../guides/openai-configuration.md)。

## 对话行为

- `Enter` 提交提示词。
- 使用中文、日文或韩文输入法组合输入时，`Enter` 会先确认正在组合的文本，而不是提交提示词。
- `Shift+Enter` 或 `Ctrl+Enter` 插入换行。
- 智能体响应期间，发送按钮变成停止按钮，并阻止新的提交。
- 用户消息可以编辑。**保存并重新发送**会截去后续消息，并从编辑位置重新请求智能体回答，并非仅在本地保存。编辑框自动获得键盘焦点，使用清晰可读的主题配色；**取消**或 `Escape` 会放弃草稿、保留原消息，空白内容不能提交。
- UI 显示经过整理的进度摘要和加载提示，不展示模型私有思维链。
- 计划或长任务正在运行时，状态卡片保持在对话区域靠近底部的位置。最近工作记录以有长度限制的临时实时信息流展示，不会累积为永久对话气泡。
- 停止控件通过后端任务端点请求取消。当前安全检查点可能会完成后才退出；最终报告会记录任务是停止、完成还是受阻。

## Results 面板

报告插图和单独打开的图像均支持内嵌图片查看器。点击放大／缩小按钮调整比例，
点击百分比可重置。右上角“适应宽度／适应高度”按钮平滑切换横向填满和纵向填满；
放大后可滚动或拖动查看细节。聚焦图片区域后，`+` / `-` 缩放，`0` 重置，`F` 切换适应方式。
系统的减弱动态效果设置同样生效。“Choose folder”从配置的数据根目录打开目录浏览器。双击文件夹或点击右侧箭头进入下一级，选中后点击“打开”绑定数据。数据根目录之外的位置仍可通过“系统文件夹选择器…”选择。取消不会改变对话。

右侧面板在不需要时保持紧凑。扫描或运行任务后，它可以显示：

- 按运行或报告分组的结果历史。
- 选中的 Markdown 报告，以及嵌入的关键表格和静态图形。
- 来自 `assistant/ledger/plan_*.json` 的计划历史。
- 当前可执行计划和已归档的旧计划。
- 报告链接到的生成产物，或用户审计时需要的产物。
- 生成图形的图像预览。
- 结果历史，以及生成输出文件的隐藏/恢复和安全删除操作。
- 用户询问适合数据集的工具、研究方法或检测类型特定路径时生成的方法建议报告。

从 Results 删除生成报告时，还会删除报告元数据中记录的关联生成文件，前提是这些文件位于系统认可的 Liquid Agent 输出目录内。该操作不会删除原始源数据。

检查表格或图形时，可以拖宽面板。

<a id="ddpcr-human-review"></a>

### 量化前先复核液滴建议

明确授权的 ddPCR 聚类任务完成后，在**结果**中选中相应幅度图或报告，点击**复核液滴**。对话框绑定当前会话的真实分类结果；若已有多个分类结果，先选择目标结果对应的图或报告。界面显示原始幅度图、各状态数量及分页液滴，筛选和翻页会保留当前复核草稿。

1. 检查样本孔及已记录的液滴体积、稀释倍数。任一样本孔缺少这些实际值时，不能量化。应在新的聚类契约中提供实际值并执行该任务；旧分类保留。界面不会猜测体积，也不会修改旧元数据。
2. 默认将未编辑液滴排除在接受计数之外。只有实际对照校准支持相关标签时，才可选择**接受经对照校准的核心建议**；该选择仍需人工确认。此策略不会静默接受 rain、模糊、拒绝或未确定液滴。缺少校准时，只能依据自己的证据逐项作出人工决定。
3. 打开一枚液滴，选择**人工决定**，接受或排除该液滴。接受时选择实际阳性靶标；未选择靶标代表主动接受该液滴为阴性。每项覆盖决定都需填写原因，原始幅度和算法标签保持不变。
4. 填写**复核人**和**标签证据**，主动确认已复核这些决定，再点击**保存复核并量化**。系统记录操作者声明，并仅将接受分区交给既有数字 PCR 计算。记录不能认证复核人身份，也不能证明专家一致认可。
5. **结果**会打开新登记的复核报告。检查接受计数、逐事件来源链、定量表和警告。再次打开相同分类会载入上次决定，用于新的连续复核版本，且必须重新确认。历史复核和报告不被覆盖。分类已改变、旧版本哈希不匹配、有活动任务或属于其他会话时，不能继续复核该结果。

只有接受分区进入定量分母，排除策略可能改变占有率估计。Poisson/binomial 区间不涵盖全部体积、门控、rain 排除或假阳性不确定性。零阳性仍有非零上界，不能证明 MRD 阴性；饱和孔不输出有限浓度估计。系统不赋予临床阈值或 MRD 结论。本地复核操作不调用模型，也不会提升独立聚类方法原有的验证等级。



## 数据根目录

路径解析方式与 CLI 一致：设置 `LIQUID_BIOPSY_DATA_ROOT`，或通过 API 创建会话时使用可选的 `data_root` 字段，以获得稳定的默认路径。用户选择的绝对目录也可以直接附加；相对数据集名称会在配置的数据根目录下解析。

例如，用户可以将数据根目录指向任意已挂载的文件夹：

```text
/path/to/your/liquid-agent-data
```

普通用户机器没有该数据盘时，除非设置了 `LIQUID_BIOPSY_DATA_ROOT`，否则 Liquid Agent 会回退到本地应用数据目录。

UI 也支持在没有数据盘时进行纯对话、了解操作方式、配置 LLM 和询问文档类问题。

## 本地状态与停止

浏览器与终端共用科学执行服务。使用 **Stop** 请求取消；正在进行的安全检查点可能完成后才停止，已完成结果仍然保留。移除数据源只解除关联，不删除原始文件。

浏览器偏好属于当前浏览器配置。任务对话与结果保存在各自配置的本地存储中；清除浏览器偏好不是科研数据删除命令。


## 任务状态与技能审阅

任务名称旁的旋转圆圈表示运行中。若完成时您正在其他对话，任务旁会保留蓝点，进入该对话后自动消失。蓝点表示有完成状态待查看，不保证执行成功：仍需阅读最终回复中的失败或取消信息。运行任务所附加的数据源在 Sources 中有高亮边框，不表示所有已附加数据都在同时计算。

**Skill changes** 保留在产生草案的那轮对话位置，接受或拒绝后也不挪到底部；后续消息会让它滚入历史。待审阅的 Skills 横条**最右侧**显示小绿色勾和红色叉，可直接接受／拒绝，也可点击技能名称查看差异。这里显示的是当前所选对话的草案；查看其他任务的草案需要进入相应对话。

[新版工作区图文操作](workspace-walkthrough.md)提供完整界面截图，并介绍密钥管理、多图提问及 Plan 到 Results 的操作衔接。

## 跟随真实操作，而不只是阅读功能列表

[GSE174302 图文流程](workspace-walkthrough.md)从目录选择、元数据核对、技能阅读、计划审阅开始，完成六项科学任务，再操作 Results 按钮、PCA 选区、双图追问、技能接受／拒绝与报告纠正。独立图片对话演示上传两张实际 PNG，以及垃圾箱恢复。新增截图全部来自这次实际调用 API 的浏览器会话。

分项步骤见[图片与选区截图](../guides/images-and-result-actions.md#live-example-two-figure-follow-up)和[技能审阅截图](../guides/professional-skills.md#live-review-example)。[场景集合](natural-language-examples.md)里本次没有执行的其他检测提问，已明确标为模板。

## 紧凑侧栏状态

左侧栏展开时显示 LIQUID-Agent Logo 按钮；收起后换成展开侧栏图标，下方单独的 **+** 用于新建任务。窄栏隐藏任务选择控件；点击垃圾桶会展开侧栏并显示完整回收站列表。先展开侧栏，再选择并链接任务。刷新页面仍保留之前保存的栏宽。

## 已配置方法与保留证据

工作台提供 44 个维护技能，方法目录包含 62 个注册项；这些数字不是临床验证或普遍可执行引擎的数量。[方法指南](../guides/upgraded-methods.md)介绍 13 项升级工作和 14 个条件性研究路径。检查/配置不执行它们，真实输入、可选引擎、原资源审查及所属关系共同决定就绪状态。

当前任务可以已 `complete` 而再次运行就绪为 false，应读取注册结果或另行明确授权重跑。Results 的 **Ask** 可以读取固定聚合测量/可评估性诊断及支持产物 ID，不能读取患者原记录、序列或任意报告正文。发布到不同输出目录的报告仍可引用已注册支持产物；没有保存关系的旧报告保持未核实。

明确选择当前消息中受支持的表格上传后，可进行有界的单文件结构审查，不附加其父目录，也不提供分析就绪许可。纵向数值汇总保留声明的不可评估访视与检测变化；图形需要相应明确请求/任务。参见[隐私限制](../guides/local-data-privacy.md)。
