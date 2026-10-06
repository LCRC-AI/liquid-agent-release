# Linux 完整安装包打包指令

把本文件交给 Linux 电脑上的 Codex，或对它说：

> 请完整阅读 `AGENTS.md`、`scripts/release/LINUX_BUILD_HANDOFF.md` 和它引用的打包脚本，按本文件端到端准备工具、原生编译、实际安装验收及清理。交付完整 LIQUID-Agent 的 Web 工作区和 CLI，不是只交付 CLI。可以下载并安装必要的官方构建工具；需要账户、sudo 权限或缺少发布门户原件时，请说明具体缺项。验收通过后，交付目录只留安装包、安装脚本、安装说明。不要上传 Hugging Face，不要把安装包提交到 Git，不要发布或修改门户。

## 交付目标和边界

最终目录为 `release-artifacts/v<VERSION>/linux-<CPU>/`，严格只有三个普通文件：

```text
LiquidAgent-v<VERSION>-linux-<CPU>-kit.tar.gz
install.sh
INSTALL.md
```

`<CPU>` 为这台机器原生的 `x64` 或 `arm64`。TAR.GZ 内部保留完整编译运行时、生产 Web 界面、CLI、科学分析资源、许可证、使用协议、校验清单及安装卸载支持；“只留三个文件”指外层交付目录，不能据此删掉包内必要文件。使用者把三件套放在同一目录运行 `sh install.sh`，无需自行安装开发版 Python、Node、npm 或 conda。

- 只从这个 private release 仓库打包，不镜像 development 仓库，不引入未经批准的大规模科学能力升级。保持 GPT-6 Luna 默认值、模型切换连续性及服务商隐私边界。
- 源码、说明、锁文件、打包脚本和测试仍按私有 GitHub 仓库管理。安装包、编译产物、凭证、研究数据、任务记忆和模型权重不得进入 Git。不要使用 `git add -f`、Git LFS 或 GitHub Release 绕过本次排除规则；本任务不包含上传和发布。
- 后端使用 Nuitka standalone 原生编译，不把源码 TAR/ZIP、仅 `.pyc` 的包或要求用户 `pip install` 的开发安装当成成品。浏览器 JavaScript、Markdown skills 和安装脚本可以读到；这是尽量保护源码，不承诺不可逆向。
- 采用用户目录的第三方安装套件，不要求 Apple 开发者账户或本次购买签名服务。不关闭系统安全检查，不用 `sudo` 给用户安装 LIQUID-Agent，不改系统 Python、全局 shell 配置或用户正常服务。
- 保留发布门户现有早鸟候补名单和使用协议，包括链接、表单、语言、路由和配置。门户只读，不用 development 门户覆盖。不执行 Hugging Face 登录、建库或上传。
- 验收只用合成数据和隔离位置，不读取真实患者数据或 API 凭证，不发送模型生成请求；所有临时服务使用 `8765` 之外的空闲端口，结束后停止自己启动的服务。

## 先确认同步内容完整

从本机已同步的 `liquid-agent-release` 仓库根目录开始，记录源码身份和用户已有工作：

```sh
git status --short --branch
git remote -v
git rev-parse HEAD
git ls-files scripts/release
uname -s
uname -m
```

确认 origin 对应组织的私有 `LCRC-AI/liquid-agent-release` 仓库。有 GitHub CLI 时可只读核对 `gh repo view LCRC-AI/liquid-agent-release --json isPrivate,visibility`，不要改变可见性。保护本地用户改动，不运行强制重置或覆盖式同步。

完整阅读 `scripts/release/README.md`，以及本次实际调用的 `build_native.py`、`build_macos.py`、`build_cli_kit.py`、`release_gate.py`、`finalize_release.py`、`release_paths.py`、`build_distribution.py`、`cleanup_release_build.py` 和 `compiler_output.py`。`build_macos.py` 提供共用编译和资源函数，Linux 也调用它，并不是要编译 Mac 包。

这些脚本必须随最新经过审阅的打包调整一起同步。特别确认 `release_paths.py`、`build_distribution.py`、`cleanup_release_build.py`、`compiler_output.py` 已在本机存在且纳入同步；只同步本说明而缺少新版脚本不能完成三件套流程。脚本参数、输出若与本文件不同，先核对当前源码和 `--help`，报告差异，不拼接新旧流程、不降低验收门槛。

目标限定为本机原生 `linux-x64` 或 `linux-arm64`，操作系统、Python 和编译器的架构须一致。不能在 Mac 上交叉编译后声称 Linux 通过。WSL/container 中的结果只能标注那个实际 Linux 环境的验收，不能冒充完整桌面 Linux 浏览器交互已经测过。缺少 GUI/浏览器时要补充实际桌面验收或报告该限制。

## 先准备原始发布门户

组装要求只读访问所有者批准的 release 门户 checkout 或完整原样快照，默认是项目同级 `liquid-agent-wiki`。必须有以下四个原件：

```text
docs/release-terms.md
docs/getting-started/installation.md
frontend/src/LiquidPortal.tsx
mkdocs.yml
```

如果该电脑没有这些原件，请向所有者取得正确的私有门户来源或快照及访问权限，然后用 `--portal-path` 指向它。不要猜仓库地址、编造协议、用空文件通过检查、删除保护检查或用 development 门户代替。脚本原样复制协议，并核对这四个文件的前后哈希；还需确认既有 waitlist、agreement 的链接和功能未改变。

## 准备项目外的构建工具

需要独立、可合法分发运行时的 CPython 3.12、原生 C 编译器、Linux ELF 检查/打包工具、构建用 Node/npm、Git，以及安装脚本用的标准 shell/coreutils/tar/gzip。检查发行版实际已有的 GCC 或 Clang、`patchelf`、`readelf`、`objdump`、`file`，按所用 Python 的需要准备头文件和库。官方编译要求见 [Nuitka 手册](https://nuitka.net/user-documentation/user-manual.html)。不要假定所有 Linux 发行版都能使用同一条 apt 命令；依照本机发行版官方包管理器和真实缺项安装，需要 sudo 时按本机审批处理。

优先复用已适合的工具，不覆盖系统 Python，不把 Codex 桌面应用的内部运行时作为可分发 Python/Node。通用工具默认放 `~/.local/share/lcrc-release-tools`，独立 Python 环境按 target 分开；本项目构建缓存默认放 `~/.cache/lcrc-release-build/<项目名和checkout路径哈希>/`。可用 `LCRC_RELEASE_TOOLS_DIR`、`LCRC_RELEASE_WORK_DIR` 指定其他外部独立目录，但不能位于 workspace、用户主目录本身、文件系统根目录、交付目录或其父目录，也不能经过符号链接。

在长时间编译前核对 filesystem：现有 exporter 使用原子 rename，最终交付目录、export staging/receipts 和替换历史必须能够在同一文件系统内移动。特别注意 WSL 的 `/mnt/c` checkout 与 Linux home cache 可能分属不同文件系统。需要时先将 `LCRC_RELEASE_WORK_DIR` 设置为与交付目录同挂载、但在 workspace 外的专用目录，再解析路径；不靠跨文件系统强行复制或删除来绕过失败。

原生 Python 3.12 已安装后，在仓库根目录执行下面的准备模板。ARM64 必须使用原生 ARM64 的 Python、wheel 和编译器：

```sh
set -eu
python3.12 -c 'import platform,struct,sys; print(sys.executable,sys.version,platform.machine(),struct.calcsize("P")*8)'
RELEASE_TARGET=$(python3.12 -c 'import sys; sys.path.insert(0,"scripts/release"); from build_native import native_platform; print(native_platform())')
case "$RELEASE_TARGET" in linux-x64|linux-arm64) ;; *) printf '%s\n' 'Need a supported native Linux runner' >&2; exit 1 ;; esac
RELEASE_TOOLS=$(python3.12 -c 'import sys; sys.path.insert(0,"scripts/release"); from release_paths import build_tool_root; print(build_tool_root())')
RELEASE_VENV="$RELEASE_TOOLS/python/$RELEASE_TARGET/venv"
# 已存在时先确认是允许复用的独立环境，不覆盖或重建它。
if [ -e "$RELEASE_VENV" ] || [ -L "$RELEASE_VENV" ]; then
  test -d "$RELEASE_VENV" && test ! -L "$RELEASE_VENV" && test -f "$RELEASE_VENV/pyvenv.cfg"
else
  python3.12 -m venv "$RELEASE_VENV"
fi
RELEASE_PYTHON="$RELEASE_VENV/bin/python"
"$RELEASE_PYTHON" -c 'import sys,struct; sys.path.insert(0,"scripts/release"); from build_native import native_platform; assert sys.version_info[:2] == (3,12); assert struct.calcsize("P") == 8; assert native_platform() == sys.argv[1]' "$RELEASE_TARGET"
RELEASE_WORK=$("$RELEASE_PYTHON" -c 'import sys; sys.path.insert(0,"scripts/release"); from release_paths import build_work_root; print(build_work_root())')
RELEASE_VERSION=$("$RELEASE_PYTHON" -c 'import sys; sys.path.insert(0,"scripts/release"); from build_macos import release_version; print(release_version())')
```

默认版本从 `pyproject.toml` 读取，不为使测试过关擅自改版本或功能。检查每一步退出码，失败后先处理原因，不继续产生“成品”。

不要直接安装 `requirements-macos-arm64.lock` 或复制 Mac venv。第一轮可参考 `macos-arm64-constraints.txt` 的已审阅兼容性基线，在 Linux 上解析依赖并保存实际的完整目标锁文件；该基线只有 Mac 原生验证，不保证本机 wheel 可用：

```sh
"$RELEASE_PYTHON" -m pip install --no-cache-dir \
  -c scripts/release/macos-arm64-constraints.txt \
  '.[web,docs,ml,assay-tables,tools,skills,local]' \
  Nuitka ordered-set zstandard pip-licenses pytest
"$RELEASE_PYTHON" -m pip check
```

发现不兼容或缺少 wheel 时，排查平台、系统库及编译需要，提出并记录最小打包兼容调整，不擅自升级大量依赖或移除已有科学功能，不忽略 `pip check`。以后重复构建使用已验收的该 Linux 目标完整锁文件，不每次解析最新版本。本地模型运行器、模型权重及可选外部科研工具另装，不把它们或真实数据/凭证塞入安装包。

## 构建生产 Web 和文档

Node 22 是现有 CI 的构建基线；核对并记录实际 Node/npm 版本。生产前端与文档必须一起构建，文档使用上面的独立 Python：

```sh
export LIQUID_AGENT_PYTHON="$RELEASE_PYTHON"
npm --prefix frontend ci
npm --prefix frontend run build
test -f frontend/dist/index.html
test -f frontend/dist/docs/index.html
```

不能只执行 Vite、跳过文档或交付开发服务器。`build_native.py` 不会安装这些依赖，也不会替你运行 npm。

## 准备公共 Codex 和原始许可证

从公共 `@openai/codex` 对应平台包取得独立 vendor，选定并记录明确版本、来源及完整性信息，不无条件使用 latest。Linux x64 使用 `x86_64-unknown-linux-musl`，Linux ARM64 使用 `aarch64-unknown-linux-musl`；这是当前脚本对公共 Codex vendor 的 triple 要求，不表示 LIQUID-Agent 自身也成为 musl 通用构建。vendor 至少包含：

```text
bin/codex
bin/codex-code-mode-host
codex-path/rg
codex-package.json
codex-resources/zsh/bin/zsh    该公共包确实提供时保留
```

保持公共运行时的原始相对路径、可执行权限、ELF 架构及 package target/version。不从 Codex 桌面应用复制专有组件，不把 Mac 或 Windows 二进制搬来。

准备原始 Codex LICENSE/NOTICE，以及实际附带的 ripgrep、PCRE2、zsh 等原始许可证。`--codex-notices-dir` 中的 `TOOLS-runtime-notices.json` 必须是真实清单：`schema` 为 1，`target`、`codex_version` 匹配 vendor，各 component 记录实际 binary 相对路径、`upstream_binary_sha256` 以及 notices 文件和 SHA-256。通知输入为顶层普通文件并符合当前 license/notice/runtime JSON 复制规则。不要用 Mac 的哈希、编造清单、删掉验证或用一个顶层 LICENSE 代替所有辅助程序声明。契约见 `build_macos.py` 的 `verify_tool_notices`。

单独审阅本机 CPython、wheel 及内建、静态、动态原生库的许可与来源，保留 CPython 和各适用组件的原始声明。PBS Python 的补充通知用匹配的完整 archive、官方哈希及 `collect_python_native_notices.py` 生成，传 `--native-notices-dir`；非 PBS 解释器不能伪造 PBS 元数据。尤其不能把 Mac 的 libedit/readline 结论套用到 Linux，需检查真实 readline/libpython 等依赖以及闭源分发条件。`pip-licenses` 不等于完整原生许可审核；未完成的必要审核必须报告阻塞，不删除许可证或检查来“解决”。

## 原生编译及完整验收

先运行已同步的打包相关测试，包括 `test_packaged_runtime.py`、`test_packaged_hf_runtime.py`、`test_release_kit.py`、`test_release_gitignore.py`，及 release distribution、release paths、cleanup、compiler output 测试；按 fixture 的 `--help` 执行适用的 gate 检查。通过 source/fixture 测试不代表原生 ELF 或真实安装验收通过。

把已验证原件的绝对路径填入下面三个变量，再执行正常完整入口。默认让脚本使用项目外的 build/work 和被 Git 忽略的交付目录：

```sh
# 根据本机实际已准备的原件设置以下变量，不能填假目录。
# RELEASE_CODEX_VENDOR=对应公共 Linux vendor 的绝对路径
# RELEASE_CODEX_NOTICES=原始 tool notices 和真实哈希清单目录的绝对路径
# RELEASE_PORTAL=已批准发布门户 checkout 或完整原样快照的绝对路径
: "${RELEASE_CODEX_VENDOR:?Set the verified native public Codex vendor path}"
: "${RELEASE_CODEX_NOTICES:?Set the verified tool notices path}"
: "${RELEASE_PORTAL:?Set the approved release portal path}"
RELEASE_PUBLIC="$PWD/release-artifacts/v$RELEASE_VERSION/$RELEASE_TARGET"
# 私有源码不进入远程 compiler cache；还须检查实际使用的其他缓存工具。
export CCACHE_DISABLE=1
export CCACHE_REMOTE_STORAGE=''
unset CCACHE_REMOTE_ONLY
export CCACHE_NOREMOTE_ONLY=true
"$RELEASE_PYTHON" scripts/release/build_native.py \
  --target "$RELEASE_TARGET" --version "$RELEASE_VERSION" \
  --codex-vendor "$RELEASE_CODEX_VENDOR" \
  --codex-notices-dir "$RELEASE_CODEX_NOTICES" \
  --portal-path "$RELEASE_PORTAL" \
  --output-dir "$RELEASE_PUBLIC" --jobs 4
```

准备了与解释器匹配的原生通知输入时，另加 `--native-notices-dir <真实绝对路径>`。需要更改中间位置时，`--build-dir` 和 `--work-dir` 指向外部独立私有目录，不能与 public/tools 相互嵌套。内存不足可减少 jobs；不得同时编译同一个 work 目录。

`CCACHE_DISABLE=1` 让 ccache 绕过缓存调用真实编译器，符合本次严格清理要求，见 [ccache 官方说明](https://ccache.dev/manual/latest.html#_disabling_ccache)。这不替代对实际编译环境的检查；若使用其他缓存工具或远程 compiler wrapper，也须禁用远程源码/编译输入传输。报告只记录必要的非秘密配置，不写入账号凭证。

正常完整入口依次完成编译、lazy-import 审计、资源/文档/许可证组装、编译后的 self-check、新鲜 `native-acceptance.json`、实际 TAR.GZ 的解压安装、同版本重装、安装后 shim 的完整验收、实际卸载和独立数据保留检查。只有本次报告与同一包的身份/哈希匹配才导出最终三件套。

`--compile-only`、`--assemble-only` 用于诊断和重试，只产生中间物，不是最终发布。不能手写 passed、沿用旧报告、关闭 gate、只跑 doctor 或只看进程能启动就宣布完成。

验收包含 Web API 流程、文档、表格/绘图、RNA/矩阵/ML 科学子进程、模型切换和恢复、公共 Codex tool host、独立数据位置和安装卸载；还需要实际浏览器打开生产工作区进行交互检查。自动生命周期门槛主要验证同版本重装，真正的跨版本升级/回滚需两份不同已验收版本，不能仅凭同版本重装/fixture 宣称已测。补充检查使用独立 prefix 和合成数据；缺少上一版就如实列明未测项。

检查实际 ELF 动态/静态依赖、RPATH/RUNPATH、GLIBC/GLIBCXX 版本需求及外部绝对路径，不得依赖构建机 venv 或本机开发目录。记录发行版、架构和真实已测试的环境，不把“Codex vendor 用 musl”当成“全部 Linux 无需系统依赖”。不同发行版或更老系统的兼容性须另测，不能宣称所有 Linux 版本兼容。

## 验收成功后的强制清理

正常入口在导出校验完成后调用 `cleanup_release_build.py` 和 `compiler_output.py`。必须复查清理结果，不是仅看到三件套就结束：

1. 三个最终文件与导出 receipt 的身份及哈希一致，`install.sh` 绑定当前 TAR.GZ 的 SHA-256，清理前后包哈希不变。
2. 清理 receipt 为 `completed`，重复 ZIP/TAR、解压 kit、`native-resources`、资源副本及临时 distribution history 已移除，本次 private build 目录已经删除。
3. `compiler-cleanup.json` 为 `removed`，已移除本项目的 `nuitka/entry.build`、`entry.dist` 和所有权标记；`skipped` 不算清理已通过，要核对原因与残留。
4. 对本次产生的临时下载/解压、合成测试 prefix、候选及失败 staging、专用 ccache 和临时 pip/npm 缓存逐项确认归属后清理。全局缓存或其他项目共享缓存不能一键清空，优先预先为本次流程指定独立缓存路径。只操作已确认可丢弃的确切路径，不使用宽泛 `rm -rf`、不递归删除 workspace/work 根目录、用户主目录或文件系统根目录。
5. `frontend/node_modules`、`frontend/dist`、`site` 等本次生成的依赖/构建目录不是交付文件。若确认本任务创建且没有其他任务正在使用，完成验收后清理 disposable 内容；原先已有或正被复用的目录不能擅删，要说明保留原因。
6. 停止自己启动的临时服务并清除合成数据，不碰 `8765`、用户进程或真实数据。卸载验收留下的可恢复安装副本，只在证实属于本次合成测试后清除；不动用户真正安装的历史版本。

保留项目外 `release-records` 中的小型锁文件/报告/构建证据，以及 `distribution-records` 中后续安全替换需要的 ownership receipts。它们不是交付物、不进入 Git。公共 Python/Node/编译工具/Codex 及原始通知输入保存在项目外复用，不作为第四份交付文件。

清理器遇到未知文件、哈希变化、符号链接或所有权不符会保护现场。先排查，不为满足三件套而强删或跳过检查。失败时不得宣布完成；保留定位所需的失败现场，只清理已确认可丢弃的本次临时内容。必须保留大型残留时，说明外部私有路径和未完成事项，不把它当交付文件。

## 最后交付检查和用户操作

用实际版本/target 检查目录，包含隐藏项，不允许额外文件、子目录或符号链接：

```sh
"$RELEASE_PYTHON" -c 'import pathlib,sys; p=pathlib.Path(sys.argv[1]); expected={"LiquidAgent-v"+sys.argv[2]+"-"+sys.argv[3]+"-kit.tar.gz","install.sh","INSTALL.md"}; items=list(p.iterdir()); assert {x.name for x in items}==expected and len(items)==3; assert all(x.is_file() and not x.is_symlink() for x in items); print("Exactly three ordinary distribution files")' "$RELEASE_PUBLIC" "$RELEASE_VERSION" "$RELEASE_TARGET"
sha256sum "$RELEASE_PUBLIC/LiquidAgent-v$RELEASE_VERSION-$RELEASE_TARGET-kit.tar.gz"
sh -n "$RELEASE_PUBLIC/install.sh"
git check-ignore -v -- "$RELEASE_PUBLIC"
git ls-files release-artifacts
git status --short --branch
```

`git ls-files release-artifacts` 必须无输出，其他目录也不能误跟踪安装包/数据/工具。不要向交付目录写第四个独立 SHA256SUMS、报告或日志，哈希已经在安装脚本和说明中，也可在最终回复列出。

还要用最终外层 `install.sh` 实际验证三件套安装和临时解压清理，而不只测压缩包内部安装脚本。采用一次性的独立 prefix，在没有开发 Python/Node 的受控 PATH 下验证完整 Web 和 CLI，并清理合成安装。默认用户操作是：

```sh
sh install.sh
~/.local/bin/liquid-agent                 # 完整本地 Web 工作区
~/.local/bin/liquid-agent cli             # 终端交互
~/.local/bin/liquid-agent update --rollback # 存在上一版时回滚
~/.local/bin/liquid-agent uninstall       # 卸载应用，保留独立数据
```

验收 Web 时使用 `web --port <非8765空闲端口>`，不要照抄默认启动占用保留端口。可用 `sh install.sh --prefix /absolute/dedicated/prefix` 独立安装；不要用用户主目录或文件系统根目录本身作为测试 prefix。安装器保留 shell 配置并提示 PATH 设置，不为验收修改用户 dotfiles。

最后向所有者报告：实际发行版/版本/CPU、源码提交/dirty 状态、完整目标依赖锁和工具版本、验收及许可审核结果、三个文件的绝对路径和 TAR.GZ SHA-256、清理结果、服务全部停止情况和已知 ABI/兼容限制。明确未同步安装包到 Git、未上传 Hugging Face；未测事项如实列明。
