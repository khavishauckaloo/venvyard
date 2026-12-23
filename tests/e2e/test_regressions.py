"""Bugs present in 1.0.0. Each test states what a user should get."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time

import pytest

from venvyard.core import access_times_recorded

pytestmark = pytest.mark.slow

SHELLS = [s for s in ("bash", "zsh", "fish") if shutil.which(s)]


@pytest.mark.parametrize("new", ["web-1", "web(1)", "my project", "api & db; (old)"])
@pytest.mark.parametrize("flag", ["--rename", "--copy"])
def test_reshaped_environment_activates_and_runs(box, flag, new):
    box.vy("-c", "web", "--no-pip-upgrade", "--with", "demo==1.0")
    box.vy(flag, f"web={new}")
    for shell in SHELLS:
        assert box.activates(new, shell=shell), shell
    assert box.runs(box.path(new) / "bin" / "demo-cli") == "demo 1.0"
    pip = subprocess.run([str(box.path(new) / "bin" / "pip"), "--version"], capture_output=True)
    assert pip.returncode == 0
    box.vy("--doctor")


def test_path_with_space_survives_a_second_rename(box):
    box.vy("-c", "web", "--no-pip-upgrade", "--with", "demo==1.0")
    box.vy("--rename", "web=my project")
    box.vy("--rename", "my project=plain")
    assert box.activates("plain")
    assert box.runs(box.path("plain/bin/demo-cli")) == "demo 1.0"


def test_prompt_follows_the_new_name(box):
    box.make("web")
    box.vy("--rename", "web=shop")
    proc = box.sh(f'PS1="$ "; . "{box.path("shop/bin/activate")}"; printf %s "$PS1"')
    assert "shop" in proc.stdout and "web" not in proc.stdout


def test_default_automatic_name_needs_no_quoting(box):
    box.make("web")
    box.vy("--copy", "web")
    assert box.activates("web-1")


@pytest.mark.parametrize("flag", ["--create", "--rename", "--copy", "--clone"])
def test_names_a_shell_would_execute_are_refused(box, flag):
    box.make("web")
    bad = "x$(touch${IFS}PWNED)"
    args = [flag, bad, "--no-pip-upgrade"] if flag == "--create" else [flag, f"web={bad}"]
    assert box.vy(*args, ok=False).returncode != 0
    assert box.path("web").exists() and not box.path(bad).exists()


def test_rename_leaves_lookalike_paths_alone(box):
    box.make("api")
    site = next(box.path("api").glob("lib/python*/site-packages"))
    neighbours = [str(box.root / "api-shared" / "src"), str(box.root / "api(1)"),
                  str(box.root / "api backup")]
    own = str(box.path("api") / "src")
    (site / "paths.pth").write_text("\n".join([*neighbours, own]) + "\n")
    box.vy("--rename", "api=svc")
    moved = next(box.path("svc").glob("lib/python*/site-packages"))
    assert (moved / "paths.pth").read_text().split("\n")[:4] == [
        *neighbours, str(box.path("svc") / "src")]


def test_repair_fixes_what_1_0_0_broke(box):
    """A rename done by 1.0.0 left the new path unquoted everywhere."""
    box.vy("-c", "web", "--no-pip-upgrade", "--with", "demo==1.0")
    broken = box.path("web(1) old")
    os.rename(box.path("web"), broken)
    for script in (broken / "bin").iterdir():
        if script.is_file() and not script.is_symlink():
            raw = script.read_bytes()
            script.write_bytes(raw.replace(str(box.path("web")).encode(), str(broken).encode()))
    assert box.vy("--doctor", ok=False).returncode == 1
    box.vy("--repair", "web(1) old")
    box.vy("--doctor")
    assert box.activates("web(1) old")
    assert box.runs(broken / "bin" / "demo-cli") == "demo 1.0"


def make_old(box, name, days=200):
    """Make an environment look untouched for *days*, on disk and in metadata."""
    then = time.time() - days * 86400
    meta = box.meta(name)
    meta["last_used"] = then
    (box.path(name) / ".venvyard.json").write_text(json.dumps(meta))
    os.utime(box.path(name) / "pyvenv.cfg", (then, then))


def test_prune_lists_what_is_really_unused(box):
    box.make("forgotten")
    make_old(box, "forgotten")
    assert "forgotten" in box.vy("--prune", "--dry-run").stdout


def test_looking_is_not_using(box):
    box.make("web")
    make_old(box, "web")
    box.vy("-l")
    box.vy("-i", "web")
    box.vy("-p", "web", "--pip")
    box.vy("-f", "web")
    box.vy("--doctor")
    box.vy("--stats")
    assert "web" in box.vy("--prune", "--dry-run").stdout


def test_prune_spares_an_environment_used_directly(box):
    box.make("daily")
    if not access_times_recorded(box.root):
        pytest.skip("this filesystem is mounted noatime")
    make_old(box, "daily")
    subprocess.run([str(box.path("daily/bin/python")), "-c", "pass"], check=True)
    assert "daily" not in box.vy("--prune", "--dry-run").stdout
