"""
RemoteCardsDB's HTTP layer, against a tiny local server.
"""
import http.client
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import cards
from cards import InvalidCardId, MissingSummary
from cards.remote import RemoteCardsDB, RemoteError, _parse, check_url


class Handler(BaseHTTPRequestHandler):
    seen = []
    user_agents = []
    redirect_to = ""  # set to answer every request with a redirect to the same path there

    def _reply(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self):
        self.send_response(302)
        self.send_header("Location", self.redirect_to + self.path)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self.seen.append(("GET", self.path, self.headers["Authorization"], None))
        self.user_agents.append(self.headers["User-Agent"])
        if self.redirect_to:
            self._redirect()
        elif self.path == "/teams/api/teams/":
            self._reply(200, {"results": [{"name": "Red Sox", "slug": "sox"}, {"name": "Yankees", "slug": "yanks"}]})
        elif self.path.startswith("/a/gone/"):
            self._reply(404, {"detail": "Not found."})
        else:
            self._reply(200, {"count": 7})

    def do_POST(self):
        length = int(self.headers["Content-Length"])
        body = json.loads(self.rfile.read(length))
        self.seen.append(("POST", self.path, self.headers["Authorization"], body))
        if self.redirect_to:
            self._redirect()
        else:
            self._reply(400, {"summary": ["This field may not be blank."]})

    def log_message(self, *args):
        pass


class Elsewhere(Handler):
    """Another server, where a redirect points."""

    seen = []
    user_agents = []


def serve(handler):
    handler.seen = []
    handler.user_agents = []
    handler.redirect_to = ""
    httpd = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


@pytest.fixture
def server():
    httpd = serve(Handler)
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def elsewhere():
    httpd = serve(Elsewhere)
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


def test_request_url_and_auth(server):
    db = RemoteCardsDB(server + "/", "sox", "secret-key")
    assert db.count() == 7
    assert Handler.seen == [("GET", "/a/sox/api/cards/count/", "Api-Key secret-key", None)]


def test_json_body_and_error_status(server):
    db = RemoteCardsDB(server, "sox", "secret-key")
    status, payload = db._request("POST", body={"summary": ""})
    assert status == 400
    assert payload == {"summary": ["This field may not be blank."]}
    assert Handler.seen[0][3] == {"summary": ""}


def test_cannot_connect():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]  # nothing listens here once the socket closes
    db = RemoteCardsDB(f"http://127.0.0.1:{port}", "sox", "secret-key")
    with pytest.raises(RemoteError, match="Can't reach"):
        db.count()


def test_query_params_are_encoded(server):
    db = RemoteCardsDB(server, "sox", "secret-key")
    db._request("GET", params={"state": "open", "owner": "a b"})
    assert Handler.seen[0][1] == "/a/sox/api/cards/?state=open&owner=a+b"


@pytest.mark.parametrize(
    "status, payload, error, match",
    [
        (404, None, RemoteError, "Team 'sox' not found"),
        (400, {"summary": ["required"]}, MissingSummary, None),
        (304, None, RemoteError, r"Request failed \(304\)"),
        (200, "<html>Sign in to the Wi-Fi</html>", RemoteError, "didn't answer in JSON"),
        (500, "oops", RemoteError, r"Request failed \(500\): oops"),
    ],
)
def test_check_errors(status, payload, error, match, monkeypatch):
    # No teams list to offer (see test_team_not_found_lists_teams)
    monkeypatch.setattr(RemoteCardsDB, "_send", lambda self, method, url, body=None: (404, None))
    db = RemoteCardsDB("https://cards.test", "sox", "secret-key")
    with pytest.raises(error, match=match):
        db._check(status, payload)


def test_parse_empty_and_non_json():
    assert _parse(b"") is None
    assert _parse(b"<html>Bad Gateway</html>") == "<html>Bad Gateway</html>"


def test_user_agent_names_the_cli_version(server):
    RemoteCardsDB(server, "sox", "secret-key").count()
    assert Handler.user_agents == [f"cards/{cards.__version__}"]


def test_team_not_found_lists_teams(server):
    """A renamed team gets a new short name, so a 404 for the team lists the ones the key can use."""
    db = RemoteCardsDB(server, "gone", "secret-key")
    with pytest.raises(RemoteError) as excinfo:
        db.count()
    message = str(excinfo.value)
    assert message.startswith("Team 'gone' not found")
    assert "CARDS_TEAM is the team's short name" in message
    assert "  sox    (Red Sox)\n  yanks  (Yankees)" in message
    assert Handler.seen[-1][:3] == ("GET", "/teams/api/teams/", "Api-Key secret-key")


def test_team_not_found_without_a_teams_list(monkeypatch):
    monkeypatch.setattr(RemoteCardsDB, "_send", lambda self, method, url, body=None: (401, None))
    db = RemoteCardsDB("https://cards.test", "gone", "secret-key")
    with pytest.raises(RemoteError) as excinfo:
        db._check(404, None)
    assert "CARDS_TEAM is the team's short name" in str(excinfo.value)
    assert "one of your teams" not in str(excinfo.value)


def test_team_not_found_when_the_teams_list_cant_be_reached(monkeypatch):
    def unreachable(self, method, url, body=None):
        raise RemoteError("Can't reach https://cards.test")

    monkeypatch.setattr(RemoteCardsDB, "_send", unreachable)
    db = RemoteCardsDB("https://cards.test", "gone", "secret-key")
    with pytest.raises(RemoteError) as excinfo:
        db._check(404, None)
    assert "CARDS_TEAM is the team's short name" in str(excinfo.value)


# --- only https, and no redirects: the API key goes only where CARDS_URL points --------


@pytest.mark.parametrize(
    "url", ["https://cards.test", "https://cards.test:8443/", "http://localhost:8000", "http://127.0.0.1:8000"]
)
def test_allowed_urls(url):
    check_url(url)


@pytest.mark.parametrize("url", ["http://cards.test", "ftp://cards.test", "cards.test", "https://", ""])
def test_refused_urls(url):
    with pytest.raises(ValueError, match="CARDS_URL must start with https://"):
        RemoteCardsDB(url, "sox", "secret-key")


def test_redirect_to_another_host_is_refused(server, elsewhere):
    """urllib would send the Authorization header along to the other host."""
    Handler.redirect_to = elsewhere
    db = RemoteCardsDB(server, "sox", "secret-key")
    with pytest.raises(RemoteError, match=f"CARDS_URL redirects to {elsewhere}. Set CARDS_URL to that"):
        db.count()
    assert len(Handler.seen) == 1
    assert Elsewhere.seen == []  # the API key didn't go there


def test_redirected_post_is_an_error_not_a_get(server, elsewhere):
    """urllib would follow a 302 on a POST with a GET and no body, so an add would quietly add nothing."""
    Handler.redirect_to = elsewhere
    db = RemoteCardsDB(server, "sox", "secret-key")
    with pytest.raises(RemoteError, match="CARDS_URL redirects to"):
        db.add_card(cards.Card("lost?"))
    assert [method for method, *_ in Handler.seen] == ["POST"]
    assert Elsewhere.seen == []


@pytest.mark.parametrize(
    "location, message",
    [
        ("https://www.cards.test/a/sox/api/cards/count/", "CARDS_URL redirects to https://www.cards.test. Set"),
        ("/login/?next=/a/sox/", "redirects to https://cards.test/login/, and cards doesn't follow redirects"),
        (None, "answered with a redirect, which cards doesn't follow"),
    ],
)
def test_redirect_messages(location, message):
    db = RemoteCardsDB("https://cards.test", "sox", "secret-key")
    assert message in db._redirect_message("https://cards.test/a/sox/api/cards/count/", location)


# --- network failures after connecting ------------------------------------------------


@pytest.mark.parametrize(
    "error",
    [TimeoutError("timed out"), http.client.RemoteDisconnected("Remote end closed connection without response")],
)
def test_failures_while_reading_are_unreachable(error, monkeypatch):
    def fail(request):
        raise error

    monkeypatch.setattr(cards.remote, "_open", fail)
    db = RemoteCardsDB("https://cards.test", "sox", "secret-key")
    with pytest.raises(RemoteError, match=f"Can't reach https://cards.test: {error}") as excinfo:
        db.count()
    assert excinfo.value.code == "unreachable"


# --- a wrong team isn't a missing card --------------------------------------------------


def test_card_not_found_with_a_wrong_team(server):
    db = RemoteCardsDB(server, "gone", "secret-key")
    with pytest.raises(RemoteError, match="Team 'gone' not found") as excinfo:
        db._check(404, {"detail": "Not found."}, card_id=5)
    assert excinfo.value.code == "not_allowed"
    assert "  sox    (Red Sox)" in str(excinfo.value)


def test_card_not_found_with_the_right_team(server):
    db = RemoteCardsDB(server, "sox", "secret-key")
    with pytest.raises(InvalidCardId):
        db._check(404, {"detail": "Not found."}, card_id=5)


def test_card_not_found_when_the_teams_list_cant_be_read(monkeypatch):
    monkeypatch.setattr(RemoteCardsDB, "_send", lambda self, method, url, body=None: (401, None))
    db = RemoteCardsDB("https://cards.test", "gone", "secret-key")
    with pytest.raises(InvalidCardId):
        db._check(404, {"detail": "Not found."}, card_id=5)


def test_team_is_quoted_whole(server):
    """A "/" or ".." in CARDS_TEAM can't change the request path."""
    db = RemoteCardsDB(server, "../teams", "secret-key")
    db.count()
    assert Handler.seen[0][1] == "/a/..%2Fteams/api/cards/count/"
