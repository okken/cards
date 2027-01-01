"""
The MCP server (cards mcp), on the local database.
"""
import io
import json

import pytest
from cards import Card
from cards.cli import app
from cards.mcp_server import PROTOCOL_VERSIONS, TOOLS, MCPServer
from cards_cli_helper import CliRunner


@pytest.fixture
def server():
    return MCPServer()


def request(server, method, params=None, request_id=1):
    message = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        message["params"] = params
    return server.handle(message)


def call_message(name, **arguments):
    return {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}


def call(server, name, arguments=None):
    """The result of a tools/call."""
    response = request(server, "tools/call", {"name": name, "arguments": arguments or {}})
    return response["result"]


def ok(server, name, **arguments):
    """Call a tool that should work; return its JSON."""
    result = call(server, name, arguments)
    assert result["isError"] is False, result
    return json.loads(result["content"][0]["text"])


def error_of(server, name, **arguments):
    """Call a tool that should fail; return its error."""
    result = call(server, name, arguments)
    assert result["isError"] is True, result
    return json.loads(result["content"][0]["text"])["error"]


# The protocol


def test_initialize_agrees_on_the_clients_version(server):
    result = request(server, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {}})["result"]
    assert result["protocolVersion"] == "2025-03-26"
    assert result["capabilities"] == {"tools": {"listChanged": False}}
    assert result["serverInfo"]["name"] == "cards"
    assert "list" in result["instructions"]


def test_initialize_offers_the_newest_version_for_an_unknown_one(server):
    result = request(server, "initialize", {"protocolVersion": "1999-01-01"})["result"]
    assert result["protocolVersion"] == PROTOCOL_VERSIONS[0]


def test_ping(server):
    assert request(server, "ping") == {"jsonrpc": "2.0", "id": 1, "result": {}}


def test_tools_list(server):
    tools = request(server, "tools/list")["result"]["tools"]
    assert [t["name"] for t in tools] == [
        "list", "search", "details", "add", "update", "start", "park", "finish", "next", "waiting", "handoff",
        "comment", "projects",
    ]
    for tool in tools:
        assert tool["description"]
        assert tool["inputSchema"]["type"] == "object"
        assert set(tool["inputSchema"]["required"]) <= set(tool["inputSchema"]["properties"])
    annotations = {t["name"]: t["annotations"] for t in tools}
    assert annotations["list"]["readOnlyHint"] is True
    assert annotations["add"]["readOnlyHint"] is False
    assert annotations["start"]["idempotentHint"] is True
    assert {name for name, a in annotations.items() if a["destructiveHint"]} == {"update", "handoff"}


def test_notifications_get_no_response(server):
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_responses_get_no_response(server):
    assert server.handle({"jsonrpc": "2.0", "id": 7, "result": {}}) is None


def test_unknown_method(server):
    # Newer clients try server/discover first, and fall back to initialize on this error.
    error = request(server, "server/discover")["error"]
    assert error["code"] == -32601


@pytest.mark.parametrize(
    "message", [{"id": 1, "method": "ping"}, {"jsonrpc": "2.0", "id": 1, "method": 5}, "ping", []]
)
def test_invalid_request(server, message):
    assert server.handle(message)["error"]["code"] == -32600


def test_params_must_be_an_object(server):
    assert request(server, "tools/call", ["list"])["error"]["code"] == -32602


def test_unknown_tool(server):
    error = request(server, "tools/call", {"name": "delete", "arguments": {"card_id": 1}})["error"]
    assert error["code"] == -32602
    assert "Unknown tool: delete" in error["message"]


def test_batch(server):
    responses = server.handle(
        [
            {"jsonrpc": "2.0", "id": 1, "method": "ping"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
        ]
    )
    assert [r["id"] for r in responses] == [1, 2]


def test_batch_of_notifications(server):
    assert server.handle([{"jsonrpc": "2.0", "method": "notifications/initialized"}]) is None


def test_structured_content_for_newer_versions(server, cards_db):
    request(server, "initialize", {"protocolVersion": "2025-06-18"})
    result = call(server, "add", {"summary": "one"})
    assert result["structuredContent"] == json.loads(result["content"][0]["text"])


def test_no_structured_content_for_older_versions(server, cards_db):
    request(server, "initialize", {"protocolVersion": "2024-11-05"})
    assert "structuredContent" not in call(server, "add", {"summary": "one"})


def test_serve_one_message_per_line(server, cards_db):
    lines = [
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        "",
        "not json",
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {"name": "add", "arguments": {"summary": "été"}}}),
    ]
    out = io.StringIO()
    server.serve(io.StringIO("\n".join(lines) + "\n"), out)
    responses = [json.loads(line) for line in out.getvalue().splitlines()]
    assert [r.get("id") for r in responses] == [1, None, 2]
    assert responses[1]["error"]["code"] == -32700
    assert responses[2]["result"]["structuredContent"]["card"]["summary"] == "été"


def test_serve_keeps_stray_output_off_stdout(server, cards_db, monkeypatch, capsys):
    def noisy_start(self, card_id):
        print("chatter")

    monkeypatch.setattr("cards.CardsDB.start", noisy_start)
    cards_db.add_card(Card("one"))
    out = io.StringIO()
    server.serve(io.StringIO(json.dumps(call_message("start", card_id=1)) + "\n"), out)
    assert json.loads(out.getvalue())["result"]["isError"] is False
    assert "chatter" in capsys.readouterr().err


def test_cards_mcp_command(cards_db):
    result = CliRunner().invoke(app, ["mcp"], input=json.dumps(call_message("add", summary="x")) + "\n")
    assert result.exit_code == 0
    response = json.loads(result.stdout)
    assert response["result"]["isError"] is False
    assert cards_db.get_card(1).summary == "x"


# The tools


def test_add(server, cards_db):
    data = ok(server, "add", summary="fix the login page", owner="brian", priority="high", details="Safari")
    assert data == {
        "card": {
            "id": 1,
            "summary": "fix the login page",
            "state": "todo",
            "owner": "brian",
            "priority": "high",
            "list": "sooner",
            "project": None,
            "details": "Safari",
            "depends_on": [],
            "waiting_on": [],
            "waiting_on_owner": False,
            "handoff": None,
        }
    }


def test_add_normal_priority(server, cards_db):
    assert ok(server, "add", summary="one", priority="normal")["card"]["priority"] == "normal"
    assert cards_db.get_card(1).priority is None


def test_add_needs_a_summary(server, cards_db):
    assert error_of(server, "add", summary="") == {"code": "error", "message": "A card needs a summary."}


def test_add_project_needs_the_web_app(server, cards_db):
    error = error_of(server, "add", summary="one", project="ok")
    assert error == {"code": "error", "message": "projects need the web app (set CARDS_URL)."}


def test_list(server, cards_db):
    cards_db.add_card(Card("normal one"))
    cards_db.add_card(Card("high one", priority="high"))
    cards_db.add_card(Card("later one", priority="later"))
    cards_db.add_card(Card("done one", state="done"))
    data = ok(server, "list")
    assert data["project"] is None
    assert [c["summary"] for c in data["cards"]] == ["high one", "normal one"]
    assert data["later_count"] == 1


@pytest.mark.parametrize(
    "arguments, summaries, later_count",
    [
        ({"list": "later"}, ["later one"], 0),
        ({"list": "all"}, ["high one", "normal one", "later one"], 0),
        ({"priority": "high"}, ["high one"], 1),
        ({"state": "all"}, ["high one", "normal one", "done one"], 1),
        ({"state": "done"}, ["done one"], 0),
        ({"owner": "anna"}, ["normal one"], 0),
    ],
)
def test_list_options(server, cards_db, arguments, summaries, later_count):
    cards_db.add_card(Card("normal one", owner="anna"))
    cards_db.add_card(Card("high one", priority="high"))
    cards_db.add_card(Card("later one", priority="later"))
    cards_db.add_card(Card("done one", state="done"))
    data = ok(server, "list", **arguments)
    assert [c["summary"] for c in data["cards"]] == summaries
    assert data["later_count"] == later_count


def test_search(server, cards_db):
    cards_db.add_card(Card("fix login", details="on Safari"))
    cards_db.add_card(Card("write docs"))
    data = ok(server, "search", text="safari")
    assert [c["summary"] for c in data["cards"]] == ["fix login"]


def test_details(server, cards_db):
    cards_db.add_card(Card("one", details="the details"))
    card = ok(server, "details", card_id=1)["card"]
    assert card["details"] == "the details"
    assert card["comments"] == []


def test_card_numbers_may_be_strings(server, cards_db):
    cards_db.add_card(Card("one"))
    assert ok(server, "details", card_id="#1")["card"]["id"] == 1


def test_card_not_found(server, cards_db):
    error = error_of(server, "start", card_id=99)
    assert error == {"code": "card_not_found", "message": "Invalid card id 99", "card_id": 99}


@pytest.mark.parametrize("name, state", [("start", "in prog"), ("park", "parked"), ("finish", "done")])
def test_change_state(server, cards_db, name, state):
    cards_db.add_card(Card("one"))
    assert ok(server, name, card_id=1)["card"]["state"] == state
    assert cards_db.get_card(1).state == state


def test_update(server, cards_db):
    cards_db.add_card(Card("one", details="old"))
    card = ok(server, "update", card_id=1, summary="new", owner="anna", state="parked", priority="later")["card"]
    assert (card["summary"], card["owner"], card["state"], card["list"], card["details"]) == (
        "new", "anna", "parked", "later", "old",
    )


def test_update_back_to_normal(server, cards_db):
    cards_db.add_card(Card("one", priority="high"))
    assert ok(server, "update", card_id=1, priority="normal")["card"]["priority"] == "normal"


def test_update_details(server, cards_db):
    cards_db.add_card(Card("one", details="old"))
    assert ok(server, "update", card_id=1, details="new")["card"]["details"] == "new"
    assert ok(server, "update", card_id=1, details="")["card"]["details"] is None


@pytest.mark.parametrize("old, new", [("old", "old\n\nmore"), (None, "more")])
def test_update_append_details(server, cards_db, old, new):
    cards_db.add_card(Card("one", details=old))
    assert ok(server, "update", card_id=1, append_details="more")["card"]["details"] == new


def test_update_needs_a_change(server, cards_db):
    cards_db.add_card(Card("one"))
    assert error_of(server, "update", card_id=1)["code"] == "usage"


def test_update_details_or_append(server, cards_db):
    cards_db.add_card(Card("one"))
    error = error_of(server, "update", card_id=1, details="a", append_details="b")
    assert error == {"code": "usage", "message": "Use only one of details and append_details."}


def test_update_missing_card(server, cards_db):
    assert error_of(server, "update", card_id=5, summary="x")["code"] == "card_not_found"


@pytest.mark.parametrize(
    "name, arguments, feature",
    [("comment", {"card_id": 1, "text": "hi"}, "comments"), ("projects", {}, "projects")],
)
def test_web_app_only(server, cards_db, name, arguments, feature):
    error = error_of(server, name, **arguments)
    assert error == {"code": "error", "message": f"{feature} need the web app (set CARDS_URL)."}


def test_add_and_update_depends_on(server, cards_db):
    cards_db.add_card(Card("first"))
    card = ok(server, "add", summary="second", depends_on=[1])["card"]
    assert (card["depends_on"], card["waiting_on"]) == ([1], [1])
    assert ok(server, "update", card_id=2, depends_on=[])["card"]["depends_on"] == []


def test_depends_on_numbers_may_be_strings(server, cards_db):
    cards_db.add_card(Card("first"))
    assert ok(server, "add", summary="second", depends_on=["#1"])["card"]["depends_on"] == [1]


def test_bad_dependency(server, cards_db):
    error = error_of(server, "add", summary="x", depends_on=[9])
    assert error["code"] == "error"
    assert "9" in error["message"]


def test_finish_remove_links(server, cards_db):
    cards_db.add_card(Card("first"))
    cards_db.add_card(Card("second", depends_on=[1]))
    card = ok(server, "finish", card_id=2, remove_links=True)["card"]
    assert (card["state"], card["depends_on"]) == ("done", [])


def test_next_and_claim(server, cards_db):
    cards_db.add_card(Card("one"))
    cards_db.add_card(Card("two"))
    assert ok(server, "next")["card"]["id"] == 1
    card = ok(server, "next", claim=True, owner="brian")["card"]
    assert (card["id"], card["state"], card["owner"]) == (1, "in prog", "brian")
    assert ok(server, "next")["card"]["id"] == 2


def test_next_nothing_to_pick_up(server, cards_db):
    assert ok(server, "next") == {"card": None}


def test_claim_needs_an_owner_locally(server, cards_db):
    cards_db.add_card(Card("one"))
    assert error_of(server, "next", claim=True)["code"] == "usage"
    assert cards_db.get_card(1).state == "todo"


def test_handoff_and_waiting(server, cards_db):
    cards_db.add_card(Card("pick an auth provider", owner="claude", state="in prog"))
    cards_db.add_card(Card("just parked", owner="brian", state="parked"))
    card = ok(server, "handoff", card_id=1, to="brian", note="Which one, A or B?")["card"]
    assert (card["owner"], card["state"], card["waiting_on_owner"]) == ("brian", "parked", True)
    assert card["handoff"]["note"] == "Which one, A or B?"
    assert [c["id"] for c in ok(server, "waiting")["cards"]] == [1]
    assert [c["id"] for c in ok(server, "waiting", owner="brian")["cards"]] == [1]
    assert ok(server, "waiting", owner="anna")["cards"] == []
    assert [c["id"] for c in ok(server, "list", state="parked", waiting=True)["cards"]] == [1]
    ok(server, "start", card_id=1)
    assert ok(server, "waiting")["cards"] == []


def test_handoff_as_todo(server, cards_db):
    cards_db.add_card(Card("x"))
    assert ok(server, "handoff", card_id=1, to="claude", note="Use B.", todo=True)["card"]["state"] == "todo"


def test_handoff_needs_a_note(server, cards_db):
    cards_db.add_card(Card("x"))
    assert error_of(server, "handoff", card_id=1, to="brian", note="  ")["code"] == "usage"
    assert error_of(server, "handoff", card_id=1, to="brian")["message"] == "handoff needs note."
    assert not cards_db.get_card(1).waiting_on_owner


def test_waiting_project_needs_the_web_app(server, cards_db):
    assert error_of(server, "waiting", project="docs")["message"] == "projects need the web app (set CARDS_URL)."


# Checking arguments


@pytest.mark.parametrize(
    "name, arguments, message",
    [
        ("start", {}, "start needs card_id."),
        ("start", {"id": 1}, "start has no argument 'id'. Its arguments: card_id."),
        ("projects", {"x": 1}, "projects has no argument 'x'. Its arguments: none."),
        ("start", {"card_id": "one"}, "card_id must be a whole number, not 'one'."),
        ("start", {"card_id": True}, "card_id must be a whole number, not True."),
        ("start", {"card_id": "\u00b2"}, "card_id must be a whole number, not '\u00b2'."),
        ("add", {"summary": 5}, "summary must be a string, not 5."),
        ("add", {"summary": "x", "depends_on": 1}, "depends_on must be a list of card numbers, not 1."),
        ("add", {"summary": "x", "depends_on": ["a"]}, "depends_on must be a whole number, not 'a'."),
        ("finish", {"card_id": 1, "remove_links": "yes"}, "remove_links must be true or false, not 'yes'."),
        ("update", {"card_id": 1, "state": "blocked"},
         "state must be one of todo, in prog, parked, done, not 'blocked'."),
    ],
)
def test_bad_arguments(server, cards_db, name, arguments, message):
    assert error_of(server, name, **arguments) == {"code": "usage", "message": message}


def test_arguments_must_be_an_object(server):
    result = request(server, "tools/call", {"name": "list", "arguments": [1]})["result"]
    assert json.loads(result["content"][0]["text"])["error"]["code"] == "usage"


def test_nulls_are_left_out(server, cards_db):
    assert ok(server, "add", summary="one", owner=None)["card"]["owner"] is None


def test_missing_arguments_are_empty(server, cards_db):
    response = request(server, "tools/call", {"name": "list"})
    assert response["result"]["isError"] is False


def test_unexpected_errors_dont_stop_the_server(server, cards_db, monkeypatch):
    def broken(self, card_id, remove_links=False):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr("cards.CardsDB.finish", broken)
    cards_db.add_card(Card("one"))
    assert error_of(server, "finish", card_id=1) == {"code": "error", "message": "RuntimeError: disk on fire"}
    assert request(server, "ping")["result"] == {}


def test_incomplete_web_app_setup(server, monkeypatch):
    monkeypatch.setenv("CARDS_URL", "https://cards.test")
    error = error_of(server, "list")
    assert error == {"code": "error", "message": "CARDS_URL is set, so CARDS_TEAM and CARDS_API_KEY are needed too."}


def test_refuses_plain_http(server, monkeypatch):
    monkeypatch.setenv("CARDS_URL", "http://cards.test")
    monkeypatch.setenv("CARDS_TEAM", "sox")
    monkeypatch.setenv("CARDS_API_KEY", "secret-key")
    assert error_of(server, "list")["message"].startswith("CARDS_URL must start with https://")


def test_every_tool_is_tested():
    assert set(TOOLS) == {
        "list", "search", "details", "add", "update", "start", "park", "finish", "next", "waiting", "handoff",
        "comment", "projects",
    }


def test_an_unexpected_error_is_an_internal_error(server, monkeypatch):
    """No one message may stop the server, and the agent's tools with it."""

    def broken(params):
        raise KeyError("oops")

    monkeypatch.setitem(server._methods, "ping", broken)
    response = request(server, "ping")
    assert response["error"]["code"] == -32603
    assert response["error"]["message"] == "Internal error: KeyError: 'oops'"
    assert request(server, "tools/list")["result"]["tools"]  # still serving


def test_a_database_that_cant_be_opened_is_a_tool_error(cards_db):
    def cant_open(project):
        raise PermissionError(13, "Permission denied", "/home/someone/cards_db")

    server = MCPServer(open_db=cant_open)
    message = error_of(server, "list")["message"]
    assert message.startswith("Can't open the cards database: PermissionError:")
