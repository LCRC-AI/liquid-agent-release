# macOS 图形安装包制作任务交接

更新时间：2026-10-13。执行位置：原生 macOS Apple Silicon 发布电脑。

## 2026-10-13 本次重打包授权与来源

所有者在本次任务中另外明确授权：先重制并验收 macOS 完整安装包、更新现有
Windows 重制任务说明，最后才推送 private GitHub 源码。这不代表 scoped transfer
本身允许发布，也不授权 Hugging Face 上传、公证提交或门户修改。
当前小修复为四项 Gemini 模型/API 选择、按 provider 分开的命名 API 密钥库及
单一明确 default、旧密钥迁移、无需重复密钥弹窗的直接模型切换和 provider
箭头间距。重新编译当前 release native 与生产 Web/docs，不复用旧版程序字节。
保持 GPT-6 Luna 总体默认、十一项本地模型、会话连续性、隐私、Mac 安装行为及
资源/更新机制；不夹带未授权的大型科学或产品升级。
先核对共享构建 Python 的导入来源；确需源码测试时显式使用当前 `src`，正常安装构建
环境中的项目包并验证 native 编译取当前源码；旧 site-packages 不能代表新修复。
所有者最新要求收窄本轮额外测试：业务逻辑已在开发版本测试，本次以完整打包、
资源/导入及安装启动 smoke、界面能够打开为重点；不重复密钥 CRUD、迁移、
科学工作流、连续性或全部窗口尺寸测试。只对包装改动或发现的问题做必要聚焦回归。
默认不下载任何真实本地 LLM；只有确认新更新破坏模型安装逻辑、且必须实下载定位时，
才说明必要性和限定范围，不为菜单验收下载权重。不读真实凭证、不请求付费/真实生成。
这不允许省略正常 native 构建/export 所需的真实来源、哈希、技术验收及清理记录，
也不允许将未观察项标 true、伪造 passed 或拿旧报告证明新 native；如现有控制器
需要超出本边界的尚缺证据，报告契约差异和缺项，不自行改写门槛。此最新边界优先
于下文旧全量测试清单；没有完成的业务操作明确写未复测。
下文旧的四模型、`local-models setup` RAM 下载门槛、GUI 尚未实现和 Windows
目录/卸载段落仅是历史实现参考：以顶部 Mac 例外、十一项 download-only 要求
及当前 `build_macos_setup.py`/`accept_macos_setup.py` 的真实实现为准，不倒退重做。

## 所有者随后明确的 macOS 例外（优先于下文共用 Windows 要求）

本次 macOS 安装器固定安装到 `/Applications/LIQUID-Agent`，没有目录选择器。
外层安装文件夹与其中的 `LIQUID-Agent.app` 均使用原版品牌 Logo，并注册真实应用。
只提供 Install，不提供 Uninstall 或 Completely uninstall checkbox。退出程序后，
用户在 Finder 删除整个安装文件夹即可移除软件；这会连同 Data、Temp、设置和模型
一起删除，必须在说明中提醒先备份。保留完整 Web、交互 CLI、自动用户 PATH
和排除 8765 的自动 loopback 端口要求。

2026-10-11 所有者追加要求：图形安装器包含 Web 目前支持的全部 **11 项**
跨平台 Ollama 本地模型，默认全部未勾选；由共用 catalog 提供真实 ID、标签、
名称和容量估计，按 `parameters_b`（总参数量，而非 MoE 激活参数、名称中的
E2B/E4B 或下载文件大小）从小到大排列，与 Web Models 页面完全相同。十一行
使用可滚动区域，不能把下方 Install、进度和 Close 挤出小屏。此前四项菜单
要求由本条替代，其余 Mac 例外不变。可选预下载使用与 Web 相同的原生下载
管理器，只检查平台与磁盘，不加载模型或进行推理；真正选择模型进行推理时
再检查内存。不要用伪造容量、修改真实 profile 或启动私有 Web 服务绕过旧
CLI 的内存门槛。重新编译含下载入口的新 native，再做绑定到实际 DMG 的验收。
下文关于可选父目录及两种界面卸载的段落是 Windows 共用基线，不适用于这次 Mac。
新 Mac 实现为 `build_macos_setup.py`、`macos_setup.swift`、
`macos_install_engine.swift`、`macos_launcher.swift`，实际 DMG 与安装验收控制器为
`accept_macos_setup.py`。只有全部原生、已安装运行时、实际 GUI 与事务门槛通过后
才允许导出；成功后的新交付目录仍仅包含 DMG 和 INSTALL.md。

检测到已有非自有 `liquid-agent` 时，先保留原命令并明确提示；只有用户明确
选择让发布版优先，才能替换安装器自己的 PATH 块以调整新终端中的优先级。
不删除开发环境、不改 Conda 初始化、不取消用户 alias/function，也不把未知
动态 shell 配置当成已验收无冲突。拒绝或取消不伪称自动入口已完成。

所有者随后要求：新包完整验收、导出并核对之后，清理本次构建中已确认归属的
缓存和中间文件，将旧 `release-artifacts/v0.1.0/macos-arm64` 三文件套件整体
移除，只保留新 Mac 两文件交付目录。旧套件宜移到废纸篓便于恢复；不得把
该指令扩展为删除 Miniconda、开发源码、共享工具、Windows/Linux 包或真实用户数据。

交给该电脑上的 Codex 的当前任务指令（采用顶部 Mac 例外）：

> 请完整阅读 AGENTS.md、本文件和 GUI_INSTALLER_REQUIREMENTS.md，按本次已授权的 release 源码重新编译完整 native、生产 Web 和文档，再用现有 Mac GUI/engine/launcher 和 actual-DMG controller 构建及验收新版。英文品牌安装器固定安装到 /Applications/LIQUID-Agent，只提供 Install，不选择目录、不提供 Uninstall 或彻底卸载 checkbox；安装容器和应用都显示原始 Logo。十一项可选本地模型按与 Web 相同的总参数大小排序，默认不选，仅模型列表可上下拖动滚动；选中后由已安装 native 自动 download-only，检查平台和累计磁盘，不用 RAM 作为下载准入、不自动启动推理。容器内 Data/Temp 位于受管程序区外，更新保留它们，模型目录传 Data/models。保护外部同名命令，冲突时另获明确同意再调整自有用户 PATH；liquid-agent 打开空闲端口 Web，liquid-agent cli 保留 CLI，测试不用 8765。按所有者最新边界，以打包资源/导入、隔离安装启动和界面能够打开的 smoke 为重点，不重复开发版本已测的密钥/科学业务，也不扩展全尺寸、双页面或完整交互矩阵；只对修改过的安装/launcher 或发现的问题追加必要检查，不下载真实本地模型、不用真实密钥/付费 API。正常 native 构建/export 必需的来源、哈希、技术验收和清理证据须真实，不能伪造未测项。恢复测试修改并清理自有中间文件/缓存，只交付新版 DMG 和 INSTALL.md。本轮按所有者顺序完成 Mac 与现有 Windows 说明更新后才 push private Git；不上传 Hugging Face、不将二进制提交 Git、不修改门户。

> Mac 用户卸载只需退出程序并删除 /Applications/LIQUID-Agent 整个文件夹；这同时删除其中的 Data、Temp、模型和设置，说明中须提示先备份。验收清理仅允许删除本轮归属核验过的测试安装，并恢复本轮 PATH 配置；不得删除真实用户安装或数据。

## 历史共用方案与交付参考（顶部 Mac 例外优先）

以下是旧 Windows 共用方案的历史参考，不是当前 Mac 的目录/卸载要求。
当时重新制作 LIQUID-Agent 的 macOS 安装包，采用所有者已验收的 Windows
图形安装方式：安装器带品牌、目录选择、本地模型选择和安装进度，只提供
Install / Uninstall；安装后从终端启动 Web 或 CLI。
先完整阅读 [统一安装要求](GUI_INSTALLER_REQUIREMENTS.md)、本文件、
[现有发布说明](README.md) 和仓库根目录 `AGENTS.md`。
本文件是后续执行任务，不表示 macOS 新安装器已经制作或验收。

推荐成品：

```text
release-artifacts/v<VERSION>/macos-arm64-setup/
  LIQUID-Agent-<VERSION>-macos-arm64.dmg
  INSTALL.md
```

DMG 内包含 `LIQUID-Agent Installer <VERSION>.app` 和简短英文说明。用户打开 DMG，
双击安装器进入真正的图形界面，不需把运行时 app 拖到 Applications，
也不需在终端输入安装命令。外层只有上述两个普通文件；包内的完整运行时、
清单、许可证、协议和卸载支持不能为减少文件数而删除。
安装器名称和磁盘镜像名称含实际版本，架构明确为 `macos-arm64`。
当前脚本不支持 Mac Intel 或 universal；不得把 ARM64 包改名冒充兼容。

## 已批准的产品行为

- 默认使用英语；顶部呈现原版 LIQUID-Agent Logo 和专属字体字样。
  使用 `assets/images/liquid-agent-drop-logo-v3.png` 和
  `assets/images/liquid-agent-wordmark.png`，保留原图、透明度和比例。
  字样是已有品牌图片，不用普通字体替代，不向系统安装字体。
- 父目录默认建议 `$HOME/LIQUID-Agent-Install`，用户可选择其他可写的本地目录。
  该目录下只创建 `LIQUID-Agent`，预览它的 `Temp` 与 `Data` 子目录。
  布局与新版 Windows 一致；模型存储使用复数 `models`，受管运行器位于
  `LIQUID-Agent/Data/models/ollama`。安装不能回落到开发 venv 或旧数据目录。
- 界面仅有 `Install` 与 `Uninstall` 两个操作。
  新版安装器对同一父目录执行 Install 即替换已核验归属的旧版本。
  不显示独立 Update、Rollback、桌面快捷方式、加入 PATH 或 Web port 选项。
  不创建桌面、Dock 或 Applications 启动快捷方式，不提供安装后 Launch 按钮。
- 卸载专属 checkbox 为
  `Completely uninstall (delete Data, Temp, models and saved settings)`，默认未选；
  Install 隐藏/禁用并清除它。勾选删除包含全部 Data/Temp 的已确认安装容器，
  未选保留；显示永久删除说明即可，不增加额外重复确认流程。
- 可选本地模型默认为全不选；展示原生管理器的现有模型与下载/内存估算，
  支持多选，卸载时禁用模型选择。不得丢掉以前命令行安装中的模型选择能力。
- 自动配置当前用户终端 PATH；安装目录内的命令为
  `<parent>/LIQUID-Agent/bin/liquid-agent`。`liquid-agent` 打开 Web，
  `liquid-agent cli` 保留完整交互 CLI；启动时立即显示进度和最终 URL。
- Web 自动选择未占用的 loopback port，排除所有者保留的 `8765`。
  可复用已保存的可用端口；被占用时找备用端口，不能打开占用者的服务。
  浏览器最后一个 LIQUID-Agent 页面关闭后请求服务正常退出，Ctrl+C 可正常退出。
- 安装显示实际阶段和等待/下载进度；完成后显示结果，由用户手动关闭。
  本地模型下载失败时如实区分“程序已安装，模型未完成”，不能假报完整成功。
  普通卸载只移除核验归属的程序和自己的 PATH 配置，保留 Data、Temp、models 和用户成果。
  因此普通卸载后 `LIQUID-Agent/Data`、Temp 及容器根可以保留；说明清楚，
  不要求用户手动删除数据来完成卸载。

## 授权范围与保护边界

只从 private `LCRC-AI/liquid-agent-release` 发布仓库制作。
保持已审阅的 GPT 菜单、GPT-6 Luna 默认值、模型切换连续性、CLI、Web、
科学功能及服务商隐私协议；不引入 development 仓库未经批准的大规模升级。
不要求用户安装 Python、Node、npm、conda 或开发环境，不打包研究数据、
API 密钥、任务记忆、用户技能或模型权重，不复制 Codex 桌面应用的私有运行时。
不改系统 Python、`/etc` shell 配置，不使用 sudo 安装产品，不建立 LaunchAgent、
LaunchDaemon、登录项或后台常驻服务；运行器由用户启动的程序管理。

门户只读；保留早鸟 waitlist 和 usage agreement 的原件及全部功能。
必须取得经批准的同级 `liquid-agent-wiki` checkout 或完整原样快照，核对：

```text
docs/release-terms.md
docs/getting-started/installation.md
frontend/src/LiquidPortal.tsx
mkdocs.yml
```

不存在时取得正确来源后继续，不猜私有地址、不制造协议、不放空文件。
协议原样保留在运行时；以上四件记录前后 SHA-256。
不执行 Hugging Face / GitHub 上传，不提交二进制，不改变仓库可见性。
本任务也不授权上传 Apple 公证服务；已有明确单独授权才执行公证提交。

## 先核对实际源码和工具能力

```sh
git status --short --branch
git remote -v
git rev-parse HEAD
uname -s
uname -m
sw_vers
```

记录用户现有改动，不 reset、覆盖同步或清空共享缓存。
阅读以下真实源码：`package_macos.py`、`build_macos.py`、`build_cli_kit.py`、
`build_distribution.py`、`release_gate.py`、`finalize_release.py`、
`release_paths.py`、`cleanup_release_build.py`、`compiler_output.py`，以及
`scripts/release_acceptance.py`。Windows 的 `windows_portable_setup.cs`、
`windows_portable_launcher.cs` 和 `build_windows_portable_setup.py` 只作为
产品行为与安全事务的参考，不把 Windows PE/C# 编译结果移植成 Mac 安装器。

现有能力与缺口：

| 项目 | 当前实际状态 | 本任务要求 |
| --- | --- | --- |
| `package_macos.py` | 原生 ARM64 完整编译/验收，导出旧三件套 | 可复用 native 阶段，新增 GUI 包装/验收/导出 |
| `--with-app-installer` | 保留旧运行时 app ZIP/DMG | 不是新图形安装向导，不能作为新成品 |
| `build_cli_kit.py` | POSIX kit、版本归属/安装卸载、旧 shell launcher | 安装容器内嵌套 Temp/Data、自动 PATH、自动端口需实现 |
| `build_distribution.py` | 硬性旧三文件 contract | 新 `macos-arm64-setup` 两文件需独立受审 exporter |
| installed storage flags | 验收器 `--installed-user-data-dir` / `--installed-temp-dir` 仅支持 Windows | 先实现 POSIX 所有权校验，再接嵌套存储验收 |

不要编造现成 `--gui`、`--setup-dmg` 或 Mac 版 Windows 维护参数。
新参数须先实现、测试并由真实 `--help` 确认，再写入最终使用文档。
旧三件套目录与新的 `-setup` 目录分开，保留旧已验收原件及其 receipt。

## 实现图形安装器、引擎和启动器

优先使用原生 Swift/AppKit 独立安装器 `.app`，文件夹选择器和工作线程
不依赖系统 Python、Node、外部 GUI 包或网络安装工具。具体源码命名可由执行者
决定，须纳入发布仓库，保留可复现的 wrapper builder、资源绑定和测试。
安装器嵌入同一份已验收的完整 native payload；原生程序不是安装器本身。
DMG 挂载为只读也能安装；安装事务与日志位于选定 Temp 或受管独立临时位置。

安装容器为 `<parent>/LIQUID-Agent`；用户数据为其下 `Data`，临时文件为
其下 `Temp`，模型为 `Data/models/ollama`。现有环境变量支持显式数据/缓存
路径，不要求三个目录互为兄弟；仍须通过真实 native 和 POSIX validator 核对。
`Data`、`Temp` 必须在版本化受管 payload 外；只切换程序区和入口，不能把
整个安装容器移动到 backup 或用新 stage 替换。Temp 中的 stage、backup、
日志和事务锁在切换前后应保持同一受管实体，不跟随程序载荷一起删除。

安装前检查主机 ARM64、实际 macOS 兼容下限、可写父目录、可用空间和包哈希。
父目录必须是绝对、规范、当前用户可操作路径；拒绝危险目标、未知已有程序、
链接祖先、路径穿越、越界 archive 成员、受管程序区与 Data/Temp 重叠及只读/不可执行介质。
运行时合法内部相对符号链接按清单验证，不允许指向包外；不能一概删除原生库链接。
安装文件保留权限、原生 Mach-O 签名及必须的资源属性；不自动清除 quarantine。

事务要求：

1. 验证完整包、manifest、platform/build/native identity、所有文件/目录及资源。
2. 在容器内 Temp 的同一文件系统创建短唯一受管 staging，安全解包，执行已编译 self-check。
3. 旧安装必须绑定 product、nonce、根目录实体、版本、manifest、shim 和完整清单。
   发现活动程序、外来文件、被改文件或归属冲突时保留现场并拒绝替换。
4. 暂存并验证新程序与启动器后原子切换受管程序区；再配置当前用户 PATH，全部完成才报告成功。
   同版本重装不得复制套娃；进程锁和 rename 失败要有界重试并给出原始错误。
5. 切换/PATH 失败恢复核验过的旧程序和本次 shell 修改，保留可诊断日志。
   嵌套 Data/models 与 Temp 日志全程在程序区之外保留，不能靠删除用户文件完成恢复或卸载。
6. 普通卸载用相同归属规则，仅删除自己的程序和 PATH block；不删除用户 shell 配置文件。
   无旧安装的卸载显示明确结果；未知目录不能被认领为旧 LIQUID-Agent。

彻底卸载遵循统一要求：确认 receipt、安装容器实体与关闭状态后才删程序、
Data/Temp 和整个容器，移除完全匹配的 PATH block；绝不扩大到父目录或外部
store。逐步重新核验，拒绝根变化、链接逃逸、未知安装和占用，不绕过安全规则。
维护删除 flag 不能与 Install 同用；成功后不重建 Temp 或写入已删除日志目录，
没有日志时禁用 View log，并显示完成结果。

如实现从旧兄弟目录布局迁移，先核对旧 receipt、目录实体、文件和未运行状态。
迁移模型/凭证/任务时不得覆盖非空或冲突的目标 Data；完整迁移和 launcher 指向
通过校验后才撤去确定为空且仍归属该安装的旧目录。归属不明则保留现场并报告。
不支持的旧布局明确拒绝，不能按目录名称移动或合并用户数据。

POSIX launcher 保留 argv、stdin/stdout/stderr、退出码、信号、调用者 cwd 和相对路径。
显式命令、机器 JSON、help、版本/doctor 不混入默认 Web 的启动提示。
设置实际 `LIQUID_AGENT_RESOURCE_ROOT`、`LIQUID_AGENT_PACKAGED_ROOT`、
`LIQUID_AGENT_PACKAGED`、`LIQUID_AGENT_USER_DATA_DIR`、`LIQUIDBIOPSY_CONFIG_DIR`，
Temp 对应 `TMPDIR`、`MPLCONFIGDIR` 等缓存；Web 使用已有
`LIQUID_AGENT_EXIT_ON_PAGE_CLOSE=1` 协议，不新增不兼容浏览器关闭规则。
原生启动器在 loopback 探测、原生绑定竞争失败后有界重选；没有健康响应时不假报已打开。
浏览器打开失败需保留可用 URL 和可读错误，不能无限静默等待。

## 当前用户 PATH 的所有权与回退

默认自动加入选定 `LIQUID-Agent/bin`，不另装全局或共享 `~/.local/bin` shim。
只改当前用户实际使用的 zsh/bash 配置，采用 installation nonce 绑定的完整 block，
重复安装幂等，保持用户原有字节、换行、变量表达式、权限和无关项顺序。
空格、中文、单引号、`$`、反引号等路径必须作为数据正确引用，不用 `eval`。

zsh 区分 login 的 `.zprofile` 与 interactive 的 `.zshrc`，尊重真实 `ZDOTDIR`
和启动配置，不假定所有文件都在 HOME。Bash login 只读取优先顺序中的首个可读
`.bash_profile` / `.bash_login` / `.profile`，interactive non-login 读取 `.bashrc`；
不能创建高优先级文件遮蔽用户原有 profile。参见
[zsh 启动文件](https://zsh.sourceforge.io/Doc/Release/Files.html) 和
[Bash 启动文件](https://www.gnu.org/software/bash/manual/html_node/Bash-Startup-Files.html)。

配置文件须核对当前用户归属、普通文件身份及链接/硬链接风险；遵守只读和并发修改。
不 source 用户配置来猜设置，不执行未经核验的配置内容，不改 fish 等其他 shell 的语法。
无法安全配置时报告具体失败和完整命令路径，不能宣布自动 PATH 成功。
回退/卸载只移除字节完全匹配的自己 block，保留安装后的用户编辑；被改 block 保留并报告。
现有终端环境不能由子进程反向修改，完成页提醒新开终端；验收需实际新开 zsh/bash。
隔离测试可提供仅供测试的 no-PATH 维护方式，不把它放进产品界面。

## 本地模型沿用现有原生管理器

读取 `src/liquidbiopsy_agent/local_setup.py` 的目录与模型定义；当前目录包括
Qwen 3.5 4B、Qwen 3.5 9B、Qwen 3.8 27B、Muse Glimmer 30B，显示估算不是精确承诺。
不在 wrapper 中重新实现模型下载/注册，不使用 latest 替换已审阅版本或来源哈希。
当前受管 Ollama 固定 `v0.34.2`，Mac archive 及 SHA 已在源码中列出，执行时仍核对原件。
流程使用已编译 native 的真实 `local-models list` 与 `local-models setup`：

```text
local-models setup --models-dir <parent>/LIQUID-Agent/Data/models/ollama
  --model <chosen-tag> [--model <another-tag>] --dry-run
local-models setup --models-dir <same-store>
  --model <missing-tag> [--model <another-missing-tag>] --install-runtime --yes
```

这些是 native CLI 参数示意，执行时按 argv 数组传递，不能把带空格路径拼进 shell。
先 list 跳过已注册模型，再核对 dry-run 选择、RAM/磁盘资格、下载来源和受管 store。
成功后再次 list 核实注册身份；保留既有 runtime/profile，拒绝互相冲突的受管端口或 store。
不得触碰用户无关 `~/.ollama` 或系统 Ollama，不自动切换默认云模型。
未选模型时应可完全离线安装、CLI/Web 自检；选模型才进行已说明的联网下载。
网络失败、取消或空间不足要有界结束、保留可恢复成果和准确结果。

## 原生构建输入与可执行的现有入口

优先复用本机真实完整、已验收的 Mac native payload 与原始签名，不重跑科学分析
来证明纯 wrapper 变化。核对 archive/payload、native SHA、build ID、源码 fingerprint、
锁文件、licenses、前后门户记录和验收报告绑定；缺任何必需记录不能复用。
没有可验证 Mac 原件或需变更科学代码时，在 Mac 原生完整重编译/验收，不借用 Windows。
当前 Windows 源码目录与 D 盘 receipt 不是 Mac native 已验收证明。

构建 Python 使用独立可分发 CPython 3.12，工具放 workspace 外；以
`LCRC_RELEASE_TOOLS_DIR` / `LCRC_RELEASE_WORK_DIR` 选择独立目录。
先核对原生 `clang`、`swiftc`、`xcrun`、`codesign`、`hdiutil`、`otool`、`lipo`。
不覆盖系统 Python；公共 Codex 使用实际 `aarch64-apple-darwin` vendor 和原始通知，
不能复制桌面内部运行时。锁文件为 `requirements-macos-arm64.lock`，构建前 `pip check`。
Nuitka lazy-import 审计、RNA/ML 科学 stack、生产 Web/docs、字体、K-Dense 及 native
解释器/库/Codex/npm 原始许可证必须保留；pip metadata 不代替 native 许可审阅。

以下命令只用当前已存在的参数，运行前准备真实 Python/npm/vendor/门户路径：

```sh
RELEASE_TOOLS="${LCRC_RELEASE_TOOLS_DIR:-$HOME/.local/share/lcrc-release-tools}"
RELEASE_PYTHON="$RELEASE_TOOLS/python/macos-arm64/venv/bin/python"
"$RELEASE_PYTHON" scripts/release/package_macos.py --help
"$RELEASE_PYTHON" scripts/release/build_macos.py --help
"$RELEASE_PYTHON" scripts/release/build_cli_kit.py --help
"$RELEASE_PYTHON" -m pip check
```

独立 native 候选路径先填入实际外部目录，再调用低层入口，避免旧高层成功清理掉
新 wrapper 仍要绑定的 payload；`--no-app-archives` 仅取消旧 app ZIP/DMG：

```sh
: "${RELEASE_NATIVE_BUILD:?Set a dedicated external native build directory}"
: "${RELEASE_CODEX_VENDOR:?Set the reviewed public Mac arm64 vendor}"
: "${RELEASE_PORTAL:?Set the approved release portal checkout}"
"$RELEASE_PYTHON" scripts/release/build_macos.py \
  --output-dir "$RELEASE_NATIVE_BUILD" --jobs 4 --no-app-archives \
  --codex-vendor "$RELEASE_CODEX_VENDOR" --portal-path "$RELEASE_PORTAL"
"$RELEASE_PYTHON" scripts/release_acceptance.py \
  --app "$RELEASE_NATIVE_BUILD/LIQUID-Agent.app" \
  --report "$RELEASE_NATIVE_BUILD/build-reports/app-acceptance.json"
```

上面得到的是 native 候选和 native 验收，尚未得到 GUI 安装成品。
可用 `--compile-only` / `--assemble-only` 恢复长编译，但必须保持同一编译输入绑定。
`package_macos.py` 仍是旧流程，正常入口会验收、导出旧 kit 并清理；新任务需为
GUI 新增独立入口/延迟清理及签名后绑定机制，不能篡改旧 receipt 假装已经集成。
新 GUI builder 和 CLI 参数实现并审阅后，再给出真实的一条打包命令。

## 签名、DMG 与 Gatekeeper

新 installer app、launcher 及所含 native 代码全部核对架构、动态依赖和签名。
检查所有 Mach-O 的最小 macOS 版本、非系统绝对依赖与 RPATH，不能依赖开发 venv。
最低要求取完整 native+wrapper 依赖的最大值，记录真实已测 OS，不许只看主程序头。

默认无账户凭证时按真实 ad-hoc 状态交付并说明限制；ad-hoc 不是 Developer ID，
不等于下载后 Gatekeeper 无提示可用。已有获批 Developer ID 可以本地签名，
但当前 `build_macos.py --sign-identity` 不执行公证，也未完成新 wrapper hardened
runtime 集成；要实现并验证所需签名选项、时间戳和最少 entitlements，不一键放开。
Apple 公证要求合适的 Developer ID、hardened runtime 及安全时间戳，
可用 `notarytool`/`stapler`；见
[Apple 公证说明](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution)。
只有单独获得上传授权且凭证可用才提交，保留提交结果、日志、staple/validation 证据。
签名/公证改变字节时分别记录原始 native 与签名后 native SHA，最终签名后重跑绑定验收。

DMG 用受管 staging 创建，`hdiutil verify` 后挂载并从实际 installer app 验收；
不把工作目录 app 已启动当作下载镜像已通过。保留正常 quarantine 检查，禁止
`xattr -dr com.apple.quarantine`、禁用 Gatekeeper、修改安全偏好或伪造 notarized 标志。
受阻时报告真实提示及 Apple 的逐应用批准说明，由用户执行系统安全批准：
[Apple 安全打开应用](https://support.apple.com/en-au/102445)。
在有条件时从独立 Mac/干净用户环境验收实际镜像，见
[Apple 分发打包与测试](https://developer.apple.com/documentation/xcode/packaging-mac-software-for-distribution)。

## 验收、导出与清理门槛

现有 `release_acceptance.py` 已实现 POSIX disposable-root/data/temp 所有权验证。
使用当前 `accept_macos_setup.py` 为本轮测试安装绑定 root 实体并调用 installed
storage flags，复验私有权限、嵌套布局、无真实凭证及清理保护；不能直接复制
Windows 命令或将用户已有安装认领为一次性 Mac 测试目录。
新 GUI/native/lifecycle 报告必须绑定同一个候选 archive、signed payload、launcher、
品牌资源、源码和构建环境；一次旧 passed 不可满足新包。

以下保留为既有完整技术验收/保护参考，不是要求每轮重做所有业务与交互矩阵。
本轮按顶部所有者最新边界执行 UI 打开 smoke 和正常构建/export 必需 gates，
其余只在相关包装逻辑变化或发现问题时针对性复验；记录实际范围，未观察项不冒充通过：

1. 实际 DMG 的英文 GUI 可用，Logo/专属字样正确；十一项模型默认不选且与
   Web 按总参数量排序一致；实际上下拖动滚动条，在小窗口下不遮 Install、进度和 Close。
   仅 Install；不出现目录选择、Uninstall 或彻底卸载 checkbox，也无
   PATH/port/shortcut/launch/update 控件。安装固定在 `/Applications/LIQUID-Agent`。
2. 首次无模型离线安装、同版本重装、已获授权的新版替换旧已验收版本。
   嵌套 Data/models/sentinel 成果保留，Temp stage/backup 不被程序切换移走；
   重装保留全部 Data/Temp；首次无模型安装不下载引擎或权重。
   空格/中文路径属于测试夹具，不是允许用户选择真实 Mac 安装目录。
3. 损坏包、错误 CPU/OS、磁盘/权限不足、占用文件/活动程序、归属/清单变动、
   外来文件/链接、并发安装、PROMOTE/PATH 失败与恢复；失败显示原始原因。
4. 实际新 zsh/bash 通过 `command -v liquid-agent` 解析选定命令；不依赖构建
   Python/Node。真实 bare Web 开浏览器、健康就绪、选中 Data/Temp、自动端口、
   busy-port fallback、最后页面关闭退出，以及 CLI `/help`、`/exit` 与信号退出。
5. 十一模型选择与实际 native download-only dry-run、已注册跳过、下载错误/取消和注册核验；真实下载/本地
   推理未做时明确标注，不用 fixture 或 tiny 文件声称大模型已安装可推理。
6. 新 native 完整验收覆盖生产 Web/docs、表格/绘图、RNA/矩阵/ML 子进程、公共
   Codex host、模型切换/恢复及隐私。用合成数据，无真实凭证、无模型生成请求。
   已接受不变 native 可复用同包既有完整报告，仍必须真实重跑新安装后启动/生命周期。
7. 当前用户所有配置的基线与用户后续编辑保留，测试清理只移除测试安装所属 PATH block。
   真正跨 native 版本须两份不同已验收原件；同版 wrapper 更新与 fixture 单独标注。
8. 确认测试安装归属后删除整个测试容器，程序、测试 Data/Temp 及容器消失，
   外部数据不变。真实用户只需退出并在 Finder 删除整个文件夹，先备份 Data；
   不提供自动卸载界面。测试控制器恢复 shell 基线；用户删除后原 PATH block
   因目录存在性保护不再添加路径。危险目标/链接/根变化/运行中拒绝由原生夹具验证。

只有上述必需检查通过才原子导出新 DMG+英文 INSTALL.md，receipt 绑定完整 SHA-256、
bytes、版本/架构、最低/已测系统、真实签名状态、native/wrapper 来源和测试限制。
新 exporter 不能覆盖旧三件套/未知目录；替换原有新包也核对所有权与完整两文件哈希。
最终 `INSTALL.md` 给出双击安装、手动删除前备份、重装保留数据、同目录覆盖更新、新终端 PATH、
`liquid-agent` / `liquid-agent cli` 和完整命令路径，并如实解释安全批准与离线范围。
英文说明列出 `LIQUID-Agent/Temp`、`LIQUID-Agent/Data` 及 `Data/models`；
明确重装保留 Data/Temp，原数据容器上再次安装不能丢失内容；手动删除整个安装
文件夹会连同所有 Data/Temp、设置和模型一起删除，必须先备份。

导出验证后停止自身服务/浏览器、卸载自身合成安装，移除本次下载/解包、staging、
失败候选、冗余 DMG/kit/app、编译输出、测试数据、专属临时缓存和辅助文件。
逐一核对确切路径、归属、实体、清单及哈希；不用宽泛 rm、根目录递归清空或强制删锁。
不触碰 `8765`、真实安装、用户进程/成果、共享工具/缓存、门户或项目源码。
保留小型真实报告、目标锁文件、许可证出处、绑定与 ownership receipts；不要保留
大型“测试备份”却宣称清理完成。清理未完成/必需测试受阻时诚实报告并保留必要现场。
最后交付文件链接、SHA-256、实际验收/未测范围和清理清单，不上传，不假称已发布。
