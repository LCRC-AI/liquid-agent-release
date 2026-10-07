#!/usr/bin/env python3
"""Export the complete compiled Web + CLI runtime as a shell-installable kit."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tarfile
import zipfile


LAUNCHER = r'''#!/bin/sh
set -eu
KIT_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
export LIQUID_AGENT_RESOURCE_ROOT="$KIT_ROOT/runtime"
export LIQUID_AGENT_PACKAGED_ROOT="$KIT_ROOT/runtime"
export LIQUID_AGENT_PACKAGED=1
export LIQUID_AGENT_GUI_LAUNCH=0
export MPLBACKEND=Agg
# Resource roots are absolute; preserve the caller's working directory so
# relative scientific input/output paths keep their usual CLI meaning.
NATIVE="$KIT_ROOT/runtime/native/liquid-agent"
case "${1-}" in
  app|ui|gui|browser|client|console|workspace|workbench|agent-client|web-client) shift; set -- web "$@" ;;
  wiki|portal|home|site)
    shift
    NO_OPEN="${LIQUID_AGENT_NO_OPEN:-0}"
    for ARG do
      case "$ARG" in
        --no-open) NO_OPEN=1 ;;
        --help|-h|help) printf '%s\n' 'liquid-agent portal|wiki|home|site [--no-open]'; exit 0 ;;
        *) printf '%s\n' 'Public portal commands accept only --no-open.' >&2; exit 2 ;;
      esac
    done
    PORTAL_URL="${LIQUID_AGENT_PORTAL_URL:-https://lcrc-ai.github.io/liquid-agent-wiki/}"
    printf '%s\n' "$PORTAL_URL"
    if [ "$NO_OPEN" != '1' ]; then
      if [ -x /usr/bin/open ]; then /usr/bin/open "$PORTAL_URL" || true;
      elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$PORTAL_URL" >/dev/null 2>&1 || true; fi
    fi
    exit 0 ;;
  cli)
    shift
    case "${1-}" in ''|-*) set -- shell "$@" ;; *) set -- cli "$@" ;; esac ;;
esac
# Preserve the source launcher's assistant plan/run convenience syntax without
# Node or shell eval. The loop captures its original arguments before set --.
normalize_assistant() {
  MODE=$1; shift
  FIRST=1; SAW_INPUT=0; SAW_EXECUTE=0; SAW_PRINT=0; AWAITING=0
  for ARG do
    if [ "$FIRST" -eq 1 ]; then set -- assistant; FIRST=0; fi
    if [ "$AWAITING" -eq 1 ]; then set -- "$@" "$ARG"; AWAITING=0; continue; fi
    case "$ARG" in
      --no-execute) set -- "$@" --print-only; SAW_PRINT=1 ;;
      --execute) set -- "$@" "$ARG"; SAW_EXECUTE=1 ;;
      --print-only) set -- "$@" "$ARG"; SAW_PRINT=1 ;;
      --input) set -- "$@" "$ARG"; SAW_INPUT=1; AWAITING=1 ;;
      --input=*) set -- "$@" "$ARG"; SAW_INPUT=1 ;;
      --goal|--fasta-path|--llm-provider|--llm-model|--llm-base-url|--llm-model-path) set -- "$@" "$ARG"; AWAITING=1 ;;
      -*) set -- "$@" "$ARG" ;;
      *) if [ "$SAW_INPUT" -eq 0 ]; then set -- "$@" --input "$ARG"; SAW_INPUT=1; else set -- "$@" "$ARG"; fi ;;
    esac
  done
  if [ "$FIRST" -eq 1 ]; then set -- assistant; fi
  if [ "$MODE" = run ] && [ "$SAW_EXECUTE" -eq 0 ] && [ "$SAW_PRINT" -eq 0 ]; then set -- "$@" --execute; fi
  if [ "$MODE" = plan ] && [ "$SAW_EXECUTE" -eq 0 ] && [ "$SAW_PRINT" -eq 0 ]; then set -- "$@" --print-only; fi
  exec "$NATIVE" "$@"
}
if [ "${1-}" = assistant ]; then
  case "${2-}" in plan|run) MODE=$2; shift 2; normalize_assistant "$MODE" "$@" ;; esac
fi
if [ "${LIQUID_AGENT_NO_OPEN:-0}" = '1' ]; then
  case "${1-}" in ''|web|--port|--port=*|--no-open) set -- "$@" --no-open ;; esac
fi
exec "$NATIVE" "$@"
'''

COMMON = r'''#!/bin/sh
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
PREFIX="${HOME}/.local"
ROLLBACK=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --prefix) [ "$#" -ge 2 ] || { printf '%s\n' '--prefix requires an absolute directory.' >&2; exit 1; }; PREFIX="$2"; shift 2 ;;
    --rollback) ROLLBACK=1; shift ;;
    *) printf '%s\n' 'Usage: install.sh [--prefix /absolute/prefix] [--rollback]' '       uninstall.sh [--prefix /absolute/prefix]' >&2; exit 1 ;;
  esac
done
fail() { printf '%s\n' "$*" >&2; exit 1; }
case "$PREFIX" in /*) ;; *) fail '--prefix must be absolute.' ;; esac
case "$PREFIX" in *'
'*) fail 'The installation prefix must not contain newlines.' ;; esac
[ "$PREFIX" != '/' ] && [ "$PREFIX" != "$HOME" ] || fail 'Choose a dedicated installation prefix.'
# Reject symlink components before canonicalizing, rather than following them
# into another application, research disk or unrelated installation.
CHECK="$PREFIX"
while [ "$CHECK" != '/' ]; do
  [ ! -L "$CHECK" ] || fail "A prefix component is a symbolic link: $CHECK"
  CHECK=$(dirname -- "$CHECK")
done
mkdir -p "$PREFIX"
PREFIX=$(CDPATH= cd -- "$PREFIX" && pwd -P)
[ "$PREFIX" != '/' ] && [ "$PREFIX" != "$(CDPATH= cd -- "$HOME" && pwd -P)" ] || fail 'Choose a dedicated installation prefix, not the filesystem or home root.'
case "$PREFIX/" in "$HERE/"*) fail 'Choose an installation prefix outside the downloaded kit.' ;; esac
ROOT="$PREFIX/share/liquid-agent"
BIN="$PREFIX/bin"
SHIM="$BIN/liquid-agent"
OWNER="$ROOT/.liquid-agent-cli-owner"
for CHECK in "$BIN" "$PREFIX/share" "$ROOT" "$OWNER" "$SHIM"; do
  [ ! -L "$CHECK" ] || fail "Refusing a symbolic-link installation target: $CHECK"
done
field() { /usr/bin/sed -n "s/^$2=//p" "$1"; }
digest() {
  if [ -x /usr/bin/shasum ]; then /usr/bin/shasum -a 256 "$1";
  elif [ -x /usr/bin/sha256sum ]; then /usr/bin/sha256sum "$1";
  else fail 'A SHA-256 verifier (shasum or sha256sum) is required.'; fi | /usr/bin/awk '{print $1}'
}
verify_checksums() {
  if [ -x /usr/bin/shasum ]; then /usr/bin/shasum -a 256 -c SHA256SUMS > /dev/null;
  elif [ -x /usr/bin/sha256sum ]; then /usr/bin/sha256sum -c SHA256SUMS > /dev/null;
  else fail 'A SHA-256 verifier (shasum or sha256sum) is required.'; fi
}
copy_item() {
  if [ -x /usr/bin/ditto ]; then /usr/bin/ditto "$1" "$2";
  else /bin/cp -a "$1" "$2"; fi
}
release_id_ok() {
  case "$1" in ''|*[!A-Za-z0-9._+-]*) return 1 ;; esac
  printf '%s\n' "$1" | /usr/bin/grep -Eq '^[A-Za-z0-9][A-Za-z0-9._+-]*-[0-9a-f]{12}$'
}
runtime_inventory() {
  # find does not follow links. Batch arguments preserve spaces without eval,
  # and type+target records distinguish files, empty directories and links.
  LC_ALL=C /usr/bin/find "$1" -mindepth 1 -exec /bin/sh -c '
    root=$1; shift
    NL="
"
    read_target() {
      value=$(/usr/bin/readlink "$1" && printf ".") || exit 1
      value=${value%.}; value=${value%"$NL"}
      case "$value" in *[[:cntrl:]]*) exit 1 ;; esac
    }
    for entry do
      relative=${entry#"$root"/}
      case "$relative" in *[[:cntrl:]]*) exit 1 ;; esac
      if [ -L "$entry" ]; then
        read_target "$entry"; original=$value
        candidate=$entry; hops=0
        while [ -L "$candidate" ]; do
          hops=$((hops + 1)); [ "$hops" -le 40 ] || exit 1
          read_target "$candidate"
          case "$value" in /*) exit 1 ;; esac
          parent=$(CDPATH= cd -- "$(dirname -- "$candidate")/$(dirname -- "$value")" && pwd -P) || exit 1
          candidate="$parent/$(basename -- "$value")"
          case "$candidate" in "$root"|"$root/"*) ;; *) exit 1 ;; esac
        done
        [ -e "$candidate" ] || exit 1
        if [ -d "$candidate" ]; then candidate=$(CDPATH= cd -- "$candidate" && pwd -P) || exit 1; fi
        case "$candidate" in "$root"|"$root/"*) ;; *) exit 1 ;; esac
        printf "L\t%s\t%s\n" "$relative" "$original"
      elif [ -d "$entry" ]; then printf "D\t%s\n" "$relative"
      elif [ -f "$entry" ]; then printf "F\t%s\n" "$relative"
      else exit 1; fi
    done
  ' inventory "$1" {} +
}
verify_payload() {
  PAYLOAD=$1
  [ -d "$PAYLOAD/runtime" ] && [ ! -L "$PAYLOAD/runtime" ] || fail 'Runtime root is missing or is a symbolic link.'
  [ -f "$PAYLOAD/RUNTIME-INVENTORY" ] && [ ! -L "$PAYLOAD/RUNTIME-INVENTORY" ] || fail 'Exact runtime inventory is missing or unsafe.'
  [ -f "$PAYLOAD/SHA256SUMS" ] && [ ! -L "$PAYLOAD/SHA256SUMS" ] || fail 'Release checksums are missing or unsafe.'
  ACTUAL=$(runtime_inventory "$PAYLOAD/runtime") || fail 'Runtime contains an unsupported path, special file, or escaping symbolic link. Nothing was changed.'
  ACTUAL=$(printf '%s\n' "$ACTUAL" | LC_ALL=C /usr/bin/sort)
  EXPECTED=$(cat "$PAYLOAD/RUNTIME-INVENTORY")
  [ "$ACTUAL" = "$EXPECTED" ] || fail 'Runtime inventory changed or contains unexpected user files/directories. They were preserved.'
  [ -f "$PAYLOAD/runtime/native/liquid-agent" ] && [ -x "$PAYLOAD/runtime/native/liquid-agent" ] && [ ! -L "$PAYLOAD/runtime/native/liquid-agent" ] || fail 'Native executable is missing or unsafe.'
  (cd "$PAYLOAD" && verify_checksums) || fail 'Immutable release checksum verification failed. Nothing was changed.'
}
validate_owner() {
  [ -f "$OWNER" ] || fail 'Existing installation has no CLI ownership marker. Nothing was replaced.'
  [ "$(field "$OWNER" product)" = 'liquid-agent-cli-v1' ] || fail 'Installation product identity did not match.'
  [ "$(field "$OWNER" prefix)" = "$PREFIX" ] || fail 'Installation prefix ownership did not match.'
  INSTALLATION_ID=$(field "$OWNER" installation_id)
  case "$INSTALLATION_ID" in ''|*[!0-9a-f]*) fail 'Invalid installation identity.' ;; esac
  printf '%s\n' "$INSTALLATION_ID" | /usr/bin/grep -Eq '^[0-9a-f]{32}$' || fail 'Invalid installation identity.'
  [ -d "$ROOT/versions" ] && [ ! -L "$ROOT/versions" ] || fail 'Version storage is missing or is a symbolic link.'
  for ENTRY in "$ROOT"/* "$ROOT"/.[!.]* "$ROOT"/..?*; do
    [ -e "$ENTRY" ] || [ -L "$ENTRY" ] || continue
    case "$(basename -- "$ENTRY")" in versions|current|previous|.liquid-agent-cli-owner|.install-lock) ;; *) fail 'Unexpected files in application storage; nothing was removed or replaced.' ;; esac
    [ ! -L "$ENTRY" ] || fail 'Application storage contains an unexpected symbolic link.'
  done
  if [ -e "$SHIM" ]; then
    [ -f "$SHIM" ] || fail 'The command target is not a regular file.'
    [ "$(digest "$SHIM")" = "$(field "$OWNER" shim_sha256)" ] || fail 'The existing command was changed or belongs to another application.'
  else
    fail 'The owned command is missing; no installation files were changed.'
  fi
}
validate_version() {
  release_id_ok "$1" || fail 'Invalid version pointer.'
  VERSION_ROOT="$ROOT/versions/$1"
  [ -d "$VERSION_ROOT" ] && [ ! -L "$VERSION_ROOT" ] || fail 'Version directory is missing or is a symbolic link.'
  [ -f "$VERSION_ROOT/.liquid-agent-cli-release" ] && [ ! -L "$VERSION_ROOT/.liquid-agent-cli-release" ] || fail 'Release identity is missing.'
  [ "$(field "$VERSION_ROOT/.liquid-agent-cli-release" product)" = 'liquid-agent-cli-v1' ] || fail 'Release product identity did not match.'
  [ "$(field "$VERSION_ROOT/.liquid-agent-cli-release" release_id)" = "$1" ] || fail 'Release version identity did not match.'
  [ -f "$VERSION_ROOT/.liquid-agent-cli-installation" ] && [ ! -L "$VERSION_ROOT/.liquid-agent-cli-installation" ] || fail 'Version ownership is missing.'
  [ "$(field "$VERSION_ROOT/.liquid-agent-cli-installation" installation_id)" = "$INSTALLATION_ID" ] || fail 'Version belongs to another installation.'
  for ENTRY in "$VERSION_ROOT"/* "$VERSION_ROOT"/.[!.]* "$VERSION_ROOT"/..?*; do
    [ -e "$ENTRY" ] || [ -L "$ENTRY" ] || continue
    case "$(basename -- "$ENTRY")" in runtime|bin|install.sh|uninstall.sh|READ-ME-FIRST.txt|VERSION|manifest.json|SHA256SUMS|RUNTIME-INVENTORY|.liquid-agent-cli-release|.liquid-agent-cli-installation) ;; *) fail 'Unexpected files or user data inside an application version. They were preserved.' ;; esac
    [ ! -L "$ENTRY" ] || fail 'Unexpected version-level symbolic link.'
  done
  for ENTRY in "$VERSION_ROOT/bin"/* "$VERSION_ROOT/bin"/.[!.]* "$VERSION_ROOT/bin"/..?*; do
    [ -e "$ENTRY" ] || [ -L "$ENTRY" ] || continue
    [ "$(basename -- "$ENTRY")" = liquid-agent ] && [ -f "$ENTRY" ] && [ ! -L "$ENTRY" ] || fail 'Unexpected files inside the version command directory. They were preserved.'
  done
  verify_payload "$VERSION_ROOT"
}
validate_pointer() {
  [ -f "$ROOT/$1" ] && [ ! -L "$ROOT/$1" ] || fail 'Version pointer is missing or unsafe.'
  POINTER=$(cat "$ROOT/$1")
  validate_version "$POINTER"
}
validate_all_versions() {
  for SAVED_VERSION in "$ROOT/versions"/* "$ROOT/versions"/.[!.]* "$ROOT/versions"/..?*; do
    [ -e "$SAVED_VERSION" ] || [ -L "$SAVED_VERSION" ] || continue
    validate_version "$(basename -- "$SAVED_VERSION")"
  done
  validate_pointer current
  if [ -e "$ROOT/previous" ] || [ -L "$ROOT/previous" ]; then validate_pointer previous; fi
}
atomic_pointer() {
  POINTER_TEMP=$(/usr/bin/mktemp "$ROOT/.install-lock/pointer.XXXXXX")
  printf '%s\n' "$2" > "$POINTER_TEMP"
  chmod 600 "$POINTER_TEMP"
  /bin/mv -f "$POINTER_TEMP" "$ROOT/$1"
}
STAGING=''
LOCKED=0
NEW_INSTALL=0
COMPLETE=0
cleanup() {
  if [ -n "$STAGING" ] && [ -d "$STAGING" ]; then
    # Only the exact mktemp directory created by this process is disposable.
    case "$STAGING" in "$ROOT"/.install-lock/stage.*) /bin/rm -rf -- "$STAGING" ;; esac
  fi
  if [ "$LOCKED" -eq 1 ]; then /bin/rmdir "$ROOT/.install-lock" 2>/dev/null || true; fi
  if [ "$NEW_INSTALL" -eq 1 ] && [ "$COMPLETE" -eq 0 ] && [ -f "$OWNER" ]; then
    # A failed first installation has no previous version to preserve. Retire
    # only this invocation's nonce-marked directory into an exact backup.
    if [ "$(field "$OWNER" installation_id)" = "$INSTALLATION_ID" ]; then
      FAILED="$PREFIX/share/.liquid-agent-cli-failed-$INSTALLATION_ID"
      if [ ! -e "$FAILED" ] && [ ! -L "$FAILED" ]; then
        if /bin/mv "$ROOT" "$FAILED"; then
          if [ -f "$SHIM" ] && [ ! -L "$SHIM" ] && [ "$(digest "$SHIM")" = "$(field "$FAILED/.liquid-agent-cli-owner" shim_sha256)" ]; then
            /bin/mv "$SHIM" "$FAILED/failed-command" || true
          fi
          printf '%s\n' "未完成的应用安装已保留在可恢复目录：$FAILED" >&2
        fi
      fi
    fi
  fi
}
trap cleanup 0
trap 'exit 1' 1 2 15
lock() {
  mkdir "$ROOT/.install-lock" 2>/dev/null || fail 'Another installer is running or a previous installer lock remains. Inspect it before retrying.'
  LOCKED=1
}
'''

INSTALL = COMMON + r'''
if [ "$ROLLBACK" -eq 1 ]; then
  [ -d "$ROOT" ] || fail 'No CLI installation exists at this prefix.'
  validate_owner
  lock
  validate_all_versions
  OLD=$(cat "$ROOT/current")
  validate_pointer previous
  TARGET=$(cat "$ROOT/previous")
  atomic_pointer previous "$OLD"
  atomic_pointer current "$TARGET"
  printf '%s\n' "已回退到 ${TARGET}。用户数据与凭证保持原位置。"
  exit 0
fi
[ -f "$HERE/.liquid-agent-cli-release" ] && [ ! -L "$HERE/.liquid-agent-cli-release" ] || fail 'Release identity is missing.'
[ "$(field "$HERE/.liquid-agent-cli-release" product)" = 'liquid-agent-cli-v1' ] || fail 'Release product identity did not match.'
RELEASE_ID=$(field "$HERE/.liquid-agent-cli-release" release_id)
release_id_ok "$RELEASE_ID" || fail 'Release identifier is invalid.'
PACKAGE_PLATFORM=$(field "$HERE/.liquid-agent-cli-release" platform)
case "$(/usr/bin/uname -s):$(/usr/bin/uname -m)" in
  Darwin:arm64) HOST_PLATFORM=macos-arm64 ;;
  Linux:x86_64) HOST_PLATFORM=linux-x64 ;;
  Linux:aarch64|Linux:arm64) HOST_PLATFORM=linux-arm64 ;;
  *) fail 'This native kit does not support the current system and CPU architecture.' ;;
esac
[ "$PACKAGE_PLATFORM" = "$HOST_PLATFORM" ] || fail 'The downloaded native kit does not match this system and CPU architecture.'
if [ "$HOST_PLATFORM" = macos-arm64 ]; then
  MINIMUM_MACOS=$(field "$HERE/.liquid-agent-cli-release" minimum_macos_from_binary_headers)
  if [ -n "$MINIMUM_MACOS" ]; then
    case "$MINIMUM_MACOS" in *[!0-9.]*) fail 'Invalid macOS binary compatibility floor.' ;; esac
    printf '%s\n' "$MINIMUM_MACOS" | /usr/bin/grep -Eq '^[0-9]+(\.[0-9]+){0,2}$' || fail 'Invalid macOS binary compatibility floor.'
    CURRENT_MACOS=$(/usr/bin/sw_vers -productVersion)
    /usr/bin/awk -v current="$CURRENT_MACOS" -v minimum="$MINIMUM_MACOS" 'BEGIN {
      split(current, c, "."); split(minimum, m, ".");
      for (i=1; i<=3; i++) { if (c[i]+0 > m[i]+0) exit 0; if (c[i]+0 < m[i]+0) exit 1; }
      exit 0;
    }' || fail "This complete native kit requires macOS ${MINIMUM_MACOS} or newer; this does not mean every supported OS version was tested."
  fi
fi
[ -f "$HERE/SHA256SUMS" ] && [ ! -L "$HERE/SHA256SUMS" ] || fail 'Release checksums are missing.'
printf '%s\n' '正在核验完整安装套件……'
verify_payload "$HERE"
if [ -e "$ROOT" ]; then
  [ -d "$ROOT" ] || fail 'Application storage is not a directory.'
  validate_owner
else
  [ ! -e "$SHIM" ] || fail 'An unrelated liquid-agent command already exists. It was preserved.'
  mkdir -p "$BIN" "$PREFIX/share"
  mkdir "$ROOT"
  NEW_INSTALL=1
  INSTALLATION_ID=$(/usr/bin/od -An -N16 -tx1 /dev/urandom | /usr/bin/tr -d ' \n')
  printf 'product=liquid-agent-cli-v1\ninstallation_id=%s\nprefix=%s\nshim_sha256=pending\n' "$INSTALLATION_ID" "$PREFIX" > "$OWNER"
  chmod 600 "$OWNER"
  mkdir "$ROOT/versions"
fi
lock
if [ "$NEW_INSTALL" -eq 0 ]; then validate_all_versions; fi
STAGING=$(/usr/bin/mktemp -d "$ROOT/.install-lock/stage.XXXXXX")
NEW="$STAGING/$RELEASE_ID"
mkdir "$NEW"
for ITEM in runtime bin install.sh uninstall.sh READ-ME-FIRST.txt VERSION manifest.json SHA256SUMS RUNTIME-INVENTORY .liquid-agent-cli-release; do
  copy_item "$HERE/$ITEM" "$NEW/$ITEM"
done
verify_payload "$NEW"
printf 'installation_id=%s\n' "$INSTALLATION_ID" > "$NEW/.liquid-agent-cli-installation"
chmod 600 "$NEW/.liquid-agent-cli-installation"
TARGET="$ROOT/versions/$RELEASE_ID"
if [ -e "$TARGET" ] || [ -L "$TARGET" ]; then
  validate_version "$RELEASE_ID"
else
  /bin/mv "$NEW" "$TARGET"
fi
if [ -f "$ROOT/current" ]; then
  validate_pointer current
  OLD=$(cat "$ROOT/current")
  if [ "$OLD" != "$RELEASE_ID" ]; then atomic_pointer previous "$OLD"; fi
elif [ -e "$ROOT/current" ] || [ -L "$ROOT/current" ]; then
  fail 'Unsafe current version pointer.'
fi
SHIM_TEMP="$STAGING/liquid-agent-shim"
printf '#!/bin/sh\n# LIQUID_AGENT_CLI_INSTALLATION:%s\nEXPECTED_INSTALLATION_ID=%s\n' "$INSTALLATION_ID" "$INSTALLATION_ID" > "$SHIM_TEMP"
cat >> "$SHIM_TEMP" <<'SHIM_BODY'
set -eu
CHECK="$(dirname -- "$0")/.."
while [ "$CHECK" != '/' ] && [ "$CHECK" != '.' ]; do
  [ ! -L "$CHECK" ] || { printf '%s\n' 'Unsafe symbolic-link command ancestor.' >&2; exit 1; }
  CHECK=$(dirname -- "$CHECK")
done
PREFIX=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
ROOT="$PREFIX/share/liquid-agent"
for CHECK in "$PREFIX/bin" "$PREFIX/share" "$ROOT" "$ROOT/versions" "$ROOT/current" "$ROOT/.liquid-agent-cli-owner"; do
  [ ! -L "$CHECK" ] || { printf '%s\n' 'Unsafe LIQUID-Agent installation ancestor or pointer.' >&2; exit 1; }
done
[ -f "$ROOT/.liquid-agent-cli-owner" ] && [ "$(/usr/bin/sed -n 's/^installation_id=//p' "$ROOT/.liquid-agent-cli-owner")" = "$EXPECTED_INSTALLATION_ID" ] || { printf '%s\n' 'LIQUID-Agent installation ownership did not match.' >&2; exit 1; }
[ "$(/usr/bin/sed -n 's/^prefix=//p' "$ROOT/.liquid-agent-cli-owner")" = "$PREFIX" ] || exit 1
RELEASE_ID=$(cat "$ROOT/current")
case "$RELEASE_ID" in ''|*[!A-Za-z0-9._+-]*) exit 1 ;; esac
printf '%s\n' "$RELEASE_ID" | /usr/bin/grep -Eq '^[A-Za-z0-9][A-Za-z0-9._+-]*-[0-9a-f]{12}$' || exit 1
VERSION_ROOT="$ROOT/versions/$RELEASE_ID"
for CHECK in "$VERSION_ROOT" "$VERSION_ROOT/bin" "$VERSION_ROOT/runtime" "$VERSION_ROOT/runtime/native" "$VERSION_ROOT/bin/liquid-agent" "$VERSION_ROOT/runtime/native/liquid-agent" "$VERSION_ROOT/install.sh" "$VERSION_ROOT/uninstall.sh" "$VERSION_ROOT/.liquid-agent-cli-installation"; do
  [ ! -L "$CHECK" ] || { printf '%s\n' 'Unsafe LIQUID-Agent version ancestor or command.' >&2; exit 1; }
done
[ "$(/usr/bin/sed -n 's/^installation_id=//p' "$VERSION_ROOT/.liquid-agent-cli-installation")" = "$EXPECTED_INSTALLATION_ID" ] || exit 1
case "${1-}" in
  uninstall) shift; [ "$#" -eq 0 ] || { printf '%s\n' 'Usage: liquid-agent uninstall' >&2; exit 1; }; exec "$ROOT/versions/$RELEASE_ID/uninstall.sh" --prefix "$PREFIX" ;;
  update) if [ "${2-}" = '--rollback' ] && [ "$#" -eq 2 ]; then exec "$ROOT/versions/$RELEASE_ID/install.sh" --prefix "$PREFIX" --rollback; fi ;;
esac
exec "$ROOT/versions/$RELEASE_ID/bin/liquid-agent" "$@"
SHIM_BODY
chmod 755 "$SHIM_TEMP"
SHIM_HASH=$(digest "$SHIM_TEMP")
OWNER_TEMP="$STAGING/owner"
printf 'product=liquid-agent-cli-v1\ninstallation_id=%s\nprefix=%s\nshim_sha256=%s\n' "$INSTALLATION_ID" "$PREFIX" "$SHIM_HASH" > "$OWNER_TEMP"
chmod 600 "$OWNER_TEMP"
/bin/mv -f "$SHIM_TEMP" "$SHIM"
/bin/mv -f "$OWNER_TEMP" "$OWNER"
atomic_pointer current "$RELEASE_ID"
COMPLETE=1
printf '%s\n' "已安装完整 LIQUID-Agent：$SHIM" '运行 liquid-agent 或 liquid-agent web 打开完整 Web 工作区；liquid-agent cli 打开完整命令行。' '用户数据与凭证独立保存，升级不会删除。'
case ":${PATH}:" in *":$BIN:"*) ;; *) printf '%s\n' "请将 ${BIN} 加入 PATH；现在也可直接运行 ${SHIM}。安装器没有修改 shell 配置。" ;; esac
'''

UNINSTALL = COMMON + r'''
[ "$ROLLBACK" -eq 0 ] || fail 'Use install.sh --rollback to select the previous version.'
if [ ! -e "$ROOT" ] && [ ! -e "$SHIM" ]; then
  printf '%s\n' '此目录没有 LIQUID-Agent CLI 安装。'
  exit 0
fi
validate_owner
lock
validate_all_versions
BACKUP=$(/usr/bin/mktemp -d "$PREFIX/share/.liquid-agent-cli-uninstalled.XXXXXX")
/bin/mv "$SHIM" "$BACKUP/liquid-agent-command"
# Move only the installation verified above. Never remove data/configuration
# directories. Keeping this exact backup also makes uninstall recoverable.
/bin/mv "$ROOT" "$BACKUP/liquid-agent"
ROOT="$BACKUP/liquid-agent"
printf '%s\n' 'LIQUID-Agent 已卸载。用户数据、凭证和研究文件保留在原位置。' "应用备份可恢复：$BACKUP"
'''


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def validate_runtime(source: Path) -> None:
    required = ("native/liquid-agent", "frontend/dist/index.html", "configs/default.yaml",
                "templates/report.html.j2", "build-info.json")
    for relative in required:
        if not (source / relative).is_file():
            raise ValueError(f"Complete compiled application resource is missing: {relative}")
    for relative in ("skills", "ref", "frontend/dist/docs"):
        if not (source / relative).is_dir():
            raise ValueError(f"Complete application resource directory is missing: {relative}")
    for path in source.rglob("*"):
        relative = path.relative_to(source).as_posix()
        if hasattr(path, "is_junction") and path.is_junction():
            raise ValueError(f"Runtime junction is not an ordinary POSIX payload entry: {relative}")
        if any(ord(character) < 32 or ord(character) == 127 for character in relative):
            raise ValueError("Runtime filenames must not contain control characters.")
        if path.is_symlink():
            if any(ord(character) < 32 or ord(character) == 127 for character in os.readlink(path)):
                raise ValueError("Runtime symbolic-link targets must not contain control characters.")
            if not path.exists() or not path.resolve().is_relative_to(source.resolve()):
                raise ValueError(f"Runtime symlink leaves the application or is dangling: {relative}")
        elif not path.is_file() and not path.is_dir():
            raise ValueError(f"Unsupported runtime special file: {relative}")
        if path.is_file() and path.suffix in {".py", ".pyc", ".pyo", ".ts", ".tsx", ".map"}:
            raise ValueError(f"Unexpected development source in application resources: {path.relative_to(source)}")
        if path.name in {".env", "AGENTS.md", ".git", "llm_config.json", ".liquid-agent-memory", "user"}:
            raise ValueError(f"Unexpected private/development resource: {path.relative_to(source)}")


def write_text(path: Path, value: str, *, executable: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")
    if executable:
        path.chmod(0o755)


def runtime_inventory_text(root: Path) -> str:
    """An exact portable inventory; tabs/newlines are forbidden by the audit."""
    records = []
    for path in root.rglob("*"):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            records.append(f"L\t{relative}\t{os.readlink(path)}")
        elif path.is_dir():
            records.append(f"D\t{relative}")
        elif path.is_file():
            records.append(f"F\t{relative}")
        else:
            raise ValueError(f"Unsupported runtime special file: {relative}")
    return "".join(record + "\n" for record in sorted(records, key=os.fsencode))


def create_kit(app: Path | None, output: Path, version: str | None = None, *, no_tar: bool = False,
               resources: Path | None = None, platform_name: str | None = None) -> dict:
    app = app.resolve() if app else None
    source = resources.resolve() if resources else app / "Contents/Resources/liquid-agent"
    validate_runtime(source)
    info = json.loads((source / "build-info.json").read_text(encoding="utf-8"))
    version = version or str(info["version"])
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", version):
        raise ValueError("Version must be a safe filename component.")
    if str(info["version"]) != version:
        raise ValueError("Kit version must match the already compiled application version.")
    platform_name = platform_name or info.get("platform", "macos-arm64")
    if platform_name not in {"macos-arm64", "linux-x64", "linux-arm64"}:
        raise ValueError("POSIX kits support macos-arm64, linux-x64 or linux-arm64 resources.")
    if info.get("platform") and info["platform"] != platform_name:
        raise ValueError("Requested kit platform does not match the compiled resource metadata.")
    minimum_macos = info.get("minimum_macos_from_binary_headers")
    if minimum_macos is not None and (not isinstance(minimum_macos, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,2}", minimum_macos)):
        raise ValueError("Invalid macOS binary compatibility floor in build metadata.")
    source_hash = hashlib.sha256()
    # Native resources can stay identical while the installer/launcher is
    # repaired. Such kits need distinct immutable IDs, not a silent reuse of
    # the older launcher. Include the generator and actual template bindings.
    source_hash.update(b"compiled-cli-kit-v1\0")
    source_hash.update(digest(Path(__file__)).encode())
    for template in (LAUNCHER, INSTALL, UNINSTALL):
        source_hash.update(template.encode())
        source_hash.update(b"\0")
    for path in sorted(source.rglob("*")):
        source_hash.update(path.relative_to(source).as_posix().encode())
        if path.is_symlink():
            source_hash.update(b"L\0" + os.fsencode(os.readlink(path)))
        elif path.is_dir():
            source_hash.update(b"D\0")
        if path.is_file():
            source_hash.update(b"F\0")
            source_hash.update(digest(path).encode())
    release_id = version + "-" + source_hash.hexdigest()[:12]
    output = output.resolve()
    boundary = app or source
    if output == boundary or output.is_relative_to(boundary) or boundary.is_relative_to(output):
        raise ValueError("Choose an output directory separate from the application bundle.")
    output.mkdir(parents=True, exist_ok=True)
    name = f"LiquidAgent-v{version}-{platform_name}-kit"
    kit = output / name
    if kit.exists():
        raise FileExistsError(f"Existing kit preserved; choose a new output directory: {kit}")
    kit.mkdir()
    shutil.copytree(source, kit / "runtime", symlinks=True)
    for original in source.rglob("*"):
        if original.is_symlink() and Path(os.readlink(original)).is_absolute():
            link = kit / "runtime" / original.relative_to(source)
            target = kit / "runtime" / original.resolve().relative_to(source)
            link.unlink()
            link.symlink_to(os.path.relpath(target, link.parent), target_is_directory=target.is_dir())
    write_text(kit / "RUNTIME-INVENTORY", runtime_inventory_text(kit / "runtime"))
    write_text(kit / "bin/liquid-agent", LAUNCHER, executable=True)
    write_text(kit / "install.sh", INSTALL, executable=True)
    write_text(kit / "uninstall.sh", UNINSTALL, executable=True)
    write_text(kit / "VERSION", version + "\n")
    write_text(kit / ".liquid-agent-cli-release", f"product=liquid-agent-cli-v1\nrelease_id={release_id}\nversion={version}\nplatform={platform_name}\nminimum_macos_from_binary_headers={minimum_macos or ''}\n")
    platform_title = {"macos-arm64": "macOS Apple Silicon", "linux-x64": "Linux x86_64", "linux-arm64": "Linux ARM64"}[platform_name]
    compatibility_note = ""
    if platform_name == "macos-arm64":
        minimum_macos = info.get("minimum_macos_from_binary_headers")
        tested_macos = info.get("tested_macos") or info.get("build_macos_version") or platform.mac_ver()[0]
        compatibility_note = (
            f"完整二进制头信息推导的最低 macOS 版本：{minimum_macos or '尚未记录'}。\n"
            f"构建/本地验收使用的系统：macOS {tested_macos or '尚未记录'}；最低版本推导不等于已在该版本或所有更新系统验收。\n"
        )
    security_note = ('''此测试版本未做 Apple Developer ID 签名或公证。下载后 macOS 可能显示安全提示；
请核验发行方提供的 SHA256SUMS，按系统正常的“隐私与安全性”提示操作。
安装脚本不会删除 quarantine 属性、关闭 Gatekeeper 或绕过系统安全策略。'''
                     if platform_name == "macos-arm64" else
                     '''此测试版本未提供发行商代码签名。安装前请核验发行方提供的 SHA256SUMS。
安装器在用户权限下运行，不修改或绕过系统安全策略。''')
    write_text(kit / "READ-ME-FIRST.txt", f'''LIQUID-Agent {version}｜{platform_title} 完整 Web + CLI 安装套件

这是完整 LIQUID-Agent。终端安装只是安装方式；Web 工作区、CLI、文档、
内置 skills、配置、参考资源和已编译科学后端全部保留。
主程序无需用户预装 Python、Node、npm、conda，也不要求 Apple 开发者账号或 App Store。

1. 解压安装套件。在终端进入解压目录，运行：
     sh install.sh
   默认安装到 ~/.local/bin/liquid-agent 和 ~/.local/share/liquid-agent。
   安装器会提示如何把 ~/.local/bin 加入 PATH，不自动改动 shell 配置。

2. 运行完整 Web 工作区（自动打开本地浏览器）：
     ~/.local/bin/liquid-agent
     ~/.local/bin/liquid-agent web
   完整命令行：
     ~/.local/bin/liquid-agent cli
   client/workbench/app 等常用命令也打开 Web；wiki/portal/home/site
   保留原公共门户链接（加 --no-open 可只打印链接）。
   assistant plan DATASET / assistant run DATASET 保留原便利用法。
   版本/环境诊断：liquid-agent --version；liquid-agent doctor
   私有存储可指定：liquid-agent web --user-data-dir /absolute/dedicated/folder

3. 升级：先退出正在使用的 LIQUID-Agent，再解压新版套件并运行 sh install.sh。
   所有旧版本保留；回退上一个版本：liquid-agent update --rollback
   自定义安装：sh install.sh --prefix /absolute/isolated/prefix
   卸载：liquid-agent uninstall，或 sh uninstall.sh [--prefix /absolute/prefix]
   卸载将已核验的应用移到可恢复备份，并保留所有独立用户数据和凭证。
   升级、回退、卸载前会核对所有保留版本的完整路径清单和 SHA256。
   应用目录发现额外文件/空目录、链接变化或修改后会安全拒绝，不移动研究文件。

默认启动的本地端口是 8765。其他服务占用时可用 liquid-agent web --port NUMBER。
关闭最后一个工作区浏览器页面后，本应用的服务会停止；终端前台运行也可按 Ctrl-C。
文件、模型和凭证位于用户选择的独立目录，应用升级不会把研究数据放进安装包。
外部科学工具、本地推理运行器及模型权重仍是单独的可选依赖。

{security_note}

早鸟准入和现有协议保持不变；见 runtime/EARLY-ACCESS-AGREEMENT.md（若已附带）。
第三方许可见 runtime/THIRD-PARTY-NOTICES.txt 和 runtime/third-party-licenses/。
自有后端已编译；浏览器资源与 Markdown skills 可读取，编译不能阻止逆向。
此构建仅针对 {platform_title}；其他系统/架构需要分别构建和验收。
{compatibility_note}
''')
    manifest = {"name": "LIQUID-Agent", "version": version, "release_id": release_id,
                "platform": platform_name, "installation": "shell CLI kit",
                "product_interfaces": ["full production Web", "full scientific CLI"],
                "resource_root": "runtime", "developer_runtime_required": False,
                "runtime_inventory": "RUNTIME-INVENTORY", "retained_version_validation": "exact inventory and SHA256 before upgrade/rollback/uninstall",
                "minimum_macos_from_binary_headers": info.get("minimum_macos_from_binary_headers"),
                "tested_macos": (info.get("tested_macos") or info.get("build_macos_version") or platform.mac_ver()[0]) if platform_name == "macos-arm64" else None,
                "source_bundle": "compiled application resources", "build": info}
    write_text(kit / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    hashes = [(path.relative_to(kit).as_posix(), digest(path)) for path in sorted(kit.rglob("*")) if path.is_file()]
    write_text(kit / "SHA256SUMS", "".join(f"{checksum}  {relative}\n" for relative, checksum in hashes))
    subprocess.run(["/bin/sh", "-n", str(kit / "install.sh")], check=True)
    subprocess.run(["/bin/sh", "-n", str(kit / "uninstall.sh")], check=True)
    subprocess.run(["/bin/sh", "-n", str(kit / "bin/liquid-agent")], check=True)
    archives = []
    archive = output / (name + ".zip")
    if Path("/usr/bin/ditto").is_file():
        subprocess.run(["/usr/bin/ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(kit), str(archive)], check=True)
    else:
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as stream:
            for path in sorted(kit.rglob("*")):
                relative = name + "/" + path.relative_to(kit).as_posix()
                if path.is_symlink():
                    entry = zipfile.ZipInfo(relative)
                    entry.create_system = 3
                    entry.external_attr = (0o120777 << 16)
                    stream.writestr(entry, os.readlink(path))
                else:
                    stream.write(path, relative)
    archives.append(archive)
    if not no_tar:
        archive = output / (name + ".tar.gz")
        with tarfile.open(archive, "w:gz", format=tarfile.PAX_FORMAT) as stream:
            stream.add(kit, arcname=name)
        archives.append(archive)
    checksums = {path.name: digest(path) for path in archives}
    write_text(output / "SHA256SUMS", "".join(f"{checksum}  {name}\n" for name, checksum in checksums.items()))
    report = {"kit": str(kit), "release_id": release_id, "archives": checksums,
              "runtime_files": sum(path.is_file() for path in (kit / "runtime").rglob("*"))}
    write_text(output / "manifest.json", json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--app", type=Path)
    source.add_argument("--resources", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True, help="Private candidate output; final distribution uses build_distribution.py")
    parser.add_argument("--version")
    parser.add_argument("--no-tar", action="store_true")
    parser.add_argument("--platform", choices=["macos-arm64", "linux-x64", "linux-arm64"])
    args = parser.parse_args()
    public_root = Path(__file__).resolve().parents[2]
    if args.output_dir.resolve().is_relative_to(public_root):
        parser.error("Intermediate kits must stay outside the project workspace; use the accepted distribution exporter for public files.")
    print(json.dumps(create_kit(args.app, args.output_dir, args.version, no_tar=args.no_tar,
                               resources=args.resources, platform_name=args.platform), indent=2))


if __name__ == "__main__":
    main()
