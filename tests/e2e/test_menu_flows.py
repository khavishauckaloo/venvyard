"""Every entry of the guided menu, checked by what it changes on disk."""
import subprocess
import sys

import pytest

from .inprocess import run

SEE, CREATE, RESHAPE, USE, PACKAGES, CLEANUP, ADOPT, HEALTH, LABEL, TOOL = map(str, range(1, 11))


@pytest.fixture
def menu(box, monkeypatch, capsys):
    def drive(*answers):
        code, text = run(box, monkeypatch, capsys, ["--menu"], [*answers, "q"])
        assert code == 0, text
        assert "Traceback" not in text
        return text
    return drive


@pytest.fixture
def two(box):
    box.make("alpha", "beta")
    box.vy("--install", "alpha", "demo==1.0")
    return box


def test_see_everything(two, menu):
    text = menu(SEE, "1", "",            # list
                "2", "1", "",            # info
                "3", "1", "",            # packages
                "4", "demo", "y", "",    # search
                "5", "",                 # size
                "6", "1", "2", "",       # diff
                "7", "",                 # stats
                "0")
    for expected in ("alpha", "beta", "demo", "1.0"):
        assert expected in text


def test_create_with_packages_and_labels(box, menu):
    menu(CREATE, "gamma", "1", "2", "demo", "a note", "one two", "y", "")
    assert box.meta("gamma")["description"] == "a note"
    assert set(box.meta("gamma")["tags"]) == {"one", "two"}
    assert "demo" in box.vy("--freeze", "gamma").stdout


def test_create_from_a_requirements_file_refusing_taken_names(box, menu):
    box.make("old")
    wanted = box.base / "needs.txt"
    wanted.write_text("demo==2.0\n")
    text = menu(CREATE, "old", "fresh", "1", "3", str(wanted), "", "", "y", "")
    assert "already taken" in text
    assert "demo==2.0" in box.vy("--freeze", "fresh").stdout


def test_create_can_be_abandoned_at_each_step(box, menu):
    menu(CREATE, "a1", "0",
         CREATE, "a2", "1", "0",
         CREATE, "a3", "1", "1", "", "", "n")
    assert not any(box.path(n).exists() for n in ("a1", "a2", "a3"))


def test_copy_clone_rename(two, menu):
    menu(RESHAPE, "1", "1", "copied", "",
         "2", "1", "cloned", "",
         "3", "2", "gone", "",
         "0")
    assert two.activates("copied") and two.activates("cloned") and two.activates("gone")
    assert not two.path("beta").exists()


def test_rebuild(two, menu):
    menu(RESHAPE, "4", "1", "y", "", "0")
    assert "demo==1.0" in two.vy("--freeze", "alpha").stdout


def test_use_an_environment(two, menu):
    text = menu(USE, "1", "1", "2", "",              # show the activate command
                "2", "1", "python -c print(6*7)", "",
                "3", "1", "",                         # path
                "4", "1", "",                         # choose for this folder
                "0")
    assert "venvyard -a alpha" in text and str(two.path("alpha")) in text
    assert (two.base / ".venvyard").is_file()


def test_manage_packages(two, menu):
    target = two.base / "reqs.txt"
    menu(PACKAGES, "1", "2", "demo==2.0", "",
         "3", "1", str(target), "",
         "4", "2", "",
         "6", "1", "",
         "2", "1", "demo", "y", "",
         "0")
    assert "demo==1.0" in target.read_text()
    assert "demo==2.0" in two.vy("--freeze", "beta").stdout
    assert "demo" not in two.vy("--freeze", "alpha").stdout


def test_delete_asks_first(two, menu):
    menu(CLEANUP, "1", "2", "n", "", "0")
    assert two.path("beta").exists()
    menu(CLEANUP, "1", "a", "y", "", "0")
    assert not two.path("alpha").exists() and not two.path("beta").exists()


def test_prune_and_size(two, menu):
    text = menu(CLEANUP, "2", "30", "", "3", "", "0")
    assert "Nothing has been unused" in text
    assert two.path("alpha").exists()


def test_scan_import_and_link(box, menu):
    for name in ("moveme", "linkme"):
        subprocess.run([sys.executable, "-m", "venv", str(box.home / name / ".venv")], check=True)
    text = menu(ADOPT, "1", str(box.home), "",
                "2", str(box.home / "moveme" / ".venv"), "n", "",
                "3", str(box.home / "linkme"), "",
                "0")
    assert "moveme" in text
    assert box.path("moveme").is_dir() and not (box.home / "moveme" / ".venv").exists()
    assert box.path("linkme").is_symlink()


def test_health_finds_and_repairs(two, menu):
    two.path("alpha").rename(two.path("moved"))
    menu(HEALTH, "1", "", "2", "2", "", "3", "", "0")
    assert two.activates("moved")


def test_describe_and_tag(two, menu):
    menu(LABEL, "1", "1", "for the web", "work", "", "2", "work", "n", "", "0")
    assert two.meta("alpha")["description"] == "for the web"
    assert two.meta("alpha")["tags"] == ["work"]


def test_tool_pages(box, menu):
    text = menu(TOOL, "3", "",           # every command
                "4", "",                 # version
                "5", "",                 # shell integration
                "0")
    assert "--create" in text and "venvyard" in text


def test_change_a_setting(box, menu):
    from venvyard import config
    keys = sorted(config.DEFAULTS)
    print(menu(TOOL, "2", "y", str(keys.index("prune_days") + 1), "12", "", "0"), keys)
    assert "12" in box.vy("--config", "prune_days").stdout


def test_install_help_for_a_missing_python(box, menu):
    text = menu(TOOL, "1", "y", "1", "", "0")
    assert "Python" in text


def test_wrong_and_empty_choices_are_survived(box, menu):
    text = menu("99", "nonsense", CLEANUP, "1", "", "0")
    assert "type a number" in text and "no environments" in text


def test_menu_needs_a_terminal(box, monkeypatch, capsys):
    code, text = run(box, monkeypatch, capsys, ["--menu"], tty=False)
    assert code == 2 and "needs a terminal" in text
