"""SQLite database module for the Content Curator application.

Provides persistent storage for RSS feeds, entries, short links, and categories.
Thread-safe via check_same_thread=False on the sqlite3 connection.
"""

import sqlite3
import string
import random
from datetime import datetime, timezone
from typing import Any, Optional


class Database:
    """SQLite-backed database for the Content Curator.

    All public methods return plain dicts (or lists of dicts) so callers
    never have to deal with sqlite3 Row objects directly.
    """

    _SHORT_CODE_CHARS = string.ascii_letters + string.digits  # 62 chars
    _SHORT_CODE_LENGTH = 6
    _MAX_COLLISION_RETRIES = 20

    # ------------------------------------------------------------------ #
    #  Lifecycle
    # ------------------------------------------------------------------ #

    def __init__(self, db_path: str = "content_curator.db") -> None:
        self._db_path = db_path
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._create_tables()

    def close(self) -> None:
        """Close the underlying connection."""
        self._conn.close()

    # ------------------------------------------------------------------ #
    #  Schema
    # ------------------------------------------------------------------ #

    def _create_tables(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS feeds (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                url         TEXT    NOT NULL UNIQUE,
                title       TEXT    NOT NULL DEFAULT '',
                description TEXT    NOT NULL DEFAULT '',
                site_url    TEXT    NOT NULL DEFAULT '',
                last_fetched TEXT,
                created_at  TEXT    NOT NULL,
                is_active   INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS entries (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                feed_id     INTEGER NOT NULL REFERENCES feeds(id) ON DELETE CASCADE,
                title       TEXT    NOT NULL DEFAULT '',
                url         TEXT    NOT NULL UNIQUE,
                content     TEXT    NOT NULL DEFAULT '',
                summary     TEXT    NOT NULL DEFAULT '',
                published   TEXT,
                author      TEXT    NOT NULL DEFAULT '',
                is_read     INTEGER NOT NULL DEFAULT 0,
                created_at  TEXT    NOT NULL
            );

            CREATE TABLE IF NOT EXISTS short_links (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                code         TEXT    NOT NULL UNIQUE,
                original_url TEXT    NOT NULL,
                entry_id     INTEGER REFERENCES entries(id) ON DELETE SET NULL,
                clicks       INTEGER NOT NULL DEFAULT 0,
                created_at   TEXT    NOT NULL
            );

            CREATE TABLE IF NOT EXISTS categories (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                name        TEXT    NOT NULL UNIQUE,
                description TEXT    NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS feed_categories (
                feed_id     INTEGER NOT NULL REFERENCES feeds(id) ON DELETE CASCADE,
                category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
                PRIMARY KEY (feed_id, category_id)
            );

            CREATE INDEX IF NOT EXISTS idx_entries_feed_id ON entries(feed_id);
            CREATE INDEX IF NOT EXISTS idx_entries_is_read  ON entries(is_read);
            CREATE INDEX IF NOT EXISTS idx_short_links_code ON short_links(code);
            """
        )
        self._conn.commit()

    # ------------------------------------------------------------------ #
    #  Helpers
    # ------------------------------------------------------------------ #

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _row_to_dict(row: sqlite3.Row | None) -> dict | None:
        if row is None:
            return None
        return dict(row)

    @staticmethod
    def _rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict]:
        return [dict(r) for r in rows]

    def _generate_code(self) -> str:
        return "".join(
            random.choices(self._SHORT_CODE_CHARS, k=self._SHORT_CODE_LENGTH)
        )

    # ------------------------------------------------------------------ #
    #  Feed CRUD
    # ------------------------------------------------------------------ #

    def add_feed(
        self,
        url: str,
        title: str = "",
        description: str = "",
        site_url: str = "",
    ) -> dict:
        cur = self._conn.execute(
            """
            INSERT OR IGNORE INTO feeds (url, title, description, site_url, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (url, title, description, site_url, self._now()),
        )
        self._conn.commit()
        # Return the feed whether it was just inserted or already existed.
        row = self._conn.execute(
            "SELECT * FROM feeds WHERE url = ?", (url,)
        ).fetchone()
        return self._row_to_dict(row)  # type: ignore[return-value]

    def get_feed(self, feed_id: int) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM feeds WHERE id = ?", (feed_id,)
        ).fetchone()
        return self._row_to_dict(row)

    def get_all_feeds(self) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM feeds ORDER BY created_at DESC"
        ).fetchall()
        return self._rows_to_dicts(rows)

    def update_feed(self, feed_id: int, **kwargs: Any) -> dict | None:
        allowed = {
            "url",
            "title",
            "description",
            "site_url",
            "last_fetched",
            "is_active",
        }
        updates = {k: v for k, v in kwargs.items() if k in allowed}
        if not updates:
            return self.get_feed(feed_id)
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        values = list(updates.values()) + [feed_id]
        self._conn.execute(
            f"UPDATE feeds SET {set_clause} WHERE id = ?", values
        )
        self._conn.commit()
        return self.get_feed(feed_id)

    def delete_feed(self, feed_id: int) -> bool:
        cur = self._conn.execute("DELETE FROM feeds WHERE id = ?", (feed_id,))
        self._conn.commit()
        return cur.rowcount > 0

    def feed_count(self) -> int:
        row = self._conn.execute("SELECT COUNT(*) AS c FROM feeds").fetchone()
        return row["c"]  # type: ignore[index]

    # ------------------------------------------------------------------ #
    #  Entry CRUD
    # ------------------------------------------------------------------ #

    def add_entry(
        self,
        feed_id: int,
        title: str = "",
        url: str = "",
        content: str = "",
        summary: str = "",
        published: str | None = None,
        author: str = "",
    ) -> dict:
        self._conn.execute(
            """
            INSERT OR IGNORE INTO entries
                (feed_id, title, url, content, summary, published, author, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (feed_id, title, url, content, summary, published, author, self._now()),
        )
        self._conn.commit()
        row = self._conn.execute(
            "SELECT * FROM entries WHERE url = ?", (url,)
        ).fetchone()
        return self._row_to_dict(row)  # type: ignore[return-value]

    def get_entry(self, entry_id: int) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM entries WHERE id = ?", (entry_id,)
        ).fetchone()
        return self._row_to_dict(row)

    def get_entries(
        self,
        feed_id: int | None = None,
        unread_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict]:
        clauses: list[str] = []
        params: list[Any] = []
        if feed_id is not None:
            clauses.append("feed_id = ?")
            params.append(feed_id)
        if unread_only:
            clauses.append("is_read = 0")
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        params.extend([limit, offset])
        rows = self._conn.execute(
            f"SELECT * FROM entries{where} ORDER BY created_at DESC LIMIT ? OFFSET ?",
            params,
        ).fetchall()
        return self._rows_to_dicts(rows)

    def mark_read(self, entry_id: int) -> bool:
        cur = self._conn.execute(
            "UPDATE entries SET is_read = 1 WHERE id = ?", (entry_id,)
        )
        self._conn.commit()
        return cur.rowcount > 0

    def mark_all_read(self, feed_id: int) -> int:
        cur = self._conn.execute(
            "UPDATE entries SET is_read = 1 WHERE feed_id = ? AND is_read = 0",
            (feed_id,),
        )
        self._conn.commit()
        return cur.rowcount

    def entry_count(self) -> int:
        row = self._conn.execute("SELECT COUNT(*) AS c FROM entries").fetchone()
        return row["c"]  # type: ignore[index]

    def unread_count(self) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS c FROM entries WHERE is_read = 0"
        ).fetchone()
        return row["c"]  # type: ignore[index]

    # ------------------------------------------------------------------ #
    #  Short links
    # ------------------------------------------------------------------ #

    def create_short_link(
        self, original_url: str, entry_id: int | None = None
    ) -> str:
        """Create a short link and return its code. Retries on collision."""
        for _ in range(self._MAX_COLLISION_RETRIES):
            code = self._generate_code()
            try:
                self._conn.execute(
                    """
                    INSERT INTO short_links (code, original_url, entry_id, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (code, original_url, entry_id, self._now()),
                )
                self._conn.commit()
                return code
            except sqlite3.IntegrityError:
                continue  # collision — try again
        raise RuntimeError(
            "Failed to generate a unique short code after "
            f"{self._MAX_COLLISION_RETRIES} attempts"
        )

    def get_short_link(self, code: str) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM short_links WHERE code = ?", (code,)
        ).fetchone()
        return self._row_to_dict(row)

    def record_click(self, code: str) -> bool:
        cur = self._conn.execute(
            "UPDATE short_links SET clicks = clicks + 1 WHERE code = ?",
            (code,),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def get_click_stats(self, code: str) -> dict | None:
        link = self.get_short_link(code)
        if link is None:
            return None
        return {
            "total": link["clicks"],
            "recent_clicks": link["clicks"],  # no per-click log table; mirrors total
            "top_referrers": [],               # placeholder — needs click_log table
        }

    def delete_short_link(self, code: str) -> bool:
        cur = self._conn.execute(
            "DELETE FROM short_links WHERE code = ?", (code,)
        )
        self._conn.commit()
        return cur.rowcount > 0

    def short_link_count(self) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS c FROM short_links"
        ).fetchone()
        return row["c"]  # type: ignore[index]

    # ------------------------------------------------------------------ #
    #  Categories
    # ------------------------------------------------------------------ #

    def add_category(self, name: str, description: str = "") -> dict:
        self._conn.execute(
            "INSERT OR IGNORE INTO categories (name, description) VALUES (?, ?)",
            (name, description),
        )
        self._conn.commit()
        row = self._conn.execute(
            "SELECT * FROM categories WHERE name = ?", (name,)
        ).fetchone()
        return self._row_to_dict(row)  # type: ignore[return-value]

    def get_categories(self) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM categories ORDER BY name"
        ).fetchall()
        return self._rows_to_dicts(rows)

    def assign_feed_category(self, feed_id: int, category_id: int) -> bool:
        try:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO feed_categories (feed_id, category_id)
                VALUES (?, ?)
                """,
                (feed_id, category_id),
            )
            self._conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False

    def get_feed_categories(self, feed_id: int) -> list[dict]:
        rows = self._conn.execute(
            """
            SELECT c.* FROM categories c
            JOIN feed_categories fc ON fc.category_id = c.id
            WHERE fc.feed_id = ?
            ORDER BY c.name
            """,
            (feed_id,),
        ).fetchall()
        return self._rows_to_dicts(rows)

    # ------------------------------------------------------------------ #
    #  Stats
    # ------------------------------------------------------------------ #

    def get_stats(self) -> dict:
        total_feeds = self.feed_count()
        total_entries = self.entry_count()
        unread_entries = self.unread_count()
        total_short_links = self.short_link_count()
        row = self._conn.execute(
            "SELECT COALESCE(SUM(clicks), 0) AS c FROM short_links"
        ).fetchone()
        total_clicks = row["c"]  # type: ignore[index]
        return {
            "total_feeds": total_feeds,
            "total_entries": total_entries,
            "unread_entries": unread_entries,
            "total_short_links": total_short_links,
            "total_clicks": total_clicks,
        }
