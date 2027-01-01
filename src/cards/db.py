"""
DB for the cards project: cards in a SQLite file, with Python's own sqlite3.

Each card is a row: its id, and the card's fields as a JSON object. The fields are as free-form as they were
in the TinyDB file before 3.6, so old cards with old fields (like the pre-3.2 `later` flag) still read the same.
"""
from __future__ import annotations

import json
import os
import pathlib
import sqlite3

SCHEMA = "CREATE TABLE IF NOT EXISTS cards (id INTEGER PRIMARY KEY, data TEXT NOT NULL)"


class DB:
    def __init__(self, db_path, db_file_prefix):
        db_path = pathlib.Path(db_path)
        db_path.mkdir(parents=True, exist_ok=True)
        self.path = db_path / f"{db_file_prefix}.sqlite"
        if not self.path.exists():
            old = db_path / f"{db_file_prefix}.json"
            if old.exists():
                import_tinydb(old, self.path)
        self._conn = sqlite3.connect(self.path)
        with self._conn:
            self._conn.execute(SCHEMA)

    def create(self, item: dict) -> int:
        with self._conn:
            cursor = self._conn.execute("INSERT INTO cards (data) VALUES (?)", (json.dumps(item),))
        return cursor.lastrowid

    def read(self, card_id: int) -> dict | None:
        row = self._conn.execute("SELECT id, data FROM cards WHERE id = ?", (card_id,)).fetchone()
        return _item(*row) if row else None

    def read_all(self) -> list[dict]:
        return [_item(*row) for row in self._conn.execute("SELECT id, data FROM cards ORDER BY id")]

    def update(self, card_id: int, mods) -> None:
        """Change the fields in mods, leaving out those set to None. KeyError if there's no such card."""
        item = self.read(card_id)
        if item is None:
            raise KeyError(card_id)
        item.update({k: v for k, v in mods.items() if v is not None})
        with self._conn:
            self._conn.execute("UPDATE cards SET data = ? WHERE id = ?", (json.dumps(item), card_id))

    def delete(self, card_id: int) -> None:
        """Remove a card. KeyError if there's no such card."""
        with self._conn:
            cursor = self._conn.execute("DELETE FROM cards WHERE id = ?", (card_id,))
        if cursor.rowcount == 0:
            raise KeyError(card_id)

    def delete_all(self) -> None:
        """Remove every card. Numbering starts again at 1."""
        with self._conn:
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

    The new file is written next to it under a temporary name and renamed when it's complete, so an import that
    fails leaves nothing behind and is tried again next time. The TinyDB file is left as it is, as a backup."""
    text = json_path.read_text(encoding="utf-8").strip()
    try:
        tables = json.loads(text) if text else {}
    except ValueError as exc:
        raise ValueError(f"Can't read the cards in {json_path}: {exc}") from exc
    items = tables.get("_default", {})
    temp = sqlite_path.with_name(sqlite_path.name + ".importing")
    temp.unlink(missing_ok=True)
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
    os.replace(temp, sqlite_path)
