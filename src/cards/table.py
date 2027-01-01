"""Plain text tables for the CLI, laid out like rich's SIMPLE box (which cards used before 3.6).

    <blank line>
      ID   state   summary
     ───────────────────────
      1    todo    some task
    <blank line>

Each cell has a space of padding on each side, and columns are joined by a space. When the table is wider than
the terminal, the widest columns are narrowed first and their text wraps onto more lines.
"""
from __future__ import annotations

import shutil
import unicodedata
from dataclasses import dataclass

from .output import printable


@dataclass
class Column:
    header: str
    justify: str = "left"  # or "right"
    no_wrap: bool = False  # cut the text (with "…") instead of wrapping it
    max_width: int | None = None  # the most characters of text shown


class Table:
    def __init__(self):
        self.columns: list[Column] = []
        self.rows: list[list[str]] = []

    def add_column(self, header: str, justify: str = "left", no_wrap: bool = False, max_width: int | None = None):
        self.columns.append(Column(header, justify, no_wrap, max_width))

    def add_row(self, *cells: str | None):
        """A row of cells; None is an empty cell. Control characters show as "\ufffd" (see printable), and tabs
        as spaces, so a cell can't upset the terminal or the layout."""
        self.rows.append(["" if cell is None else printable(str(cell).replace("\t", " "), keep="\n") for cell in cells])

    def render(self, width: int | None = None) -> str:
        """The table as text, ending with a newline, fitted to width (the terminal's width by default)."""
        if width is None:
            width = shutil.get_terminal_size().columns
        widths = self._widths(width)
        lines = [" " * (sum(w + 2 for w in widths) + len(widths) + 1)]
        lines += self._row_lines([c.header for c in self.columns], widths)
        lines.append(" " + "─" * (sum(w + 2 for w in widths) + len(widths) - 1) + " ")
        for row in self.rows:
            lines += self._row_lines(row, widths)
        lines.append(lines[0])
        return "\n".join(lines) + "\n"

    def _widths(self, width: int) -> list[int]:
        """The width of each column's text."""
        widths = []
        for i, column in enumerate(self.columns):
            natural = max(
                [cell_width(line) for cell in [column.header, *(row[i] for row in self.rows)] for line in cell.split("\n")]
            )
            widths.append(min(natural, column.max_width) if column.max_width else natural)
        # Narrow the widest wrapping columns until the table fits, as rich does: the widest down to the next widest,
        # then those down to the next, and so on, but not below one character.
        available = width - 3 * len(widths) - 1  # padding, the spaces between columns, and the edges
        wrapping = [i for i, column in enumerate(self.columns) if not column.no_wrap]
        while sum(widths) > available and wrapping:
            widest = max(widths[i] for i in wrapping)
            if widest <= 1:
                break
            tied = [i for i in wrapping if widths[i] == widest]
            next_widest = max([widths[i] for i in wrapping if widths[i] < widest], default=1)
            excess = sum(widths) - available
            cut = min(widest - next_widest, -(-excess // len(tied)))  # rounded up
            for i in tied:
                widths[i] -= cut
        return widths

    def _row_lines(self, row: list[str], widths: list[int]) -> list[str]:
        cells = []
        for text, column, width in zip(row, self.columns, widths):
            if column.no_wrap:
                cells.append([truncate(line, width) for line in text.split("\n")])
            else:
                cells.append([part for line in text.split("\n") for part in wrap(line, width)])
        height = max(len(cell) for cell in cells)
        lines = []
        for n in range(height):
            parts = []
            for cell, column, width in zip(cells, self.columns, widths):
                text = cell[n] if n < len(cell) else ""
                gap = " " * (width - cell_width(text))
                parts.append(f" {gap}{text} " if column.justify == "right" else f" {text}{gap} ")
            lines.append(" " + " ".join(parts) + " ")
        return lines


def cell_width(text: str) -> int:
    """How many terminal cells text takes: 2 for each wide character (like most CJK and emoji), 0 for combining."""
    return sum(_char_width(ch) for ch in text)


def _char_width(ch: str) -> int:
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def truncate(text: str, width: int) -> str:
    """text cut to width cells, ending in "…" if anything was cut."""
    if cell_width(text) <= width:
        return text
    return _take(text, width - 1) + "…"


def _take(text: str, width: int) -> str:
    """As much of the start of text as fits in width cells."""
    taken, used = [], 0
    for ch in text:
        used += _char_width(ch)
        if used > width:
            break
        taken.append(ch)
    return "".join(taken)


def wrap(text: str, width: int) -> list[str]:
    """text in lines of at most width cells, broken between words, and inside words longer than a line."""
    if cell_width(text) <= width:
        return [text]
    lines: list[str] = []
    line = ""
    for word in text.split():
        candidate = f"{line} {word}" if line else word
        if cell_width(candidate) <= width:
            line = candidate
            continue
        if line:
            lines.append(line)
        while cell_width(word) > width:
            part = _take(word, width) or word[0]
            lines.append(part)
            word = word[len(part):]
        line = word
    lines.append(line)
    return lines
