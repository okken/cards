"""The local SQLite file, and importing the TinyDB file that cards used before 3.6."""
import json
import threading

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


# Several processes (people and agents) using the same file at once. Each thread has its own CardsDB, with its own
# connection to the file, as separate processes would.


def run_together(n, func):
    """Run func(i) in n threads at once; return the results in order, or raise the first error."""
    barrier = threading.Barrier(n)
    results = [None] * n
    errors = []

    def run(i):
        try:
            barrier.wait()
            results[i] = func(i)
        except Exception as exc:  # noqa: BLE001 - passed on to the test
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        raise errors[0]
    return results


def test_claims_at_once_get_different_cards(tmp_path):
    db = cards.CardsDB(tmp_path)
    for n in range(8):
        db.add_card(Card(f"task {n}"))

    def claim(i):
        agent = cards.CardsDB(tmp_path)
        try:
            card = agent.claim_next(f"agent{i}")
            return card.id if card else None
        finally:
            agent.close()

    claimed = run_together(8, claim)
    assert sorted(claimed) == list(range(1, 9))
    assert {c.owner for c in db.list_cards()} == {f"agent{i}" for i in range(8)}
    db.close()


def test_changes_at_once_are_all_kept(tmp_path):
    db = cards.CardsDB(tmp_path)
    db.add_card(Card("shared"))
    fields = [Card(owner="brian", state=None), Card(priority="high", state=None), Card(details="notes", state=None)]

    def change(i):
        other = cards.CardsDB(tmp_path)
        try:
            for _ in range(20):
                other.update_card(1, Card(**{k: v for k, v in fields[i].to_dict().items() if v is not None}))
                other.add_card(Card(f"from {i}"))
        finally:
            other.close()

    run_together(3, change)
    card = db.get_card(1)
    assert (card.owner, card.priority, card.details) == ("brian", "high", "notes")
    assert db.count() == 61
    assert sorted(c.id for c in db.list_cards()) == list(range(1, 62))
    db.close()


def test_a_failed_change_leaves_nothing_behind(tmp_path):
    db = cards.CardsDB(tmp_path)
    db.add_card(Card("a"))
    with pytest.raises(RuntimeError), db._db.transaction():
        db._db.update(1, {"summary": "changed"})
        raise RuntimeError
    assert db.get_card(1).summary == "a"
    db.close()


def test_imports_at_once_import_once(tmp_path):
    write_tinydb(tmp_path, {str(n): {"summary": f"old {n}", "owner": "", "state": "todo", "id": n} for n in range(1, 4)})

    def open_and_count(i):
        db = cards.CardsDB(tmp_path)
        try:
            return db.count()
        finally:
            db.close()

    assert run_together(4, open_and_count) == [3, 3, 3, 3]
    assert sorted(p.name for p in tmp_path.iterdir()) == [".cards_db.json", ".cards_db.sqlite"]


def test_appends_at_once_are_all_kept(tmp_path):
    """Reading the details and writing them back is one transaction, so no note is lost."""
    db = cards.CardsDB(tmp_path)
    db.add_card(Card("shared"))

    def append(i):
        other = cards.CardsDB(tmp_path)
        try:
            for n in range(10):
                other.append_details(1, f"note {i}.{n}")
        finally:
            other.close()

    run_together(4, append)
    notes = db.get_card(1).details.split("\n\n")
    assert sorted(notes) == sorted(f"note {i}.{n}" for i in range(4) for n in range(10))
    db.close()


def test_unknown_stored_fields_are_ignored(tmp_path):
    """A hand edit, or a file written by a newer cards, may have fields this version doesn't know."""
    db = cards.CardsDB(tmp_path)
    db.add_card(Card("old"))
    db._db.update(1, {"colour": "blue"})
    assert db.get_card(1).summary == "old"
    assert [c.summary for c in db.list_cards()] == ["old"]
    db.close()


def test_the_id_is_the_rows(tmp_path):
    db = cards.CardsDB(tmp_path)
    assert db.add_card(Card("one")) == 1
    assert db.add_card(Card("two")) == 2
    assert "id" not in Card("x").stored_dict()
    assert db.get_card(2).id == 2
    db.close()
