"""Every command, the way a developer would type it."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys

import pytest

pytestmark = pytest.mark.slow


def test_create_list_info_which(box):
    box.vy("-c", "web", "api", "--no-pip-upgrade", "--desc", "site", "--tag-with", "work")
    data = json.loads(box.vy("-l", "--json").stdout)
    assert [e["name"] for e in data["environments"]] == ["api", "web"]
    assert all(e["healthy"] for e in data["environments"])
    assert "web" in box.vy("-l").stdout
    info = json.loads(box.vy("-i", "web", "--json").stdout)[0]
    assert info["description"] == "site" and info["tags"] == ["work"]
    assert box.vy("-w", "web").stdout.strip() == str(box.path("web"))
    assert box.vy("-w", "web", "--python").stdout.strip() == str(box.path("web/bin/python"))


def test_create_with_default_pip_upgrade(box):
    box.vy("-c", "web")
    assert "999.0" in box.vy("-p", "web").stdout


def test_create_with_packages_and_requirements(box):
    req = box.base / "requirements.txt"
    req.write_text("demo==1.0\n")
    box.vy("-c", "a", "--no-pip-upgrade", "--with", "demo==2.0")
    box.vy("-c", "b", "--no-pip-upgrade", "-r", req)
    assert box.vy("-x", "a", "demo-cli").stdout.strip() == "demo 2.0"
    assert box.vy("-x", "b", "demo-cli").stdout.strip() == "demo 1.0"


def test_install_freeze_outdated_uninstall(box):
    box.make("web")
    box.vy("--install", "web", "demo==1.0")
    assert "demo==1.0" in box.vy("-f", "web").stdout
    old = json.loads(box.vy("--outdated", "web", "--json").stdout)["web"]
    assert [r["latest_version"] for r in old if r["name"] == "demo"] == ["2.0"]
    box.vy("--install", "web", "-U", "demo")
    assert "demo==2.0" in box.vy("-f", "web").stdout
    out = box.base / "frozen.txt"
    box.vy("-f", "web", "-o", out)
    assert "demo==2.0" in out.read_text()
    box.vy("--yes", "--uninstall", "web", "demo")
    assert "demo" not in box.vy("-f", "web").stdout


def test_export_and_rebuild(box):
    box.vy("-c", "web", "--no-pip-upgrade", "--with", "demo==1.0", "--desc", "d")
    out = box.base / "web.json"
    box.vy("--export", "web", "-o", out)
    box.vy("-c", "again", "--from-export", out, "--no-pip-upgrade")
    assert box.vy("-x", "again", "demo-cli").stdout.strip() == "demo 1.0"


@pytest.mark.parametrize("flag", ["--rename", "--copy", "--clone"])
def test_reshape_keeps_console_scripts_working(box, flag):
    box.vy("-c", "web", "--no-pip-upgrade", "--with", "demo==1.0")
    box.vy(flag, "web=next")
    run = subprocess.run([str(box.path("next/bin/demo-cli"))], capture_output=True, text=True)
    assert run.stdout.strip() == "demo 1.0", run.stderr
    assert box.path("web").exists() is (flag != "--rename")
    box.vy("--doctor")


def test_describe_tag_search(box):
    box.make("web")
    box.vy("--describe", "web", "customer portal")
    box.vy("--tag", "web", "django", "client")
    box.vy("--untag", "web", "client")
    assert box.meta("web")["tags"] == ["django"]
    assert "web" in box.vy("-s", "portal").stdout
    box.vy("--install", "web", "demo")
    assert "web" in box.vy("-s", "demo", "--in-packages").stdout
    assert box.vy("-s", "nothing-here", ok=False).returncode == 1


def test_stats_size_pythons_version(box):
    box.make("web")
    assert json.loads(box.vy("--stats", "--json").stdout)["count"] == 1
    assert "web" in box.vy("--size").stdout
    assert json.loads(box.vy("--pythons", "--json").stdout)["interpreters"]
    assert json.loads(box.vy("--version", "--json").stdout)["root"] == str(box.root)


def test_delete_asks_and_dry_run_is_safe(box):
    box.make("web")
    assert box.vy("-d", "web", ok=False).returncode == 1   # no terminal, no --yes
    box.vy("-d", "web", "--dry-run", "--yes")
    assert box.path("web").exists()
    box.vy("-d", "web", "--yes")
    assert not box.path("web").exists()


def test_delete_refuses_active_and_ordinary_folders(box):
    box.make("web")
    proc = box.vy("-d", "web", "--yes", ok=False, VIRTUAL_ENV=str(box.path("web")))
    assert proc.returncode == 1 and box.path("web").exists()
    (box.root / "notes").mkdir()
    assert box.vy("-d", "notes", "--yes", ok=False).returncode == 1
    assert (box.root / "notes").exists()


@pytest.mark.parametrize("name", ["", "..", "a/b", "-x", ".hidden"])
def test_bad_names_are_refused(box, name):
    assert box.vy("-c", name, "--no-pip-upgrade", ok=False).returncode != 0


def _project_venv(box, project="site"):
    where = box.home / project / ".venv"
    subprocess.run([sys.executable, "-m", "venv", str(where)], check=True)
    return where


def test_scan_and_import(box):
    original = _project_venv(box)
    assert str(original) in box.vy("--scan", box.home, "--json").stdout
    box.vy("--import", original, "--keep")
    assert original.exists()
    box.vy("--import", original, "--as", "moved")
    assert not original.exists()
    box.vy("--doctor", "site", "moved")


def test_doctor_and_repair_after_manual_move(box):
    box.make("web")
    shutil.move(str(box.path("web")), str(box.path("dragged")))
    assert box.vy("--doctor", ok=False).returncode == 1
    box.vy("--repair", "dragged")
    box.vy("--doctor")


def test_repair_restores_missing_interpreter(box):
    box.make("web")
    for link in box.path("web/bin").glob("python*"):
        link.unlink()
    assert box.vy("--doctor", ok=False).returncode == 1
    box.vy("--repair", "--all")
    box.vy("-x", "web", "python", "-V")


def test_config_roundtrip(box):
    box.vy("--config", "theme", "ocean")
    assert box.vy("--config", "theme").stdout.strip() == "ocean"
    box.vy("--config", "--reset")
    assert box.vy("--config", "theme").stdout.strip() == "default"


def test_run_passes_exit_code_and_flags_through(box):
    box.make("web")
    proc = box.vy("-x", "web", "python", "-c",
                  "import sys; print(sys.argv[1:]); sys.exit(7)", "--yes", ok=False)
    assert proc.returncode == 7 and "--yes" in proc.stdout


def test_help_for_every_command(box):
    sys.path.insert(0, box.env["PYTHONPATH"])
    from venvyard.registry import COMMANDS
    box.vy("--help")
    for command in COMMANDS:
        assert command.long in box.vy("--help", command.long).stdout
