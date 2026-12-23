"""Activation through real shells, the installer, and the menu."""
from __future__ import annotations

import os
import pty
import select
import shutil
import subprocess
import sys
import time

import pytest

from .conftest import REPO

pytestmark = pytest.mark.slow


def installed(box):
    """Run install.sh into the fake HOME and return the bin directory."""
    prefix = box.home / ".local"
    proc = box.sh(f"'{REPO}/install.sh' --prefix '{prefix}' --quiet")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    box.env.pop("PYTHONPATH")
    box.env["PATH"] = f"{prefix / 'bin'}{os.pathsep}{box.env['PATH']}"
    return prefix / "bin"


@pytest.mark.parametrize("shell", ["bash", "zsh", "fish"])
def test_activate_and_deactivate(box, shell):
    if not shutil.which(shell):
        pytest.skip(f"{shell} is not installed")
    box.make("web")
    installed(box)
    load = ("venvyard --shell-init fish | source" if shell == "fish"
            else f'eval "$(command venvyard --shell-init {shell})"')
    proc = box.sh(f"{load}\nvy -a web\necho \"ON=$VIRTUAL_ENV\"\nvy -D\necho \"OFF=$VIRTUAL_ENV\"",
                  shell=shell)
    assert f"ON={box.path('web')}\n" in proc.stdout, proc.stderr
    assert "OFF=\n" in proc.stdout, proc.stderr


def test_subshell_has_environment_active(box):
    box.make("web")
    proc = subprocess.run([sys.executable, "-m", "venvyard", "--shell", "web"],
                          input="echo IN=$VIRTUAL_ENV\nexit\n", capture_output=True,
                          text=True, env=box.env, timeout=60)
    assert f"IN={box.path('web')}" in proc.stdout


def test_installer_install_twice_then_uninstall(box):
    rc = box.home / ".bashrc"
    rc.write_text("# mine\n")
    env_before = dict(box.env)
    bin_dir = installed(box)
    box.env = env_before
    installed(box)
    assert rc.read_text().count(">>> venvyard shell integration >>>") == 1
    assert box.sh("venvyard --version").returncode == 0
    assert box.sh(f"'{REPO}/install.sh' --prefix '{bin_dir.parent}' --uninstall").returncode == 0
    assert not (bin_dir / "venvyard").exists()
    assert "# mine" in rc.read_text() and "venvyard" not in rc.read_text()


def menu(box, *steps):
    """Drive the guided menu on a real terminal: (wait for, type) pairs."""
    pid, fd = pty.fork()
    if pid == 0:
        os.execve(sys.executable, [sys.executable, "-m", "venvyard"], box.env)
    seen, start, deadline = b"", 0, time.time() + 90
    pending = list(steps)
    while time.time() < deadline:
        if not select.select([fd], [], [], 0.5)[0]:
            continue
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        seen += chunk
        if pending and pending[0][0].encode() in seen[start:]:
            start = len(seen)
            os.write(fd, pending.pop(0)[1].encode() + b"\n")
    _, status = os.waitpid(pid, 0)
    text = seen.decode(errors="replace")
    assert not pending and status == 0, text
    assert "Traceback" not in text, text
    return text


def test_menu_opens_and_quits(box):
    menu(box, ("choose", "q"))


def test_menu_create_then_compare(box):
    menu(box,
         ("choose", "2"), ("Name it", "one two"), ("choose", "1"), ("choose", "1"),
         ("short description", ""), ("Tags", ""), ("Create 2", "y"), ("Enter to continue", ""),
         ("choose", "1"), ("choose", "6"), ("number", "1"), ("number", "2"),
         ("Enter to continue", ""), ("choose", "q"))
    assert box.path("one").is_dir() and box.path("two").is_dir()


def test_menu_link_and_rebuild(box):
    venv = box.home / "site" / ".venv"
    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    menu(box,
         ("choose", "7"), ("choose", "3"), ("environment path", str(venv.parent)),
         ("Enter to continue", ""), ("choose", "0"),
         ("choose", "3"), ("choose", "4"), ("number", "1"), ("Rebuild", "y"),
         ("Enter to continue", ""), ("choose", "q"))
    assert box.path("site").is_symlink() and (venv / "pyvenv.cfg").is_file()
