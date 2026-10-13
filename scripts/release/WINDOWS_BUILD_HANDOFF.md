# Windows 完整图形安装包重打包任务

更新于 2026-10-13，在原文件中追加本次 Gemini／具名 API 密钥小更新的重打包要求。本文件可随 private release GitHub 仓库同步，供所有者到 Windows 电脑后交给 Codex 执行；文档更新不表示 Windows 安装包已经构建或验收，也不表示本轮 Mac 构建或 Git 推送已完成。

把本文件交给 Windows 上的 Codex，或直接说：

> 请完整阅读 `AGENTS.md`、`scripts/release/WINDOWS_BUILD_HANDOFF.md`、`scripts/release/GUI_INSTALLER_REQUIREMENTS.md` 和本次调用的脚本。按本文件端到端重新制作完整 Windows 图形安装包：准备必要官方工具，完成当前 release 源码的原生编译和生产 Web／文档构建，包含 13 October 已批准的四款 Gemini、服务商独立的具名 API 密钥库及单一默认项、旧密钥迁移、直接切换模型不反复弹窗和服务商选择箭头间距修复。保留十一项本地模型、与 Web 相同的排序、独立模型滚动条和自动下载逻辑；同步后先核对 Windows 实现，未补齐的旧包装器差距须聚焦修复。按所有者最新要求，以打包资源／导入、隔离安装启动及界面能够打开的 smoke 为重点，不重复开发版本已测的业务功能、密钥 CRUD、科学工作流或全窗口尺寸测试；只对本次包装改动或发现的问题做必要的针对性回归，不下载真实本地模型、不使用真实密钥或付费 API。正常构建／导出所需的来源、哈希、native acceptance 和清理证据必须真实，不能伪造或跳过安全门槛。完成后替换旧 Windows 包，更新安装说明，恢复测试修改，清理本次缓存、中间文件和旧 Windows 安装套件。最终只交付新版 EXE 和英文 INSTALL.md。不要上传 Hugging Face、提交安装包到 Git、推送仓库或修改发布门户。保护已有用户安装、数据、开发环境和其他操作系统的包；需要新的账户或管理员授权时说明具体缺项。

## 1. 本次目标与优先规则

这是完整 Web 工作区加 CLI 的 Windows 成品，不是 CLI-only、源码压缩包或只换外壳。需重新编译本次同步后的 Python/native，生产 Web 和文档也需重新构建；不能复用 13 October 更新前的旧 native、旧 frontend/dist 或旧接受报告。旧文档中“原科学程序不得重编译”“继续使用旧四模型 ZIP”“最终交付三件套”的旧任务目标，不适用于这次重打包。三件套仅是本次新编译、完整验收后的私有包装输入。

所有者最新收窄验收范围（优先于此前宽泛功能复测清单）：开发版本已完成业务逻辑测试，本轮以完整打包、资源／导入及安装启动 smoke、界面能打开为重点；不要重复运行科学分析、全套具名密钥操作、迁移／连续性业务或全部窗口／语言组合。只有本轮修改安装／launcher／下载桥接等包装逻辑，或 smoke 暴露问题时，才追加受影响部分的聚焦回归。尤其不为验证选择框而下载真实本地 LLM；没有新安装逻辑问题就不做真实下载。保留完整 Web＋CLI 成品和正常 native 构建、来源绑定、导出及安全清理门槛，报告实际运行范围而非全面业务验收。若现有控制器仍要求超出本边界、但尚未观察的必需证据，明确报告缺项和契约差异，不把未测项标 true、不手写 passed、不删除门槛或冒充旧报告。

当前图形包装链是 `build_windows_portable_setup.py`、`windows_portable_setup.cs`、`windows_portable_launcher.cs`。不要恢复历史 `windows_setup.cs` 的 PowerShell／兄弟 Data 布局。共享要求见 `GUI_INSTALLER_REQUIREMENTS.md`；本文件明确的 Windows 差异和本次新要求优先于历史步骤。

目前该图形链只实现原生 Windows x64。本次目标为：

```text
release-artifacts/v<VERSION>/windows-x64-setup/
  LIQUID-Agent-<VERSION>.exe
  INSTALL.md
```

最终目录严格只有这两个普通文件，没有 ZIP、Install.cmd、日志、校验值附件、解压目录或旧版本。版本从当前 release 源码读取，不能为验收擅自改版本。原生脚本支持其他 CPU 不代表现有 GUI 支持；ARM64 不能机械替换目标字符串、使用 x64 仿真并称为原生 ARM64 验收。

- 只使用已同步的私有 release 仓库。保留 4 October 已批准的 GPT 菜单／连续性更新和 11 October 已批准的七项跨平台目录新增、Qwen/Muse 下载资格修复及相关紧凑 UI，并包含 13 October 已批准的 Gemini 模型／API、具名密钥管理和服务商箭头间距修复及其必要测试／文档。不要整体复制 development 仓库、带入 3 October 及后续大型科学／产品升级，或加入 Linux/WSL2-only managed recipes。
- 保留 release 的资源发现、科学能力、入口、版本／更新机制、GPT-6 Luna 默认值、既有 profiles、对话连续性、隐私及云配置。仅作完成本次 Windows 安装器所需的聚焦实现和测试。
- 后端采用 Nuitka standalone 原生编译。用户不需另装开发 Python、Node、npm 或 conda。不要把源码 ZIP、`.pyc` 包、`pip install` 开发安装当作闭源成品；浏览器 JavaScript、Markdown skills、许可证仍可读，不承诺不可逆向。
- 不要求购买 Windows 签名证书，不关闭 Defender、SmartScreen、防病毒或全局 PowerShell 安全策略。进程级执行策略不能扩成系统级修改。
- 不登录／上传 Hugging Face，不建公开仓库，不改仓库可见性，不推送或发布。源码、脚本、锁文件、测试和本说明可随 private Git 同步；安装包、研究数据、凭证、模型权重和测试日志不可同步。禁止用 `git add -f`、LFS 或 GitHub Release 绕过。
- 保护门户早鸟 waitlist 和 usage agreement 的全部实现与语言、表单、路由、资源；门户只读。保留用户端口 `8765`，临时测试只用其他空闲 loopback 端口和合成数据，不使用真实患者数据、API 凭证或付费生成。

### 13 October 小更新必须进入本次成品

本轮已选择转入 release 的源基线为提交 `e265a8448a5f67548384ea39ac4349df716d0856`（`Update Gemini models and named API key management`）。Windows 同步后核对该更新及后续已批准打包调整确实在本机源码中，记录实际 HEAD 和 dirty 输入；不要 checkout 这个提交覆盖后续改动，也不要用这个固定哈希代替实际源码树／编译输入绑定。`AGENTS.md` 的“仅传导不授权重打包”边界仍有效；本文件中的重打包来自所有者另行提出的本轮制作要求，不扩展为发布或合并新开发功能的授权。

1. 云模型目录以 `src/liquidbiopsy_agent/agent/gemini_models.py` 和已安装服务的 `/api/llm/config` 为权威，不在安装器或 Web 再硬编码第二份。Gemini 顺序为 `gemini-3.1-pro-preview`、`gemini-3.8-flash`、`gemini-3.6-flash`、`gemini-3.5-flash-lite`；界面名称沿用当前 Web 的 Gemini／Pro／Flash／Lite 大小写。Gemini 未固定型号时仍默认 `gemini-3.8-flash`，产品整体默认仍为 OpenAI `auto` → `gpt-6-luna`，菜单首项不是默认。原有显式 GPT／Gemini pin 不被管理密钥或重装改写。
2. OpenAI 和 Gemini 分别保存具名密钥库，名称最长 64 字符，同一家内不区分大小写地防止重名；两家可以使用相同名称。每家最多一个默认项：第一把自动设为默认，增加第二把不改变默认；更名、替换 token 和明确选择默认互相区分。主动 Manage keys 不切换当前 provider／model，也不影响另一家。
3. 删除非默认项不改默认；删除默认项清空选择，即使还有其他密钥也不得自动切换账号或复活环境密钥／陈旧客户端密钥。用户明确选择另一默认项，或向已经空的库新增第一把，才恢复该家的使用。Web 删除单把；CLI `/llm delete <provider>` 删除该家整个已保存库。管理失败保留弹窗、错误和可编辑草稿，不假成功。
4. 旧单密钥配置读入时迁移为 `Saved key`，保存原 provider、model、默认项和密钥身份，重复读取不重复生成记录；schema 4 保存各家库及默认项。密钥继续 Fernet 认证加密并使用 Windows 原生凭据库，写入原子化，锁定／不可用／解密失败时 fail closed 并保留原密文，不回退明文。已安装 launcher 的 config root 应落在受管 Data；不能读取开发者 `%LOCALAPPDATA%` 或把真实用户配置搬进验收目录。API 只返回 ID、名称、默认项和存在状态，不返回 token 或密文，不进入浏览器持久化、会话、检查点、日志、截图、包或 Git。
5. 有效默认密钥已配置时，选择该家的各个模型直接生效并复用默认项，不反复打开密钥弹窗；无有效默认项时进入正确服务商管理界面，保存第一把或明确选已有默认项后，完成用户原先待选的模型，而不是改成菜单第一项。换模型／provider／local profile 继续相同 session、指令、附件、计划、已完成成果和任务记忆，保留隐私边界及原生协议；不重跑已完成分析。
6. 原生 Gemini API 适配保持明确模型 ID、native function calling／签名边界和错误处理，不改走 OpenAI Responses；不批准模型重定向、自动换 provider、账户或付费升级。收费／配额提示沿用当前文档，不把存储合成密钥当作真实云访问、免费资格或模型性能验证。服务商选择框的箭头与文字间距、英文／中文及窄屏显示沿用已批准 UI；模型选项独立滚动，Manage local models 与 Manage keys 始终可操作。这些是应打包保留的业务行为，不要求每次重打包重新逐项操作证明。

上述四款 **云端 Gemini** 不属于安装器的十一项 **可选本地 Ollama 下载**；不要将 Gemini 加入本地勾选框、下载权重、要求安装时输入云密钥或借此更改安装器操作。完整阅读 `docs/guides/openai-configuration.md`，`src/liquidbiopsy_agent/` 下的 `agent/llm.py`、`agent/credential_vault.py`、`agent/gemini_models.py`、`agent/gemini_transport.py`、`agent/assistant.py`、`web/app.py`，以及 `frontend/src/App.tsx`、`frontend/src/styles.css`、`frontend/src/locales/zh-CN.json` 的聚焦改动；13 October 的既有源码实现不是 Windows 成品验收成绩。

## 2. Windows 必须保留的平台差异

不能把 Mac 的固定 `/Applications`、无卸载界面照搬到 Windows：

1. 默认英文界面，展示已批准原始 Logo 和门户专属 LIQUID-Agent 字标，不重画、不安装字体。安装器与 console 入口使用产品图标；不创建桌面快捷方式。
2. 允许选择安装父目录，只在其下创建一个 `LIQUID-Agent` 容器。已有 D 盘时保留默认 D 盘策略，建议短路径；没有 D 盘不得伪造盘符。构建器当前另有 D 盘限制，见第 6 节，须在长时间编译前核对。
3. 容器内为受管程序区、`Data`、`Temp`；数据与临时目录在版本化程序载荷之外。模型目录对下载桥接传 `LIQUID-Agent/Data/models`，实际 Ollama store 在其中的 `ollama` 子目录。不能把 store 子目录当成 `--models-dir`。
4. 操作仅有 Install 和 Uninstall，不加启动按钮、PATH 勾选框、端口输入、回滚选项或快捷方式选项。显示进度和完成状态，由用户手动关闭。
5. 仅 Uninstall 提供 `Completely uninstall (delete Data, Temp, models and saved settings)`，默认不选。Install 隐藏／禁用并清除此值。普通卸载保留全部 Data、models、Temp 与容器；明确选中才删除核验过的安装容器及其自有程序、数据、模型、设置、Temp 和 PATH 项。说明永久删除，不增加重复确认流程。
6. 重装／更新只暂存、核验及切换自有程序区，保留 Data/Temp 和模型；失败恢复旧程序。不得整体 rename 容器、把 Data 加入可删程序清单或在切换时损坏 Temp 中的 stage/backup/锁。
7. receipt 为 `schema_version=2`、`storage_layout=nested`。旧兄弟布局 schema 1 经核验后明确安全拒绝覆盖／卸载并显示原 Data 路径。没有自动迁移授权，不拖拽合并旧 Data，不伪造新 receipt；原数据内部绑定的路径、runtime/store 和端口记忆不能靠复制改名修复。
8. 普通卸载后保留的数据容器须可安全重装；彻底卸载成功后容器确实不存在，不能重建 Temp 或向已删除的日志路径写入，无文件时禁用 View log。拒绝未知安装、根身份变化、junction／链接、文件被修改、运行中及危险路径，不改 ACL 或杀无关进程。

## 3. 本次必须补齐的实现差距

以下是 2026-10-13 在此 release checkout 中复核的实际代码状态，不是已经完成的 Windows 功能。所有者若在 Windows 本机已有后续聚焦改动，先以同步后的源码核对，保留有效实现并复验，不按旧清单把它退回重写：

- `windows_portable_setup.cs` 仍硬编码四项模型，给 tag 重新算 hash ID；部分测试也断言四项。必须从共用目录生成十一项，使用真实 canonical stable ID。
- `Provision` 仍调用旧 `local-models setup`／`--install-runtime`，做 RAM 预检并读旧报告。必须接入新的 native `local-models download` JSONL 下载桥接，不能只把旧包装器重新编译。
- `CheckedListBox` 已有列表滚动能力，但窗口 content 仍整页 `AutoScroll=true`。必须只让模型区域滚动，品牌、目录选择／预览、状态、进度、操作按钮保持可见。
- `UserPath.PlanAdd` 目前仅追加 bin，未检查外部同名命令。追加成功不等于裸命令解析到 release；需补齐冲突检查、可理解的结果和保护措施。
- portable builder 当前只构建候选、绑定已验收 native 输入并运行 `--verify`，没有等价 Windows GUI acceptance controller、`--export-build` 或 `--cleanup-build`。须增加聚焦的 Windows 证据绑定、安全导出／替换及清理入口和测试；不能编造 Mac 参数或把 builder 成功当作 GUI 验收通过。

阅读 `build_macos_setup.py` 的 `models()`、Mac 的下载桥接和验收绑定可作为已落实共通需求的参考，但不要在 Windows 调用 Swift/AppKit、复制 Mac 系统路径、Mac 报告或 Mac GUI 例外。

### 十一模型与同 Web 排序

以当前 `local_model_catalog.py` 和 `local_model_downloads._catalog_specs()` 为权威，排序为 `parameters_b` 升序，与 `frontend/src/LocalModels.tsx` 一致。以下是当前快照；如同步内容不符，先核对来源，不自行扩目录。不要按名称数字、下载 GB、字母或 MoE 活跃参数排序。

| 顺序 | 名称 | 总参数 B | Ollama tag | stable ID |
| --- | --- | ---: | --- | --- |
| 1 | Qwen 3.5 4B | 4 | `qwen3.5:4b` | `local-ce16d112f076` |
| 2 | Gemma 4 E2B | 5.1 | `gemma4:e2b-it-q4_K_M` | `local-gemma4-e2b` |
| 3 | Gemma 4 E4B | 8 | `gemma4:e4b-it-q4_K_M` | `local-gemma4-e4b` |
| 4 | Qwen 3.5 9B | 9 | `qwen3.5:9b` | `local-888f03bdc663` |
| 5 | Gemma 4 12B | 11.95 | `gemma4:12b-it-q4_K_M` | `local-gemma4-12b` |
| 6 | Gemma 4 26B-A4B | 25.2 | `gemma4:26b-a4b-it-q4_K_M` | `local-gemma4-26b-a4b` |
| 7 | Qwen 3.8 27B | 27 | `qwen3.8:27b` | `local-ed7293edc50a` |
| 8 | Muse Glimmer 30B | 30 | `muse-glimmer:30b-q4_K_M` | `local-f4d9ad83e73c` |
| 9 | Gemma 4 31B | 30.7 | `gemma4:31b-it-q4_K_M` | `local-gemma4-31b` |
| 10 | Nemotron 3 Nano Omni 30B-A3B | 31 | `nemotron3:33b-q4_K_M` | `local-nemotron3-nano-omni` |
| 11 | Qwen 3.6 35B-A3B | 35 | `qwen3.6:35b-a3b-q4_K_M` | `local-qwen36-35b-a3b` |

由共用源生成并嵌入模型配置，将 source/config 哈希加入候选绑定。显示共用名称、总参数及准确标注的估算下载量；不要手写第二份不同目录或把新增七项 ID 都改成 hash ID。首次所有选项不勾选，可多选。模型列表有真实可拖动的垂直 thumb；本轮若仍需修改旧四项菜单／布局，针对该变化确认能访问首尾项且不遮核心控件，不扩展为所有窗口尺寸／DPI 组合的重复测试。

### 随安装自动下载的逻辑

选一个或多个模型：核心安装完成后，由**本次已安装 native 程序**自动下载全部所选模型到指定 Data/models；不是只生成待办命令，不依赖构建 Python。没选：不下载、不新建模型 profile，用户以后可在 Web 的 Models 页面安装。下载本身不切换 provider、不设为当前模型、不启动推理；保留已有 profiles、默认模型和数据。

先核对 `src/liquidbiopsy_agent/local_setup.py`、`local_model_downloads.py`、`agent/local_models.py` 和 `tests/test_local_model_installer_download.py`。当前真实 CLI 模板如下；变量和 child environment 必须从核验过的安装路径／launcher 构造，令 config root 指向同一 Data，临时缓存指向同一 Temp，不能指向开发者配置：

```powershell
# $InstalledNative = 本次核验过的已安装 native liquid-agent.exe 绝对路径
# $ModelsDir = 本次安装容器下 Data\models 的绝对路径（不是 Data\models\ollama）
# $SelectedTags = 安装器中勾选的 canonical tags；无选择时不运行这些命令。
$ModelDownloadArgs = @('local-models', 'download', '--models-dir', $ModelsDir)
foreach ($SelectedTag in $SelectedTags) {
  $ModelDownloadArgs += @('--model', $SelectedTag)
}
& $InstalledNative @ModelDownloadArgs --dry-run
# 安装器逐行解析 JSONL plan，核对整组所选模型均 eligible，不能只看退出码。
# 正式用户安装且全部预检通过时，由安装器自动继续：
& $InstalledNative @ModelDownloadArgs --yes
```

这是产品调用契约，不是要求验收者无条件下载十一份真实大模型。`download` 不接受旧 `--install-runtime` 等 setup 参数。一次传完整选择集合，不能逐个预检导致累计磁盘计算错误。

- plan 的 `operation=download_only`，只检查受支持平台、受管 runtime/store 身份及累计可用磁盘；没有 RAM 下载准入。当前 required free 为缺失模型估算权重总和的 1.2 倍加 6 GiB；全部已注册时为 0。以桥接真实 plan 为准，不在 C# 另算一套。
- dry-run 即使含不 eligible 项也可能 exit 0，必须解析每项及 plan。dry-run 不写配置、不安装 runtime、不获取权重、不启动推理；`memory_admission_performed=false`、`inference_started=false`。
- 正式 `--yes` 解析 JSONL `plan`、`progress`、`result`，展示模型和下载进度；成功需对应 stable ID 确实注册，不能仅凭 child 启动或 JSONL 有输出显示成功。已有 canonical ID 跳过，保留原 metadata。
- result 区分 installed／failed／skipped；失败或取消说明核心程序已安装和各模型实际状态，保留部分下载用于重试，不删除旧模型／Data。生产桥接不能启用 fixture 模拟下载或推理绕过。
- 内存检查属于用户之后明确选择推理模型时；不要恢复旧 RAM 过滤、把七个可下载模型从安装菜单隐藏或下载后自动跑推理／云生成。

## 4. 同步检查、输入与工具准备

从 Windows 本机仓库根目录开始，先运行只读检查：

```powershell
git status --short --branch
git remote -v
git rev-parse HEAD
git ls-files scripts/release
```

确认 origin 为私有 `LCRC-AI/liquid-agent-release`；已有 GitHub CLI 时可只读运行 `gh repo view LCRC-AI/liquid-agent-release --json isPrivate,visibility`。记录提交和已有 dirty 改动，保护用户工作，不强制 reset／覆盖同步。

完整阅读本文件、共享 GUI 要求、`scripts/release/README.md`、当前 portable 源码及 builder、`build_windows_setup.py` 的 accepted-input 校验、`build_native.py`、`build_macos.py`、`release_gate.py`、`release_paths.py`、`build_windows_distribution.py`、`cleanup_release_build.py`、`compiler_output.py`、`windows_crt.py` 和实际 Windows kit 脚本。`build_macos.py` 提供跨平台函数，不是让 Windows 编译 Mac 包。对实际命令先核对 `--help`；缺脚本或新旧契约不一致不能降低门槛拼凑。

按本轮实际包装改动读取并选择相关测试；已有参考包括 `test_windows_portable_setup.py`、`test_windows_setup.py`、`test_windows_uninstall_cleanup.py`、`test_windows_distribution.py`、`test_windows_crt.py`、`test_packaged_runtime.py`、`test_packaged_hf_runtime.py`、`test_release_kit.py`、`test_release_paths.py`、`test_release_cleanup.py`、`test_release_gitignore.py`、`test_local_model_presets.py`、`test_local_model_installer_download.py` 和 `test_managed_install_lifecycle.py`（均在 `tests/`）。修改旧四项／RAM 逻辑时，修正对应断言并补必要安全／失败场景，不重跑无关业务套件。fixture 不能代替报告中声称的真实 Windows 成品实测。POSIX 文件权限断言不等于 Windows 私密性；本轮若涉及凭据打包／平台适配，针对原生凭据库／ACL 和原子写入验证，不能简单跳过安全项来取得绿灯。

Gemini／具名密钥业务已在开发版本测试，不再默认运行 `test_gemini_backend.py`、`test_named_api_keys.py`、`test_llm.py`、`test_cli_llm_config.py` 或完整 `npm --prefix frontend run smoke:gemini`。只有打包导入、资源／平台适配或本机 smoke 出现相关问题时，选取必要的聚焦测试，检查退出码并保存本轮报告到项目外。该 npm smoke 使用路由 fixture 和 headless Chromium，不是 installed native、真实默认浏览器关闭或云端访问证明。所需测试仍用隔离合成配置／vault；不注入真实 API 凭据，不把 `LIQUID_AGENT_VAULT_KEY` override 或 mock transport 编译成产品默认。

门户要求所有者批准的 release checkout 或完整原样快照，默认项目同级 `liquid-agent-wiki`，以下四个原件必须存在并核对前后哈希：

```text
docs/release-terms.md
docs/getting-started/installation.md
frontend/src/LiquidPortal.tsx
mkdocs.yml
```

缺原件先取得正确来源／访问权限，以 `--portal-path` 指向它。不要猜仓库、编造协议、放空文件、跳过哈希或复制 development 门户；原件和受保护功能不能改。

原生 Windows x64 上准备独立 CPython 3.12、MSVC C++ 与 Windows SDK、构建 Node/npm、Git、Pillow、系统 .NET Framework C# compiler。优先复用合适工具，否则从官方渠道下载并核对来源／架构／许可。当前 Nuitka 使用 `--msvc=latest`，不是随意换 MinGW；参考 [MSVC 官方说明](https://learn.microsoft.com/en-us/cpp/overview/acquire-msvc?view=msvc-170) 和 [Nuitka 官方手册](https://nuitka.net/user-documentation/user-manual.html)。Node 22 是现有 CI 基线，记录实际版本，不为此盲目更新全部依赖。

不要打包 Codex 桌面应用内部 Python／Node／专有运行时，不覆盖系统 Python。Python 3.12 是脚本契约，亦用于 `hashlib.file_digest`／`Path.is_junction` 等校验；旧系统 Python 不能靠删校验支持。公共工具默认放项目外 `$env:USERPROFILE\.local\share\lcrc-release-tools`，构建默认在路径哈希隔离的 `.cache\lcrc-release-build`。自定义 `LCRC_RELEASE_TOOLS_DIR`／`LCRC_RELEASE_WORK_DIR` 必须是项目外独立普通目录，不经 junction／链接，不为 workspace、用户主目录、磁盘根或交付目录及其父目录。

原子导出涉及的 final、staging、receipts、替换历史须在同一卷，repo 在 D 而 cache 在 C 时预先设置合适的独立同卷 work 目录。只用本地编译缓存，禁止私有源码远程缓存／上传；为本轮 pip/npm/Nuitka/临时下载设置独立 cache 并记录所有权，避免之后清空共享缓存。

准备变量模板（每条外部命令均检查 `$LASTEXITCODE`）：

```powershell
$ErrorActionPreference = 'Stop'
$env:PYTHONDONTWRITEBYTECODE = '1'
py -3.12 -c "import platform,struct,sys; print(sys.executable,sys.version,platform.machine(),struct.calcsize('P')*8)"
if ($LASTEXITCODE -ne 0) { throw 'No verified native Python 3.12' }
$ReleaseTarget = 'windows-x64'
$ReleaseTools = (py -3.12 -c "import sys; sys.path.insert(0,'scripts/release'); from release_paths import build_tool_root; print(build_tool_root())").Trim()
if ($LASTEXITCODE -ne 0) { throw 'Tool path validation failed' }
$ReleaseVenv = Join-Path $ReleaseTools "python\$ReleaseTarget\venv"
# 已存在时先验证普通祖先、venv 身份／架构和 pyvenv.cfg；不覆盖用户环境。
# 不存在时才：py -3.12 -m venv $ReleaseVenv，并检查退出码。
$ReleasePython = Join-Path $ReleaseVenv 'Scripts\python.exe'
& $ReleasePython -c "import sys,struct; sys.path.insert(0,'scripts/release'); from build_native import native_platform; print(native_platform()); assert sys.version_info[:2] == (3,12); assert struct.calcsize('P') == 8; assert native_platform() == sys.argv[1]" $ReleaseTarget
if ($LASTEXITCODE -ne 0) { throw 'Release interpreter validation failed' }
$ReleaseWork = (& $ReleasePython -c "import sys; sys.path.insert(0,'scripts/release'); from release_paths import build_work_root; print(build_work_root())").Trim()
if ($LASTEXITCODE -ne 0) { throw 'Work path validation failed' }
$ReleaseVersion = (& $ReleasePython -c "import sys; sys.path.insert(0,'scripts/release'); from build_macos import release_version; print(release_version())").Trim()
if ($LASTEXITCODE -ne 0) { throw 'Version resolution failed' }
```

不要把 `requirements-macos-arm64.lock` 称为 Windows 锁。第一轮可参考已审阅的 `macos-arm64-constraints.txt` 兼容基线，Windows 上实际解析并记录完整锁；Mac wheel 验收不证明 Windows 可用：

```powershell
& $ReleasePython -m pip install --no-cache-dir -c scripts/release/macos-arm64-constraints.txt '.[web,docs,ml,assay-tables,tools,skills,local]' Nuitka ordered-set zstandard pip-licenses pytest Pillow
if ($LASTEXITCODE -ne 0) { throw 'Inspect native wheel availability and constraints' }
& $ReleasePython -m pip check
if ($LASTEXITCODE -ne 0) { throw 'Dependency consistency failed' }
$env:LIQUID_AGENT_PYTHON = $ReleasePython
npm --prefix frontend ci
if ($LASTEXITCODE -ne 0) { throw 'npm ci failed' }
npm --prefix frontend run build
if ($LASTEXITCODE -ne 0) { throw 'Production frontend/documentation build failed' }
if (-not (Test-Path frontend/dist/index.html -PathType Leaf) -or -not (Test-Path frontend/dist/docs/index.html -PathType Leaf)) { throw 'Missing complete production Web/docs' }
```

不能只跑 Vite／跳过文档或交付 dev server。不兼容 wheel 作聚焦打包调整并记录，不能移除现有功能或忽略 pip check。Windows 按既有 marker 排除 PyRanges，不强装不适用的 speedups/blood-models extras；重复构建使用已验收的 Windows 锁，不每次解析 latest。

公共 `@openai/codex` 运行时须为固定记录版本、`x86_64-pc-windows-msvc`，包含 `bin/codex.exe`、`bin/codex-code-mode-host.exe`、`codex-path/rg.exe`、`codex-package.json` 和原始相对结构／PE 架构。原始 LICENSE/NOTICE 及 ripgrep、PCRE2、附带 shell 通知须真实；`TOOLS-runtime-notices.json` schema 1、target/version、upstream binary 和 notices 的实际哈希符合 `verify_tool_notices`。不能复制桌面 app 私有文件或 Mac 二进制／哈希。

单独审核 CPython、DLL、wheel 原生依赖及许可，保留真实原件。PBS 输入用匹配 archive／官方哈希与 `collect_python_native_notices.py`，非 PBS 不能伪造 PBS 记录。pip-licenses 不等于完整许可审查。MSVC CRT 至少符合实际工具链；经审阅归一化仅替换组装副本的 `vcruntime140.dll`／`vcruntime140_1.dll`，需成对传 `--windows-crt-dir`／`--windows-crt-evidence` 并提供对应 native notices，严格核对独立批准来源、AMD64、版本、编译所有权和哈希。不改原 entry.dist、报告或 wheel 私有 CRT，不能任意自写清单冒充批准来源；必要许可缺项应报告阻塞。

## 5. 新编译 native，形成私有已验收输入

先完成源码调整和相关测试。下列为**当前已有** native 命令；路径必须经普通祖先／卷／所有权检查，并使用本轮新目录。先另设 `$ReleaseInputRoot` 为项目外独立 staging 根，与整个 WORK、tools、private build 及最终交付树互不嵌套，并满足所需同卷约束；例如已核验的 `lcrc-release-staging` 专用兄弟树，而不是 WORK 内的子目录。业务上虽称“私有包装输入”，`--output-dir` 仍受脚本的 public/work 分离校验，不能放进 `$ReleaseRun`：

```powershell
$ReleaseRun = Join-Path $ReleaseWork ('windows-rebuild-' + [Guid]::NewGuid().ToString('N'))
# $ReleaseInputRoot = 上述已核验的独立 staging 根，必须先设置，不用示例假路径。
$ReleaseNativeInput = Join-Path $ReleaseInputRoot ('windows-native-' + [Guid]::NewGuid().ToString('N'))
$ReleaseNativeBuild = Join-Path $ReleaseRun 'native-build'
$ReleaseCompileWork = Join-Path $ReleaseRun 'native-work'
# 下列变量由 Codex 设为已核验的本机原件绝对路径：
# $ReleaseCodexVendor, $ReleaseCodexNotices, $ReleaseNativeNotices, $ReleasePortal
& $ReleasePython scripts/release/build_native.py `
  --target $ReleaseTarget --version $ReleaseVersion `
  --work-dir $ReleaseCompileWork --build-dir $ReleaseNativeBuild `
  --output-dir $ReleaseNativeInput `
  --codex-vendor $ReleaseCodexVendor --codex-notices-dir $ReleaseCodexNotices `
  --native-notices-dir $ReleaseNativeNotices --portal-path $ReleasePortal --jobs 4
if ($LASTEXITCODE -ne 0) { throw 'Native build, acceptance, export or cleanup failed' }
```

需要已批准 CRT 时在同一命令加两个真实 CRT 参数。内存不足减少 jobs，不并发编译同一 work。`--compile-only`／`--assemble-only` 是诊断中间阶段，不能称为完成。

完整入口需通过 lazy-import 审计、资源／协议／许可证组装、compiled self-check、native 科学及完整 Web/CLI 验收、真实解压安装、同版本重装、安装后入口完整验收、卸载和数据保留，然后导出临时 ZIP／Install.cmd／INSTALL.md 并执行原生 build/compiler 清理。这里的外部私有 `native-input` 不是公开最终交付，也不能嵌入旧包。

从本轮实际生成的 distribution receipt、`cleanup-receipt.json` 和 accepted records 解析路径，按 platform/version/release_id/destination/native/ZIP SHA 验证唯一匹配；不要猜历史时间戳目录或取“最近一份”作为证据。`build_native.py` 最后的成功文本不是可直接当 JSON 解析的 receipt。核对 native cleanup `completed`、真实 records 位置及 `compiler-cleanup.json` 的 `removed`；任何清理失败或 skipped 残留先查明。

保留脚本现有短临时路径、普通祖先／后代、目录实体身份和有限重试保护。仅允许已有明确 Win32 错误集合内的 bounded retry；未知文件、reparse、哈希／身份变化不能强删、修改权限或跳过验收。跨版本升级／回滚需两份不同的真实已验收 native；同版本重装或 fixture 不得冒充。

## 6. 构建图形候选与安全发布入口

先确认 D 盘与 .NET Framework `csc.exe` 可用。交接时 portable builder 要求 build-dir 为**新的、不存在的项目外 D 盘普通目录**，且只支持 Windows x64。这是构建限制，不是让用户必须把产品装到 D 盘；缺 D 时报告具体限制，不伪造盘符。若实施必要的最小跨卷／盘符兼容调整，必须保持专用路径、同卷原子替换和所有权保护并补充测试。

当前 builder 的真实参数只有以下四项，没有 Mac 的 export/cleanup 参数：

```powershell
# $ReleaseReceipt = 本轮 native-input 对应的已核验 distribution receipt 文件
# $ReleaseAcceptedRecords = 本轮 cleanup 指向的已核验 accepted records 目录
$ReleaseGuiBuild = Join-Path $ReleaseRun 'setup-candidate'
& $ReleasePython scripts/release/build_windows_portable_setup.py `
  --public-dir $ReleaseNativeInput --distribution-receipt $ReleaseReceipt `
  --accepted-records $ReleaseAcceptedRecords --build-dir $ReleaseGuiBuild
if ($LASTEXITCODE -ne 0) { throw 'Private GUI candidate failed' }
```

其 `setup-build.json`／`setup-accepted-input-binding.json` 与 `--verify` 仅证明候选构建和嵌入输入，不是 GUI release。新增 Windows 验收／export／cleanup 控制器或等价可复用入口应具备：

- 绑定实际 EXE、嵌入 ZIP、native、版本/build ID、源码树／编译输入、C# GUI/launcher 源码与生成配置、共用模型目录、Logo/wordmark/ICO、编译器及 native accepted records／receipts 的真实哈希。将 13 October Gemini／具名密钥源码与最新生产 Web／文档的输入，以及本轮实际执行的源测试和 installed 技术检查报告绑定到候选；不为此重新跑完整业务套件。旧 Mac／Windows 报告或旧 compiled source tree 不能证明新更新已进入此 EXE。
- 从本轮同一个 EXE 生成新鲜 installed runtime、GUI、浏览器／CLI、安装事务、数据保留／清除和清理证据，拒绝旧报告、异候选、哈希变化、缺 gate 或手写 passed。生产入口不能启用测试故障／fixture 绕过。
- 所有隔离验收安装、服务、临时目录及 PATH 修改已清理／恢复，记录真实 cleanup。只有各 gate 通过且绑定不变，才允许生成两文件交付。
- 安全导出采用同卷 staging 与核验过的原子替换。已存在旧交付须先核对 receipt、文件清单／哈希、目录身份及所有权，保留可恢复副本至新交付复核成功；失败恢复旧交付。未知文件或改动不认领、不覆盖。
- 对新 exporter/controller/cleanup 补充失败、异绑定、重复运行、旧交付保护和安全清理测试，记录真实 CLI／参数供后续重打包复用。不要靠手工拷贝候选和伪造验收记录交付。

## 7. 最新最小技术验收与针对性回归

按第 1 节所有者最新边界执行，不把下面的条件性检查升级为每轮全量业务测试。界面能够打开即满足本轮额外人工功能 smoke；正常 native 构建／export 所需的技术验收、来源绑定及清理仍如实完成。Mac 成绩或 fixture 不能冒充报告中声称的 Windows 实测；未运行项明确未测，不手写通过。

1. 从实际候选 EXE 打开安装器，确认正常呈现；在隔离合成安装中确认打包的 Web 工作区能打开、生产资源／文档存在、native／CLI 入口可启动，且不依赖开发 Python／Node／Conda。使用空闲 loopback 端口，不碰 8765，不运行额外科学业务流程。实际检查与脚本自动完成的技术 gates 分开记录。
2. 通过候选配置／资源及必要的只读元数据核对更新没有漏包：包含当前 Gemini 目录／具名密钥管理界面，整体 GPT-6 Luna 默认保持，十一项本地模型目录、排序和下载桥接匹配共用源。不要求重做密钥新增／编辑／删除／迁移、所有 provider 切换和对话连续性业务，也不要求全部窗口尺寸／语言／DPI 组合；界面打开或元数据检查不等于真实 API 可用。
3. **仅当本轮改动模型菜单或 native 下载桥接，或发现安装问题时**，对受影响身份、模型路径、整组累计磁盘 dry-run、无 RAM 下载准入、已注册跳过／metadata 保持及无选择无下载做聚焦检查；JSONL 进度／失败／取消和注册保护可用隔离 fixture 验证。默认不下载任何真实模型权重、不启动推理。若确认新更新造成模型安装逻辑故障且必须实下载才能定位，先说明必要性与限定范围，不主动下载整组模型；真实下载／推理未做就明确未测，fixture 不冒充真实权重成功。
4. **仅当修改 launcher、PATH 或浏览器生命周期，或对应 smoke 失败时**，补受影响的交互 CLI、双页面自然退出、空闲／占用端口、Data/Temp 路径及命令解析检查；不要因为业务型号更新而重复整套。若验证持久 PATH，只写 `HKCU\Environment\Path`，保留类型、表达式、顺序、并发变化及 alias/function/Conda；不改 HKLM。改外部命令优先级需用户明确同意，不能沿用 Mac 单次授权。记录／恢复本轮实际修改；headless／shutdown API 不冒充真实浏览器，绝对路径不冒充裸命令，--help 不冒充交互 CLI。
5. **仅当修改安装事务、升级／卸载或导出清理逻辑，或存在相关问题时**，补对应初装／重装、Data/Temp 保留、失败恢复、普通／彻底卸载和危险路径／junction／未知文件／根身份／运行中保护；保留既有两种 Windows 卸载能力，不因此每次重跑全部业务或跨版本矩阵。任何测试都只能使用自有合成父目录，不认领真实 `D:\LIQUID-Agent`，不制造 schema 1 自动迁移，不删除外部配置或凭据库、不擅自创建系统账户。无论是否追加回归，本轮测试安装／数据／PATH 项均须恢复或安全移除。
6. 现有维护入口 `--verify`、`--list-models`、`--validate-models TAG…`、`--validate-parent <parent>`、`--install <parent> [--no-path] [--model TAG]`、`--uninstall <parent> [--no-path] [--purge-data]` 只用于必要的受控技术检查，先核对真实契约。`--purge-data` 仅卸载有效，`--no-path` 不代替声称已完成的 PATH 实测。新增／修改的 exporter/controller 仍须有对应安全保护和真实当前候选记录，不能把编译成功当完整 native acceptance。

记录实际 Windows／CPU、工具和依赖锁、UI 打开及技术 gates、只因包装变更追加的检查与未测范围；不主动扩大到其他系统、ARM64、付费／真实 API、患者任务或本地权重下载。真实云调用、模型权限／计费／性能，以及本轮没有触及的业务逻辑，明确未复测。

## 8. 验收后替换、更新说明和彻底清理本轮中间物

只有本次 EXE 全部验收通过且清理证据完整，才替换正式 `windows-x64-setup` 的旧包。更新英文 `INSTALL.md`：实际 Windows/CPU 兼容范围、未签名提示、双击 EXE、目录布局、无 Python/Node 要求、模型选择／自动下载与后续 Web 安装、命令与 PATH 冲突处理、默认浏览器退出、重装保留数据、普通／彻底卸载差异、无旧数据自动迁移、真实 EXE SHA-256及未验证限制。补充 Web 的四款 Gemini 和 Manage keys 使用入口、每家一个显式默认、删除默认不会自动换账号、旧单密钥迁移和整体默认未改变；这些是应用内设置，不是安装器必填项，不写合成或真实 token、不宣称存储验证了云端访问。必要时聚焦更新 release README 和本文件的已实现入口；不另写一份平行 Windows 任务文档，不改门户。

清理分阶段执行，每次先有明确路径、普通祖先／后代、实体身份、文件清单／哈希和所有权证据：

1. 复核最终两文件与本轮 accepted candidate／export receipt 一致。只保留小型构建、许可、验收、所有权、替换及清理记录在项目外 records；不得把大型副本换名搬走来声称“已清理”。
2. 清理本轮私有 native-input 三件套、解压载荷、重复 ZIP/EXE、C# 临时源码／stub／ICO、候选和失败 build、临时 downloads/staging/backup、测试数据与服务。确认 native build cleanup `completed`、compiler cleanup `removed`，移除自有 `entry.build`／`entry.dist` 和对应 ownership。保留小型绑定证据后再删除必需输入，不能提前破坏后续验证。
3. 新交付复核成功后，删除确认为本项目所有的旧 **Windows** GUI EXE、旧 ZIP／Install.cmd 三件套及旧命令交付文件夹；未知或用户改过的文件先报告，不因名字相似强删。历史记录保留必要小型证据即可；此项不授权卸载真实用户安装，不删除 macOS/Linux 包。
4. 清理本轮独立 pip/npm/Nuitka/compiler cache、临时目录及已核验可丢弃的 bytecode／pytest cache。已有 frontend/node_modules、dist/site、开发 venv、共享公共工具和其他任务缓存非本轮所有则保留并说明；不运行全局 cache purge、递归删 workspace/work 根、主目录或磁盘根。
5. 自有 `.pytest_cache` 清理要保留可恢复 inventory／身份检查，特别其中 `.gitignore` 可能改变后续 Git ignore 结果：先删除其他已核验内容，最后删自有 ignore 文件；失败不靠降低 ownership/ignore 检查强删。tracked 的 SOURCES 等机械构建变化仅在确认本轮生成且无用户重叠时精确恢复，不使用 `git checkout --` 或强制 reset。
6. 完成所有合成测试安装卸载、PATH／终端／浏览器配置恢复，停止自己拥有的进程，保持 8765 与用户服务／数据不变；报告实际清理状态和无法安全清理的确切残留。失败现场只保留必要定位证据，不宣布完成。

最后核对当前目录、哈希和 Git 排除（外部命令检查退出码；ignore 命中预期返回 0）：

```powershell
$ReleasePublic = Join-Path (Get-Location).Path "release-artifacts\v$ReleaseVersion\windows-x64-setup"
$ReleaseExpected = @("LIQUID-Agent-$ReleaseVersion.exe", 'INSTALL.md') | Sort-Object
$ReleaseItems = @(Get-ChildItem -LiteralPath $ReleasePublic -Force)
$ReleaseActual = @($ReleaseItems | ForEach-Object { $_.Name } | Sort-Object)
if ($ReleaseItems.Count -ne 2 -or @($ReleaseItems | Where-Object { $_.PSIsContainer -or ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) }).Count -ne 0 -or (Compare-Object $ReleaseExpected $ReleaseActual)) { throw 'Final GUI delivery must contain exactly two ordinary files' }
Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $ReleasePublic "LIQUID-Agent-$ReleaseVersion.exe")
git check-ignore -v -- $ReleasePublic
git ls-files release-artifacts
git diff --check
git status --short --branch
```

`git ls-files release-artifacts` 必须无输出；检查其他位置也未误跟踪安装包、凭证、数据或工具。本说明、源码、测试和打包调整须可随 private 仓库同步，不应被 ignore。不要额外生成第三个交付文件。

最后向所有者报告新版两文件的绝对路径、EXE SHA-256、实际源码 HEAD／compiled input 绑定、实际平台／工具／依赖锁、本轮必需技术验收和许可结果，区分 UI 打开／installed smoke、包装问题的聚焦回归与未复测的业务；Gemini／具名密钥、Windows vault 或云生成没有实测就不宣称已通过。同时报告测试环境恢复、旧 Windows 包及中间缓存清理情况、保留的小型证据与已知限制。明确没有上传 Hugging Face 或推送 Git；如果必需 gate 未过，报告未完成而不是交付旧包或未测候选。
