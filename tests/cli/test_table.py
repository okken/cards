"""The CLI's plain text tables, laid out like rich's SIMPLE box."""
from cards.table import Table, cell_width, truncate, wrap


def table(*headers):
    t = Table()
    for header in headers:
        t.add_column(header)
    return t


def test_layout():
    t = table("ID", "state", "summary")
    t.add_row("1", "todo", "some task")
    t.add_row("2", "todo", "another")
    assert t.render(width=80) == (
        "                          \n"
        "  ID   state   summary    \n"
        " ──────────────────────── \n"
        "  1    todo    some task  \n"
        "  2    todo    another    \n"
        "                          \n"
    )


def test_no_rows():
    t = table("ID", "summary")
    assert t.render(width=80).splitlines()[1] == "  ID   summary  "


def test_none_is_an_empty_cell():
    t = table("ID", "priority")
    t.add_row("1", None)
    t.add_row("2", "high")
    assert t.render(width=80).splitlines()[3] == "  1" + " " * 14


def test_right_justify():
    t = Table()
    t.add_column("project")
    t.add_column("open cards", justify="right")
    t.add_row("ok", "12")
    assert t.render(width=80).splitlines()[3] == "  ok                12  "


def test_wraps_the_widest_column_to_fit():
    t = table("ID", "summary")
    t.add_row("1", "a summary that is quite long and wraps onto lines")
    lines = t.render(width=24).splitlines()
    assert all(len(line) <= 24 for line in lines)
    assert lines[3:-1] == [
        "  1    a summary that   ",
        "       is quite long    ",
        "       and wraps onto   ",
        "       lines            ",
    ]


def test_narrows_the_widest_columns_first():
    t = table("a", "b", "c")
    t.add_row("x" * 5, "y" * 30, "z" * 20)
    # 3 columns take 10 for padding and gaps, so 50 leaves 40 for text: b and c shrink to 20 and 15 or so.
    widths = [len(part) for part in t.render(width=50).splitlines()[2].strip().split(" ")]
    assert sum(widths) <= 48
    assert t.render(width=50).splitlines()[3].startswith("  xxxxx  ")


def test_no_wrap_cuts_with_ellipsis():
    t = Table()
    t.add_column("note", no_wrap=True, max_width=10)
    t.add_row("a long note that is cut")
    t.add_row("short")
    lines = t.render(width=80).splitlines()
    assert lines[3] == "  a long no…  "
    assert lines[4] == "  short       "


def test_wide_characters():
    t = table("summary", "x")
    t.add_row("日本", "1")
    t.add_row("abcd", "2")
    lines = t.render(width=80).splitlines()
    assert cell_width(lines[3]) == cell_width(lines[4]) == len(lines[1])


def test_text_is_printed_as_typed():
    t = table("summary")
    t.add_row("[bold]not bold[/bold] :smile:  two spaces")
    assert "[bold]not bold[/bold] :smile:  two spaces" in t.render(width=80)


def test_wrap():
    assert wrap("one two three", 7) == ["one two", "three"]
    assert wrap("abcdefghij", 4) == ["abcd", "efgh", "ij"]
    assert wrap("", 5) == [""]


def test_truncate():
    assert truncate("abcdef", 6) == "abcdef"
    assert truncate("abcdefg", 6) == "abcde…"
