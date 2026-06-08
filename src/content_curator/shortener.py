"""URL shortener backed by the project's database module."""

import logging
import re
import secrets
import string
from datetime import datetime, timezone
from typing import Optional

from . import database

logger = logging.getLogger(__name__)

# Characters used in generated codes – ambiguous glyphs removed.
_CODE_ALPHABET = string.ascii_letters + string.digits
_AMBIGUOUS = set("0O1lIo")
_ALPHABET = [c for c in _CODE_ALPHABET if c not in _AMBIGUOUS]

_CUSTOM_CODE_RE = re.compile(r"^[A-Za-z0-9\-]{3,20}$")


class URLShortener:
    """Generate, resolve, and track short URLs."""

    def __init__(self):
        # Ensure the short_urls table exists
        self._ensure_schema()

    # ------------------------------------------------------------------ #
    # Schema helpers
    # ------------------------------------------------------------------ #

    @staticmethod
    def _ensure_schema() -> None:
        database.execute(
            """
            CREATE TABLE IF NOT EXISTS short_urls (
                code        TEXT PRIMARY KEY,
                original_url TEXT NOT NULL,
                entry_id    TEXT,
                created_at  TEXT NOT NULL DEFAULT (datetime('now')),
                clicks      INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        database.execute(
            """
            CREATE TABLE IF NOT EXISTS short_url_clicks (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                code        TEXT NOT NULL,
                clicked_at  TEXT NOT NULL DEFAULT (datetime('now')),
                referrer    TEXT,
                user_agent  TEXT,
                FOREIGN KEY (code) REFERENCES short_urls(code)
            )
            """
        )

    # ------------------------------------------------------------------ #
    # Code generation
    # ------------------------------------------------------------------ #

    @staticmethod
    def generate_code(length: int = 6) -> str:
        """Return a random alphanumeric code with no ambiguous characters."""
        return "".join(secrets.choice(_ALPHABET) for _ in range(length))

    @staticmethod
    def validate_custom_code(code: str) -> bool:
        """Check that *code* is 3-20 chars, alphanumeric + hyphens."""
        return bool(_CUSTOM_CODE_RE.match(code))

    # ------------------------------------------------------------------ #
    # CRUD
    # ------------------------------------------------------------------ #

    def generate_short_url(
        self,
        original_url: str,
        base_url: str = "http://localhost:8000",
        entry_id: Optional[str] = None,
        custom_code: Optional[str] = None,
    ) -> str:
        """Create a short URL for *original_url* and return the full short URL.

        If *custom_code* is supplied and valid it will be used; otherwise a
        random code is generated.  Duplicate codes are retried transparently.
        """
        if custom_code:
            if not self.validate_custom_code(custom_code):
                raise ValueError(f"Invalid custom code: {custom_code!r}")
            code = custom_code
        else:
            # Generate a unique code
            for _ in range(10):
                code = self.generate_code()
                existing = database.fetch_one(
                    "SELECT code FROM short_urls WHERE code = ?", (code,)
                )
                if existing is None:
                    break
            else:
                raise RuntimeError("Could not generate a unique short code")

        try:
            database.execute(
                "INSERT INTO short_urls (code, original_url, entry_id) VALUES (?, ?, ?)",
                (code, original_url, entry_id),
            )
        except Exception:
            # Code may already exist for a custom code – update it
            database.execute(
                "UPDATE short_urls SET original_url = ?, entry_id = ? WHERE code = ?",
                (original_url, entry_id, code),
            )

        return f"{base_url.rstrip('/')}/s/{code}"

    def resolve(self, code: str) -> Optional[str]:
        """Return the original URL for *code*, or ``None``."""
        row = database.fetch_one(
            "SELECT original_url FROM short_urls WHERE code = ?", (code,)
        )
        return row["original_url"] if row else None

    def record_click(
        self,
        code: str,
        referrer: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> None:
        """Record a click event for *code*."""
        database.execute(
            "INSERT INTO short_url_clicks (code, referrer, user_agent) VALUES (?, ?, ?)",
            (code, referrer, user_agent),
        )
        database.execute(
            "UPDATE short_urls SET clicks = clicks + 1 WHERE code = ?",
            (code,),
        )

    def get_stats(self, code: str) -> Optional[dict]:
        """Return click stats for *code*.

        Keys: ``original_url``, ``clicks``, ``created_at``, ``recent_clicks``
        (last 10 click records with timestamps).
        """
        row = database.fetch_one(
            "SELECT original_url, clicks, created_at FROM short_urls WHERE code = ?",
            (code,),
        )
        if row is None:
            return None

        recent = database.fetch_all(
            "SELECT clicked_at, referrer, user_agent "
            "FROM short_url_clicks WHERE code = ? ORDER BY clicked_at DESC LIMIT 10",
            (code,),
        )

        return {
            "original_url": row["original_url"],
            "clicks": row["clicks"],
            "created_at": row["created_at"],
            "recent_clicks": [
                {
                    "clicked_at": r["clicked_at"],
                    "referrer": r["referrer"],
                    "user_agent": r["user_agent"],
                }
                for r in recent
            ],
        }

    # ------------------------------------------------------------------ #
    # Batch
    # ------------------------------------------------------------------ #

    def batch_create(
        self,
        entries: list[tuple[str, Optional[str]]],
        base_url: str = "http://localhost:8000",
    ) -> list[str]:
        """Create short URLs for a batch of ``(original_url, entry_id)`` pairs.

        Returns a list of full short URLs in the same order as *entries*.
        """
        results: list[str] = []
        for original_url, entry_id in entries:
            short = self.generate_short_url(
                original_url, base_url=base_url, entry_id=entry_id
            )
            results.append(short)
        return results
