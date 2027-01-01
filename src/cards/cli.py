"""Command Line Interface (CLI) for cards project."""
import os
import re
import sys
import pathlib
from contextlib import contextmanager
from datetime import datetime
from enum import Enum
from typing import List, Optional

import cards
from cards import agent_guide, terminal
from cards.cliparser import App, Context, Option
from cards.output import OUTPUT, card_to_json, emit, fail, interactive, printable, use_json
from cards.remote import OwnerNotFound, RemoteCardsDB, RemoteError
from cards.table import Table

app = App()


class Priority(str, Enum):
    high = "high"
    normal = "normal"
    later = "later"


PRIORITY_HELP = "high, normal or later. High cards are listed first; later cards are on the Later list."
LATER_HELP = "Same as -P later: put the card on the Later list."
DEPENDS_ON_HELP = "Cards that must be done first, like 3,4."
UPDATE_DEPENDS_ON_HELP = "Replace the cards that must be done first, like 3,4. none clears them."
JSON_OPTION = Option(
    False, "--json", envvar="CARDS_JSON", help="Print JSON, for scripts and agents. CARDS_JSON=1 turns it on."
)


def priority_value(priority: Optional[Priority], later: bool) -> Optional[str]:
    """The priority from -P and --later (which is -P later), or None if neither was given."""
    if later:
        if priority not in (None, Priority.later):
            fail("usage", f"--later is the same as -P later, so it can't go with -P {priority.value}.")
        return Priority.later.value
    return priority.value if priority else None


def dependency_numbers(values: Optional[List[str]]) -> Optional[List[int]]:
    """--depends-on values as card numbers, from "3,4", "3 4", "#3" or the option repeated.
    None if it wasn't used; [] for "none" (or ""), which clears them."""
    if not values:
        return None
    words = [word for value in values for word in re.split(r"[\s,]+", value) if word]
    if words in ([], ["none"]):
        return []
    numbers = []
    for word in words:
        number = word.removeprefix("#")
        if not re.fullmatch(r"[0-9]{1,9}", number) or int(number) == 0:
            fail("usage", f"--depends-on takes card numbers, like 3,4 (or none), not {word!r}.")
        numbers.append(int(number))
    return numbers


def read_text_file(path: str) -> str:
    """The text of a file, or of stdin for "-", without trailing newlines."""
    try:
        text = sys.stdin.read() if path == "-" else pathlib.Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        fail("error", f"Can't read {path}: {exc.strerror}")
    except UnicodeDecodeError:
        fail("error", f"Can't read {path}: it isn't UTF-8 text.")
    return text.rstrip("\n")


def only_one(**options):
    """Fail (as a usage error) if more than one of the given options was used."""
    used = [name for name, value in options.items() if value not in (None, False)]
    if len(used) > 1:
        fail("usage", f"Use only one of {', '.join(used)}.")


def no_editor(flag: str, instead: str):
    """Fail if nobody is there to use the editor."""
    if not interactive():
        fail("error", f"{flag} opens your $EDITOR, which needs a terminal. Use {instead} instead.")


def emit_card(db, card_id: int):
    """Print a card as stored, as {"card": card}."""
    emit({"card": card_to_json(db.get_card(card_id))})


@app.command()
def version(json_out: bool = JSON_OPTION):
    """Return version of cards application"""
    use_json(json_out)
    if OUTPUT.json:
        emit({"version": cards.__version__})
    else:
        print(cards.__version__)


@app.command()
def add(
    summary: List[str],
    owner: str = Option(None, "-o", "--owner"),
    project: Optional[str] = Option(
        None, "-p", "--project", help="A project's name (web app only). Defaults to CARDS_PROJECT."
    ),
    later: bool = Option(False, "-l", "--later", help=LATER_HELP),
    priority: Optional[Priority] = Option(None, "-P", "--priority", help=PRIORITY_HELP),
    with_details: bool = Option(
        False, "-d", "--details", help="Write the card's details in your $EDITOR."
    ),
    details_text: Optional[str] = Option(None, "--details-text", help="The card's details."),
    details_file: Optional[str] = Option(
        None, "--details-file", help="Read the card's details from a file, or from stdin with -."
    ),
    depends_on: Optional[List[str]] = Option(None, "--depends-on", help=DEPENDS_ON_HELP),
    json_out: bool = JSON_OPTION,
):
    """Add a card to db."""
    use_json(json_out)
    summary_str = " ".join(summary) if summary else None
    priority_str = priority_value(priority, later)
    dependencies = dependency_numbers(depends_on)
    only_one(**{"-d": with_details, "--details-text": details_text, "--details-file": details_file})
    details = details_text or None
    if details_file is not None:
        details = read_text_file(details_file) or None
    if with_details:
        no_editor("-d", "--details-text or --details-file")
        # None if the editor is closed without saving; editors usually add a trailing newline
        details = (terminal.edit("") or "").rstrip("\n") or None
    with cards_db(project) as db:
        card_id = with_owner_check(
            owner,
            lambda owner: db.add_card(
                cards.Card(
                    summary_str,
                    owner,
                    state="todo",
                    details=details,
                    priority=priority_str if priority_str != Priority.normal.value else None,
                    depends_on=dependencies,
                )
            ),
        )
        if OUTPUT.json:
            emit_card(db, card_id)
        else:
            print(f"Added card {card_id}.")


@app.command()
def delete(
    card_id: int,
    yes: bool = Option(False, "-y", "--yes", help="Delete without asking first."),
    json_out: bool = JSON_OPTION,
):
    """Remove card in db with given id (asks first)."""
    use_json(json_out)
    with cards_db() as db:
        card = db.get_card(card_id)
        if not yes:
            if not interactive():
                fail("error", f"Add -y to delete card {card_id} without being asked.")
            if not terminal.confirm(f"Delete card {card_id}: {card.summary}?"):
                print("Not deleted.")
                return
        db.delete_card(card_id)
        if OUTPUT.json:
            emit({"deleted": card_id})


# `cards list` options, shared with plain `cards` (which lists too).
OWNER_OPTION = Option(None, "-o", "--owner")
STATE_OPTION = Option(
    "open",
    "-s",
    "--state",
    help="open (everything but done), all, todo, in prog, parked or done.",
)
LATER_OPTION = Option(False, "-l", "--later", help="Show the Later list (same as -P later).")
LIST_PRIORITY_OPTION = Option(
    None, "-P", "--priority", help="Only cards with this priority: high, normal or later (the Later list)."
)
ALL_LISTS_OPTION = Option(False, "-a", "--all", help="Show both the Sooner and Later lists.")
WAITING_OPTION = Option(
    False, "-w", "--waiting", help="Only cards handed to their owner and waiting on them (see cards handoff)."
)
LIST_PROJECT_OPTION = Option(
    None,
    "-p",
    "--project",
    help="A project's name, or all (web app only). Defaults to CARDS_PROJECT.",
)


@app.command("list")
def list_cards(
    owner: Optional[str] = OWNER_OPTION,
    state: str = STATE_OPTION,
    later: bool = LATER_OPTION,
    all_lists: bool = ALL_LISTS_OPTION,
    project: Optional[str] = LIST_PROJECT_OPTION,
    priority: Optional[Priority] = LIST_PRIORITY_OPTION,
    waiting: bool = WAITING_OPTION,
    json_out: bool = JSON_OPTION,
):
    """
    List open cards (use -s all to include done ones) on the Sooner list (or --later, or --all).
    """
    use_json(json_out)
    if state not in ("open", "all", *cards.STATES, *cards.api.OLD_STATES):
        fail("usage", f"--state must be open, all, todo, in prog, parked or done, not {state!r}.")
    wanted = priority_value(priority, later)
    with cards_db(project) as db:
        db_state = None if state in ("open", "all") else state
        matching = with_owner_check(
            owner, lambda owner: db.list_cards(owner=owner, state=db_state, waiting=waiting)
        )
        if state == "open":
            matching = [t for t in matching if t.state != "done"]
        if wanted:
            the_cards = [t for t in matching if (t.priority or Priority.normal.value) == wanted]
        elif all_lists:
            the_cards = matching
        else:
            the_cards = [t for t in matching if not t.later]
        the_cards = sorted(the_cards, key=cards.Card.sort_key)
        if OUTPUT.json:
            shown = {t.id for t in the_cards}
            later_count = sum(1 for t in matching if t.later and t.id not in shown)
            emit_cards(db, the_cards, later_count)
            return
        print_cards(db, the_cards, show_list=all_lists, show_handoff=waiting)
        parked = sum(1 for t in matching if t.later)
        if not (wanted or all_lists) and parked:
            print(f"{parked} more on the Later list: cards list --later\n")


@app.command()
def search(
    text: List[str],
    project: Optional[str] = LIST_PROJECT_OPTION,
    json_out: bool = JSON_OPTION,
):
    """Find cards with every word of TEXT in their summary or details, in any state, on either list."""
    use_json(json_out)
    with cards_db(project) as db:
        found = sorted(db.list_cards(search=" ".join(text)), key=cards.Card.sort_key)
        if OUTPUT.json:
            emit_cards(db, found, later_count=0)
        elif found:
            print_cards(db, found, show_list=True)
        else:
            print("No matching cards.")


@app.command()
def waiting(
    owner: Optional[str] = Option(
        None, "-o", "--owner", help="Whose cards. Defaults to me with the web app, and to everyone locally."
    ),
    project: Optional[str] = Option(
        None, "-p", "--project", help="A project's name (web app only). Defaults to all projects."
    ),
    json_out: bool = JSON_OPTION,
):
    """Cards handed to you (or -o OWNER) that are waiting on you, in every project, on both lists."""
    use_json(json_out)
    remote = bool(os.getenv("CARDS_URL", ""))
    if remote:
        owner = owner or "me"
        project = project or "all"
    with cards_db(project) as db:
        found = with_owner_check(owner, lambda owner: db.list_cards(owner=owner, waiting=True))
        found = sorted([t for t in found if t.state != "done"], key=cards.Card.sort_key)
        if OUTPUT.json:
            emit_cards(db, found, later_count=0)
        elif found:
            # One owner's cards (yours, by default, with the web app) need no owner column.
            print_cards(
                db, found, show_list=any(t.later for t in found), show_handoff=True, show_owner=owner is None
            )
        else:
            print("Nothing is waiting on you." if owner in (None, "me") else f"Nothing is waiting on {owner}.")


def emit_cards(db, the_cards, later_count):
    """Print a list of cards as JSON. project is the listed project's name, or None for all projects or local."""
    emit(
        {
            "project": getattr(db, "listed_project", None),
            "cards": [card_to_json(t) for t in the_cards],
            "later_count": later_count,
        }
    )


def print_cards(db, the_cards, show_list=False, show_handoff=False, show_owner=True):
    """A table of cards. The priority and owner columns only show when some card has one.

    With show_list (cards from both lists), later cards are marked in a list column; otherwise they're all on the
    same list, and "later" is left out of the priority column. With show_handoff, who handed each card over and
    the start of their note are shown too. show_owner=False leaves the owner column out, as when they're all one
    owner's."""
    shown_priorities = [t.priority if t.priority != "later" else "" for t in the_cards]
    show_priority = any(shown_priorities)
    show_owner = show_owner and any(t.owner for t in the_cards)
    show_waiting = any(t.waiting_on for t in the_cards)
    listed_project = getattr(db, "listed_project", None)
    all_projects = isinstance(db, RemoteCardsDB) and listed_project is None
    if listed_project:
        print(f"Project: {printable(listed_project)}")
    table = Table()
    table.add_column("ID")
    table.add_column("state")
    if show_priority:
        table.add_column("priority")
    if show_owner:
        table.add_column("owner")
    if all_projects:
        table.add_column("project")
    if show_list:
        table.add_column("list")
    if show_waiting:
        table.add_column("waiting on")
    if show_handoff:
        table.add_column("from")
        table.add_column("note", no_wrap=True, max_width=30)
    table.add_column("summary")
    for t, shown_priority in zip(the_cards, shown_priorities):
        owner = [t.owner or ""] if show_owner else []
        summary = f"{t.summary} *" if t.details else t.summary
        extra = [t.project or ""] if all_projects else []
        if show_list:
            extra.append("later" if t.later else "sooner")
        if show_waiting:
            extra.append(", ".join(str(n) for n in t.waiting_on or []))
        if show_handoff:
            extra.extend([handoff_by(t.handoff), short_note(t.handoff)])
        priority = [shown_priority] if show_priority else []
        table.add_row(str(t.id), t.state, *priority, *owner, *extra, summary)
    print(table.render())
    if any(t.details for t in the_cards):
        print("* has details: cards details ID\n")


@app.command("next")
def next_cmd(
    claim: bool = Option(
        False, "--claim", help="Start the card and make it yours, in one step. Safe for several agents at once."
    ),
    owner: Optional[str] = Option(
        None,
        "-o",
        "--owner",
        help="Local database only: who is picking up. Their cards count too, and --claim makes them the owner.",
    ),
    later: bool = Option(False, "-l", "--later", help="Pick from the Later list."),
    all_lists: bool = Option(False, "-a", "--all", help="Pick from both the Sooner and Later lists."),
    project: Optional[str] = LIST_PROJECT_OPTION,
    json_out: bool = JSON_OPTION,
):
    """
    Show the card to pick up next: the top to-do card that's yours or no one's and isn't waiting on other cards.
    """
    use_json(json_out)
    only_one(**{"--later": later, "--all": all_lists})
    card_list = "later" if later else "all" if all_lists else "sooner"
    with cards_db(project) as db:
        web_app = isinstance(db, RemoteCardsDB)
        if web_app and owner is not None:
            fail(
                "usage",
                "-o is for the local database. With the web app, next is for you (the API key's member),"
                " and --claim makes you the owner.",
            )
        if claim and not web_app and not owner:
            fail("usage", "--claim on the local database needs -o NAME, the card's new owner.")
        card = db.claim_next(owner or "", card_list) if claim else db.next_card(owner or "", card_list)
        if OUTPUT.json:
            emit({"card": card_to_json(card) if card else None})
        elif card is None:
            print("Nothing to pick up: no to-do cards that are yours or no one's and aren't waiting on others.")
        elif claim:
            print(f"Claimed card {card.id}: {printable(card.summary)}")
        else:
            print(f"{card.id}: {printable(card.summary)}")
            print("Take it with: cards next --claim" + ("" if web_app else " -o NAME"))


def handoff_by(handoff) -> str:
    """Who made a handoff, by name (or email)."""
    by = (handoff or {}).get("by") or {}
    return by.get("name") or by.get("email") or ""


def short_note(handoff, width=40) -> str:
    """The first line of a handoff's note, cut to width."""
    lines = ((handoff or {}).get("note") or "").strip().splitlines()
    note = lines[0] if lines else ""
    return note if len(note) <= width else note[: width - 3].rstrip() + "..."


@app.command()
def update(
    card_id: int,
    owner: str = Option(None, "-o", "--owner"),
    summary: List[str] = Option(None, "-s", "--summary"),
    project: Optional[str] = Option(
        None, "-p", "--project", help="Move the card to this project (web app only)."
    ),
    priority: Optional[Priority] = Option(None, "-P", "--priority", help=PRIORITY_HELP),
    later: bool = Option(False, "-l", "--later", help=LATER_HELP),
    state: Optional[str] = Option(None, "--state", help="todo, in prog, parked or done."),
    depends_on: Optional[List[str]] = Option(None, "--depends-on", help=UPDATE_DEPENDS_ON_HELP),
    json_out: bool = JSON_OPTION,
):
    """Modify a card in db with given id with new info."""
    use_json(json_out)
    summary_str = " ".join(summary) if summary else None
    dependencies = dependency_numbers(depends_on)
    if state is not None:
        state = cards.api.OLD_STATES.get(state, state)
        if state not in cards.STATES:
            fail("usage", f"--state must be todo, in prog, parked or done, not {state!r}.")
    priority_str = priority_value(priority, later)
    with cards_db(project) as db:
        with_owner_check(
            owner,
            lambda owner: db.update_card(
                card_id,
                cards.Card(
                    summary_str,
                    owner,
                    state=state,
                    project=project,
                    priority=priority_str,
                    depends_on=dependencies,
                ),
            ),
        )
        if OUTPUT.json:
            emit_card(db, card_id)


def change_card(card_id: int, json_out: bool, change):
    """Run change(db, card_id), then print the card as JSON if asked."""
    use_json(json_out)
    with cards_db() as db:
        change(db, card_id)
        if OUTPUT.json:
            emit_card(db, card_id)


@app.command()
def start(card_id: int, json_out: bool = JSON_OPTION):
    """Set a card state to 'in prog'."""
    change_card(card_id, json_out, lambda db, i: db.start(i))


@app.command()
def park(card_id: int, json_out: bool = JSON_OPTION):
    """Set a card state to 'parked'."""
    change_card(card_id, json_out, lambda db, i: db.park(i))


# Old names for park: block before 3.1, pause before 3.3. Hidden, so they don't clutter --help.
app.command("block", hidden=True)(park)
app.command("pause", hidden=True)(park)


@app.command()
def handoff(
    card_id: int,
    to: Optional[str] = Option(None, "--to", help="Who to hand the card to: a team member, or me. Required."),
    message: Optional[str] = Option(
        None, "-m", "--message", help="What they're asked to do: a question, a decision, a review."
    ),
    message_file: Optional[str] = Option(
        None, "--message-file", help="Read the message from a file, or from stdin with -."
    ),
    todo: bool = Option(False, "--todo", help="Hand it over as todo instead of parked."),
    json_out: bool = JSON_OPTION,
):
    """Hand a card to someone with a note: they own it, it's parked, and it shows under cards waiting for them.

    Starting or finishing the card, or giving it another owner, takes it off their waiting list.
    """
    use_json(json_out)
    if not (to or "").strip():
        fail("usage", "Say who to hand the card to: --to OWNER (or --to me).")
    only_one(**{"-m": message, "--message-file": message_file})
    note = message
    if message_file is not None:
        note = read_text_file(message_file)
    if not (note or "").strip():
        fail("usage", "A handoff needs a note: -m TEXT or --message-file PATH.")
    state = "todo" if todo else "parked"
    with cards_db() as db:
        card = with_owner_check(to, lambda to: db.handoff(card_id, to, note, state=state))
        if OUTPUT.json:
            emit({"card": card_to_json(card)})
        else:
            print(f"Handed card {card_id} to {printable(card.owner)}.")


@app.command()
def details(
    card_id: int,
    edit: bool = Option(False, "-e", "--edit", help="Edit the details in your $EDITOR."),
    set_text: Optional[str] = Option(None, "--set", help="Replace the details with this text."),
    set_file: Optional[str] = Option(
        None, "--set-file", help="Replace the details with a file's text, or stdin's with -."
    ),
    append: Optional[str] = Option(
        None, "--append", help="Add this text to the end of the details, after a blank line."
    ),
    json_out: bool = JSON_OPTION,
):
    """Show a card's details (or change them with --set, --set-file, --append or --edit)."""
    use_json(json_out)
    only_one(**{"--edit": edit, "--set": set_text, "--set-file": set_file, "--append": append})
    if edit:
        no_editor("--edit", "--set, --set-file or --append")
    new_details = set_text
    if set_file is not None:
        new_details = read_text_file(set_file)
    with cards_db() as db:
        card = db.get_card(card_id)
        if append is not None:
            db.append_details(card_id, append)
            if OUTPUT.json:
                emit_card(db, card_id)
            return
        if edit:
            edited = terminal.edit(card.details or "")
            if edited is None:
                print("No changes.")
                return
            # editors usually add a trailing newline
            new_details = edited.rstrip("\n")
        if new_details is not None:
            db.update_card(card_id, cards.Card(details=new_details, state=None))
            if OUTPUT.json:
                emit_card(db, card_id)
            return
        comments = db.list_comments(card_id) if isinstance(db, RemoteCardsDB) else []
        if OUTPUT.json:
            emit(
                {
                    "card": {
                        **card_to_json(card),
                        "comments": [
                            {
                                "author": c["author"]["name"] if c.get("author") else None,
                                "created_at": c["created_at"],
                                "text": c["text"],
                            }
                            for c in comments
                        ],
                    }
                }
            )
            return
        # Card text can come from teammates and their agents, so it's printed through printable().
        print(f"{card.id}: {printable(card.summary)}")
        print()
        if card.depends_on:
            print("Depends on:")
            for number in card.depends_on:
                print(f"  {printable(dependency_line(db, number))}")
            print()
        print(printable(card.details) if card.details else "(no details)")
        if card.handoff:
            print()
            by = printable(handoff_by(card.handoff) or "someone")
            when = local_time(card.handoff["at"]) if card.handoff.get("at") else ""
            if card.waiting_on_owner:
                print(f"Waiting on {printable(card.owner or 'its owner')}: handed over by {by}, {when}:")
            else:
                print(f"Last handoff, by {by}, {when}:")
            for line in (card.handoff.get("note") or "").splitlines():
                print(f"    {printable(line)}")
        if comments:
            print()
            print("Comments:")
            for c in comments:
                author = c["author"]["name"] if c.get("author") else "Someone"
                print()
                print(f"  {printable(author)}, {local_time(c['created_at'])}:")
                for line in c["text"].splitlines():
                    print(f"    {printable(line)}")


def dependency_line(db, number: int) -> str:
    """A card that another depends on, as "3: summary (state)"."""
    try:
        dependency = db.get_card(number)
    except cards.InvalidCardId:
        return f"{number}: (can't be read)"
    return f"{number}: {dependency.summary} ({dependency.state})"


@app.command()
def comment(card_id: int, text: List[str], json_out: bool = JSON_OPTION):
    """Add a comment to a card (web app only)."""
    use_json(json_out)
    with cards_db() as db:
        require_web_app(db, "comments")
        db.add_comment(card_id, " ".join(text))
        if OUTPUT.json:
            emit_card(db, card_id)


@app.command()
def finish(
    card_id: int,
    remove_links: bool = Option(
        False, "--remove-links", help="If it's still waiting on cards that aren't done, stop depending on them."
    ),
    json_out: bool = JSON_OPTION,
):
    """Set a card state to 'done'."""
    change_card(card_id, json_out, lambda db, i: db.finish(i, remove_links=remove_links))


@app.command("later")
def later_cmd(card_id: int, json_out: bool = JSON_OPTION):
    """Move a card to the Later list (same as: cards update ID -P later)."""
    change_card(card_id, json_out, lambda db, i: db.later(i))


@app.command()
def sooner(card_id: int, json_out: bool = JSON_OPTION):
    """Move a card back to the Sooner list (same as: cards update ID -P normal)."""
    change_card(card_id, json_out, lambda db, i: db.sooner(i))


projects_app = App(help="List the team's projects, or add one (web app only).")
app.add_app(projects_app, name="projects")


@projects_app.callback()
def projects(ctx: Context, json_out: bool = JSON_OPTION):
    """List the team's projects (web app only)."""
    use_json(json_out)
    if ctx.invoked_subcommand is not None:
        return
    with cards_db() as db:
        require_web_app(db)
        if OUTPUT.json:
            emit({"projects": db.list_projects()})
            return
        current = os.getenv("CARDS_PROJECT", "")
        table = Table()
        table.add_column("project")
        table.add_column("open cards", justify="right")
        table.add_column("")
        for p in db.list_projects():
            notes = []
            if p["is_default"]:
                notes.append("default")
            if current and p["name"].lower() == current.lower():
                notes.append("CARDS_PROJECT")
            table.add_row(p["name"], str(p["open_cards"]), ", ".join(notes))
        print(table.render())


@projects_app.command("add")
def projects_add(name: List[str], json_out: bool = JSON_OPTION):
    """Add a project to the team."""
    use_json(json_out)
    with cards_db() as db:
        require_web_app(db)
        db.add_project(" ".join(name))
        if OUTPUT.json:
            emit({"project": {"name": " ".join(name)}})


@app.command("agent-guide")
def agent_guide_cmd(
    write: Optional[pathlib.Path] = Option(
        None,
        "-w",
        "--write",
        help="Put the guide in this file, such as AGENTS.md or CLAUDE.md, instead of printing it. "
        "An earlier guide in the file is replaced; otherwise it's added at the end.",
    ),
    agent: Optional[str] = Option(
        None, "--agent", help="The owner name cards are handed back to the agent as, if it has one."
    ),
    developer: str = Option(
        "me", "--developer", help="Who the agent hands cards to. Defaults to me, the API key's owner."
    ),
    json_out: bool = JSON_OPTION,
):
    """Print a section for AGENTS.md that teaches coding agents to use cards."""
    use_json(json_out)
    text = agent_guide.guide_text(agent=agent, developer=developer)
    if write is None:
        if OUTPUT.json:
            emit({"guide": text})
        else:
            print(text, end="")
        return
    try:
        action = agent_guide.write_guide(write, text)
    except agent_guide.BrokenSection as exc:
        fail("error", str(exc))
    except OSError as exc:
        fail("error", f"Can't write {write}: {exc.strerror}")
    if OUTPUT.json:
        emit({"path": str(write), "action": action})
    else:
        done = {"created": "Created", "replaced": "Updated the cards section in", "appended": "Added the cards section to"}
        print(f"{done[action]} {write}.")


@app.command()
def config(json_out: bool = JSON_OPTION):
    """List the path to the Cards db."""
    use_json(json_out)
    with cards_db() as db:
        if not OUTPUT.json:
            print(db.path())
        elif isinstance(db, RemoteCardsDB):
            emit({"backend": "web", "url": db.url, "team": db.team, "project": db.project})
        else:
            emit({"backend": "local", "path": str(db.path())})


@app.command()
def count(json_out: bool = JSON_OPTION):
    """Return number of cards in db."""
    use_json(json_out)
    with cards_db() as db:
        if OUTPUT.json:
            emit({"count": db.count()})
        else:
            print(db.count())


@app.command()
def mcp():
    """Run an MCP server on stdin and stdout, for agents that use tools instead of the CLI."""
    from cards.mcp_server import MCPServer

    MCPServer().serve()


@app.callback()
def main(
    ctx: Context,
    owner: Optional[str] = OWNER_OPTION,
    state: str = STATE_OPTION,
    later: bool = LATER_OPTION,
    all_lists: bool = ALL_LISTS_OPTION,
    project: Optional[str] = LIST_PROJECT_OPTION,
    priority: Optional[Priority] = LIST_PRIORITY_OPTION,
    waiting: bool = WAITING_OPTION,
    json_out: bool = JSON_OPTION,
):
    """
    Cards is a small command line task tracking application.

    On its own, `cards` lists cards, and takes the same options as `cards list`.
    With --json (or CARDS_JSON=1), every command prints JSON, and errors go to stderr as JSON.
    """
    OUTPUT.json = json_out  # --json here (or CARDS_JSON) holds for the command too
    if ctx.invoked_subcommand is None:
        list_cards(
            owner=owner, state=state, later=later, all_lists=all_lists, project=project, priority=priority,
            waiting=waiting, json_out=json_out,
        )
        return
    given = sorted(ctx.given - {"json_out"})
    if given:
        fail("usage", f"put options after the command: cards {ctx.invoked_subcommand} [OPTIONS]")


def get_path():
    db_path_env = os.getenv("CARDS_DB_DIR", "")
    if db_path_env:
        db_path = pathlib.Path(db_path_env)
    else:
        db_path = pathlib.Path.home() / "cards_db"
    return db_path


class ConfigError(cards.CardsException):
    """The environment doesn't say which database to use, or asks for something it can't do."""


def db_from_env(project=None):
    """The web app's API if CARDS_URL is set, otherwise the local database. The MCP server uses it too.

    `project` (from -p) overrides CARDS_PROJECT; projects only exist in the web app.
    Raises ConfigError if the environment is incomplete.
    """
    url = os.getenv("CARDS_URL", "")
    if not url:
        if project:
            raise ConfigError("projects need the web app (set CARDS_URL).")
        try:
            return cards.CardsDB(get_path())
        except ValueError as exc:  # an old TinyDB file that can't be imported
            raise ConfigError(str(exc)) from exc
    team = os.getenv("CARDS_TEAM", "")
    api_key = os.getenv("CARDS_API_KEY", "")
    if not (team and api_key):
        raise ConfigError("CARDS_URL is set, so CARDS_TEAM and CARDS_API_KEY are needed too.")
    try:
        return RemoteCardsDB(url, team, api_key, project=project or os.getenv("CARDS_PROJECT") or None)
    except ValueError as exc:  # a CARDS_URL that isn't https://
        raise ConfigError(str(exc)) from exc


def open_db(project=None):
    """db_from_env, failing with an error message and exit code if the environment is incomplete."""
    try:
        return db_from_env(project)
    except ConfigError as exc:
        fail("error", str(exc))


def local_time(iso: str) -> str:
    """An API timestamp (UTC) as local time, to the minute."""
    # Python 3.10's fromisoformat doesn't accept the "Z" (UTC) suffix the API uses.
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M")


def require_web_app(db, feature="projects"):
    if not isinstance(db, RemoteCardsDB):
        fail("error", f"{feature} need the web app (set CARDS_URL).")


@contextmanager
def cards_db(project=None):
    """The database, turning its errors into an error message and exit code."""
    db = open_db(project)
    try:
        yield db
    except cards.InvalidCardId as exc:
        card_id = exc.args[0] if exc.args else None
        fail("card_not_found", f"Invalid card id {card_id}", card_id=card_id)
    except OwnerNotFound as exc:
        owner_not_found(exc)
    except cards.MissingSummary:
        fail("error", "A card needs a summary.")
    except cards.InvalidDependency as exc:
        fail("error", str(exc))
    except cards.StillWaiting as exc:
        fail("error", f"{exc} To do that and finish it: cards finish {exc.card_id} --remove-links")
    except cards.MissingNote:
        fail("usage", "A handoff needs a note: -m TEXT or --message-file PATH.")
    except RemoteError as exc:
        fail(exc.code, str(exc))
    finally:
        db.close()


def owner_not_found(exc):
    """Fail with the web app's suggestions for who was meant."""
    suggestions = [{"email": email, "name": name} for email, name in exc.suggestions]
    if not OUTPUT.json and suggestions:
        print(f"Error: {printable(exc.message)}")
        print("Did you mean:")
        for s in suggestions:
            print(printable(f"  {s['name']} ({s['email']})"))
        raise SystemExit(6)
    fail("owner_not_found", exc.message, owner=exc.owner, suggestions=suggestions)


def with_owner_check(owner, func):
    """Call func(owner). If the web app doesn't recognize the owner, and someone is there to answer, ask which
    team member was meant (from its suggestions), and call func again with them. Otherwise OwnerNotFound
    goes on to cards_db, which fails with the suggestions."""
    try:
        return func(owner)
    except OwnerNotFound as exc:
        if not (interactive() and exc.suggestions):
            raise
        return func(pick_owner(exc))


def pick_owner(exc):
    """Ask which suggested team member was meant; return their email."""
    if len(exc.suggestions) == 1:
        email, name = exc.suggestions[0]
        if terminal.confirm(printable(f"'{exc.owner}' isn't a team member. Did you mean {name} ({email})?")):
            return email
        raise SystemExit(1)
    print(printable(exc.message))
    for number, (email, name) in enumerate(exc.suggestions, start=1):
        print(printable(f"  {number}: {name} ({email})"))
    choice = terminal.prompt_int("Which one? (0 to cancel)", default=0)
    if 1 <= choice <= len(exc.suggestions):
        return exc.suggestions[choice - 1][0]
    raise SystemExit(1)


if __name__ == "__main__":
    app()
