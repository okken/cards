"""
cards next [--claim] with the web app's next/ and claim/ endpoints.
"""
import json
import shlex

import pytest

from cards.cli import app
from cards.remote import RemoteCardsDB, RemoteError
from cards_cli_helper import CliRunner

runner = CliRunner()


def run(command_string):
    """(exit code, stdout, stderr)"""
    result = runner.invoke(app, shlex.split(command_string))
    return result.exit_code, result.stdout, result.stderr


def run_json(command_string):
    code, out, err = run(command_string)
    assert code == 0, err or out
    return json.loads(out)


def test_next_and_claim(remote_env):
    run("add one")
    run("add two")
    code, out, _ = run("next")
    assert (code, out) == (0, "1: one\nTake it with: cards next --claim\n")
    assert remote_env.requests[-1][:3] == ("GET", "next/", {"list": "sooner"})
    card = run_json("next --claim --json")["card"]
    assert (card["id"], card["state"], card["owner"]) == (1, "in prog", "Brian Okken")
    assert remote_env.requests[-1][:2] == ("POST", "claim/")
    assert run("next --claim") == (0, "Claimed card 2: two\n", "")
    assert run_json("next --claim --json") == {"card": None}


def test_skips_waiting_and_others_cards(remote_env):
    run("add one -o anna")
    run("add two -P later")
    run("add three --depends-on 2")
    assert run_json("next --json")["card"] is None
    assert run_json("next -a --json")["card"]["id"] == 2


def test_sends_project_and_list(remote_env):
    remote_env.projects.append("docs")
    run("add elsewhere -p docs -P later")
    assert run_json("next -p docs --later --json")["card"]["id"] == 1
    assert remote_env.requests[-1][2] == {"list": "later", "project": "docs"}


def test_cards_project_env_var(remote_env, monkeypatch):
    remote_env.projects.append("docs")
    run("add elsewhere -p docs")
    monkeypatch.setenv("CARDS_PROJECT", "docs")
    assert run_json("next --claim --json")["card"]["id"] == 1


def test_owner_option_is_for_local_only(remote_env):
    run("add one")
    code, out, _ = run("next --claim -o anna")
    assert code == 2
    assert "-o is for the local database" in out
    assert remote_env.cards[1]["state"] == "todo"


def test_old_web_app(remote_env):
    remote_env.has_next = False
    run("add one")
    code, out, err = run("next --claim --json")
    assert (code, out) == (1, "")
    assert "26-Dec-2026" in json.loads(err)["error"]["message"]


def test_unknown_team(remote_env, monkeypatch):
    """A 404 in JSON is the team's, not a web app without next."""
    remote_env.status_override = 404
    monkeypatch.setattr(RemoteCardsDB, "_send", lambda self, method, url, body=None: (404, None))
    code, _, err = run("next --json")
    assert code == 4
    assert json.loads(err)["error"]["code"] == "not_allowed"


def test_bad_list(remote_db):
    with pytest.raises(RemoteError, match="isn't a list"):
        remote_db.next_card(card_list="soon")
