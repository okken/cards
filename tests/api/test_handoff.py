"""
CardsDB.handoff: hand a local card to someone with a note, which marks it as waiting on them.
"""
import pytest
from cards import Card, MissingNote


def test_handoff_sets_owner_state_and_marker(cards_db):
    i = cards_db.add_card(Card("pick an auth provider", owner="claude", state="in prog"))
    card = cards_db.handoff(i, "brian", "Which one, A or B?")
    assert (card.owner, card.state, card.waiting_on_owner) == ("brian", "parked", True)
    assert card.handoff["by"] == {"name": "claude", "email": None}
    assert card.handoff["note"] == "Which one, A or B?"
    assert card.handoff["at"].endswith("Z")


def test_handoff_adds_the_note_to_details(cards_db):
    i = cards_db.add_card(Card("x", details="Some background."))
    card = cards_db.handoff(i, "brian", "Which one?")
    date = card.handoff["at"][:10]
    assert card.details == f"Some background.\n\nHandoff to brian ({date}): Which one?"


def test_handoff_without_details_or_owner(cards_db):
    i = cards_db.add_card(Card("x"))
    card = cards_db.handoff(i, "brian", "Which one?", state="todo")
    assert card.details.startswith("Handoff to brian (")
    assert card.state == "todo"
    assert card.handoff["by"] is None


def test_handoff_needs_a_note(cards_db):
    i = cards_db.add_card(Card("x"))
    with pytest.raises(MissingNote):
        cards_db.handoff(i, "brian", "  ")
    assert not cards_db.get_card(i).waiting_on_owner


def test_handoff_state_must_be_parked_or_todo(cards_db):
    i = cards_db.add_card(Card("x"))
    with pytest.raises(ValueError):
        cards_db.handoff(i, "brian", "hi", state="done")


@pytest.mark.parametrize("change", ["start", "finish"])
def test_start_and_finish_clear_the_marker(cards_db, change):
    i = cards_db.add_card(Card("x"))
    cards_db.handoff(i, "brian", "hi")
    getattr(cards_db, change)(i)
    card = cards_db.get_card(i)
    assert card.waiting_on_owner is False
    assert card.handoff["note"] == "hi"  # the last handoff is kept


def test_another_owner_clears_the_marker(cards_db):
    i = cards_db.add_card(Card("x"))
    cards_db.handoff(i, "brian", "hi")
    cards_db.update_card(i, Card(owner="anna", state=None))
    assert cards_db.get_card(i).waiting_on_owner is False


def test_edits_and_park_leave_the_marker(cards_db):
    i = cards_db.add_card(Card("x"))
    cards_db.handoff(i, "brian", "hi")
    cards_db.update_card(i, Card(summary="y", owner="brian", details="more", state=None))
    cards_db.park(i)
    cards_db.later(i)
    assert cards_db.get_card(i).waiting_on_owner is True


def test_list_waiting(cards_db):
    a = cards_db.add_card(Card("handed over"))
    cards_db.add_card(Card("just parked", owner="brian", state="parked"))
    cards_db.handoff(a, "brian", "hi")
    assert [c.summary for c in cards_db.list_cards(waiting=True)] == ["handed over"]
    assert [c.summary for c in cards_db.list_cards(owner="brian", waiting=True)] == ["handed over"]
    assert cards_db.list_cards(owner="anna", waiting=True) == []


def test_old_cards_have_no_marker(cards_db):
    i = cards_db.add_card(Card("x"))
    card = cards_db.get_card(i)
    assert not card.waiting_on_owner
    assert card.handoff is None
