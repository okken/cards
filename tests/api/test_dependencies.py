"""
Dependencies: the cards that must be done before a card, and the ones it's still waiting on.
"""
import pytest
from cards import Card, InvalidCardId, InvalidDependency


@pytest.fixture
def db(cards_db_three_cards):
    return cards_db_three_cards


def test_add_with_dependencies(db):
    i = db.add_card(Card("four", depends_on=[2, 1, 2]))
    card = db.get_card(i)
    assert card.depends_on == [1, 2]
    assert card.waiting_on == [1, 2]


def test_new_card_depends_on_nothing(db):
    card = db.get_card(1)
    assert (card.depends_on, card.waiting_on) == ([], [])


def test_done_cards_arent_waited_on(db):
    db.update_card(3, Card(state=None, depends_on=[1, 2]))
    db.finish(1)
    assert db.get_card(3).waiting_on == [2]
    db.finish(2)
    assert db.get_card(3).waiting_on == []


def test_a_done_card_waits_on_nothing(db):
    db.update_card(3, Card(state=None, depends_on=[1]))
    db.finish(3)
    card = db.get_card(3)
    assert (card.depends_on, card.waiting_on) == ([1], [])


def test_list_cards_fills_in_waiting_on(db):
    db.update_card(3, Card(state=None, depends_on=[1, 2]))
    db.finish(2)
    waiting = {card.id: card.waiting_on for card in db.list_cards()}
    assert waiting == {1: [], 2: [], 3: [1]}


def test_update_leaves_dependencies_alone_unless_given(db):
    db.update_card(3, Card(state=None, depends_on=[1]))
    db.update_card(3, Card(summary="new", state=None))
    assert db.get_card(3).depends_on == [1]


def test_update_replaces_and_clears(db):
    db.update_card(3, Card(state=None, depends_on=[1]))
    db.update_card(3, Card(state=None, depends_on=[2]))
    assert db.get_card(3).depends_on == [2]
    db.update_card(3, Card(state=None, depends_on=[]))
    assert db.get_card(3).depends_on == []


def test_no_such_dependency(db):
    with pytest.raises(InvalidDependency, match="There's no card 9."):
        db.add_card(Card("four", depends_on=[9]))
    with pytest.raises(InvalidDependency, match="There's no card 9."):
        db.update_card(1, Card(state=None, depends_on=[9]))


def test_not_on_itself(db):
    with pytest.raises(InvalidDependency, match="A card can't depend on itself."):
        db.update_card(1, Card(state=None, depends_on=[1]))


def test_no_circles(db):
    db.update_card(1, Card(state=None, depends_on=[2]))
    db.update_card(2, Card(state=None, depends_on=[3]))
    with pytest.raises(InvalidDependency, match="Card 1 already depends on this card"):
        db.update_card(3, Card(state=None, depends_on=[1]))
    assert db.get_card(3).depends_on == []


def test_update_missing_card(db):
    with pytest.raises(InvalidCardId):
        db.update_card(9, Card(state=None, depends_on=[1]))


def test_delete_removes_it_from_dependencies(db):
    db.update_card(3, Card(state=None, depends_on=[1, 2]))
    db.delete_card(1)
    assert db.get_card(3).depends_on == [2]


def test_cards_from_before_dependencies(db):
    """Cards stored before 3.4.0 have no depends_on."""
    assert Card.from_dict({"summary": "old", "state": "todo"}).depends_on == []


def test_old_state_names_of_dependencies(db):
    db._db.update(1, {"state": "paused"})  # stored before 3.3
    db.update_card(3, Card(state=None, depends_on=[1]))
    assert db.get_card(3).waiting_on == [1]


def test_missing_dependency_is_not_waited_on(db):
    """Only possible if the database was changed by hand; such a card isn't waited on, and doesn't break checks."""
    db._db.update(2, {"depends_on": [9]})
    db._db.update(3, {"depends_on": [9, 1]})
    assert db.get_card(3).waiting_on == [1]
    db.update_card(1, Card(state=None, depends_on=[2]))
    assert db.get_card(1).depends_on == [2]


def test_waiting_on_is_not_stored(db):
    db.update_card(3, Card(state=None, depends_on=[1]))
    assert "waiting_on" not in db._db.read(3)
