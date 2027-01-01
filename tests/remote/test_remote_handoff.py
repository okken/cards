"""
cards handoff and cards waiting with the web app, and with a web app from before handoff.
"""
import json
import shlex

from cards.cli import app
from cards_cli_helper import CliRunner

runner = CliRunner()


def run(command_string, input=None):
    """(exit code, stdout, stderr)"""
    result = runner.invoke(app, shlex.split(command_string), input=input)
    return result.exit_code, result.stdout, result.stderr


def run_json(command_string):
    code, out, err = run(command_string)
    assert code == 0, err or out
    return json.loads(out)


def json_error(command_string):
    code, out, err = run(command_string)
    assert out == ""
    return code, json.loads(err)["error"]


def test_handoff(remote_env):
    run("add pick an auth provider -o anna")
    run("start 1")
    code, out, _ = run('handoff 1 --to me -m "Which auth provider, A or B?"')
    assert code == 0
    assert out.strip() == "Handed card 1 to Brian Okken."
    card = remote_env.cards[1]
    assert (card["owner"], card["state"], card["waiting"]) == ("brian@example.com", "parked", True)
    assert card["comments"][-1]["text"] == "Which auth provider, A or B?"
    assert remote_env.requests[-1] == (
        "POST",
        "1/handoff/",
        None,
        {"to": "me", "note": "Which auth provider, A or B?", "state": "parked"},
    )


def test_handoff_json(remote_env):
    run("add x")
    card = run_json("handoff 1 --to anna --todo -m 'Use B.' --json")["card"]
    assert card["owner"] == "Anna Smith"
    assert card["state"] == "todo"
    assert card["waiting_on_owner"] is True
    assert card["handoff"] == {
        "by": {"id": 1, "email": "brian@example.com", "name": "Brian Okken"},
        "at": "2026-12-22T16:10:00Z",
        "note": "Use B.",
    }


def test_handoff_owner_not_found(remote_env):
    run("add x")
    code, error = json_error("handoff 1 --to ann -m hi --json")
    assert code == 6
    assert error["code"] == "owner_not_found"
    assert [s["name"] for s in error["suggestions"]] == ["Anna Smith", "Anne Jones"]
    assert not remote_env.cards[1].get("waiting")


def test_handoff_owner_typo_asks(remote_env, interactive):
    run("add x")
    code, out, _ = run("handoff 1 --to brain -m hi", input="y\n")
    assert code == 0
    assert "Did you mean Brian Okken (brian@example.com)?" in out
    assert remote_env.cards[1]["owner"] == "brian@example.com"


def test_handoff_unknown_card(remote_env):
    code, error = json_error("handoff 99 --to me -m hi --json")
    assert (code, error["code"]) == (3, "card_not_found")


def test_waiting_defaults_to_me_in_every_project(remote_env):
    run("projects add Docs")
    run("add for me")
    run("add for me in docs -p docs")
    run("add for anna")
    run("add my own parked card -o me")
    run("park 4")
    run("handoff 1 --to me -m 'Which one?'")
    run("handoff 2 --to me -m 'Docs question'")
    run("handoff 3 --to anna -m 'Go ahead.'")
    data = run_json("waiting --json")
    assert [c["id"] for c in data["cards"]] == [1, 2]
    assert data["project"] is None
    params = remote_env.requests[-1][2]
    assert params == {"project": "all", "owner": "me", "waiting": "true"}

    assert [c["id"] for c in run_json("waiting -o anna --json")["cards"]] == [3]
    assert [c["id"] for c in run_json("waiting -p docs --json")["cards"]] == [2]

    code, out, _ = run("waiting")
    assert code == 0
    assert "project" in out and "Docs" in out
    assert "from" in out and "Brian" in out and "Which one?" in out
    assert "owner" not in out  # they're all mine
    assert "my own parked card" not in out


def test_waiting_empty(remote_env):
    assert run("waiting")[1].strip() == "Nothing is waiting on you."


def test_list_waiting(remote_env):
    run("add handed over")
    run("add plain")
    run("handoff 1 --to me -m hi")
    assert [c["id"] for c in run_json("list --waiting --json")["cards"]] == [1]
    assert remote_env.requests[-1][2]["waiting"] == "true"


def test_start_clears_it(remote_env):
    run("add x")
    run("handoff 1 --to me -m hi")
    run("start 1")
    assert run_json("waiting --json")["cards"] == []


def test_details_shows_the_handoff_and_comment(remote_env):
    run("add x")
    run("handoff 1 --to me -m 'Which one?'")
    out = run("details 1")[1]
    assert "Waiting on Brian Okken: handed over by Brian Okken, " in out
    assert "    Which one?" in out
    assert "Comments:" in out
    card = run_json("details 1 --json")["card"]
    assert card["waiting_on_owner"] is True
    assert card["handoff"]["note"] == "Which one?"
    assert card["comments"][0]["text"] == "Which one?"


# A web app from before handoff


def test_older_web_app_handoff_says_so(remote_env):
    remote_env.handoff_supported = False
    run("add x")
    code, error = json_error("handoff 1 --to me -m hi --json")
    assert code == 1
    assert error["code"] == "error"
    assert "doesn't have handoff" in error["message"]
    assert not any(path.endswith("handoff/") for _, path, _, _ in remote_env.requests)


def test_older_web_app_handoff_plain(remote_env):
    remote_env.handoff_supported = False
    run("add x")
    code, out, _ = run("handoff 1 --to me -m hi")
    assert code == 1
    assert "doesn't have handoff" in out
    assert "Invalid card id" not in out


def test_older_web_app_waiting_says_so(remote_env):
    """It can only tell when the web app sends back a card without the fields; with none, nothing is waiting."""
    remote_env.handoff_supported = False
    run("add x -o me")
    code, error = json_error("waiting --json")
    assert code == 1
    assert "doesn't have handoff" in error["message"]
    code, error = json_error("list --waiting --json")
    assert code == 1


def test_older_web_app_other_commands_still_work(remote_env):
    remote_env.handoff_supported = False
    run("add x")
    card = run_json("details 1 --json")["card"]
    assert card["waiting_on_owner"] is False
    assert card["handoff"] is None
    assert run("list")[0] == 0
