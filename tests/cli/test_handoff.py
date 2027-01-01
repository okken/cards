"""
cards handoff, cards waiting and list --waiting, on the local database.
"""
import json
import shlex

import pytest
from cards.cli import app
from cards_cli_helper import CliRunner

runner = CliRunner()


@pytest.fixture(autouse=True)
def patch_db_for_cards_cli(tmp_db_path, monkeypatch):
    monkeypatch.setenv("CARDS_DB_DIR", str(tmp_db_path))


def run(command_string, input=None):
    """(exit code, stdout, stderr)"""
    result = runner.invoke(app, shlex.split(command_string), input=input)
    return result.exit_code, result.stdout, result.stderr


def run_json(command_string, input=None):
    code, out, err = run(command_string, input=input)
    assert code == 0, err or out
    return json.loads(out)


def test_handoff(cards_db):
    run("add pick an auth provider -o claude")
    code, out, _ = run('handoff 1 --to brian -m "Which one, A or B?"')
    assert code == 0
    assert out.strip() == "Handed card 1 to brian."
    card = cards_db.get_card(1)
    assert (card.owner, card.state, card.waiting_on_owner) == ("brian", "parked", True)


def test_handoff_json(cards_db):
    run("add pick an auth provider -o claude")
    card = run_json('handoff 1 --to brian -m "Which one?" --json')["card"]
    assert card["owner"] == "brian"
    assert card["state"] == "parked"
    assert card["waiting_on_owner"] is True
    assert card["handoff"]["by"] == {"name": "claude", "email": None}
    assert card["handoff"]["note"] == "Which one?"
    assert "Handoff to brian (" in card["details"]


def test_handoff_todo(cards_db):
    run("add x")
    run("handoff 1 --to claude --todo -m 'Use B.'")
    assert cards_db.get_card(1).state == "todo"


def test_handoff_message_file(cards_db, tmp_path):
    run("add x")
    note = tmp_path / "note.md"
    note.write_text("Line one.\nLine two.\n")
    run(f"handoff 1 --to brian --message-file {note}")
    assert cards_db.get_card(1).handoff["note"] == "Line one.\nLine two."


def test_handoff_message_stdin(cards_db):
    run("add x")
    run("handoff 1 --to brian --message-file -", input="From stdin.\n")
    assert cards_db.get_card(1).handoff["note"] == "From stdin."


@pytest.mark.parametrize(
    "options",
    ["--to brian", "--to brian -m ''", "--to brian -m '  '", "--to brian -m a --message-file -", "-m hi"],
)
def test_handoff_usage_errors(cards_db, options):
    run("add x")
    code, _, _ = run(f"handoff 1 {options}")
    assert code == 2
    assert not cards_db.get_card(1).waiting_on_owner


def test_handoff_usage_error_json(cards_db):
    run("add x")
    code, out, err = run("handoff 1 --to brian --json")
    assert (code, out) == (2, "")
    assert json.loads(err)["error"]["code"] == "usage"


def test_handoff_unknown_card(cards_db):
    code, out, err = run("handoff 99 --to brian -m hi --json")
    assert code == 3
    assert json.loads(err)["error"]["code"] == "card_not_found"


def test_waiting_lists_every_marked_card_locally(cards_db):
    run("add for brian")
    run("add for anna")
    run("add brians own parked card -o brian")
    run("park 3")
    run("handoff 1 --to brian -m 'Which one?'")
    run("handoff 2 --to anna -m 'A long question that goes on and on past the width of the column.'")
    code, out, _ = run("waiting")
    assert code == 0
    assert "for brian" in out and "for anna" in out
    assert "brians own parked card" not in out
    assert "note" in out and "Which one?" in out
    assert "A long question" in out
    assert "width of the column" not in out  # cut short

    data = run_json("waiting --json")
    assert [c["id"] for c in data["cards"]] == [1, 2]
    assert data["later_count"] == 0
    assert [c["id"] for c in run_json("waiting -o anna --json")["cards"]] == [2]


def test_waiting_shows_both_lists_but_not_done(cards_db):
    run("add later one")
    run("add finished")
    run("handoff 1 --to brian -m hi")
    run("later 1")
    run("handoff 2 --to brian -m hi")
    run("finish 2")  # clears the marker anyway
    assert [c["id"] for c in run_json("waiting --json")["cards"]] == [1]


def test_waiting_empty(cards_db):
    assert run("waiting")[1].strip() == "Nothing is waiting on you."
    assert run("waiting -o anna")[1].strip() == "Nothing is waiting on anna."


def test_waiting_project_needs_web_app(cards_db):
    assert run("waiting -p docs")[0] == 1


def test_start_takes_it_off_the_list(cards_db):
    run("add x")
    run("handoff 1 --to brian -m hi")
    run("start 1")
    assert run_json("waiting --json")["cards"] == []


def test_list_waiting(cards_db):
    run("add handed over")
    run("add plain")
    run("handoff 1 --to brian -m 'Which one?'")
    data = run_json("list --waiting --json")
    assert [c["id"] for c in data["cards"]] == [1]
    assert [c["id"] for c in run_json("--waiting --json")["cards"]] == [1]
    code, out, _ = run("list -w")
    assert "from" in out and "Which one?" in out and "plain" not in out


def test_details_shows_the_handoff(cards_db):
    run("add x -o claude")
    run("handoff 1 --to brian -m 'Which one?\nDetails in the PR.'")
    out = run("details 1")[1]
    assert "Waiting on brian: handed over by claude, " in out
    assert "    Which one?\n    Details in the PR." in out
    run("start 1")
    assert "Last handoff, by claude, " in run("details 1")[1]


def test_details_json_has_the_fields(cards_db):
    run("add x")
    card = run_json("details 1 --json")["card"]
    assert card["waiting_on_owner"] is False
    assert card["handoff"] is None
