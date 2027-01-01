"""The argparse-based command line: option handling and Click's wording for usage errors."""
import io
import sys

import pytest
from cards_cli_helper import CliRunner

from cards import terminal
from cards.cli import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def patch_db_for_cards_cli(tmp_db_path, monkeypatch):
    monkeypatch.setenv("CARDS_DB_DIR", str(tmp_db_path))


def run(*args, input=None):
    result = runner.invoke(app, args, input=input)
    return result.exit_code, result.stdout, result.stderr


@pytest.mark.parametrize(
    ("args", "error"),
    [
        (["add"], "Error: Missing argument 'SUMMARY...'."),
        (["start"], "Error: Missing argument 'CARD_ID'."),
        (["start", "x"], "Error: Invalid value for 'CARD_ID': 'x' is not a valid integer."),
        (["list", "-P", "soon"], "Error: Invalid value for '-P' / '--priority': 'soon' is not one of"),
        (["list", "--bogus"], "Error: No such option: --bogus"),
        (["count", "extra"], "Error: Got unexpected extra argument (extra)"),
        (["list", "-o"], "Error: Option '-o' requires an argument."),
        (["bogus"], "Error: No such command 'bogus'."),
        (["projects", "bogus"], "Error: No such command 'bogus'."),
        (["--bogus"], "Error: No such option: --bogus"),
    ],
)
def test_usage_errors(cards_db, args, error):
    code, out, err = run(*args)
    assert code == 2
    assert out == ""
    assert error in err
    assert "Try 'cards" in err


def test_options_are_not_abbreviated(cards_db):
    assert run("add", "x", "--own", "brian")[0] == 2


def test_options_and_arguments_in_any_order(cards_db):
    assert run("add", "fix", "-o", "brian", "the", "login")[0] == 0
    card = cards_db.get_card(1)
    assert (card.summary, card.owner) == ("fix the login", "brian")


def test_short_option_with_value_attached(cards_db):
    run("add", "x", "-obrian", "-Phigh")
    card = cards_db.get_card(1)
    assert (card.owner, card.priority) == ("brian", "high")


def test_repeated_option(cards_db_three_cards):
    run("update", "3", "--depends-on", "1", "--depends-on", "2")
    assert cards_db_three_cards.get_card(3).depends_on == [1, 2]


def test_double_dash(cards_db):
    run("add", "--", "-starts with a dash")
    assert cards_db.get_card(1).summary == "-starts with a dash"


@pytest.mark.parametrize(("value", "is_json"), [("1", True), ("yes", True), ("0", False), ("off", False), ("", False)])
def test_json_envvar_values(cards_db, monkeypatch, value, is_json):
    monkeypatch.setenv("CARDS_JSON", value)
    assert run("count")[1] == ('{"count": 0}\n' if is_json else "0\n")


def test_json_envvar_bad_value(cards_db, monkeypatch):
    monkeypatch.setenv("CARDS_JSON", "maybe")
    code, _, err = run("count")
    assert code == 2
    assert "CARDS_JSON" in err


def test_json_before_the_command(cards_db):
    assert run("--json", "count")[1] == '{"count": 0}\n'


def test_help(cards_db):
    code, out, _ = run("--help")
    assert code == 0
    assert out.startswith("usage: cards [OPTIONS] COMMAND [ARGS]...")
    assert "  add " in out and "  projects " in out
    assert "[env var: CARDS_JSON]" in out


def test_command_help(cards_db):
    code, out, _ = run("handoff", "--help")
    assert code == 0
    assert out.startswith("usage: cards handoff [OPTIONS] CARD_ID")
    assert "--message-file" in out


def test_group_help(cards_db):
    code, out, _ = run("projects", "--help")
    assert code == 0
    assert "List the team's projects, or add one (web app only)." in out
    assert "  add " in out


def test_option_names():
    assert app.option_names("next") >= {"--claim", "-o", "--owner", "-l", "--later", "--json"}


# Asking at the terminal


def answering(monkeypatch, text):
    monkeypatch.setattr(sys, "stdin", io.StringIO(text))


@pytest.mark.parametrize(("typed", "answer"), [("y\n", True), ("YES\n", True), ("n\n", False), ("\n", False)])
def test_confirm(monkeypatch, capsys, typed, answer):
    answering(monkeypatch, typed)
    assert terminal.confirm("Go?") is answer
    assert capsys.readouterr().out == "Go? [y/N]: "


def test_confirm_asks_again(monkeypatch, capsys):
    answering(monkeypatch, "maybe\ny\n")
    assert terminal.confirm("Go?") is True
    assert "Error: invalid input" in capsys.readouterr().out


def test_confirm_at_end_of_input(monkeypatch, capsys):
    answering(monkeypatch, "")
    with pytest.raises(SystemExit) as exc:
        terminal.confirm("Go?")
    assert exc.value.code == 1
    assert "Aborted!" in capsys.readouterr().err


def test_prompt_int(monkeypatch, capsys):
    answering(monkeypatch, "two\n2\n")
    assert terminal.prompt_int("Which one?", default=0) == 2
    out = capsys.readouterr().out
    assert "Which one? [0]: " in out and "is not a valid integer" in out
    answering(monkeypatch, "\n")
    assert terminal.prompt_int("Which one?", default=0) == 0


def write_editor(tmp_path, body):
    """An editor (a Python script) that does body to the file it's given, as $EDITOR, with an option."""
    script = tmp_path / "editor.py"
    script.write_text(f"import pathlib, sys, time\npath = pathlib.Path(sys.argv[-1])\ntime.sleep(0.01)\n{body}\n")
    return f'"{sys.executable}" "{script}" --wait'


def test_edit_returns_the_saved_text(tmp_path, monkeypatch):
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.setenv("EDITOR", write_editor(tmp_path, "path.write_text(path.read_text() + ' and more')"))
    assert terminal.edit("some text") == "some text and more"


def test_edit_without_saving_returns_none(tmp_path, monkeypatch):
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.setenv("EDITOR", write_editor(tmp_path, "pass"))
    assert terminal.edit("some text") is None


def test_edit_failing_editor(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.setenv("EDITOR", write_editor(tmp_path, "sys.exit(3)"))
    with pytest.raises(SystemExit) as exc:
        terminal.edit("some text")
    assert exc.value.code == 1
    assert "Editing failed" in capsys.readouterr().out
