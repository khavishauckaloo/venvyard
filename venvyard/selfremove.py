"""Removing venvyard itself, however it was installed.

Environments are never touched: only the program and the lines it needs in
the shell startup files.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .core import VenvyardError

MARKER = ".install-sh"           # written by install.sh, holds the bin folder
BEGIN = "# >>> venvyard shell integration >>>"
END = "# <<< venvyard shell integration <<<"
RC_FILES = (".bashrc", ".zshrc", ".profile", ".config/fish/config.fish")
# Only the lines the documentation says to add; anything else is left alone.
MANUAL = re.compile(
    r'^\s*(eval\s+"\$\((command\s+)?venvyard\s+--shell-init\s+(bash|zsh)\)"'
    r'|(command\s+)?venvyard\s+--shell-init\s+fish\s*\|\s*source)'
    r'\s*(#.*)?$')


def detect() -> tuple:
    """Return (method, detail) for the copy of venvyard that is running."""
    package = Path(__file__).resolve().parent
    marker = package.parent / MARKER
    if marker.is_file():
        return "install.sh", Path(marker.read_text().strip())
    prefix = Path(sys.prefix)
    if (prefix / "pipx_metadata.json").is_file():
        return "pipx", ["pipx", "uninstall", "venvyard"]
    if (prefix / "uv-receipt.toml").is_file():
        return "uv tool", ["uv", "tool", "uninstall", "venvyard"]
    try:
        from importlib.metadata import distribution
        installed = Path(distribution("venvyard").locate_file("venvyard")).resolve()
    except Exception:
        installed = None
    if installed == package:
        return "pip", [sys.executable, "-m", "pip", "uninstall", "-y", "venvyard"]
    return "source", package.parent


def installer_files(bin_dir: Path) -> list:
    """What install.sh created, keeping only things that are really ours."""
    library = Path(__file__).resolve().parent.parent
    found = []
    launcher = bin_dir / "venvyard"
    alias = bin_dir / "vy"
    if alias.is_symlink() and os.readlink(str(alias)) == str(launcher):
        found.append(alias)
    if launcher.is_file() and "venvyard launcher" in launcher.read_text(errors="replace"):
        found.append(launcher)
    completion = Path.home() / ".local/share/bash-completion/completions/venvyard"
    if completion.is_file():
        found.append(completion)
    found.append(library)
    return found


def without_integration(text: str) -> str:
    lines = text.splitlines(keepends=True)
    kept, block = [], []
    for line in lines:
        if block or BEGIN in line:
            block.append(line)
            if END in line:
                block = []
        elif not MANUAL.match(line.rstrip("\r\n")):
            kept.append(line)
    # A block with no end marker is damaged: keep it rather than guess.
    return "".join(kept + block)


def shell_files() -> list:
    """(path, new text) for every startup file that mentions us."""
    changes = []
    for name in RC_FILES:
        rc = Path.home() / name
        try:
            text = rc.read_text(errors="surrogateescape")
        except OSError:
            continue
        new = without_integration(text)
        if new != text:
            changes.append((rc, new))
    return changes


def remove_path(path: Path) -> None:
    if not os.access(str(path.parent), os.W_OK):       # a --system install
        if subprocess.call(["sudo", "rm", "-rf", "--", str(path)]) != 0:
            raise VenvyardError(f"could not remove {path}")
    elif path.is_dir() and not path.is_symlink():
        shutil.rmtree(str(path))
    else:
        path.unlink()


def run_manager(command: list) -> None:
    try:
        code = subprocess.call(command)
    except FileNotFoundError:
        raise VenvyardError(f"{command[0]} was not found on your PATH")
    if code != 0:
        raise VenvyardError(f"'{' '.join(command)}' failed, so nothing else was changed")


def clean(changes: list) -> None:
    for rc, text in changes:
        rc.write_text(text, errors="surrogateescape")
