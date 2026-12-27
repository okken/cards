"""
CardsDB stand-in that uses the Cards web app's API instead of a local file.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

from . import __version__
from .api import (
    HANDOFF_STATES,
    Card,
    CardsException,
    InvalidCardId,
    InvalidDependency,
    MissingNote,
    MissingSummary,
    StillWaiting,
)

__all__ = [
    "RemoteCardsDB",
    "RemoteError",
    "OwnerNotFound",
]


USER_AGENT = f"cards/{__version__}"

# Web app versions before handoff ignore ?waiting=true and have no handoff/ action, which would look like
# "card not found". Their cards have no waiting_on_owner field, which is how the CLI tells.
NO_HANDOFF = (
    "This web app doesn't have handoff and Waiting on me yet, which cards {version} needs for this."
    " Update the web app, or use an older cards."
).format(version=__version__)


class RemoteError(CardsException):
    """The web app couldn't be reached, or refused the request.

    `code` says which: "unreachable", "not_allowed" (API key or team), or "error" (anything else).
    """

    def __init__(self, message: str, code: str = "error"):
        super().__init__(message)
        self.code = code


class OwnerNotFound(CardsException):
    """The owner didn't match exactly one team member.

    `suggestions` is a list of (email, name) pairs the web app thinks were meant.
    """

    def __init__(self, owner: str, message: str, suggestions: list[tuple[str, str]]):
        super().__init__(message)
        self.owner = owner
        self.message = message
        self.suggestions = suggestions


class RemoteCardsDB:
    """Same interface as CardsDB, backed by /a/<team>/api/cards/ on the Cards web app."""

    def __init__(self, url: str, team: str, api_key: str, project: str | None = None):
        """`project` is a project's name, "all", or None for the team's default project."""
        self._url = url.rstrip("/")
        self._team = team
        self._api_key = api_key
        self._project = project or None
        self._base = f"{self._url}/a/{urllib.parse.quote(team)}/api/"
        # The project the last list_cards() showed, as named by the web app (None for "all").
        self.listed_project: str | None = None

    # --- HTTP ---------------------------------------------------------------------

    def _request(self, method: str, path: str = "", params=None, body=None, resource: str = "cards"):
        """Send a request to /api/<resource>/<path>; return (status, parsed JSON body or None)."""
        url = f"{self._base}{resource}/{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        return self._send(method, url, body)

    def _send(self, method: str, url: str, body=None):
        """Send a request to url; return (status, parsed JSON body or None)."""
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Authorization", f"Api-Key {self._api_key}")
        request.add_header("Accept", "application/json")
        # Lets the web app see which CLI versions are in use, and later turn away ones too old to work.
        request.add_header("User-Agent", USER_AGENT)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, _parse(response.read())
        except urllib.error.HTTPError as error:
            with error:
                return error.code, _parse(error.read())
        except urllib.error.URLError as error:
            raise RemoteError(f"Can't reach {self._url}: {error.reason}", code="unreachable") from error

    def _check(self, status: int, payload, card_id: int | None = None, owner: str = ""):
        """Turn error responses into exceptions."""
        if status < 400:
            return
        if status == 404 and card_id is not None:
            raise InvalidCardId(card_id)
        if status in (401, 403):
            raise RemoteError(
                f"Not allowed: check CARDS_API_KEY, and that you're a member of team '{self._team}'.",
                code="not_allowed",
            )
        if status == 404:
            raise RemoteError(self._team_not_found(), code="not_allowed")
        owner_field = next(
            (k for k in ("owner", "to") if isinstance(payload, dict) and isinstance(payload.get(k), dict)), None
        )
        if status == 400 and owner_field:
            owner_error = payload[owner_field]
            raise OwnerNotFound(
                owner=owner,
                message=owner_error.get("detail", "Owner not found."),
                suggestions=[(s["email"], s["name"]) for s in owner_error.get("suggestions", [])],
            )
        if status == 400 and isinstance(payload, dict) and "summary" in payload:
            raise MissingSummary
        if status == 400 and isinstance(payload, dict) and "depends_on" in payload:
            raise InvalidDependency(_message(payload["depends_on"]))
        # Finishing a card still waiting on open cards: from the finish action, or a PATCH to done.
        for key in ("remove_links", "state"):
            if status == 400 and isinstance(payload, dict) and key in payload:
                raise StillWaiting(_message(payload[key]), card_id)
        if status == 400 and isinstance(payload, dict) and "note" in payload:
            raise MissingNote
        if status == 400 and isinstance(payload, dict) and "project" in payload:
            raise RemoteError(_message(payload["project"]))
        if status == 400 and isinstance(payload, dict) and "text" in payload:
            raise RemoteError(_message(payload["text"]))
        if status == 400 and isinstance(payload, dict) and "priority" in payload:
            raise RemoteError(_message(payload["priority"]))
        if status == 400 and isinstance(payload, dict) and "name" in payload:
            raise RemoteError(_message(payload["name"]))
        if status == 400 and isinstance(payload, dict) and "list" in payload:
            raise RemoteError(_message(payload["list"]))
        if status == 400 and isinstance(payload, dict) and "state" in payload:
            raise RemoteError(_message(payload["state"]))
        raise RemoteError(f"Request failed ({status}): {payload}")

    def _team_not_found(self) -> str:
        """The error for a CARDS_TEAM that doesn't match a team, listing the teams the API key can use."""
        message = f"Team '{self._team}' not found at {self._url}."
        hint = (
            "CARDS_TEAM is the team's short name from its web address (/a/<team>/), which can change"
            " when the team is renamed."
        )
        try:
            status, payload = self._send("GET", f"{self._url}/teams/api/teams/")
        except RemoteError:
            status, payload = None, None
        teams = payload.get("results", payload) if isinstance(payload, dict) else payload
        if status != 200 or not isinstance(teams, list) or not teams:
            return f"{message}\n{hint}"
        width = max(len(t["slug"]) for t in teams)
        listed = "\n".join(f"  {t['slug']:<{width}}  ({t['name']})" for t in teams)
        docs = "See the documentation for more details.\n  https://cards.pythontest.com/guide/cli/"
        return f"{message}\n{hint}\nSet CARDS_TEAM to one of your teams:\n{listed}\n{docs}"

    # --- conversion ---------------------------------------------------------------

    @staticmethod
    def _to_card(data: dict) -> Card:
        owner = data.get("owner")
        return Card(
            summary=data["summary"],
            owner=owner["name"] if owner else "",
            state=data["state"],
            details=data.get("details") or None,
            priority=None if data.get("priority", "normal") == "normal" else data["priority"],
            id=data["id"],
            project=data.get("project"),
            # Web apps from before 21-Dec-2026 have no dependencies.
            depends_on=data.get("depends_on", []),
            waiting_on=data.get("waiting_on", []),
            waiting_on_owner=data.get("waiting_on_owner"),  # None from a web app without handoff
            handoff=data.get("handoff"),
        )

    # --- CardsDB interface ----------------------------------------------------------

    def add_card(self, card: Card) -> int:
        """Add a card, return the id of card."""
        if not card.summary:
            raise MissingSummary
        body = {"summary": card.summary, "state": card.state or "todo"}
        if card.owner:
            body["owner"] = card.owner
        if card.details:
            body["details"] = card.details
        if card.priority:
            body["priority"] = card.priority
        if card.depends_on:
            body["depends_on"] = card.depends_on
        project = card.project or (self._project if self._project != "all" else None)
        if project:
            body["project"] = project
        status, payload = self._request("POST", body=body)
        self._check(status, payload, owner=card.owner)
        _check_has_dependencies(body, payload, payload["id"])
        return payload["id"]

    def get_card(self, card_id: int) -> Card:
        """Return a card with a matching id."""
        status, payload = self._request("GET", f"{card_id}/")
        self._check(status, payload, card_id)
        return self._to_card(payload)

    def list_cards(self, owner=None, state=None, search=None, waiting=False):
        """Return a list of cards, following pagination. With waiting, only cards waiting on their owner."""
        params = {}
        if self._project:
            params["project"] = self._project
        if owner is not None:
            params["owner"] = owner
        if state is not None:
            params["state"] = state
        if search:
            params["search"] = search
        if waiting:
            params["waiting"] = "true"
        status, payload = self._request("GET", params=params)
        self._check(status, payload, owner=owner or "")
        self.listed_project = payload.get("project")
        cards = [self._to_card(c) for c in payload["results"]]
        page = 1
        while payload.get("next"):
            page += 1
            status, payload = self._request("GET", params={**params, "page": page})
            self._check(status, payload)
            cards.extend(self._to_card(c) for c in payload["results"])
        if waiting:
            if any(card.waiting_on_owner is None for card in cards):
                raise RemoteError(NO_HANDOFF)
            cards = [card for card in cards if card.waiting_on_owner]
        return cards

    def count(self) -> int:
        """Return the number of cards in db."""
        params = {"project": self._project} if self._project else None
        status, payload = self._request("GET", "count/", params=params)
        self._check(status, payload)
        return payload["count"]

    def next_card(self, owner: str = "", card_list: str = "sooner") -> Card | None:
        """The card to pick up next, or None, as the web app picks it (see CardsDB.next_card). It's for the API
        key's member, so owner is ignored."""
        return self._next("GET", "next/", card_list)

    def claim_next(self, owner: str = "", card_list: str = "sooner") -> Card | None:
        """Start the next card and make the API key's member its owner, in one step on the web app, which gives
        each of several claims at the same time a different card. Returns it, or None. owner is ignored."""
        return self._next("POST", "claim/", card_list)

    def _next(self, method: str, path: str, card_list: str) -> Card | None:
        params = {"list": card_list}
        if self._project:
            params["project"] = self._project
        status, payload = self._request(method, path, params=params)
        if status == 204:
            return None
        if status == 404 and not isinstance(payload, dict):
            # The team's API answers in JSON, so a page that isn't JSON means the route isn't there.
            raise RemoteError(
                "This web app doesn't have `cards next` yet (it needs a web app version from 26-Dec-2026 or later)."
            )
        self._check(status, payload)
        return self._to_card(payload)

    def update_card(self, card_id: int, card_mods: Card) -> None:
        """Update a card with modifications."""
        body = {k: v for k, v in card_mods.to_dict().items() if v is not None and k not in ("id", "waiting_on")}
        status, payload = self._request("PATCH", f"{card_id}/", body=body)
        self._check(status, payload, card_id, owner=body.get("owner", ""))
        _check_has_dependencies(body, payload, card_id)

    def start(self, card_id: int):
        """Set a card state to 'in prog'."""
        status, payload = self._request("POST", f"{card_id}/start/")
        self._check(status, payload, card_id)

    def park(self, card_id: int):
        """Set a card state to 'parked'."""
        status, payload = self._request("POST", f"{card_id}/park/")
        self._check(status, payload, card_id)

    pause = park  # the old name, before 3.3

    def finish(self, card_id: int, remove_links: bool = False):
        """Set a card state to 'done'. The web app refuses a card still waiting on open cards (StillWaiting),
        unless remove_links takes the links to them off."""
        body = {"remove_links": True} if remove_links else None
        status, payload = self._request("POST", f"{card_id}/finish/", body=body)
        self._check(status, payload, card_id)

    def later(self, card_id: int):
        """Move a card to the Later list (priority later)."""
        self.update_card(card_id, Card(state=None, priority="later"))

    def sooner(self, card_id: int):
        """Move a card back to the Sooner list (priority normal)."""
        self.update_card(card_id, Card(state=None, priority="normal"))

    def delete_card(self, card_id: int) -> None:
        """Remove a card from db with given card_id."""
        status, payload = self._request("DELETE", f"{card_id}/")
        self._check(status, payload, card_id)

    def handoff(self, card_id: int, to: str, note: str, state: str = "parked") -> Card:
        """Hand a card to `to` with a note (see CardsDB.handoff); the web app adds the note as a comment and an
        Activity line. Returns the card."""
        if not (note or "").strip():
            raise MissingNote
        if state not in HANDOFF_STATES:
            raise ValueError(f"state must be one of {HANDOFF_STATES}, not {state!r}")
        status, payload = self._request("GET", f"{card_id}/")
        self._check(status, payload, card_id)
        if "waiting_on_owner" not in payload:
            raise RemoteError(NO_HANDOFF)
        body = {"to": to, "note": note, "state": state}
        status, payload = self._request("POST", f"{card_id}/handoff/", body=body)
        self._check(status, payload, card_id, owner=to)
        return self._to_card(payload)

    def add_comment(self, card_id: int, text: str) -> None:
        status, payload = self._request("POST", f"{card_id}/comments/", body={"text": text})
        self._check(status, payload, card_id)

    def list_comments(self, card_id: int) -> list[dict]:
        """A card's comments, oldest first: dicts with text, author (a dict with name and email, or None) and
        created_at."""
        status, payload = self._request("GET", f"{card_id}/comments/")
        self._check(status, payload, card_id)
        return payload

    def list_projects(self) -> list[dict]:
        """The team's projects (default first): dicts with name, is_default and open_cards."""
        status, payload = self._request("GET", resource="projects")
        self._check(status, payload)
        return payload

    def add_project(self, name: str) -> None:
        status, payload = self._request("POST", body={"name": name}, resource="projects")
        self._check(status, payload)

    def delete_all(self) -> None:
        """Not supported: too risky on a shared team."""
        raise RemoteError("delete_all isn't available for the web app.")

    def close(self):
        pass

    @property
    def url(self) -> str:
        return self._url

    @property
    def team(self) -> str:
        return self._team

    @property
    def project(self) -> str | None:
        """The project from -p or CARDS_PROJECT, "all", or None for the team's default project."""
        return self._project

    def path(self):
        return f"{self._url} (team: {self._team})"


def _check_has_dependencies(body: dict, payload, card_id: int) -> None:
    """Web apps from before 21-Dec-2026 ignore depends_on (and save the rest), so say so rather than drop it
    without a word."""
    if "depends_on" in body and "depends_on" not in payload:
        raise RemoteError(
            f"Card {card_id} was saved, but without its dependencies: this web app doesn't have them yet"
            " (they need a web app version from 21-Dec-2026 or later)."
        )


def _message(errors) -> str:
    """A DRF field error (a string or list of strings) as one message."""
    return " ".join(errors) if isinstance(errors, list) else str(errors)


def _parse(raw: bytes):
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return raw.decode(errors="replace")
