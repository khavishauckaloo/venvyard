"""End-to-end harness: a fake HOME, a fake yard, real venvs, fake local packages.

Nothing touches the real home directory and nothing needs the network.
pip is pointed at a folder of tiny wheels built on the fly.
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def make_wheel(folder: Path, name: str, version: str) -> None:
    info = f"{name}-{version}.dist-info"
    files = {
        f"{name}.py": f"def main():\n    print('{name} {version}')\n",
        f"{info}/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n",
        f"{info}/WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        f"{info}/entry_points.txt": f"[console_scripts]\n{name}-cli = {name}:main\n",
    }
    files[f"{info}/RECORD"] = "".join(f"{path},,\n" for path in [*files, f"{info}/RECORD"])
    with zipfile.ZipFile(folder / f"{name}-{version}-py3-none-any.whl", "w") as zf:
        for path, body in files.items():
            zf.writestr(path, body)


@pytest.fixture(scope="session")
def wheelhouse(tmp_path_factory):
    folder = tmp_path_factory.mktemp("wheels")
    make_wheel(folder, "demo", "1.0")
    make_wheel(folder, "demo", "2.0")
    # stand-ins so that the default "upgrade pip" step works offline
    make_wheel(folder, "setuptools", "999.0")
    make_wheel(folder, "wheel", "999.0")
    return folder


class Box:
    """One throwaway machine."""

    def __init__(self, base: Path, wheels: Path):
        self.base = base
        self.home = base / "home"
        self.root = base / "yard"
        self.home.mkdir()
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("VENVYARD_", "PIP_", "UV_", "XDG_", "COV_"))
               and k not in ("VIRTUAL_ENV", "PYTHONHOME")}
        env.update(HOME=str(self.home), VENVYARD_HOME=str(self.root), NO_COLOR="1",
                   VENVYARD_NO_CLEAR="1", PYTHONPATH=str(REPO), SHELL="/bin/bash",
                   PIP_NO_INDEX="1", PIP_FIND_LINKS=str(wheels),
                   PIP_DISABLE_PIP_VERSION_CHECK="1",
                   UV_NO_INDEX="1", UV_FIND_LINKS=str(wheels), UV_NO_CONFIG="1",
                   UV_CACHE_DIR=str(base / "uv-cache"), UV_PYTHON_DOWNLOADS="never")
        self.env = env

    def vy(self, *args, ok=True, **env):
        proc = subprocess.run([sys.executable, "-m", "venvyard", *map(str, args)],
                              capture_output=True, text=True, timeout=300,
                              env={**self.env, **env}, cwd=self.base,
                              stdin=subprocess.DEVNULL)
        proc.all = proc.stdout + proc.stderr
        assert "Traceback" not in proc.all, proc.all
        if ok:
            assert proc.returncode == 0, f"{args} -> {proc.returncode}\n{proc.all}"
        return proc

    def make(self, *names):
        for name in names:
            self.vy("--create", name, "--no-pip-upgrade")

    def sh(self, script, shell="bash"):
        flags = {"bash": ["--norc", "--noprofile"], "zsh": ["-f"], "fish": ["--no-config"]}
        return subprocess.run([shell, *flags[shell], "-c", script], capture_output=True,
                              text=True, timeout=120, env=self.env, cwd=self.base,
                              stdin=subprocess.DEVNULL)

    def activates(self, name, target=None, shell="bash"):
        """Source the activate script in a real shell and check where it lands."""
        script = self.path(name) / "bin" / ("activate.fish" if shell == "fish" else "activate")
        source = "source" if shell == "fish" else "."
        proc = self.sh(f'{source} {shlex.quote(str(script))}; and echo "$VIRTUAL_ENV"'
                       if shell == "fish" else
                       f'{source} {shlex.quote(str(script))} && echo "$VIRTUAL_ENV"', shell=shell)
        return proc.returncode == 0 and proc.stdout == f"{target or self.path(name)}\n"

    def runs(self, script):
        """Run a console script directly, through its #! line."""
        try:
            return subprocess.run([str(script)], capture_output=True, text=True,
                                  timeout=60).stdout.strip()
        except OSError as exc:
            return str(exc)

    def path(self, name):
        return self.root / name

    def meta(self, name):
        return json.loads((self.path(name) / ".venvyard.json").read_text())


@pytest.fixture
def box(tmp_path, wheelhouse):
    return Box(tmp_path, wheelhouse)
