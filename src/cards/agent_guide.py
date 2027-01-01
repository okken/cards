"""The text `cards agent-guide` prints: an AGENTS.md section that teaches a coding agent to use cards."""
from __future__ import annotations

import pathlib
import shlex
from typing import Optional

START = "<!-- cards agent-guide: start -->"
END = "<!-- cards agent-guide: end -->"

_GUIDE = """\
{start}
## Tracking work with Cards

This project's tasks are in [Cards](https://github.com/okken/cards), a to-do list shared
between you and the developer. They read it in the web app or on their phone; you use the
`cards` command.

### Rules

- Always add `--json`, or set `CARDS_JSON=1`. Results are JSON on stdout. Errors are JSON
  on stderr, `{{"error": {{"code": ..., "message": ...}}}}`, and the exit code says what failed.
- Never wait for input. Without a terminal, cards doesn't prompt: `delete` needs `-y`, and
  details go in with `--details-text`, `--details-file` (`-` for stdin), `details N --set`
  or `details N --append`. Don't use `-d` or `--edit`, which open an editor.
- Card numbers are in `.card.id`. Commands that change a card print the card as it is
  afterward, so you never need to guess a number.

### At the start of a session

1. See what is waiting on you: `{waiting}`.
   These are cards handed to you. The developer's answer is the handoff note, in
   `.handoff.note` of each card.
2. Read a card before acting on it: `cards details N --json`.
3. Take a card back by starting it: `cards start N --json`. That clears its "waiting" mark.
4. Then look at the rest of the open work: `cards list --json`.

### While you work

| To | Run |
|----|-----|
| Add a card | `cards add SUMMARY --details-text "..." --json` (then read `.card.id`) |
| Start, park or finish one | `cards start N --json`, `cards park N --json`, `cards finish N --json` |
| Add notes to a card | `cards details N --append "..." --json` |
| Comment (web app only) | `cards comment N "..." --json` |
| Find a card | `cards search WORDS --json` |
| Change summary, owner or priority | `cards update N -s "..." -o OWNER -P high --json` |

Start a card before you work on it, and finish it when the work is done and checked.

### When you need the developer, hand off; don't stop silently

If you need a decision, an answer, access, or a review, hand the card to the developer with
a note, then go on with other work or end the session:

    cards handoff N --to {developer} -m "Which auth provider, A or B? Details in PR 41." --json

Write the note so it can be answered without your context: what you need, the choices,
and where to look. Use `--todo` instead of the default (parked) when the card is ready for
them to pick up, such as a review.

Never end a session with a card left in progress and no word about it. Finish it, or hand
it off with a note saying where you stopped.

If `cards handoff` isn't there (cards older than 3.5.0), park the card instead and leave
the note with `cards comment N "..."` (web app) or `cards details N --append "..."` (local).
Without `cards waiting` either, start a session with `{mine}` instead.

### Exit codes

0 worked, 1 other error, 2 bad options, 3 no such card, 4 API key or team not accepted,
5 web app unreachable, 6 owner didn't match one team member. On 6 the error lists
`suggestions`; use one of them, don't guess.
{end}
"""


def guide_text(agent: Optional[str] = None, developer: str = "me") -> str:
    """The guide, with its start and end markers.

    agent is the owner name the agent's cards are handed back to. Without it, the guide
    lists what's waiting on the owner of the API key, which is who hand-backs go to when
    the agent shares the developer's key. developer is who the agent hands cards to; "me" is
    the owner of the API key, so an agent with its own key needs the developer's name.
    """
    waiting = f"cards waiting -o {_quote(agent)} --json" if agent else "cards waiting --json"
    mine = f"cards list -o {_quote(agent or 'me')} --json"
    return _GUIDE.format(start=START, end=END, waiting=waiting, mine=mine, developer=_quote(developer))


def _quote(name: str) -> str:
    """name as one word in a shell command, quoted only if it needs it, so the agent can copy the command as is."""
    return shlex.quote(name)


class BrokenSection(Exception):
    """The file has a start marker without an end marker, or the other way round."""


def write_guide(path: pathlib.Path, text: str) -> str:
    """Put the guide in a file, and return what happened: "created", "replaced" or "appended".

    An earlier guide (between the markers) is replaced, so running this again after an
    upgrade updates the section and leaves the rest of the file alone. Otherwise the guide
    goes at the end, after a blank line.
    """
    if not path.exists():
        path.write_text(text, encoding="utf-8")
        return "created"
    old = path.read_text(encoding="utf-8")
    start, end = old.find(START), old.find(END)
    if start == -1 and end == -1:
        if not old.strip():
            new = text
        else:
            new = old.rstrip("\n") + "\n\n" + text
        path.write_text(new, encoding="utf-8")
        return "appended"
    if start == -1 or end == -1 or end < start:
        raise BrokenSection(f"{path} has a broken cards section: it needs both {START} and {END}, in that order.")
    after = old[end + len(END):]
    if after.startswith("\n"):
        after = after[1:]
    path.write_text(old[:start] + text + after, encoding="utf-8")
    return "replaced"
