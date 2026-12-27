"""
The MCP server (cards mcp) with the web app (a fake one).
"""
import json

import pytest
from cards.mcp_server import MCPServer


@pytest.fixture
def server(remote_env):
    return MCPServer()


def call(server, name, **arguments):
    response = server.handle(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    )
    result = response["result"]
    return result["isError"], json.loads(result["content"][0]["text"])


def ok(server, name, **arguments):
    is_error, data = call(server, name, **arguments)
    assert not is_error, data
    return data


def error_of(server, name, **arguments):
    is_error, data = call(server, name, **arguments)
    assert is_error, data
    return data["error"]


def test_add_and_list(server):
    card = ok(server, "add", summary="fix login", owner="anna")["card"]
    assert (card["id"], card["owner"], card["project"]) == (1, "Anna Smith", "General")
    data = ok(server, "list")
    assert data["project"] == "General"
    assert [c["summary"] for c in data["cards"]] == ["fix login"]


def test_owner_not_found_suggests_who_was_meant(server):
    error = error_of(server, "add", summary="fix login", owner="ann")
    assert error["code"] == "owner_not_found"
    assert error["owner"] == "ann"
    assert {s["email"] for s in error["suggestions"]} == {"anna@example.com", "anne@example.com"}


def test_comment_then_details(server):
    ok(server, "add", summary="fix login")
    assert ok(server, "comment", card_id=1, text="Tried Safari; no luck.")["card"]["id"] == 1
    comments = ok(server, "details", card_id=1)["card"]["comments"]
    assert comments == [
        {"author": "Brian Okken", "created_at": "2026-11-25T17:03:12.123456Z", "text": "Tried Safari; no luck."}
    ]


def test_comment_on_missing_card(server):
    assert error_of(server, "comment", card_id=9, text="hi")["code"] == "card_not_found"


def test_projects(server, remote_env):
    remote_env.projects.append("ok")
    projects = ok(server, "projects")["projects"]
    assert [p["name"] for p in projects] == ["General", "ok"]


def test_projects_for_add_update_and_list(server, remote_env):
    remote_env.projects.append("ok")
    assert ok(server, "add", summary="in ok", project="ok")["card"]["project"] == "ok"
    ok(server, "add", summary="in general")
    assert ok(server, "update", card_id=2, project="ok")["card"]["project"] == "ok"
    data = ok(server, "list", project="ok")
    assert data["project"] == "ok"
    assert [c["summary"] for c in data["cards"]] == ["in ok", "in general"]
    assert ok(server, "list", project="all")["project"] is None


def test_unknown_project(server):
    error = error_of(server, "add", summary="x", project="nope")
    assert error == {"code": "error", "message": "No project named 'nope'. Projects: General."}


def test_search(server):
    ok(server, "add", summary="fix login", details="on Safari")
    ok(server, "add", summary="write docs")
    assert [c["summary"] for c in ok(server, "search", text="safari")["cards"]] == ["fix login"]


def test_not_allowed(server, remote_env):
    remote_env.status_override = 401
    assert error_of(server, "list")["code"] == "not_allowed"


def test_finish_still_waiting(server):
    ok(server, "add", summary="first")
    ok(server, "add", summary="second", depends_on=[1])
    error = error_of(server, "finish", card_id=2)
    assert error["card_id"] == 2
    assert "remove_links: true" in error["message"]
    assert ok(server, "finish", card_id=2, remove_links=True)["card"]["state"] == "done"


def test_next_and_claim(server):
    ok(server, "add", summary="one")
    assert ok(server, "next")["card"]["id"] == 1
    card = ok(server, "next", claim=True)["card"]
    assert (card["state"], card["owner"]) == ("in prog", "Brian Okken")
    assert ok(server, "next") == {"card": None}


def test_next_owner_is_for_local_only(server):
    assert error_of(server, "next", owner="anna")["code"] == "usage"


def test_handoff_and_waiting_in_every_project(server, remote_env):
    remote_env.projects.append("docs")
    ok(server, "add", summary="for me")
    ok(server, "add", summary="for me in docs", project="docs")
    ok(server, "add", summary="for anna")
    card = ok(server, "handoff", card_id=1, to="me", note="Which one?")["card"]
    assert (card["owner"], card["waiting_on_owner"]) == ("Brian Okken", True)
    ok(server, "handoff", card_id=2, to="me", note="Docs question")
    ok(server, "handoff", card_id=3, to="anna", note="Go ahead.", todo=True)
    data = ok(server, "waiting")
    assert [c["id"] for c in data["cards"]] == [1, 2]
    assert remote_env.requests[-1][2] == {"project": "all", "owner": "me", "waiting": "true"}
    assert [c["id"] for c in ok(server, "waiting", owner="anna")["cards"]] == [3]
    assert [c["id"] for c in ok(server, "waiting", project="docs")["cards"]] == [2]


def test_handoff_owner_not_found(server):
    ok(server, "add", summary="x")
    error = error_of(server, "handoff", card_id=1, to="ann", note="hi")
    assert error["code"] == "owner_not_found"
    assert {s["email"] for s in error["suggestions"]} == {"anna@example.com", "anne@example.com"}


def test_older_web_app_waiting(server, remote_env):
    remote_env.handoff_supported = False
    ok(server, "add", summary="x", owner="me")
    assert "handoff" in error_of(server, "waiting")["message"]
    assert "handoff" in error_of(server, "handoff", card_id=1, to="me", note="hi")["message"]
