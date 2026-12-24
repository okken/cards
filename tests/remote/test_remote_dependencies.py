"""
Dependencies with the web app: depends_on and waiting_on in its API.
"""
import json
import shlex

from cards import Card
from cards.cli import app
from cards.remote import RemoteCardsDB
from typer.testing import CliRunner

runner = CliRunner()


def run(command_string):
    """(exit code, stdout, stderr)"""
    result = runner.invoke(app, shlex.split(command_string))
    return result.exit_code, result.stdout, result.stderr


def card_json(command_string):
    code, out, err = run(command_string)
    assert code == 0, err or out
    return json.loads(out)["card"]


def add_three():
    for summary in ["foo", "bar", "baz"]:
        run(f"add {summary}")


def test_add_and_update(remote_env):
    add_three()
    card = card_json("add four --depends-on 2,1 --json")
    assert (card["depends_on"], card["waiting_on"]) == ([1, 2], [1, 2])
    assert remote_env.requests[-2][3]["depends_on"] == [2, 1]
    assert card_json("update 4 --depends-on none --json")["depends_on"] == []
    assert remote_env.requests[-2][3] == {"depends_on": []}


def test_add_without_dependencies_sends_none(remote_env):
    run("add foo")
    assert "depends_on" not in remote_env.requests[-1][3]


def test_waiting_on_from_the_web_app(remote_env):
    add_three()
    run("update 3 --depends-on 1,2")
    run("finish 1")
    _, out, _ = run("list")
    row = [line for line in out.splitlines() if "baz" in line][0]
    assert row.split() == ["3", "todo", "2", "baz"]
    _, out, _ = run("details 3")
    assert "Depends on:\n  1: foo (done)\n  2: bar (todo)\n" in out


def test_the_web_app_refuses(remote_env):
    add_three()
    code, out, err = run("update 1 --depends-on 1 --json")
    assert (code, out) == (1, "")
    assert json.loads(err)["error"] == {"code": "error", "message": "A card can't depend on itself."}
    code, out, _ = run("add four --depends-on 9")
    assert (code, out) == (1, "Error: There's no card 9.\n")


def test_web_app_without_dependencies(remote_env):
    """Web apps from before 21-Dec-2026 ignore depends_on; the CLI says it was left out."""
    remote_env.has_dependencies = False
    run("add foo")
    code, out, _ = run("add bar --depends-on 1")
    assert code == 1
    assert out.startswith("Error: Card 2 was saved, but without its dependencies")
    code, out, _ = run("update 2 -s renamed --depends-on 1")
    assert (code, out.startswith("Error: Card 2 was saved")) == (1, True)
    card = card_json("details 2 --json")
    assert (card["summary"], card["depends_on"], card["waiting_on"]) == ("renamed", [], [])


def test_remote_db_reads_and_writes_dependencies(remote_db):
    remote_db.add_card(Card("foo"))
    i = remote_db.add_card(Card("bar", depends_on=[1]))
    card = remote_db.get_card(i)
    assert (card.depends_on, card.waiting_on) == ([1], [1])
    remote_db.update_card(i, Card(state=None, depends_on=[]))
    assert remote_db.get_card(i).depends_on == []


def test_to_card_without_dependency_fields():
    card = RemoteCardsDB._to_card({"id": 1, "summary": "old", "state": "todo"})
    assert (card.depends_on, card.waiting_on) == ([], [])
