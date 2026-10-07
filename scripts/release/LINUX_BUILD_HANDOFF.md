# Linux 图形安装启动器制作任务

更新日期：2026-10-07。把本文件交给原生 Linux 桌面电脑上的 Codex：

> 请完整阅读 `AGENTS.md`、`scripts/release/GUI_INSTALLER_REQUIREMENTS.md`、`scripts/release/LINUX_BUILD_HANDOFF.md` 及引用的实际源码，按本文件完成 Linux 原生运行时、图形安装启动器、安装后的命令行入口、真实验收和清理。安装体验沿用已接受的 Windows 图形界面，并采用最新嵌套布局：选择父目录后只创建 LIQUID-Agent，里面创建 Temp 与 Data，模型放 Data/models；程序区与它们分开管理。界面为英文品牌界面，保留可选本地模型，只有安装和卸载；自动配置当前用户 PATH；用 liquid-agent 打开 Web，用 liquid-agent cli 打开 CLI。更新只替换自有程序区，普通卸载保留全部 Data/Temp、models 及安装容器，不让用户手动删数据。先完成缺少的 Linux 实现再打包，不把现有命令行三件套当作最终图形安装器。可以准备必要的官方构建工具；安装应用不使用 sudo，不关闭系统安全检查。交付通过验收的单文件图形安装器和英文说明，不上传、不发布、不将二进制提交 Git。

> 卸载增加默认未勾选、仅 Uninstall 可用的 `Completely uninstall (delete Data, Temp, models and saved settings)`。普通卸载保留全部 Data/Temp 和容器，明确勾选才删除已确认安装容器内程序、数据、模型、设置、临时文件及自有 PATH，移除容器；有清楚删除说明，不增加重复确认。拒绝危险目标、链接逃逸、根实体变化或运行中安装。彻底卸载成功不重建 Temp/日志目录，View log 可禁用；维护 flag 只允许卸载。实测两种卸载、默认未选和安装时禁用。

本文件取代原 Linux 文档的最终“运行 sh install.sh 三件套”要求；原生编译、原始许可证、门户保护、完整运行时验收和清理要求继续有效。本次文档编写没有在 Windows 上生成或验收 Linux 安装包。

## 1. 分清已有能力和待实现部分

| 当前仓库已提供 | 本任务必须新增或调整 |
| --- | --- |
| `build_native.py` 原生 `linux-x64` / `linux-arm64` 完整 Web + CLI 编译和验收 | Linux 图形安装器、Linux portable 安装引擎及其构建入口 |
| `build_cli_kit.py` 生成 TAR.GZ、shell 安装卸载和旧 POSIX launcher | 单一安装容器内嵌套 Temp/Data、自动用户 PATH、自动 Web 端口与关闭生命周期 |
| `build_distribution.py` 导出已验收的旧三件套并保留溯源记录 | 图形安装器的精确身份绑定、独立验收和两文件导出 |
| native `local-models` 管理器和现有 Web 页面关闭协议 | GUI 模型选择调用、进度、下载失败状态及 Linux 真实验证 |
| Windows C# GUI/launcher 和品牌资源可作为行为参考 | 原生 Linux 实现；不能把 Windows EXE、C# WinForms 或注册表逻辑搬来执行 |

现有 POSIX launcher 没有实现本任务的完整新契约：旧说明默认端口为 8765，安装器只提示 PATH，而且安装结构不同。`release_acceptance.py` 的 `--installed-user-data-dir` / `--installed-temp-dir` 验证当前限制为 Windows；必须扩展成真正的 POSIX 存储验证并补测试，不能直接复制参数后声称 Linux 通过。不要编造“已存在”的 Linux GUI 脚本、模板、参数或 passed 报告。

## 2. 最终交付和支持范围

每个目标分别交付到 `release-artifacts/v<VERSION>/linux-<CPU>-setup/`，严格两个普通文件：

```text
LIQUID-Agent-<VERSION>-linux-<CPU>.run
INSTALL.md
```

`<CPU>` 为 `x64` 或 `arm64`，分别使用原生匹配架构的 runner；版本来自 `pyproject.toml`。`.run` 必须是可执行的原生 GUI ELF，内嵌完整已验收运行时与安装所需资源，不是弹出终端要求用户输入命令的 shell 脚本，也不是在线下载应用主体的安装器。

推荐实现：C/C++ + GTK 3 图形外壳，附加受哈希约束的原始 TAR.GZ payload，由原生解包引擎安装。第一版以 **Ubuntu 22.04 系桌面环境、glibc 2.35、GTK 3.24** 为构建和验证基线；这些是选定的工程基线，不是对所有 Linux 的兼容承诺。编译、运行时依赖及最低 CPU 指令要求必须据实际 ELF/wheel 核对，若无法满足基线，明确调整支持声明和验证环境，不能写“所有 Linux 通用”。

Ubuntu 官方的 Jammy 包资料可核对该基线的系统库版本；固定实际使用的安全更新版，不为兼容性退回过时补丁。[Ubuntu libc6](https://packages.ubuntu.com/jammy-updates/libc6)、[Ubuntu GTK 3](https://packages.ubuntu.com/en/jammy/amd64/libgtk-3-0)

运行侧允许明确声明并验证的系统 glibc、GTK/GLib、libarchive 及图形后端依赖；记录真实动态依赖。应用主体离线安装和运行不得依赖开发版 Python、Node、npm、conda、编译器或在线包解析。缺少桌面库时应提供准确的系统依赖说明，安装器不暗中运行包管理器或 sudo。审阅许可后如选择随包附带库，需要重新审计实际链接和许可证，不随意静态链接 glibc/GTK。

GTK 的 X11 与 Wayland 后端有各自运行条件；在声明支持的真实桌面会话分别验收，不能仅用 headless/container 测试替代。[GTK 官方运行说明](https://docs.gtk.org/gtk3/running.html)

Linux 下载文件可能没有 executable bit，文件管理器也可能限制双击执行；`INSTALL.md` 应说明通过属性允许执行，或仅首次执行 `chmod u+x <安装器文件>` 后再双击。不能保证任意浏览器、文件管理器、挂载方式都下载即双击；`noexec` 挂载不允许直接执行，应换到用户可执行目录，不修改系统挂载安全设置。[Linux execve 手册](https://man7.org/linux/man-pages/man2/execve.2.html)

不引入系统包注册、桌面快捷方式、`.desktop` 应用菜单安装、systemd 服务、登录自启动、系统 PATH 或 `/usr/local/bin` 写入。最终 GUI 安装器没有 FUSE 挂载要求；如果实现方案变更为 AppImage，要重新处理其实际 FUSE/提取运行依赖并验证，不能仅改扩展名。[AppImage 官方 FUSE 说明](https://docs.appimage.org/user-guide/troubleshooting/fuse.html)

## 3. 界面和安装行为

界面默认英语。顶部显示原版 Logo 和专属字样，使用下列项目原件，不以普通字体重写品牌：

```text
assets/images/liquid-agent-drop-logo-v3.png
assets/images/liquid-agent-wordmark.png
```

Logo SHA-256：`222509ad46862c6ca174719f525358e0498bc4a8ef9de688e67c859d9c302b02`。
Wordmark SHA-256：`43f85fa46f2b4a17a3d668e89801115fb14247d94c72517492285fb0f9ba9e19`。
使用完整原始 alpha PNG 的可见区域显示字样，不改原件、不安装系统字体、不截掉字母。若同步版本缺少原件，从所有者批准的 release 门户取回相同原件并核对哈希；门户保持只读。

| 可见内容 | 必须满足的行为 |
| --- | --- |
| `Installation location (parent folder)` + `Browse...` | 选择一个用户可写的绝对父目录；建议默认 `~/Applications`，展开后显示绝对路径 |
| Application / Temporary files / Data 路径预览 | 只创建 `<父目录>/LIQUID-Agent` 安装容器，临时文件为其下 `Temp`，数据为其下 `Data` |
| `Operation` | 仅 `Install` 和 `Uninstall`；安装同时承担重装与新包覆盖更新 |
| `Optional local AI models` | 原生现有模型目录中的多选项，默认不选；显示估算下载体积和工作内存 |
| `Install` 或 `Uninstall` | 执行当前操作；卸载时禁用模型选择 |
| `Completely uninstall (delete Data, Temp, models and saved settings)` | 默认未勾选，仅 Uninstall 显示/启用；Install 隐藏/禁用并清除，勾选后删除已确认安装的全部数据与容器；显示清楚永久删除说明 |
| 状态文字、进度或等待画面、`View log`、`Close` | 处理耗时阶段；结束后显示真实结果，可手动关闭 |

没有启动应用、再次执行、回滚、桌面快捷方式、是否加入 PATH、Web port 等按钮或选项。完成后移除/禁用动作按钮；`View log` 不得执行应用。界面不能因后台工作阻塞不响应，进度不能在关键步骤尚未完成时显示成功。

安装只需普通用户权限。GUI 安装启动器也用于卸载，用户再次打开下载的同一安装器、选择原父目录后卸载；不要让用户猜测该删除哪些目录。未勾选彻底卸载时只卸载程序与它拥有的命令/PATH 配置，保留 `LIQUID-Agent/Data`、全部 Temp、models、研究结果、凭证与任务记忆。因此普通卸载后安装容器可保留；完成页与英文说明明确说明，不要求手动删除数据来完成卸载。

用户明确勾选彻底卸载才删除该已确认安装的程序、Data/Temp、models、保存设置、自有 PATH 与整个安装容器。勾选及其明确说明即授权，不新增重复确认；安装操作不能继承或使用该值。维护 flag 只适用于 Uninstall，与 Install 同用要拒绝。成功后不重建 Temp、日志或任何已删目录，无日志时禁用 View log 并显示内存中的完成结果。

新版本通过下载新的完整安装器并选择同一父目录执行 `Install` 更新；无需额外 Update GUI。必须识别、核验旧安装的 receipt/版本/完整清单，并安全替换应用。不同版本之间的数据、模型和 CLI 都要保留。未识别的旧命令行布局不得被当成此 GUI 安装直接覆盖；若支持旧套件迁移，先实现、记录并验证明确迁移方案，否则给出准确的保留现场提示。

支持旧兄弟目录布局迁移时，绑定旧 receipt、目录实体、完整内容和未运行状态；仅在目标 Data 没有冲突、迁移内容及新入口通过核验后，才移除确定为空且仍属该安装的旧目录。不能按名字认领、合并非空 Data 或删除未知数据；不支持的布局应保护现场并明确报告。

## 4. 安装引擎和文件保护

安装前检查目标 CPU、ELF ABI、用户权限、磁盘空间、可执行挂载及所选目录。拒绝父目录为 `/`、用户 home 本身、workspace 根、安装器所在目录或其它不合适的专用目录；没有安装身份的现有 `LIQUID-Agent` 文件夹不能覆盖。支持带空格和 Unicode 的普通目录；路径中的换行、NUL、PATH 分隔符 `:` 等无法安全表示的情况，在写入前明确拒绝。

路径检查不能先 `realpath` 再忘记原始符号链接：逐层 `lstat`，绑定目录 fd、设备号/inode 和文件哈希，防止 symlink/rename 竞态、跨设备移动或外部路径写入。应用入口、ownership receipt、PATH 配置必须是普通文件；发生未知文件、编辑、硬链接、链接替换、身份变化、只读/正在使用时拒绝并保留现场。payload 原有并已审计的内部相对 symlink/hardlink 可以保留，必须闭合在 payload 内，不能禁止合法 Linux 运行库链接后悄悄删库。

先验证整个内嵌 archive、目标、manifest、native 和 launcher 身份；拒绝重复成员、绝对路径、`..`、控制字符、特殊文件、越界或循环链接。使用 libarchive 时启用适用的 `ARCHIVE_EXTRACT_SECURE_NOABSOLUTEPATHS`、`SECURE_NODOTDOT`、`SECURE_SYMLINKS` 等保护，并额外执行完整成员/链接闭合检查；这些 flags 不能替代产品清单验证。不要使用会删除未知链接或恢复 owner/setuid 的选项。[libarchive 原始 API 定义](https://github.com/libarchive/libarchive/blob/master/libarchive/archive.h)

`<parent>/LIQUID-Agent` 是长期安装容器，`Data` 和 `Temp` 位于其中，但在版本化受管 payload 外。现有用户数据/缓存环境变量支持显式路径，不要求它们与安装容器互为兄弟；仍须验证真实 native 的行为。程序清单不包含 Data/Temp，也不允许程序区与二者重叠；安装、更新和普通卸载不能把整个安装容器 rename、替换或递归清空。只有明确选择彻底卸载并通过归属/安全核验时才能删除容器。

事务要求：在容器内同挂载的专属 Temp 中构造短唯一新应用 stage → 验证清单、执行 native `--self-check` → 再核验旧应用、活动进程和路径身份 → 原子切换受管程序区 → 写入精确受管 PATH → 删除核验无变化的旧 owned backup。Temp 中的 stage、backup、锁和日志不能随切换消失。切换或 PATH 失败必须恢复可用的旧应用和未被并发编辑的 PATH 内容；禁止在旧程序已经破坏后只显示笼统“安装失败”。

锁住单个父目录的安装/卸载操作，避免两份安装器同时改同一目录；每次提交/回滚重新验证身份。POSIX 的可执行文件正在运行时可能仍可 rename/unlink，不能以“删除成功”代替进程状态检查。只检查并处理能证实属于该安装的进程，拒绝正常用户运行中的应用并提示关闭，不用宽泛 `pkill`、`killall` 或强制杀掉浏览器/其它服务。

彻底卸载前核验 receipt、规范绝对安装容器和 device/inode 等根实体身份，并在各删除阶段重新验证。危险目标、符号链接/junction 逃逸、根身份变化、外来安装或运行/占用状态必须拒绝，不跟随 Data/Temp 内外部链接、不扩大到父目录或旧兄弟数据，不通过改 ACL/系统权限或强杀进程绕过。

用户数据使用现有环境契约：`LIQUID_AGENT_USER_DATA_DIR` 与 `LIQUIDBIOPSY_CONFIG_DIR` 均为 `<parent>/LIQUID-Agent/Data`；`TMPDIR` 和 Matplotlib/cache 等指向 `<parent>/LIQUID-Agent/Temp`。Data 采用当前用户私有权限；不递归改已有研究数据的权限，不把配置、密钥、模型或记忆放入可替换程序区。

## 5. 自动命令入口和 Web / CLI

新 Linux launcher 必须独立于开发 Python/Node，入口位于 `LIQUID-Agent/bin/liquid-agent`。原始 accepted runtime/native 字节不因包装器修改而改变；新 launcher 的源码、编译器、配置和哈希单独绑定。保留旧 POSIX launcher 的合法 aliases、portal、assistant convenience syntax、相对路径语义、参数边界、stdin/stdout/stderr 和退出码；不使用 shell `eval` 拼接用户参数。

`liquid-agent` 无参数时立即输出明确的英文启动提示，然后验证实际已安装 runtime，自动选择未占用的 loopback 端口，排除所有者保留的 **8765**，输出最终 URL，服务就绪后打开默认浏览器。验证/启动失败必须及时显示原因并非零退出，不能一直无提示等待。保留显式命令行 `web --port` 的现有专业用户能力；安装界面不暴露端口。

端口获取需要防竞态和有界重试；可复用绑定当前 Data 身份的安全端口记录，已占用时换另一个空闲端口。不能连入别的应用、写随机用户文件、监听 `0.0.0.0` 或占用 8765。两个不同安装的服务需要隔离，重复启动行为必须有明确测试。

Web 启动设置现有 `LIQUID_AGENT_EXIT_ON_PAGE_CLOSE=1`，复用 native 和前端的页面登记/心跳/关闭协议；关闭最后一个登记的页面后有界退出并释放端口。刷新或关闭其中一个标签不能杀死仍在使用的其它页面；浏览器崩溃、首次打开失败、从未登记页面、Ctrl+C 的边界要测试。不能把“启动浏览器命令的进程退出”误当成用户关闭页面，更不能杀默认浏览器全部进程。

默认浏览器打开可复用 native 的既有 opener，或原生调用桌面 URI 打开机制；`xdg-open` 适用于桌面会话，应以普通用户运行，并检查失败。没有默认浏览器时给出已就绪的 URL 和准确提示，不伪造打开成功。[xdg-open 官方说明](https://portland.freedesktop.org/doc/xdg-open.html)

`liquid-agent cli` 必须仍进入真实终端交互，保留帮助、交互输入与退出；不能因为 Web 为默认而删除 CLI。机器可读命令与 JSON 输出不得混入无参数启动提示。高级命令及显式端口参数的既有语义继续保持。

PATH 默认自动配置，不能只显示让用户手动执行 export。Linux 没有 Windows HKCU PATH：使用当前用户 shell 的专属标记块，加入绝对 App/bin，去重但保留其它 PATH 项目和顺序。标记包含安装身份；记录原始字节、文件类型/权限、块内容及精确修改范围，原子写入前重新验证。保持现有内容，不能重写或 source 任意 dotfile、使用 `$HOME` 作临时变量、写 `/etc/profile`，或破坏用户已有 liquid-agent 命令而不报告冲突。

Bash 验收必须覆盖交互 non-login 的 `.bashrc` 和 login 的实际首个可读配置文件（按 `.bash_profile`、`.bash_login`、`.profile` 顺序）；不要新建 `.bash_profile` 导致原 `.profile` 不再加载。zsh 使用实际 `$ZDOTDIR` 中 `.zprofile` / `.zshrc` 并检查相关覆盖；不要假定修改 `.profile` 对 zsh 有效。按实际默认 shell 和声明支持范围实现，fish 等额外 shell 需专门的配置/卸载测试，不能写未经验证的通用承诺。[Bash 官方启动规则](https://www.gnu.org/software/bash/manual/html_node/Bash-Startup-Files.html)、[zsh 官方启动规则](https://zsh.sourceforge.io/Doc/Release/Files.html)

更新只维护同一安装的 owned block。卸载只移除仍与 receipt 匹配的块，保留并发编辑与安装前已有相同 PATH 项；用户改过受管块则保护并解释，不拿整份旧文件覆盖现状。打开新终端后应能直接运行命令，已有终端环境无法从其它进程追改，结束界面说明 `Open a new terminal`，并提供安装路径中的完整入口用于诊断。

## 6. 可选本地模型必须使用真实 native 管理器

从本次发布实际 `local_setup.py` / local-model catalog 和 Windows 已接受选择中提取受审阅的模型项、tag、体积、内存及运行器策略；核对新 Linux native 输出，不猜型号、不改云端默认、不安装未经审阅的最新运行器。当前受审阅候选包括 Qwen 3.5 4B/9B、Qwen 3.8 27B、Muse Glimmer 30B，精确 tag 和实际平台支持以同步源码为准。

创建 `LIQUID-Agent/Data/models`，受管 Ollama 使用 `models/ollama`。所有 App 自检和本地模型子进程须使用同一 Data/Temp 环境；先查询已注册模型，跳过完整存在的选中项；冲突的外部运行器/端口/store 不覆盖。没有选择时不下载模型或额外 runtime，也不改变已有配置。

以下是仓库已有的 native 参数，不是新增安装器参数；实际二进制通过校验后，用 argv 调用并处理 JSON/报告：

```sh
liquid-agent local-models list
liquid-agent local-models setup --models-dir "$MODEL_STORE" --model qwen3.5:4b --dry-run
# 仅 GUI 用户明确选中、计划/内存/磁盘检查通过后：
liquid-agent local-models setup --models-dir "$MODEL_STORE" --model qwen3.5:4b --install-runtime --yes
```

`MODEL_STORE` 是实际选中父目录下 `LIQUID-Agent/Data/models/ollama`；支持重复 `--model`。模型安装前显示将下载哪些内容及需要网络，用户勾选后点击 Install 就是对该选择的授权，无需再制造复杂命令流程。显示真实阶段/进度，验证刷新过的安装报告、模型文件和注册结果；不能只创建目录或 fake success。

应用成功、可选模型下载失败时显示 `Application installed. Optional local model setup did not finish.`，区分失败阶段，保留已安装应用和原数据，允许关闭后重新打开安装器处理。网络中断、磁盘/RAM 不足、损坏下载和重复安装要有界结束并可诊断，不声称模型已经可用。

## 7. 原生构建前的准备

在已同步 release 仓库根目录记录 `git status --short --branch`、`git remote -v`、`git rev-parse HEAD`、`uname -s`、`uname -m`、发行版版本、glibc、CPU 特性和用户已有改动。确认私有 origin 为 `LCRC-AI/liquid-agent-release`；保护 dirty 内容，不强制 reset/覆盖同步。不能在 Windows/Mac 交叉编译后声称 Linux 通过，WSL/container 记录仅限那个环境。

完整阅读 `README.md`、`build_native.py`、`build_macos.py`、`build_cli_kit.py`、`release_gate.py`、`finalize_release.py`、`release_paths.py`、`build_distribution.py`、`cleanup_release_build.py`、`compiler_output.py` 和 Windows portable GUI/launcher；`build_macos.py` 为 Linux 提供共用编译/资源函数，不代表 Linux 要构建 Mac 包。

门户要求所有者批准的只读 `liquid-agent-wiki` 原件，至少包含 `docs/release-terms.md`、`docs/getting-started/installation.md`、`frontend/src/LiquidPortal.tsx`、`mkdocs.yml`，记录前后哈希并保留 waitlist、usage agreement、路由、链接、语言和 assets。缺原件时取得正确私有来源/快照，不猜地址、造协议或使用 development 门户替代。

只从此 release checkout 打包，不引入未经批准的大规模科学升级。保持 GPT-6 Luna 默认、模型切换连续性、隐私及 native 协议边界。安装器变更仅处理包装、安装、启动、必要验收，不顺带改科学行为或门户。

准备独立 CPython 3.12、原生 GCC/Clang、ELF 审计工具 `readelf`/`objdump`/`file`/`patchelf`、构建用 Node/npm、Git、标准 shell/coreutils/tar/gzip、GTK/GLib/libarchive 开发头文件和 `pkg-config`。来源、版本和许可固定并记录，不复制 Codex 桌面应用内部运行时作为分发依赖。[Nuitka 官方手册](https://nuitka.net/user-documentation/user-manual.html)、[GTK 官方构建说明](https://docs.gtk.org/gtk3/building.html)

工具和 build/GUI candidates 位于 workspace 外独立目录；工具默认 `~/.local/share/lcrc-release-tools`，work 默认 `~/.cache/lcrc-release-build/<项目名及路径哈希>`，可通过现有 `LCRC_RELEASE_TOOLS_DIR` / `LCRC_RELEASE_WORK_DIR` 改。禁止使用 home/root/workspace 本身作为删除目标或经过未知链接。旧 native exporter 和新 GUI staging/历史需与各自 public 输出同挂载，不能用跨设备复制后强删掩盖原子 rename 失败。

原生架构准备模板（先核对实际已安装 Python）：

```sh
set -eu
python3.12 -c 'import platform,struct,sys; print(sys.executable,sys.version,platform.machine(),struct.calcsize("P")*8)'
RELEASE_TARGET=$(python3.12 -c 'import sys; sys.path.insert(0,"scripts/release"); from build_native import native_platform; print(native_platform())')
case "$RELEASE_TARGET" in linux-x64|linux-arm64) ;; *) printf '%s\n' 'Need a native Linux runner' >&2; exit 1 ;; esac
RELEASE_TOOLS=$(python3.12 -c 'import sys; sys.path.insert(0,"scripts/release"); from release_paths import build_tool_root; print(build_tool_root())')
RELEASE_VENV="$RELEASE_TOOLS/python/$RELEASE_TARGET/venv"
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

已有 venv 先确认可复用，不删除重建。Linux 不使用 Mac venv 或 `requirements-macos-arm64.lock`。第一轮仅参考已审阅 `macos-arm64-constraints.txt` 基线，在 Linux 原生解析并保存目标完整锁；该基线不保证 Linux wheels：

```sh
"$RELEASE_PYTHON" -m pip install --no-cache-dir \
  -c scripts/release/macos-arm64-constraints.txt \
  '.[web,docs,ml,assay-tables,tools,skills,local]' \
  Nuitka ordered-set zstandard pip-licenses pytest
"$RELEASE_PYTHON" -m pip check
export LIQUID_AGENT_PYTHON="$RELEASE_PYTHON"
npm --prefix frontend ci
npm --prefix frontend run build
test -f frontend/dist/index.html
test -f frontend/dist/docs/index.html
```

Node 22 是当前 CI 基线；记录实际 Node/npm。不能只建 Vite 而跳过文档，不能交付开发服务器。缺 wheel/系统库需记录最小兼容改动，不大规模升级依赖、删除科学模块或忽略 `pip check`；后续用已经验收的 Linux 完整锁。

从明确版本的公开 `@openai/codex` 平台包准备 vendor：x64 的 target 为 `x86_64-unknown-linux-musl`，arm64 为 `aarch64-unknown-linux-musl`，保留 `bin/codex`、`bin/codex-code-mode-host`、`codex-path/rg`、`codex-package.json` 和实际提供的 zsh。保留原始相对路径、架构和 executable bit；musl vendor 不等于整个科学 runtime 都是 musl 通用程序。

保留公共 Codex、ripgrep/PCRE2/zsh 等真实 LICENSE/NOTICE 和匹配 target/version/binary SHA 的 `TOOLS-runtime-notices.json`，通过当前 `verify_tool_notices` 契约。审阅 CPython、wheel、真实 libpython/readline/其它静态动态库、GTK/GLib/libarchive 等许可证和可分发性；`pip-licenses` 不能替代原生许可审核。PBS 补充通知仅用匹配原 archive/hash 的 `collect_python_native_notices.py`；非 PBS 不能伪造其元数据。必要许可审核未完成就是未完成，不删检查。

## 8. 先取得真实 accepted Linux payload

现有完整入口及参数仍用于先取得原生 accepted payload；它会导出旧三件套，这是本任务下游 GUI 包装的验证输入，不是最终 GUI 交付。两个目录分开，不能改旧 exporter 的三文件规则绕过验收：

已有同一 Linux 架构且与当前授权 release 身份匹配的 accepted 原件时，可以在完整核对 archive、编译输入、原始报告和 receipt 后复用 immutable native；重新编译了 native 则重跑完整原生门槛。不论是否复用，新 GUI、launcher、实际安装和产品运行都需要本次新鲜验收，旧报告不能替代新包装器的成绩。

```sh
: "${RELEASE_CODEX_VENDOR:?Set the verified native public Codex vendor path}"
: "${RELEASE_CODEX_NOTICES:?Set the original tool notices path}"
: "${RELEASE_PORTAL:?Set the approved release portal path}"
RELEASE_NATIVE_PUBLIC="$PWD/release-artifacts/v$RELEASE_VERSION/$RELEASE_TARGET"
RELEASE_GUI_PUBLIC="$PWD/release-artifacts/v$RELEASE_VERSION/$RELEASE_TARGET-setup"
export CCACHE_DISABLE=1
export CCACHE_REMOTE_STORAGE=''
unset CCACHE_REMOTE_ONLY
export CCACHE_NOREMOTE_ONLY=true
"$RELEASE_PYTHON" scripts/release/build_native.py \
  --target "$RELEASE_TARGET" --version "$RELEASE_VERSION" \
  --codex-vendor "$RELEASE_CODEX_VENDOR" \
  --codex-notices-dir "$RELEASE_CODEX_NOTICES" \
  --portal-path "$RELEASE_PORTAL" \
  --output-dir "$RELEASE_NATIVE_PUBLIC" --jobs 4
```

有解释器匹配的通知时另加现有 `--native-notices-dir <真实绝对路径>`；`--build-dir`、`--work-dir` 仅指独立 private 目录。读实际 `--help`，失败不得接着包装。`--compile-only` / `--assemble-only` 只用于诊断，不是 accepted release。禁用其它远程 compiler wrapper/cache 的私有源码上传；[ccache 官方禁用说明](https://ccache.dev/manual/latest.html#_disabling_ccache)。

正常入口验证 lazy imports、生产 Web/docs、原始许可、compiled self-check，产生新鲜 `native-acceptance.json`，从实际 TAR.GZ 解压安装、同版本重装、完整 installed runtime 验收、卸载与独立数据保留。沿用现有相关 release、packaged-runtime、distribution、paths、cleanup、compiler-output 测试和 gate fixture。不能只看 ELF 能启动或只跑 doctor 就宣布通过。

记录 accepted TAR.GZ、manifest、native/build/source/compiled inputs、安装报告和 ownership receipt 的精确哈希及路径；保留 canonical records。现有完整入口会清理私有中间物，新 GUI builder 必须从保留下来的 accepted archive 与 records 获取绑定，不依赖已经删掉的解压 kit。不得重写 native 文件和 payload 清单后借用旧报告。

审计全部 ELF 的目标、动态依赖、GLIBC/GLIBCXX 要求、RPATH/RUNPATH、外部绝对依赖和 CPU 指令基线；不能引用开发 venv/workspace 或 Windows/Mac 二进制。更老 glibc、Alpine/musl、未测试发行版或架构不能宣称兼容。

## 9. 新 GUI 构建、验收与导出入口

在仓库新增 Linux GUI/launcher、builder、exporter、fixtures 和 POSIX 已安装存储验证，记录它们的真实文件名/参数，并同步更新 README/本文件。这里不给不存在脚本编造可执行命令；实际实现后的 `--help` 与测试才是构建入口。共享契约从 `GUI_INSTALLER_REQUIREMENTS.md` 引用，平台业务不复制 Windows 注册表或进程 API。

GUI builder 输入必须为第 8 节准确 accepted archive、distribution receipt 和必要 records，独立校验；附加原始 payload、品牌图、原生 launcher 和必要通知，写入长度/偏移/哈希绑定，验证成品自身而不仅源文件。编译器、GTK/libarchive 依赖、配置、源码 SHA 和新 launcher SHA 与 immutable native SHA 分开记录。扩展 exporter 验证 GUI、本次实际安装报告及清理状态后，再原子导出两个文件；旧合法发布物不能被未验收包覆盖。

验收要覆盖真实 GUI 用户操作以及同一引擎的自动化故障测试，至少包括：

| 范围 | 必须留下的证据 |
| --- | --- |
| GUI | 实际点击 Install/Uninstall；文件管理器执行条件、英语、原版品牌图、模型行、路径预览、两个操作、进度/结束/关闭；彻底卸载 checkbox 默认未选、仅卸载启用且 Install 隐藏/禁用并清除；没有 PATH/shortcut/port 或启动选项 |
| 离线安装 | 不选择模型，在无 Python/Node/开发环境的受控 PATH 和专用 HOME 下真实安装；自检、主体 hash、权限/ABI 通过 |
| 更新 | 同版本重装；两份不同真实 accepted native 版本更新与 Data/models/CLI 保留；缺上一版就明确未测，fixture 不能冒充真实跨版本 |
| 原始旧套件 | 只有实现明确迁移支持才测试旧 TAR.GZ 套件 → GUI，不能把不同布局不经核对删除 |
| 故障 | archive 损坏、未知/编辑/链接/硬链接/只读文件、并发安装、忙进程、缺权限、空间不足、原子切换失败、PATH 失败恢复 |
| PATH | 带空格/Unicode，Bash login/non-login、声明支持的 zsh，重复安装去重、既有入口冲突、dotfile 并发编辑保护和卸载只移除 owned block |
| 启动 | 新终端真实 `liquid-agent`，立即提示、unused loopback port、URL/HTTP 健康、正确 Data/Temp、8765 未被占用、实际默认浏览器打开 |
| Web 生命周期 | 最后页面关闭退出；两标签只关一个/刷新不误退出；端口冲突、两安装隔离、浏览器失败/崩溃、Ctrl+C 有界处理 |
| CLI | 真实 PTY `liquid-agent cli` 帮助、输入和退出，quoted args/stdin/cwd/退出码及机器 JSON 输出不污染；升级卸载未漏 CLI |
| 模型 | native dry-run、GUI tag 绑定与选择、已有模型跳过、内存/磁盘/网络错误、报告与注册验证；无选择没有下载流量 |
| 普通卸载与数据 | 实际嵌套 Temp/Data、权限、存储 validator；切换不移动 Temp stage/backup；未勾选时卸载程序区/owned PATH，Data/Temp/models/哨兵/结果保留，可安全重装 |
| 彻底卸载 | 明确勾选后程序、Data/Temp、模型、设置、owned PATH 与安装容器消失，父目录及外部数据不变；成功不重建 Temp；flag 只卸载有效；实测危险目标/链接/根变化/运行中拒绝 |
| 原生主要功能 | 使用新 installed launcher 运行适用的完整 native/科学验收，生产 Web/docs、表格/图、RNA/矩阵/ML、连续性与公共 Codex tool host |

验收隔离 HOME、父目录、临时浏览器 profile 和所有 env/路径；不要改真实用户 dotfile 或读取真实 API 凭证/患者数据。主要功能自动验收默认不发送外部模型生成；额外真实 LLM 测试仅在用户另行授权有效测试凭证后进行，禁止写凭证到日志、报告或包。真实本地权重/推理需要单独可用预算和验证；只跑计划/fixtures 不得称为实际大模型下载/推理通过。

为每个等待设合理上限并保留失败日志；用唯一的合成数据确认存储隔离。自动化控制自建隔离浏览器，关闭只处理自身 profile/PID，禁止终止用户常用浏览器。安装器退出后 App 不应自动启动；真实 Web 启动验收从新终端发起，服务走现有页面关闭协议退出，结束验证无残留监听/子进程。

`native-acceptance`、新 `gui-install-acceptance`、PATH/lifecycle、CLI/Web、storage、模型计划/可选实际下载及清理报告分别绑定实际 wrapper/launcher/native/payload；fresh GUI installed 测试不能借用旧 CLI 套件安装报告。记录哪些系统/桌面/浏览器被真实测过，以及未测 ABI、发行版、跨版本、权重情况。

## 10. 清理与最终检查

完成导出后复核现有 native `cleanup_release_build.py` receipt 为 completed、`compiler-cleanup.json` 为 removed，并检查原始 archive 哈希不变；skipped 或失败不能算通过。新 GUI 工具也要产生精确 ownership/清理记录，不能绕过已有清理器或为满足两文件而删 canonical provenance。

删除本任务确认归属的解压 payload、GUI/native stage、失败候选、备份、合成安装/Data、独立 browser profile、临时下载/测试 helper、专用 npm/pip/compiler cache；停止自身服务与模型 runtime。逐项检查身份/哈希/类型和实际子项，未知文件或链接保护并报告；不要宽泛 `rm -rf` home、workspace、work 根目录、全局缓存，不能删用户既有应用/数据。

仅清理本任务创建且无其它任务使用的 `frontend/node_modules`、`frontend/dist`、`site` 等生成物。工具、原始通知、必要依赖锁、canonical accepted records 和安全后续替换 ownership receipt 可在项目外保留复用；说明它们为何保留，不能声称这些证据也已删除。

第 8 节旧 native 三件套是独立 accepted 输入/发布记录，若决定归档或移出本次临时副本，需验证来源/哈希/所有权并保留后续复现所需原件与 receipt；不要在原 public native 目录未经核对删除。最终给用户主下载链接是 `linux-<CPU>-setup` 的 GUI 两件套，不是那个旧三件套。

用实际版本/target 检查最终目录（包含隐藏项）：

```sh
"$RELEASE_PYTHON" -c 'import pathlib,sys; p=pathlib.Path(sys.argv[1]); cpu=sys.argv[2].removeprefix("linux-"); expected={"LIQUID-Agent-"+sys.argv[3]+"-linux-"+cpu+".run","INSTALL.md"}; items=list(p.iterdir()); assert {x.name for x in items}==expected and len(items)==2; assert all(x.is_file() and not x.is_symlink() for x in items); print("Exactly two ordinary GUI distribution files")' "$RELEASE_GUI_PUBLIC" "$RELEASE_TARGET" "$RELEASE_VERSION"
GUI_INSTALLER="$RELEASE_GUI_PUBLIC/LIQUID-Agent-$RELEASE_VERSION-$RELEASE_TARGET.run"
test -x "$GUI_INSTALLER"
sha256sum "$GUI_INSTALLER"
file "$GUI_INSTALLER"
git check-ignore -v -- "$RELEASE_GUI_PUBLIC"
git ls-files release-artifacts
git status --short --branch
```

最终成品复制到新的干净位置，再实际打开 GUI 安装、从新终端进入 Web/CLI、关闭退出、卸载并清理；成品与 receipt 的字节数/SHA 必须一致。`INSTALL.md` 用英语写支持基线、双击/首次可执行权限、父目录、模型网络条件、更新、卸载保留数据、新终端命令与失败诊断，不能引用旧默认 8765 或要求手动配置 PATH。
说明中列出 `LIQUID-Agent/Temp`、`LIQUID-Agent/Data` 和 `Data/models`，明确默认普通卸载保留全部 Data/Temp 与安装容器；实测该保留容器上再次安装不丢数据。另写明仅明确勾选彻底卸载时永久删除该安装的数据、模型、设置和容器。

最后报告实际 Linux/桌面/CPU/浏览器、源码提交及 dirty 状态、工具/锁/许可、两个文件绝对路径与 SHA、真实验收结果、清理完成情况及明确未测项。安装包、权重、研究数据、凭证、记忆、编译产物不进 Git；不使用 `git add -f`/LFS/Release 绕过，不上传 Hugging Face，不发布或改变门户。
