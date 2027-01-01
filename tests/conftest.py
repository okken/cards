import cards
import pytest
from cards import Card


@pytest.fixture(autouse=True)
def no_web_app(tmp_db_path, monkeypatch):
    """Keep tests local, even if the shell running them has CARDS_URL set, and keep the CLI and MCP server on the
    temporary database (the one the cards_db fixture uses), never ~/cards_db."""
    for name in ["CARDS_URL", "CARDS_TEAM", "CARDS_API_KEY", "CARDS_PROJECT", "CARDS_JSON", "CARDS_INTERACTIVE"]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CARDS_DB_DIR", str(tmp_db_path))


@pytest.fixture
def interactive(monkeypatch):
    """Act as if someone is at a terminal, so the CLI may prompt or open an editor.

    CliRunner's stdin isn't a terminal, so without this the CLI never prompts."""
    monkeypatch.setenv("CARDS_INTERACTIVE", "1")


@pytest.fixture(scope="session")
def tmp_db_path(tmp_path_factory):
    """Path to temporary database"""
    return tmp_path_factory.mktemp("cards_db")


@pytest.fixture(scope="session")
def session_cards_db(tmp_db_path):
    """CardsDB"""
    db_ = cards.CardsDB(tmp_db_path)
    yield db_
    db_.close()


@pytest.fixture(scope="function")
def cards_db(session_cards_db):
    """Empty CardsDB"""
    db = session_cards_db
    db.delete_all()
    return db


@pytest.fixture(scope="function")
def cards_db_three_cards(cards_db):
    """CardsDB with 3 cards"""
    cards_db.add_card(Card("foo"))
    cards_db.add_card(Card("bar"))
    cards_db.add_card(Card("baz"))
    return cards_db
