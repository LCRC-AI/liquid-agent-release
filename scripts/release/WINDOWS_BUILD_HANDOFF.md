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

Windows x64 还须检查最终共享 MSVC 运行库版本不低于实际编译工具链。当前经审阅的原件归一化只替换组装副本中的 `vcruntime140.dll` 和 `vcruntime140_1.dll`：同时提供 `--windows-crt-dir <微软原件目录>` 和 `--windows-crt-evidence <经独立审阅的来源及许可记录>`，并保留对应 `--native-notices-dir` 原件。该流程严格核对已批准记录的哈希、AMD64 PE、实际版本、当前 Nuitka 所有权与编译报告及许可原件；不修改原始 `entry.dist`、编译报告或 wheel 自带的私有运行库。其他来源需要重新审阅，不能用任意自写哈希清单代替批准记录。组装结果包含 `windows-crt-replacement.json`，最终包仍必须通过完整原生及安装后验收。

正常完整调用依次完成编译、lazy-import 审计、生产资源和许可证组装、编译后的 `--self-check`、新鲜的 `native-acceptance.json`、候选 ZIP 的真实解压安装、同版本重装、安装后 shim 的完整运行验收、实际卸载及独立数据保留检查。只在本次验收与同一不可变包身份/哈希绑定后才导出最终三件套。

Windows 原生验收和内部安装验收使用短的 `lra-`、`lwa-` 临时目录，避免合成科学任务和许可证文件超过普通 Windows 路径上限。清理仍须核对普通祖先、目录身份及全部后代，拒绝 reparse 路径；仅清理文件 I/O 使用扩展路径，清理失败必须写入失败报告并阻止发布，不修改系统长路径设置或跳过运行验收。

Windows 安装器仅对已验证的本次暂存目录切换作有限重试：最多 5 次，间隔 500 ms，只重试 Win32 5/32/33。每次核对持有的目录实体身份、普通祖先和后代、当前所有权、原始 manifest 与完整 payload，以及目标确切不存在；成功后再核对同一实体和 payload。未知目录、校验变化或其他错误继续失败，不改变权限或系统安全设置。实际初装、重装和卸载另保存各次原始 stdout/stderr、退出码及哈希，保留失败原因。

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

## 所有者最新授权：图形安装启动器与嵌套 Temp/Data

本节当前目标采用所有者随后确认的嵌套布局，取代先前 GUI 的兄弟目录布局。
先前 Windows 图形界面与兄弟目录版本的验收是历史来源；新的包装器、入口、
嵌套存储、更新/卸载和旧布局安全拒绝须重新实测，并记录本次真实 SHA 与证据。

所有者澄清：继续使用默认英文的图形安装界面，允许选择安装父目录和可选本地
LLM；操作只有 Install 和 Uninstall。没有桌面快捷方式、应用启动按钮、PATH
勾选框、Web 端口输入或回滚选项。默认自动配置当前用户 PATH。用户将来下载
新的安装器，在同一父目录执行 Install，即替换旧的自有程序版本，保留独立数据
和 models。用户应通过此界面的 Uninstall 卸载，而不是直接删除程序目录。

Uninstall 专属 checkbox 为
`Completely uninstall (delete Data, Temp, models and saved settings)`，默认未勾选。
未选为普通卸载，保留全部 Data/Temp 和容器；明确勾选才删除该已确认安装的
程序、数据、模型、保存设置、临时文件、自有 PATH 和安装容器。显示清楚的
永久删除说明，不增加重复确认流程。Install 时隐藏/禁用并清除此值，不允许
彻底卸载维护 flag 用于安装操作。

单文件仍命名为 `LIQUID-Agent-<VERSION>.exe`，额外交付目录
`release-artifacts/v<VERSION>/windows-x64-setup/` 严格只有该 EXE 和英文
`INSTALL.md`。原始 `windows-x64/` 三件套保持逐字节不变。图形包装器使用直接
C# 便携安装引擎，嵌入原始已验收 ZIP，不恢复旧 PowerShell 安装链，不重新编译
科学程序，不修改门户、协议、模型默认值、模型切换连续性或隐私边界。

父目录下只创建 `LIQUID-Agent`，其内创建 `Temp` 和 `Data` 子目录。
默认 D 盘，建议短路径。安装界面显示进度与完成状态，由用户手动关闭。通过
原生 local-models 管理器下载勾选的模型到 `Data/models/ollama`，下载前检查既有
profile、托管 runtime、磁盘和内存。没有勾选时不下载权重；保留既有模型和
GPT-6 Luna 默认值。原生完整 Web、CLI 及模型管理命令继续提供。

`LIQUID-Agent` 是长期安装容器；`Data`、`Temp` 在其中，但必须位于版本化
受管程序载荷之外。现有显式用户数据/缓存环境变量不要求三个兄弟目录，
执行者须核对运行时并验证 `LIQUID-Agent/Data` 和 `LIQUID-Agent/Temp`。
安装、更新和失败恢复只切换核验过的程序区，不能整体 rename 或替换安装
容器。Temp 中的短 stage、backup、锁和日志在程序切换前后保持可用；Data
不进入可删除程序清单。程序区与 Data/Temp 的实体身份及路径须分别验证。

自动持久 PATH 唯一可写注册表值为 `HKCU\Environment\Path`；保留其他条目、
顺序、变量表达式和值类型。安装器 GUI 编译为 Windows 子系统 EXE，安装后的
命令入口仍编译为 console EXE。CMD 与 PowerShell 都能运行 `liquid-agent` 和
`liquid-agent cli`，无需用户使用 PowerShell 安装。旧终端可能保留旧 PATH；
新开终端或直接调用已安装的完整 CMD/EXE 路径应能工作。两个 EXE 使用已批准
LIQUID-Agent Logo，不生成快捷方式。
安装界面顶部同时呈现 Logo 与门户原有专属 LIQUID-Agent 字标；包装器嵌入
原样字标图片，不安装系统字体，不改动门户原件或受保护功能。

`liquid-agent` 自动选未占用 loopback 端口，排除保留的 8765，正常重启优先复用
仍空闲的首选端口，忙时另选空闲端口而不打开外来服务、不覆盖首选记录。关闭
最后一个 Web 页面请求本次服务退出。TEMP/TMP/TMPDIR、Matplotlib 缓存及用户
数据配置指向用户选择的 Temp/Data。不能宣称浏览器历史可任意跨端口迁移。

新安装器应核实旧 portable receipt、自有清单、原生 manifest 与全部文件身份，
先暂存并校验新程序，再切换自有程序区；失败时恢复旧程序。正在运行、外来
文件、修改过的自有文件应在删除或 PATH 修改之前拒绝。普通卸载保留容器内 Data、
models 与整个 Temp（日志及用户内容），只删除仍匹配的自有程序区及其自有 PATH 项；因此
`LIQUID-Agent` 容器会保留。完成页和 INSTALL.md 须说明，不要求用户手动
删除数据完成卸载。不测试、修改或删除所有者
真实的 `D:\LIQUID-Agent` 安装作为验收场景；使用短 D 盘隔离目录验收并恢复用户 PATH
基线。跨原生版本验收需要两份不同的真实已验收版本；历史上旧控制台到兄弟
布局 GUI 的更新属于同一原生 release，不代表本次新布局已经自动迁移旧安装。

彻底卸载只作用于已核验 receipt 与根实体身份的当前嵌套安装容器。拒绝危险
路径、junction/链接逃逸、根变化、未知安装及程序运行/占用，删除各阶段都
核验根身份；不得扩大到父目录或旧兄弟 Data，不强制改 ACL 或杀无关进程。
成功后容器确实不存在，不重新创建 Temp、不写已删日志目录；显示内存结果，
View log 无可用文件时禁用。明确选中即授权，无默认删除或额外确认步骤。

本次 Windows receipt 使用 `schema_version=2`、`storage_layout=nested`。
旧兄弟布局的 schema 1 安装经完整核验后仍明确拒绝被新安装器覆盖或卸载，
显示原 Data 路径；使用匹配的旧安装器卸载旧程序并保留原 Data 后，再安装
新布局，旧 Data 原件仍须保留。本次没有自动迁移或已验收的数据导入功能，
不能指导用户直接拖拽或复制整个旧 Data 到新 Data；
`.liquid-agent-user-data.json.path`、`tasks/.liquid-agent-web-port.json.data_directory`
及 `local_models` 的 runtime/store 绝对路径会继续绑定原位置。将来如需导入，
先实现并独立验收受控迁移，包括身份与路径重绑定、冲突处理、模型注册、
凭证/任务/成果完整性和失败恢复，成功前不删除原件。本次不自动搬移或
合并旧兄弟数据，更不能靠目录名字认领、删除未知数据。新布局之间的重装
及更新继续保留 Data/Temp；卸载后残留的数据容器须支持安全再次安装。

历史验收中，所有者曾另行明确要求卸载其刚安装的程序，以便自己重新体验。
这是一项已完成的单次操作，不是今后构建时重复卸载其真实安装的授权。
当时要求通过隔离验收与导出后，用正式卸载入口移除 `D:\LIQUID-Agent`
的自有程序及 PATH 项，并保留旧布局 `D:\LIQUID-Agent-Data`、models 和源代码。
以上旧布局路径仅作历史说明；本次验收继续使用合成安装，不删除真实用户目录。
暂存与备份使用 Temp 内短唯一目录名，避免原生包长许可文件名超过 Windows
路径限制；成功移动后及时更新源目录清单，并记录原始异常再恢复旧程序。

阅读 `windows_portable_setup.cs`、`windows_portable_launcher.cs` 和
`build_windows_portable_setup.py`。使用原生 Windows x64、含 Pillow 的 release
Python 及系统 .NET Framework C# 编译器。从原始导出记录解析实际 distribution
receipt 与 accepted records，在新的项目外 D 盘目录构建。builder 记录包装器、
入口源码、配置、编译器、EXE、Logo/ICO 与原始科学程序、native、ZIP 的独立
身份。builder 成功和 `--verify` 不代替实际验收。

导出之前验证真实图形界面选项、安装、重装、旧包装器替换、保护与失败恢复、
CMD/PowerShell 命令解析、真实 CLI/Web 启动及服务退出、本地模型选择与下载
预检流程、嵌套存储、旧兄弟布局识别并安全拒绝、切换时 Temp stage/backup
保留、卸载后 Data/models/Temp 及容器根保留、保留数据容器上重新安装。
额外真实勾选彻底卸载，验证程序、Data/Temp、模型、设置、自有 PATH 和容器
全部消失，父目录及外部数据不变；校验 checkbox 默认未选、仅卸载可用、
Install 隐藏/禁用并清除、维护 flag 仅卸载有效，以及根变化/链接/运行中拒绝。
彻底卸载成功后结束页仍成功，Temp/log 不被重建，无文件时 View log 禁用。
保留 headless `--install`、`--uninstall` 等隔离验收入口；彻底卸载维护参数为
`--purge-data`，只能与 `--uninstall` 同用，与 `--install` 同用必须拒绝。
这些是隔离验收/维护参数，不要求普通用户输入命令；产品操作仍通过 GUI。
`--no-path` 仅用于测试；最终仍验证真实 PATH 添加并恢复原基线。
不再启动所有者已结束的科学 Web/外部 LLM 测试，不下载真实大模型只为证明
选择框存在，不把模拟模型管理结果说成真实权重下载或推理通过。

成功后保留紧凑、真实的验收和 provenance 记录，清理本次自有临时测试、失败
构建和中间文件，停止自有服务，保留 8765、所有者独立数据和工作区。
原始三件套哈希不变，新的额外交付目录只有 EXE 与 INSTALL.md。不上传或同步
安装包、数据、凭证、日志或权重，不修改发布门户。
