"""An MCP server for cards, so agents that prefer tools to a CLI can use the same cards.

Run it with `cards mcp`. It speaks MCP over stdin and stdout: one JSON-RPC 2.0 message per line.
It uses the same database as the CLI (the web app if CARDS_URL is set, otherwise the local file),
opened fresh for every tool call, and returns the same JSON as the CLI's --json.

It's written without the MCP SDK, so cards gains no dependencies. It implements the
initialize-handshake versions of the protocol (2024-11-05 to 2025-11-25), which every MCP
client speaks. Clients that try the newer server/discover first get "method not found",
which tells them to fall back to initialize.
"""
from __future__ import annotations

import json
import os
import re
import sys
from contextlib import redirect_stdout
from dataclasses import dataclass, field
from typing import Callable

import cards
from cards.api import (
    Card,
    CardsException,
    InvalidCardId,
    InvalidDependency,
    MissingNote,
    MissingSummary,
    StillWaiting,
)
from cards.cli import ConfigError, db_from_env
from cards.output import card_to_json
from cards.remote import OwnerNotFound, RemoteCardsDB, RemoteError

# Newest first. The newest is offered when a client asks for a version this server doesn't know.
PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
# Versions whose tool results may carry structuredContent.
STRUCTURED_VERSIONS = ("2025-11-25", "2025-06-18")

# JSON-RPC error codes
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

INSTRUCTIONS = (
    "Cards is a to-do list shared by a developer and their coding agents. Each card has a number, a summary,"
    " a state (todo, in prog, parked or done), an owner, a priority and optional details. Use `list` to see"
    " open cards and `details` to read a card before working on it. `start` a card when you begin it,"
    " `finish` it when it's done, or `park` it when it's stuck. Leave notes for the developer with `comment`"
    " (web app), or with `update` and append_details (local cards have no comments). Check `waiting` at the start"
    " of a session for cards handed to you, and when you need a decision, an answer or a review, `handoff` the"
    " card to the developer with a note instead of stopping silently. Errors come back as"
    ' {"error": {"code": ..., "message": ...}}; owner_not_found lists suggestions to retry with.'
)


class ToolError(CardsException):
    """A tool call that can't be done. `code` is one of the CLI's error codes (see cards.output.EXIT_CODES)."""

    def __init__(self, message: str, code: str = "error", **extra):
        super().__init__(message)
        self.message = message
        self.code = code
        self.extra = extra


class ProtocolError(Exception):
    """A request this server can't answer, sent back as a JSON-RPC error."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# --- the tools --------------------------------------------------------------------


def _string(description: str, enum=None) -> dict:
    schema = {"type": "string", "description": description}
    if enum:
        schema["enum"] = list(enum)
    return schema


CARD_ID = {"type": "integer", "description": "The card's number."}
DEPENDS_ON = {
    "type": "array",
    "items": {"type": "integer"},
    "description": "The numbers of the cards that must be done first.",
}
OWNER = _string("A team member's name or email in the web app (or me); any name for local cards.")
PRIORITY = _string("high, normal or later. Later cards are on the Later list.", ("high", "normal", "later"))
PROJECT = _string("A project's name (web app only). Defaults to CARDS_PROJECT, else the team's default project.")
STATE = _string("todo, in prog, parked or done.", cards.STATES)


@dataclass
class Tool:
    name: str
    description: str
    run: Callable  # run(db, arguments) -> dict
    properties: dict = field(default_factory=dict)
    required: tuple = ()
    read_only: bool = False
    idempotent: bool = False
    # Can undo someone's work, like replacing the details or giving the card away, so clients may ask first.
    destructive: bool = False
    # With the web app and no project given, look in every project (as `cards waiting` does).
    all_projects: bool = False

    def definition(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": {
                "type": "object",
                "properties": self.properties,
                "required": list(self.required),
                "additionalProperties": False,
            },
            "annotations": {
                "readOnlyHint": self.read_only,
                "destructiveHint": self.destructive,
                "idempotentHint": self.read_only or self.idempotent,
                "openWorldHint": False,
            },
        }

    def check(self, arguments) -> dict:
        """The arguments, checked against the schema. Missing optional ones (or nulls) are left out.
        Card numbers may come as strings ("12" or "#12"), as some clients send them that way."""
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            raise ToolError("arguments must be an object.", "usage")
        checked = {}
        for name, value in arguments.items():
            if name not in self.properties:
                known = ", ".join(self.properties) or "none"
                raise ToolError(f"{self.name} has no argument {name!r}. Its arguments: {known}.", "usage")
            if value is None:
                continue
            schema = self.properties[name]
            if schema["type"] == "integer":
                value = _whole_number(name, value)
            elif schema["type"] == "boolean":
                if not isinstance(value, bool):
                    raise ToolError(f"{name} must be true or false, not {value!r}.", "usage")
            elif schema["type"] == "array":
                if not isinstance(value, list):
                    raise ToolError(f"{name} must be a list of card numbers, not {value!r}.", "usage")
                value = [_whole_number(name, n) for n in value]
            elif not isinstance(value, str):
                raise ToolError(f"{name} must be a string, not {value!r}.", "usage")
            if "enum" in schema and value not in schema["enum"]:
                raise ToolError(f"{name} must be one of {', '.join(schema['enum'])}, not {value!r}.", "usage")
            checked[name] = value
        missing = [name for name in self.required if name not in checked]
        if missing:
            raise ToolError(f"{self.name} needs {', '.join(missing)}.", "usage")
        return checked


def _whole_number(name: str, value):
    """A card number. It may come as a string ("12" or "#12"), as some clients send them that way."""
    # [0-9], not str.isdigit(): "²" is a digit to isdigit() but not to int().
    if isinstance(value, str) and re.fullmatch(r"#?[0-9]+", value.strip()):
        value = int(value.strip().lstrip("#"))
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError(f"{name} must be a whole number, not {value!r}.", "usage")
    return value


def _card(db, card_id) -> dict:
    return {"card": card_to_json(db.get_card(card_id))}


def _cards(db, the_cards, later_count) -> dict:
    """A list of cards, as `cards list --json` prints it."""
    return {
        "project": getattr(db, "listed_project", None),
        "cards": [card_to_json(c) for c in sorted(the_cards, key=Card.sort_key)],
        "later_count": later_count,
    }


def _web_app_only(db, feature):
    if not isinstance(db, RemoteCardsDB):
        raise ToolError(f"{feature} need the web app (set CARDS_URL).")


def list_tool(db, args):
    state = args.get("state", "open")
    which = args.get("list", "sooner")
    priority = args.get("priority")
    matching = db.list_cards(
        owner=args.get("owner"), state=None if state in ("open", "all") else state, waiting=args.get("waiting", False)
    )
    if state == "open":
        matching = [c for c in matching if c.state != "done"]
    if priority:
        shown = [c for c in matching if (c.priority or "normal") == priority]
    elif which == "all":
        shown = matching
    else:
        shown = [c for c in matching if c.later == (which == "later")]
    shown_ids = {c.id for c in shown}
    later_count = sum(1 for c in matching if c.later and c.id not in shown_ids)
    return _cards(db, shown, later_count)


def search_tool(db, args):
    return _cards(db, db.list_cards(search=args["text"]), later_count=0)


def details_tool(db, args):
    card = db.get_card(args["card_id"])
    comments = db.list_comments(card.id) if isinstance(db, RemoteCardsDB) else []
    return {
        "card": {
            **card_to_json(card),
            "comments": [
                {
                    "author": c["author"]["name"] if c.get("author") else None,
                    "created_at": c["created_at"],
                    "text": c["text"],
                }
                for c in comments
            ],
        }
    }


def add_tool(db, args):
    priority = args.get("priority")
    card_id = db.add_card(
        Card(
            args["summary"],
            args.get("owner"),
            state="todo",
            details=args.get("details") or None,
            priority=None if priority == "normal" else priority,
            depends_on=args.get("depends_on"),
        )
    )
    return _card(db, card_id)


UPDATE_FIELDS = ("summary", "owner", "state", "priority", "project", "details", "append_details", "depends_on")


def update_tool(db, args):
    card_id = args["card_id"]
    if not any(name in args for name in UPDATE_FIELDS):
        raise ToolError(f"Give at least one of {', '.join(UPDATE_FIELDS)} to change.", "usage")
    if "details" in args and "append_details" in args:
        raise ToolError("Use only one of details and append_details.", "usage")
    if "append_details" in args:
        db.append_details(card_id, args["append_details"])
    db.update_card(
        card_id,
        Card(
            args.get("summary"),
            args.get("owner"),
            state=args.get("state"),
            details=args.get("details"),
            priority=args.get("priority"),
            project=args.get("project"),
            depends_on=args.get("depends_on"),
        ),
    )
    return _card(db, card_id)


def state_tool(method_name):
    def run(db, args):
        getattr(db, method_name)(args["card_id"])
        return _card(db, args["card_id"])

    return run


def finish_tool(db, args):
    db.finish(args["card_id"], remove_links=args.get("remove_links", False))
    return _card(db, args["card_id"])


def next_tool(db, args):
    """The card to pick up next, or with claim, start it and own it, as `cards next [--claim] --json`."""
    web_app = isinstance(db, RemoteCardsDB)
    owner = args.get("owner")
    if web_app and owner is not None:
        raise ToolError(
            "owner is for the local database. With the web app, next is for you (the API key's member),"
            " and claim makes you the owner.",
            "usage",
        )
    if args.get("claim") and not web_app and not owner:
        raise ToolError("claim on the local database needs owner, the card's new owner.", "usage")
    card_list = args.get("list", "sooner")
    card = db.claim_next(owner or "", card_list) if args.get("claim") else db.next_card(owner or "", card_list)
    return {"card": card_to_json(card) if card else None}


def waiting_tool(db, args):
    """Cards handed over and waiting on their owner, as `cards waiting --json`: in every project, on both lists."""
    owner = args.get("owner")
    if owner is None and isinstance(db, RemoteCardsDB):
        owner = "me"
    found = [c for c in db.list_cards(owner=owner, waiting=True) if c.state != "done"]
    return _cards(db, found, later_count=0)


def handoff_tool(db, args):
    card = db.handoff(args["card_id"], args["to"], args["note"], state="todo" if args.get("todo") else "parked")
    return {"card": card_to_json(card)}


def comment_tool(db, args):
    _web_app_only(db, "comments")
    db.add_comment(args["card_id"], args["text"])
    return _card(db, args["card_id"])


def projects_tool(db, args):
    _web_app_only(db, "projects")
    return {"projects": db.list_projects()}


TOOLS = {
    tool.name: tool
    for tool in [
        Tool(
            "list",
            "List cards, highest priority first. By default: open cards (not done) on the Sooner list."
            " later_count says how many matching cards are on the Later list but not shown.",
            list_tool,
            {
                "owner": OWNER,
                "state": _string("open (everything but done, the default), all, or one state.",
                                 ("open", "all", *cards.STATES)),
                "list": _string("sooner (the default), later, or all (both lists).", ("sooner", "later", "all")),
                "priority": _string("Only cards with this priority, on either list.", ("high", "normal", "later")),
                "project": _string("A project's name, or all (web app only). Defaults to CARDS_PROJECT."),
                "waiting": {
                    "type": "boolean",
                    "description": "Only cards handed to their owner and waiting on them (see handoff).",
                },
            },
            read_only=True,
        ),
        Tool(
            "search",
            "Find cards with every word of text in their summary or details, in any state, on either list.",
            search_tool,
            {"text": _string("The words to look for."), "project": PROJECT},
            required=("text",),
            read_only=True,
        ),
        Tool(
            "details",
            "Read one card: its fields, its details, and its comments (web app).",
            details_tool,
            {"card_id": CARD_ID},
            required=("card_id",),
            read_only=True,
        ),
        Tool(
            "add",
            "Add a card in the todo state. Returns the new card, with its number.",
            add_tool,
            {
                "summary": _string("A one-line summary."),
                "owner": OWNER,
                "details": _string("Longer notes, in Markdown."),
                "priority": PRIORITY,
                "project": PROJECT,
                "depends_on": DEPENDS_ON,
            },
            required=("summary",),
        ),
        Tool(
            "update",
            "Change a card's fields. Give only the ones to change. details replaces the details;"
            " append_details adds a blank line and the text to the end. Returns the card.",
            update_tool,
            {
                "card_id": CARD_ID,
                "summary": _string("A new summary."),
                "owner": OWNER,
                "state": STATE,
                "priority": PRIORITY,
                "project": _string("Move the card to this project (web app only)."),
                "details": _string("New details, replacing the old ones. An empty string clears them."),
                "append_details": _string("Text to add to the end of the details."),
                "depends_on": {
                    **DEPENDS_ON,
                    "description": "Replaces the cards that must be done first; [] clears them.",
                },
            },
            required=("card_id",),
            destructive=True,
        ),
        Tool("start", "Set a card's state to in prog. Returns the card.", state_tool("start"),
             {"card_id": CARD_ID}, required=("card_id",), idempotent=True),
        Tool("park", "Set a card's state to parked, for a card that's stuck. Returns the card.", state_tool("park"),
             {"card_id": CARD_ID}, required=("card_id",), idempotent=True),
        Tool(
            "finish",
            "Set a card's state to done. Returns the card. The web app won't finish a card that's still waiting"
            " on cards that aren't done, unless remove_links takes the links to them off.",
            finish_tool,
            {
                "card_id": CARD_ID,
                "remove_links": {
                    "type": "boolean",
                    "description": "If it's still waiting on cards that aren't done, stop depending on them.",
                },
            },
            required=("card_id",),
            idempotent=True,
        ),
        Tool(
            "next",
            "The card to pick up next: the top to-do card that's yours or no one's and isn't waiting on other"
            " cards. With claim, start it and make it yours in one step; several agents can claim at once and"
            ' each gets a different card. Returns {"card": ...}, null when there\'s none.',
            next_tool,
            {
                "claim": {"type": "boolean", "description": "Start the card and make it yours."},
                "owner": _string("Local database only: who is picking up. Their cards count too; claim needs it."),
                "list": _string("sooner (the default), later, or all (both lists).", ("sooner", "later", "all")),
                "project": PROJECT,
            },
        ),
        Tool(
            "waiting",
            "Cards handed over and waiting on their owner: you (the API key's member) by default with the web app,"
            " everyone's on a local database. In every project and on both lists, each with its handoff (who, when"
            " and the note). Check it at the start of a session.",
            waiting_tool,
            {
                "owner": OWNER,
                "project": _string("Only this project (web app only). Defaults to all projects."),
            },
            read_only=True,
            all_projects=True,
        ),
        Tool(
            "handoff",
            "Hand a card to someone with a note: they own it, it's parked (or todo), and it shows under their"
            " waiting cards. Use it when you need a decision, an answer or a review, and to hand work back."
            " Starting or finishing the card, or giving it another owner, takes it off their waiting list."
            " Returns the card.",
            handoff_tool,
            {
                "card_id": CARD_ID,
                "to": _string("Who to hand it to: a team member's name or email in the web app, or me."),
                "note": _string("What they're asked to do: a question, a decision, a review. Markdown."),
                "todo": {"type": "boolean", "description": "Hand it over as todo instead of parked."},
            },
            required=("card_id", "to", "note"),
            destructive=True,
        ),
        Tool(
            "comment",
            "Add a comment to a card (web app only). Returns the card.",
            comment_tool,
            {"card_id": CARD_ID, "text": _string("The comment, in Markdown.")},
            required=("card_id", "text"),
        ),
        Tool(
            "projects",
            "List the team's projects, default first, with their open card counts (web app only).",
            projects_tool,
            read_only=True,
        ),
    ]
}


# --- the server -------------------------------------------------------------------


def _response(request_id, result) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


class MCPServer:
    """Answers MCP requests with the cards tools. open_db(project) opens the database for each tool call."""

    def __init__(self, open_db: Callable = db_from_env):
        self._open_db = open_db
        self.protocol_version = PROTOCOL_VERSIONS[0]
        self._methods = {
            "initialize": self.initialize,
            "ping": lambda params: {},
            "tools/list": lambda params: {"tools": [tool.definition() for tool in TOOLS.values()]},
            "tools/call": self.call_tool,
        }

    def serve(self, stdin=None, stdout=None) -> None:
        """Answer requests, one JSON message per line, until stdin closes.

        Anything printed while a request runs goes to stderr, so stdout carries only MCP messages."""
        if stdin is None:
            stdin = sys.stdin
            # MCP messages are UTF-8, whatever the locale
            getattr(stdin, "reconfigure", lambda **kwargs: None)(encoding="utf-8")
        stdout = stdout or sys.stdout
        while line := stdin.readline():
            if not line.strip():
                continue
            try:
                message = json.loads(line)
            except ValueError:
                response = _error(None, PARSE_ERROR, "Parse error: each line must be one JSON message.")
            else:
                with redirect_stdout(sys.stderr):
                    response = self.handle(message)
            if response is not None:
                stdout.write(json.dumps(response) + "\n")
                stdout.flush()

    def handle(self, message):
        """The response to one JSON-RPC message (or batch), or None for notifications and responses."""
        if isinstance(message, list) and message:
            responses = [r for r in map(self.handle, message) if r is not None]
            return responses or None
        if not isinstance(message, dict):
            return _error(None, INVALID_REQUEST, "Invalid request.")
        if "method" not in message and ("result" in message or "error" in message):
            return None  # a response; this server sends no requests, so there's nothing to match it to
        request_id = message.get("id")
        if message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            return _error(request_id, INVALID_REQUEST, "Invalid request.")
        if "id" not in message:
            return None  # a notification, like notifications/initialized or notifications/cancelled
        method = self._methods.get(message["method"])
        if method is None:
            return _error(request_id, METHOD_NOT_FOUND, f"Method not found: {message['method']}")
        params = message.get("params") or {}
        if not isinstance(params, dict):
            return _error(request_id, INVALID_PARAMS, "params must be an object.")
        try:
            return _response(request_id, method(params))
        except ProtocolError as exc:
            return _error(request_id, exc.code, exc.message)
        except Exception as exc:  # noqa: BLE001 - the last resort: no one message may stop the server
            return _error(request_id, INTERNAL_ERROR, f"Internal error: {type(exc).__name__}: {exc}")

    def initialize(self, params) -> dict:
        requested = params.get("protocolVersion")
        self.protocol_version = requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        return {
            "protocolVersion": self.protocol_version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "cards", "version": cards.__version__},
            "instructions": INSTRUCTIONS,
        }

    def call_tool(self, params) -> dict:
        tool = TOOLS.get(params.get("name"))
        if tool is None:
            raise ProtocolError(INVALID_PARAMS, f"Unknown tool: {params.get('name')}. Tools: {', '.join(TOOLS)}.")
        try:
            data, is_error = self.run_tool(tool, params.get("arguments")), False
        except ToolError as exc:
            data, is_error = {"error": {"code": exc.code, "message": exc.message, **exc.extra}}, True
        result = {"content": [{"type": "text", "text": json.dumps(data)}], "isError": is_error}
        if self.protocol_version in STRUCTURED_VERSIONS:
            result["structuredContent"] = data
        return result

    def run_tool(self, tool: Tool, arguments) -> dict:
        """Run a tool; its errors (and the database's) come out as ToolError, with the CLI's error codes."""
        args = tool.check(arguments)
        project = args.get("project") if "project" in tool.properties else None
        if project is None and tool.all_projects and os.getenv("CARDS_URL"):
            project = "all"
        try:
            db = self._open_db(project)
        except ConfigError as exc:
            raise ToolError(str(exc)) from exc
        except Exception as exc:  # like a cards_db folder it can't create: this call fails, the server goes on
            raise ToolError(f"Can't open the cards database: {type(exc).__name__}: {exc}") from exc
        try:
            return tool.run(db, args)
        except ToolError:
            raise
        except InvalidCardId as exc:
            card_id = exc.args[0] if exc.args else None
            raise ToolError(f"Invalid card id {card_id}", "card_not_found", card_id=card_id) from exc
        except OwnerNotFound as exc:
            suggestions = [{"email": email, "name": name} for email, name in exc.suggestions]
            raise ToolError(exc.message, "owner_not_found", owner=exc.owner, suggestions=suggestions) from exc
        except MissingSummary as exc:
            raise ToolError("A card needs a summary.") from exc
        except InvalidDependency as exc:
            raise ToolError(str(exc)) from exc
        except MissingNote as exc:
            raise ToolError("A handoff needs a note saying what they're asked to do.", "usage") from exc
        except StillWaiting as exc:
            message = f"{exc} To do that and finish it, call finish with remove_links: true."
            raise ToolError(message, card_id=exc.card_id) from exc
        except RemoteError as exc:
            raise ToolError(str(exc), exc.code) from exc
        except Exception as exc:  # keep serving: one bad call shouldn't stop the agent's whole session
            raise ToolError(f"{type(exc).__name__}: {exc}") from exc
        finally:
            db.close()


if __name__ == "__main__":
    MCPServer().serve()
