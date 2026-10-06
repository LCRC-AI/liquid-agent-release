# Windows 完整安装包打包指令

把本文件交给 Windows 电脑上的 Codex，或对它说：

> 请完整阅读 `AGENTS.md`、`scripts/release/WINDOWS_BUILD_HANDOFF.md` 和它引用的打包脚本，按本文件端到端准备工具、编译、实际安装验收及清理。交付完整 LIQUID-Agent 的 Web 工作区和 CLI，不是只交付 CLI。可以下载并安装必要的官方构建工具；需要账户、管理员权限或缺少发布门户原件时，请说明具体缺项。验收通过后，交付目录只留安装包、安装脚本、安装说明。不要上传 Hugging Face，不要把安装包提交到 Git，不要发布或修改门户。

## 交付目标和边界

最终目录为 `release-artifacts/v<VERSION>/windows-<CPU>/`，严格只有三个普通文件：

```text
LIQUID-Agent-v<VERSION>-windows-<CPU>.zip
Install.cmd
INSTALL.md
```

`<CPU>` 为这台机器实际使用的 `x64` 或 `arm64`。ZIP 内部保留完整编译运行时、生产 Web 界面、CLI、科学分析资源、许可证、使用协议、校验清单及安装卸载支持；“只留三个文件”指外层交付目录，不是删掉压缩包内部的必要文件。用户把三件套放在同一目录运行 `Install.cmd`，无需自行安装开发版 Python、Node、npm 或 conda。

- 使用这个 private release 仓库，不从 development 仓库整体搬运代码，不加入未经批准的大规模科学能力升级。保持 GPT-6 Luna 默认值、模型切换连续性和服务商隐私边界。
- 源码、说明、锁文件、打包脚本和测试仍按私有 GitHub 仓库管理。安装包、中间编译文件、凭证、研究数据、任务记忆和模型权重不得进入 Git。不要使用 `git add -f`、Git LFS 或 GitHub Release 来绕过本次排除规则；本任务不包含上传和发布。
- 后端使用 Nuitka standalone 原生编译，不把源码 ZIP、仅 `.pyc` 的包、需要用户执行 `pip install` 的开发安装称为成品。Web 的浏览器 JavaScript、Markdown skills 和安装脚本可以读到；这是尽量保护源码，不承诺不可逆向。
- 不需要 Apple 开发者账户，不要求这次购买 Windows 签名证书。未签名包可能出现正常的系统提示；不关闭 Defender、SmartScreen、防病毒软件或全局 PowerShell 安全策略。现有安装命令的进程级执行方式不能被扩大成全局安全设置变更。
- 不修改发布门户的早鸟候补名单、使用协议、表单、路由、语言版本或相关配置，不用开发版门户替换它。不执行 Hugging Face 登录、建库或上传。
- 临时验收不得占用 `8765`，只使用合成数据和隔离目录，不读取真实患者数据或真实 API 凭证，不发送模型生成请求。不要因测试而改动使用者的 PATH、配置或正常服务。

## 先确认同步内容完整

从本机已同步的 `liquid-agent-release` 仓库根目录开始，先读文件，不要直接开始长时间编译：

```powershell
git status --short --branch
git remote -v
git rev-parse HEAD
git ls-files scripts/release
```

确认 origin 是组织的私有 `LCRC-AI/liquid-agent-release` 仓库；有 GitHub CLI 时可只读核对 `gh repo view LCRC-AI/liquid-agent-release --json isPrivate,visibility`。不要改可见性。记录本次源码提交及已有本地改动，保护用户工作，不运行强制重置或覆盖式同步。

完整阅读 `scripts/release/README.md`，以及本次实际调用的 `build_native.py`、`build_macos.py`、`release_gate.py`、`release_paths.py`、`build_windows_distribution.py`、`cleanup_release_build.py`、`compiler_output.py` 和 Windows 安装脚本。`build_macos.py` 提供跨平台共用编译和资源函数，在 Windows 上仍会被调用，并不是要编译 Mac 包。

这些脚本必须随最新经过审阅的打包调整一起同步。特别确认 `release_paths.py`、`build_windows_distribution.py`、`build_distribution.py`、`cleanup_release_build.py`、`compiler_output.py` 在本机存在且已纳入同步；仅有本说明而缺少这些依赖不能运行新版流程。若脚本参数或输出与本文件不同，先核对当前源码和 `--help`，报告差异，不拼凑新旧两套脚本或降低验收门槛。

原生 Windows 进程、Python 和编译器必须对应同一 CPU 架构。不要在 WSL、Wine、Mac 或 Linux 上构建后声称已通过 Windows 验收。脚本接受 `windows-x64` 和 `windows-arm64`，但 ARM64 的第三方 wheel、MSVC、公共 Codex 资源仍须实际验证；不能把 x64 仿真构建当作 ARM64 包。

## 先准备原始发布门户

组装要求只读访问所有者批准的 release 门户 checkout 或完整原样快照，默认位置为项目同级 `liquid-agent-wiki`。以下四个文件缺一不可：

```text
docs/release-terms.md
docs/getting-started/installation.md
frontend/src/LiquidPortal.tsx
mkdocs.yml
```

如果该电脑没有原件，向所有者取得正确的私有门户来源或快照及访问权限，然后用 `--portal-path` 指向它。不要猜门户仓库地址、编造协议、放空文件、删掉哈希检查或从 development 门户补齐。门户只读；脚本会原样复制协议并核对这四个文件的前后哈希。还应确认 waitlist、agreement 的现有链接和功能保持不变。

## 准备项目外的构建工具

需要独立、可合法分发运行时的 CPython 3.12、对应架构的 MSVC C++ 工具链及 Windows SDK、构建用 Node/npm、Git。优先复用已合适安装的工具，否则从官方来源安装；确认安装工具的许可适用于当前组织。当前编译函数强制 `--msvc=latest`，不能假定 Nuitka 自动下载 MinGW 能代替它。Microsoft 的 C++ 工作负载安装方法见 [MSVC 官方说明](https://learn.microsoft.com/en-us/cpp/overview/acquire-msvc?view=msvc-170)。Python、编译器和架构约束见 [Nuitka 官方手册](https://nuitka.net/user-documentation/user-manual.html)。

不要使用 Codex 桌面应用内部附带的 Python、Node 或专有运行时作为可分发工具。不要覆盖系统 Python。公共工具放项目外：默认 `$env:USERPROFILE\.local\share\lcrc-release-tools`；中间构建目录默认在用户 `.cache\lcrc-release-build` 下，由仓库路径哈希隔离。可用 `LCRC_RELEASE_TOOLS_DIR` 和 `LCRC_RELEASE_WORK_DIR` 指定其他独立外部目录，但不能指向 workspace、用户主目录本身、磁盘根目录、交付目录或其父目录，也不能经过符号链接或 junction。

长时间编译前核对导出路径所在文件系统。现有 exporter 使用原子 rename，最终交付目录、export staging/receipts 和替换历史所在目录必须能在同一文件系统内移动。仓库在 D 盘而默认缓存在 C 盘时，先将 `LCRC_RELEASE_WORK_DIR` 设为同一卷上的项目外专用目录，再解析路径和构建；不要最后才用跨卷复制或强删绕过失败。

在仓库根目录，下面是 x64 原生 Python 3.12 已安装后的准备模板。先实际检查 `py -3.12` 的架构；ARM64 必须选中原生 ARM64 Python，而不是机械地改一个目标字符串：

```powershell
$ErrorActionPreference = 'Stop'
py -3.12 -c "import platform,struct,sys; print(sys.executable,sys.version,platform.machine(),struct.calcsize('P')*8)"
$ReleaseTarget = 'windows-x64'
$ReleaseTools = (py -3.12 -c "import sys; sys.path.insert(0,'scripts/release'); from release_paths import build_tool_root; print(build_tool_root())").Trim()
$ReleaseVenv = Join-Path $ReleaseTools "python\$ReleaseTarget\venv"
# 环境已经存在时先确认是允许复用的独立环境，不覆盖或重建它。
if (Test-Path -LiteralPath $ReleaseVenv) {
  $ReleaseVenvItem = Get-Item -LiteralPath $ReleaseVenv -Force
  if (-not $ReleaseVenvItem.PSIsContainer -or ($ReleaseVenvItem.Attributes -band [IO.FileAttributes]::ReparsePoint) -or -not (Test-Path -LiteralPath (Join-Path $ReleaseVenv 'pyvenv.cfg') -PathType Leaf)) { throw 'Existing release environment is not an ordinary verified venv' }
} else {
  py -3.12 -m venv $ReleaseVenv
  if ($LASTEXITCODE -ne 0) { throw 'Release venv creation failed' }
}
$ReleasePython = Join-Path $ReleaseVenv 'Scripts\python.exe'
& $ReleasePython -c "import sys,struct; sys.path.insert(0,'scripts/release'); from build_native import native_platform; print(native_platform()); assert sys.version_info[:2] == (3,12); assert struct.calcsize('P') == 8; assert native_platform() == sys.argv[1]" $ReleaseTarget
if ($LASTEXITCODE -ne 0) { throw 'Release interpreter validation failed' }
$ReleaseWork = (& $ReleasePython -c "import sys; sys.path.insert(0,'scripts/release'); from release_paths import build_work_root; print(build_work_root())").Trim()
$ReleaseVersion = (& $ReleasePython -c "import sys; sys.path.insert(0,'scripts/release'); from build_macos import release_version; print(release_version())").Trim()
```

默认版本从 `pyproject.toml` 读取；不为使测试过关擅自更改版本或功能。每个原生命令执行后检查 `$LASTEXITCODE`，PowerShell 的 `$ErrorActionPreference` 本身不足以保证所有外部程序失败就停止。

不要将 `requirements-macos-arm64.lock` 当作 Windows 锁文件。第一轮可参考已审阅的 `macos-arm64-constraints.txt` 兼容性基线，在 Windows 上解析完整依赖并记录实际版本；文件名说明它只有 Mac 原生验证，不保证 Windows wheel 可用：

```powershell
& $ReleasePython -m pip install --no-cache-dir -c scripts/release/macos-arm64-constraints.txt '.[web,docs,ml,assay-tables,tools,skills,local]' Nuitka ordered-set zstandard pip-licenses pytest
if ($LASTEXITCODE -ne 0) { throw 'Native dependency preparation failed; inspect wheel availability and constraints' }
& $ReleasePython -m pip check
if ($LASTEXITCODE -ne 0) { throw 'Dependency consistency check failed' }
```

遇到不兼容或缺少 wheel 时，排查原生平台及编译需要，提出并记录最小打包兼容调整；不要照搬 Mac wheel、擅自移除现有功能、强行忽略 `pip check` 或混入开发版升级。重复构建使用已验收的该 Windows 目标完整锁文件，不每次重新解析最新依赖。当前项目按既有 marker 在 Windows 排除 PyRanges；不要安装不适用的 speedups/blood-models extras 来绕过它。科学外部工具、本地模型运行器和权重是明确的可选依赖，不把真实数据、凭证或巨型模型塞进包。

## 构建生产 Web 和文档

Node 22 是现有 CI 基线；核对并记录本次实际 Node/npm 版本。设置文档构建使用同一独立 Python，然后严格按前端锁文件构建：

```powershell
$env:LIQUID_AGENT_PYTHON = $ReleasePython
npm --prefix frontend ci
if ($LASTEXITCODE -ne 0) { throw 'npm ci failed' }
npm --prefix frontend run build
if ($LASTEXITCODE -ne 0) { throw 'Production frontend or documentation build failed' }
Test-Path frontend/dist/index.html
Test-Path frontend/dist/docs/index.html
```

两项都必须为真。不能只执行 Vite、跳过文档或交付开发服务器。`build_native.py` 不会替你安装 Python 依赖或运行 npm。

检查构建环境和编译器缓存配置，禁用向第三方发送私有源码的远程编译缓存或遥测式源码上传；只使用本地构建缓存。不要把带秘密的环境变量或账号凭证写入报告。

## 准备公共 Codex 和原始许可证

从公共 `@openai/codex` 对应平台包取得独立运行时，选定并记录明确版本、来源及完整性信息，不无条件安装 latest。x64 vendor triple 为 `x86_64-pc-windows-msvc`，ARM64 为 `aarch64-pc-windows-msvc`。实际 vendor 至少包含：

```text
bin/codex.exe
bin/codex-code-mode-host.exe
codex-path/rg.exe
codex-package.json
```

保持其原始相对路径、PE 架构及 package target/version，一并准备原始 Codex LICENSE/NOTICE，以及实际打包的 ripgrep、PCRE2 和任何附带 shell 的对应原始许可证。不要复制 Codex 桌面应用安装目录，不把 Mac 的二进制或许可证哈希搬来。

`--codex-notices-dir` 要有真实的 `TOOLS-runtime-notices.json`：`schema` 为 1，`target` 和 `codex_version` 与当前 vendor 一致；各 component 记录实际 binary 相对路径、`upstream_binary_sha256` 及 notices 的文件名和 SHA-256。通知文件采用顶层普通文件，并符合当前复制逻辑的 license/notice/runtime JSON 命名。逐项计算并核对真实文件，不能伪造清单或删掉验证。具体校验契约见 `build_macos.py` 的 `verify_tool_notices`。

单独审阅本机 CPython、DLL 和 wheel 的原生依赖与原始许可证，保留 CPython 许可证及适用的原始声明。PBS Python 使用匹配完整 archive、官方哈希和 `collect_python_native_notices.py` 准备 `--native-notices-dir`；非 PBS 输入不能伪造 PBS 元数据。Python/pip 许可证报告不等于所有内建、静态及动态库的许可审核。脚本即使允许缺少补充原生清单，也不能被解释成闭源分发许可已经通过；未完成的必要审核要报告阻塞，不靠删除许可证解决。

## 原生编译及完整验收

先运行相应打包测试和 fixture，包括 `test_packaged_runtime.py`、`test_packaged_hf_runtime.py`、`test_release_kit.py`、`test_release_gitignore.py`，以及已同步的 Windows distribution、release paths、cleanup 和 compiler output 测试。使用 fixture 脚本的 `--help` 核对所需 PowerShell；fixture 不能代替实际 Windows 程序验收。

把已验证的原件路径填入以下变量，不使用示例假路径启动编译。默认使用脚本的外部私有 build/work 目录和被 Git 忽略的最终目录：

```powershell
# 以下三个路径由 Codex 根据已准备的本机原件设置。
# $ReleaseCodexVendor = 对应公共 Windows vendor 的绝对路径
# $ReleaseCodexNotices = 原始 tool notices 与真实哈希清单目录的绝对路径
# $ReleasePortal = 已批准发布门户 checkout 或完整原样快照的绝对路径
$ReleasePublic = Join-Path (Get-Location).Path "release-artifacts\v$ReleaseVersion\$ReleaseTarget"
& $ReleasePython scripts/release/build_native.py `
  --target $ReleaseTarget --version $ReleaseVersion `
  --codex-vendor $ReleaseCodexVendor `
  --codex-notices-dir $ReleaseCodexNotices `
  --portal-path $ReleasePortal `
  --output-dir $ReleasePublic --jobs 4
if ($LASTEXITCODE -ne 0) { throw 'Build, native acceptance, export or cleanup failed; do not declare a release' }
```

已准备匹配的原生通知目录时，另加 `--native-notices-dir <真实绝对路径>`。需要移动中间目录时，`--build-dir` 和 `--work-dir` 都必须指向项目外独立目录，不能与 public/tools 相互嵌套。内存不足时减少 `--jobs`，不要并发编译同一个 work 目录。

正常完整调用依次完成编译、lazy-import 审计、生产资源和许可证组装、编译后的 `--self-check`、新鲜的 `native-acceptance.json`、候选 ZIP 的真实解压安装、同版本重装、安装后 shim 的完整运行验收、实际卸载及独立数据保留检查。只在本次验收与同一不可变包身份/哈希绑定后才导出最终三件套。

`--compile-only`、`--assemble-only` 是诊断和重试用中间阶段，不是最终发布。不能手写 passed、复用旧报告、关闭 gate、只跑 doctor，或把仅有编译成功说成打包完成。

真实验收必须覆盖 Web 交互、文档、表格/绘图、RNA/矩阵/ML 科学子进程、模型切换和恢复、公共 Codex tool host、独立数据位置、安装及卸载。自动门槛主要验证同版本重装；真正的跨版本升级/回滚需要两份不同且已验收的版本，不能只凭同版本重装或文件 fixture 宣称已测。补充测试在隔离 prefix 和独立数据目录执行，使用 `-NoPath`，保持用户正常配置不变；缺少前一版时如实列明尚未验证。

## 验收成功后的强制清理

正常入口在导出校验完成后调用 `cleanup_release_build.py` 和 `compiler_output.py`。必须检查清理结果，不能仅看 public 已生成：

1. 最终三文件的 SHA-256 与验收包和导出 receipt 一致，`Install.cmd` 绑定同一 ZIP 的哈希；清理前后哈希不变。
2. 清理 receipt 为 `completed`，已删除私有重复 ZIP、解压 kit、`native-resources`、复制的资源及临时 distribution history；本次 private build 目录已经移除。
3. `compiler-cleanup.json` 为 `removed`，已移除属于本次项目的 `nuitka/entry.build`、`entry.dist` 和对应所有权标记。`skipped` 不等于已清理，需要核实原因和残留。
4. 逐项检查并清理本次创建的临时下载、解压目录、测试 prefix、候选/失败 staging、专用编译缓存和临时 pip/npm 缓存。全局 pip/npm/Nuitka 缓存与其他工程共享时，不能一键清空；优先预先为本次流程指定独立缓存路径。清理只能针对已确认归属且可丢弃的确切路径，不用宽泛通配符、递归删除 workspace/work 根目录、用户主目录或磁盘根目录。
5. 仓库中的 `frontend/node_modules`、`frontend/dist`、`site` 等本次生成的依赖/构建目录不属于交付物。完成编译验收后，若确认是本任务创建且未承载其他任务，清理其 disposable 内容；若原先已有或正在被其他任务使用，保留并说明，不删除用户现场。
6. 停止自己启动的测试服务，清除合成数据，不碰 `8765` 或其他用户进程。卸载测试产生的可恢复副本只在确认是本次合成安装后清理，不删除用户真正安装的旧版本。

小型构建证据和后续安全替换所需的 ownership receipts 保留在项目外 `release-records`、`distribution-records`；它们不在交付目录，也不进入 Git。公共 Python/MSVC/Node/Codex 工具及原始通知输入不是本次中间缓存，保存在项目外复用，不复制成第四份交付文件。

遇到未知文件、哈希变化、junction 或所有权不符，现有清理器会保护现场。先查明原因，不能为“清理干净”绕过检查或强删。失败时不得宣布完成；保留定位所需的失败现场，只清理已确认可丢弃的本次临时内容。必须保留大型残留时，说明外部私有路径和未完成事项，不把它当交付文件。

## 最后交付检查和用户操作

```powershell
$ReleaseExpected = @("LIQUID-Agent-v$ReleaseVersion-$ReleaseTarget.zip", 'Install.cmd', 'INSTALL.md') | Sort-Object
$ReleaseItems = @(Get-ChildItem -LiteralPath $ReleasePublic -Force)
$ReleaseActual = @($ReleaseItems | ForEach-Object { $_.Name } | Sort-Object)
if ($ReleaseItems.Count -ne 3 -or @($ReleaseItems | Where-Object { $_.PSIsContainer -or ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) }).Count -ne 0 -or (Compare-Object $ReleaseExpected $ReleaseActual)) { throw 'Distribution must contain exactly three ordinary files' }
Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $ReleasePublic "LIQUID-Agent-v$ReleaseVersion-$ReleaseTarget.zip")
git check-ignore -v -- $ReleasePublic
git status --short --branch
```

此外核对 `git ls-files release-artifacts` 没有输出，三件套不能已被跟踪；检查仓库其他路径没有被误纳入的安装包、数据或工具。不要为了保存校验值额外生成交付目录中的第四个文件，校验值已在安装说明和脚本中，报告里也可以列出。

由最终三件套实际验证外层 `Install.cmd` 的安装入口及临时解压清理，而不只验证内部安装脚本。采用独立 prefix/`-NoPath`，确认完整工作区和 CLI 可以在没有开发 Python/Node 的受控 PATH 下运行。默认使用者操作：

```text
Install.cmd
liquid-agent                 打开完整本地 Web 工作区
liquid-agent cli             启动终端交互
Install.cmd -Rollback       已有上一版时回滚
Install.cmd -Uninstall      卸载应用，保留独立数据
```

测试 Web 时显式传 `web --port <非8765空闲端口>`，不要机械执行默认启动占用保留端口。使用自定义 prefix 的安装、回滚和卸载都传同一 `-Prefix`。

最后向所有者报告：实际 Windows 版本和 CPU、源码提交/dirty 状态、依赖锁及工具版本、验收和许可审核结果、三个文件的绝对路径和 ZIP SHA-256、缓存清理及服务清理结果、已知兼容限制。明确没有 Git 安装包同步或 Hugging Face 上传。未在真实目标系统通过的事项如实列明，不声明所有 Windows 版本兼容。
