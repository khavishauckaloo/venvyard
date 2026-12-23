"""--link, --unlink, --rebuild, --diff, --use and uv support."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.slow

needs_uv = pytest.mark.skipif(not shutil.which("uv"), reason="uv is not installed")


def project(box, name="site", package="demo==1.0"):
    """A project folder with its own .venv, outside the yard."""
    venv = box.home / "projects" / name / ".venv"
    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    if package:
        subprocess.run([str(venv / "bin/python"), "-m", "pip", "install", "-q", package],
                       check=True, env=box.env)
    return venv


# -- manage in place ----------------------------------------------------------

def test_link_leaves_the_environment_where_it_is(box):
    venv = project(box)
    box.vy("--link", venv.parent)
    assert venv.is_dir() and box.path("site").is_symlink()
    info = json.loads(box.vy("-i", "site", "--json").stdout)[0]
    assert info["linked"] and info["healthy"] and info["path"] == str(venv)
    assert "linked" in box.vy("-l").stdout    # the path is cut at 80 columns
    assert box.vy("-w", "site").stdout.strip() == str(venv)
    assert box.vy("-x", "site", "demo-cli").stdout.strip() == "demo 1.0"
    box.vy("--install", "site", "demo==2.0")
    assert "demo==2.0" in box.vy("-f", "site").stdout
    assert box.activates("site", target=venv)


def test_link_current_folder_and_automatic_names(box):
    first, second = project(box, "a/api", None), project(box, "b/api", None)
    box.vy("--link", first)
    box.vy("--link", second.parent)
    assert {p.name for p in box.root.iterdir()} == {"api", "api-1"}


def test_link_through_a_symlinked_folder_is_healthy(box):
    (box.home / "real").mkdir()
    (box.home / "shortcut").symlink_to(box.home / "real")
    subprocess.run([sys.executable, "-m", "venv", str(box.home / "shortcut/.venv")],
                   check=True)
    box.vy("--link", box.home / "shortcut", "--as", "app")
    box.vy("--doctor")


def test_link_refuses_twice_and_non_environments(box):
    venv = project(box, package=None)
    box.vy("--link", venv)
    assert box.vy("--link", venv, ok=False).returncode == 1
    assert box.vy("--link", box.home, ok=False).returncode == 1
    box.make("web")
    assert box.vy("--link", box.path("web"), ok=False).returncode == 1


@pytest.mark.parametrize("args", [("--delete", "site", "--yes"), ("--unlink", "site")])
def test_removing_a_link_never_removes_project_files(box, args):
    venv = project(box, package=None)
    box.vy("--link", venv)
    box.vy(*args)
    assert not box.path("site").is_symlink()
    assert (venv / "pyvenv.cfg").is_file()


def test_prune_never_touches_links(box):
    venv = project(box, package=None)
    box.vy("--link", venv)
    assert "site" not in box.vy("--prune", "--days", "0", "--yes").stdout
    assert box.path("site").is_symlink() and venv.is_dir()


def test_rename_copy_and_move_of_a_link(box):
    venv = project(box)
    box.vy("--link", venv)
    box.vy("--rename", "site=shop")
    assert venv.is_dir() and box.path("shop").resolve() == venv
    box.vy("--copy", "shop=copy")
    assert not box.path("copy").is_symlink()
    assert box.activates("copy") and box.runs(box.path("copy/bin/demo-cli")) == "demo 1.0"
    assert box.vy("--import", venv, ok=False).returncode == 1     # would break the link


def test_deleted_project_is_reported_and_can_be_forgotten(box):
    venv = project(box, package=None)
    box.vy("--link", venv)
    shutil.rmtree(venv.parent)
    proc = box.vy("--doctor", ok=False)
    assert proc.returncode == 1 and "--unlink site" in proc.stdout
    box.vy("-l")
    box.vy("--unlink", "site")
    assert list(box.root.iterdir()) == []


def test_scan_can_link_everything(box):
    one, two = project(box, "one", None), project(box, "two", None)
    box.vy("--scan", box.home, "--link-found")
    assert one.is_dir() and two.is_dir()
    assert {p.name for p in box.root.iterdir()} == {"one", "two"}
    assert json.loads(box.vy("--scan", box.home, "--json").stdout) == []


# -- rebuild ------------------------------------------------------------------

def test_rebuild_keeps_name_packages_and_labels(box):
    box.vy("-c", "web", "--no-pip-upgrade", "--with", "demo==1.0", "--desc", "shop",
           "--tag-with", "work")
    marker = box.path("web") / "stale-file"
    marker.write_text("x")
    box.vy("--yes", "--rebuild", "web")
    assert not marker.exists()
    assert box.meta("web")["description"] == "shop" and box.meta("web")["tags"] == ["work"]
    assert box.runs(box.path("web/bin/demo-cli")) == "demo 1.0"
    assert [p.name for p in box.root.iterdir()] == ["web"]


def test_rebuild_cures_a_vanished_interpreter(box):
    box.vy("-c", "web", "--no-pip-upgrade", "--with", "demo==1.0")
    for link in box.path("web/bin").glob("python*"):
        link.unlink()
    box.vy("--yes", "--rebuild", "web")
    box.vy("--doctor")
    assert box.runs(box.path("web/bin/demo-cli")) == "demo 1.0"


@pytest.mark.parametrize("extra", [[], ["--system-site"]])
def test_rebuild_after_the_base_python_moved(box, extra):
    box.vy("-c", "web", "--no-pip-upgrade", *extra, "--with", "demo==1.0")
    lib = next(box.path("web/lib").glob("python*"))
    lib.rename(lib.with_name("python3.1"))          # what an upgrade looks like
    assert "--rebuild web" in box.vy("--doctor", ok=False).stdout
    box.vy("--yes", "--rebuild", "web")
    box.vy("--doctor")
    assert box.runs(box.path("web/bin/demo-cli")) == "demo 1.0"


def test_failed_rebuild_changes_nothing(box):
    box.vy("-c", "web", "--no-pip-upgrade", "--with", "demo==1.0")
    empty = box.base / "empty"
    empty.mkdir()
    marker = box.path("web") / "keep-me"
    marker.write_text("x")
    proc = box.vy("--yes", "--rebuild", "web", ok=False, PIP_FIND_LINKS=str(empty))
    assert proc.returncode == 1 and "left as it was" in proc.all
    assert marker.exists() and box.runs(box.path("web/bin/demo-cli")) == "demo 1.0"
    assert [p.name for p in box.root.iterdir()] == ["web"]


def test_rebuild_asks_first_and_respects_the_active_one(box):
    box.make("web")
    assert box.vy("--rebuild", "web", ok=False).returncode == 1
    proc = box.vy("--yes", "--rebuild", "web", ok=False, VIRTUAL_ENV=str(box.path("web")))
    assert "active" in proc.all
    assert "would rebuild" in box.vy("--rebuild", "web", "--dry-run").stdout


def test_rebuild_a_linked_environment_in_place(box):
    venv = project(box)
    box.vy("--link", venv)
    box.vy("--yes", "--rebuild", "site")
    assert box.path("site").resolve() == venv
    assert box.runs(venv / "bin/demo-cli") == "demo 1.0"


# -- diff and use -------------------------------------------------------------

def test_diff(box):
    box.vy("-c", "a", "--no-pip-upgrade", "--with", "demo==1.0", "wheel")
    box.vy("-c", "b", "--no-pip-upgrade", "--with", "demo==2.0", "setuptools==999.0")
    proc = box.vy("--diff", "a", "b", "--json", ok=False)
    data = json.loads(proc.stdout)
    assert proc.returncode == 1 and data["changed"]["demo"] == ["1.0", "2.0"]
    assert "wheel" in data["only_in_a"]
    assert "demo" in box.vy("--diff", "a", "b", ok=False).stdout
    assert box.vy("--diff", "a", "a").returncode == 0
    assert box.vy("--diff", "a", ok=False).returncode == 1


def test_use_lets_activate_work_without_a_name(box):
    box.make("web")
    code = box.base / "code"
    (code / "src").mkdir(parents=True)
    vy = f'{sys.executable} -m venvyard'
    proc = box.sh(f'cd "{code}" && {vy} --use web && cd src && {vy} --use && {vy} -w\n'
                  f'eval "$({vy} --shell-init bash | sed "s/command venvyard/{vy.replace("/", chr(92) + "/")}/")"\n'
                  f'venvyard -a && echo "ON=$VIRTUAL_ENV"')
    assert (code / ".venvyard").read_text() == "web\n"
    assert f"web\n{box.path('web')}\n" in proc.stdout, proc.stderr
    assert f"ON={box.path('web')}" in proc.stdout, proc.stderr


def test_use_without_a_choice_explains(box):
    box.make("web")
    assert box.vy("--use", ok=False).returncode == 1
    assert "--use NAME" in box.vy("-w", ok=False).all
    assert box.vy("--use", "nope", ok=False).returncode == 1


# -- uv -----------------------------------------------------------------------

@needs_uv
def test_uv_environment_full_cycle(box):
    box.vy("-c", "fast", "--uv", "--with", "demo==1.0")
    assert not list(box.path("fast").glob("lib/python*/site-packages/pip"))
    info = json.loads(box.vy("-i", "fast", "--json").stdout)[0]
    assert info["healthy"]
    assert "demo==1.0" in box.vy("-f", "fast").stdout
    old = json.loads(box.vy("--outdated", "fast", "--json").stdout)["fast"]
    assert old[0]["latest_version"] == "2.0"
    box.vy("--install", "fast", "demo==2.0")
    assert box.vy("-x", "fast", "demo-cli").stdout.strip() == "demo 2.0"
    box.vy("--yes", "--rebuild", "fast")
    assert not list(box.path("fast").glob("lib/python*/site-packages/pip"))
    box.vy("--yes", "--uninstall", "fast", "demo")
    assert "demo" not in box.vy("-f", "fast").stdout
    box.vy("-u", "fast")


@needs_uv
@pytest.mark.parametrize("new", ["plain", "my project"])
def test_uv_environment_survives_rename(box, new):
    box.vy("-c", "fast", "--uv", "--with", "demo==1.0")
    box.vy("--rename", f"fast={new}")
    assert box.activates(new)
    assert box.runs(box.path(new) / "bin/demo-cli") == "demo 1.0"
    box.vy("--doctor")
