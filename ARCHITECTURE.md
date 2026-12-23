# Architecture

venvyard is one Python package with no dependencies. A command line, a menu and
a shell function all lead to the same engine.

```mermaid
flowchart TD
    SH["shell function<br/>(--activate, --deactivate)"] --> CLI
    CLI["cli.py<br/>parse the command line"] --> ACT["actions.py<br/>one function per command"]
    MENU["menu.py<br/>guided menu"] --> ACT
    ACT --> CORE["core.py<br/>Yard and Venv"]
    CORE --> FS[("the yard<br/>~/PY_VENV")]
    FS -. "symlinks" .-> PROJ[("project .venv folders")]
    CORE --> TOOLS["python -m venv, pip, uv"]
    REG["registry.py<br/>every command and option"] --> CLI
    REG --> HELP["helptext.py<br/>--help screens"]
    REG --> COMP["shellint.py<br/>completion and shell snippets"]
```

## Modules

| File | Job |
|---|---|
| `registry.py` | The one list of commands. The parser, help and completion are built from it |
| `cli.py` | Turns arguments into a command, names and options |
| `actions.py` | What each command prints and asks |
| `core.py` | Everything that touches environments |
| `menu.py` | The menu, which calls the same actions |
| `selfremove.py` | Uninstalling venvyard itself |
| `shellint.py` | Shell functions and tab completion |
| `config.py` | Settings |
| `colors.py` | Tables, colour and spinners |

## The yard is the registry

There is no database. An environment is managed if it is a folder in the yard,
or a symlink in the yard that points at one. A small `.venvyard.json` inside
each holds its labels and dates.

## Activation

A program cannot change the shell that started it. The shell function runs
`venvyard --_shell-eval`, which prints the commands to run, and the shell
evaluates them.

## Moving an environment

```mermaid
flowchart LR
    M["rename, copy,<br/>import, repair"] --> A["activate scripts:<br/>set the path, quoted"]
    M --> S["#! lines: new path,<br/>/bin/sh launcher if it has a space"]
    M --> O["other text files: replace<br/>whole paths only"]
```

Binary files are left alone.

## Rebuild

```mermaid
flowchart LR
    L[list packages] --> K[move the old one aside] --> N[create at the same path] --> I[install]
    I -->|success| D[delete the old one]
    I -->|failure or Ctrl-C| R[put the old one back]
```

The new environment is built at the final path, so nothing needs rewriting.

## Safety rules

- Only folders that are environments, or have venvyard metadata, are acted on.
- A linked environment is never deleted, only its link.
- Destructive commands ask first.
- New names cannot contain anything a shell would execute.
- A `.venvyard` file can only name an environment already in the yard.

## Release

Pushing a `v*` tag runs `.github/workflows/release.yml`: all tests, then the
build, then publishing to PyPI.
