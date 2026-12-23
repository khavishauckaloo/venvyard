"""Name validation and automatic naming.

A dot-named environment used to be creatable but invisible to every listing,
and the autoname styles are user-configurable, so both are pinned here.
"""
from __future__ import annotations

import pytest

from venvyard.core import VenvyardError, safe_name, validate_name, validate_new_name


@pytest.mark.parametrize("name", ["web", "api-2", "data=v2", "a:b", "with space", ".dotty", "x" * 120])
def test_accepts_legal_names(name):
    assert validate_name(name) == name.strip()


@pytest.mark.parametrize("name", ["a/b", "a\\b", "-leading", "x" * 121, "a\0b"])
def test_rejects_illegal_names(name):
    with pytest.raises(VenvyardError):
        validate_name(name)


def test_strips_surrounding_whitespace():
    assert validate_name("  web  ") == "web"


def test_autoname_paren_style(yard):
    yard.cfg["autoname_style"] = "paren"
    (yard.root / "web").mkdir()
    assert yard.auto_name("web") == "web(1)"


def test_autoname_dash_style(yard):
    yard.cfg["autoname_style"] = "dash"
    (yard.root / "web").mkdir()
    assert yard.auto_name("web") == "web-1"


def test_autoname_is_shell_safe_by_default(yard):
    (yard.root / "web").mkdir()
    assert yard.auto_name("web") == "web-1"


def test_autoname_returns_base_when_free(yard):
    assert yard.auto_name("fresh") == "fresh"


def test_autoname_skips_taken_suffixes(yard):
    yard.cfg["autoname_style"] = "paren"
    for n in ("web", "web(1)", "web(2)"):
        (yard.root / n).mkdir()
    assert yard.auto_name("web") == "web(3)"


@pytest.mark.parametrize("name", ["x$(id)", "a`id`", 'say "hi"', "it's", "a\\b", "two\nlines"])
def test_new_names_may_not_contain_shell_syntax(name):
    with pytest.raises(VenvyardError):
        validate_new_name(name)


@pytest.mark.parametrize("name", ["web", "my project", "web(1)", "data=v2"])
def test_ordinary_new_names_are_fine(name):
    assert validate_new_name(name) == name


def test_folder_names_from_disk_are_made_safe():
    assert validate_new_name(safe_name("Bob's $pecial `app`"))
    assert safe_name(".hidden") == "hidden"
