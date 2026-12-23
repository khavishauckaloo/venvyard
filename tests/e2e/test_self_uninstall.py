import os
import shutil
import subprocess
import sys

import pytest

from .conftest import REPO

BLOCK = ("# >>> venvyard shell integration >>>\nvenvyard() { :; }\n"
         "# <<< venvyard shell integration <<<\n")
MANUAL = 'eval "$(command venvyard --shell-init bash)"   # for --activate\n'
KEEP = "# mine\nalias v='venvyard --list'\n"


def installed(box, method=None):
    """A copy of the package as install.sh, pipx or uv would leave it."""
    if method == "install.sh":
        prefix = box.home / "prefix"
        done = box.sh(f"'{REPO}/install.sh' --prefix '{prefix}' --no-shell")
        assert done.returncode == 0, done.stdout + done.stderr
        box.env.pop("PYTHONPATH")
        return [str(prefix / "bin/venvyard")], prefix
    venv = box.base / "tool"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True)
    site = next((venv / "lib").glob("python*")) / "site-packages"
    shutil.copytree(REPO / "venvyard", site / "venvyard")
    (venv / method).write_text("{}")
    box.env.pop("PYTHONPATH")
    return [str(venv / "bin/python"), "-m", "venvyard"], venv


def run(box, command, *args):
    return subprocess.run([*command, *args], capture_output=True, text=True,
                          env=box.env, cwd=box.base, stdin=subprocess.DEVNULL, timeout=120)


@pytest.mark.parametrize("spelling", ["uninstall", "--self-uninstall"])
def test_removes_an_install_sh_copy_and_keeps_environments(box, spelling):
    command, prefix = installed(box, "install.sh")
    rc = box.home / ".bashrc"
    rc.write_text(KEEP + BLOCK + MANUAL)
    (box.root / "precious").mkdir(parents=True, exist_ok=True)
    done = run(box, command, spelling, "--yes")
    assert done.returncode == 0, done.stdout + done.stderr
    assert not (prefix / "bin/venvyard").exists()
    assert not os.path.lexists(prefix / "bin/vy")
    assert not (prefix / "share/venvyard").exists()
    assert rc.read_text() == KEEP
    assert (box.root / "precious").is_dir()


@pytest.mark.parametrize("flags", [["--dry-run"], []])
def test_dry_run_and_no_terminal_change_nothing(box, flags):
    command, prefix = installed(box, "install.sh")
    (box.home / ".bashrc").write_text(MANUAL)
    done = run(box, command, "uninstall", *flags)
    assert done.returncode == (0 if flags else 1)
    assert (prefix / "bin/venvyard").exists()
    assert (box.home / ".bashrc").read_text() == MANUAL


@pytest.mark.parametrize("marker, expected", [
    ("pipx_metadata.json", "pipx uninstall venvyard"),
    ("uv-receipt.toml", "uv tool uninstall venvyard"),
])
def test_hands_over_to_the_tool_that_installed_it(box, marker, expected):
    command, _ = installed(box, marker)
    fake = box.base / "fake"
    fake.mkdir()
    name = expected.split()[0]
    (fake / name).write_text(f'#!/bin/sh\necho "{name} $*" > "{box.base}/called"\n')
    (fake / name).chmod(0o755)
    box.env["PATH"] = f"{fake}:{box.env['PATH']}"
    done = run(box, command, "uninstall", "--yes")
    assert done.returncode == 0, done.stdout + done.stderr
    assert (box.base / "called").read_text().strip() == expected


def test_a_failed_removal_leaves_the_shell_files_alone(box):
    command, _ = installed(box, "pipx_metadata.json")
    fake = box.base / "fake"
    fake.mkdir()
    (fake / "pipx").write_text("#!/bin/sh\nexit 1\n")
    (fake / "pipx").chmod(0o755)
    box.env["PATH"] = f"{fake}:{box.env['PATH']}"
    (box.home / ".bashrc").write_text(MANUAL)
    assert run(box, command, "uninstall", "--yes").returncode == 1
    assert (box.home / ".bashrc").read_text() == MANUAL


def test_a_source_folder_is_never_removed(box):
    done = box.vy("uninstall", "--yes", ok=False)
    assert done.returncode == 1 and "source folder" in done.all
    assert (REPO / "venvyard/cli.py").is_file()
