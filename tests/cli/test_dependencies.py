"""
cards add/update --depends-on, and what a card waits on in list, details and --json, on the local database.
"""
import json
import shlex

import pytest
from cards import Card
from cards.cli import app
from cards_cli_helper import CliRunner

runner = CliRunner()


@pytest.fixture(autouse=True)
def patch_db_for_cards_cli(tmp_db_path, monkeypatch):
    monkeypatch.setenv("CARDS_DB_DIR", str(tmp_db_path))


def run(command_string):
    """(exit code, stdout, stderr)"""
    result = runner.invoke(app, shlex.split(command_string))
    return result.exit_code, result.stdout, result.stderr


def card_json(command_string):
    code, out, err = run(command_string)
    assert code == 0, err or out
    return json.loads(out)["card"]


def test_add_depends_on(cards_db_three_cards):
    card = card_json("add four --depends-on 1,2 --json")
    assert (card["depends_on"], card["waiting_on"]) == ([1, 2], [1, 2])


def test_depends_on_repeated_and_with_hashes(cards_db_three_cards):
    card = card_json("add four --depends-on 1 --depends-on '#3 2' --json")
    assert card["depends_on"] == [1, 2, 3]


def test_update_sets_and_clears(cards_db_three_cards):
    assert card_json("update 3 --depends-on 1 --json")["depends_on"] == [1]
    assert card_json("update 3 --depends-on none --json")["depends_on"] == []
    card_json("update 3 --depends-on 2 --json")
    assert card_json("update 3 --depends-on '' --json")["depends_on"] == []


@pytest.mark.parametrize("value", ["x", "0", "1,none", "-1"])
def test_not_card_numbers(cards_db_three_cards, value):
    code, out, _ = run(f"update 3 --depends-on={value}")
    assert code == 2
    assert "--depends-on takes card numbers" in out


def test_no_such_card(cards_db_three_cards):
    code, out, err = run("add four --depends-on 9 --json")
    assert (code, out) == (1, "")
    assert json.loads(err)["error"] == {"code": "error", "message": "There's no card 9."}
    assert cards_db_three_cards.count() == 3


def test_circle_plain(cards_db_three_cards):
    run("update 1 --depends-on 2")
    code, out, _ = run("update 2 --depends-on 1")
    assert code == 1
    assert out == "Error: Card 1 already depends on this card, directly or through other cards.\n"


def test_list_shows_waiting_on(cards_db_three_cards):
    cards_db_three_cards.update_card(3, Card(state=None, depends_on=[1, 2]))
    cards_db_three_cards.finish(1)
    _, out, _ = run("list")
    assert "waiting on" in out
    row = [line for line in out.splitlines() if "baz" in line][0]
    assert row.split() == ["3", "todo", "2", "baz"]


def test_list_leaves_out_the_column_when_nothing_waits(cards_db_three_cards):
    cards_db_three_cards.update_card(3, Card(state=None, depends_on=[1]))
    cards_db_three_cards.finish(1)
    _, out, _ = run("list")
    assert "waiting on" not in out


def test_list_json(cards_db_three_cards):
    cards_db_three_cards.update_card(3, Card(state=None, depends_on=[1]))
    code, out, _ = run("list --json")
    listed = {c["id"]: (c["depends_on"], c["waiting_on"]) for c in json.loads(out)["cards"]}
    assert listed == {1: ([], []), 2: ([], []), 3: ([1], [1])}


def test_details_lists_dependencies(cards_db_three_cards):
    cards_db_three_cards.update_card(3, Card(state=None, depends_on=[1, 2]))
    cards_db_three_cards.finish(1)
    _, out, _ = run("details 3")
    assert out == "3: baz\n\nDepends on:\n  1: foo (done)\n  2: bar (todo)\n\n(no details)\n"


def test_details_with_an_unreadable_dependency(cards_db_three_cards):
    cards_db_three_cards._db.update(3, {"depends_on": [9]})  # only if changed by hand
    _, out, _ = run("details 3")
    assert "  9: (can't be read)\n" in out


def test_finish_remove_links(cards_db_three_cards):
    cards_db_three_cards.update_card(3, Card(state=None, depends_on=[1, 2]))
    cards_db_three_cards.finish(1)
    card = card_json("finish 3 --remove-links --json")
    assert (card["state"], card["depends_on"], card["waiting_on"]) == ("done", [1], [])
