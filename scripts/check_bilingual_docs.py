#!/usr/bin/env python3
"""Validate English-first documentation without translating executable assets.

The default translation audit preserves links, examples and technical tokens.
Use --release to check separately authored English and Chinese release pages.
A pre-edit tar archive additionally checks original English and protected files.
"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
import re
import tarfile
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
MARKER = "<!-- BEGIN CHINESE TRANSLATION -->"
PREFIX = '<a id="english"></a>\n\n[English](#english) | [\u7b80\u4f53\u4e2d\u6587](#chinese)\n\n'
EXTRA_DOCS = ("README.md", "skills/README.md")


def documents() -> list[Path]:
    return sorted([*ROOT.joinpath("docs").rglob("*.md"), *(ROOT / p for p in EXTRA_DOCS)])


def fenced_blocks(text: str) -> list[str]:
    blocks, block, fence = [], [], ""
    for line in text.splitlines():
        opening = re.match(r"^\s*(`{3,}|~{3,})(.*)$", line)
        if not fence and opening:
            fence = opening[1]
            block = [line]
        elif fence:
            block.append(line)
            if re.fullmatch(r"\s*" + re.escape(fence[0]) + r"{" + str(len(fence)) + r",}\s*", line):
                blocks.append("\n".join(block))
                block, fence = [], ""
    if fence:
        raise ValueError("Unclosed fenced code block")
    return blocks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, help="Optional tar snapshot captured before translation")
    parser.add_argument("--release", action="store_true",
                        help="Validate independent English and Chinese release guides and resolve their links")
    args = parser.parse_args()
    compare_translation = not args.release or args.baseline is not None
    errors = []
    original = {}
    if args.baseline:
        with tarfile.open(args.baseline) as archive:
            for member in archive.getmembers():
                # macOS tar may add AppleDouble metadata absent from the tree.
                if member.isfile() and not Path(member.name).name.startswith("._"):
                    handle = archive.extractfile(member)
                    original[member.name.removeprefix("./")] = handle.read() if handle else b""
    for path in documents():
        name = str(path.relative_to(ROOT))
        text = path.read_text(encoding="utf-8")
        if not text.startswith(PREFIX) or text.count(MARKER) != 1:
            errors.append(f"{name}: expected English-first prefix and one translation marker")
            continue
        english, chinese = text[len(PREFIX):].split(MARKER, 1)
        if '<a id="chinese"></a>' not in chinese or not re.search(r"[\u4e00-\u9fff]", chinese):
            errors.append(f"{name}: Chinese anchor or translation is missing")
        if name in original and english.strip() != original[name].decode("utf-8").strip():
            errors.append(f"{name}: original English section changed")
        if not re.search(r"^# .+", english, re.M) or not re.search(r"^# .+", chinese, re.M):
            errors.append(f"{name}: each language needs a document heading")
        try:
            english_blocks = fenced_blocks(english)
            chinese_blocks = fenced_blocks(chinese)
        except ValueError as error:
            errors.append(f"{name}: {error}")
            continue
        link_pattern = r"\]\(([^)\n]+)\)"
        for locale, content in (("en", english), ("zh", chinese)):
            for link in re.findall(link_pattern, content):
                target = urlsplit(link.strip("<>"))
                if target.scheme or target.netloc or not target.path or target.path.startswith("/"):
                    continue
                if not (path.parent / unquote(target.path)).exists():
                    errors.append(f"{name} [{locale}]: missing link target {target.path}")
        if compare_translation:
            if english_blocks != chinese_blocks:
                errors.append(f"{name}: code examples differ between language sections")
            if Counter(re.findall(link_pattern, english)) != Counter(re.findall(link_pattern, chinese)):
                errors.append(f"{name}: link destinations or image references differ")
            for token in set(re.findall(r"(?<!`)`([^`\n]+)`(?!`)", english)):
                if not re.search(r"[\u4e00-\u9fff]", token) and f"`{token}`" not in chinese:
                    errors.append(f"{name}: missing technical identifier {token[:80]!r}")
    for name, content in original.items():
        protected = name == "AGENTS.md" or name == "mkdocs.yml" or (
            name.startswith("skills/") and name not in EXTRA_DOCS
        )
        if protected:
            path = ROOT / name
            if not path.is_file() or path.read_bytes() != content:
                errors.append(f"{name}: protected instructions/configuration changed")
    for error in errors:
        print(error)
    print(f"Checked {len(documents())} bilingual documents; {len(errors)} issue(s).")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
