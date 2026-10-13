<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# OpenAI GPT Configuration

Liquid Agent defaults to the **OpenAI GPT API**, through the Responses API at
`https://api.openai.com/v1`. Web and CLI share the Codex conversation controller,
credential/model policy, and LangGraph scientific execution layer. Direct SDK
requests remain available to internal services and explicit legacy diagnostics.
Changing models does not replace liquid-biopsy knowledge, skills,
dataset context, tool checks, cancellation, or user review between steps.

In the same conversation, switching GPT models, providers or local profiles keeps
the safe conversation context, attachments, current plan, completed results and
task memory. Earlier relevant decisions can be retrieved from task checkpoints
when they fall outside the model's recent context. This is retained task evidence,
not a promise that every old message fits verbatim in every model's prompt. Real
history edits invalidate superseded context; provider privacy rules still apply.

For explicit on-device inference, see [Local Language Models](local-models.md).
Local profiles keep their endpoint/authentication separate from these cloud settings.

## Model Selection

The reviewed catalog lives in `agent/openai_models.py`. As of 4 October 2026:

| Web model name | Selection | Policy |
| --- | --- | --- |
| GPT-6.1 Sol | `gpt-6.1-sol` | Explicit GPT-6.1 Sol choice |
| GPT-6 Astra | `gpt-6-astra` | Explicit flagship choice; higher token prices |
| GPT-6 Sol | `gpt-6-sol` | Explicit higher-capability choice for complex agentic work |
| GPT-6 Luna | `auto` | Existing economical default; unchanged by this catalog update |
| GPT-5.6 Sol | `gpt-5.6-sol` | Explicit GPT-5.6 Sol choice |
| GPT-5.6 Terra | `gpt-5.6-terra` | Explicit GPT-5.6 Terra choice |
| GPT-5.6 Luna | `gpt-5.6-luna` | Explicit GPT-5.6 Luna choice |

The Web menu shows each model name in bold with its key status on the same line, separated by a small grey divider, without tier headings. An unconfigured key is shown in red. Its GPT order is **GPT-6.1 Sol**, **GPT-6 Astra**, **GPT-6 Sol**, **GPT-6 Luna**, **GPT-5.6 Sol**, **GPT-5.6 Terra**, **GPT-5.6 Luna**. The GPT-6 Luna entry selects `auto`; menu order does not change the default.

The catalog includes the existing GPT-6 choices alongside GPT-5.6 Luna, Terra,
Sol and GPT-6.1 Sol. `auto` still resolves to `gpt-6-luna`; all other entries are
opt-in and use the same OpenAI key. Existing explicit pins, including an older
GPT model ID, are not silently rewritten. Tool-capable agent turns run through
the Responses API. Requests use low reasoning effort and omit unsupported
sampling parameters. A menu entry does not grant account access or prove that a
particular key can call the model. Account access and pricing can change.
The authoritative references are the [model catalog](https://developers.openai.com/api/docs/models),
[pricing](https://developers.openai.com/api/docs/pricing), and
[latest-model guide](https://developers.openai.com/api/docs/guides/latest-model).
The added IDs are documented in the official [GPT-5.6 Luna](https://developers.openai.com/api/docs/models/gpt-5.6-luna),
[GPT-5.6 Terra](https://developers.openai.com/api/docs/models/gpt-5.6-terra),
[GPT-5.6 Sol](https://developers.openai.com/api/docs/models/gpt-5.6-sol), and
[GPT-6.1 Sol](https://developers.openai.com/api/docs/models/gpt-6.1-sol) pages.

The Web picker obtains its catalog from `/api/llm/config`; it does not carry a
second list of model IDs. The CLI also accepts a pinned `gpt-*` model ID.
Saved explicit choices remain unchanged when the economical catalog is updated.
Catalog and adapter updates take effect after restarting the local service;
running analyses are not hot-swapped to a different implementation mid-task.
If a model is unavailable, the application reports the error. It never silently
switches providers or upgrades to a more expensive model.

A new model release does not necessarily require an API adapter rewrite. When
the endpoint and supported request parameters remain compatible, the change
can be limited to the reviewed selection catalog; the CLI already accepts
explicit `gpt-*` IDs. Endpoint or parameter changes, SDK incompatibilities and
model deprecations require a targeted compatibility review and, when necessary,
adapter changes. The application does not automatically discover or select new
models at runtime. Updating the catalog does not change `auto` or saved pins.

```text
/llm models
/llm key
/llm use auto
/llm save
```

For an explicit higher tier:

```text
/llm use gpt-6-astra
/llm save
```

`liquid-agent llm-configure` provides interactive setup. Prefer its hidden key
prompt or `OPENAI_API_KEY` over putting a secret in a command-line argument.

The model choices scroll separately from **Manage local models** and **Manage keys**, which remain visible at the bottom of the menu. Gemini model names use capitalized **Gemini**, **Flash** and **Lite**; API model IDs remain lowercase.

## Gemini

As reviewed on 13 October 2026, the Web menu offers four explicit Gemini
choices across three price tiers. `gemini-3.8-flash` remains the default Gemini
selection, even though Pro appears first in the menu.

| Model | API model ID | Role |
| --- | --- | --- |
| Gemini-3.1-Pro-Preview | `gemini-3.1-pro-preview` | Latest Pro; premium reasoning tier, preview release, paid API access required. |
| Gemini-3.8-Flash | `gemini-3.8-flash` | Latest stable Flash; balanced tier and default Gemini choice. |
| Gemini-3.6-Flash | `gemini-3.6-flash` | Previous stable Flash; alternative within the balanced tier. |
| Gemini-3.5-Flash-Lite | `gemini-3.5-flash-lite` | Latest stable Flash-Lite; economical tier for lighter tasks. |

All four support multimodal input, native function calling and structured
outputs. These tiers describe Google's positioning and API pricing, not a
Liquid Agent performance ranking. Access, charges and quotas depend on your
Google project. Pro Preview requires paid API access; selecting it does not
enable billing. Flash and Flash-Lite offer a free tier where eligible. Check
[current pricing](https://ai.google.dev/gemini-api/docs/pricing) and your
project limits in [Google AI Studio](https://aistudio.google.com/api-keys).

Google's [8 October release notes](https://ai.google.dev/gemini-api/docs/changelog)
deprecated `gemini-3.7-flash` in favor of `gemini-3.8-flash` and
`gemini-3.5-flash` in favor of `gemini-3.6-flash`; the menu uses the current
explicit IDs. See the [official model catalog](https://ai.google.dev/gemini-api/docs/models).
Pro remains a preview release whose availability may change.

For free-only use, choose an eligible Flash or Flash-Lite model and a Google
project with **Free Tier** billing and billing disabled. A saved model choice
cannot inspect or enforce Google billing. Quota errors stop the request without
a paid fallback; free capacity and continued availability are not guaranteed.
See [Google billing](https://ai.google.dev/gemini-api/docs/billing).

Unpaid prompts and responses may be used to improve Google products. Google's
[terms](https://ai.google.dev/gemini-api/terms) include regional restrictions
and paid-service requirements for API clients in the EEA, Switzerland and UK.
Review the applicable project and data-use terms before sharing sensitive
information. The local privacy gateway remains active, but an aggregate summary
is not automatically suitable for external disclosure.

In Web, select a **Gemini** model from the composer menu. If a Gemini key is
already configured, the selection takes effect without reopening key management.
Otherwise, add a named key in the manager. **Manage keys** remains available
for adding, editing or deleting keys and selecting the default for each provider.
Configuration does not verify Google billing or prove that the key works;
the next request reports actual API errors.

All four Gemini choices reuse the selected default Gemini key, subject to that
project's model access. Select an alternative explicitly if the selected model
is unavailable; failures do not automatically switch models or retry. Existing
selections remain pinned, and key management preserves them. Switching continues
the same conversation with safe context, active plans and completed local results
retained. With no Gemini model selected, `/llm use gemini` resolves to
`gemini-3.8-flash`. OpenAI remains the product default.

In the terminal shell:

```text
/llm key gemini
/llm use gemini
/llm save
```

Alternatively, run `liquid-agent llm-configure --llm-provider gemini` for a
hidden key prompt, or set `GEMINI_API_KEY` (`GOOGLE_API_KEY` is also recognized).
Use `/llm use auto` to return explicitly to GPT, and `/llm delete gemini` to
remove all saved Gemini keys and block environment-key reactivation.

Gemini uses a native function-calling adapter, not the Codex Responses transport.
It shares the same conversation controller, skills, privacy gateway, validated
local tools, LangGraph jobs and report/history ownership. It does not implement
a separate fixed workflow. Native tool-call signatures remain in the local
conversation transcript for continuation. Stop cancels the active request without
closing the Web service. Quota/authentication failures are reported, with no
automatic retries, provider fallback, billing activation or model upgrade.

## Credentials and Migration

Open **Manage keys** from the Web model menu and choose **OpenAI** or **Gemini**.
Each provider can hold multiple keys with names of your choice (up to 64
characters). Use **Add API key** to enter a name and token, **Edit** to rename or
replace a token, and **Delete** to remove one key. Saved tokens are never
returned to the browser. Names must be unique within the same provider.

Each provider has at most one default key. The first added key becomes the
default; adding another key keeps the existing default. Select a key's default
radio control to use it for that provider's models. Managing keys does not change
the current provider or model. When configuring a missing key from a model
selection, saving the first key completes that pending selection.

Once a provider has a configured key, switching its models reuses that key
without reopening the manager. Deleting the default key clears the selection;
if other keys remain, explicitly choose a new default before using that provider.
The application does not silently switch billing accounts or reactivate an
environment key. Existing one-key configurations migrate to a named **Saved key**
with the same default, model and provider.

A rejected operation leaves the manager open with the error visible. Saving a
key stores it; it does not prove that the provider accepts it or that the account
has credit. Actual API errors are reported when a request is made.

Configuration is stored in `llm_config.json` in the OS user configuration folder:

- macOS: `~/Library/Application Support/liquidbiopsy_agent/`
- Linux: `~/.config/liquidbiopsy_agent/`
- Windows: `%LOCALAPPDATA%/liquidbiopsy_agent/`

Writes use a private temporary file, an atomic replacement, and owner-only file
permissions on POSIX. Saved keys use **authenticated Fernet encryption**. The master key stays in the native OS credential store; a locked or unavailable store fails closed. Protect your user account and backups. API responses to the UI contain only key IDs, names, default selections and
key-presence flags, never the saved secret or encrypted token. Keys are not stored in browser persistence or graph checkpoints.
`LIQUIDBIOPSY_CONFIG_DIR` overrides the configuration folder for both CLI and
Web, including a directory on a data disk. Choose a private directory outside
the source checkout and any Git repository. For example, on macOS:

```bash
export LIQUIDBIOPSY_CONFIG_DIR="/Volumes/YourDataDisk/liquid-agent-private/config"
liquid-agent web
```

Use the same environment setting when launching `liquid-agent` in the terminal.
Keys entered afterward are saved in that directory's `llm_config.json`. Setting
this variable does not move or delete existing credentials; an empty destination
requires entering the key again. Keep the disk mounted when using this setting.
The default remains the OS user configuration folder outside the source checkout.
Local `.env` files and `llm_config.json` are also excluded by Git ignore rules;
these rules do not remove files already committed to Git history.

Legacy configuration is migrated on read. Pre-version-3 credentials removed by
the OpenAI-only migration are not revived. Version-4 configurations retain independent OpenAI and Gemini key libraries
and defaults; unsupported providers,
proxy endpoints and local-model paths are removed. Existing pinned GPT IDs remain pinned. Select
`auto` to adopt the economical default. Generic legacy API-key and base-URL
environment variables are ignored, preventing accidental cross-provider routing.

The launcher preserves a caller-supplied `OPENAI_API_KEY` across Conda activation,
so a stale Conda environment variable cannot replace it. Saved OpenAI settings
still take precedence over environment keys. Regenerate installed command shims
with the installer after upgrading if they predate this launch-environment fix.

Deleting a default key disables subsequent requests using it, including from
existing client objects, until another default is explicitly selected or a first
key is added to an empty library. The application records that environment keys
must not be silently reactivated. The CLI `/llm delete <provider>` removes that
provider's entire saved key library; Web deletion removes only the selected key. This does not remove the variable from your
shell. It also cannot recall a request already sent to OpenAI. Model changes
affect the selected session and the default for new sessions, not other active
sessions' explicit model choices.

## Requests and Failure Handling

The direct Python SDK adapter uses low reasoning effort for GPT-5 and GPT-6 requests.
Its default output budget is 2,400 tokens, including reasoning; incomplete output
is rejected instead of being dispatched as a partial tool decision. Optional
`LIQUIDBIOPSY_LLM_MAX_TOKENS` and `LIQUIDBIOPSY_LLM_TIMEOUT` settings adjust the
budget and per-request timeout. Transient failures get one same-model retry by
default, then a short cooldown. Authentication failures are not retried against
another model or provider.

The direct SDK adapter sets `store=false`; Liquid Agent supplies its local
conversation and domain context explicitly. This flag does not promise zero
retention by OpenAI.
Review [OpenAI data controls](https://developers.openai.com/api/docs/guides/your-data)
before sending sensitive research data. The existing local scientific tools still
process data locally; model prompts can contain the user's questions, dataset
metadata, selected summaries, and retrieved project/skill context.

The [Codex conversation runtime](codex-runtime.md) manages its own multi-turn
Responses requests. It uses the same configured API key/model and low reasoning
effort, but the SDK adapter's `LIQUIDBIOPSY_LLM_MAX_TOKENS`, timeout, cooldown,
and `store=false` implementation must not be assumed to govern Codex requests.
Codex has separate turn/tool-call limits and keeps local conversation state.
Verify the deployed Codex version and OpenAI account data controls before sending
sensitive research information; this integration does not certify zero retention.

Offline diagnostics remain available through `/llm off`. Any deterministic
recovery information is not a successful live GPT answer.

## Key-management entry in the live workspace

Open the model selector beside the composer, then **Manage keys**. The earlier interface capture below shows the key-management entry with no credential visible; the current manager adds named keys and per-provider default selection.

[![The real key-management dialog; credentials are not visible.](../assets/current-workspace/12-key-manager.png)](../assets/current-workspace/12-key-manager.png)

The real key-management dialog; credentials are not visible.
<!-- BEGIN CHINESE TRANSLATION -->

---

<a id="chinese"></a>

# OpenAI GPT 配置（中文）

Liquid Agent **默认使用 OpenAI GPT API**，通过 `https://api.openai.com/v1` 的 Responses API 调用。Web 和 CLI 共用 Codex 对话控制器、凭据/模型策略及 LangGraph 科学执行层。内部服务与显式既有诊断仍可直接使用 SDK 请求。更换模型不会替代液体活检知识、skills、数据集上下文、工具检查、取消或步骤之间的用户审阅。

在同一对话内切换 GPT 型号、提供方或本地配置，会保留安全对话上下文、附件、当前计划、已完成结果和任务记忆。较早的相关决定超出模型近期上下文时，可以从任务检查点检索。这表示任务证据得到保留，并不承诺每个模型都能在提示中逐字容纳全部历史。真正修改历史会使过时上下文失效；提供方的隐私规则仍然适用。

## 模型选择

审查后的目录位于 `agent/openai_models.py`。截至 2026 年 10 月 4 日：

| Web 模型名称 | 选择方式 | 策略 |
| --- | --- | --- |
| GPT-6.1 Sol | `gpt-6.1-sol` | 显式选择 GPT-6.1 Sol |
| GPT-6 Astra | `gpt-6-astra` | 显式选择的旗舰型号，Token 单价更高 |
| GPT-6 Sol | `gpt-6-sol` | 适合复杂智能体任务、需显式选择的更高能力档位 |
| GPT-6 Luna | `auto` | 原有经济型默认值；本次目录更新不改变它 |
| GPT-5.6 Sol | `gpt-5.6-sol` | 显式选择 GPT-5.6 Sol |
| GPT-5.6 Terra | `gpt-5.6-terra` | 显式选择 GPT-5.6 Terra |
| GPT-5.6 Luna | `gpt-5.6-luna` | 显式选择 GPT-5.6 Luna |

Web 菜单仅显示加粗的模型名称及同一行的密钥状态，中间以灰色细竖线分隔，不显示档位标题。未配置密钥时，状态以红色显示。GPT 排序为 **GPT-6.1 Sol**、**GPT-6 Astra**、**GPT-6 Sol**、**GPT-6 Luna**、**GPT-5.6 Sol**、**GPT-5.6 Terra**、**GPT-5.6 Luna**。GPT-6 Luna 入口使用 `auto` 选择；菜单顺序不改变默认型号。

目录保留既有 GPT-6 选项，并加入 GPT-5.6 Luna、Terra、Sol 和 GPT-6.1 Sol。`auto` 仍解析为 `gpt-6-luna`；其他入口需手动选择，并使用同一 OpenAI 密钥。已有显式固定型号（包括较旧 GPT ID）不会被静默改写。工具型智能体请求均通过 Responses API；请求使用 low 推理强度，不发送不支持的采样参数。菜单中出现型号不代表账户获得访问权限，也不证明某个密钥可以调用该型号。账户访问权限与价格可能变化。权威参考是[模型目录](https://developers.openai.com/api/docs/models)、[价格](https://developers.openai.com/api/docs/pricing)、[最新模型指南](https://developers.openai.com/api/docs/guides/latest-model)和[更新日志](https://developers.openai.com/api/docs/changelog)。新增 ID 见官方 [GPT-5.6 Luna](https://developers.openai.com/api/docs/models/gpt-5.6-luna)、[GPT-5.6 Terra](https://developers.openai.com/api/docs/models/gpt-5.6-terra)、[GPT-5.6 Sol](https://developers.openai.com/api/docs/models/gpt-5.6-sol) 与 [GPT-6.1 Sol](https://developers.openai.com/api/docs/models/gpt-6.1-sol) 页面。

Web 选择器从 `/api/llm/config` 获取目录，不另存第二份模型 ID 列表。CLI 也接受固定的 `gpt-*` 模型 ID。经济目录更新时，已保存的显式选择不变。目录和适配器更新在重启本地服务后生效；不会在分析途中热切换实现。模型不可用时，应用报告错误，绝不静默切换提供商或升级到更昂贵模型。

新模型发布不一定需要重写 API 适配器。端点及支持的请求参数兼容时，通常只需更新审查后的选择目录；CLI 已接受显式 `gpt-*` ID。端点或参数变化、SDK 不兼容及模型弃用需要有针对性的兼容审查，必要时修改适配器。应用不会在运行时自动发现或选择新模型；更新目录不会改变 `auto` 或已保存的固定型号。

```text
/llm models
/llm key
/llm use auto
/llm save
```

显式选择更高档位：

```text
/llm use gpt-6-astra
/llm save
```

`liquid-agent llm-configure` 提供交互式设置。优先使用隐藏密钥输入或 `OPENAI_API_KEY`，不要将密钥放在命令行参数中。

型号选项可单独滚动，**Manage local models** 与 **Manage keys** 管理入口始终显示在菜单底部。Gemini 的界面名称中，**Gemini**、**Flash** 和 **Lite** 使用首字母大写；API 模型 ID 保持小写。

## Gemini

截至 2026 年 10 月 13 日，Web 菜单提供四款 Gemini，覆盖三个价格档位。虽然 Pro 排在菜单首位，Gemini 默认选择仍为 `gemini-3.8-flash`。

| 模型 | API 模型 ID | 用途 |
| --- | --- | --- |
| Gemini-3.1-Pro-Preview | `gemini-3.1-pro-preview` | 最新 Pro；高阶推理档，预览版本，需要付费 API 访问资格。 |
| Gemini-3.8-Flash | `gemini-3.8-flash` | 最新稳定版 Flash；均衡档，Gemini 默认选择。 |
| Gemini-3.6-Flash | `gemini-3.6-flash` | 上一代稳定版 Flash；均衡档备选。 |
| Gemini-3.5-Flash-Lite | `gemini-3.5-flash-lite` | 最新稳定版 Flash-Lite；经济档，适合较轻量任务。 |

四款均支持多模态输入、原生函数调用和结构化输出。档位依据 Google 的产品定位和 API 定价，不是 Liquid Agent 的性能实测排名。能否使用、是否收费及配额取决于 Google 项目。Pro Preview 需要付费 API 访问资格；选择模型不会开启计费。Flash 和 Flash-Lite 在符合资格时提供免费层。请检查[当前定价](https://ai.google.dev/gemini-api/docs/pricing)及 [Google AI Studio](https://aistudio.google.com/api-keys) 中的项目限制。

Google 的 [10 月 8 日发布记录](https://ai.google.dev/gemini-api/docs/changelog)已弃用 `gemini-3.7-flash` 并改为 `gemini-3.8-flash`，也已弃用 `gemini-3.5-flash` 并改为 `gemini-3.6-flash`；菜单使用当前的明确模型 ID。见[官方模型目录](https://ai.google.dev/gemini-api/docs/models)。Pro 仍为预览版本，可用性可能变化。

若只允许免费使用，请选择符合资格的 Flash 或 Flash-Lite 模型，并使用 Billing Tier 为 **Free Tier** 且未开通计费的 Google 项目。保存型号无法检查或控制 Google 计费状态。配额错误会停止请求，不转为付费调用；免费容量与持续可用性无法保证。见 [Google 计费说明](https://ai.google.dev/gemini-api/docs/billing)。

免费服务的提示和回答可能被用于改进 Google 产品。[Google 条款](https://ai.google.dev/gemini-api/terms)包含地区限制，以及欧洲经济区、英国和瑞士 API 客户端的付费服务要求。分享敏感信息前，请审阅适用项目和数据使用条款。本地隐私网关仍然有效，但汇总信息并不自动意味着适合向外披露。

Web 中，在输入框模型菜单选择 **Gemini** 模型。已配置 Gemini 密钥时，选择直接生效，不会再次弹出密钥管理；尚未配置时，在管理界面添加具名密钥。**管理 API 密钥**入口始终可用于增删、修改密钥及选择各家默认密钥。保存配置不验证 Google 计费状态，也不证明密钥有效，实际调用时会显示 API 错误。

四款 Gemini 共用当前选中的默认 Gemini 密钥，具体访问资格取决于该项目。当前模型不可用时，可明确选择备选；失败不会自动切换模型或重试。之前保存的选择保持固定，管理密钥不会改变该选择。切换模型会续接相同对话，保留安全上下文、当前计划和已完成的本地结果。未指定 Gemini 型号时，`/llm use gemini` 默认解析为 `gemini-3.8-flash`；产品默认服务商仍为 OpenAI。

终端 Shell 中：

```text
/llm key gemini
/llm use gemini
/llm save
```

也可运行 `liquid-agent llm-configure --llm-provider gemini`，通过隐藏输入配置密钥，或设置 `GEMINI_API_KEY`（也识别 `GOOGLE_API_KEY`）。`/llm use auto` 显式切回 GPT；`/llm delete gemini` 删除全部已保存的 Gemini 密钥并禁止从环境变量重新启用它。

Gemini 使用原生函数调用适配器，不经过 Codex 的 Responses 通信层；它复用相同的对话控制器、skills、隐私网关、本地工具验证、LangGraph 执行和报告/历史归属机制，不是另造固定流程。原生工具调用签名保留在本地对话记录中，用于续接。停止仅取消当前请求，不关闭 Web 服务。额度或认证失败会直接报错，不自动重试、切换提供商、开启计费或升级模型。

## 凭据与迁移

从 Web 模型菜单打开 **Manage keys（管理 API 密钥）**，选择 **OpenAI** 或 **Gemini**。每家服务商可保存多把自行命名的密钥，名称最多 64 个字符，同一家内不能重名。通过 **Add API key（添加 API 密钥）**填写名称和密钥；通过 **Edit（编辑）**更名或替换密钥；通过 **Delete（删除）**移除单把密钥。已保存的密钥内容不会返回浏览器。

每家服务商最多选中一把默认密钥。添加第一把时自动设为默认，之后添加其他密钥不改变原来的默认项。点击对应的默认单选按钮，即可让该家模型使用这把密钥。主动管理密钥不改变当前服务商或型号；因缺少密钥而从模型选择打开管理界面时，保存第一把密钥会完成待选模型的切换。

已配置某家密钥后，切换其模型会直接复用默认密钥，不再弹窗。删除默认密钥会清空默认选择；若仍有其他密钥，请明确选一把默认密钥后再使用。系统不会自行换到账单账户，也不会重新启用环境变量中的密钥。原有单密钥配置自动迁移为具名的 **Saved key（已保存密钥）**，保留默认项、型号和服务商。

操作被拒绝时，管理界面保持打开并显示错误。保存密钥只是存储，不证明服务商接受它或账户有余额；实际调用时才会报告 API 错误。

配置存储在操作系统用户配置目录中的 `llm_config.json`：

- macOS：`~/Library/Application Support/liquidbiopsy_agent/`
- Linux：`~/.config/liquidbiopsy_agent/`
- Windows：`%LOCALAPPDATA%/liquidbiopsy_agent/`

写入使用私有临时文件、原子替换，以及 POSIX 上仅所有者可访问的文件权限。密钥使用 **Fernet 认证加密**，主密钥保存在操作系统凭据库；凭据库不可用或被锁定时明确报错，不回退到明文。请保护用户账户和备份。返回 UI 的 API 响应仅包含密钥 ID、名称、默认项及存在标记，不包含秘密值或加密密钥。密钥不存于浏览器持久化或图检查点。

CLI 和 Web 都支持通过 `LIQUIDBIOPSY_CONFIG_DIR` 指定配置目录，包括数据盘中的目录。请选择源码目录和任何 Git 仓库之外的私有目录。例如在 macOS 上：

```bash
export LIQUIDBIOPSY_CONFIG_DIR="/Volumes/YourDataDisk/liquid-agent-private/config"
liquid-agent web
```

启动终端 `liquid-agent` 时使用同一个环境变量。此后输入的 Key 会保存到指定目录的 `llm_config.json`。设置变量不会迁移或删除原有凭据；如果目标目录为空，需要重新输入 Key。使用期间需保持数据盘挂载。默认保存位置仍是源码目录之外的操作系统用户配置目录。Git 忽略规则也排除了本地 `.env` 和 `llm_config.json`，但忽略规则无法清除已经提交到 Git 历史的文件。

旧配置在读取时迁移。旧版 OpenAI-only 迁移已移除的凭据不会复活；schema 4 独立保存 OpenAI 和 Gemini 的具名密钥库及默认项，并移除不支持的提供商、代理端点和本地模型路径。已固定的 GPT ID 继续固定。选择 `auto` 采用经济默认值。通用旧 API key 与 base URL 环境变量被忽略，防止意外跨提供商路由。

启动器在 Conda 激活时保留调用者提供的 `OPENAI_API_KEY`，防止陈旧 Conda 环境变量替换它。已保存 OpenAI 设置仍优先于环境密钥。如果已安装命令包装器早于此启动环境修复，升级后用安装程序重新生成。

删除默认密钥会禁用后续使用它的请求，包括来自已有客户端对象的请求；明确选择另一默认项，或向空密钥库添加第一把密钥后恢复访问。系统记录不得静默重新启用环境密钥。CLI 的 `/llm delete <provider>` 删除该家全部已保存密钥；Web 中只删除选中的单把密钥。此操作不会从 Shell 移除变量，也无法撤回已发送的请求。模型变化影响选定会话和新会话默认值，不改变其他活跃会话的显式模型选择。

## 请求与失败处理

直接 Python SDK 适配器对 GPT-5 和 GPT-6 请求使用低推理强度。默认输出预算为 2,400 tokens，包括推理；不完整输出会被拒绝，不会作为部分工具决策分发。可选 `LIQUIDBIOPSY_LLM_MAX_TOKENS` 和 `LIQUIDBIOPSY_LLM_TIMEOUT` 调整预算与每请求超时。瞬时失败默认在同一模型上重试一次，再进入短暂冷却。认证失败不会换模型或提供商重试。

直接 SDK 适配器设置 `store=false`；Liquid Agent 显式提供本地对话和领域上下文。此标记不承诺 OpenAI 零保留。发送敏感研究数据前，应审阅 [OpenAI 数据控制](https://developers.openai.com/api/docs/guides/your-data)。现有本地科学工具仍在本地处理数据；模型提示可能包含用户问题、数据集元数据、选定汇总及检索到的项目/skill 上下文。

[Codex 对话运行时](codex-runtime.md)管理自己的多轮 Responses 请求，使用相同配置的 API key/模型及低推理强度，但不能假设 SDK 适配器的 `LIQUIDBIOPSY_LLM_MAX_TOKENS`、超时、冷却或 `store=false` 实现同样支配 Codex 请求。Codex 有独立的轮次/工具调用限制，并保留本地对话状态。发送敏感研究信息前，验证部署的 Codex 版本与 OpenAI 账户数据控制；此集成不认证零保留。

`/llm off` 仍提供离线诊断。任何确定性恢复信息都不是成功的实时 GPT 回答。

## 实操工作区中的密钥入口

点击输入框旁的模型选择器，再点 **Manage keys**。下图为此前界面的入口截图，不会显示任何凭据；当前管理界面新增了具名密钥和各家默认项选择。

[![实际密钥管理弹窗，不显示凭据。](../assets/current-workspace/12-key-manager.png)](../assets/current-workspace/12-key-manager.png)

实际密钥管理弹窗，不显示凭据。
