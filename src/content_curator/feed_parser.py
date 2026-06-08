"""Feed parsing module for RSS/Atom feeds and OPML import."""

import re
import time
import logging
from html.parser import HTMLParser
from typing import Optional
from xml.etree import ElementTree

import feedparser
import httpx

logger = logging.getLogger(__name__)

HTTP_TIMEOUT = 15


class _HTMLStripper(HTMLParser):
    """Strip HTML tags, keeping only text content."""

    def __init__(self):
        super().__init__()
        self._parts: list[str] = []

    def handle_data(self, data: str):
        self._parts.append(data)

    def get_text(self) -> str:
        return "".join(self._parts)


def _strip_tags(html: str) -> str:
    """Remove all HTML tags from *html* and return plain text."""
    if not html:
        return ""
    stripper = _HTMLStripper()
    try:
        stripper.feed(html)
    except Exception:
        # If the fragment is badly malformed, fall back to regex strip
        return re.sub(r"<[^>]+>", "", html).strip()
    return stripper.get_text().strip()


def _struct_time_to_iso(st: time.struct_time | None) -> str | None:
    """Convert a ``time.struct_time`` to an ISO-8601 string."""
    if st is None:
        return None
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%S%z", st)
    except Exception:
        return None


def _extract_entry(raw: dict) -> dict:
    """Normalise a single feedparser entry dict."""
    published = None
    for attr in ("published_parsed", "updated_parsed"):
        pt = getattr(raw, attr, None) if hasattr(raw, "get") else raw.get(attr)
        if pt is not None:
            published = _struct_time_to_iso(pt)
            break

    content_raw = ""
    if hasattr(raw, "get"):
        content_list = raw.get("content")
        if content_list:
            content_raw = content_list[0].get("value", "")
        elif raw.get("summary_detail", {}).get("type", "").startswith("text/html"):
            content_raw = raw.get("summary", "")
        else:
            content_raw = raw.get("summary", "")
    else:
        content_raw = getattr(raw, "summary", "")

    summary_raw = raw.get("summary", "") if hasattr(raw, "get") else getattr(raw, "summary", "")

    return {
        "title": raw.get("title", "") if hasattr(raw, "get") else getattr(raw, "title", ""),
        "url": raw.get("link", "") if hasattr(raw, "get") else getattr(raw, "link", ""),
        "content": content_raw,  # keep original HTML
        "summary": _strip_tags(summary_raw),  # plain-text preview
        "published": published,
        "author": raw.get("author", None) if hasattr(raw, "get") else getattr(raw, "author", None),
    }


class FeedParser:
    """Parse RSS/Atom feeds, OPML files, and discover feed URLs."""

    # ------------------------------------------------------------------ #
    # Feed parsing
    # ------------------------------------------------------------------ #

    def parse_feed(self, url: str) -> Optional[dict]:
        """Fetch and parse a feed at *url*.

        Returns a dict with keys ``title``, ``description``, ``site_url``,
        and ``entries`` on success, or ``None`` with an ``error`` key on
        failure.
        """
        try:
            resp = httpx.get(url, timeout=HTTP_TIMEOUT, follow_redirects=True)
            resp.raise_for_status()
        except httpx.TimeoutException:
            logger.warning("Timeout fetching feed: %s", url)
            return None
        except httpx.HTTPError as exc:
            logger.warning("HTTP error fetching feed %s: %s", url, exc)
            return None

        feed = feedparser.parse(resp.text)

        if feed.bozo and not feed.entries:
            logger.warning("Malformed feed at %s: %s", url, feed.bozo_exception)
            return None

        return {
            "title": feed.feed.get("title", ""),
            "description": feed.feed.get("subtitle", feed.feed.get("description", "")),
            "site_url": feed.feed.get("link", ""),
            "entries": [_extract_entry(e) for e in feed.entries],
        }

    # ------------------------------------------------------------------ #
    # OPML import
    # ------------------------------------------------------------------ #

    def parse_opml(self, opml_text: str) -> list[dict]:
        """Parse an OPML document and return a list of feed descriptors.

        Each descriptor has ``url``, ``title``, and ``category`` keys.
        """
        results: list[dict] = []
        try:
            root = ElementTree.fromstring(opml_text)
        except ElementTree.ParseError as exc:
            logger.warning("Failed to parse OPML: %s", exc)
            return results

        for outline in root.iter("outline"):
            xml_url = outline.get("xmlUrl") or outline.get("xmlurl")
            if not xml_url:
                continue
            results.append({
                "url": xml_url,
                "title": outline.get("title", outline.get("text", "")),
                "category": outline.get("category", ""),
            })

        return results

    # ------------------------------------------------------------------ #
    # Feed-URL discovery
    # ------------------------------------------------------------------ #

    def extract_feed_url(self, site_url: str) -> Optional[str]:
        """Try to discover an RSS/Atom feed URL from *site_url* by looking
        for ``<link>`` tags with appropriate ``type`` attributes.
        """
        try:
            resp = httpx.get(site_url, timeout=HTTP_TIMEOUT, follow_redirects=True)
            resp.raise_for_status()
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            logger.warning("Could not fetch site for feed discovery %s: %s", site_url, exc)
            return None

        html = resp.text

        # Look for <link rel="alternate" type="application/rss+xml" href="...">
        for match in re.finditer(
            r'<link[^>]+type=["\']application/(rss|atom)\+xml["\'][^>]*>',
            html,
            re.IGNORECASE,
        ):
            tag = match.group(0)
            href_match = re.search(r'href=["\']([^"\']+)["\']', tag, re.IGNORECASE)
            if href_match:
                feed_url = href_match.group(1)
                # Resolve relative URLs
                if feed_url.startswith("/"):
                    from urllib.parse import urljoin
                    feed_url = urljoin(site_url, feed_url)
                return feed_url

        return None
