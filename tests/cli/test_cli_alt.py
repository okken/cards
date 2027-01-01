import time

import cards
import pytest

from cards.cli import app, local_time

from .cards_cli_helper import arg, cards_cli, cards_cli_out_err, runner


def test_version():
    assert cards_cli("version") == cards.__version__


def test_config(tmp_db_path, cards_db):
    assert cards_cli("config") == str(tmp_db_path)


def test_config_normal_path(tmp_path, monkeypatch):
    """Without CARDS_DB_DIR, cards uses ~/cards_db: here, in a temporary home folder, so the test never touches
    the real one."""
    monkeypatch.delenv("CARDS_DB_DIR")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Path.home() on Windows
    assert cards_cli("config") == str(tmp_path / "cards_db")


def test_count(cards_db_three_cards):
    assert cards_cli("count") == "3"


def test_start(cards_db):
    i = cards_db.add_card(cards.Card("some task"))
    cards_cli(f"start {i}")
    after = cards_db.get_card(i)
    assert after.state == "in prog"


def test_finish(cards_db):
    i = cards_db.add_card(cards.Card("some task"))
    cards_cli(f"finish {i}")
    after = cards_db.get_card(i)
    assert after.state == "done"


def test_add(cards_db):
    cards_cli("add some task")
    expected = cards.Card("some task", owner="", state="todo")
    all_cards = cards_db.list_cards()
    assert len(all_cards) == 1
    assert all_cards[0] == expected


def test_add_with_owner(cards_db):
    """
    A card shows up in the list with expected contents.
    """
    cards_cli("add some task -o brian")
    expected = cards.Card("some task", owner="brian", state="todo")
    all_cards = cards_db.list_cards()
    assert len(all_cards) == 1
    assert all_cards[0] == expected


def test_delete_asks_first(cards_db, interactive):
    i = cards_db.add_card(cards.Card("foo"))
    result = runner.invoke(app, ["delete", str(i)], input="y\n")
    assert f"Delete card {i}: foo? [y/N]" in result.stdout
    assert cards_db.count() == 0


@pytest.mark.parametrize("answer", ["n\n", "\n"])
def test_delete_keeps_card_unless_yes(cards_db, interactive, answer):
    i = cards_db.add_card(cards.Card("foo"))
    result = runner.invoke(app, ["delete", str(i)], input=answer)
    assert "Not deleted." in result.stdout
    assert cards_db.count() == 1


@pytest.mark.parametrize("flag", ["-y", "--yes"])
def test_delete_yes_skips_question(cards_db, flag):
    i = cards_db.add_card(cards.Card("foo"))
    out = cards_cli(f"delete {i} {flag}")
    assert "?" not in out
    assert cards_db.count() == 0


def test_update(cards_db):
    i = cards_db.add_card(cards.Card("foo"))
    cards_cli(f"update {i} -o okken -s something")
    expected = cards.Card("something", owner="okken", state="todo")
    actual = cards_db.get_card(i)
    assert actual == expected


@pytest.mark.parametrize("state", ["todo", "in prog", "parked", "done"])
def test_update_state(cards_db, state):
    i = cards_db.add_card(cards.Card("foo", state="parked" if state == "todo" else "todo"))
    cards_cli(f"update {i} --state '{state}'")
    assert cards_db.get_card(i).state == state


def test_update_state_old_name(cards_db):
    i = cards_db.add_card(cards.Card("foo"))
    cards_cli(f"update {i} --state=paused")
    assert cards_db.get_card(i).state == "parked"


def test_update_state_invalid(cards_db):
    i = cards_db.add_card(cards.Card("foo"))
    out = cards_cli(f"update {i} --state=bogus")
    assert "Error: --state must be" in out
    assert cards_db.get_card(i).state == "todo"


@pytest.mark.parametrize("state", ["bogus", "closed"])
def test_list_state_invalid(cards_db, state):
    """It used to list nothing, quietly."""
    assert cards_cli(f"list -s {state}") == (
        f"Error: --state must be open, all, todo, in prog, parked or done, not {state!r}."
    )


@pytest.mark.parametrize("state", ["open", "all", "todo", "parked", "blocked"])
def test_list_state_valid(cards_db, state):
    assert not cards_cli(f"list -s {state}").startswith("Error")


expected_output = """\

  ID   state   summary    
 ──────────────────────── 
  1    todo    some task  
  2    todo    another
"""


def test_list(cards_db):
    cards_db.add_card(cards.Card("some task"))
    cards_db.add_card(cards.Card("another"))
    output = cards_cli("list")
    assert output.strip() == expected_output.strip()


def test_main(cards_db):
    cards_db.add_card(cards.Card("some task"))
    cards_db.add_card(cards.Card("another"))
    output = cards_cli("")
    assert output.strip() == expected_output.strip()


def test_list_shows_owner_column_when_any_card_has_one(cards_db):
    cards_db.add_card(cards.Card("some task"))
    cards_db.add_card(cards.Card("another", owner="brian"))
    output = cards_cli("list")
    assert "owner" in output
    assert "brian" in output


def test_list_owner_column_follows_listed_cards(cards_db):
    """The owner of a card that isn't listed doesn't bring the column back."""
    cards_db.add_card(cards.Card("some task"))
    cards_db.add_card(cards.Card("parked", owner="brian", priority="later"))
    assert "owner" not in cards_cli("list")
    assert "owner" in cards_cli("list --later")


@pytest.mark.parametrize(
    "options",
    ["-s all", "--later", "-a", "-o brian", "-o brian -s done"],
)
def test_main_takes_list_options(cards_db, options):
    cards_db.add_card(cards.Card("some task", owner="brian", priority="later"))
    i = cards_db.add_card(cards.Card("done task", owner="brian"))
    cards_db.finish(i)
    assert cards_cli(options) == cards_cli(f"list {options}")


def test_options_before_a_command_are_an_error(cards_db):
    out = cards_cli("-s all count")
    assert out == "Error: put options after the command: cards count [OPTIONS]"


def test_search(cards_db):
    cards_db.add_card(cards.Card("fix the login page"))
    i = cards_db.add_card(cards.Card("old work", details="the LOGIN form"))
    cards_db.finish(i)
    cards_db.add_card(cards.Card("login someday", priority="later"))
    cards_db.add_card(cards.Card("unrelated"))
    out = cards_cli("search login")
    assert "fix the login page" in out and "old work" in out and "login someday" in out
    assert "unrelated" not in out
    assert "list" in out and "later" in out  # both lists, so a list column
    assert "unrelated" in cards_cli("search 4")  # a card id
    assert "fix the login page" not in cards_cli("search login someday")


def test_search_no_match(cards_db):
    cards_db.add_card(cards.Card("something"))
    assert cards_cli("search nothing like it") == "No matching cards."


# Error cases


@pytest.mark.parametrize(
    "command",
    [
        "delete 25",
        "start 25",
        "finish 25",
        "park 25",
        "pause 25",
        "block 25",
        "sooner 25",
        "update 25 -s foo -o brian",
    ],
)
def test_invalid_card_id(cards_db, command):
    out = cards_cli(command)
    assert out == "Error: Invalid card id 25"


def test_missing_summary(cards_db):
    out, err = cards_cli_out_err("add")
    assert "Error" in err
    assert "Missing argument 'SUMMARY...'" in err


@pytest.mark.parametrize("command", ["park", "pause", "block"])
def test_park(cards_db, command):
    i = cards_db.add_card(cards.Card("some task"))
    cards_cli(f"{command} {i}")
    assert cards_db.get_card(i).state == "parked"


@pytest.mark.parametrize("old_state", ["blocked", "paused"])
def test_old_states_read_as_parked(cards_db, old_state):
    i = cards_db.add_card(cards.Card("stuck", state=old_state))
    assert cards_db.get_card(i).state == "parked"
    assert cards_db.list_cards(state="parked")[0].id == i
    assert cards_db.list_cards(state=old_state)[0].id == i
    assert "parked" in cards_cli(f"list -s {old_state}")


def test_help_hides_old_names(cards_db):
    out = cards_cli("--help")
    assert "park" in out and "pause" not in out and "block" not in out


def test_list_marks_cards_with_details(cards_db):
    cards_db.add_card(cards.Card("plain"))
    cards_db.add_card(cards.Card("noted", details="more info"))
    out = cards_cli("list")
    assert "noted *" in out
    assert "plain *" not in out
    assert "* has details: cards details ID" in out


def test_list_no_marker_note_without_details(cards_db):
    cards_db.add_card(cards.Card("plain"))
    assert "has details" not in cards_cli("list")


def test_details_show(cards_db):
    i = cards_db.add_card(cards.Card("noted", details="line 1\nline 2"))
    assert cards_cli(f"details {i}") == f"{i}: noted\n\nline 1\nline 2"


def test_details_show_empty(cards_db):
    i = cards_db.add_card(cards.Card("plain"))
    assert cards_cli(f"details {i}") == f"{i}: plain\n\n(no details)"


def test_details_edit(cards_db, interactive, monkeypatch):
    i = cards_db.add_card(cards.Card("noted", details="old"))
    monkeypatch.setattr("cards.terminal.edit", lambda text: text.replace("old", "new") + "\n")
    cards_cli(f"details {i} --edit")
    assert cards_db.get_card(i).details == "new"


def test_details_edit_unchanged(cards_db, interactive, monkeypatch):
    i = cards_db.add_card(cards.Card("noted", details="old"))
    monkeypatch.setattr("cards.terminal.edit", lambda text: None)
    assert cards_cli(f"details {i} --edit") == "No changes."
    assert cards_db.get_card(i).details == "old"


def test_details_invalid_id(cards_db):
    assert cards_cli("details 99") == "Error: Invalid card id 99"


def test_list_shows_sooner_with_later_note(cards_db):
    cards_db.add_card(cards.Card("soon"))
    cards_db.add_card(cards.Card("someday", priority="later"))
    out = cards_cli("list")
    assert "soon" in out and "someday" not in out
    assert "1 more on the Later list: cards list --later" in out


def test_list_later(cards_db):
    cards_db.add_card(cards.Card("soon"))
    cards_db.add_card(cards.Card("someday", priority="later"))
    out = cards_cli("list --later")
    assert "someday" in out and "soon\n" not in out and "more on the Later list" not in out


def test_list_all_shows_list_column(cards_db):
    cards_db.add_card(cards.Card("soon"))
    cards_db.add_card(cards.Card("someday", priority="later"))
    out = cards_cli("list --all")
    assert "list" in out and "sooner" in out and "later" in out and "someday" in out


def test_add_later(cards_db):
    cards_cli("add parked --later")
    assert cards_db.list_cards()[0].later is True


def test_later_and_sooner(cards_db):
    i = cards_db.add_card(cards.Card("foo"))
    cards_cli(f"later {i}")
    assert cards_db.get_card(i).later is True
    cards_cli(f"sooner {i}")
    assert cards_db.get_card(i).later is False


def test_later_invalid_id(cards_db):
    assert cards_cli("later 99") == "Error: Invalid card id 99"


def test_list_hides_done_by_default(cards_db):
    cards_db.add_card(cards.Card("open one"))
    cards_db.add_card(cards.Card("finished one", state="done"))
    for command in ("", "list", "list -s open"):
        out = cards_cli(command)
        assert "open one" in out and "finished one" not in out, command
    out = cards_cli("list -s all")
    assert "open one" in out and "finished one" in out
    out = cards_cli("list -s done")
    assert "open one" not in out and "finished one" in out


def test_later_note_counts_open_cards_only(cards_db):
    cards_db.add_card(cards.Card("parked", priority="later"))
    cards_db.add_card(cards.Card("parked and done", state="done", priority="later"))
    assert "1 more on the Later list" in cards_cli("list")


def test_add_with_details(cards_db, interactive, monkeypatch):
    monkeypatch.setattr("cards.terminal.edit", lambda text: "some notes\n")
    cards_cli("add noted -d")
    assert cards_db.list_cards()[0].details == "some notes"


def test_add_with_details_editor_closed(cards_db, interactive, monkeypatch):
    monkeypatch.setattr("cards.terminal.edit", lambda text: None)
    cards_cli("add plain --details")
    card = cards_db.list_cards()[0]
    assert (card.summary, card.details) == ("plain", None)


@pytest.mark.parametrize("command", ["list -p web", "add thing -p web", "projects", "projects add web"])
def test_projects_need_the_web_app(cards_db, command):
    assert cards_cli(command) == "Error: projects need the web app (set CARDS_URL)."


def test_cards_project_env_is_ignored_locally(cards_db, monkeypatch):
    monkeypatch.setenv("CARDS_PROJECT", "web")
    cards_cli("add thing")
    assert "thing" in cards_cli("list")


def test_add_and_update_priority(cards_db):
    cards_cli("add urgent -P high")
    assert cards_db.list_cards()[0].priority == "high"
    cards_cli("update 1 --priority normal")
    assert cards_db.get_card(1).priority is None
    cards_cli("update 1 -P later")
    assert cards_db.get_card(1).later
    cards_cli("update 1 -P normal")
    cards_cli("update 1 --later")
    assert cards_db.get_card(1).priority == "later"


def test_later_is_a_priority(cards_db):
    """--later and -P later are the same, everywhere."""
    cards_cli("add idea --later")
    cards_cli("add other -P later")
    cards_cli("add soon")
    assert [c.priority for c in cards_db.list_cards()] == ["later", "later", None]
    for option in ("--later", "-P later"):
        out = cards_cli(f"list {option}")
        assert "idea" in out and "other" in out and "soon" not in out
    out = cards_cli("add bad --later -P high")
    assert "can't go with -P high" in out
    assert cards_db.count() == 3


def test_list_by_priority(cards_db):
    cards_db.add_card(cards.Card("urgent", priority="high"))
    cards_db.add_card(cards.Card("regular"))
    out = cards_cli("list -P high")
    assert "urgent" in out and "regular" not in out
    out = cards_cli("list -P normal")
    assert "regular" in out and "urgent" not in out


def test_old_local_cards_keep_their_list(cards_db):
    """Before 3.2, local cards had a `later` flag and could be low priority."""
    i = cards_db.add_card(cards.Card("parked"))
    j = cards_db.add_card(cards.Card("low one"))
    cards_db._db.update(i, {"later": True, "priority": "high"})
    cards_db._db.update(j, {"later": False, "priority": "low"})
    assert cards_db.get_card(i).priority == "later"
    assert cards_db.get_card(j).priority is None
    cards_db.sooner(i)
    assert cards_db.get_card(i).priority is None


def test_add_normal_priority_stores_none(cards_db):
    cards_cli("add plain -P normal")
    assert cards_db.get_card(1).priority is None


def test_bad_priority_is_rejected(cards_db):
    out, err = cards_cli_out_err("add urgent -P urgent")
    assert "urgent" in out + err
    assert cards_db.count() == 0


def test_list_sorts_by_priority_with_column(cards_db):
    cards_db.add_card(cards.Card("later one", priority="later"))
    cards_db.add_card(cards.Card("normal one"))
    cards_db.add_card(cards.Card("high one", priority="high"))
    out = cards_cli("list -a")
    assert "priority" in out
    lines = [line for line in out.splitlines() if " one" in line]
    assert [line.split()[0] for line in lines] == ["3", "2", "1"]
    assert "high" in lines[0] and "later" in lines[2]


def test_list_hides_priority_column_when_all_normal(cards_db):
    cards_db.add_card(cards.Card("normal one"))
    assert "priority" not in cards_cli("list")


def test_comment_needs_web_app(cards_db):
    i = cards_db.add_card(cards.Card("some task"))
    assert cards_cli(f"comment {i} hi") == "Error: comments need the web app (set CARDS_URL)."


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="time.tzset is Unix only")
def test_local_time(monkeypatch):
    monkeypatch.setenv("TZ", "America/Los_Angeles")
    time.tzset()
    try:
        assert local_time("2026-11-25T17:03:12.123456Z") == "2026-11-25 09:03"
    finally:
        monkeypatch.undo()
        time.tzset()


def test_details_show_no_escape_sequences(cards_db):
    i = cards_db.add_card(cards.Card("\x1b[2Jcleared", details="\x1b]0;new title\x07text"))
    assert cards_cli(f"details {i}") == f"{i}: \ufffd[2Jcleared\n\n\ufffd]0;new title\ufffdtext"


def test_set_file_must_be_utf8(cards_db, tmp_path):
    i = cards_db.add_card(cards.Card("noted"))
    path = tmp_path / "notes.txt"
    path.write_bytes("caf\xe9".encode("latin-1"))
    assert cards_cli(f"details {i} --set-file {arg(path)}") == f"Error: Can't read {path}: it isn't UTF-8 text."


def test_set_file_reads_utf8(cards_db, tmp_path):
    i = cards_db.add_card(cards.Card("noted"))
    path = tmp_path / "notes.txt"
    path.write_text("caf\xe9 \u2713\n", encoding="utf-8")
    cards_cli(f"details {i} --set-file {arg(path)}")
    assert cards_db.get_card(i).details == "caf\xe9 \u2713"
