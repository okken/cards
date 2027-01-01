"""Asking someone at the terminal: yes-or-no questions, numbers, and their $EDITOR (click did this before 3.6)."""
from __future__ import annotations

import os
import shlex
import subprocess
import sys
import tempfile


def _answer(prompt: str) -> str:
    """A line typed after prompt, without its newline. Stops the command (exit 1) at the end of input."""
    print(prompt, end="", flush=True)
    line = sys.stdin.readline()
    if not line:
        print()
        print("Aborted!", file=sys.stderr)
        raise SystemExit(1)
    return line.rstrip("\r\n")


def confirm(question: str) -> bool:
    """Ask a yes-or-no question; no unless they answer y or yes."""
    while True:
        answer = _answer(f"{question} [y/N]: ").strip().lower()
        if answer in ("y", "yes"):
            return True
        if answer in ("", "n", "no"):
            return False
        print("Error: invalid input")


def prompt_int(question: str, default: int) -> int:
    """Ask for a whole number, with a default for an empty answer."""
    while True:
        answer = _answer(f"{question} [{default}]: ").strip()
        if not answer:
            return default
        try:
            return int(answer)
        except ValueError:
            print(f"Error: {answer!r} is not a valid integer.")


def editor_command() -> list[str]:
    """$VISUAL or $EDITOR (which may have options, like "code --wait"), or a usual editor for the system."""
    editor = os.getenv("VISUAL") or os.getenv("EDITOR")
    if editor:
        if os.name == "nt":  # keep backslashes in paths, and take off the quotes around one with spaces
            return [word.strip('"') for word in shlex.split(editor, posix=False)]
        return shlex.split(editor)
    return ["notepad"] if os.name == "nt" else ["vi"]


def edit(text: str) -> str | None:
    """Open text in the editor; return what was saved, or None if the file wasn't saved."""
    fd, name = tempfile.mkstemp(suffix=".txt", text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        before = os.stat(name).st_mtime_ns
        command = editor_command()
        try:
            result = subprocess.run([*command, name], check=False)
        except OSError as exc:
            print(f"Error: {command[0]}: Editing failed: {exc.strerror}")
            raise SystemExit(1) from None
        if result.returncode != 0:
            print(f"Error: {command[0]}: Editing failed")
            raise SystemExit(1)
        if os.stat(name).st_mtime_ns == before:
            return None
        with open(name, encoding="utf-8") as f:
            return f.read()
    finally:
        os.unlink(name)
