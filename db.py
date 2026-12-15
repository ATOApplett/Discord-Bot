import sqlite3
from contextlib import closing

DB_PATH = "bot.db"


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # lets us access columns by name
    return conn


def init_db():
    """Create the table if it doesn't exist yet."""
    with closing(get_conn()) as conn, conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS notes (
                user_id    INTEGER NOT NULL,
                key        TEXT    NOT NULL,
                value      TEXT    NOT NULL,
                updated_at TEXT    DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (user_id, key)
            )
        """)


def save_note(user_id: int, key: str, value: str):
    """Insert a note, or update it if that key already exists for the user."""
    with closing(get_conn()) as conn, conn:
        conn.execute("""
            INSERT INTO notes (user_id, key, value)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id, key)
            DO UPDATE SET value = excluded.value,
                          updated_at = CURRENT_TIMESTAMP
        """, (user_id, key.lower(), value))


def get_note(user_id: int, key: str):
    with closing(get_conn()) as conn:
        row = conn.execute(
            "SELECT value FROM notes WHERE user_id = ? AND key = ?",
            (user_id, key.lower()),
        ).fetchone()
    return row["value"] if row else None


def list_notes(user_id: int):
    with closing(get_conn()) as conn:
        rows = conn.execute(
            "SELECT key, value FROM notes WHERE user_id = ? ORDER BY key",
            (user_id,),
        ).fetchall()
    return [(r["key"], r["value"]) for r in rows]


def delete_note(user_id: int, key: str) -> bool:
    with closing(get_conn()) as conn, conn:
        cur = conn.execute(
            "DELETE FROM notes WHERE user_id = ? AND key = ?",
            (user_id, key.lower()),
        )
        return cur.rowcount > 0