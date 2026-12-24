"""
next_card and claim_next: the card to pick up next, and starting it and owning it in one step.
"""
import pytest
from cards import Card


@pytest.fixture
def db(cards_db):
    return cards_db


def test_next_is_the_first_todo_card(db):
    db.add_card(Card("one"))
    db.add_card(Card("two"))
    assert db.next_card().summary == "one"


def test_high_priority_first(db):
    db.add_card(Card("normal"))
    db.add_card(Card("high", priority="high"))
    assert db.next_card().summary == "high"


def test_only_todo_cards(db):
    for state in ["in prog", "parked", "done"]:
        db.add_card(Card(state, state=state))
    assert db.next_card() is None
    db.add_card(Card("todo"))
    assert db.next_card().summary == "todo"


def test_skips_cards_someone_else_owns(db):
    db.add_card(Card("annas", owner="anna"))
    db.add_card(Card("mine", owner="brian"))
    db.add_card(Card("nobody's"))
    assert db.next_card().summary == "nobody's"
    assert db.next_card("brian").summary == "mine"


def test_skips_waiting_cards(db):
    db.add_card(Card("first"))
    db.add_card(Card("done", state="done"))
    db.add_card(Card("waits on 1", priority="high", depends_on=[1]))
    db.add_card(Card("waits on a done card", priority="high", depends_on=[2]))
    assert db.next_card().summary == "waits on a done card"


def test_lists(db):
    db.add_card(Card("someday", priority="later"))
    assert db.next_card() is None
    assert db.next_card(card_list="later").summary == "someday"
    assert db.next_card(card_list="all").summary == "someday"
    db.add_card(Card("soon"))
    assert db.next_card(card_list="later").summary == "someday"
    assert db.next_card(card_list="all").summary == "soon"


def test_next_changes_nothing(db):
    db.add_card(Card("one"))
    db.next_card("brian")
    card = db.get_card(1)
    assert (card.state, card.owner) == ("todo", "")


def test_claim_starts_and_owns(db):
    db.add_card(Card("one"))
    db.add_card(Card("two"))
    card = db.claim_next("brian")
    assert (card.id, card.state, card.owner) == (1, "in prog", "brian")
    assert db.get_card(1).state == "in prog"
    assert db.claim_next("brian").id == 2
    assert db.claim_next("brian") is None
