"""
cards agent-guide: the AGENTS.md section, printed or written to a file.
"""
import json
import re
import shlex

import pytest
import typer
from cards.agent_guide import END, START
from cards.cli import app
from typer.testing import CliRunner

runner = CliRunner()

# Commands the guide teaches that come from spec 2 (handoff and Waiting on me), which isn't merged yet.
# Remove them from this set once `cards handoff` and `cards waiting` are in the CLI.
NOT_YET_IN_CLI = {"handoff", "waiting"}


def run(command_string):
    """(exit code, stdout, stderr)"""
    result = runner.invoke(app, shlex.split(command_string))
    return result.exit_code, result.stdout, result.stderr


def guide(command_string="agent-guide"):
    code, out, err = run(command_string)
    assert code == 0, err or out
    return out


def test_prints_the_section_between_markers():
    out = guide()
    assert out.startswith(START + "\n")
    assert out.endswith(END + "\n")
    assert "## Tracking work with Cards" in out


def test_teaches_the_two_habits():
    out = guide()
    assert "`cards waiting --json`" in out
    assert "cards handoff N --to me -m" in out
    assert "don't stop silently" in out
    assert "`cards list -o me --json` instead" in out  # for cards without `cards waiting`


def test_teaches_agent_safe_use():
    out = guide()
    for text in ["--json", "CARDS_JSON=1", "--details-text", "--append", "-y", ".card.id", "suggestions"]:
        assert text in out


def test_agent_and_developer_names():
    out = guide('agent-guide --agent Claude --developer "Brian Okken"')
    assert "`cards waiting -o Claude --json`" in out
    assert "`cards list -o Claude --json` instead" in out
    assert 'cards handoff N --to "Brian Okken" -m' in out


def test_json_prints_the_guide():
    code, out, err = run("agent-guide --json")
    assert code == 0
    assert json.loads(out) == {"guide": guide()}


def test_every_command_in_the_guide_exists():
    """Catch a guide that teaches a command the CLI doesn't have."""
    group = typer.main.get_command(app)
    known = set(group.commands)
    taught = set(re.findall(r"`cards ([a-z][a-z-]*)", guide())) | set(re.findall(r"^ +cards ([a-z-]+)", guide(), re.M))
    assert taught - known - NOT_YET_IN_CLI == set()
    assert taught >= {"add", "start", "park", "finish", "details", "list"}


def test_every_option_in_the_guide_exists():
    """Each `cards CMD ... --option` in the guide is an option of CMD (for the commands that exist)."""
    group = typer.main.get_command(app)
    examples = re.findall(r"cards ([a-z-]+)([^`\n]*)", guide())
    checked = 0
    for name, rest in examples:
        if name not in group.commands:
            continue
        options = {opt for param in group.commands[name].params for opt in getattr(param, "opts", [])}
        for flag in re.findall(r"(?<![\w-])(--?[a-zA-Z][\w-]*)", rest):
            assert flag in options, f"cards {name} has no {flag}"
            checked += 1
    assert checked > 10


# --write


def test_write_creates_the_file(tmp_path):
    path = tmp_path / "AGENTS.md"
    code, out, _ = run(f"agent-guide --write {path}")
    assert code == 0
    assert out == f"Created {path}.\n"
    assert path.read_text() == guide()


def test_write_appends_after_a_blank_line(tmp_path):
    path = tmp_path / "AGENTS.md"
    path.write_text("# My project\n\nRun the tests with tox.\n")
    code, out, _ = run(f"agent-guide -w {path}")
    assert code == 0
    assert out == f"Added the cards section to {path}.\n"
    assert path.read_text() == "# My project\n\nRun the tests with tox.\n\n" + guide()


def test_write_to_an_empty_file(tmp_path):
    path = tmp_path / "AGENTS.md"
    path.write_text("\n")
    run(f"agent-guide -w {path}")
    assert path.read_text() == guide()


def test_write_again_replaces_the_section_and_keeps_the_rest(tmp_path):
    path = tmp_path / "AGENTS.md"
    path.write_text(f"# My project\n\n{START}\nold guide\n{END}\n\n## Style\n\nUse black.\n")
    code, out, _ = run(f"agent-guide -w {path} --agent Claude")
    assert code == 0
    assert out == f"Updated the cards section in {path}.\n"
    expected = "# My project\n\n" + guide("agent-guide --agent Claude") + "\n## Style\n\nUse black.\n"
    assert path.read_text() == expected


def test_write_twice_changes_nothing(tmp_path):
    path = tmp_path / "AGENTS.md"
    path.write_text("# My project\n")
    run(f"agent-guide -w {path}")
    once = path.read_text()
    run(f"agent-guide -w {path}")
    assert path.read_text() == once


@pytest.mark.parametrize("broken", [f"{START}\nno end\n", f"no start\n{END}\n", f"{END}\n{START}\n"])
def test_write_refuses_a_broken_section(tmp_path, broken):
    path = tmp_path / "AGENTS.md"
    path.write_text(broken)
    code, out, _ = run(f"agent-guide -w {path}")
    assert code == 1
    assert "broken cards section" in out
    assert path.read_text() == broken


def test_write_json(tmp_path):
    path = tmp_path / "AGENTS.md"
    code, out, _ = run(f"agent-guide -w {path} --json")
    assert code == 0
    assert json.loads(out) == {"path": str(path), "action": "created"}
    code, out, _ = run(f"agent-guide -w {path} --json")
    assert json.loads(out) == {"path": str(path), "action": "replaced"}


def test_write_to_a_missing_folder_fails(tmp_path):
    path = tmp_path / "nope" / "AGENTS.md"
    code, out, err = run(f"agent-guide -w {path} --json")
    assert code == 1
    assert out == ""
    assert json.loads(err)["error"]["code"] == "error"
