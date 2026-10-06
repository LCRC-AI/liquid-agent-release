# Native early-access build

The release repository remains the source for this build. Internal developers
continue to use the existing source installer. The native installer includes the
compiled Python application, a production frontend, bundled runtime resources,
and an optional public open-source Codex native runtime. It does not include
researcher data, API credentials, user-created skills, model weights, or the
unapproved development-repository feature upgrade.

## Private GitHub source synchronization

Keep source, documentation, packaging scripts, dependency locks and tests in the
private release GitHub repository. Generated installation packages are not part
of that Git synchronization and must not be committed. The repository's `.gitignore`
excludes `release-artifacts/` (including extracted runtimes and build reports),
`.release-build/` (toolchains, compiler output and diagnostics), and product-named
`LiquidAgent-v*` installer archives or extracted kits copied elsewhere in the
checkout. Use `release-artifacts/` for custom installer output as well. Unrelated
ZIP/tar source fixtures remain eligible for version control. Existing credential,
research-data and model-weight exclusions continue to apply.

Installation-package publishing is separate from private source synchronization;
Hugging Face publication requires the owner's later explicit authorization.

Build each OS/CPU target on that target. This first script builds and tests
macOS Apple Silicon with an independent Python 3.12 installation. Never copy the
desktop app's proprietary runtime into a distributed installation.

## Prepare the build environment

Use an official or redistributable Python 3.12 installation to create
`.release-build/venv`. Install the reviewed release repository with these extras:

```sh
.release-build/venv/bin/python -m pip install \
  -r scripts/release/requirements-macos-arm64.lock
.release-build/venv/bin/python -m pip install --no-deps \
  '.[web,docs,ml,assay-tables,tools,skills,local]'
```

Build `frontend/dist` using the package-lock file (`npm ci`, then `npm run build`)
and the same release environment for the documentation builder. The existing
waitlist and agreement implementation must be retained and verified; this build
script copies the production output without rewriting it.

Obtain the public `@openai/codex` package's arm64 vendor directory, with its
upstream licenses/notices in `.release-build/tools`. The assembly step copies
only `bin/codex`, its sibling `bin/codex-code-mode-host`, `codex-path/rg`,
`codex-resources/zsh/bin/zsh`, and `codex-package.json`. It preserves the public
vendor resource paths and uses a relative `tools/codex` symlink to its binary.
The simpler `--codex-bin` mode is available for deployments where no code-mode
host/resources are used. Never obtain these files from the installed Codex
desktop app. Native providers retain their existing privacy rules.

## Compile and assemble

After the independent Python/Node/Codex toolchain is prepared, the normal
repeat-release entry installs the pinned build dependencies, builds the frontend
with `npm ci`, compiles, assembles, signs, self-checks, then runs the full actual
`scripts/release_acceptance.py --app ...` before exporting the complete Web + CLI
installation kit. Its fresh report is `build-reports/app-acceptance.json`:

```sh
.release-build/venv/bin/python scripts/release/package_macos.py
```

Use `--skip-setup` and/or `--skip-frontend` to reuse verified build inputs.
Arguments following `--` are passed to `build_macos.py`, for example
`-- --version 0.1.1 --jobs 4`. This entry never uploads or publishes.
The primary installer is the CLI-style installation kit in `cli-kit/`; it
provides the full local browser workbench and the terminal CLI. Use
`--with-app-installer` to additionally export the optional `.app` ZIP/DMG.
The default `.app` is only an internally assembled source for extracting
compiled runtime resources into that kit.

The acceptance stages take several minutes. They actually exercise compiled
RNA/ML/scientific child processes, relative input paths, public Codex tool-host
initialization, Web scan/task/model-switch/restart flows and browser-close
shutdown. It uses isolated synthetic data, no real API credentials or generation
request, and a temporary port other than the owner's reserved 8765. Its own
temporary data and services are cleaned up. A failure exports no new CLI or app
installer, and a prior success report cannot satisfy a new run. There is no
default gate bypass. Lower-level commands below create intermediate candidates,
which must not be described as finished releases before full acceptance.

After the app passes, the high-level entry creates archives in a dedicated
`.release-build/kit-candidates/` directory, extracts the actual archive, installs
at a disposable prefix, checks same-version reinstallation and then runs the
full acceptance through the installed command shim. It verifies unchanged
native/build/launcher identities, truly uninstalls, confirms independent
synthetic data survives and cleans up its temporary prefix. Only a successful
installed-kit and lifecycle report promotes these archives into `cli-kit/`.
Failed candidate archives stay in the private build directory for diagnosis,
not in final outputs. An existing identified kit output is recoverably retained
as `cli-kit.previous-*` rather than silently overwritten.

`finalize_release.py` can also consume these already completed reports without
repeating a long build or acceptance run. It checks actual current archive and
payload hashes, exact kit/launcher identity and both runtime acceptance reports
before updating the top-level `manifest.json` and `SHA256SUMS`. It never changes
the archives, runtime or portal, and retains previous metadata records.

```sh
.release-build/venv/bin/python scripts/release/finalize_release.py \
  --output-dir release-artifacts/v0.1.0/macos-arm64 \
  --installer-report release-artifacts/v0.1.0/macos-arm64/build-reports/cli-install-acceptance.json
```

The lower-level stages are also available for long-build retries:

```sh
.release-build/venv/bin/python scripts/release/build_macos.py \
  --compile-only --jobs 4

.release-build/venv/bin/python scripts/release/build_macos.py \
  --assemble-only --codex-vendor \
  .release-build/tools/codex-npm/node_modules/@openai/codex-darwin-arm64/vendor/aarch64-apple-darwin
```

Without either mode flag, the script performs both steps. Use `--no-dmg` when
disk-image creation is unavailable; the app ZIP is still produced. An explicit
`--dist-dir` selects a previously compiled standalone directory. An explicit
`--output-dir` selects a separate build directory. Do not run multiple native
compiles against the same work directory simultaneously.

The compiler explicitly retains production lazy-import packages such as
LangChain Core, the LangGraph namespace/store/checkpoint modules, Pydantic and
the RNA/matrix codec stack. Importing only a top-level module is not sufficient
for their string-based class/module exports. Test-suite and heavyweight model
stack exclusions remain narrowly scoped; a doctor pass does not replace a real
packaged scan, graph task or scientific workflow.
Before assembly, `nuitka-lazy-module-audit.json` also checks the completed compiler
report for required production modules and every installed LangChain Core
string-export target. A missing/incomplete report or missing target blocks
assembly; this inclusion audit still does not replace actual runtime acceptance.

The first local toolchain also includes the official ccache 4.14.1 universal
macOS binary under `.release-build/tools/ccache-4.14.1-darwin/`. Its published
SHA-256 is verified before use. The build detects it via `NUITKA_CCACHE_BINARY`,
keeps results under `.release-build/ccache-cache`, and disables remote cache
storage so application source is not sent elsewhere. ccache is a build-only
tool, never part of the installer. Its first cache-populating build still has
to compile; later matching C inputs can reuse results.

The script preserves the exact build-environment dependency versions in
`build-reports/requirements.lock.txt`, Nuitka's module report, resource hashes,
the packaged executable's self-check, the source-payload audit, and SHA-256
checksums. These logs are local build evidence, not an authorization to upload.
For later releases, install that pinned lock and update it deliberately when a
dependency changes; it describes this OS/CPU build rather than a universal lock.
The small checked-in compatibility constraints record Nuitka 4.2.2, SciPy
1.18.1, anndata 0.11.4, zarr 2.15.0, and numcodecs 0.15.1. The complete generated
lock is authoritative for all other package versions. The baseline uses a newer
SciPy wheel because the older wheel failed to load on the tested macOS machine;
this does not establish compatibility with untested older macOS systems.
`requirements-macos-arm64.lock` is the reviewed copy of that complete first-build
lock, so the normal preparation command does not resolve fresh versions. The
constraints file is useful only when deliberately reviewing a dependency update.

Python/pip package metadata is not a complete inventory of native-library
licenses. Retain the interpreter's original license and native dependency
notices, plus wheel/Codex notices. PBS install-only downloads omit `PYTHON.json`
and the referenced native license texts; obtain the matching official full
archive, verify its published SHA-256, then use
`collect_python_native_notices.py --archive ... --sha256 ... --source-url ...
--output-dir .release-build/native-notices/macos-arm64 --python-version 3.12.15
--target aarch64-apple-darwin`. The helper extracts only original metadata and
its referenced license texts, not Python sources, objects, libraries or another
interpreter. Assembly records them separately in `native-runtime-inventory.json`
and `third-party-licenses/CPython-native/`. `--native-notices-dir` selects another
verified matching notice input. These upstream notices include optional Python
components not necessarily shipped; the actual Nuitka/linkage report remains
the evidence of what was included. See the upstream
[PBS archive specification](https://gregoryszorc.com/docs/python-build-standalone/main/distributions.html).
If an upstream archive references a nonexistent license file, the helper stops;
`--allow-missing-license` accepts only the exact explicitly reviewed path and
records the gap, never substitutes a fabricated notice. The matching 20261003
Mac archive references an absent `licenses/LICENSE.zlib-ng.txt`, while its actual
standard zlib license text is present; that upstream metadata gap is recorded.

Assembly also preserves original npm LICENSE/NOTICE texts from the installed
production graph in `frontend/package-lock.json`, with package identities,
source integrity values and notice hashes in `frontend-runtime-inventory.json`.
Build-only packages are excluded unless their runtime code is detected in the
delivered bundle (the current Vite modulepreload polyfill is such a case). React,
React DOM and their locked runtime dependencies retain their upstream notices;
the frontend inventory, like the native inventory, is not a blanket legal
clearance claim.

Codex's top-level Apache/MIT notices do not substitute for the separate bundled
core zsh, ripgrep or PCRE2 licenses. Preserve matching original upstream texts
in the tools sidecar directory, and a `TOOLS-runtime-notices.json` map containing
the actual native tool versions, source revisions/URLs, original binary hashes
and notice hashes. Assembly rejects a different public Codex platform/version
or altered reviewed tool/notice. zsh's original LICENCE cautions that some shell
functions have other terms; only the upstream core executable is copied, not
the shell-function tree. Future vendor versions/platforms require a fresh
matching inventory; do not reuse a Mac binary hash for Windows/Linux.

The default `--portal-path ../liquid-agent-wiki` is read-only. The original
`docs/release-terms.md` is copied verbatim into the installer as
`EARLY-ACCESS-AGREEMENT.md`. The existing agreement, waitlist installation page,
portal component, and MkDocs configuration have their SHA-256 hashes recorded
before and after assembly. No portal source, form, route, or configuration is
edited or replaced. Font licenses already in the production frontend and the
K-Dense provenance/license notice remain in the runtime resources.

The first build uses ad-hoc signing. That verifies local integrity but is not an
Apple Developer ID identity or notarization. Developer ID/notarization is not a
requirement for the selected CLI-style third-party download and user-scoped
installation kit; it is an optional trust improvement for polished `.app`
distribution. A quarantined download may still require the user's standard
per-application approval. The script never pretends that an ad-hoc signature
removes Gatekeeper restrictions, disables global Gatekeeper, or strips quarantine.

Assembly audits every Mach-O image's real load dependencies and RPATHs, keeps
library identities separate, normalizes local absolute dylib IDs before signing,
removes only provably unused absolute build RPATHs (no `@rpath` load commands
anywhere in the complete packaged native dependency graph),
and refuses non-system absolute external runtime linkage. The computed maximum
Mach-O minimum macOS version is recorded as
`minimum_macos_from_binary_headers`; the optional `.app` uses the same value for
`LSMinimumSystemVersion`. This header floor is not acceptance on every older OS:
the tested OS version remains separately recorded. In particular, this build's
SciPy extension has a macOS 14.0 floor, even though its Python/main executable
headers start at 11.0; the full first runtime's maximum header floor is 15.0.
The CLI kit inherits the complete runtime's computed header floor; no macOS 11
compatibility is claimed. Actual minimum-header values are recalculated for
each complete assembly rather than assumed from one dependency.

## Acceptance and release

Inspect the app ZIP/DMG and run the packaged executable from a copied app outside
the source checkout. Exercise a real local table workflow, chart output,
conversation/model switching, documentation, and the protected waitlist and
agreement features. Use temporary ports separate from the owner's port 8765 and
clean up temporary servers/data afterwards.

Install and uninstall helpers affect only `~/Applications/LIQUID-Agent.app`.
Removed app bundles go to Trash; user data and credentials remain intact. Quit a
running application before replacing it. The native runtime disables the old
source-based updater; install the next compiled version by replacing the app.
For disposable acceptance, pass `--destination /absolute/test/LIQUID-Agent.app`
to either helper. The installer verifies bundle identity, stages and verifies
the full signed copy, then atomically replaces an existing matching app with a
recoverable backup; failure restores that previous app. It never adopts another
bundle or deletes user data. If Finder cannot move the previous app to Trash,
the installer prints its retained backup path.

Hugging Face upload is a later, separately requested step. Nothing in this
directory uploads, changes repository visibility, publishes, or replaces the
portal. Runtime Markdown skills and browser JavaScript remain readable; native
compilation protects the backend source without promising irreversibility.

## Windows and Linux native runners

`build_native.py` compiles and assembles the same complete local browser
workbench and terminal CLI on native Windows/Linux runners. It rejects a target
which differs from the actual host OS/CPU. The current macOS build machine has
not compiled or exercised a Windows/Linux binary; script/fixture checks must
not be presented as native application acceptance.

Prepare independent Python 3.12 and the release extras on each runner, a C
compiler (Visual Studio C++ Build Tools/MSVC on Windows; the standard compiler
and standalone ELF tools on Linux), and build-only Node/npm. Start from the
reviewed compatibility constraints, install platform-specific wheels, run
`pip check`, and keep that runner's generated full lock; the macOS wheel/lock
is not a promise of Windows/Linux wheel availability. Build the production
frontend using `npm ci` and `npm run build` with `LIQUID_AGENT_PYTHON` pointing
to that release environment. Windows excludes the optional PyRanges dependency
according to the project's existing platform marker.

Obtain the corresponding public Codex platform package, preserving its vendor
`bin/codex[.exe]`, sibling code-mode host, `codex-path/rg[.exe]`, package manifest,
and any supplied shell resource. Keep its licenses/notices in the provided
`--codex-notices-dir`. Do not copy a macOS runtime into another platform's kit.

Example on a native Linux x64 runner, with paths chosen for that machine:

```sh
python scripts/release/build_native.py --target linux-x64 \
  --codex-vendor /absolute/public-codex/x86_64-unknown-linux-musl \
  --codex-notices-dir /absolute/public-codex/notices
```

Example from Windows PowerShell on a native Windows x64 runner:

```powershell
python scripts/release/build_native.py --target windows-x64 `
  --codex-vendor C:\BuildTools\codex\x86_64-pc-windows-msvc `
  --codex-notices-dir C:\BuildTools\codex\notices
```

Both stages support `--compile-only` and `--assemble-only` to reuse a compiled
standalone directory. `--assemble-only` produces explicit intermediate resources
and no final native kit. A normal complete build runs the same full actual
acceptance with `--binary ... --resources ...` and only exports after its fresh
`build-reports/native-acceptance.json` passes. No compilation or upload runs from
a host merely because another target was requested. macOS continues using
`package_macos.py`.

The Linux kit reuses the versioned, owner-checked POSIX installer. The Windows
ZIP includes PowerShell installation/uninstallation, an optional user PATH entry,
portable `.cmd`/PowerShell launchers, version retention and rollback. Installation
copies and hashes the complete runtime, runs the compiled self-check, then
switches a small version pointer. Uninstall retires only an owned installation
and unchanged shim into a recoverable directory; private data remains separate.
Use `-Prefix` and `-NoPath` for dedicated, non-mutating acceptance locations.
Both Windows upgrade/rollback and uninstall validate every retained version's
owner nonce, product/platform identity, complete runtime file and directory
inventory, manifest hash, payload hashes and unchanged command shim. They reject
unexpected files/directories (including user data) and reparse-point ancestors.
The disposable `check_windows_installer_fixtures.py --pwsh /absolute/pwsh`
exercises these ownership refusals using PowerShell/.NET on the build host; this
does not execute or validate a Windows application binary.

Native licenses must be audited on each runner independently, including shared,
built-in and statically linked CPython/PBS/wheel components. On the first tested
Mac, `readline` reports Apple's libedit backend and `otool -L` of libpython lists
system libedit/ncurses, not GNU readline. Do not generalize that finding to Linux:
Linux Python can link GNU readline into an extension or libpython itself. Merely
not following an optional Python import does not remove a built-in/static native
library. Review that platform's upstream notices and actual native linkage for
closed-source compatibility; do not present a `pip-licenses` report as complete
native-license clearance. OpenSSL, SQLite, xz/lzma, zlib and other interpreter
dependencies also need their original applicable notices. No Windows/Linux
license compatibility or native acceptance is implied by the macOS build.

Before distributing either native target, test full table/plot/scientific child
process flows, the production browser UI, model switching and privacy, custom
data location, upgrade/rollback/uninstall, and protected portal links. A successful
native `--self-check` is the beginning of that acceptance, not its substitute.
