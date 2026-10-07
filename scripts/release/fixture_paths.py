"""Real filesystem-link fixtures without requiring Windows administrator rights.

Directory junctions exercise the Windows reparse-point boundary regardless of
administrator/developer-mode symlink privileges. File-symlink-only tests can report the exact
missing OS capability; a copied file must never be called a symlink fixture.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess


def directory_link(link: Path, target: Path) -> None:
    if os.name != "nt":
        link.symlink_to(target, target_is_directory=True)
        return
    env = os.environ.copy()
    # Windows PowerShell 5 adds the native junction prefix itself. Supplying
    # an extended-length target would produce an invalid doubled prefix.
    target_text = str(target.absolute())
    if target_text.startswith("\\\\?\\UNC\\"):
        target_text = "\\\\" + target_text[len("\\\\?\\UNC\\"):]
    else:
        target_text = target_text.removeprefix("\\\\?\\")
    env.update(LCRC_FIXTURE_LINK=str(link.absolute()), LCRC_FIXTURE_TARGET=target_text)
    subprocess.run([
        "powershell.exe", "-NoProfile", "-Command",
        "New-Item -ItemType Junction -Path $env:LCRC_FIXTURE_LINK "
        "-Target $env:LCRC_FIXTURE_TARGET -ErrorAction Stop | Out-Null",
    ], env=env, check=True, capture_output=True, text=True)
    if not link.is_junction() or not link.exists() or link.resolve() != target.resolve():
        raise AssertionError("The Windows directory fixture is not a real working junction to its intended target.")


def file_symlink(link: Path, target: str | Path) -> bool:
    """Return False only when Windows explicitly denies symlink privilege."""
    try:
        link.symlink_to(target)
        return True
    except OSError as error:
        if os.name != "nt" or error.winerror != 1314:
            raise
        return False


def remove_directory_link(link: Path) -> None:
    """Remove the link itself, never recursively delete its target."""
    if link.is_symlink():
        link.unlink()
    elif os.name == "nt" and link.is_junction():
        link.rmdir()
    else:
        raise ValueError("Refusing to remove an ordinary directory as a link fixture.")


def posix_syntax_run(command: list[str], **kwargs) -> subprocess.CompletedProcess:
    """Check POSIX script syntax with Git's real shell on a Windows test host.

    This adapts only ``/bin/sh -n``. It never changes release scripts or allows
    a POSIX installer fixture to execute on the wrong native host.
    """
    if os.name == "nt" and command[:2] == ["/bin/sh", "-n"]:
        git = shutil.which("git")
        candidates = [] if git is None else [Path(git).parent.parent / "bin/sh.exe", Path(git).parent / "sh.exe"]
        shell = next((path for path in candidates if path.is_file()), None)
        if shell is None:
            raise RuntimeError("POSIX syntax fixtures on Windows require an independently installed Git for Windows shell.")
        command = [str(shell), "-n", *[value.removeprefix("\\\\?\\").replace("\\", "/") for value in command[2:]]]
    return subprocess.run(command, **kwargs)
