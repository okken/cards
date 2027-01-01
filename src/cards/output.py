"""Output for scripts and agents: JSON, exit codes, and whether anyone is there to answer a prompt."""
from __future__ import annotations

import json
import os
import sys
import unicodedata
from typing import NoReturn

from .api import Card

# Error codes and their exit codes. Bad options already exit 2 (see cliparser), so "usage" matches it.
EXIT_CODES = {
    "error": 1,
    "usage": 2,
    "card_not_found": 3,
    "not_allowed": 4,
    "unreachable": 5,
    "owner_not_found": 6,
}


class _Output:
    """Whether this command prints JSON. The main callback resets it on every run."""

    json = False


OUTPUT = _Output()


def use_json(flag: bool) -> None:
    """Turn JSON output on for this run if a command's --json (or CARDS_JSON) asks for it."""
    if flag:
        OUTPUT.json = True


def interactive() -> bool:
    """Is someone there to answer a prompt? Only when both stdin and stdout are terminals and --json isn't set.

    CARDS_INTERACTIVE=1 or 0 overrides the terminal check (tests use it), but never turns prompts on with --json.
    """
    if OUTPUT.json:
        return False
    forced = os.getenv("CARDS_INTERACTIVE", "")
    if forced:
        return forced not in ("0", "false", "no")
    return sys.stdin.isatty() and sys.stdout.isatty()


def card_to_json(card: Card) -> dict:
    """A card as the stable JSON object. Fields may be added later, but none renamed or removed."""
    return {
        "id": card.id,
        "summary": card.summary,
        "state": card.state,
        "owner": card.owner or None,
        "priority": card.priority or "normal",
        "list": "later" if card.later else "sooner",
        "project": card.project,
        "details": card.details or None,
        "depends_on": card.depends_on or [],
        "waiting_on": card.waiting_on or [],
        "waiting_on_owner": bool(card.waiting_on_owner),
        "handoff": card.handoff or None,
    }


def printable(text: str, keep: str = "\n\t") -> str:
    """text with its control characters, other than those in keep, shown as "\ufffd".

    Summaries, notes and comments can come from teammates and their agents through the web app. Printed as they
    are, an escape sequence in one could recolor the terminal, move the cursor to hide lines, or change the window
    title. Only control characters (Unicode category Cc) are replaced, not everything str.isprintable() rejects,
    which would also break emoji made with zero-width joiners. JSON output needs none of this: json.dumps escapes
    control characters."""
    return "".join("\ufffd" if unicodedata.category(ch) == "Cc" and ch not in keep else ch for ch in text)


def emit(data) -> None:
    """Print one JSON document on stdout."""
    print(json.dumps(data))


def fail(code: str, message: str, **extra) -> NoReturn:
    """Report an error and exit with its exit code.

    Plain mode prints "Error: message" (on stdout, as before 3.4.0). JSON mode prints
    {"error": {"code": ..., "message": ..., **extra}} on stderr and nothing on stdout.
    """
    if OUTPUT.json:
        print(json.dumps({"error": {"code": code, "message": message, **extra}}), file=sys.stderr)
    else:
        print(f"Error: {printable(message)}")
    raise SystemExit(EXIT_CODES[code])
