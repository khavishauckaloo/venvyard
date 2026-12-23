"""Argument handling, error reporting and the commands that only read."""
import json

import pytest

from venvyard import actions, cli as climod

from .inprocess import run


@pytest.fixture
def cli(box, monkeypatch, capsys):
    def drive(*args, answers=(), tty=True):
        code, text = run(box, monkeypatch, capsys, args, answers, tty)
        assert "Traceback" not in text, text
        return code, text
    return drive


@pytest.mark.parametrize("args, message", [
    (["--nonsense"], "unknown option"),
    (["--lits"], "Did you mean"),
    (["-Z"], "unknown option"),
    (["--delete", "--create"], "cannot be combined"),
    (["-l", "-d"], "cannot be combined"),
    (["-ld"], "cannot be combined"),
    (["--with"], "needs at least one value"),
    (["--days"], "needs a value"),
    (["-r"], "needs a value"),
    (["--create", "x", "--python"], "needs a value"),
    (["list"], "needs to be written as a flag"),
    (["whatever"], "unrecognised argument"),
    (["--theme", "plaid", "-l"], "--theme expects"),
])
def test_bad_arguments_are_explained(cli, args, message):
    code, text = cli(*args)
    assert code == 2
    assert message in text


def test_no_arguments_without_a_terminal_prints_help(cli):
    code, text = cli(tty=False)
    assert code == 0 and "--create" in text


def test_value_spellings(box, cli):
    box.make("web")
    assert cli("--list", "--theme=ocean", "--ascii")[0] == 0
    assert cli("-ly")[0] == 0
    assert cli("--which=web")[1].strip().endswith("web")
    assert cli("--which", "--python", "web")[1].strip().endswith("python")
    assert cli("--help", "-d")[0] == 0
    assert cli("--help", "--delete")[0] == 0
    assert cli("--_names")[1].split() == ["web"]


@pytest.mark.parametrize("error, code, message", [
    (KeyboardInterrupt(), 130, "interrupted"),
    (PermissionError("locked"), 1, "permission denied"),
    (ValueError("bad number"), 2, "bad number"),
    (OSError("disk on fire"), 1, "disk on fire"),
    (BrokenPipeError(), 0, ""),
])
def test_failures_never_show_a_traceback(box, monkeypatch, capsys, error, code, message):
    def explode(ctx, names):
        raise error

    monkeypatch.setitem(climod.DISPATCH, "list", explode)
    if isinstance(error, BrokenPipeError):
        # the handler closes stdout; keep pytest's capture open
        monkeypatch.setattr("sys.stdout.close", lambda: None, raising=False)
    got, text = run(box, monkeypatch, capsys, ["--list"])
    assert got == code and message in text


def test_config_values_are_checked(cli):
    assert cli("--config", "color", "maybe")[0] != 0
    assert cli("--config", "prune_days", "lots")[0] != 0
    assert cli("--config", "nope")[0] != 0
    assert cli("--config", "color", "off")[0] == 0
    assert cli("--config", "color")[1].strip() == "False"
    assert cli("--config", "scan_roots", "~/a,~/b")[0] == 0
    assert "~/b" in cli("--config")[1]


def test_reading_commands(box, cli):
    box.make("web")
    box.vy("--install", "web", "demo==1.0")
    assert cli("--export", "web")[0] == 0
    assert "demo" in cli("--export", "web")[1]
    assert cli("--freeze", "web")[1].strip() == "demo==1.0"
    assert json.loads(cli("--pythons", "--json")[1])["interpreters"]
    assert cli("--pythons")[0] == 0
    out = cli("--outdated", "web", "--json")[1]
    assert "web" in json.loads(out[out.index("{"):])
    assert cli("--outdated", "web")[0] == 0


def test_upgrade_pip(box, cli):
    assert "No environments" in cli("--upgrade-pip")[1]
    box.make("web")
    assert "would upgrade" in cli("--upgrade-pip", "web", "--dry-run")[1]


def test_activate_without_the_shell_function_says_what_to_do(box, cli):
    box.make("web")
    code, text = cli("--activate", "web")
    assert code == 3
    assert "--shell-init" in text or "shell-init" in text
    assert cli("--deactivate")[0] == 0


def test_deactivate_without_the_shell_function_while_active(box):
    box.make("web")
    proc = box.vy("--deactivate", ok=False, VIRTUAL_ENV=str(box.path("web")))
    assert proc.returncode == 3 and "web" in proc.all


@pytest.mark.parametrize("shell", ["/bin/bash", "/bin/sh", "/usr/bin/zsh",
                                   "/usr/bin/fish", "/bin/tcsh"])
def test_subshell_starts_with_the_environment(box, cli, monkeypatch, shell):
    box.make("web")
    started = []

    def fake_exec(program, argv, env):
        started.append((program, argv, env))

    monkeypatch.setattr(actions.os, "execve", fake_exec)
    monkeypatch.setitem(box.env, "SHELL", shell)
    monkeypatch.setattr(actions.tempfile, "tempdir", str(box.base))
    assert cli("--shell", "web")[0] == 0
    program, argv, env = started[0]
    assert program == shell and env["VENVYARD_ACTIVE"] == "web"


def test_subshell_refuses_a_broken_environment(box, cli, monkeypatch):
    box.make("web")
    monkeypatch.setattr(actions.os, "execve", lambda *a: pytest.fail("started a shell"))
    for link in box.path("web/bin").glob("python*"):
        link.unlink()
    assert cli("--shell", "web")[0] != 0
