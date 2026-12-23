"""Everything that can delete, move or rewrite files, including how it fails.

Each test checks what is left on disk, not only the exit code.
"""
import json
import os
import shutil
import subprocess
import sys
import time

import pytest

from venvyard import core

from .inprocess import run


@pytest.fixture
def cli(box, monkeypatch, capsys):
    """cli("--delete", "web", answers=["y"]) -> (exit code, output)."""
    def drive(*args, answers=(), tty=True):
        code, text = run(box, monkeypatch, capsys, args, answers, tty)
        assert "Traceback" not in text, text
        return code, text
    return drive


def make_old(box, name, days=200):
    then = time.time() - days * 86400
    meta = box.meta(name)
    meta["last_used"] = then
    (box.path(name) / ".venvyard.json").write_text(json.dumps(meta))
    os.utime(box.path(name) / "pyvenv.cfg", (then, then))


def snapshot(folder):
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*"))


def outside_venv(box, project="site"):
    where = box.home / project / ".venv"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(where)], check=True)
    return where


def boom(*_args, **_kwargs):
    raise OSError("disk says no")


# -- delete ---------------------------------------------------------------

@pytest.mark.parametrize("answer, kept", [("y", False), ("yes", False),
                                          ("n", True), ("", True)])
def test_delete_prompt(box, cli, answer, kept):
    box.make("web")
    code, _ = cli("--delete", "web", answers=[answer])
    assert box.path("web").exists() is kept
    assert code == (1 if kept else 0)


def test_delete_at_end_of_input_keeps_everything(box, cli):
    box.make("web")
    code, _ = cli("--delete", "web")
    assert code != 0 and box.path("web").exists()


def test_delete_without_names_or_with_only_unknown_ones(box, cli):
    box.make("web")
    assert cli("--delete")[0] != 0
    assert cli("--delete", "nope", "--yes")[0] == 1
    assert box.path("web").exists()


def test_delete_handles_the_known_names_next_to_unknown_ones(box, cli):
    box.make("web", "api")
    _, text = cli("--delete", "web", "nope", "--yes")
    assert "nope" in text
    assert not box.path("web").exists() and box.path("api").exists()


def test_force_deletes_the_active_environment(box, cli, monkeypatch):
    box.make("web")
    monkeypatch.setitem(box.env, "VIRTUAL_ENV", str(box.path("web")))
    # run() clears VIRTUAL_ENV, so this goes through a real process
    box.vy("--delete", "web", "--yes", "--force")
    assert not box.path("web").exists()


def test_a_delete_that_fails_is_reported(box, cli, monkeypatch):
    box.make("web", "api")
    monkeypatch.setattr(core.shutil, "rmtree", boom)
    code, text = cli("--delete", "web", "api", "--yes")
    assert code == 1
    assert "could not delete web" in text and "could not delete api" in text
    assert "reclaimed" not in text


def test_delete_never_follows_a_stray_symlink_out_of_the_yard(box, cli):
    victim = outside_venv(box)
    box.root.mkdir(parents=True, exist_ok=True)
    (box.root / "stray").symlink_to(victim)
    cli("--delete", "stray", "--yes")
    assert (victim / "pyvenv.cfg").exists()


def test_unlink_refuses_a_real_environment(box, cli):
    box.make("web")
    assert cli("--unlink", "web")[0] != 0
    assert cli("--unlink")[0] != 0
    assert box.path("web").exists()


# -- prune ----------------------------------------------------------------

@pytest.mark.parametrize("answer, kept", [("y", False), ("n", True)])
def test_prune_prompt(box, cli, answer, kept):
    box.make("stale", "fresh")
    make_old(box, "stale")
    cli("--prune", answers=[answer])
    assert box.path("stale").exists() is kept
    assert box.path("fresh").exists()


def test_prune_days_option(box, cli):
    box.make("stale")
    make_old(box, "stale", days=30)
    assert "Nothing has been unused" in cli("--prune", "--days", "60", "--yes")[1]
    assert box.path("stale").exists()
    cli("--prune", "--days", "10", "--yes")
    assert not box.path("stale").exists()


@pytest.mark.parametrize("days", ["-1", "soon", "1.5"])
def test_prune_rejects_nonsense_days(box, cli, days):
    box.make("web")
    make_old(box, "web")
    assert cli("--prune", "--days=" + days, "--yes")[0] != 0
    assert box.path("web").exists()


def test_prune_skips_the_active_environment(box):
    box.make("stale", "busy")
    make_old(box, "stale")
    make_old(box, "busy")
    active = str(box.path("busy"))
    proc = box.vy("--prune", "--yes", VIRTUAL_ENV=active)
    assert "skipping busy" in proc.all
    assert box.path("busy").exists() and not box.path("stale").exists()
    assert "Nothing left to prune" in box.vy("--prune", "--yes", VIRTUAL_ENV=active).all
    box.vy("--prune", "--yes", "--force", VIRTUAL_ENV=active)
    assert not box.path("busy").exists()


def test_a_prune_that_fails_is_reported(box, cli, monkeypatch):
    box.make("stale")
    make_old(box, "stale")
    monkeypatch.setattr(core.shutil, "rmtree", boom)
    assert "could not delete stale" in cli("--prune", "--yes")[1]
    assert box.path("stale").exists()


# -- rename and copy ------------------------------------------------------

@pytest.mark.parametrize("pair", ["web=api", "web=web", "nope=new", "web=../out"])
def test_a_refused_rename_changes_nothing(box, cli, pair):
    box.make("web", "api")
    before = snapshot(box.root)
    assert cli("--rename", pair)[0] != 0
    assert snapshot(box.root) == before
    assert not (box.root.parent / "out").exists()


def test_a_copy_that_fails_leaves_no_half_copy(box, cli, monkeypatch):
    box.make("web")

    def half_a_copy(source, target, **_kwargs):
        os.makedirs(target)
        raise OSError("disk full")

    monkeypatch.setattr(core.shutil, "copytree", half_a_copy)
    assert cli("--copy", "web=web2")[0] != 0
    assert not box.path("web2").exists()
    assert box.path("web").exists()


# -- rebuild --------------------------------------------------------------

def test_rebuild_declined_or_dry_run_changes_nothing(box, cli):
    box.make("web")
    (box.path("web") / "marker").write_text("original")
    assert cli("--rebuild", "web", answers=["n"])[0] == 1
    assert cli("--rebuild", "web", "--dry-run")[0] == 0
    assert (box.path("web") / "marker").read_text() == "original"


def test_rebuild_that_cannot_start_keeps_the_original(box, cli):
    box.make("web")
    (box.path("web") / "marker").write_text("original")
    code, _ = cli("--rebuild", "web", "--python", "9.9", "--yes")
    assert code != 0
    assert (box.path("web") / "marker").read_text() == "original"


# -- repair ---------------------------------------------------------------

def test_repair_dry_run_and_nothing_to_do(box, cli):
    box.make("web")
    assert "Nothing needed repairing" in cli("--repair", "--all")[1]
    assert "needed no repair" in cli("--repair", "web")[1]
    assert cli("--repair")[0] != 0
    shutil.move(str(box.path("web")), str(box.path("dragged")))
    activate = box.path("dragged/bin/activate")
    before = activate.read_text()
    assert "would repair dragged" in cli("--repair", "dragged", "--dry-run")[1]
    assert activate.read_text() == before


def test_repair_says_when_only_a_rebuild_will_do(box, cli):
    box.make("web")
    shutil.rmtree(box.path("web") / "lib")
    code, text = cli("--repair", "web")
    assert code == 1 and "--rebuild web" in text
    assert box.path("web").exists()


# -- import, link and scan ------------------------------------------------

def test_a_refused_import_moves_nothing(box, cli):
    project = box.home / "plain"
    project.mkdir()
    (project / "code.py").write_text("x = 1\n")
    assert cli("--import", project)[0] == 1
    assert cli("--import", box.home / "missing")[0] == 1
    assert cli("--import")[0] != 0
    assert cli("--import", project, project, "--as", "one")[0] != 0
    assert (project / "code.py").exists()

    box.make("web")
    assert cli("--import", box.path("web"))[0] == 1
    assert box.path("web").exists()


def test_import_never_overwrites_an_environment(box, cli):
    box.make("web")
    (box.path("web") / "marker").write_text("mine")
    incoming = outside_venv(box)
    assert cli("--import", incoming, "--as", "web")[0] == 0
    assert (box.path("web") / "marker").read_text() == "mine"
    assert not (box.path("web") / ".venv").exists()
    assert not incoming.exists()
    assert len([p for p in box.root.iterdir() if p.is_dir()]) == 2


def test_import_refuses_to_move_a_linked_environment(box, cli):
    original = outside_venv(box)
    cli("--link", original)
    assert cli("--import", original)[0] == 1
    assert original.exists()


def test_import_and_link_dry_runs(box, cli):
    original = outside_venv(box)
    assert "would move" in cli("--import", original, "--dry-run")[1]
    assert "would copy" in cli("--import", original, "--keep", "--dry-run")[1]
    assert "would link" in cli("--link", original, "--dry-run")[1]
    assert "would link" in cli("--scan", box.home, "--link-found", "--dry-run")[1]
    assert original.exists()
    assert not box.root.exists() or not list(box.root.iterdir())


@pytest.mark.parametrize("answer, moved", [("y", True), ("n", False)])
def test_scan_import_found_asks_first(box, cli, answer, moved):
    first, second = outside_venv(box, "one"), outside_venv(box, "two")
    cli("--scan", box.home, "--import-found", answers=[answer])
    assert first.exists() is not moved and second.exists() is not moved


# -- removing packages ----------------------------------------------------

def test_removing_packages(box, cli):
    box.make("web")
    box.vy("--install", "web", "demo==1.0")

    def installed():
        return "demo==1.0" in box.vy("--freeze", "web").stdout

    assert cli("--uninstall")[0] != 0
    assert cli("--uninstall", "web")[0] != 0
    # --dry-run is venvyard's here wherever it is written
    assert cli("--uninstall", "web", "demo", "--dry-run")[0] == 0
    assert cli("--uninstall", "web", "demo", "--yes", "--dry-run")[0] == 0
    assert cli("--uninstall", "web", "demo", answers=["n"])[0] == 1
    assert installed()
    assert cli("--uninstall", "web", "demo", answers=["y"])[0] == 0
    assert not installed()


@pytest.mark.parametrize("uv", [False, True])
def test_install_dry_run_never_claims_to_have_installed(box, cli, uv):
    if uv and not shutil.which("uv"):
        pytest.skip("uv is not installed")
    box.vy("--create", "web", "--no-pip-upgrade", *(["--uv"] if uv else []))
    for args in (["--install", "web", "demo==1.0", "--dry-run"],
                 ["--dry-run", "--install", "web", "demo==1.0"]):
        code, text = cli(*args)
        assert code == 0, text
        assert "installed into" not in text
    assert "demo" not in box.vy("--freeze", "web").stdout
    assert cli("--install", "web", "no-such-package", "--dry-run")[0] != 0
