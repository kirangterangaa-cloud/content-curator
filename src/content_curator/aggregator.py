"""Feed aggregation logic — orchestrates database, parser, and shortener."""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any

from . import database as db_module
from . import feed_parser
from . import shortener

log = logging.getLogger(__name__)


def _auto_short_link() -> str:
    """Generate a short link code (8 chars, alphanumeric)."""
    import secrets
    import string
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(8))


def _extract_entries(parsed: dict) -> list[dict]:
    """Normalise parsed feed entries into a flat list of dicts."""
    return [
        {
            "title": e.get("title", ""),
            "link": e.get("link", ""),
            "content": e.get("content", e.get("summary", "")),
            "published": e.get("published", ""),
            "author": e.get("author", ""),
            "guid": e.get("id") or e.get("link") or e.get("title", ""),
        }
        for e in parsed.get("entries", [])
    ]


def _parse_opml(text: str) -> list[dict]:
    """Parse OPML XML and return list of {xml_url, html_url, title}."""
    root = ET.fromstring(text)
    feeds: list[dict] = []
    for outline in root.iter("outline"):
        xml_url = outline.get("xmlUrl") or outline.get("xmlurl")
        if xml_url:
            feeds.append(
                {
                    "xml_url": xml_url,
                    "html_url": outline.get("htmlUrl", outline.get("htmlurl", "")),
                    "title": outline.get("title", outline.get("text", "")),
                }
            )
    return feeds


def _to_opml(feeds: list[dict]) -> str:
    """Build an OPML 2.0 XML string from a list of feed dicts."""
    opml = ET.Element("opml", version="2.0")
    head = ET.SubElement(opml, "head")
    ET.SubElement(head, "title").text = "Content Curator Subscriptions"
    ET.SubElement(head, "dateCreated").text = (
        datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")
    )
    body = ET.SubElement(opml, "body")
    for f in feeds:
        ET.SubElement(
            body,
            "outline",
            text=f.get("title", ""),
            title=f.get("title", ""),
            type="rss",
            xmlUrl=f.get("url", ""),
            htmlUrl=f.get("site_url", ""),
        )
    ET.indent(opml, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(opml, encoding="unicode")


class FeedAggregator:
    """High-level API that glues database, parser, and shortener together."""

    def __init__(self, db: Any, parser: Any) -> None:
        self.db = db
        self.parser = parser

    # ------------------------------------------------------------------
    # Feed CRUD
    # ------------------------------------------------------------------

    def add_feed(self, url: str) -> dict:
        """Add a feed.  *url* may be a site URL — we auto-discover the feed."""
        try:
            resolved_url, parsed = self.parser.discover_and_parse(url)
        except Exception as exc:
            raise ValueError(f"Could not discover/parse feed at {url}: {exc}") from exc

        feed_info = {
            "url": resolved_url,
            "title": parsed.get("title", resolved_url),
            "description": parsed.get("description", ""),
            "site_url": parsed.get("link", ""),
        }
        existing = self.db.get_feed_by_url(resolved_url)
        if existing:
            return {**existing, "already_exists": True}

        feed_id = self.db.add_feed(feed_info)
        feed_info["id"] = feed_id
        feed_info["already_exists"] = False

        # Store initial entries
        for entry in _extract_entries(parsed):
            self._insert_entry(feed_id, entry)

        return feed_info

    def remove_feed(self, feed_id: int) -> bool:
        return self.db.remove_feed(feed_id)

    # ------------------------------------------------------------------
    # Refreshing
    # ------------------------------------------------------------------

    def refresh_feed(self, feed_id: int) -> dict:
        feed = self.db.get_feed(feed_id)
        if not feed:
            return {"new_entries": 0, "errors": [f"Feed {feed_id} not found"]}

        errors: list[str] = []
        new_count = 0
        try:
            parsed = self.parser.parse(feed["url"])
            self.db.update_feed_fetched(feed_id)
            seen_guids = self.db.get_entry_guids(feed_id)
            for entry in _extract_entries(parsed):
                if entry["guid"] not in seen_guids:
                    self._insert_entry(feed_id, entry)
                    new_count += 1
        except Exception as exc:
            errors.append(str(exc))
            log.exception("Error refreshing feed %s", feed_id)

        return {"new_entries": new_count, "errors": errors}

    def refresh_all(self) -> dict:
        feeds = self.db.get_all_feeds()
        results: list[dict] = []
        total_new = 0
        for feed in feeds:
            res = self.refresh_feed(feed["id"])
            res["feed_id"] = feed["id"]
            res["feed_title"] = feed.get("title", "")
            results.append(res)
            total_new += res["new_entries"]
        return {"total_new": total_new, "feed_results": results}

    # ------------------------------------------------------------------
    # OPML
    # ------------------------------------------------------------------

    def import_opml(self, opml_text: str) -> dict:
        feeds = _parse_opml(opml_text)
        imported = 0
        skipped = 0
        errors: list[str] = []
        for f in feeds:
            try:
                self.add_feed(f["xml_url"])
                imported += 1
            except Exception as exc:
                skipped += 1
                errors.append(f'{f.get("title", f["xml_url"])}: {exc}')
        return {"imported": imported, "skipped": skipped, "errors": errors}

    def export_opml(self) -> str:
        feeds = self.db.get_all_feeds()
        return _to_opml(feeds)

    # ------------------------------------------------------------------
    # Entries
    # ------------------------------------------------------------------

    def get_unread_entries(self, limit: int = 50) -> list[dict]:
        return self.db.get_entries(is_read=False, limit=limit, join_feed=True)

    def get_all_entries(self, limit: int = 50, offset: int = 0) -> list:
        return self.db.get_entries(limit=limit, offset=offset, join_feed=True)

    def search_entries(self, query: str) -> list:
        return self.db.search_entries(query)

    def mark_entry_read(self, entry_id: int) -> None:
        self.db.mark_entry_read(entry_id)

    def mark_feed_read(self, feed_id: int) -> None:
        self.db.mark_feed_read(feed_id)

    # ------------------------------------------------------------------
    # Stats
    # ------------------------------------------------------------------

    def get_feed_stats(self) -> dict:
        feeds = self.db.get_all_feeds()
        stats: dict[str, dict] = {}
        for feed in feeds:
            fid = feed["id"]
            stats[fid] = {
                "title": feed.get("title", ""),
                "total": self.db.count_entries(fid),
                "unread": self.db.count_entries(fid, unread=True),
                "last_fetched": feed.get("last_fetched", ""),
            }
        return stats

    def get_links(self) -> list[dict]:
        return self.db.get_links_with_stats()

    def get_entry(self, entry_id: int) -> dict | None:
        return self.db.get_entry(entry_id, join_feed=True)

    def get_all_feeds(self) -> list[dict]:
        return self.db.get_all_feeds()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _insert_entry(self, feed_id: int, entry: dict) -> None:
        short_code = _auto_short_link()
        entry["short_code"] = short_code
        entry["feed_id"] = feed_id
        self.db.add_entry(entry)
        self.db.add_link(short_code, entry.get("link", ""))
