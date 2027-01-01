"""
API for the cards project
"""
from __future__ import annotations
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from functools import wraps

from .db import DB

__all__ = [
    "Card",
    "PRIORITIES",
    "STATES",
    "CardsDB",
    "CardsException",
    "MissingSummary",
    "MissingNote",
    "InvalidCardId",
    "InvalidDependency",
    "StillWaiting",
]


# In sort order: high cards are listed first. Later cards are the Later list; the others are the Sooner list.
PRIORITIES = ("high", "normal", "later")
STATES = ("todo", "in prog", "parked", "done")
# Which list `cards next` picks from: the Sooner list (the default), the Later list, or both.
NEXT_LISTS = ("sooner", "later", "all")
# The states a card can be handed over in (see CardsDB.handoff).
HANDOFF_STATES = ("parked", "todo")
# "parked" was called "blocked" before 3.1, and "paused" before 3.3; local databases may still have them.
OLD_STATES = {"blocked": "parked", "paused": "parked"}


@dataclass
class Card:
    summary: str | None = None
    owner: str | None = None
    state: str | None = "todo"
    details: str | None = None  # None means no details
    priority: str | None = None  # "high" or "later" (on the Later list); None means normal
    id: int | None = field(default=None, compare=False)
    # The project's name (web app only); None means unchanged, or the default project for a new card
    project: str | None = field(default=None, compare=False)
    # The numbers of the cards that must be done first. None means unchanged (or none, for a new card);
    # [] clears them.
    depends_on: list[int] | None = field(default=None, compare=False)
    # The ones among depends_on that aren't done yet, while this card isn't done itself. Worked out when a card is
    # read (by CardsDB, or by the web app), never stored.
    waiting_on: list[int] | None = field(default=None, compare=False)
    # Set by a handoff: the owner was asked to act. Starting or finishing the card, or giving it another owner,
    # clears it. None means unchanged (in update_card), or not known (a web app without handoff).
    waiting_on_owner: bool | None = field(default=None, compare=False)
    # The latest handoff: {"by": {"name": ..., "email": ...}, "at": ISO time, "note": ...}, or None.
    handoff: dict | None = field(default=None, compare=False)

    @classmethod
    def from_dict(cls, d):
        # Only the fields Card has: a hand edit, or a file written by a newer cards, may have others.
        known = {f.name for f in fields(cls)}
        d = {k: v for k, v in d.items() if k in known or k == "later"}
        # Before 3.2 the Later list was a separate `later` flag, and there was a "low" priority (now normal).
        # Setting a priority clears the old flag (see CardsDB.update_card).
        old_later = d.pop("later", None)
        card = Card(**d)
        if not card.details:
            card.details = None  # cleared details are stored as ""
        card.state = OLD_STATES.get(card.state, card.state)
        if old_later:
            card.priority = "later"
        if card.priority in ("normal", "low"):
            card.priority = None  # set back to normal is stored as "normal"
        if card.depends_on is None:
            card.depends_on = []  # cards stored before 3.4.0 have none
        return card

    @property
    def later(self) -> bool:
        """On the Later list."""
        return self.priority == "later"

    def to_dict(self):
        return asdict(self)

    def stored_dict(self):
        """What goes in the local database: everything but waiting_on, which is worked out on reading, and id,
        which is the row's."""
        d = self.to_dict()
        del d["waiting_on"]
        del d["id"]
        return d

    def matches(self, text):
        """Every word of text is in the summary or details (ignoring case), or is this card's id.
        The web app's search works the same way."""
        words = (self.summary or "").lower() + "\n" + (self.details or "").lower()
        return all(word.lower() in words or word == str(self.id) for word in text.split())

    def sort_key(self):
        """Highest priority first, then by id."""
        return PRIORITIES.index(self.priority or "normal"), self.id or 0


class CardsException(Exception):
    pass


class MissingSummary(CardsException):
    pass


class InvalidCardId(CardsException):
    pass


class InvalidDependency(CardsException):
    """A card can't depend on these cards: one doesn't exist, it's the card itself, or it would make a circle.
    The message says which, in the web app's words."""


class StillWaiting(CardsException):
    """The web app won't finish a card that's still waiting on open cards, unless the links to them are removed.
    The message says which, in the web app's words."""

    def __init__(self, message: str, card_id: int | None = None):
        super().__init__(message)
        self.card_id = card_id


class MissingNote(CardsException):
    """A handoff needs a note saying what the new owner is asked to do."""


def append_note(details: str | None, text: str) -> str:
    """details with text added at the end, after a blank line."""
    return f"{details}\n\n{text}" if details else text


def _atomic(method):
    """Run a CardsDB method as one transaction, so other processes using the same file can't change the cards
    between its steps (like picking the next card and claiming it)."""

    @wraps(method)
    def in_transaction(self, *args, **kwargs):
        with self._db.transaction():
            return method(self, *args, **kwargs)

    return in_transaction


class CardsDB:
    def __init__(self, db_path):
        self._db_path = db_path
        self._db = DB(db_path, ".cards_db")

    @_atomic
    def add_card(self, card: Card) -> int:
        """Add a card, return the id of card."""
        if not card.summary:
            raise MissingSummary
        if card.owner is None:
            card.owner = ""
        card.depends_on = self._check_dependencies(card.depends_on or [])
        return self._db.create(card.stored_dict())  # the new row's number is the card's id

    def get_card(self, card_id: int) -> Card:
        """Return a card with a matching id."""
        db_item = self._db.read(card_id)
        if db_item is None:
            raise InvalidCardId(card_id)
        card = Card.from_dict(db_item)
        self._set_waiting_on([card], {n: self._db.read(n) for n in card.depends_on})
        return card

    def list_cards(self, owner=None, state=None, search=None, waiting=False):
        """Return a list of cards, optionally only those matching search text (see Card.matches), or only those
        waiting on their owner (handed over)."""
        state = OLD_STATES.get(state, state)
        everything = [Card.from_dict(t) for t in self._db.read_all()]
        self._set_waiting_on(everything, {card.id: card.to_dict() for card in everything})
        return [
            card
            for card in everything
            if (owner is None or card.owner == owner)
            and (state is None or card.state == state)
            and (not search or card.matches(search))
            and (not waiting or card.waiting_on_owner)
        ]

    def count(self) -> int:
        """Return the number of cards in db."""
        return self._db.count()

    def next_card(self, owner: str = "", card_list: str = "sooner") -> Card | None:
        """The card to pick up next, or None: the first to-do card owned by no one or by owner that isn't waiting
        on unfinished cards, highest priority first, then by id. card_list is "sooner", "later" or "all".
        The web app picks the same way."""
        candidates = [
            card
            for card in self.list_cards(state="todo")
            if (not card.owner or card.owner == owner) and not card.waiting_on and _on_list(card, card_list)
        ]
        return min(candidates, key=Card.sort_key, default=None)

    @_atomic
    def claim_next(self, owner: str, card_list: str = "sooner") -> Card | None:
        """Start the next card (see next_card) and make owner its owner, in one step; return it, or None.

        It's one transaction, so when several processes claim at once, each gets a different card."""
        card = self.next_card(owner, card_list)
        if card is None:
            return None
        self.update_card(card.id, Card(owner=owner, state="in prog"))
        return self.get_card(card.id)

    @_atomic
    def update_card(self, card_id: int, card_mods: Card) -> None:
        """Update a card with modifications.

        Starting or finishing a card, or giving it another owner, clears its handoff marker (waiting_on_owner)."""
        if card_mods.depends_on is not None:
            if self._db.read(card_id) is None:
                raise InvalidCardId(card_id)
            card_mods.depends_on = self._check_dependencies(card_mods.depends_on, card_id)
        mods = card_mods.stored_dict()
        if mods["waiting_on_owner"] is None and self._clears_marker(card_id, card_mods):
            mods["waiting_on_owner"] = False
        try:
            self._db.update(card_id, mods)
            if card_mods.priority is not None:
                self._db.update(card_id, {"later": False})  # the pre-3.2 flag, see Card.from_dict
        except KeyError as exc:
            raise InvalidCardId(card_id) from exc

    def _clears_marker(self, card_id: int, card_mods: Card) -> bool:
        if card_mods.state in ("in prog", "done"):
            return True
        if card_mods.owner is None:
            return False
        item = self._db.read(card_id)
        return item is not None and card_mods.owner != (item.get("owner") or "")

    @_atomic
    def handoff(self, card_id: int, to: str, note: str, state: str = "parked") -> Card:
        """Hand a card to `to` with a note: they own it, it's parked (or todo), and it's marked as waiting on them.

        Local cards have no comments, so the note is also added to the end of the details. The handoff is recorded
        as made by the card's owner before it (local cards have no signed-in user). Returns the card."""
        if not (note or "").strip():
            raise MissingNote
        if state not in HANDOFF_STATES:
            raise ValueError(f"state must be one of {HANDOFF_STATES}, not {state!r}")
        card = self.get_card(card_id)
        now = datetime.now(timezone.utc)
        line = f"Handoff to {to} ({now:%Y-%m-%d}): {note}"
        self._db.update(
            card_id,
            {
                "owner": to,
                "state": state,
                "waiting_on_owner": True,
                "handoff": {
                    "by": {"name": card.owner, "email": None} if card.owner else None,
                    "at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "note": note,
                },
                "details": append_note(card.details, line),
            },
        )
        return self.get_card(card_id)

    @_atomic
    def append_details(self, card_id: int, text: str) -> None:
        """Add text to the end of a card's details, after a blank line.

        Reading the details and writing them back is one transaction, so when two processes append at once, both
        notes are kept."""
        card = self.get_card(card_id)
        self._db.update(card_id, {"details": append_note(card.details, text)})

    def start(self, card_id: int):
        """Set a card state to 'in prog'."""
        self.update_card(card_id, Card(state="in prog"))

    def park(self, card_id: int):
        """Set a card state to 'parked'."""
        self.update_card(card_id, Card(state="parked"))

    pause = park  # the old name, before 3.3

    @_atomic
    def finish(self, card_id: int, remove_links: bool = False):
        """Set a card state to 'done'. With remove_links, it no longer depends on the cards it was still waiting
        on."""
        if remove_links:
            card = self.get_card(card_id)
            if card.waiting_on:
                kept = [n for n in card.depends_on if n not in card.waiting_on]
                self.update_card(card_id, Card(state=None, depends_on=kept))
        self.update_card(card_id, Card(state="done"))

    def later(self, card_id: int):
        """Move a card to the Later list (priority later)."""
        self.update_card(card_id, Card(state=None, priority="later"))

    def sooner(self, card_id: int):
        """Move a card back to the Sooner list (priority normal)."""
        self.update_card(card_id, Card(state=None, priority="normal"))

    @_atomic
    def delete_card(self, card_id: int) -> None:
        """Remove a card from db with given card_id."""
        try:
            self._db.delete(card_id)
        except KeyError as exc:
            raise InvalidCardId(card_id) from exc
        # A deleted local card is gone for good, so cards that depended on it no longer do.
        for item in self._db.read_all():
            if card_id in (item.get("depends_on") or []):
                self._db.update(item["id"], {"depends_on": [n for n in item["depends_on"] if n != card_id]})

    def _check_dependencies(self, numbers: list[int], card_id: int | None = None) -> list[int]:
        """The numbers, sorted and without repeats, once checked: every card exists, and card_id (None for a new
        card) doesn't depend on itself, directly or through other cards. The messages match the web app's."""
        numbers = sorted(set(numbers))
        for number in numbers:
            if self._db.read(number) is None:
                raise InvalidDependency(f"There's no card {number}.")
        if card_id is not None:
            for number in numbers:
                if number == card_id:
                    raise InvalidDependency("A card can't depend on itself.")
                if self._depends_on(number, card_id):
                    raise InvalidDependency(
                        f"Card {number} already depends on this card, directly or through other cards."
                    )
        return numbers

    def _depends_on(self, card_id: int, target: int) -> bool:
        """Whether card card_id depends on card target, directly or through other cards."""
        seen: set[int] = set()
        current = {card_id}
        while current:
            if target in current:
                return True
            seen |= current
            current = {
                n for i in current if (item := self._db.read(i)) for n in (item.get("depends_on") or [])
            } - seen
        return False

    @staticmethod
    def _set_waiting_on(the_cards: list[Card], items: dict) -> None:
        """Fill in each card's waiting_on, from items: stored cards (dicts, or None if gone) by number."""
        for card in the_cards:
            if card.state == "done":
                card.waiting_on = []
                continue
            states = {n: OLD_STATES.get(items[n]["state"], items[n]["state"]) for n in card.depends_on if items.get(n)}
            card.waiting_on = [n for n in card.depends_on if n in states and states[n] != "done"]

    def delete_all(self) -> None:
        """Remove all cards from db."""
        self._db.delete_all()

    def close(self):
        self._db.close()

    def path(self):
        return self._db_path


def _on_list(card: Card, card_list: str) -> bool:
    """Whether a card is on card_list: "sooner", "later" or "all" (both)."""
    return card_list == "all" or card.later == (card_list == "later")
