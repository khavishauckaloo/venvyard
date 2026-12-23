"""The venv engine: discovery, creation, mutation and inspection.

Every virtual environment lives as a direct child of the yard root
(``~/PY_VENV`` by default), so the "registry" is simply the directory
listing - there is no index that can drift out of sync with reality.
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

META_NAME = ".venvyard.json"
BAD_NAME_CHARS = set('/\\\0')
# A new name ends up inside shell scripts, so it may not hold anything a shell
# would act on.  Existing environments with such names can still be used,
# repaired and deleted; only creating them is refused.
UNSAFE_NAME_CHARS = set('$`"\'\\')
PIN_FILE = ".venvyard"
RESERVED_NAMES = {"", ".", "..", META_NAME}


class VenvyardError(Exception):
    """Any user-facing failure."""


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def human_size(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(num) < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(num)} B"
            return f"{num:.1f} {unit}"
        num /= 1024.0
    return f"{num:.1f} TB"


def human_age(ts: float | None) -> str:
    if not ts:
        return "unknown"
    delta = time.time() - ts
    if delta < 0:
        return "just now"
    mins = delta / 60
    if mins < 1:
        return "just now"
    if mins < 60:
        return f"{int(mins)}m ago"
    hours = mins / 60
    if hours < 24:
        return f"{int(hours)}h ago"
    days = hours / 24
    if days < 30:
        return f"{int(days)}d ago"
    if days < 365:
        return f"{int(days / 30)}mo ago"
    return f"{days / 365:.1f}y ago"


def iso(ts: float | None) -> str:
    if not ts:
        return "unknown"
    return datetime.fromtimestamp(ts, timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def validate_name(name: str) -> str:
    name = name.strip()
    if name in RESERVED_NAMES:
        raise VenvyardError(f"'{name}' is not a usable environment name")
    if any(ch in BAD_NAME_CHARS for ch in name):
        raise VenvyardError(f"name {name!r} may not contain '/', '\\' or null bytes")
    if name.startswith("-"):
        raise VenvyardError(f"name {name!r} may not start with '-'")
    if len(name) > 120:
        raise VenvyardError("name is too long (max 120 characters)")
    return name


def validate_new_name(name: str) -> str:
    """validate_name(), plus the rules for a name venvyard is about to write."""
    name = validate_name(name)
    bad = sorted({c for c in name if c in UNSAFE_NAME_CHARS or not c.isprintable()})
    if bad:
        shown = " ".join(repr(c)[1:-1] for c in bad)
        raise VenvyardError(
            f"name {name!r} may not contain {shown}: a shell would act on it "
            f"when the environment is activated")
    if name.startswith("."):
        raise VenvyardError(
            f"name {name!r} may not start with '.'; venvyard would not "
            f"be able to list it")
    return name


def safe_name(name: str) -> str:
    """Make a folder name found on disk usable as an environment name."""
    cleaned = "".join("-" if c in UNSAFE_NAME_CHARS or c in BAD_NAME_CHARS
                      or not c.isprintable() else c for c in name)
    return cleaned.strip().lstrip(".-") or "env"


# ---------------------------------------------------------------------------
# reading without looking "used"
# ---------------------------------------------------------------------------
# Python reads pyvenv.cfg every time it starts, so that file's access time is
# the one trace left by an environment used directly (an IDE, cron,
# bin/python).  venvyard's own looking must not disturb it.

def read_quietly(path: Path) -> str:
    """Read a text file without updating its access time, where allowed."""
    flag = getattr(os, "O_NOATIME", 0)
    try:
        fd = os.open(str(path), os.O_RDONLY | flag)
    except PermissionError:
        fd = os.open(str(path), os.O_RDONLY)
    with os.fdopen(fd, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


def access_times_recorded(path: Path) -> bool:
    """False on a filesystem mounted noatime, where direct use is invisible."""
    try:
        return not os.statvfs(str(path)).f_flag & getattr(os, "ST_NOATIME", 1024)
    except (OSError, AttributeError):
        return True


def same_place(a, b) -> bool:
    """True when two paths are one directory, however each was spelled."""
    return os.path.realpath(str(a)) == os.path.realpath(str(b))


def find_uv() -> str | None:
    return shutil.which("uv")


def dir_size(path: Path) -> int:
    total = 0
    for root, dirs, files in os.walk(path, onerror=lambda e: None):
        for fn in files:
            fp = os.path.join(root, fn)
            try:
                st = os.lstat(fp)
            except OSError:
                continue
            blocks = getattr(st, "st_blocks", None)
            total += blocks * 512 if blocks is not None else st.st_size
    return total


def looks_like_venv(path: Path) -> bool:
    return (path / "pyvenv.cfg").is_file() or (
        (path / "bin" / "activate").is_file() and (path / "bin" / "python").exists()
    )


def read_pyvenv_cfg(path: Path) -> dict:
    cfg_file = path / "pyvenv.cfg"
    data: dict[str, str] = {}
    if not cfg_file.is_file():
        return data
    try:
        for line in read_quietly(cfg_file).splitlines():
            if "=" in line:
                k, _, v = line.partition("=")
                data[k.strip().lower()] = v.strip()
    except OSError:
        pass
    return data


def _is_text_file(path: Path, probe: int = 4096) -> bool:
    try:
        with open(path, "rb") as fh:
            chunk = fh.read(probe)
    except OSError:
        return False
    if b"\0" in chunk:
        return False
    try:
        chunk.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


# ---------------------------------------------------------------------------
# a single environment
# ---------------------------------------------------------------------------

@dataclass
class Venv:
    name: str
    path: Path
    #: the symlink in the yard, for an environment that lives somewhere else
    link: Path | None = None
    _meta: dict | None = field(default=None, repr=False)
    _size: int | None = field(default=None, repr=False)
    _pkgs: list | None = field(default=None, repr=False)

    # -- basic locations ---------------------------------------------------
    @property
    def bin(self) -> Path:
        return self.path / "bin"

    @property
    def python(self) -> Path:
        for cand in ("python", "python3"):
            p = self.bin / cand
            if p.exists():
                return p
        return self.bin / "python"

    @property
    def activate_script(self) -> Path:
        return self.bin / "activate"

    @property
    def meta_file(self) -> Path:
        return self.path / META_NAME

    # -- metadata ----------------------------------------------------------
    @property
    def meta(self) -> dict:
        if self._meta is None:
            data = {}
            if self.meta_file.is_file():
                try:
                    loaded = json.loads(self.meta_file.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        data = loaded
                except Exception:
                    data = {}
            self._meta = data
        return self._meta

    def write_meta(self, quiet: bool = False, **updates) -> None:
        """Persist metadata.

        Failures used to be swallowed, so --tag, --describe and --untag
        printed a tick on a read-only yard while nothing was written.  Callers
        that record a timestamp as a side effect pass quiet=True, since losing
        one of those should not break the command the user actually asked for.
        """
        data = dict(self.meta)
        data.update(updates)
        data.setdefault("schema", 1)
        self._meta = data
        try:
            self.meta_file.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n",
                                      encoding="utf-8")
        except OSError as exc:
            if quiet:
                return
            raise VenvyardError(
                f"could not write {self.meta_file}: {exc}") from exc

    def touch_used(self) -> None:
        self.write_meta(quiet=True, last_used=time.time())

    @property
    def created_at(self) -> float | None:
        value = self.meta.get("created_at")
        if isinstance(value, (int, float)):
            return float(value)
        cfg = self.path / "pyvenv.cfg"
        try:
            return (cfg if cfg.exists() else self.path).stat().st_mtime
        except OSError:
            return None

    @property
    def last_used(self) -> float | None:
        """The newest evidence of use, whether or not venvyard was involved."""
        seen = [float(v) for v in (self.meta.get(k) for k in
                                   ("last_used", "copied_at", "imported_at"))
                if isinstance(v, (int, float))]
        try:
            seen.append((self.path / "pyvenv.cfg").stat().st_atime)
        except OSError:
            pass
        return max(seen) if seen else None

    @property
    def linked(self) -> bool:
        return self.link is not None

    @property
    def uses_uv(self) -> bool:
        """True when packages have to be managed with uv: there is no pip."""
        sp = self.site_packages
        return bool(sp is not None and not (sp / "pip").is_dir()
                    and not self.system_site_packages and find_uv())

    @property
    def description(self) -> str:
        return str(self.meta.get("description", "") or "")

    @property
    def tags(self) -> list:
        tags = self.meta.get("tags")
        return sorted(tags) if isinstance(tags, list) else []

    @property
    def origin(self) -> str:
        return str(self.meta.get("origin", "") or "")

    # -- interpreter -------------------------------------------------------
    @property
    def cfg(self) -> dict:
        if not hasattr(self, "_cfg_cache"):
            self._cfg_cache = read_pyvenv_cfg(self.path)
        return self._cfg_cache

    @property
    def python_version(self) -> str:
        version = self.cfg.get("version") or self.cfg.get("version_info", "")
        if version:
            return version.split()[0]
        try:
            out = subprocess.run([str(self.python), "-V"], capture_output=True,
                                 text=True, timeout=10)
            return (out.stdout + out.stderr).strip().replace("Python ", "") or "unknown"
        except Exception:
            return "unknown"

    @property
    def base_prefix(self) -> str:
        return self.cfg.get("home", "") or "unknown"

    @property
    def system_site_packages(self) -> bool:
        return str(self.cfg.get("include-system-site-packages", "false")).lower() == "true"

    @property
    def lib_version(self) -> str | None:
        """The X.Y that site-packages was built for, e.g. '3.11'."""
        sp = self.site_packages
        if sp is None:
            return None
        m = re.search(r"python(\d+\.\d+)", sp.parent.name)
        return m.group(1) if m else None

    @property
    def interpreter_version(self) -> str | None:
        """The X.Y bin/python actually resolves to right now.

        Read from the resolved symlink name rather than by running the
        interpreter, so listing hundreds of environments stays fast.
        """
        py = self.python
        try:
            real = Path(os.path.realpath(py))
        except OSError:
            return None
        if not real.exists():
            return None
        m = re.match(r"python(\d+\.\d+)$", real.name)
        return m.group(1) if m else None

    @property
    def site_packages(self) -> Path | None:
        lib = self.path / "lib"
        if not lib.is_dir():
            return None
        for child in sorted(lib.glob("python*")):
            sp = child / "site-packages"
            if sp.is_dir():
                return sp
        return None

    # -- health ------------------------------------------------------------
    def health(self) -> tuple[bool, list]:
        """(healthy, [problem, ...])"""
        if self.linked and not self.path.is_dir():
            return False, [f"the linked folder {self.path} no longer exists"]
        problems = []
        if unquoted_activate(self):
            problems.append("bin/activate does not quote the environment's path")
        if broken_shebangs(self):
            problems.append("scripts in bin/ cannot start because the path has a space")
        if not (self.path / "pyvenv.cfg").is_file():
            problems.append("pyvenv.cfg is missing")
        if not self.activate_script.is_file():
            problems.append("bin/activate is missing")
        py = self.python
        if not py.exists():
            problems.append("the interpreter bin/python is missing or a broken symlink")
        else:
            base = self.cfg.get("home", "")
            if base and not Path(base).is_dir():
                problems.append(f"the base interpreter directory {base} no longer exists")
        recorded = self.recorded_prefix()
        if recorded and not same_place(recorded, self.path):
            problems.append(f"paths inside the venv still point at {recorded}")
        if self.site_packages is None:
            problems.append("site-packages could not be located")
        else:
            lib_v, real_v = self.lib_version, self.interpreter_version
            if lib_v and real_v and lib_v != real_v:
                problems.append(
                    f"the base Python moved from {lib_v} to {real_v}; the packages in "
                    f"lib/python{lib_v} are invisible to it")
        return (not problems), problems

    @property
    def broken(self) -> bool:
        return not self.health()[0]

    @property
    def repairable(self) -> bool:
        """False when only a rebuild can help, so we can say so up front."""
        for problem in self.health()[1]:
            if ("base Python moved" in problem or "site-packages could not" in problem
                    or "linked folder" in problem):
                return False
        return True

    def recorded_prefix(self) -> str | None:
        """The absolute path baked into the activate scripts, whatever it is now."""
        for script in (self.activate_script, self.bin / "activate.fish"):
            try:
                text = script.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for pattern in _ACTIVATE_PATHS:
                for m in pattern.finditer(text):
                    found = _unquote(m.group(2))
                    if found:
                        return found
        return None

    # -- contents ----------------------------------------------------------
    def packages(self, refresh: bool = False) -> list:
        """[(name, version), ...] read straight from dist-info/egg-info."""
        if self._pkgs is not None and not refresh:
            return self._pkgs
        found: dict[str, str] = {}
        sp = self.site_packages
        if sp and sp.is_dir():
            try:
                entries = list(sp.iterdir())
            except OSError:
                entries = []
            for entry in entries:
                if entry.name.endswith(".dist-info") and entry.is_dir():
                    stem = entry.name[: -len(".dist-info")]
                    pkg, _, ver = stem.rpartition("-")
                    if pkg:
                        found[pkg.replace("_", "-")] = ver
                elif entry.name.endswith(".egg-info"):
                    stem = entry.name[: -len(".egg-info")]
                    pkg, _, ver = stem.rpartition("-")
                    found.setdefault((pkg or stem).replace("_", "-"), ver or "?")
        self._pkgs = sorted(found.items(), key=lambda kv: kv[0].lower())
        return self._pkgs

    @property
    def package_count(self) -> int:
        return len(self.packages())

    def size(self, refresh: bool = False) -> int:
        if self._size is None or refresh:
            self._size = dir_size(self.path)
        return self._size

    # -- running things ----------------------------------------------------
    def run(self, args: list, capture: bool = True, timeout: int | None = None,
            check: bool = False) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env["VIRTUAL_ENV"] = str(self.path)
        env["PATH"] = f"{self.bin}{os.pathsep}" + env.get("PATH", "")
        env.pop("PYTHONHOME", None)
        # The installed launcher exports PYTHONPATH so it can find venvyard
        # itself; leaking that into the environment's own interpreter would
        # put venvyard on sys.path for every pip install and every --run.
        env.pop("PYTHONPATH", None)
        cfg = self.path / "pyvenv.cfg"
        try:
            before = cfg.stat()
        except OSError:
            before = None
        try:
            return subprocess.run(args, capture_output=capture, text=True, env=env,
                                  timeout=timeout, check=check)
        finally:
            # venvyard's own probing is not "use"; --run records that itself.
            if before is not None:
                try:
                    os.utime(cfg, ns=(before.st_atime_ns, before.st_mtime_ns))
                except OSError:
                    pass

    def require_interpreter(self) -> Path:
        """The environment's interpreter, or a message saying how to fix it.

        Without this every pip-backed command died on a bare
        FileNotFoundError errno, including --info, which meant the one
        command that would have explained the breakage could not print.
        """
        py = self.python
        if not py.exists():
            raise VenvyardError(
                f"'{self.name}' has no working interpreter at {py}.\n"
                f"  Repair it with venvyard --repair {shlex.quote(self.name)}, "
                f"or inspect it with venvyard --doctor {shlex.quote(self.name)}")
        return py

    def pip(self, args: list, capture: bool = True,
            timeout: int | None = None) -> subprocess.CompletedProcess:
        python = str(self.require_interpreter())
        if self.uses_uv:
            # uv takes the same sub-commands; "uninstall" never prompts there
            rest = [a for a in args[1:] if a != "-y"]
            return self.run([find_uv(), "pip", args[0], "--python", python, *rest],
                            capture=capture, timeout=timeout)
        return self.run([python, "-m", "pip", "--disable-pip-version-check", *args],
                        capture=capture, timeout=timeout)

    def freeze(self) -> str:
        proc = self.pip(["freeze"], timeout=180)
        if proc.returncode != 0:
            raise VenvyardError(
                f"pip freeze failed in '{self.name}': {(proc.stderr or '').strip()[:300]}")
        return proc.stdout

    def pip_version(self) -> str:
        if self.uses_uv:
            return "managed by uv"
        try:
            proc = self.pip(["--version"], timeout=60)
        except (VenvyardError, OSError, subprocess.SubprocessError):
            return "not available"
        if proc.returncode != 0:
            return "not available"
        m = re.match(r"pip\s+(\S+)", proc.stdout.strip())
        return m.group(1) if m else proc.stdout.strip()[:40]

    def outdated(self) -> list:
        proc = self.pip(["list", "--outdated", "--format=json"], timeout=300)
        if proc.returncode != 0:
            raise VenvyardError(
                f"pip could not check '{self.name}': {(proc.stderr or '').strip()[:300]}")
        try:
            return json.loads(proc.stdout or "[]")
        except json.JSONDecodeError:
            return []

    def activate_script_for(self, flavour: str = "posix") -> Path:
        """The activate script matching the calling shell.

        fish has its own; sourcing the POSIX one into fish just produces
        syntax errors, which is what the fish integration used to do.
        """
        if flavour == "fish":
            fish = self.bin / "activate.fish"
            if fish.is_file():
                return fish
        return self.activate_script

    def activate_command(self, flavour: str = "posix") -> str:
        target = shlex.quote(str(self.activate_script_for(flavour)))
        if flavour == "fish":
            return f"source {target}"
        return f". {target}"

    @staticmethod
    def deactivate_command(flavour: str = "posix") -> str:
        if flavour == "fish":
            return ("if functions -q deactivate; deactivate; "
                    "else; set -e VIRTUAL_ENV; end")
        return ("if type deactivate >/dev/null 2>&1; then deactivate; "
                "else unset VIRTUAL_ENV; fi")


# ---------------------------------------------------------------------------
# the yard
# ---------------------------------------------------------------------------

class Yard:
    def __init__(self, root: Path, cfg: dict | None = None):
        self.root = Path(root)
        self.cfg = cfg or {}

    # -- discovery ---------------------------------------------------------
    def ensure_root(self) -> Path:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise VenvyardError(f"cannot create the yard at {self.root}: {exc}") from exc
        return self.root

    def list(self, include_broken: bool = True) -> list:
        if not self.root.is_dir():
            return []
        out = []
        try:
            children = sorted(self.root.iterdir(), key=lambda p: p.name.lower())
        except OSError as exc:
            raise VenvyardError(f"cannot read the yard at {self.root}: {exc}") from exc
        for child in children:
            if child.name.startswith(".") and child.name != META_NAME:
                continue
            if child.is_symlink():
                linked = self._linked(child)
                if linked is not None:
                    out.append(linked)
                continue
            if not child.is_dir():
                continue
            if looks_like_venv(child):
                out.append(Venv(child.name, child))
            elif include_broken and (child / META_NAME).is_file():
                out.append(Venv(child.name, child))
        return out

    def _linked(self, link: Path) -> "Venv | None":
        """The environment behind a symlink in the yard, if it is one of ours.

        A link whose target has gone is still listed, so that it can be seen
        and removed.  A link to an unrelated folder is ignored.
        """
        target = Path(os.path.realpath(link))
        if target.exists() and not (target.is_dir() and self.managed(target)):
            return None
        return Venv(link.name, target, link=link)

    def linked_targets(self) -> set:
        return {str(v.path) for v in self.list() if v.linked}

    def names(self) -> list:
        return [v.name for v in self.list()]

    def exists(self, name: str) -> bool:
        return os.path.lexists(self.root / name)

    def managed(self, path: Path) -> bool:
        """True when this directory is an environment venvyard may act on.

        Mirrors list(): either it still looks like a virtual environment, or
        venvyard has metadata for it -- which covers ones broken badly enough
        that they no longer do.  Anything else is somebody's ordinary folder
        that happens to sit in the yard, and destructive commands must not
        touch it.
        """
        return looks_like_venv(path) or (path / META_NAME).is_file()

    def get(self, name: str) -> Venv:
        name = validate_name(name)
        path = self.root / name
        if path.is_symlink():
            linked = self._linked(path)
            if linked is not None:
                return linked
        if not path.is_dir():
            near = self.suggest(name)
            hint = f"  Did you mean '{near}'?" if near else ""
            raise VenvyardError(f"no environment named '{name}' in {self.root}.{hint}")
        if not self.managed(path):
            raise VenvyardError(
                f"'{name}' is a directory in the yard but not a virtual "
                f"environment, so venvyard will not touch it.\n"
                f"  {path}\n"
                f"  Only environments venvyard manages can be used here; "
                f"list them with venvyard --list.")
        return Venv(name, path)

    def suggest(self, name: str) -> str | None:
        import difflib
        matches = difflib.get_close_matches(name, self.names(), n=1, cutoff=0.6)
        return matches[0] if matches else None

    def search(self, pattern: str, in_packages: bool = False) -> list:
        pat = pattern.lower()
        hits = []
        for venv in self.list():
            # Say which field matched.  Everything used to report "name", so a
            # tag hit claimed to have matched a name that did not contain the
            # pattern at all.
            if pat in venv.name.lower():
                hits.append((venv, "name"))
                continue
            if any(pat in tag.lower() for tag in venv.tags):
                hits.append((venv, "tag"))
                continue
            if pat in venv.description.lower():
                hits.append((venv, "description"))
                continue
            if in_packages and any(pat in pkg.lower() for pkg, _ in venv.packages()):
                hits.append((venv, "package"))
        return hits

    # -- naming ------------------------------------------------------------
    def auto_name(self, base: str) -> str:
        style = self.cfg.get("autoname_style", "dash")
        if not self.exists(base):
            return base
        for i in range(1, 10000):
            cand = f"{base}({i})" if style == "paren" else f"{base}-{i}"
            if not self.exists(cand):
                return cand
        raise VenvyardError(f"could not find a free name based on '{base}'")

    # -- create ------------------------------------------------------------
    def create(self, name: str, python: str | None = None, system_site: bool = False,
               requirements: str | None = None, packages: list | None = None,
               upgrade_pip: bool = True, description: str = "",
               tags: list | None = None, without_pip: bool = False,
               progress=None, use_uv: bool = False) -> Venv:
        name = validate_new_name(name)
        target = self.root / name
        if os.path.lexists(target):
            raise VenvyardError(f"'{name}' already exists at {target}")
        self.ensure_root()

        interpreter = resolve_python(python or self.cfg.get("default_python") or "")
        if use_uv:
            if not find_uv():
                raise VenvyardError("uv is not installed or not on PATH "
                                    "(https://docs.astral.sh/uv/)")
            cmd = [find_uv(), "venv", "--python", interpreter]
        else:
            cmd = [interpreter, "-m", "venv"]
        if system_site:
            cmd.append("--system-site-packages")
        if without_pip and not use_uv:
            cmd.append("--without-pip")
        cmd.append(str(target))

        if progress:
            progress(f"creating '{name}' with {interpreter}")
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True)
        except KeyboardInterrupt:
            shutil.rmtree(target, ignore_errors=True)
            raise
        if proc.returncode != 0:
            shutil.rmtree(target, ignore_errors=True)
            err = (proc.stderr or proc.stdout or "").strip()
            if "ensurepip" in err or "python3-venv" in err:
                err += ("\n\nThe venv module is present but pip support is missing. "
                        "On Debian/Ubuntu install it with:\n"
                        "    sudo apt install python3-venv")
            raise VenvyardError(f"could not create '{name}':\n{err}")

        venv = Venv(name, target)
        venv._partial = True
        venv.write_meta(
            created_at=time.time(),
            created_with=interpreter,
            python_version=venv.python_version,
            origin="created",
            description=description,
            tags=sorted(set(tags or [])),
            system_site_packages=bool(system_site),
            venvyard_version=_version(),
        )

        # Everything from here on is the long part -- pip -- and interrupting
        # it used to leave the directory behind, after which --create refused
        # the same name.  README says an interrupted creation cleans up, so
        # make that true for the whole of it, not just the venv call.
        try:
            if not without_pip and not use_uv and upgrade_pip:
                if progress:
                    progress(f"upgrading pip in '{name}'")
                venv.pip(["install", "--upgrade", "pip", "setuptools", "wheel"],
                         timeout=600)

            if requirements:
                req = Path(os.path.expanduser(requirements))
                if not req.is_file():
                    raise VenvyardError(f"requirements file not found: {req}")
                if progress:
                    progress(f"installing requirements into '{name}'")
                proc = venv.pip(["install", "-r", str(req)], timeout=3600)
                if proc.returncode != 0:
                    raise VenvyardError(
                        f"'{name}' was created but installing {req} failed:\n"
                        f"{(proc.stderr or proc.stdout or '').strip()[:800]}")
                venv.write_meta(requirements_source=str(req))

            if packages:  # noqa: SIM102
                if progress:
                    progress(f"installing {len(packages)} package(s) into '{name}'")
                proc = venv.pip(["install", *packages], timeout=3600)
                if proc.returncode != 0:
                    raise VenvyardError(
                        f"'{name}' was created but installing packages failed:\n"
                        f"{(proc.stderr or proc.stdout or '').strip()[:800]}")
        except KeyboardInterrupt:
            shutil.rmtree(target, ignore_errors=True)
            raise
        venv._partial = False
        return venv

    # -- delete ------------------------------------------------------------
    @staticmethod
    def active_path() -> Path | None:
        current = os.environ.get("VIRTUAL_ENV")
        if not current:
            return None
        try:
            return Path(current).resolve()
        except OSError:
            return None

    def is_active(self, venv: "Venv") -> bool:
        active = self.active_path()
        try:
            return active is not None and active == venv.path.resolve()
        except OSError:
            return False

    def delete(self, name: str) -> Path:
        venv = self.get(name)
        if venv.link is not None:
            # Only the link is ours.  The folder it points at belongs to the
            # project it lives in and is never removed.
            venv.link.unlink()
            return venv.path
        path = venv.path.resolve()
        root = self.root.resolve()
        if path == root or root not in path.parents:
            raise VenvyardError(f"refusing to delete {path}: it is not inside the yard")
        if str(path) in ("/", str(Path.home())):
            raise VenvyardError(f"refusing to delete {path}")
        shutil.rmtree(path)
        return path

    # -- rename / move -----------------------------------------------------
    def rename(self, old: str, new: str | None = None) -> Venv:
        venv = self.get(old)
        new = self.auto_name(old) if not new else validate_new_name(new)
        if new == old:
            raise VenvyardError(f"'{old}' is already called that")
        target = self.root / new
        if os.path.lexists(target):
            raise VenvyardError(f"'{new}' already exists")
        if venv.link is not None:
            os.rename(venv.link, target)      # the environment itself stays put
            return Venv(new, venv.path, link=target)
        old_path = venv.path
        os.rename(old_path, target)
        moved = Venv(new, target)
        rewrite_paths(moved, str(old_path), str(target))
        moved.write_meta(renamed_from=old, renamed_at=time.time())
        return moved

    # -- copy (byte-for-byte) ---------------------------------------------
    def copy(self, source: str, new: str | None = None, progress=None) -> Venv:
        src = self.get(source)
        new = self.auto_name(source) if not new else validate_new_name(new)
        target = self.root / new
        if os.path.lexists(target):
            raise VenvyardError(f"'{new}' already exists")
        if progress:
            progress(f"copying '{source}' to '{new}'")
        try:
            shutil.copytree(src.path, target, symlinks=True, ignore_dangling_symlinks=True)
        except Exception as exc:
            shutil.rmtree(target, ignore_errors=True)
            raise VenvyardError(f"could not copy '{source}': {exc}") from exc
        copied = Venv(new, target)
        rewrite_paths(copied, str(src.path), str(target))
        copied.write_meta(created_at=time.time(), origin=f"copy of {source}",
                          copied_from=source, copied_at=time.time())
        return copied

    # -- clone (rebuild from package list) ---------------------------------
    def clone(self, source: str, new: str | None = None, python: str | None = None,
              progress=None) -> Venv:
        src = self.get(source)
        new = self.auto_name(source) if not new else validate_new_name(new)
        if self.exists(new):
            raise VenvyardError(f"'{new}' already exists")
        if progress:
            progress(f"reading packages from '{source}'")
        try:
            frozen = src.freeze()
        except VenvyardError:
            frozen = "\n".join(f"{p}=={v}" for p, v in src.packages() if v and v != "?")

        # created_with is an absolute path recorded when the environment was
        # built.  If that interpreter is gone, resolve_python() refuses it --
        # and a vanished base Python is exactly the case --doctor tells people
        # to fix with --clone.  Fall back rather than dead-ending.
        recorded = src.meta.get("created_with") or None
        if recorded and not python:
            try:
                resolve_python(recorded)
            except VenvyardError:
                recorded = src.python_version or None
        venv = self.create(new, python=python or recorded or None,
                           system_site=src.system_site_packages, upgrade_pip=True,
                           description=src.description, tags=src.tags, progress=progress,
                           use_uv=src.uses_uv)
        reqs = [line.strip() for line in frozen.splitlines()
                if line.strip() and not line.strip().startswith("#")
                and not line.strip().startswith("-e ")]
        editable = [line.strip() for line in frozen.splitlines()
                    if line.strip().startswith("-e ")]
        failed = []
        if reqs:
            if progress:
                progress(f"installing {len(reqs)} package(s) into '{new}'")
            import tempfile
            with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as fh:
                fh.write("\n".join(reqs) + "\n")
                req_path = fh.name
            try:
                proc = venv.pip(["install", "-r", req_path], timeout=3600)
                if proc.returncode != 0:
                    failed.append((proc.stderr or proc.stdout or "").strip()[:600])
            finally:
                try:
                    os.unlink(req_path)
                except OSError:
                    pass
        venv.write_meta(origin=f"clone of {source}", cloned_from=source,
                        cloned_at=time.time(),
                        clone_skipped_editable=editable or None)
        if failed:
            raise VenvyardError(
                f"'{new}' was created from '{source}' but some packages did not "
                f"install:\n{failed[0]}")
        return venv

    # -- repair ------------------------------------------------------------
    def _base_for_rebuild(self, venv: Venv) -> str:
        """The interpreter to rebuild an environment's scaffolding with.

        It has to match lib/pythonX.Y, or the packages already installed
        become invisible to the restored interpreter.  Fall back through the
        version recorded in pyvenv.cfg to whatever is running venvyard.
        """
        for spec in (venv.lib_version, read_pyvenv_cfg(venv.path).get("version", "")):
            spec = (spec or "").strip()
            if not spec:
                continue
            try:
                return resolve_python(".".join(spec.split(".")[:2]))
            except VenvyardError:
                continue
        return sys.executable

    def _rebuild_scaffolding(self, venv: Venv) -> str | None:
        """Restore bin/python, the activate scripts and pyvenv.cfg.

        Re-running the venv module over an existing directory recreates the
        missing machinery and leaves site-packages alone, which is what the
        missing-file problems need -- repair() used to have no answer for
        them at all and reported 'needed no repair' while --doctor went on
        telling people to run it.
        """
        base = self._base_for_rebuild(venv)
        cfg = read_pyvenv_cfg(venv.path)
        # Clear out interpreter symlinks that no longer resolve.  A venv's
        # python links form a chain (python -> python3 -> pythonX.Y), so
        # losing one leaves the others dangling, and the venv module then
        # trips over them with ELOOP instead of rebuilding.  Only broken
        # symlinks go; a real file is never touched.
        if venv.bin.is_dir():
            for entry in sorted(venv.bin.glob("python*")):
                if entry.is_symlink() and not entry.exists():
                    try:
                        entry.unlink()
                    except OSError:
                        pass
        args = [base, "-m", "venv"]
        if str(cfg.get("include-system-site-packages", "")).lower() == "true":
            args.append("--system-site-packages")
        if not (venv.bin / "pip").exists():
            args.append("--without-pip")
        args.append(str(venv.path))
        try:
            proc = subprocess.run(args, capture_output=True, text=True, timeout=600)
        except (OSError, subprocess.SubprocessError) as exc:
            raise VenvyardError(
                f"could not rebuild '{venv.name}' with {base}: {exc}") from exc
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()[:400]
            raise VenvyardError(
                f"could not rebuild '{venv.name}' with {base}:\n{detail}")
        return f"rebuilt the environment scaffolding using {base}"

    def repair(self, name: str) -> list:
        venv = self.get(name)
        fixed = []

        # The missing-file problems first: everything below reads bin/activate
        # and pyvenv.cfg, so they have to exist before the rest can run.
        missing = [problem for problem in venv.health()[1]
                   if "is missing" in problem or "broken symlink" in problem]
        if missing:
            note = self._rebuild_scaffolding(venv)
            if note:
                fixed.append(note)
            venv._cfg_cache = read_pyvenv_cfg(venv.path)
            venv._pkgs = None

        recorded = venv.recorded_prefix()
        if recorded and not same_place(recorded, venv.path):
            rewrite_paths(venv, recorded, str(venv.path))
            fixed.append(f"rewrote internal paths from {recorded} to {venv.path}")
        elif unquoted_activate(venv) or broken_shebangs(venv):
            rewrite_paths(venv, str(venv.path), str(venv.path))
            fixed.append("re-quoted the path in the activate scripts and bin/")
        cfg = read_pyvenv_cfg(venv.path)
        home = cfg.get("home", "")
        if home and not Path(home).is_dir():
            new_home = str(Path(sys.executable).resolve().parent)
            _set_cfg_key(venv.path / "pyvenv.cfg", "home", new_home)
            fixed.append(f"pointed the base interpreter at {new_home}")
        if not venv.meta_file.is_file():
            venv.write_meta(created_at=venv.created_at or time.time(),
                            origin="adopted", python_version=venv.python_version)
            fixed.append("created the missing venvyard metadata file")
        venv._cfg_cache = read_pyvenv_cfg(venv.path)
        return fixed

    # -- import / adopt ----------------------------------------------------
    def adopt(self, source: Path, new: str | None = None, move: bool = True) -> Venv:
        source = Path(os.path.expanduser(str(source))).resolve()
        if not source.is_dir():
            raise VenvyardError(f"{source} is not a directory")
        if not looks_like_venv(source):
            raise VenvyardError(f"{source} does not look like a virtual environment")
        if self.root in source.parents:
            raise VenvyardError(f"{source} is already inside the yard")
        if move and str(source) in self.linked_targets():
            raise VenvyardError(
                f"{source} is linked into the yard; moving it would break the link.\n"
                f"  Unlink it first, or pass --keep to copy it.")
        base = new or default_name(source)
        # Normalise FIRST, then resolve collisions: validate_name() strips
        # whitespace, so exists(base) can be False while the name it actually
        # lands on is already taken.  Checking the wrong one moved the import
        # *inside* the existing environment and overwrote its metadata.
        base = validate_new_name(base)
        name = base if not self.exists(base) else self.auto_name(base)
        self.ensure_root()
        target = self.root / name
        if os.path.lexists(target):
            raise VenvyardError(
                f"'{name}' already exists at {target}; refusing to import over it")
        if move:
            try:
                shutil.move(str(source), str(target))
            except Exception as exc:
                raise VenvyardError(f"could not move {source}: {exc}") from exc
        else:
            shutil.copytree(source, target, symlinks=True, ignore_dangling_symlinks=True)
        venv = Venv(name, target)
        rewrite_paths(venv, str(source), str(target))
        venv.write_meta(created_at=venv.created_at or time.time(),
                        origin=f"imported from {source}", imported_from=str(source),
                        imported_at=time.time())
        return venv

    # -- manage in place --------------------------------------------------
    def link(self, source: Path, new: str | None = None) -> Venv:
        """Manage an environment where it is, through a symlink in the yard."""
        source = Path(os.path.expanduser(str(source))).resolve()
        if not looks_like_venv(source):
            for inner in (".venv", "venv", "env"):      # a project folder was given
                if looks_like_venv(source / inner):
                    source = source / inner
                    break
            else:
                raise VenvyardError(f"{source} does not hold a virtual environment")
        root = self.root.resolve()
        if root == source or root in source.parents:
            raise VenvyardError(f"{source} is already inside the yard")
        if str(source) in self.linked_targets():
            raise VenvyardError(f"{source} is already linked")
        base = validate_new_name(new) if new else default_name(source)
        if new and self.exists(base):
            raise VenvyardError(f"'{base}' already exists")
        name = self.auto_name(base)
        self.ensure_root()
        link = self.root / name
        os.symlink(source, link, target_is_directory=True)
        venv = Venv(name, source, link=link)
        venv.write_meta(quiet=True, linked_at=time.time())
        return venv

    def unlink(self, name: str) -> Path:
        venv = self.get(name)
        if venv.link is None:
            raise VenvyardError(f"'{name}' lives in the yard, it is not a link. "
                                f"Use --delete to remove it.")
        venv.link.unlink()
        return venv.path

    # -- rebuild in place --------------------------------------------------
    def rebuild(self, name: str, python: str | None = None, progress=None) -> Venv:
        """Recreate an environment at the same path with the same packages.

        The old directory is kept aside until the new one is complete, and put
        back if anything goes wrong.
        """
        old = self.get(name)
        if not old.path.is_dir():
            raise VenvyardError(f"'{name}': {old.path} no longer exists")
        with_uv = old.uses_uv
        lib_v, real_v = old.lib_version, old.interpreter_version
        frozen = None
        # Once the base Python has moved, pip in here can no longer see the
        # environment's own packages, so asking it would lose them.
        if not (lib_v and real_v and lib_v != real_v):
            try:
                # --local: never copy the system's packages into the new one
                proc = old.pip(["freeze"] if with_uv else ["freeze", "--local"], timeout=180)
                if proc.returncode == 0:
                    frozen = proc.stdout
            except (VenvyardError, OSError, subprocess.SubprocessError):
                pass
        if frozen is None:
            frozen = "\n".join(f"{p}=={v}" for p, v in old.packages()
                               if v and v != "?" and p not in ("pip", "setuptools", "wheel"))
        wanted = [line.strip() for line in frozen.splitlines()
                  if line.strip() and not line.strip().startswith("#")]
        if not python:
            for spec in (old.lib_version, old.meta.get("created_with")):
                try:
                    if spec:
                        python = resolve_python(str(spec))
                        break
                except VenvyardError:
                    continue
        interpreter = resolve_python(python or self.cfg.get("default_python") or "")
        system_site = old.system_site_packages
        had_pip = old.site_packages is None or (old.site_packages / "pip").is_dir()
        meta = dict(old.meta)

        aside = old.path.with_name(f".{old.path.name}.rebuild-backup")
        if os.path.lexists(aside):
            raise VenvyardError(f"{aside} already exists from an earlier rebuild; "
                                f"check it and remove it first")
        os.rename(old.path, aside)
        try:
            if progress:
                progress(f"creating '{name}' with {interpreter}")
            if with_uv:
                cmd = [find_uv(), "venv", "--python", interpreter]
            else:
                cmd = [interpreter, "-m", "venv"] + ([] if had_pip else ["--without-pip"])
            if system_site:
                cmd.append("--system-site-packages")
            proc = subprocess.run(cmd + [str(old.path)], capture_output=True, text=True)
            if proc.returncode != 0:
                raise VenvyardError(f"could not create the new environment:\n"
                                    f"{(proc.stderr or proc.stdout).strip()[:600]}")
            new = Venv(old.name, old.path, link=old.link)
            if wanted:
                if progress:
                    progress(f"installing {len(wanted)} package(s) into '{name}'")
                import tempfile
                with tempfile.TemporaryDirectory() as tmp:
                    req = Path(tmp) / "requirements.txt"
                    req.write_text("\n".join(wanted) + "\n", encoding="utf-8")
                    proc = new.pip(["install", "-r", str(req)], timeout=3600)
                if proc.returncode != 0:
                    raise VenvyardError(
                        f"the packages did not install:\n"
                        f"{(proc.stderr or proc.stdout or '').strip()[:800]}")
            meta.update(rebuilt_at=time.time(), last_used=time.time(),
                        python_version=new.python_version, created_with=interpreter)
            new.write_meta(**meta)
        except BaseException as exc:
            shutil.rmtree(old.path, ignore_errors=True)
            os.rename(aside, old.path)
            if isinstance(exc, VenvyardError):
                raise VenvyardError(f"'{name}' was left as it was: {exc}") from exc
            raise
        shutil.rmtree(aside, ignore_errors=True)
        return new

    # -- scan the filesystem ----------------------------------------------
    def scan(self, roots: list | None = None, skip: list | None = None,
             max_depth: int = 8, progress=None) -> list:
        roots = [Path(os.path.expanduser(r)).resolve()
                 for r in (roots or self.cfg.get("scan_roots") or ["~"])]
        raw_skip = list(skip or self.cfg.get("scan_skip") or [])
        # Entries are matched against one path component at a time, so
        # defaults like ".local/share/Trash" and "go/pkg" could never match
        # anything -- scan walked the trash and the Go module cache, and
        # --scan --import-found would happily adopt a venv out of the trash.
        # Split them into a separate suffix list.
        skip_names = {s for s in raw_skip if "/" not in s}
        skip_paths = [s.strip("/") for s in raw_skip if "/" in s]
        yard = self.root.resolve()
        found = []
        seen = set()
        for base in roots:
            if not base.is_dir():
                continue
            base_depth = len(base.parts)
            for dirpath, dirnames, filenames in os.walk(base, onerror=lambda e: None,
                                                        followlinks=False):
                here = Path(dirpath)
                if len(here.parts) - base_depth >= max_depth:
                    dirnames[:] = []
                    continue
                dirnames[:] = [
                    d for d in dirnames
                    if d not in skip_names and not d.startswith(".Trash")
                    and not any(str((here / d)).endswith(os.sep + sp)
                                for sp in skip_paths)]
                if here == yard or yard in here.parents:
                    dirnames[:] = []
                    continue
                if progress and len(seen) % 200 == 0:
                    progress(f"scanning {str(here)[:60]}")
                if "pyvenv.cfg" in filenames or (
                        "bin" in dirnames and (here / "bin" / "activate").is_file()):
                    if looks_like_venv(here) and str(here) not in seen:
                        seen.add(str(here))
                        found.append(here)
                        dirnames[:] = []
        return sorted(found)

    # -- aggregate ---------------------------------------------------------
    def with_sizes(self, venvs: list, workers: int = 8) -> None:
        """Populate sizes in parallel so listings stay responsive."""
        if not venvs:
            return
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(v.size): v for v in venvs}
            concurrent.futures.wait(futures, timeout=120)

    def stats(self) -> dict:
        venvs = self.list()
        self.with_sizes(venvs)
        total = sum(v.size() for v in venvs)
        versions: dict[str, int] = {}
        for v in venvs:
            versions[v.python_version] = versions.get(v.python_version, 0) + 1
        broken = [v for v in venvs if v.broken]
        return {
            "count": len(venvs),
            "total_size": total,
            "versions": versions,
            "broken": broken,
            "packages": sum(v.package_count for v in venvs),
            "largest": max(venvs, key=lambda v: v.size()) if venvs else None,
            "newest": max(venvs, key=lambda v: v.created_at or 0) if venvs else None,
            "oldest_used": min(venvs, key=lambda v: v.last_used or 0) if venvs else None,
        }

    def stale(self, days: int) -> list:
        cutoff = time.time() - days * 86400
        return [v for v in self.list()
                if not v.linked and (v.last_used or 0) < cutoff]


# ---------------------------------------------------------------------------
# path rewriting - the part that makes rename/copy/repair actually work
# ---------------------------------------------------------------------------

def default_name(source: Path) -> str:
    """The name for an environment found at *source*: usually its project."""
    base = source.name
    if base in (".venv", "venv", "env", ".env"):
        base = source.parent.name or base
    return safe_name(base)


# The lines in the activate scripts that assign the environment's path.  Group 1
# is everything before the value, group 2 the value as written (quoted or not).
_ACTIVATE_PATHS = (
    # bash/zsh: VIRTUAL_ENV=...   (never VIRTUAL_ENV=$... )
    re.compile(r'''^([ \t]*(?:export[ \t]+)?VIRTUAL_ENV=)(?![\'"]?\$)(.+?)[ \t]*$''', re.M),
    # fish
    re.compile(r'''^([ \t]*set[ \t]+-gx[ \t]+VIRTUAL_ENV[ \t]+)(?![\'"]?[$(])(.+?)[ \t]*$''', re.M),
    # csh
    re.compile(r'''^([ \t]*setenv[ \t]+VIRTUAL_ENV[ \t]+)(?![\'"]?\$)(.+?)[ \t]*$''', re.M),
    # the Cygwin branch that Python 3.12+ writes
    re.compile(r'''^([ \t]*(?:export[ \t]+)?VIRTUAL_ENV=\$\(cygpath[ \t]+)(?!-)(.+?)(?=\)[ \t]*$)''', re.M),
)
_ACTIVATE_FILES = ("activate", "activate.fish", "activate.csh")


def _unquote(value: str) -> str:
    value = value.strip()
    if value[:1] in ("'", '"') and value[-1:] == value[:1]:
        try:
            parts = shlex.split(value)
            return parts[0] if parts else ""
        except ValueError:
            return value[1:-1]
    return value


def unquoted_activate(venv: Venv) -> bool:
    """True when an activate script has the path bare and it needs quotes."""
    for name in _ACTIVATE_FILES:
        try:
            text = (venv.bin / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for pattern in _ACTIVATE_PATHS:
            for m in pattern.finditer(text):
                value = m.group(2)
                if value[:1] not in ("'", '"') and shlex.quote(value) != value:
                    return True
    return False


def broken_shebangs(venv: Venv) -> list:
    """Scripts whose #! line points into this venv through a path with a space."""
    if " " not in str(venv.path) or not venv.bin.is_dir():
        return []
    start = f"#!{venv.path}/bin/".encode()
    hits = []
    for entry in venv.bin.iterdir():
        if entry.is_symlink() or not entry.is_file():
            continue
        try:
            with open(entry, "rb") as fh:
                if fh.read(len(start)) == start:
                    hits.append(entry)
        except OSError:
            continue
    return hits


def _replace_prefix(raw: bytes, old: bytes, new: bytes) -> bytes:
    """Replace *old* only where it is a whole path, not the start of another.

    Renaming "api" must leave ".../api-shared" alone.
    """
    if old == new:
        return raw
    pattern = re.escape(old) + rb'''(?=[/"'\r\n:;]|\Z)'''
    return re.sub(pattern, lambda _m: new, raw)


def _fix_shebang(raw: bytes, old: str, new: str) -> bytes:
    """Point a script's #! line at the new path, in a form the kernel accepts.

    A #! line cannot hold a space, so such paths get the same /bin/sh
    launcher that pip itself writes.
    """
    start = f"#!{old}/bin/".encode()
    if not raw.startswith(start):
        return raw
    line, _, body = raw.partition(b"\n")
    words = line[len(start):].decode("utf-8", "replace").split()
    if not words:
        return raw
    exe = f"{new}/bin/{words[0]}"
    args = "".join(f" {w}" for w in words[1:])
    if " " in exe or len(exe) + len(args) > 125:
        head = f"#!/bin/sh\n'''exec' \"{exe}\"{args} \"$0\" \"$@\"\n' '''"
    else:
        head = f"#!{exe}{args}"
    return head.encode() + b"\n" + body


def _fix_activate(text: str, script: str, old: str, new: str) -> str:
    """Write the new path, correctly quoted, and the new prompt."""
    quoted = shlex.quote(new)
    for pattern in _ACTIVATE_PATHS:
        text = pattern.sub(lambda m: m.group(1) + quoted, text)

    was, now = os.path.basename(old), os.path.basename(new)
    if was != now:
        # the default prompt is the folder name, written in a few styles
        text = text.replace(f"({was}) ", f"({now}) ")
        for token in {was, shlex.quote(was)}:
            fresh = shlex.quote(now)
            text = text.replace(f'("{token}") ', f'("{fresh}") ')
            text = text.replace(f") {token} (set_color", f") {fresh} (set_color")
            text = re.sub(r"(VIRTUAL_ENV_PROMPT[= ])" + re.escape(token) + r"$",
                          lambda m: m.group(1) + fresh, text, flags=re.M)
    return text


def rewrite_paths(venv: Venv, old_prefix: str, new_prefix: str) -> int:
    """Replace every baked-in absolute path inside a venv.  Returns file count.

    Passing the same path twice re-quotes what is already there.
    """
    old_prefix = str(old_prefix).rstrip("/")
    new_prefix = str(new_prefix).rstrip("/")
    old_b, new_b = old_prefix.encode(), new_prefix.encode()
    changed = 0

    targets: list[Path] = []
    cfg = venv.path / "pyvenv.cfg"
    if cfg.is_file():
        targets.append(cfg)
    if venv.bin.is_dir():
        for entry in venv.bin.iterdir():
            if entry.is_symlink() or not entry.is_file():
                continue
            targets.append(entry)
    sp = venv.site_packages
    if sp and sp.is_dir():
        for pattern in ("*.pth", "*.egg-link", "**/*.pth"):
            for entry in sp.glob(pattern):
                if entry.is_file() and not entry.is_symlink():
                    targets.append(entry)
    for extra in ("lib64", "share"):
        d = venv.path / extra
        if d.is_dir() and not d.is_symlink():
            for entry in d.rglob("*"):
                if entry.is_file() and not entry.is_symlink() and entry.stat().st_size < 262144:
                    targets.append(entry)

    for path in dict.fromkeys(targets):
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if old_b not in raw:
            continue
        if b"\0" in raw[:4096]:
            continue
        if path.parent == venv.bin and path.name in _ACTIVATE_FILES:
            updated = _fix_activate(raw.decode("utf-8", "surrogateescape"), path.name,
                                    old_prefix, new_prefix
                                    ).encode("utf-8", "surrogateescape")
        else:
            updated = _fix_shebang(raw, old_prefix, new_prefix)
            updated = _replace_prefix(updated, old_b, new_b) if updated is raw else updated
        if updated == raw:
            continue
        try:
            mode = path.stat().st_mode
            path.write_bytes(updated)
            os.chmod(path, stat.S_IMODE(mode))
            changed += 1
        except OSError:
            continue

    venv._cfg_cache = read_pyvenv_cfg(venv.path)
    return changed


def _set_cfg_key(cfg_path: Path, key: str, value: str) -> None:
    if not cfg_path.is_file():
        return
    lines = cfg_path.read_text(encoding="utf-8", errors="replace").splitlines()
    out, done = [], False
    for line in lines:
        if "=" in line and line.split("=")[0].strip().lower() == key.lower():
            out.append(f"{key} = {value}")
            done = True
        else:
            out.append(line)
    if not done:
        out.append(f"{key} = {value}")
    cfg_path.write_text("\n".join(out) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# interpreter resolution
# ---------------------------------------------------------------------------

def resolve_python(spec: str) -> str:
    """Turn '3.11', 'python3.11' or '/usr/bin/python3' into a usable executable.

    A specific version must resolve to *that* version.  Falling back to
    whatever python3 happens to be would hand back a different interpreter
    than the one that was asked for, silently.
    """
    spec = (spec or "").strip()
    if not spec:
        return getattr(sys, "_base_executable", None) or sys.executable

    candidate = Path(os.path.expanduser(spec))
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return str(candidate.resolve())
    if os.sep in spec:
        raise VenvyardError(f"{spec} is not an executable file")

    wanted = ""
    if re.fullmatch(r"\d+", spec):                       # "3"
        names = [f"python{spec}"]
    elif re.fullmatch(r"\d+\.\d+(\.\d+)?", spec):        # "3.12" or "3.12.1"
        wanted = ".".join(spec.split(".")[:2])
        names = [f"python{wanted}"]
    elif spec.startswith("python"):
        names = [spec]
        m = re.match(r"python(\d+\.\d+)", spec)
        wanted = m.group(1) if m else ""
    else:
        names = [spec, f"python{spec}"]

    for name in names:
        found = shutil.which(name)
        if not found:
            continue
        if wanted:
            try:
                proc = subprocess.run(
                    [found, "-c", "import sys;print('%d.%d' % sys.version_info[:2])"],
                    capture_output=True, text=True, timeout=15)
                actual = proc.stdout.strip()
            except Exception:
                actual = ""
            if actual and actual != wanted:
                continue          # a mislabelled or symlinked interpreter
        return found

    have = ", ".join(v for v, _ in available_pythons()) or "none"
    lines = [f"no Python interpreter matching '{spec}' was found on PATH.",
             f"  Installed here: {have}",
             "  See them all with: venvyard --pythons"]
    if wanted:
        help_ = install_commands(wanted)
        if help_["commands"]:
            where = help_["distro"].get("name") or "this system"
            lines.append(f"  To install it on {where}:")
            lines += [f"      {cmd}" for cmd in help_["commands"]]
    raise VenvyardError("\n".join(lines))


def available_pythons() -> list:
    """Every distinct python3.x on PATH, as (version, path)."""
    seen: dict[str, str] = {}
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if not d:
            continue
        try:
            entries = os.listdir(d)
        except OSError:
            continue
        for entry in entries:
            if not re.fullmatch(r"python3(\.\d+)?", entry):
                continue
            full = os.path.join(d, entry)
            if not os.access(full, os.X_OK):
                continue
            real = str(Path(full).resolve())
            if real in seen.values():
                continue
            try:
                proc = subprocess.run([full, "-c",
                                       "import sys;print('%d.%d.%d'%sys.version_info[:3])"],
                                      capture_output=True, text=True, timeout=10)
            except Exception:
                continue
            ver = proc.stdout.strip()
            if ver and ver not in seen:
                seen[ver] = real
    return sorted(seen.items(), key=lambda kv: [int(x) for x in kv[0].split(".")])


def _version() -> str:
    from . import __version__
    return __version__


# ---------------------------------------------------------------------------
# the host system: which distribution, and how it installs Python
# ---------------------------------------------------------------------------

_PKG = {
    "apt": {
        "family": ("debian", "ubuntu", "linuxmint", "pop", "elementary",
                   "kali", "raspbian", "devuan", "zorin"),
        "base": "sudo apt update && sudo apt install -y python3 python3-venv python3-pip",
        "venv": "sudo apt install -y python3-venv",
        "versioned": "sudo apt install -y python{v} python{v}-venv",
        "note": ("Ubuntu carries only a few versions. For others add the deadsnakes "
                 "archive first:\n    sudo add-apt-repository ppa:deadsnakes/ppa"),
    },
    "dnf": {
        "family": ("fedora", "rhel", "centos", "rocky", "almalinux", "ol"),
        "base": "sudo dnf install -y python3 python3-pip",
        "venv": "sudo dnf install -y python3-libs",
        "versioned": "sudo dnf install -y python{v}",
        "note": "",
    },
    "pacman": {
        "family": ("arch", "manjaro", "endeavouros", "garuda", "artix"),
        "base": "sudo pacman -S --needed python python-pip",
        "venv": "sudo pacman -S --needed python",
        "versioned": "",     # Arch ships only the current release
        "note": ("Arch packages only the current Python. For older versions use "
                 "pyenv or the AUR."),
    },
    "zypper": {
        "family": ("opensuse", "opensuse-leap", "opensuse-tumbleweed", "sles", "sled"),
        "base": "sudo zypper install -y python3 python3-pip",
        "venv": "sudo zypper install -y python3",
        "versioned": "sudo zypper install -y python{vv}",
        "note": "openSUSE names packages without the dot, e.g. python311.",
    },
    "apk": {
        "family": ("alpine",),
        "base": "sudo apk add python3 py3-pip",
        "venv": "sudo apk add python3",
        "versioned": "",
        "note": "Alpine packages only the current Python.",
    },
    "xbps": {
        "family": ("void",),
        "base": "sudo xbps-install -S python3 python3-pip",
        "venv": "sudo xbps-install -S python3",
        "versioned": "",
        "note": "",
    },
    "emerge": {
        "family": ("gentoo",),
        "base": "sudo emerge --ask dev-lang/python",
        "venv": "sudo emerge --ask dev-lang/python",
        "versioned": "sudo emerge --ask =dev-lang/python-{v}*",
        "note": "",
    },
}

UNIVERSAL_NOTE = (
    "Any version, on any distribution, without touching system packages:\n"
    "    pyenv install {v}          (https://github.com/pyenv/pyenv)\n"
    "    uv python install {v}      (https://github.com/astral-sh/uv)")


def detect_distro() -> dict:
    """Identify the distribution and how it installs packages."""
    info = {"id": "", "name": "", "manager": "", "detected": False}
    data = {}
    for path in ("/etc/os-release", "/usr/lib/os-release"):
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if "=" in line:
                        k, _, v = line.partition("=")
                        data[k.strip()] = v.strip().strip('"').strip("'")
            break
        except OSError:
            continue
    info["id"] = (data.get("ID") or "").lower()
    info["name"] = data.get("PRETTY_NAME") or data.get("NAME") or ""
    ids = [info["id"]] + (data.get("ID_LIKE", "").lower().split())

    for manager, spec in _PKG.items():
        if any(i and any(i.startswith(f) for f in spec["family"]) for i in ids):
            info["manager"] = manager
            info["detected"] = True
            break
    if not info["manager"]:
        # fall back to whichever package manager is actually on PATH
        for manager in ("apt", "dnf", "pacman", "zypper", "apk", "xbps", "emerge"):
            probe = {"apt": "apt", "dnf": "dnf", "pacman": "pacman", "zypper": "zypper",
                     "apk": "apk", "xbps": "xbps-install", "emerge": "emerge"}[manager]
            if shutil.which(probe):
                info["manager"] = manager
                break
    return info


def install_commands(version: str = "", want: str = "base") -> dict:
    """Suggested commands for installing Python (or just venv support)."""
    distro = detect_distro()
    spec = _PKG.get(distro["manager"])
    out = {"distro": distro, "commands": [], "note": ""}
    if not spec:
        out["note"] = UNIVERSAL_NOTE.format(v=version or "3.12")
        return out
    short = ".".join(version.split(".")[:2]) if version else ""
    if want == "venv":
        out["commands"] = [spec["venv"]]
    elif short and spec["versioned"]:
        out["commands"] = [spec["versioned"].format(v=short, vv=short.replace(".", ""))]
    else:
        out["commands"] = [spec["base"]]
    note = spec["note"]
    if short:
        note = (note + "\n\n" if note else "") + UNIVERSAL_NOTE.format(v=short)
    out["note"] = note
    return out


# ---------------------------------------------------------------------------
# probing the interpreters installed on this machine
# ---------------------------------------------------------------------------

_PROBE = (
    "import sys,json;"
    "d={'version':'%d.%d.%d'%sys.version_info[:3],'prefix':sys.prefix};"
    "\ntry:\n import venv; d['venv']=True\nexcept Exception: d['venv']=False\n"
    "try:\n import ensurepip; d['ensurepip']=True\nexcept Exception: d['ensurepip']=False\n"
    "try:\n import pip; d['pip']=pip.__version__\nexcept Exception: d['pip']=''\n"
    "print(json.dumps(d))"
)


def probe_interpreter(path: str) -> dict:
    """Everything worth knowing about one interpreter, in a single subprocess."""
    result = {"path": str(path), "version": "", "venv": False, "ensurepip": False,
              "pip": "", "ok": False, "error": ""}
    try:
        proc = subprocess.run([str(path), "-c", _PROBE], capture_output=True,
                              text=True, timeout=20)
    except Exception as exc:
        result["error"] = str(exc)[:80]
        return result
    if proc.returncode != 0:
        result["error"] = (proc.stderr or "").strip().splitlines()[-1][:80] if proc.stderr else "failed"
        return result
    try:
        data = json.loads(proc.stdout.strip().splitlines()[-1])
    except Exception:
        result["error"] = "unreadable output"
        return result
    result.update(data)
    result["ok"] = True
    return result


def interpreter_report(yard=None) -> list:
    """Probe every python3.x on PATH, in parallel, and count what uses each."""
    found = available_pythons()
    default = shutil.which("python3") or ""
    default_real = str(Path(default).resolve()) if default else ""

    usage: dict[str, int] = {}
    if yard is not None:
        for venv in yard.list():
            short = ".".join(venv.python_version.split(".")[:2])
            usage[short] = usage.get(short, 0) + 1

    rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(probe_interpreter, path): (ver, path)
                   for ver, path in found}
        for future in concurrent.futures.as_completed(futures, timeout=90):
            ver, path = futures[future]
            try:
                info = future.result()
            except Exception:
                info = {"path": path, "version": ver, "ok": False, "error": "probe failed",
                        "venv": False, "ensurepip": False, "pip": ""}
            short = ".".join((info.get("version") or ver).split(".")[:2])
            info["short"] = short
            info["is_default"] = (str(Path(path).resolve()) == default_real)
            info["environments"] = usage.get(short, 0)
            rows.append(info)

    def key(row):
        try:
            return [int(x) for x in row.get("short", "0").split(".")]
        except ValueError:
            return [0]
    return sorted(rows, key=key, reverse=True)


KNOWN_VERSIONS = ["3.14", "3.13", "3.12", "3.11", "3.10", "3.9", "3.8"]
