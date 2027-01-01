"""
The CLI uses the web app when CARDS_URL is set.
"""
import json
import shlex

import pytest
from cards.cli import app, local_time
from cards.remote import RemoteCardsDB, RemoteError
from cards_cli_helper import CliRunner

runner = CliRunner()


def run(command_string, input=None):
    result = runner.invoke(app, shlex.split(command_string), input=input)
    return result.exit_code, result.stdout


def test_add_and_list(remote_env):
    run("add some task -o anna")
    code, out = run("list")
    assert code == 0
    assert "some task" in out
    assert "Anna Smith" in out


def test_config_shows_web_app(remote_env):
    assert run("config")[1].strip() == "https://cards.test (team: sox)"


def test_count(remote_env):
    run("add one")
    run("add two")
    assert run("count")[1].strip() == "2"


def test_start_finish(remote_env):
    run("add work")
    run("start 1")
    assert remote_env.cards[1]["state"] == "in prog"
    run("finish 1")
    assert remote_env.cards[1]["state"] == "done"


def test_invalid_id(remote_env):
    assert run("start 99")[1].strip() == "Error: Invalid card id 99"


def test_owner_typo_confirmed(remote_env, interactive):
    code, out = run("add some task -o brain", input="y\n")
    assert code == 0
    assert "Did you mean Brian Okken (brian@example.com)?" in out
    assert remote_env.cards[1]["owner"] == "brian@example.com"


def test_owner_typo_declined(remote_env, interactive):
    code, out = run("add some task -o brain", input="n\n")
    assert code == 1
    assert remote_env.cards == {}


def test_owner_ambiguous_pick_from_list(remote_env, interactive):
    code, out = run("add some task -o ann", input="2\n")
    assert code == 0
    assert "1: Anna Smith (anna@example.com)" in out
    assert "2: Anne Jones (anne@example.com)" in out
    assert remote_env.cards[1]["owner"] == "anne@example.com"


def test_owner_ambiguous_cancel(remote_env, interactive):
    code, _ = run("add some task -o ann", input="0\n")
    assert code == 1
    assert remote_env.cards == {}


def test_owner_no_match(remote_env):
    code, out = run("add some task -o zzzz")
    assert code == 6
    assert "doesn't match" in out


def test_update_owner_typo(remote_env, interactive):
    run("add some task")
    code, _ = run("update 1 -o brain", input="y\n")
    assert code == 0
    assert remote_env.cards[1]["owner"] == "brian@example.com"


def test_list_owner_typo(remote_env, interactive):
    run("add mine -o me")
    code, out = run("list -o brain", input="y\n")
    assert code == 0
    assert "mine" in out


def test_not_allowed(remote_env):
    remote_env.status_override = 403
    code, out = run("count")
    assert code == 4
    assert "Error: Not allowed" in out


@pytest.mark.parametrize("missing", ["CARDS_TEAM", "CARDS_API_KEY"])
def test_needs_team_and_key(remote_env, monkeypatch, missing):
    monkeypatch.delenv(missing)
    code, out = run("list")
    assert code == 1
    assert "CARDS_TEAM and CARDS_API_KEY" in out


def test_refuses_plain_http(remote_env, monkeypatch):
    """http:// would send the API key in clear text."""
    monkeypatch.setenv("CARDS_URL", "http://cards.test")
    code, out = run("list")
    assert code == 1
    assert out.startswith("Error: CARDS_URL must start with https://")


def test_update_state(remote_env):
    run("add work")
    run("park 1")
    run("update 1 --state=todo")
    assert remote_env.cards[1]["state"] == "todo"


@pytest.mark.parametrize("command", ["park", "pause", "block"])
def test_park(remote_env, command):
    run("add work")
    run(f"{command} 1")
    assert remote_env.cards[1]["state"] == "parked"


def test_details_show_and_edit(remote_env, interactive, monkeypatch):
    run("add noted")
    assert "(no details)" in run("details 1")[1]
    monkeypatch.setattr("cards.terminal.edit", lambda text: "some **markdown**\n")
    run("details 1 --edit")
    assert remote_env.cards[1]["details"] == "some **markdown**"
    code, out = run("list")
    assert "noted *" in out
    assert "some **markdown**" in run("details 1")[1]


def test_later_and_sooner(remote_env):
    run("add soon")
    run("add someday --later")
    assert remote_env.cards[2]["priority"] == "later"
    code, out = run("list")
    assert "soon" in out and "someday" not in out
    assert "1 more on the Later list" in out
    run("later 1")
    assert remote_env.cards[1]["priority"] == "later"
    run("sooner 2")
    assert remote_env.cards[2]["priority"] == "normal"
    assert "someday" in run("list")[1]


def test_list_hides_done_and_add_details(remote_env, interactive, monkeypatch):
    monkeypatch.setattr("cards.terminal.edit", lambda text: "notes\n")
    run("add noted -d")
    run("add finished")
    run("finish 2")
    assert remote_env.cards[1]["details"] == "notes"
    out = run("list")[1]
    assert "noted *" in out and "finished" not in out
    assert "finished" in run("list -s all")[1]


def test_list_open_state(remote_env):
    run("add working")
    run("add finished")
    run("finish 2")
    out = run("list -s open")[1]
    assert "working" in out and "finished" not in out
    out = run("list -s done")[1]
    assert "finished" in out and "working" not in out


def test_add_and_update_unknown_project(remote_env):
    code, out = run("add something -p nope")
    assert code == 1 and "No project named 'nope'" in out
    run("add something")
    code, out = run("update 1 -p nope")
    assert code == 1 and "No project named 'nope'" in out


def test_comment_and_details_show_comments(remote_env):
    run("add work")
    run("comment 1 first thought")
    run('comment 1 "second\nwith two lines"')
    code, out = run("details 1")
    assert code == 0
    assert "Comments:" in out
    assert f"  Brian Okken, {local_time('2026-11-25T17:03:12.123456Z')}:" in out
    assert "    first thought" in out
    assert "    second\n    with two lines" in out


def test_details_without_comments(remote_env):
    run("add work")
    code, out = run("details 1")
    assert "Comments:" not in out


def test_comment_invalid_id(remote_env):
    code, out = run("comment 9 hi")
    assert out.strip() == "Error: Invalid card id 9"


def test_blank_comment(remote_env):
    run("add work")
    code, out = run('comment 1 " "')
    assert code == 1
    assert "A comment needs some text." in out


def test_search(remote_env):
    run("add fix the login page")
    run("add old login work")
    run("finish 2")
    run("add unrelated")
    code, out = run("search login")
    assert code == 0
    assert "fix the login page" in out and "old login work" in out and "unrelated" not in out
    assert remote_env.requests[-1][2]["search"] == "login"


# --json, exit codes, and no prompts, with the web app


def run_full(command_string, input=None):
    result = runner.invoke(app, shlex.split(command_string), input=input)
    return result.exit_code, result.stdout, result.stderr


def run_json(command_string):
    code, out, err = run_full(command_string)
    assert code == 0, err or out
    return json.loads(out)


def json_error(command_string):
    code, out, err = run_full(command_string)
    assert out == ""
    return code, json.loads(err)["error"]


def test_json_add_and_list(remote_env):
    card = run_json("add some task -o anna --json")["card"]
    assert card == {
        "id": 1,
        "summary": "some task",
        "state": "todo",
        "owner": "Anna Smith",
        "priority": "normal",
        "list": "sooner",
        "project": "General",
        "details": None,
        "depends_on": [],
        "waiting_on": [],
        "waiting_on_owner": False,
        "handoff": None,
    }
    data = run_json("list --json")
    assert data["project"] == "General"
    assert [c["id"] for c in data["cards"]] == [1]


def test_json_list_all_projects(remote_env):
    run("add one")
    assert run_json("list -p all --json")["project"] is None


def test_json_details_with_comments(remote_env):
    run("add work")
    run("comment 1 first thought")
    card = run_json("details 1 --json")["card"]
    assert card["comments"] == [
        {"author": "Brian Okken", "created_at": "2026-11-25T17:03:12.123456Z", "text": "first thought"}
    ]


def test_json_comment_returns_the_card(remote_env):
    run("add work")
    assert run_json("comment 1 hello --json")["card"]["id"] == 1


def test_json_projects_and_config(remote_env, monkeypatch):
    monkeypatch.setenv("CARDS_PROJECT", "General")
    assert run_json("projects --json") == {"projects": [{"name": "General", "is_default": True, "open_cards": 0}]}
    assert run_json("projects add Docs --json") == {"project": {"name": "Docs"}}
    assert run_json("config --json") == {
        "backend": "web",
        "url": "https://cards.test",
        "team": "sox",
        "project": "General",
    }


def test_json_details_set(remote_env):
    run("add work")
    assert run_json("details 1 --set notes --json")["card"]["details"] == "notes"
    assert remote_env.cards[1]["details"] == "notes"


def test_card_not_found_exit_code(remote_env):
    code, error = json_error("start 99 --json")
    assert code == 3
    assert error["card_id"] == 99


def test_not_allowed_exit_code(remote_env):
    remote_env.status_override = 401
    code, error = json_error("count --json")
    assert code == 4
    assert error["code"] == "not_allowed"


def test_team_not_found_exit_code(remote_env, monkeypatch):
    remote_env.status_override = 404
    monkeypatch.setattr(RemoteCardsDB, "_send", lambda self, method, url, body=None: (404, None))
    code, error = json_error("count --json")
    assert code == 4
    assert "Team 'sox' not found" in error["message"]


def test_unreachable_exit_code(remote_env, monkeypatch):
    def unreachable(self, *args, **kwargs):
        raise RemoteError("Can't reach https://cards.test: refused", code="unreachable")

    monkeypatch.setattr(RemoteCardsDB, "_request", unreachable)
    code, out, _ = run_full("count")
    assert code == 5
    assert "Can't reach" in out
    code, error = json_error("count --json")
    assert (code, error["code"]) == (5, "unreachable")


def test_owner_mismatch_without_terminal(remote_env):
    code, out, _ = run_full("add some task -o ann", input="1\n")
    assert code == 6
    assert "Did you mean:" in out
    assert "  Anna Smith (anna@example.com)" in out
    assert remote_env.cards == {}


def test_owner_mismatch_json(remote_env, interactive):
    """--json never prompts, even at a terminal."""
    code, error = json_error("add some task -o brain --json")
    assert code == 6
    assert error["code"] == "owner_not_found"
    assert error["owner"] == "brain"
    assert error["suggestions"] == [{"email": "brian@example.com", "name": "Brian Okken"}]
    assert remote_env.cards == {}


def test_owner_no_match_json(remote_env):
    run("add work")
    code, error = json_error("update 1 -o zzzz --json")
    assert code == 6
    assert error["suggestions"] == []


def test_refused_field_exit_code(remote_env):
    code, error = json_error("add something -p nope --json")
    assert (code, error["code"]) == (1, "error")
    assert "No project named 'nope'" in error["message"]
