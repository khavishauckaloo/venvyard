<h1 align="center">venvyard</h1>

<p align="center">
  <strong>Every Python virtual environment on your machine, in one place.</strong><br>
  Create, find, inspect, copy, rename, rebuild and clean them up, with one command.
</p>

<p align="center">
  <a href="https://pypi.org/project/venvyard/"><img alt="PyPI" src="https://img.shields.io/pypi/v/venvyard?style=flat-square"></a>
  <img alt="Platform: Linux" src="https://img.shields.io/badge/platform-Linux-333?style=flat-square">
  <img alt="Python 3.8+" src="https://img.shields.io/badge/python-3.8%2B-3776AB?style=flat-square">
  <img alt="Dependencies: none" src="https://img.shields.io/badge/dependencies-none-2ea44f?style=flat-square">
  <img alt="Licence: MIT" src="https://img.shields.io/badge/licence-MIT-2ea44f?style=flat-square">
  <a href="https://github.com/khavishauckaloo/venvyard/actions/workflows/tests.yml"><img alt="Tests" src="https://github.com/khavishauckaloo/venvyard/actions/workflows/tests.yml/badge.svg?branch=main"></a>
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/list.png" alt="venvyard --list showing every environment with its Python version, package count, size and age" width="100%">
</p>

---

## Why

Virtual environments accumulate. One per project, one per tutorial, one you made
to test something in 2023. They are scattered across your disk, you cannot
remember which has what in it, they quietly eat gigabytes, and renaming a folder
silently breaks one because a venv has its own absolute path written inside it.

`venvyard` keeps them all in a single folder, the *yard* (`~/PY_VENV` by
default), and gives you one command to manage the lot.

Because every environment is a direct child of one folder, the registry **is**
the directory listing. There is no index to fall out of sync with reality.

---

## Install

From [PyPI](https://pypi.org/project/venvyard/), with [pipx](https://pipx.pypa.io) or [uv](https://docs.astral.sh/uv/):

```bash
pipx install venvyard        # or: uv tool install venvyard
echo 'eval "$(command venvyard --shell-init bash)"' >> ~/.bashrc   # for --activate
```

For zsh use `--shell-init zsh` and `~/.zshrc`. For fish, add
`command venvyard --shell-init fish | source` to `~/.config/fish/config.fish`.

Or from the source, which sets up the shell for you and needs no PyPI. It
installs into `~/.local/bin`, so `venvyard` and `vy` work from any folder:

```bash
git clone https://github.com/khavishauckaloo/venvyard.git
cd venvyard
./install.sh
```

Open a new terminal (or `source ~/.bashrc`) and you are done.

<details>
<summary>Would rather download than clone?</summary>
<br>

Take the latest [release](https://github.com/khavishauckaloo/venvyard/releases), or
use **Code > Download ZIP**. Either way GitHub wraps everything in a folder
named after what you downloaded, and drops the leading `v` from a tag. So the
v1.1.1 release unpacks into `venvyard-1.1.1`, and the main branch unpacks into
`venvyard-main`. Neither is plain `venvyard`:

```bash
unzip venvyard-1.1.1.zip     # or venvyard-main.zip
cd venvyard-1.1.1            # or venvyard-main
./install.sh
```

If that reports `Permission denied`, the unzip tool dropped the executable bit, so run
`bash install.sh` instead.
</details>

<p align="center">
  <img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/install.png" alt="The installer checking the machine, installing, and wiring up the shell" width="82%">
</p>

The installer checks your Python, installs the package, creates the `venvyard`
and `vy` commands, makes the yard, installs tab completion, and adds the shell
function that `--activate` needs. It touches nothing else, and re-running it is
safe.

| Flag | What it does |
|---|---|
| `./install.sh` | install for the current user (`~/.local`) |
| `./install.sh --system` | install for everyone (`/usr/local`, uses sudo) |
| `./install.sh --prefix DIR` | install to a specific location |
| `./install.sh --no-shell` | do not touch shell startup files |
| `./install.sh --quiet` | install with minimal output (`-q` also works) |
| `./install.sh --uninstall` | remove it again (your environments are left alone) |

**Requirements:** Linux (including WSL), Python 3.8+, and the `venv` module. There are no
third-party dependencies; it is all standard library.

venvyard is built and tested on Linux. **It has not been tested on macOS**: it
may work, but run `venvyard --prune --dry-run` and check the list before pruning.
Native Windows is not supported (WSL is).

**No Python at all?** venvyard is written in Python, so it cannot conjure
Python out of nothing, but the installer is plain shell and handles the
situation properly. It detects your distribution and offers to run the right
command:

<p align="center">
  <img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/no-python.png" alt="The installer reporting that no Python was found, naming the detected distribution, and offering to run the correct apt command" width="78%">
</p>

It knows apt, dnf, pacman, zypper, apk, xbps and emerge, and falls back to
detecting whichever package manager is on your PATH. Answer `n` and it simply
prints the command for you to run yourself. The same applies when Python is
present but the `venv` module is missing, a common gap on Debian and Ubuntu.

---

## The thirty-second tour

```bash
venvyard --create web              # make one
venvyard --link ~/projects/site    # manage a project's .venv where it is
venvyard --list                    # see everything
venvyard -a web                    # activate it in this shell
venvyard --install web requests    # install into it
venvyard -x web pytest -q          # run something in it without activating
venvyard --copy web=web-backup     # duplicate before something risky
venvyard --scan                    # find venvs already scattered on this machine
venvyard --rebuild web             # recreate it after a Python upgrade
venvyard --use web                 # in a project folder; then plain "vy -a" works
venvyard --prune --days 60         # clean up what you stopped using
venvyard                           # ...or just run it and use the menu
```

---

## Everyday use

### Keep project environments where they are

Most projects have their own `.venv`, and editors, scripts and CI expect it to
stay put. `--link` adds it to the yard without moving a file. It then works with
every command.

```bash
venvyard --link ~/projects/blog        # a project folder or the .venv itself
venvyard --scan ~/projects --link-found
```

<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/link.png" alt="venvyard --link adding a project's .venv without moving it" width="62%">

Deleting a linked environment removes only the link, and `--prune` never touches
one. If the project folder disappears, `--doctor` says so and `--unlink`
forgets it.

### Rebuild after a Python upgrade

`--rebuild` recreates an environment under the same name, at the same path, with
the same packages. The old one is kept aside until the new one is complete, and
put back if anything fails.

<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/rebuild.png" alt="venvyard --rebuild recreating an environment and --doctor reporting it healthy" width="86%">

It keeps the same Python version when that is still installed. Use `--python` to
choose another. Editable and local-only packages can only be reinstalled while
their sources are still available.

### One choice per project

`--use NAME` writes a small `.venvyard` file in the current folder. From there,
or any folder below it, `vy -a`, `vy -S` and `vy -w` need no name.

<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/use.png" alt="venvyard --use choosing an environment for a folder, then --which finding it" width="56%">

The file only names an environment in your own yard, so cloning a repository
that has one cannot run anything.

### See what differs

<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/diff.png" alt="venvyard --diff showing the packages that differ between web and web-test" width="66%">

### uv

`--create --uv` builds the environment with [uv](https://docs.astral.sh/uv/),
which is much faster. Environments made by uv have no pip, so when uv is
installed venvyard uses it for `--install`, `--uninstall`, `--freeze` and
`--outdated` in them. This works for uv environments you link or import too.

<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/uv.png" alt="venvyard --create with --uv" width="66%">

---

## What it looks like

<details open>
<summary><strong>Activating actually works</strong></summary>
<br>

No program can change the environment of the shell that launched it. That is
how processes work, not a limitation of this tool. Every tool that activates
environments ships a shell function, and the installer sets ours up for you.

<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/activate.png" alt="A shell session showing the prompt change to (web), VIRTUAL_ENV being set, switching environments, and deactivating" width="62%">

Switching to a second environment leaves the first automatically. If the
integration is not loaded, `venvyard -a NAME` tells you exactly what to do, and
`venvyard --shell NAME` works regardless.
</details>

<details>
<summary><strong>Everything about one environment</strong></summary>
<br>
<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/info.png" alt="venvyard --info showing path, Python, interpreter, packages, size, dates, origin, description, tags and health" width="88%">
</details>

<details>
<summary><strong>The whole yard at a glance</strong></summary>
<br>
<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/stats.png" alt="venvyard --stats showing totals, the largest and newest environment, and a breakdown by Python version" width="88%">
</details>

<details>
<summary><strong>Which Pythons do you actually have?</strong></summary>
<br>

`--pythons` probes every interpreter on your PATH: its version, whether it can
create environments at all, its pip version, and how many of your environments
were built with it. It also names the versions you *do not* have, and gives the
exact command to install them on your distribution.

<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/pythons.png" alt="venvyard --pythons listing each interpreter with its version, venv support, pip version and environment counts, then naming the versions not installed with the command to install them" width="100%">
</details>

<details>
<summary><strong>What is installed in there</strong></summary>
<br>
<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/packages.png" alt="venvyard --packages listing installed package names and versions in columns" width="94%">
</details>

<details>
<summary><strong>Finding what is eating your disk</strong></summary>
<br>
<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/size.png" alt="venvyard --size showing a ranked bar chart of disk usage with a total" width="88%">

And clearing out what you stopped using. Nothing is deleted without
confirmation, and `--dry-run` shows you the damage first:

<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/prune.png" alt="venvyard --prune listing environments unused for more than thirty days with the space they would reclaim" width="88%">
</details>

<details>
<summary><strong>Which environment has that package?</strong></summary>
<br>
<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/search.png" alt="venvyard --search requests --in-packages finding every environment containing the package" width="88%">
</details>

<details>
<summary><strong>Catching the breakage a system upgrade causes</strong></summary>
<br>

When your distribution upgrades Python, every environment built against the old
version silently stops seeing its own packages. This is the most common way a
venv dies, and it is not something path rewriting can fix, so `venvyard` says
so and points at `--rebuild` instead of pretending.

<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/upgrade-detected.png" alt="venvyard --doctor detecting that the base Python moved, and explaining that only a rebuild will help" width="100%">
</details>

<details>
<summary><strong>Repairing an environment someone moved by hand</strong></summary>
<br>
<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/doctor-repair.png" alt="venvyard --doctor finding stale paths, --repair rewriting them, and a second doctor run reporting everything healthy" width="100%">
</details>

<details>
<summary><strong>The guided menu, if you would rather not remember flags</strong></summary>
<br>
<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/menu.png" alt="The venvyard interactive menu listing ten areas of the tool" width="72%">

Every choice prints the command line it is equivalent to, so the flags stick
without you having to study them. Creating an environment walks you through
four steps:

<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/menu-create.png" alt="The menu walking through naming an environment, choosing an interpreter, choosing packages and labelling it, then printing the equivalent command" width="72%">
</details>

<details>
<summary><strong>Adopting environments from elsewhere on disk</strong></summary>
<br>
<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/scan.png" alt="venvyard --scan listing virtual environments found outside the yard with their sizes" width="88%">
</details>

---

## Every command

`venvyard --help` gives the full reference with examples;
`venvyard --help COMMAND` gives one command's own page.

<details>
<summary><strong>See the full <code>--help</code> screen</strong></summary>
<br>
<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/help-1.png" alt="The first half of the venvyard help screen" width="88%">
<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/help-2.png" alt="The second half of the venvyard help screen" width="98%">

Each command also has a page of its own, with every option that applies to it:

<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/help-command.png" alt="venvyard --help clone showing the command, what it does, the options that apply and worked examples" width="88%">
</details>

### Seeing what you have

| Command | Short | What it does |
|---|---|---|
| `--list [NAME ...]` | `-l` | Every environment: Python, packages, size, age, health |
| `--info NAME ...` | `-i` | The full record for an environment |
| `--packages NAME ...` | `-p` | What is installed, with versions |
| `--search PATTERN` | `-s` | By name, tag, description, or `--in-packages` |
| `--diff NAME NAME` | | Compare the packages in two environments |
| `--which [NAME]` | `-w` | Just the path, for scripts and IDE settings |
| `--pythons` | `-I` | Every Python interpreter on this machine (alias `--interpreters`) |
| `--stats` | | The whole yard at a glance |
| `--size [NAME ...]` | | Disk usage, ranked, with a total |

### Creating and reshaping

| Command | Short | What it does |
|---|---|---|
| `--create NAME ...` | `-c` | Create one or several |
| `--delete NAME ...` | `-d` | Delete one or several (asks first) |
| `--clone OLD[=NEW] ...` | `-C` | Rebuild clean from the package list |
| `--copy OLD[=NEW] ...` | `-K` | Duplicate byte for byte, paths rewritten |
| `--rename OLD[=NEW] ...` | `-R` | Rename and fix the paths inside |
| `--import PATH ...` | | Adopt an environment from elsewhere |
| `--scan [DIR ...]` | | Find environments living outside the yard |
| `--link [PATH ...]` | | Manage an environment where it is |
| `--unlink NAME ...` | | Forget a link and leave the files |
| `--rebuild NAME ...` | | Recreate in place with the same packages |
| `--prune` | | Find and remove what you stopped using |

### Using an environment

| Command | Short | What it does |
|---|---|---|
| `--activate [NAME]` | `-a` | Activate in the current shell |
| `--use [NAME]` | | Choose the environment for this folder |
| `--deactivate` | `-D` | Leave the active one |
| `--shell [NAME]` | `-S` | A subshell with it already active |
| `--run NAME CMD ...` | `-x` | Run a command in it without activating (alias `--exec`) |

### Packages

| Command | Short | What it does |
|---|---|---|
| `--install NAME PKG ...` | | pip install, inside that environment |
| `--uninstall NAME PKG ...` | | pip uninstall |
| `--freeze NAME ...` | `-f` | Write a requirements file |
| `--upgrade-pip [NAME ...]` | `-u` | Upgrade pip, setuptools and wheel |
| `--outdated NAME ...` | | What has a newer release on PyPI |
| `--export NAME ...` | | A portable bundle you can rebuild from |

### Labels, health and the tool itself

| Command | Short | What it does |
|---|---|---|
| `--describe NAME TEXT` | | Attach a note |
| `--tag` / `--untag NAME TAG ...` | | Free-form labels you can search on |
| `--doctor [NAME ...]` | | Check everything for problems |
| `--repair NAME ...` | | Fix stale paths (use after moving one by hand) |
| `--menu` | `-m` | The guided interactive menu |
| `--config [KEY [VALUE]]` | | Show or change settings |
| `--self-uninstall` | | Remove venvyard itself (also `venvyard uninstall`) |
| `--shell-init [SHELL]` | | Print the shell integration snippet for bash, zsh or fish |
| `--completion [SHELL]` | | Print a tab-completion script for bash, zsh or fish |
| `--help [COMMAND]` | `-h` | Help, optionally for one command |
| `--version` | `-V` | Version and where things live |

### Options

`--python/-P SPEC`, `--requirements/-r FILE`, `--with PKG...`, `--tag-with TAG...`,
`--desc TEXT`, `--system-site`, `--no-pip-upgrade`, `--without-pip`,
`--from-export FILE`, `--uv`, `--as NAME`, `--keep`, `--import-found`, `--link-found`, `--output/-o PATH`,
`--days N`, `--sort KEY`, `--in-packages`, `--pip`, `--all`, `--broken`,
`--yes/-y`, `--dry-run`, `--force`, `--json/-J`, `--quiet/-q`, `--verbose/-v`,
`--no-color`, `--theme NAME`, `--root DIR`, `--ascii`.

---

## Things worth knowing

### Names with spaces, and doing several at once

Quote anything with a space. Every command takes several names:

```bash
venvyard -c web api worker
venvyard -d old scratch "my space" --yes
```

Rename, clone and copy take `OLD=NEW` pairs, so you can do many in one go:

```bash
venvyard -R web=website api=backend
venvyard -R web website        # with exactly two names, it reads as OLD NEW
venvyard -C web                # no new name: one is generated, web-1
```

### `--copy` versus `--clone`

Both duplicate an environment; they differ in how.

- **`--copy`** copies the directory byte for byte, then rewrites every absolute
  path baked into it. Fast, exact, keeps editable installs, and keeps any
  existing mess.
- **`--clone`** builds a new environment and installs the same packages into it.
  Slower, but the result is clean and can target a *different* Python:
  `venvyard -C web=web312 --python 3.12`.

### Renaming actually works

A virtual environment has its own absolute path written into `pyvenv.cfg`, into
`bin/activate`, and into the shebang of every console script pip installed. That
is why moving one with `mv` breaks it, and why `pip` inside a renamed venv
suddenly reports "bad interpreter".

`--rename`, `--copy`, `--import` and `--repair` all rewrite those paths, quoted
correctly even when they contain spaces or brackets, so a renamed environment,
and the command-line tools installed inside it, keep working. If you move one by
hand, `--doctor` spots it and `--repair` fixes it. That includes environments
left broken by a rename in version 1.0.0.

A new name may not contain `$`, a backtick, a quote or a backslash, because a
shell would act on it when the environment is activated.

### How `--prune` knows what you use

It takes the newest of two things: the last time you used the environment
through venvyard, and the last time Python read its `pyvenv.cfg`, which happens
on every start, including from an editor or cron. Linux records that at most
once a day, which is plenty at this scale. On a disk mounted `noatime` it cannot
be seen, and `--prune` warns you.

### Asking for a Python you do not have

`--python 3.14` will never quietly hand you 3.11 instead. If the version you
asked for is not installed, venvyard refuses, tells you what you *do* have, and
prints the command to install what you asked for:

<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/python-missing.png" alt="venvyard refusing to create an environment with Python 3.14, listing the versions installed and the command to install 3.14" width="58%">

### It will not let you shoot yourself in the foot

- Nothing outside the yard can ever be deleted.
- Deleting an environment that is active in your current shell is refused unless
  you pass `--force`; renaming one warns you afterwards.
- Everything destructive asks first, and `--dry-run` shows you exactly what
  would happen. For `--install` and `--uninstall` it works before or after the
  environment name.
- A creation interrupted with Ctrl-C cleans up after itself rather than leaving
  a half-built environment behind.

### Output for scripts

`--json` gives machine-readable output for `--list`, `--info`, `--packages`,
`--search`, `--stats`, `--size`, `--scan`, `--doctor`, `--outdated`, `--diff`,
`--pythons` and `--version`. `--which` prints a bare path and nothing else:

```bash
cd "$(venvyard -w web)"
code --python "$(venvyard -w web --python)"

# every unhealthy environment, for a cron job or a CI check
venvyard --doctor --json | jq -r '.unhealthy | keys[]'

# adopt everything a scan turns up, reviewing it first
venvyard --scan --json | jq -r '.[].path'
```

Exit codes: `0` success, `1` failure, `2` bad command line, `3` needs the shell
integration, `130` interrupted. `--run` passes through whatever your command
returned.

### Settings

```bash
venvyard --config                       # show everything and where it lives
venvyard --config root ~/envs           # keep the yard somewhere else
venvyard --config theme ocean           # default, ocean, sunset, matrix, mono
venvyard --config autoname_style paren  # web(1) instead of web-1
```

| Key | Default | What it does |
|---|---|---|
| `root` | `~/PY_VENV` | Where the yard lives |
| `theme` | `default` | `default`, `ocean`, `sunset`, `matrix`, `mono` |
| `color` | `true` | Colour output at all |
| `autoname_style` | `dash` | `dash` gives `web-1`, `paren` gives `web(1)` |
| `confirm_destructive` | `true` | Ask before anything destructive |
| `default_python` | *(empty)* | Interpreter for new environments; empty means the one running venvyard |
| `with_pip_upgrade` | `true` | Upgrade pip right after creating |
| `list_show_size` | `true` | Include the size column in `--list` |
| `scan_roots` | `["~"]` | Where `--scan` looks by default |
| `scan_skip` | *(see `--config`)* | Directories `--scan` walks past |
| `prune_days` | `90` | Default age for `--prune` |

Per-command overrides: `--root DIR`, `--theme NAME`.

| Environment variable | Effect |
|---|---|
| `VENVYARD_HOME` | Use a different yard |
| `VENVYARD_THEME` | Use a different theme |
| `NO_COLOR` | Disable colour (honoured as standard) |
| `VENVYARD_FORCE_COLOR` | Keep colour even when output is piped |
| `VENVYARD_ASCII` | ASCII box drawing instead of Unicode |
| `VENVYARD_NO_CLEAR` | Stop the menu clearing the screen |

---

## Coming from somewhere else

Already have environments scattered across your projects? Link them as above, or
move them into the yard:

```bash
venvyard --scan ~/projects              # see what is out there
venvyard --import ~/projects/site/.venv # adopt one
venvyard --scan --import-found          # adopt everything it finds
```

Importing moves the environment into the yard and repairs its paths, so it works
from its new home. Pass `--keep` to copy instead of move.

---

## Tests

```bash
pip install pytest uv
pytest                      # everything
pytest -m "not slow"        # skip the tests that build real environments
```

To see which lines the tests run (CI fails if the total drops below 84%):

```bash
pip install coverage
coverage run -m pytest && coverage combine && coverage report
```

Unit tests cover names, path handling and the shell snippets. The tests in
`tests/e2e` run the real command against a fake home folder: real environments,
fake local packages (no network), real bash, zsh and fish, the installer and the
menu. Tests for a shell or uv are skipped when it is not installed.

Nothing in the suite can touch a real `~/PY_VENV`. How the pieces fit together
is described in [ARCHITECTURE.md](https://github.com/khavishauckaloo/venvyard/blob/main/ARCHITECTURE.md).

---

## Uninstalling

```bash
venvyard uninstall             # or: venvyard --self-uninstall
venvyard uninstall --dry-run   # see what would be removed first
```

It works out how venvyard was installed (`install.sh`, pipx, `uv tool` or pip),
asks before doing anything, and removes the program and its lines in your shell
startup files. Open a new terminal afterwards.

Your environments in `PY_VENV` are left exactly where they are. Delete them
yourself if you want them gone. (`--uninstall NAME PKG` is different: it removes
packages from an environment.)

<img src="https://raw.githubusercontent.com/khavishauckaloo/venvyard/main/docs/screenshots/self-uninstall.png" alt="venvyard uninstall --dry-run listing what would be removed" width="88%">

---

## Licence

**Copyright © 2026 Khavish Auckaloo**

I've released venvyard under the [MIT Licence](https://github.com/khavishauckaloo/venvyard/blob/main/LICENSE). Use it, change it,
build on it, including commercially. Just keep the `LICENSE` file in any copy.

If you build something with it, I'd love to hear about it —
[open an issue](https://github.com/khavishauckaloo/venvyard/issues).
