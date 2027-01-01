"""
--json output, exit codes, and no prompts without a terminal, on the local database.
"""
import json
import shlex

import cards
import pytest
from cards.cli import app
from cards_cli_helper import CliRunner, arg

runner = CliRunner()


def run(command_string, input=None):
    """(exit code, stdout, stderr)"""
    result = runner.invoke(app, shlex.split(command_string), input=input)
    return result.exit_code, result.stdout, result.stderr


def run_json(command_string, input=None):
    """Run a command that should work, and return its parsed JSON."""
    code, out, err = run(command_string, input=input)
    assert code == 0, err or out
    return json.loads(out)


def error_of(command_string, input=None):
    """(exit code, parsed JSON error) for a command run with --json that should fail."""
    code, out, err = run(command_string, input=input)
    assert out == ""
    return code, json.loads(err)["error"]


# JSON output


def test_add_returns_the_card(cards_db):
    data = run_json("add fix the login page -o brian -P high --json")
    assert data == {
        "card": {
            "id": 1,
            "summary": "fix the login page",
            "state": "todo",
            "owner": "brian",
            "priority": "high",
            "list": "sooner",
            "project": None,
            "details": None,
            "depends_on": [],
            "waiting_on": [],
            "waiting_on_owner": False,
            "handoff": None,
        }
    }
    assert cards_db.get_card(1).summary == "fix the login page"


def test_add_plain_prints_the_number(cards_db):
    code, out, _ = run("add something")
    assert (code, out) == (0, "Added card 1.\n")


def test_cards_json_env_var(cards_db, monkeypatch):
    monkeypatch.setenv("CARDS_JSON", "1")
    assert run_json("add something")["card"]["id"] == 1
    assert run_json("count") == {"count": 1}


def test_cards_json_env_var_off(cards_db, monkeypatch):
    monkeypatch.setenv("CARDS_JSON", "0")
    assert run("count")[1] == "0\n"


def test_json_before_the_command(cards_db):
    """--json is the one option that may go before a command."""
    assert run_json("--json count") == {"count": 0}


def test_list(cards_db):
    cards_db.add_card(cards.Card("one"))
    cards_db.add_card(cards.Card("urgent", priority="high"))
    cards_db.add_card(cards.Card("someday", priority="later"))
    done = cards_db.add_card(cards.Card("done"))
    cards_db.finish(done)
    data = run_json("list --json")
    assert data["project"] is None
    assert [c["summary"] for c in data["cards"]] == ["urgent", "one"]
    assert data["later_count"] == 1


def test_plain_cards_json_lists(cards_db):
    cards_db.add_card(cards.Card("one"))
    assert run_json("--json") == run_json("list --json")


def test_list_all_lists(cards_db):
    cards_db.add_card(cards.Card("one"))
    cards_db.add_card(cards.Card("someday", priority="later"))
    data = run_json("list -a --json")
    assert [(c["summary"], c["list"]) for c in data["cards"]] == [("one", "sooner"), ("someday", "later")]
    assert data["later_count"] == 0


def test_list_empty(cards_db):
    assert run_json("list --json") == {"project": None, "cards": [], "later_count": 0}


def test_search(cards_db):
    cards_db.add_card(cards.Card("login page"))
    cards_db.add_card(cards.Card("unrelated"))
    data = run_json("search login --json")
    assert [c["summary"] for c in data["cards"]] == ["login page"]


def test_search_no_match(cards_db):
    assert run_json("search nothing --json")["cards"] == []


def test_details(cards_db):
    i = cards_db.add_card(cards.Card("noted", details="some notes"))
    card = run_json(f"details {i} --json")["card"]
    assert card["details"] == "some notes"
    assert card["comments"] == []


@pytest.mark.parametrize(
    "command, field, value",
    [
        ("start", "state", "in prog"),
        ("park", "state", "parked"),
        ("finish", "state", "done"),
        ("later", "list", "later"),
        ("sooner", "list", "sooner"),
    ],
)
def test_changes_return_the_card(cards_db, command, field, value):
    i = cards_db.add_card(cards.Card("work"))
    card = run_json(f"{command} {i} --json")["card"]
    assert card["id"] == i
    assert card[field] == value


def test_update_returns_the_card(cards_db):
    i = cards_db.add_card(cards.Card("work"))
    card = run_json(f"update {i} -s 'new words' -o anna --json")["card"]
    assert (card["summary"], card["owner"]) == ("new words", "anna")


def test_delete(cards_db):
    i = cards_db.add_card(cards.Card("work"))
    assert run_json(f"delete {i} -y --json") == {"deleted": i}
    assert cards_db.count() == 0


def test_count(cards_db):
    cards_db.add_card(cards.Card("work"))
    assert run_json("count --json") == {"count": 1}


def test_config(cards_db, tmp_path, monkeypatch):
    monkeypatch.setenv("CARDS_DB_DIR", str(tmp_path))
    assert run_json("config --json") == {"backend": "local", "path": str(tmp_path)}


def test_version():
    assert run_json("version --json") == {"version": cards.__version__}


# Details without an editor


def test_add_details_text(cards_db):
    card = run_json("add noted --details-text 'some notes' --json")["card"]
    assert card["details"] == "some notes"


def test_add_details_file(cards_db, tmp_path):
    notes = tmp_path / "notes.md"
    notes.write_text("line one\nline two\n")
    run(f"add noted --details-file {arg(notes)}")
    assert cards_db.get_card(1).details == "line one\nline two"


def test_add_details_stdin(cards_db):
    run("add noted --details-file -", input="from stdin\n")
    assert cards_db.get_card(1).details == "from stdin"


def test_add_details_missing_file(cards_db, tmp_path):
    code, error = error_of(f"add noted --details-file {arg(tmp_path / 'nope')} --json")
    assert code == 1
    assert error["code"] == "error"
    assert "Can't read" in error["message"]
    assert cards_db.count() == 0


def test_add_details_only_one_way(cards_db):
    code, error = error_of("add noted --details-text a -d --json")
    assert code == 2
    assert error["code"] == "usage"


def test_details_set(cards_db):
    i = cards_db.add_card(cards.Card("noted", details="old"))
    card = run_json(f"details {i} --set new --json")["card"]
    assert card["details"] == "new"


def test_details_set_empty_clears(cards_db):
    i = cards_db.add_card(cards.Card("noted", details="old"))
    run(f"details {i} --set ''")
    assert cards_db.get_card(i).details is None


def test_details_set_file_stdin(cards_db):
    i = cards_db.add_card(cards.Card("noted"))
    code, out, _ = run(f"details {i} --set-file -", input="from stdin\n")
    assert (code, out) == (0, "")
    assert cards_db.get_card(i).details == "from stdin"


def test_details_append(cards_db):
    i = cards_db.add_card(cards.Card("noted", details="first"))
    run(f"details {i} --append second")
    assert cards_db.get_card(i).details == "first\n\nsecond"


def test_details_append_to_nothing(cards_db):
    i = cards_db.add_card(cards.Card("noted"))
    run(f"details {i} --append first")
    assert cards_db.get_card(i).details == "first"


def test_details_append_json(cards_db):
    i = cards_db.add_card(cards.Card("noted", details="first"))
    assert run_json(f"details {i} --append second --json")["card"]["details"] == "first\n\nsecond"


def test_details_only_one_change(cards_db):
    i = cards_db.add_card(cards.Card("noted"))
    assert run(f"details {i} --set a --append b")[0] == 2


# Exit codes and errors


@pytest.mark.parametrize(
    "command",
    [
        "start 99",
        "park 99",
        "finish 99",
        "later 99",
        "sooner 99",
        "update 99 -s x",
        "details 99",
        "details 99 --set x",
        "delete 99 -y",
    ],
)
def test_card_not_found(cards_db, command):
    code, out, _ = run(command)
    assert code == 3
    assert out == "Error: Invalid card id 99\n"
    code, error = error_of(f"{command} --json")
    assert code == 3
    assert error == {"code": "card_not_found", "message": "Invalid card id 99", "card_id": 99}


def test_usage_errors_exit_2(cards_db):
    assert run("update 1 --state bogus")[0] == 2
    assert run("add x -l -P high")[0] == 2
    assert run("-s all count")[0] == 2
    assert run("start notanumber")[0] == 2  # Click's own usage error


def test_needs_web_app(cards_db):
    code, error = error_of("comment 1 hi --json")
    assert code == 1
    assert error["message"] == "comments need the web app (set CARDS_URL)."


def test_projects_need_web_app(cards_db):
    code, error = error_of("list -p website --json")
    assert code == 1
    assert error["code"] == "error"


# No prompts unless someone is there


def test_delete_without_yes_fails(cards_db):
    i = cards_db.add_card(cards.Card("work"))
    code, out, _ = run(f"delete {i}")
    assert code == 1
    assert "-y" in out
    assert cards_db.count() == 1


def test_delete_never_asks_with_json(cards_db, interactive):
    i = cards_db.add_card(cards.Card("work"))
    code, error = error_of(f"delete {i} --json", input="y\n")
    assert code == 1
    assert "-y" in error["message"]
    assert cards_db.count() == 1


def test_editor_flags_fail_without_a_terminal(cards_db, monkeypatch):
    def no_editor(text):
        raise AssertionError("opened the editor")

    monkeypatch.setattr("cards.terminal.edit", no_editor)
    i = cards_db.add_card(cards.Card("work"))
    code, out, _ = run("add noted -d")
    assert code == 1 and "--details-text" in out
    code, out, _ = run(f"details {i} --edit")
    assert code == 1 and "--set" in out
    assert cards_db.count() == 1


def test_interactive_needs_terminals(monkeypatch):
    """Without CARDS_INTERACTIVE, prompts need both stdin and stdout to be terminals."""
    from cards import output

    class Stream:
        def __init__(self, tty):
            self.tty = tty

        def isatty(self):
            return self.tty

    monkeypatch.setattr(output.OUTPUT, "json", False)
    for stdin_tty, stdout_tty, expected in [(True, True, True), (True, False, False), (False, True, False)]:
        monkeypatch.setattr("sys.stdin", Stream(stdin_tty))
        monkeypatch.setattr("sys.stdout", Stream(stdout_tty))
        assert output.interactive() is expected
    monkeypatch.setattr(output.OUTPUT, "json", True)
    assert output.interactive() is False
