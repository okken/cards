"""
DB for the cards project: cards in a SQLite file, with Python's own sqlite3.

Each card is a row: its id, and the card's fields as a JSON object. The fields are as free-form as they were
in the TinyDB file before 3.6, so old cards with old fields (like the pre-3.2 `later` flag) still read the same.

Several processes (people and agents) can use the same file at once: every change is a transaction, and
CardsDB wraps changes that take several steps (like claiming the next card) in one with DB.transaction().
A process that finds the file busy waits for it, up to BUSY_TIMEOUT seconds.
"""
from __future__ import annotations

import json
import os
import pathlib
import sqlite3
import tempfile
from contextlib import contextmanager

SCHEMA = "CREATE TABLE IF NOT EXISTS cards (id INTEGER PRIMARY KEY, data TEXT NOT NULL)"
BUSY_TIMEOUT = 30


class DB:
    def __init__(self, db_path, db_file_prefix):
        db_path = pathlib.Path(db_path)
        db_path.mkdir(parents=True, exist_ok=True)
        self.path = db_path / f"{db_file_prefix}.sqlite"
        if not self.path.exists():
            old = db_path / f"{db_file_prefix}.json"
            if old.exists():
                import_tinydb(old, self.path)
        # isolation_level=None: no implicit transactions; transaction() starts them, and a lone change is its own.
        self._conn = sqlite3.connect(self.path, timeout=BUSY_TIMEOUT, isolation_level=None)
        self._depth = 0
        self._conn.execute(SCHEMA)

    @contextmanager
    def transaction(self):
        """Everything inside is one change: other processes see all of it or none of it, and can't change the
        cards in between. It takes the file's write lock at the start, so what's read inside stays true until the
        end. Nested transactions join the outer one."""
        if self._depth:
            self._depth += 1
            try:
                yield
            finally:
                self._depth -= 1
            return
        self._conn.execute("BEGIN IMMEDIATE")
        self._depth = 1
        try:
            yield
        except BaseException:
            self._depth = 0
            self._conn.execute("ROLLBACK")
            raise
        self._depth = 0
        self._conn.execute("COMMIT")

    def create(self, item: dict) -> int:
        cursor = self._conn.execute("INSERT INTO cards (data) VALUES (?)", (json.dumps(item),))
        return cursor.lastrowid

    def read(self, card_id: int) -> dict | None:
        row = self._conn.execute("SELECT id, data FROM cards WHERE id = ?", (card_id,)).fetchone()
        return _item(*row) if row else None

    def read_all(self) -> list[dict]:
        return [_item(*row) for row in self._conn.execute("SELECT id, data FROM cards ORDER BY id")]

    def update(self, card_id: int, mods) -> None:
        """Change the fields in mods, leaving out those set to None. KeyError if there's no such card."""
        with self.transaction():
            item = self.read(card_id)
            if item is None:
                raise KeyError(card_id)
            item.update({k: v for k, v in mods.items() if v is not None})
            self._conn.execute("UPDATE cards SET data = ? WHERE id = ?", (json.dumps(item), card_id))

    def delete(self, card_id: int) -> None:
        """Remove a card. KeyError if there's no such card."""
        cursor = self._conn.execute("DELETE FROM cards WHERE id = ?", (card_id,))
        if cursor.rowcount == 0:
            raise KeyError(card_id)

    def delete_all(self) -> None:
        """Remove every card. Numbering starts again at 1."""
        self._conn.execute("DELETE FROM cards")

    def count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0]

    def close(self):
        self._conn.close()


def _item(card_id: int, data: str) -> dict:
    """A stored card as a dict, with its id."""
    item = json.loads(data)
    item["id"] = card_id
    return item


def import_tinydb(json_path: pathlib.Path, sqlite_path: pathlib.Path) -> None:
    """Copy the cards from a TinyDB file (cards before 3.6) into a new SQLite file, keeping their numbers.

    The new file is written next to it under a temporary name and put in place when it's complete, so an import
    that fails leaves nothing behind and is tried again next time. If another process finished an import first,
    its file is kept. The TinyDB file is left as it is, as a backup."""
    text = json_path.read_text(encoding="utf-8").strip()
    try:
        tables = json.loads(text) if text else {}
    except ValueError as exc:
        raise ValueError(f"Can't read the cards in {json_path}: {exc}") from exc
    items = tables.get("_default", {})
    fd, name = tempfile.mkstemp(prefix=sqlite_path.name + ".", suffix=".importing", dir=sqlite_path.parent)
    os.close(fd)
    temp = pathlib.Path(name)
    try:
        conn = sqlite3.connect(temp)
        try:
            with conn:
                conn.execute(SCHEMA)
                conn.executemany(
                    "INSERT INTO cards (id, data) VALUES (?, ?)",
                    [(int(doc_id), json.dumps({**item, "id": int(doc_id)})) for doc_id, item in items.items()],
                )
        finally:
            conn.close()
        try:
            os.link(temp, sqlite_path)  # fails if another process's import got there first, unlike a rename
        except FileExistsError:
            pass
        except OSError:  # a file system without hard links
            if not sqlite_path.exists():
                os.replace(temp, sqlite_path)
    finally:
        temp.unlink(missing_ok=True)
