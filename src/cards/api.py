"""
API for the cards project
"""
from __future__ import annotations
from dataclasses import asdict
from dataclasses import dataclass
from dataclasses import field
from datetime import datetime, timezone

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
]


# In sort order: high cards are listed first. Later cards are the Later list; the others are the Sooner list.
PRIORITIES = ("high", "normal", "later")
STATES = ("todo", "in prog", "parked", "done")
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
    # Set by a handoff: the owner was asked to act. Starting or finishing the card, or giving it another owner,
    # clears it. None means unchanged (in update_card), or not known (a web app without handoff).
    waiting_on_owner: bool | None = field(default=None, compare=False)
    # The latest handoff: {"by": {"name": ..., "email": ...}, "at": ISO time, "note": ...}, or None.
    handoff: dict | None = field(default=None, compare=False)

    @classmethod
    def from_dict(cls, d):
        d = dict(d)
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
        return card

    @property
    def later(self) -> bool:
        """On the Later list."""
        return self.priority == "later"

    def to_dict(self):
        return asdict(self)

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


class MissingNote(CardsException):
    """A handoff needs a note saying what the new owner is asked to do."""


class CardsDB:
    def __init__(self, db_path):
        self._db_path = db_path
        self._db = DB(db_path, ".cards_db")

    def add_card(self, card: Card) -> int:
        """Add a card, return the id of card."""
        if not card.summary:
            raise MissingSummary
        if card.owner is None:
            card.owner = ""
        card_id = self._db.create(card.to_dict())
        self._db.update(card_id, {"id": card_id})
        return card_id

    def get_card(self, card_id: int) -> Card:
        """Return a card with a matching id."""
        db_item = self._db.read(card_id)
        if db_item is not None:
            return Card.from_dict(db_item)
        else:
            raise InvalidCardId(card_id)

    def list_cards(self, owner=None, state=None, search=None, waiting=False):
        """Return a list of cards, optionally only those matching search text (see Card.matches), or only those
        waiting on their owner (handed over)."""
        state = OLD_STATES.get(state, state)
        return [
            card
            for card in (Card.from_dict(t) for t in self._db.read_all())
            if (owner is None or card.owner == owner)
            and (state is None or card.state == state)
            and (not search or card.matches(search))
            and (not waiting or card.waiting_on_owner)
        ]

    def count(self) -> int:
        """Return the number of cards in db."""
        return self._db.count()

    def update_card(self, card_id: int, card_mods: Card) -> None:
        """Update a card with modifications.

        Starting or finishing a card, or giving it another owner, clears its handoff marker (waiting_on_owner)."""
        mods = card_mods.to_dict()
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
                "details": f"{card.details}\n\n{line}" if card.details else line,
            },
        )
        return self.get_card(card_id)

    def start(self, card_id: int):
        """Set a card state to 'in prog'."""
        self.update_card(card_id, Card(state="in prog"))

    def park(self, card_id: int):
        """Set a card state to 'parked'."""
        self.update_card(card_id, Card(state="parked"))

    pause = park  # the old name, before 3.3

    def finish(self, card_id: int):
        """Set a card state to 'done'."""
        self.update_card(card_id, Card(state="done"))

    def later(self, card_id: int):
        """Move a card to the Later list (priority later)."""
        self.update_card(card_id, Card(state=None, priority="later"))

    def sooner(self, card_id: int):
        """Move a card back to the Sooner list (priority normal)."""
        self.update_card(card_id, Card(state=None, priority="normal"))

    def delete_card(self, card_id: int) -> None:
        """Remove a card from db with given card_id."""
        try:
            self._db.delete(card_id)
        except KeyError as exc:
            raise InvalidCardId(card_id) from exc

    def delete_all(self) -> None:
        """Remove all cards from db."""
        self._db.delete_all()

    def close(self):
        self._db.close()

    def path(self):
        return self._db_path
