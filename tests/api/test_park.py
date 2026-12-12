"""
Test Cases
* `park` from "todo", "in prog", and "done" states
* `park` an invalid id
* `pause`, the old name, still works
"""
import pytest
from cards import Card, InvalidCardId


@pytest.mark.parametrize("start_state", ("todo", "in prog", "done"))
def test_park(cards_db, start_state):
    i = cards_db.add_card(Card("foo", state=start_state))
    cards_db.park(i)
    assert cards_db.get_card(i).state == "parked"


def test_park_non_existent(cards_db):
    with pytest.raises(InvalidCardId):
        cards_db.park(123)


def test_pause_is_park(cards_db):
    i = cards_db.add_card(Card("foo"))
    cards_db.pause(i)
    assert cards_db.get_card(i).state == "parked"
