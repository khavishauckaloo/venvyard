"""Run venvyard inside the test process, answering its prompts from a list.

Faster than driving a terminal, and a wrong menu number fails with the
transcript instead of hanging.  The pty tests in test_shells.py still cover
the real terminal.
"""
import builtins
import sys

from venvyard import cli


def use(box, monkeypatch):
    for key, value in box.env.items():
        monkeypatch.setenv(key, value)
    # tests/conftest.py points XDG_* at its own folder; drop those so that this
    # process and box.vy() read and write the same config and state files
    for key in ("VIRTUAL_ENV", "VENVYARD_SHELL",
                "XDG_CONFIG_HOME", "XDG_STATE_HOME"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(box.base)


def run(box, monkeypatch, capsys, args, answers=(), tty=True):
    """Return (exit code, everything printed).  Every answer must be used."""
    use(box, monkeypatch)
    pending = list(answers)

    def fake_input(prompt=""):
        print(prompt, end="")
        if not pending:
            raise EOFError
        answer = pending.pop(0)
        print(answer)
        return answer

    monkeypatch.setattr(builtins, "input", fake_input)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: tty, raising=False)
    code = cli.main([str(a) for a in args])
    out, err = capsys.readouterr()
    text = out + err
    assert not pending, f"unused answers {pending}\n{text}"
    return code, text
