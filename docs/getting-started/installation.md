<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Installation

The first setup needs an internet connection. You can open the workbench before choosing a model or entering an API key. Allow the setup window to finish downloading the tools and building the interface.

## Download and install

1. [Download the LIQUID-Agent source ZIP](https://github.com/LCRC-AI/liquid-agent-release/archive/refs/heads/main.zip). You can also open the [project on GitHub](https://github.com/LCRC-AI/liquid-agent-release) and choose **Code → Download ZIP**.
2. Extract the ZIP. Move the whole extracted folder to a permanent location such as Documents. Open the folder containing `README.md`. Keep this folder in place after installation.
3. Follow the row for your computer.

| Computer | First time | Next time |
| --- | --- | --- |
| Mac | Double-click `install_liquid_agent.command`. A Terminal window opens. | Double-click `start_liquid_web.command`. |
| Windows | Right-click the ZIP and choose **Extract All** if you have not done so. Double-click `install_liquid_agent_windows.cmd` in the extracted folder. | Double-click `start_liquid_web_windows.cmd`. |
| Linux | Open a terminal in the extracted folder and run `bash install_liquid_agent_linux.sh`. | Open a new terminal and enter `liquid-agent`. |

When asked to continue, type `y` and press **Enter**. Guided setup prepares Python, Node.js, the application and its local documentation. For personal storage, press **Enter** to accept the suggested folder, or enter a separate location. Keep this folder outside the source folder and separate from the research data you will analyse. It holds settings, credentials, history and any models you choose to download later.

The suggested first-time folder is `~/LIQUID-Agent-Data` on Mac and Linux or `%USERPROFILE%\LIQUID-Agent-Data` on Windows. Downloaded tools live separately in `~/.local/share/liquid-agent/runtime` or `%LOCALAPPDATA%\liquidbiopsy_agent\runtime`. A normal uninstall leaves these tools in place.

### How to tell it worked

A browser window should open on your computer with the LIQUID-Agent workbench in English. Keep the terminal window open while you work. If the browser stays closed, copy the full local address printed in the terminal into your browser, including the port number.

On an empty conversation, **Portal guide** opens this installation article on the same computer, even offline. Choose [a cloud provider](../guides/openai-configuration.md) or [a local model](../guides/local-models.md) when you are ready to chat. Then follow [Your first analysis](quickstart.md). To stop the local service, return to the terminal and press **Ctrl+C**.

### If setup stops

- **Cannot find the file.** Open the extracted folder, including the inner folder if there is one. Windows may hide the final `.cmd`. Look for the matching name and the Windows command script file type.
- **Mac reports a permission problem.** Check that the files came from the project repository. Open Terminal, type `cd` followed by a space, drag the extracted folder into Terminal and press Return. Run `bash install_liquid_agent.command`. If your institution restricts running scripts, ask your IT team for approval.
- **Download interrupted.** Restore the connection, reopen the same installation file and select the same personal storage location. If it stops again, save the last error shown in the window. Remove keys and private paths before sharing it.
- **The command opens a different version.** Use the start file in the extracted folder. In a new terminal, `liquid-agent --version` should print `0.2.0` for this release. On macOS or Linux, `command -v liquid-agent` shows which copy is active. On Windows, use `where.exe liquid-agent`.

### Moving from an earlier version

If you used a **V0.1 desktop application**, close it and back up its data and settings before installing from source. On Mac, keep the existing `/Applications/LIQUID-Agent/Data` and `Temp` folders. Choose a separate folder for the new setup. Existing desktop settings, keys, conversations and model registrations may need separate migration. Keep the old installation until you have checked access to everything you need. You can attach your original research folders from the new workbench.

If you already **installed from source**, see the update instructions below. To repeat guided setup, use the same source folder, the same managed Python environment and the original personal storage folder.

## Install with your own Python environment

Use this route if you already manage Python and Node.js. Install Python 3.11 or later (3.12 recommended) and Node.js with npm. Activate your chosen virtual environment or conda environment before running a command below. The explicit data-folder argument selects this installation route. It uses your selected interpreter and its Python packages.

macOS (Terminal or Finder):

```bash
./install_liquid_agent.command --user-data-dir "$HOME/Liquid Agent Data"
```

Linux:

```bash
bash install_liquid_agent_linux.sh --user-data-dir "$HOME/Liquid Agent Data"
```

Windows (PowerShell or Command Prompt):

```powershell
.\install_liquid_agent_windows.cmd -UserDataDir "D:\Liquid Agent Data"
```

Use an absolute data path. The installer builds the Web interface and bilingual docs, creates the private storage folders, and registers launch commands. For an explicit interpreter, set `LIQUID_AGENT_PYTHON` to its absolute path, use `-Python` on Windows, or set `LIQUID_AGENT_ENV` to an existing conda environment. Keep that environment available.

Open a **new terminal** after installation.

```bash
liquid-agent              # Open the workbench
liquid-agent --version    # Print the installed version
liquid-agent cli          # Open the interactive terminal
liquid-agent wiki         # Visit the project website
```

`liq`, `liquid-agent web` and `liquid-agent client` also open the workspace. To select a port, use `liquid-agent web --port YOUR_PORT`.

## OpenAI conversation runtime

For OpenAI conversations, enter your OpenAI API key in **Manage keys**. Guided setup prepares the Codex runtime. If you manage your own environment, make a compatible `codex` executable available on `PATH` or set `LIQUID_AGENT_CODEX_BIN` to its absolute path. Reopen the workspace after changing the runtime. ChatGPT subscription sign-in and API access are configured separately.

Gemini and local-model profiles use their own configured provider routes. Switching a provider retains the same conversation and completed results while keeping each provider's privacy and protocol requirements. See [cloud configuration](../guides/openai-configuration.md) and [local models](../guides/local-models.md).

## Optional local model installation

In the workbench, open **Manage local models** to choose a model. The guided setup leaves model downloads to you. For the command-line alternative with your own Python environment, use the same personal data directory.
Models are placed in its `models/` child:

```bash
bash install_liquid_agent_linux.sh --user-data-dir "$HOME/Liquid Agent Data" local
```

```powershell
.\install_liquid_agent_windows.cmd local -UserDataDir "D:\Liquid Agent Data"
```

On macOS, use `./install_liquid_agent.command --user-data-dir "$HOME/Liquid Agent Data" local`.

A missing or relative user data path is an error before dependency installation.
Quote paths containing spaces. This is private application storage, not the
research-data disk selected later in the workspace.

The CLI menu lists reviewed multimodal Ollama candidates, download sizes and
estimated working memory. Enter a number; OS, available RAM/VRAM and disk checks
reserve room for scientific work. Native Ollama downloads the selected vision
model and projector, applies the planned context and runs a basic tool/result
probe. Assess multi-image, conversational and long-task performance on the machine
where you will use the model.

For an 8 GiB GPU, the default 32K-context Qwen3.5 4B estimate may exceed the
reserved VRAM budget. A shorter context can be requested explicitly with a JSON
model list containing `[{"model":"qwen3.5:4b","context_tokens":24576}]`, then
`install_liquid_agent_windows.cmd local -UserDataDir "D:\Liquid Agent Data" -ModelsList "C:\path\to\models.json" -Yes`.
This changes the capacity estimate and the installed model context; it is not a
guarantee that the model will load or support the full scientific tool catalog on
every 8 GiB device. Reduce other memory use and choose a larger context when the
complete Web conversation does not fit.

Text-only Qwen3 GGUF choices have been removed. Eligible candidates include
Qwen3.5 4B/9B, Qwen3.8 27B and Muse Glimmer 30B, based on their official model
cards and subject to capacity checks. Existing profiles and keys are preserved.
See [Local Language Models](../guides/local-models.md). A successful installation
probe does not establish scientific accuracy or long-task reliability.

Local installation preserves cloud keys and model pins. Switch between cloud and
local profiles in the Web model menu or CLI whenever needed. Web-managed installs
start their owned Ollama service when the user selects the installed model. For a
CLI-only session, use `liquid-agent local-models serve`, then select its profile.
When the last Web page closes, Liquid Agent asks this owned Ollama server to exit.
An independently installed or user-started Ollama is never stopped by this action.

Advanced automation can use `--user-data-dir PATH --with-local-models --model MODEL --yes` (PowerShell: `-UserDataDir PATH -WithLocalModels -Model MODEL -Yes`). The legacy
`--models-dir` flag remains supported only when it equals `PATH/models`. Installer `--dry-run` / `-DryRun` only skips model
provisioning; it still installs dependencies and commands. For a model-only plan:

```bash
python -m liquidbiopsy_agent.local_setup setup --models-dir /absolute/path/models --dry-run
```

## Update on macOS, Linux and Windows

The application checks for a newer stable GitHub Release when the local Web
workspace opens. An available release appears in a dismissible notice. Closing
it keeps the current version; **Check for updates** remains available in the
workspace. The notice only offers the terminal command and release notes. It
never installs automatically.

```bash
liquid-agent update --check
liquid-agent update
liquid-agent update --rollback
```

From the original repository folder, the equivalent scripts are
`./update_liquid_agent.command` on macOS and
`bash update_liquid_agent_linux.sh` on Linux, or
`.\update_liquid_agent_windows.cmd` on Windows. The updater uses the latest stable
GitHub Release, prepares an isolated application version and Python environment,
builds the Web interface and then switches the installed launcher. If preparation
fails, the active version stays in place. The same
selected user data directory, encrypted keys, memory, tasks, skills and local
model files remain outside the application versions. Restart a running Web
workspace after updating or rolling back. The first update also moves an
existing editable installation to this managed layout. On Windows, managed
versions are stored under `%LOCALAPPDATA%\liquidbiopsy_agent\app`; close the Web
workspace before updating or uninstalling.

If an older installation does not recognize `liquid-agent update`, download
the current release source and run its operating-system update script once. The
script reads the existing installation receipt and uses its original Python
environment to perform the first upgrade. Installations from before the
required user data directory must first rerun the installer with
`--user-data-dir`.

## Safe uninstall

Close the workbench. In a new terminal, preview the changes and review the listed locations. Run the second command only if the preview matches the installation you want to remove.

```bash
liquid-agent uninstall --dry-run
liquid-agent uninstall --yes
```

This default keeps your personal information and models. Back up anything you need before requesting deletion of personal storage.

Without the purge flags, uninstall removes the active Python package, any
previous editable package retained for rollback, managed application versions,
registered launch commands and PATH entry. `--purge-private` also removes this
installation's settings, saved credentials, conversations, memory and personal
skills. `--purge-models` removes only a model directory created and marked as
owned by this installer; an existing or unmarked model directory is preserved.
The source checkout, input datasets and shared Python/Node dependencies are
always preserved. If ownership cannot be verified, the uninstaller refuses the
removal rather than guessing.

Browser site storage belongs to each browser profile and is outside the CLI's
safe deletion scope. Before stopping Web, open `?reset-ui=1` on its local URL to
clear that profile's cached conversation list immediately. A fresh installation
also detects a different installation ID and clears the prior list on first open.

## Private storage and task data

Installation requires a dedicated user data directory, separate from the source
checkout. Choose input research-data folders independently within each task.
Your selected parent contains `credentials/`, `memory/`, `skills/`, `tasks/`,
and `models/`. Keep that parent when updating or reinstalling the application.
For an existing installation, select its existing private application folder
when upgrading, then move model files into its `models/` child before local setup.

Private directories include configuration, credentials, memory, personal skills,
and task state. Stored cloud and private-endpoint API keys use authenticated
Fernet encryption; the master key is kept in macOS Keychain, Windows Credential
Manager (local-machine persistence), or Linux Secret Service. There is no plaintext fallback. A locked or
missing key store produces an actionable error. Headless systems may inject
`LIQUID_AGENT_VAULT_KEY` from a secret manager; never commit or log this value.
Environment-supplied provider keys need not be saved to disk.

These directories have no automatic cloud backup/upload mechanism in LIQUID-Agent.
Private settings and global-memory directories cannot be attached as datasets.
Global memory is excluded from cloud prompts by default. Personal guidance is
disclosed only through the existing explicit skill-review boundary. Memory uses
filesystem access controls; it is not encrypted by the application.
They must also stay outside user-configured sync folders and source control.
Cloud conversations still send the user's messages, permitted summaries and
explicit image attachments to the selected provider; see
[Local Data and Privacy](../guides/local-data-privacy.md).

## Optional scientific dependencies and diagnostics

The standard installer includes `web,docs,ml,assay-tables,tools,skills`. Specialized
encoders and file formats may need separate dependencies or external programs.
Do not install all incompatible ML runtime pins into one environment blindly.

```bash
python -m pip install -e ".[blood-io]"
python -m pip install -e ".[report]"
```

`blood-models` is a separately constrained scientific encoder extra. `local` is the
local provisioning extra; `local-llm` is not an extra. Native scientific package
availability varies by OS, especially `pysam`, `pyBigWig` and external Unix tools.
WSL follows the Linux installation path rather than the native Windows path.

## Optional scientific method environments

Python **3.11 or newer** is required. Installing the base application does not install every scientific engine or supply its data/references. Choose only the extra required by your declared method in a reviewed compatible environment; inspect readiness afterwards.

| Method scope | Optional extra |
| --- | --- |
| Molecular cfDNA length decomposition | `size-deconvolution` |
| Centroid MS1 LC-MS extraction and its separate QC policy | `metabolomics` |
| Feature-level proteomics statistics | `proteomics-statistics` |
| Transcript-aligned cfRNA core peaks | `cfpeak` |
| Original-resource Exai or GeneLLM representations | `cfrna-exai`, `cfrna-genellm` |
| Paired cfRNA target evidence | `cfrna-targets` |
| Two-channel droplet clustering | `ddpcr-clustering` |
| Registered background/SNV read-error research | `ctdna-error-model` |
| Fragmentation reference ranking | `fragmentation-origin` |
| Original or independently trained length-model research | `fragment-length-tf` |
| Patient-matched CNA monitoring research | `cna-monitoring` |
| Paired Gaussian MOFA+ or independent DIABLO | `multiomics-mofa`, `multiomics-diablo` |

For example, `python -m pip install -e ".[size-deconvolution]"` installs the declared extra; it does not download an assay, accept resource terms, create a model or run a fit. PyTorch, pysam, asari and original resources remain method-specific. The upgrade CPU paths do not fall back to R, TensorFlow or an upstream old environment. A clean Python admission check is not full target-device or clinical acceptance. See [method setup and gates](../guides/upgraded-methods.md).

## Local-language and scientific models

The `local` extra supports language-model deployment; it does not install every scientific engine or provide pretrained scientific resources. Install the compatible method extra separately and check actual input manifests, references, model files and usage rights. Existing profiles and keys are preserved. Constrained local contexts discover complete configuration contracts on demand without silently increasing stored budgets or granting scientific execution. See [local models](../guides/local-models.md).

<!-- BEGIN CHINESE TRANSLATION -->
---
<a id="chinese"></a>

# 安装（中文）

首次安装请保持联网。你可以先打开工作台，之后再选择模型、配置密钥。安装时出现的文字窗口会显示下载和准备进度，请等它运行完成。

## 下载与安装

1. [下载 LIQUID-Agent 源码 ZIP](https://github.com/LCRC-AI/liquid-agent-release/archive/refs/heads/main.zip)。也可以打开 [GitHub 项目页](https://github.com/LCRC-AI/liquid-agent-release)，点击绿色的 **Code**，选择 **Download ZIP**。
2. 解压 ZIP，把整个文件夹移到方便长期保存的位置，例如“文稿”或“文档”。打开后应能看到 `README.md`。安装后请保留这个文件夹和原来的位置。
3. 按下表找到你的系统，打开对应文件。

| 电脑 | 第一次安装 | 以后打开工作台 |
| --- | --- | --- |
| Mac | 双击 `install_liquid_agent.command`，系统会打开“终端”窗口。 | 双击 `start_liquid_web.command`。 |
| Windows | 右键点击 ZIP，选择“全部解压”。在解压后的文件夹里双击 `install_liquid_agent_windows.cmd`。 | 双击 `start_liquid_web_windows.cmd`。 |
| Linux | 在解压目录打开终端，运行 `bash install_liquid_agent_linux.sh`。 | 在新终端输入 `liquid-agent`。 |

看到下载确认提示时，输入 `y` 并按回车。引导程序会准备 Python、Node.js、工作台和本地文档。询问个人数据目录时，直接按**回车**即可使用建议位置，也可以另选文件夹。这里会保存设置、凭据、对话记录和以后下载的模型。请将它放在程序文件夹之外，与要分析的研究数据分开。

首次安装时，Mac 和 Linux 建议使用 `~/LIQUID-Agent-Data`，Windows 建议使用 `%USERPROFILE%\LIQUID-Agent-Data`。下载的工具单独保存在 `~/.local/share/liquid-agent/runtime` 或 Windows 的 `%LOCALAPPDATA%\liquidbiopsy_agent\runtime` 中。常规卸载会保留这些工具。

### 如何确认安装成功

浏览器会打开本机的 LIQUID-Agent 工作台，默认显示英文。使用期间请保持终端窗口开启。如果浏览器没有自动打开，把终端里显示的完整本地地址复制到浏览器地址栏，包括末尾的端口号。

在工作台左上方的语言菜单中选择**简体中文**。空白对话页上的**使用指南**（英文界面为 **Portal guide**）可以离线打开本篇文章。准备开始对话时，先配置[在线模型](../guides/openai-configuration.md)或[本地模型](../guides/local-models.md)，再跟着[第一次分析](quickstart.md)操作。要停止服务，回到终端按 **Ctrl+C**。

### 遇到问题时

- **找不到安装文件**。确认已经解压。如果里面还有一层文件夹，继续打开。Windows 可能隐藏末尾的 `.cmd`，可按文件名和“Windows 命令脚本”类型查找。
- **Mac 提示权限不足**。先确认文件来自本项目。在“终端”输入 `cd` 和一个空格，将解压后的文件夹拖进窗口，按回车。然后输入 `bash install_liquid_agent.command` 并按回车。机构管理的电脑如有限制，请联系本单位 IT 人员。
- **下载中断**。恢复网络后重新打开原安装文件，选择同一个个人数据目录。若仍然失败，请保留窗口末尾的报错，分享前隐去密钥和私人路径。
- **打开了其他版本**。使用解压目录里的启动文件。在新终端输入 `liquid-agent --version`，本版应显示 `0.2.0`。Mac 和 Linux 可用 `command -v liquid-agent` 查看命令位置，Windows 可用 `where.exe liquid-agent`。

### 已经安装过旧版

如果之前使用 **V0.1 桌面安装包**，先退出旧程序，备份数据和设置。Mac 用户请保留原来的 `/Applications/LIQUID-Agent/Data` 和 `Temp`。新版本安装时另选一个独立目录。旧版设置、密钥、对话和模型登记可能需要单独迁移。确认需要的内容都能使用后，再处理旧版本。原始研究文件夹可以在新工作台中重新添加。

如果之前已经**从源码安装**，请参阅下方的更新说明。如需重复运行引导安装，请使用原来的源码目录、引导程序准备的 Python 环境和原个人数据目录。

## 使用已有的 Python 环境安装

如果你已经自行管理 Python 和 Node.js，可使用下列命令。先准备 Python 3.11 或更高版本（推荐 3.12）以及带 npm 的 Node.js，再激活想使用的虚拟环境或 conda 环境。显式传入数据目录后，程序会使用你选择的解释器安装依赖。

macOS（终端或 Finder）：

```bash
./install_liquid_agent.command --user-data-dir "$HOME/Liquid Agent Data"
```

Linux：

```bash
bash install_liquid_agent_linux.sh --user-data-dir "$HOME/Liquid Agent Data"
```

Windows（PowerShell 或命令提示符）：

```powershell
.\install_liquid_agent_windows.cmd -UserDataDir "D:\Liquid Agent Data"
```

数据目录请填写绝对路径。安装过程会构建工作台和双语文档、创建个人目录并注册启动命令。可通过 `LIQUID_AGENT_PYTHON` 指定解释器绝对路径，在 Windows 上也可以使用 `-Python`。已有 conda 环境可通过 `LIQUID_AGENT_ENV` 指定。安装后请保留对应环境。

安装完成后打开**新终端**。

```bash
liquid-agent              # 打开工作台
liquid-agent --version    # 查看版本
liquid-agent cli          # 打开交互式终端
liquid-agent wiki         # 访问项目网站
```

`liq`、`liquid-agent web` 和 `liquid-agent client` 也可以打开工作台。需要指定端口时可用 `liquid-agent web --port YOUR_PORT`。

## OpenAI 对话运行时

使用 OpenAI 时，在密钥管理中输入 OpenAI API key。引导安装会准备 Codex 运行时。自行管理环境时，请将兼容的 `codex` 加入 `PATH`，或将 `LIQUID_AGENT_CODEX_BIN` 设为可执行文件的绝对路径。更换运行时后重新打开工作台。ChatGPT 订阅登录与 API 访问需要分别配置。

Gemini 与本地模型各有对应配置。切换模型时会保留当前对话和已完成结果。详见[在线模型配置](../guides/openai-configuration.md)和[本地模型](../guides/local-models.md)。

## 可选本地模型

引导安装默认不下载权重。可以在工作台的本地模型管理界面中选择模型。下面的命令供自备 Python 环境的用户使用。
本地安装使用相同的用户信息目录，模型放在其中的 `models/` 子目录：

```bash
bash install_liquid_agent_linux.sh --user-data-dir "$HOME/Liquid Agent Data" local
```

```powershell
.\install_liquid_agent_windows.cmd local -UserDataDir "D:\Liquid Agent Data"
```

macOS 对应命令为 `./install_liquid_agent.command --user-data-dir "$HOME/Liquid Agent Data" local`。

遗漏用户信息目录或使用相对路径会在安装依赖前报错，含空格须加引号。
此目录存储应用个人数据，与工作区内选择的研究数据盘分开。

CLI 菜单显示审核过的多模态 Ollama 候选、下载量及工作内存估计。输入编号后检查
系统、可用内存／显存和磁盘，保留科研工作的余量。通过后下载视觉模型及编码器，
按计划配置上下文并运行基本工具调用探测。请在实际使用的设备上评估多图、连续
对话、多步工具及长任务的表现；加载或探测失败表示该配置尚不可用。

8 GiB 显存设备的默认 32K 上下文 Qwen3.5 4B 可能超过预留显存预算。可将
`[{"model":"qwen3.5:4b","context_tokens":24576}]` 保存为 JSON 模型列表，再运行
`install_liquid_agent_windows.cmd local -UserDataDir "D:\Liquid Agent Data" -ModelsList "C:\path\to\models.json" -Yes`。
这会缩短实际安装的上下文并重新估算容量，但仍须以目标电脑上的加载和工具探测为准。
如果完整 Web 对话和科学工具超出上下文预算，请减少其他内存占用或选择更大的上下文。

纯文本 Qwen3 GGUF 选项已移除。候选为 Qwen3.5 4B/9B、Qwen3.8 27B 和 Muse
Glimmer 30B，依据官方 model card 保留，并受容量筛查约束。
既有配置和密钥会保留。[本地语言模型](../guides/local-models.md)说明完整设置方式。
安装探测不代表已经确认科研准确性或长任务可靠性。

本地安装保留云端密钥和固定型号，Web 模型菜单或 CLI 随时切换。
使用 `liquid-agent local-models serve` 启动托管服务，再选择对应配置。
关闭最后一个 Web 页面时，Liquid Agent 会通知本次托管的 Ollama 服务退出；
独立安装或用户自行启动的 Ollama 不会被停止。
高级自动化可使用 `--user-data-dir PATH --with-local-models --model MODEL --yes`
（PowerShell：`-UserDataDir PATH -WithLocalModels -Model MODEL -Yes`）。
旧 `--models-dir` 参数只有等于 `PATH/models` 时才有效。
安装器的 `--dry-run` / `-DryRun` 只跳过模型部署，仍安装依赖与命令。
仅检查模型计划：

```bash
python -m liquidbiopsy_agent.local_setup setup --models-dir /absolute/path/models --dry-run
```

## macOS、Linux 与 Windows 更新

本地 Web 工作台打开时会检查 GitHub 上较新的稳定版。发现新版本后显示可关闭的
提示；关闭后继续使用旧版，也可随时点击工作台中的 **Check for updates**。
提示仅提供版本说明和终端命令，不会自动安装。

```bash
liquid-agent update --check
liquid-agent update
liquid-agent update --rollback
```

在原始仓库目录中，macOS 可使用 `./update_liquid_agent.command`，Linux 可使用
`bash update_liquid_agent_linux.sh`，Windows 可运行
`.\update_liquid_agent_windows.cmd`。更新器先准备隔离的新程序版本与 Python 环境，
构建 Web 界面，然后切换启动命令。准备失败时继续使用当前版本。
原先选定的用户信息目录、加密密钥、记忆、任务、个人技能与本地模型保持原位。
更新或回退后请重新启动正在运行的 Web 工作台。首次更新也会把已有的可编辑安装
转为受管理的版本目录。Windows 的托管版本位于
`%LOCALAPPDATA%\liquidbiopsy_agent\app`；更新或卸载前请关闭 Web 工作台。

若旧安装尚不识别 `liquid-agent update`，请下载当前发布版的源码，运行其中的
对应系统的更新脚本一次。脚本读取原安装收据，并沿用原 Python 环境完成首次升级。
早于强制指定用户信息目录的旧安装，须先以 `--user-data-dir` 重新运行安装器。

## 安全卸载

先关闭工作台，在新终端执行第一行命令预览将要移除的内容。确认列出的路径属于你要卸载的版本后，再执行第二行。

```bash
liquid-agent uninstall --dry-run
liquid-agent uninstall --yes
```

默认会保留个人信息和模型。如果还想删除个人存储，请先备份需要的内容。

不加清理选项时，只移除本代码目录安装的 Python 包、启动命令和 PATH 登记。
更新后保留用于回退的原可编辑 Python 包及受管理的程序版本也会一并移除。
`--purge-private` 还会清除本次安装的设置、已保存凭据、对话、记忆和个人技能。
`--purge-models` 仅清除由安装器创建并标记归属的模型目录；既有或未标记的
模型目录保留。源码目录、输入数据和共用的 Python/Node 依赖始终保留。
无法确认归属时，卸载器会拒绝删除，不会猜测。

浏览器站点存储属于各自的浏览器配置，命令行卸载器不会跨浏览器清理。若要立即清除，
在关闭 Web 前打开其本地地址并加上 `?reset-ui=1`。全新安装首次打开时也会识别
不同的安装标识，清除前一次安装的缓存会话列表。

## 私有存储与任务数据

安装必须指定独立于源码的用户信息目录。每个任务再独立选择研究数据输入目录。
所选父目录下分别存放 `credentials/`、`memory/`、`skills/`、`tasks/`、
`models/`。更新或重新安装应用时继续选择同一个父目录；已有安装可选择原私有
应用目录，并在本地模型部署前把既有模型文件移至其中的 `models/`。

私有目录含配置、凭据、记忆、个人技能、任务状态。云端与私有端点 API key 使用
Fernet 认证加密，主密钥在 macOS 钥匙串、Windows 凭据管理器（仅本机持久化）或 Linux
Secret Service。凭据库缺失／锁定时明确报错，不回退明文。无桌面系统可由秘密管理器注入
`LIQUID_AGENT_VAULT_KEY`，不要提交或记录。环境变量提供的服务商密钥无需保存磁盘。

软件没有这些目录的自动云备份／上传机制，也不允许把私有配置／全局记忆目录当作数据源。
云端提示默认不附加全局记忆；个人指导沿用显式技能审阅披露边界。记忆依靠文件系统权限，
不是应用级加密。目录应避开用户配置的同步盘和源码管理。
使用云端服务时，当前用户消息、允许的汇总、明确上传的图像仍会发送到所选提供商，
参见[本地数据与隐私](../guides/local-data-privacy.md)。

## 可选科学依赖与诊断

标准安装含 `web,docs,ml,assay-tables,tools,skills`。
特殊编码器、格式和外部工具另装，不要把不兼容的 ML 版本约束盲目装到一个环境。

```bash
python -m pip install -e ".[blood-io]"
python -m pip install -e ".[report]"
```

`blood-models` 是有独立版本约束的科学编码器 extra；`local` 才是本地模型部署 extra，
没有 `local-llm`。原生包供应因系统而异，尤其是 `pysam`、`pyBigWig` 和外部 Unix 工具。
WSL 使用 Linux 安装路径，不等同于原生 Windows 安装。

## 可选科学方法环境

需要 Python **3.11 或更新版本**。安装基础应用不等于安装所有科学引擎，也不提供数据或参考。仅在经审查兼容的环境中选择声明方法所需的 extra，然后重新检查就绪状态。

| 方法范围 | 可选 extra |
| --- | --- |
| 分子 cfDNA 长度分解 | `size-deconvolution` |
| 质心 MS1 LC-MS 提取及独立 QC 策略 | `metabolomics` |
| 特征级蛋白统计 | `proteomics-statistics` |
| 转录本比对 cfRNA 核心峰 | `cfpeak` |
| 原资源 Exai / GeneLLM 表示 | `cfrna-exai`, `cfrna-genellm` |
| 配对 cfRNA 靶序列证据 | `cfrna-targets` |
| 双通道液滴聚类 | `ddpcr-clustering` |
| 注册背景/SNV 读段误差研究 | `ctdna-error-model` |
| 片段化参考排序 | `fragmentation-origin` |
| 原版或自主训练长度模型研究 | `fragment-length-tf` |
| 患者匹配 CNA 监测研究 | `cna-monitoring` |
| 配对 Gaussian MOFA+ / 独立 DIABLO | `multiomics-mofa`, `multiomics-diablo` |

例如 `python -m pip install -e ".[size-deconvolution]"` 只安装声明的 extra，不下载检测数据、接受资源条款、创建模型或运行拟合。PyTorch、pysam、asari 与原资源仍按方法要求检查。升级的 CPU 路径不通过 R、TensorFlow 或作者旧环境回退执行。干净 Python 环境的准入检查不等于完整设备或临床验收。参见[方法配置与门槛](../guides/upgraded-methods.md)。

## 本地语言模型与科学模型

`local` extra 用于语言模型部署，不会安装全部科学引擎或提供科学预训练资源。科学方法所需的兼容 extra 应独立安装，并检查实际输入清单、参考、模型文件和使用条件。保留原配置与密钥；受限上下文按需发现完整配置契约，不暗中扩大保存预算或授权科学执行。见[本地模型](../guides/local-models.md)。
