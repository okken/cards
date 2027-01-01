import difflib

import pytest
from cards.remote import RemoteCardsDB

ME = "brian@example.com"
MEMBERS = {
    "brian@example.com": "Brian Okken",
    "anna@example.com": "Anna Smith",
    "anne@example.com": "Anne Jones",
}


class FakeCardsAPI:
    """In-memory stand-in for the web app's /a/<team>/api/cards/ endpoints.

    Mimics the responses RemoteCardsDB relies on, including owner
    "did you mean" errors and pagination.
    """

    page_size = 2
    # False acts like a web app from before handoff: no waiting_on_owner or handoff fields, no handoff/ action, and
    # ?waiting=true ignored.
    handoff_supported = True

    def __init__(self):
        self.cards = {}
        self.last_number = 0
        self.status_override = None
        self.requests = []
        self.projects = ["General"]  # the first is the default
        self.has_dependencies = True  # False acts like a web app from before 21-Dec-2026
        self.has_next = True  # False acts like a web app from before 26-Dec-2026 (no next/ or claim/)

    def _project(self, text):
        """(project name, error) for a project name, "" for the default."""
        if not text:
            return self.projects[0], None
        for name in self.projects:
            if name.lower() == text.lower():
                return name, None
        return None, {"project": [f"No project named '{text}'. Projects: {', '.join(self.projects)}."]}

    # owner matching, roughly like the web app
    def _names(self, email):
        name = MEMBERS[email]
        return {email, email.split("@")[0], name.lower(), name.split()[0].lower()}

    def _resolve(self, text):
        text = text.strip().lower()
        if text == "me":
            return ME, None
        exact = [e for e in MEMBERS if text in self._names(e)]
        if len(exact) == 1:
            return exact[0], None
        close = exact or [
            e
            for e in MEMBERS
            if max(difflib.SequenceMatcher(None, text, n).ratio() for n in self._names(e))
            >= 0.6
        ]
        error = {
            "owner": {
                "detail": f"'{text}' doesn't match exactly one team member.",
                "suggestions": [{"email": e, "name": MEMBERS[e]} for e in close],
            }
        }
        return None, error

    def _dependencies(self, numbers, number=None):
        """(numbers, error) for depends_on, checked roughly like the web app (no circle check)."""
        for n in numbers:
            if n not in self.cards:
                return None, {"depends_on": [f"There's no card {n}."]}
            if n == number:
                return None, {"depends_on": ["A card can't depend on itself."]}
        return sorted(numbers), None

    @staticmethod
    def _still_waiting(number, waiting):
        """The web app's message for finishing a card that's still waiting on open cards."""
        numbers = ", ".join(str(n) for n in waiting)
        return f"Card {number} is still waiting on {numbers}. Remove those links to finish it."

    def _data(self, number):
        card = self.cards[number]
        owner = card["owner"]
        data = self._card_data(number, card, owner)
        if self.has_dependencies:
            depends_on = [n for n in card.get("depends_on", []) if n in self.cards]  # deleted cards are hidden
            data["depends_on"] = depends_on
            done = card["state"] == "done"
            data["waiting_on"] = [] if done else [n for n in depends_on if self.cards[n]["state"] != "done"]
        return data

    def _card_data(self, number, card, owner):
        return {
            "id": number,
            "summary": card["summary"],
            "owner": {"id": 1, "email": owner, "name": MEMBERS[owner]} if owner else None,
            "state": card["state"],
            "details": card.get("details", ""),
            "priority": card.get("priority", "normal"),
            "project": card.get("project", "General"),
            **(
                {"waiting_on_owner": card.get("waiting", False), "handoff": card.get("handoff")}
                if self.handoff_supported
                else {}
            ),
        }

    def _handoff(self, number, body):
        """POST <number>/handoff/, like the web app: the note becomes a comment by the API key's user (Brian)."""
        note = (body.get("note") or "").strip()
        if not note:
            return 400, {"note": ["A handoff needs a note saying what you're asking for."]}
        owner, error = self._resolve(body.get("to") or "")
        if error:
            return 400, {"to": error["owner"]}
        if body.get("state", "parked") not in ("parked", "todo"):
            return 400, {"state": [f"\"{body['state']}\" is not a valid choice."]}
        card = self.cards[number]
        by = {"id": 1, "email": ME, "name": MEMBERS[ME]}
        card.update(owner=owner, state=body.get("state", "parked"), waiting=True)
        card["handoff"] = {"by": by, "at": "2026-12-22T16:10:00Z", "note": note}
        card.setdefault("comments", []).append(
            {"id": len(card["comments"]) + 1, "text": note, "author": by, "created_at": "2026-12-22T16:10:00Z"}
        )
        return 200, self._data(number)

    def _filtered(self, params):
        ranks = {"high": 0, "normal": 1, "later": 2}
        numbers = sorted(self.cards, key=lambda n: (ranks[self.cards[n].get("priority", "normal")], n))
        if params.get("project") != "all":
            project, error = self._project(params.get("project", ""))
            if error:
                return None, error
            numbers = [n for n in numbers if self.cards[n].get("project", "General") == project]
        owner = params.get("owner")
        if owner == "none":
            numbers = [n for n in numbers if self.cards[n]["owner"] is None]
        elif owner:
            email, error = self._resolve(owner)
            if error:
                return None, error
            numbers = [n for n in numbers if self.cards[n]["owner"] == email]
        if params.get("waiting") == "true" and self.handoff_supported:
            numbers = [n for n in numbers if self.cards[n].get("waiting")]
        state = params.get("state", "all")
        if state != "all":
            numbers = [n for n in numbers if self.cards[n]["state"] == state]
        for word in params.get("search", "").lower().split():
            numbers = [
                n
                for n in numbers
                if word in (self.cards[n]["summary"] + "\n" + (self.cards[n].get("details") or "")).lower()
                or word == str(n)
            ]
        return numbers, None

    def _next(self, method, path, params):
        """next/ (GET) and claim/ (POST): the first to-do card owned by no one or by ME that isn't waiting."""
        if not self.has_next:
            return 404, "<h1>Not Found</h1>"
        if (method, path) not in (("GET", "next/"), ("POST", "claim/")):
            return 405, {"detail": f'Method "{method}" not allowed.'}  # pragma: no cover
        card_list = params.get("list", "sooner")
        if card_list not in ("sooner", "later", "all"):
            return 400, {"list": [f'"{card_list}" isn\'t a list. Use "sooner", "later" or "all".']}
        numbers, error = self._filtered({"project": params.get("project", ""), "state": "todo"})
        if error:
            return 400, error
        for number in numbers:
            card, data = self.cards[number], self._data(number)
            on_list = card_list == "all" or (card.get("priority") == "later") == (card_list == "later")
            if card["owner"] in (None, ME) and not data.get("waiting_on") and on_list:
                if method == "POST":
                    card.update(state="in prog", owner=ME)
                return 200, self._data(number)
        return 204, None

    def request(self, method, path="", params=None, body=None, resource="cards"):
        self.requests.append((method, path, params, body))
        if self.status_override:
            return self.status_override, {"detail": "nope"}
        params = params or {}
        if resource == "projects":
            if method == "POST":
                if any(n.lower() == body["name"].lower() for n in self.projects):
                    return 400, {"name": [f"There's already a project named '{body['name']}'."]}
                self.projects.append(body["name"])
                return 201, {"name": body["name"]}
            return 200, [
                {
                    "name": name,
                    "is_default": i == 0,
                    "open_cards": sum(
                        1
                        for c in self.cards.values()
                        if c.get("project", "General") == name and c["state"] != "done"
                    ),
                }
                for i, name in enumerate(self.projects)
            ]
        if path == "" and method == "GET":
            numbers, error = self._filtered(params)
            if error:
                return 400, error
            page = int(params.get("page", 1))
            start = (page - 1) * self.page_size
            chunk = numbers[start : start + self.page_size]
            has_next = start + self.page_size < len(numbers)
            listed = None
            if params.get("project") != "all":
                listed = self._project(params.get("project", ""))[0]
            return 200, {
                "count": len(numbers),
                "next": "more" if has_next else None,
                "results": [self._data(n) for n in chunk],
                "project": listed,
            }
        if path == "" and method == "POST":
            if not body.get("summary"):
                return 400, {"summary": ["This field may not be blank."]}
            owner = None
            if body.get("owner"):
                owner, error = self._resolve(body["owner"])
                if error:
                    return 400, error
            project, error = self._project(body.get("project", ""))
            if error:
                return 400, error
            depends_on, error = self._dependencies(body.get("depends_on", []))
            if error and self.has_dependencies:
                return 400, error
            self.last_number += 1
            self.cards[self.last_number] = {
                "project": project,
                "summary": body["summary"],
                "owner": owner,
                "state": body.get("state", "todo"),
                "details": body.get("details", ""),
                "priority": body.get("priority", "normal"),
            }
            if self.has_dependencies:
                self.cards[self.last_number]["depends_on"] = depends_on
            return 201, self._data(self.last_number)
        if path.endswith("/comments/"):
            number = int(path.split("/")[0])
            if number not in self.cards:
                return 404, {"detail": "Not found."}
            comments = self.cards[number].setdefault("comments", [])
            if method == "GET":
                return 200, comments
            if not body.get("text", "").strip():
                return 400, {"text": ["A comment needs some text."]}
            comment = {
                "id": len(comments) + 1,
                "text": body["text"],
                "author": {"id": 1, "email": "brian@example.com", "name": "Brian Okken"},
                "created_at": "2026-11-25T17:03:12.123456Z",
            }
            comments.append(comment)
            return 201, comment
        if path in ("next/", "claim/"):
            return self._next(method, path, params)
        if path == "count/":
            return 200, {"count": len(self.cards)}

        number_str, _, action = path.rstrip("/").partition("/")
        number = int(number_str)
        if number not in self.cards:
            return 404, {"detail": "Not found."}
        if action == "finish" and method == "POST" and self.has_dependencies:
            waiting = self._data(number)["waiting_on"]
            if waiting and not (body or {}).get("remove_links"):
                return 400, {"remove_links": [self._still_waiting(number, waiting)]}
            self.cards[number]["depends_on"] = [n for n in self.cards[number].get("depends_on", []) if n not in waiting]
        if action == "handoff" and method == "POST" and self.handoff_supported:
            return self._handoff(number, body)
        if action in ("start", "park", "finish") and method == "POST":
            self.cards[number]["state"] = {"start": "in prog", "park": "parked", "finish": "done"}[action]
            if action != "park":
                self.cards[number]["waiting"] = False
            return 200, self._data(number)
        if action:
            return 404, {"detail": "Not found."}
        if method == "GET":
            return 200, self._data(number)
        if method == "PATCH":
            if "owner" in body:
                owner, error = self._resolve(body["owner"])
                if error:
                    return 400, error
                body = {**body, "owner": owner}
            if body.get("priority", "normal") not in ("high", "normal", "later"):
                return 400, {"priority": [f"\"{body['priority']}\" is not a valid choice."]}
            if "project" in body:
                project, error = self._project(body["project"])
                if error:
                    return 400, error
                body = {**body, "project": project}
            if body.get("state") == "done" and self.has_dependencies:
                kept = body.get("depends_on", self.cards[number].get("depends_on", []))
                waiting = [n for n in kept if n in self.cards and self.cards[n]["state"] != "done"]
                if waiting:
                    return 400, {"state": [self._still_waiting(number, waiting)]}
            if "depends_on" in body:
                if not self.has_dependencies:
                    body = {k: v for k, v in body.items() if k != "depends_on"}
                else:
                    depends_on, error = self._dependencies(body["depends_on"], number)
                    if error:
                        return 400, error
                    body = {**body, "depends_on": depends_on}
            if body.get("owner", self.cards[number]["owner"]) != self.cards[number]["owner"] or body.get(
                "state"
            ) in ("in prog", "done"):
                self.cards[number]["waiting"] = False
            self.cards[number].update(body)
            return 200, self._data(number)
        if method == "DELETE":
            del self.cards[number]
            return 204, None
        raise AssertionError(f"unexpected request {method} {path}")  # pragma: no cover


@pytest.fixture
def fake_api(monkeypatch):
    """Route every RemoteCardsDB request to an in-memory FakeCardsAPI."""
    api = FakeCardsAPI()

    def fake_request(self, method, path="", params=None, body=None, resource="cards"):
        return api.request(method, path, params, body, resource)

    monkeypatch.setattr(RemoteCardsDB, "_request", fake_request)
    # Asked when a card isn't found, to tell a wrong CARDS_TEAM from a wrong card number.
    monkeypatch.setattr(RemoteCardsDB, "_teams", lambda self: [{"slug": "sox", "name": "Red Sox"}])
    return api


@pytest.fixture
def remote_db(fake_api):
    return RemoteCardsDB("https://cards.test", "sox", "secret-key")


@pytest.fixture
def remote_env(fake_api, monkeypatch):
    """Point the CLI at the (fake) web app."""
    monkeypatch.setenv("CARDS_URL", "https://cards.test")
    monkeypatch.setenv("CARDS_TEAM", "sox")
    monkeypatch.setenv("CARDS_API_KEY", "secret-key")
    return fake_api
