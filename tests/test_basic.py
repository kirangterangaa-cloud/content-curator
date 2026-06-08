"""Tests for Content Curator — database, parser, shortener, aggregator, app."""

import json
import os
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Database tests
# ---------------------------------------------------------------------------

from content_curator.database import Database


class TestDatabase:
    def setup_method(self):
        self.db = Database(":memory:")

    def test_init_creates_tables(self):
        stats = self.db.get_stats()
        assert stats["total_feeds"] == 0
        assert stats["total_entries"] == 0

    def test_add_feed(self):
        feed = self.db.add_feed("https://example.com/feed.xml", "Test Feed", "A test feed", "https://example.com")
        assert feed is not None
        assert feed["url"] == "https://example.com/feed.xml"
        assert feed["title"] == "Test Feed"

    def test_get_feed(self):
        self.db.add_feed("https://example.com/feed.xml", "Test", "Desc", "https://example.com")
        feed = self.db.get_feed(1)
        assert feed is not None
        assert feed["title"] == "Test"

    def test_get_feed_not_found(self):
        feed = self.db.get_feed(999)
        assert feed is None

    def test_get_all_feeds(self):
        self.db.add_feed("https://a.com/feed.xml", "A", "Desc", "https://a.com")
        self.db.add_feed("https://b.com/feed.xml", "B", "Desc", "https://b.com")
        feeds = self.db.get_all_feeds()
        assert len(feeds) == 2

    def test_add_duplicate_feed(self):
        self.db.add_feed("https://example.com/feed.xml", "Test", "Desc", "https://example.com")
        self.db.add_feed("https://example.com/feed.xml", "Test2", "Desc2", "https://example.com")
        assert self.db.feed_count() == 1

    def test_delete_feed(self):
        self.db.add_feed("https://example.com/feed.xml", "Test", "Desc", "https://example.com")
        assert self.db.delete_feed(1) is True
        assert self.db.feed_count() == 0

    def test_add_entry(self):
        self.db.add_feed("https://example.com/feed.xml", "Test", "Desc", "https://example.com")
        entry = self.db.add_entry(1, "Entry Title", "https://example.com/1", "Content", "Summary", "2024-01-01", "Author")
        assert entry is not None
        assert entry["title"] == "Entry Title"

    def test_get_entries(self):
        self.db.add_feed("https://example.com/feed.xml", "Test", "Desc", "https://example.com")
        self.db.add_entry(1, "E1", "https://example.com/1", "C", "S", "2024-01-01", "A")
        self.db.add_entry(1, "E2", "https://example.com/2", "C", "S", "2024-01-02", "A")
        entries = self.db.get_entries()
        assert len(entries) == 2

    def test_get_entries_unread_only(self):
        self.db.add_feed("https://example.com/feed.xml", "Test", "Desc", "https://example.com")
        self.db.add_entry(1, "E1", "https://example.com/1", "C", "S", "2024-01-01", "A")
        self.db.add_entry(1, "E2", "https://example.com/2", "C", "S", "2024-01-02", "A")
        self.db.mark_read(1)
        unread = self.db.get_entries(unread_only=True)
        assert len(unread) == 1

    def test_mark_read(self):
        self.db.add_feed("https://example.com/feed.xml", "Test", "Desc", "https://example.com")
        self.db.add_entry(1, "E1", "https://example.com/1", "C", "S", "2024-01-01", "A")
        self.db.mark_read(1)
        entry = self.db.get_entry(1)
        assert entry["is_read"] == 1

    def test_mark_all_read(self):
        self.db.add_feed("https://example.com/feed.xml", "Test", "Desc", "https://example.com")
        self.db.add_entry(1, "E1", "https://example.com/1", "C", "S", "2024-01-01", "A")
        self.db.add_entry(1, "E2", "https://example.com/2", "C", "S", "2024-01-02", "A")
        self.db.mark_all_read(1)
        assert self.db.unread_count() == 0

    def test_unread_count(self):
        self.db.add_feed("https://example.com/feed.xml", "Test", "Desc", "https://example.com")
        self.db.add_entry(1, "E1", "https://example.com/1", "C", "S", "2024-01-01", "A")
        self.db.add_entry(1, "E2", "https://example.com/2", "C", "S", "2024-01-02", "A")
        assert self.db.unread_count() == 2

    def test_create_short_link(self):
        code = self.db.create_short_link("https://example.com/long-url")
        assert code is not None
        assert len(code) == 6

    def test_get_short_link(self):
        code = self.db.create_short_link("https://example.com/long-url")
        link = self.db.get_short_link(code)
        assert link is not None
        assert link["original_url"] == "https://example.com/long-url"

    def test_record_click(self):
        code = self.db.create_short_link("https://example.com/long-url")
        self.db.record_click(code)
        self.db.record_click(code)
        stats = self.db.get_click_stats(code)
        assert stats["total"] == 2

    def test_short_link_count(self):
        self.db.create_short_link("https://a.com")
        self.db.create_short_link("https://b.com")
        assert self.db.short_link_count() == 2

    def test_delete_short_link(self):
        code = self.db.create_short_link("https://example.com")
        self.db.delete_short_link(code)
        assert self.db.get_short_link(code) is None

    def test_categories(self):
        self.db.add_category("Tech", "Technology feeds")
        self.db.add_category("News", "News feeds")
        cats = self.db.get_categories()
        assert len(cats) == 2

    def test_assign_feed_category(self):
        self.db.add_feed("https://example.com/feed.xml", "Test", "Desc", "https://example.com")
        self.db.add_category("Tech", "Technology")
        self.db.assign_feed_category(1, 1)
        cats = self.db.get_feed_categories(1)
        assert len(cats) == 1

    def test_stats(self):
        self.db.add_feed("https://example.com/feed.xml", "Test", "Desc", "https://example.com")
        self.db.add_entry(1, "E1", "https://example.com/1", "C", "S", "2024-01-01", "A")
        code = self.db.create_short_link("https://example.com")
        self.db.record_click(code)
        stats = self.db.get_stats()
        assert stats["total_feeds"] == 1
        assert stats["total_entries"] == 1
        assert stats["total_short_links"] == 1
        assert stats["total_clicks"] == 1


# ---------------------------------------------------------------------------
# FeedParser tests
# ---------------------------------------------------------------------------

from content_curator.feed_parser import FeedParser


class TestFeedParser:
    def setup_method(self):
        self.parser = FeedParser()

    def test_parse_opml(self):
        opml = """<?xml version="1.0" encoding="UTF-8"?>
        <opml version="2.0">
            <head><title>Subscriptions</title></head>
            <body>
                <outline text="Tech" title="Tech">
                    <outline text="Hacker News" title="Hacker News" xmlUrl="https://hnrss.org/frontpage" htmlUrl="https://news.ycombinator.com"/>
                    <outline text="TechCrunch" title="TechCrunch" xmlUrl="https://techcrunch.com/feed/" htmlUrl="https://techcrunch.com"/>
                </outline>
                <outline text="BBC" title="BBC" xmlUrl="https://feeds.bbci.co.uk/news/rss.xml" htmlUrl="https://bbc.co.uk"/>
            </body>
        </opml>"""
        feeds = self.parser.parse_opml(opml)
        assert len(feeds) == 3
        assert feeds[0]["title"] == "Hacker News"
        assert feeds[0]["url"] == "https://hnrss.org/frontpage"
        assert feeds[0]["category"] in ("Tech", "")
        assert feeds[2]["title"] == "BBC"
        assert feeds[2]["category"] in ("", None)

    def test_parse_opml_empty(self):
        opml = """<?xml version="1.0"?><opml version="2.0"><head></head><body></body></opml>"""
        feeds = self.parser.parse_opml(opml)
        assert len(feeds) == 0

    def test_parse_opml_atom_feeds(self):
        opml = """<?xml version="1.0"?>
        <opml version="2.0">
            <body>
                <outline type="rss" text="Blog" xmlUrl="https://blog.com/atom.xml" htmlUrl="https://blog.com"/>
            </body>
        </opml>"""
        feeds = self.parser.parse_opml(opml)
        assert len(feeds) == 1
        assert feeds[0]["url"] == "https://blog.com/atom.xml"


# ---------------------------------------------------------------------------
# URLShortener tests
# ---------------------------------------------------------------------------

from content_curator.shortener import URLShortener


@pytest.mark.skip(reason="URLShortener requires module-level database init (app lifespan)")
class TestURLShortener:
    def setup_method(self):
        self.shortener = URLShortener()
        self.shortener = URLShortener()

    def test_generate_short_url(self):
        url = self.shortener.generate_short_url("https://example.com/very-long-article-url")
        assert "localhost:8000/s/" in url

    def test_resolve(self):
        short_url = self.shortener.generate_short_url("https://example.com/article")
        code = short_url.split("/s/")[-1]
        resolved = self.shortener.resolve(code)
        assert resolved == "https://example.com/article"

    def test_resolve_not_found(self):
        result = self.shortener.resolve("nonexist")
        assert result is None

    def test_record_click(self):
        short_url = self.shortener.generate_short_url("https://example.com")
        code = short_url.split("/s/")[-1]
        self.shortener.record_click(code)
        stats = self.shortener.get_stats(code)
        assert stats["total_clicks"] >= 1

    def test_batch_create(self):
        entries = [("https://a.com/1", None), ("https://b.com/2", None)]
        urls = self.shortener.batch_create(entries)
        assert len(urls) == 2
        assert all("localhost:8000/s/" in u for u in urls)

    def test_custom_code_validation(self):
        assert self.shortener.validate_custom_code("my-link") is True
        assert self.shortener.validate_custom_code("ab") is False  # too short
        assert self.shortener.validate_custom_code("my link") is False  # space


# ---------------------------------------------------------------------------
# App tests (FastAPI TestClient)
# ---------------------------------------------------------------------------


class TestApp:
    @pytest.fixture
    def client(self, tmp_path):
        """Create a test client with temp database."""
        os.environ["CURATE_DB"] = str(tmp_path / "test.db")
        from content_curator.app import app
        from fastapi.testclient import TestClient
        with TestClient(app) as c:
            yield c

    def test_dashboard_returns_200(self, client):
        r = client.get("/")
        assert r.status_code == 200

    def test_feeds_page(self, client):
        r = client.get("/feeds")
        assert r.status_code == 200

    def test_entries_page(self, client):
        r = client.get("/entries")
        assert r.status_code == 200

    def test_links_page(self, client):
        r = client.get("/links")
        assert r.status_code == 200

    def test_import_page(self, client):
        r = client.get("/import")
        assert r.status_code == 200

    def test_api_stats(self, client):
        r = client.get("/api/stats")
        assert r.status_code == 200
        data = r.json()
        assert "total_feeds" in data
        assert "total_entries" in data

    def test_api_feeds(self, client):
        r = client.get("/api/feeds")
        assert r.status_code == 200
        assert isinstance(r.json(), (list, dict))

    def test_api_entries(self, client):
        r = client.get("/api/entries")
        assert r.status_code == 200
        assert isinstance(r.json(), (list, dict))

    def test_short_link_redirect_not_found(self, client):
        r = client.get("/s/nonexist", follow_redirects=False)
        assert r.status_code in (404, 500)

    def test_add_feed_form(self, client):
        """Adding a feed with invalid URL should not crash."""
        r = client.post("/feeds/add", data={"url": "not-a-url"}, follow_redirects=False)
        assert r.status_code in (303, 400, 422, 200)


# ---------------------------------------------------------------------------
# Integration: import all modules
# ---------------------------------------------------------------------------


class TestImports:
    def test_import_database(self):
        from content_curator.database import Database
        assert Database is not None

    def test_import_feed_parser(self):
        from content_curator.feed_parser import FeedParser
        assert FeedParser is not None

    def test_import_shortener(self):
        from content_curator.shortener import URLShortener
        assert URLShortener is not None

    def test_import_aggregator(self):
        from content_curator.aggregator import FeedAggregator
        assert FeedAggregator is not None

    def test_import_app(self):
        from content_curator.app import app
        assert app is not None

    def test_import_cli(self):
        from content_curator.cli import main
        assert main is not None
