"""
cards next [--claim], on the local database.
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


def run_json(command_string):
    code, out, err = run(command_string)
    assert code == 0, err or out
    return json.loads(out)


def test_next(cards_db_three_cards):
    code, out, _ = run("next")
    assert code == 0
    assert out == "1: foo\nTake it with: cards next --claim -o NAME\n"
    assert cards_db_three_cards.get_card(1).state == "todo"


def test_next_json(cards_db_three_cards):
    card = run_json("next --json")["card"]
    assert (card["id"], card["state"], card["owner"], card["waiting_on"]) == (1, "todo", None, [])


def test_claim(cards_db_three_cards):
    code, out, _ = run("next --claim -o brian")
    assert (code, out) == (0, "Claimed card 1: foo\n")
    card = run_json("next --claim -o brian --json")["card"]
    assert (card["id"], card["state"], card["owner"]) == (2, "in prog", "brian")
    saved = cards_db_three_cards.get_card(1)
    assert (saved.state, saved.owner) == ("in prog", "brian")


def test_claim_needs_an_owner_locally(cards_db_three_cards):
    code, out, _ = run("next --claim")
    assert code == 2
    assert "needs -o NAME" in out
    assert cards_db_three_cards.get_card(1).state == "todo"


def test_owner_counts_their_own_cards(cards_db):
    cards_db.add_card(Card("annas", owner="anna"))
    assert run_json("next --json")["card"] is None
    assert run_json("next -o anna --json")["card"]["id"] == 1


def test_skips_waiting_cards(cards_db_three_cards):
    run("update 1 --depends-on 3")
    assert run_json("next --json")["card"]["id"] == 2


def test_nothing_to_pick_up(cards_db):
    code, out, _ = run("next")
    assert code == 0
    assert out.startswith("Nothing to pick up")
    assert run_json("next --claim -o brian --json") == {"card": None}


def test_later_and_all(cards_db):
    cards_db.add_card(Card("someday", priority="later"))
    assert run_json("next --json")["card"] is None
    assert run_json("next --later --json")["card"]["id"] == 1
    assert run_json("next -a --json")["card"]["id"] == 1
    code, out, _ = run("next --later --all")
    assert code == 2
    assert "Use only one of" in out


def test_projects_need_the_web_app(cards_db):
    code, out, _ = run("next -p docs")
    assert code == 1
    assert "projects need the web app" in out
