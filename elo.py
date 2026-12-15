import sqlite3
from contextlib import closing

DB_PATH = "elo.db"
START_RATING = 1000
K = 32  # how much a single game can move your rating


def _conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with closing(_conn()) as conn, conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS elo (
                guild_id INTEGER NOT NULL,
                user_id  INTEGER NOT NULL,
                rating   INTEGER NOT NULL DEFAULT 1000,
                wins     INTEGER NOT NULL DEFAULT 0,
                losses   INTEGER NOT NULL DEFAULT 0,
                draws    INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (guild_id, user_id)
            )
        """)


def get_rating(guild_id, user_id):
    with closing(_conn()) as conn:
        row = conn.execute(
            "SELECT rating FROM elo WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        ).fetchone()
    return row["rating"] if row else START_RATING


def preview_changes(rating, opponent_rating):
    """Elo change for this player if they win, draw or lose."""
    expected = 1 / (1 + 10 ** ((opponent_rating - rating) / 400))
    return {
        "win": round(K * (1 - expected)),
        "draw": round(K * (0.5 - expected)),
        "loss": round(K * (0 - expected)),
    }


def record_result(guild_id, user_id, delta, outcome):
    """Apply an Elo change and bump the win/draw/loss counter. Returns the new rating."""
    column = {"win": "wins", "draw": "draws", "loss": "losses"}[outcome]
    with closing(_conn()) as conn, conn:
        conn.execute(
            "INSERT OR IGNORE INTO elo (guild_id, user_id, rating) VALUES (?, ?, ?)",
            (guild_id, user_id, START_RATING),
        )
        # `column` comes from the fixed dictionary above, never from user input
        conn.execute(
            f"UPDATE elo SET rating = rating + ?, {column} = {column} + 1 "
            "WHERE guild_id = ? AND user_id = ?",
            (delta, guild_id, user_id),
        )
        row = conn.execute(
            "SELECT rating FROM elo WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        ).fetchone()
    return row["rating"]


def top(guild_id, limit=10):
    with closing(_conn()) as conn:
        return conn.execute(
            "SELECT user_id, rating, wins, draws, losses FROM elo "
            "WHERE guild_id = ? ORDER BY rating DESC LIMIT ?",
            (guild_id, limit),
        ).fetchall()