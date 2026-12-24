"""Linux is supported, macOS is let through untested, the rest is refused."""
import subprocess

import pytest

from venvyard import cli

from .conftest import REPO


@pytest.mark.parametrize("platform", ["win32", "cygwin", "freebsd14"])
@pytest.mark.parametrize("args", [["--list"], ["--create", "web"], []])
def test_other_systems_are_refused(box, monkeypatch, capsys, platform, args):
    monkeypatch.setattr(cli.sys, "platform", platform)
    assert cli.main(args) == 2
    assert "does not support" in capsys.readouterr().err
    assert not (box.root / "web").exists()


@pytest.mark.parametrize("args", [["uninstall"], ["--self-uninstall"]])
def test_it_can_still_be_removed_elsewhere(monkeypatch, args):
    called = []
    monkeypatch.setattr(cli.sys, "platform", "win32")
    monkeypatch.setitem(cli.DISPATCH, "self_uninstall",
                        lambda ctx, names: called.append(True) or 0)
    assert cli.main(args) == 0 and called


def install_as(box, system):
    """Run install.sh with a uname that reports *system*."""
    fake = box.base / "fake-bin"
    fake.mkdir()
    (fake / "uname").write_text(f"#!/bin/sh\necho {system}\n")
    (fake / "uname").chmod(0o755)
    prefix = box.home / "prefix"
    done = subprocess.run(
        ["bash", str(REPO / "install.sh"), "--prefix", str(prefix), "--no-shell"],
        capture_output=True, text=True, timeout=300,
        env={**box.env, "PATH": f"{fake}:{box.env['PATH']}"})
    return done, prefix


def test_macos_is_not_refused(box, monkeypatch, capsys):
    monkeypatch.setattr(cli.sys, "platform", "darwin")
    assert cli.main(["--list"]) == 0
    assert "does not support" not in capsys.readouterr().err


def test_installer_warns_on_macos_and_installs(box):
    done, prefix = install_as(box, "Darwin")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "not been tested on macOS" in done.stdout
    assert (prefix / "bin/venvyard").exists()


def test_installer_refuses_another_system(box):
    done, prefix = install_as(box, "FreeBSD")
    assert done.returncode != 0 and "does not support" in done.stderr
    assert not prefix.exists()
