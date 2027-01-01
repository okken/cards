"""The local SQLite file, and importing the TinyDB file that cards used before 3.6."""
import json

import pytest

import cards
from cards import Card


def write_tinydb(path, items):
    """A TinyDB file as cards before 3.6 wrote it: cards by number, as strings, in the "_default" table."""
    path.mkdir(parents=True, exist_ok=True)
    (path / ".cards_db.json").write_text(json.dumps({"_default": items}))


def test_cards_are_kept_between_runs(tmp_path):
    db = cards.CardsDB(tmp_path)
    db.add_card(Card("first", owner="brian", depends_on=[]))
    db.add_card(Card("second", details="some notes", depends_on=[1]))
    db.close()

    db = cards.CardsDB(tmp_path)
    assert db.count() == 2
    assert db.get_card(1) == Card("first", owner="brian", depends_on=[])
    assert db.get_card(2).depends_on == [1]
    assert db.get_card(2).details == "some notes"
    db.close()


def test_the_file(tmp_path):
    db = cards.CardsDB(tmp_path / "new" / "dir")
    db.add_card(Card("x"))
    db.close()
    assert (tmp_path / "new" / "dir" / ".cards_db.sqlite").is_file()


def test_numbers_continue_after_the_highest(tmp_path):
    db = cards.CardsDB(tmp_path)
    for summary in "abc":
        db.add_card(Card(summary))
    db.delete_card(2)
    assert db.add_card(Card("d")) == 4
    db.close()


def test_import_tinydb(tmp_path):
    write_tinydb(
        tmp_path,
        {
            "1": {"summary": "old", "owner": "", "state": "blocked", "details": "", "priority": None, "id": 1},
            # Before 3.2, the Later list was a flag; before 3.4 there were no dependencies.
            "3": {"summary": "later", "owner": "okken", "state": "todo", "later": True, "id": 3},
            "4": {
                "summary": "handed over",
                "owner": "me",
                "state": "parked",
                "details": "why",
                "priority": "high",
                "id": 4,
                "project": None,
                "depends_on": [1],
                "waiting_on_owner": True,
                "handoff": {"by": {"name": "Claude", "email": None}, "at": "2026-12-27T10:00:00Z", "note": "A or B?"},
            },
        },
    )
    db = cards.CardsDB(tmp_path)
    assert db.count() == 3
    assert [c.id for c in db.list_cards()] == [1, 3, 4]
    assert db.get_card(1).state == "parked"
    assert db.get_card(3).later and db.get_card(3).owner == "okken"
    card = db.get_card(4)
    assert card.handoff["note"] == "A or B?"
    assert card.waiting_on_owner
    assert card.depends_on == [1]
    assert card.waiting_on == [1]
    assert db.add_card(Card("new")) == 5
    db.close()


def test_import_happens_once_and_keeps_the_old_file(tmp_path):
    write_tinydb(tmp_path, {"1": {"summary": "a", "owner": "", "state": "todo", "id": 1}})
    old_text = (tmp_path / ".cards_db.json").read_text()
    db = cards.CardsDB(tmp_path)
    db.delete_card(1)
    db.close()

    db = cards.CardsDB(tmp_path)
    assert db.count() == 0
    db.close()
    assert (tmp_path / ".cards_db.json").read_text() == old_text


@pytest.mark.parametrize("text", ["", "{}", '{"_default": {}}'])
def test_import_empty_tinydb(tmp_path, text):
    (tmp_path / ".cards_db.json").write_text(text)
    db = cards.CardsDB(tmp_path)
    assert db.count() == 0
    assert db.add_card(Card("x")) == 1
    db.close()


def test_broken_tinydb_file_is_not_imported(tmp_path):
    (tmp_path / ".cards_db.json").write_text('{"_default": {"1": ')
    with pytest.raises(ValueError, match="Can't read the cards in"):
        cards.CardsDB(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == [".cards_db.json"]
