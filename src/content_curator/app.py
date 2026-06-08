"""Content Curator — FastAPI web application.

RSS feed aggregator + URL shortener with a Jinja2-rendered dashboard,
REST API endpoints, OPML import/export, and short-link tracking.
"""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Form, HTTPException, Query, Request, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .database import Database
from .feed_parser import FeedParser
from .aggregator import FeedAggregator

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("content_curator")

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

_BASE_DIR = Path(__file__).resolve().parent
_STATIC_DIR = _BASE_DIR / "static"
_TEMPLATES_DIR = _BASE_DIR / "templates"

# Ensure directories exist so the app doesn't crash on first run
_STATIC_DIR.mkdir(parents=True, exist_ok=True)
_TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Database path (configurable via CURATE_DB env var)
# ---------------------------------------------------------------------------

DB_PATH = os.environ.get("CURATE_DB", str(_BASE_DIR / "content_curator.db"))

# ---------------------------------------------------------------------------
# Module-level singletons (initialised in the lifespan)
# ---------------------------------------------------------------------------

db: Database  # assigned during startup
parser: FeedParser  # assigned during startup
aggregator: FeedAggregator  # assigned during startup


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_datetime(value: str | None) -> str:
    """Attempt to normalise a datetime string for display."""
    if not value:
        return "—"
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(value)[:19]


# ---------------------------------------------------------------------------
# Lifespan (startup / shutdown)
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(application: FastAPI):
    """Initialise database, parser, and aggregator on startup."""
    global db, parser, aggregator
    logger.info("Initialising Content Curator (db=%s)", DB_PATH)

    db = Database(DB_PATH)
    parser = FeedParser()
    aggregator = FeedAggregator(db, parser)

    # Make helpers available to templates
    application.state.db = db
    application.state.parser = parser
    application.state.aggregator = aggregator

    logger.info("Content Curator ready")
    yield

    logger.info("Shutting down Content Curator")
    db.close()


# ---------------------------------------------------------------------------
# FastAPI application
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Content Curator",
    description="RSS feed aggregator + URL shortener",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS — allow all origins for API endpoints (tighten for production)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Static files & templates
app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))

# Register custom Jinja2 filters
templates.env.filters["datetime_fmt"] = _parse_datetime

# ---------------------------------------------------------------------------
# Page routes (HTML)
# ---------------------------------------------------------------------------


@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    """Dashboard — feeds with unread counts, recent entries, global stats."""
    feeds = db.get_all_feeds()
    # Enrich feeds with unread counts
    for feed in feeds:
        entries = db.get_entries(feed_id=feed["id"], unread_only=True, limit=10000)
        feed["unread_count"] = len(entries)

    recent_entries = db.get_entries(limit=20)
    stats = db.get_stats()

    return templates.TemplateResponse(
        request,
        "dashboard.html",
                {            "feeds": feeds,
            "recent_entries": recent_entries,
            "stats": stats,
        },
    )


@app.get("/feeds", response_class=HTMLResponse)
async def feeds_page(request: Request):
    """List all feeds."""
    feeds = db.get_all_feeds()
    for feed in feeds:
        entries = db.get_entries(feed_id=feed["id"], unread_only=True, limit=10000)
        feed["unread_count"] = len(entries)
        feed["total_count"] = db.entry_count()
    return templates.TemplateResponse(
        request,
        "feeds.html",
                { "feeds": feeds},
    )


@app.post("/feeds/add")
async def add_feed(url: str = Form(...)):
    """Add a new feed by URL (form field)."""
    if not url.strip():
        raise HTTPException(status_code=400, detail="URL is required")

    url = url.strip()

    # Try to parse the feed first
    parsed = parser.parse_feed(url)
    if parsed is None:
        # Attempt feed-URL discovery from a site URL
        discovered = parser.extract_feed_url(url)
        if discovered:
            parsed = parser.parse_feed(discovered)
            url = discovered

    if parsed is None:
        raise HTTPException(
            status_code=422,
            detail=f"Could not find or parse a feed at: {url}",
        )

    # Persist the feed
    feed = db.add_feed(
        url=url,
        title=parsed.get("title", ""),
        description=parsed.get("description", ""),
        site_url=parsed.get("site_url", ""),
    )

    # Store initial entries
    for entry in parsed.get("entries", []):
        db.add_entry(
            feed_id=feed["id"],
            title=entry.get("title", ""),
            url=entry.get("link", entry.get("url", "")),
            content=entry.get("content", ""),
            summary=entry.get("summary", ""),
            published=entry.get("published"),
            author=entry.get("author", ""),
        )

    return RedirectResponse(url="/feeds", status_code=303)


@app.post("/feeds/{feed_id}/refresh")
async def refresh_feed(feed_id: int):
    """Refresh a single feed, fetching new entries."""
    feed = db.get_feed(feed_id)
    if not feed:
        raise HTTPException(status_code=404, detail="Feed not found")

    parsed = parser.parse_feed(feed["url"])
    if parsed is None:
        raise HTTPException(
            status_code=502,
            detail=f"Failed to fetch feed: {feed['url']}",
        )

    # Update feed metadata
    db.update_feed(
        feed_id,
        title=parsed.get("title", feed.get("title", "")),
        description=parsed.get("description", feed.get("description", "")),
        site_url=parsed.get("site_url", feed.get("site_url", "")),
        last_fetched=_now_iso(),
    )

    # Insert new entries (duplicate URLs are silently ignored by UNIQUE constraint)
    new_count = 0
    for entry in parsed.get("entries", []):
        url = entry.get("link", entry.get("url", ""))
        if not url:
            continue
        existing = None
        try:
            existing = db.get_entries(feed_id=feed_id, limit=10000)
            existing_urls = {e.get("url") for e in existing}
        except Exception:
            existing_urls = set()

        if url not in existing_urls:
            db.add_entry(
                feed_id=feed_id,
                title=entry.get("title", ""),
                url=url,
                content=entry.get("content", ""),
                summary=entry.get("summary", ""),
                published=entry.get("published"),
                author=entry.get("author", ""),
            )
            new_count += 1

    return RedirectResponse(url="/feeds", status_code=303)


@app.post("/feeds/{feed_id}/delete")
async def delete_feed(feed_id: int):
    """Delete a feed and all its entries (cascade)."""
    if not db.delete_feed(feed_id):
        raise HTTPException(status_code=404, detail="Feed not found")
    return RedirectResponse(url="/feeds", status_code=303)


@app.get("/entries", response_class=HTMLResponse)
async def entries_page(
    request: Request,
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    feed_id: Optional[int] = Query(None),
    unread_only: bool = Query(False),
):
    """List entries with pagination, optional feed filter and unread toggle."""
    offset = (page - 1) * per_page
    entries = db.get_entries(
        feed_id=feed_id,
        unread_only=unread_only,
        limit=per_page,
        offset=offset,
    )
    # Enrich with feed title
    feeds_map: dict[int, dict] = {}
    for feed in db.get_all_feeds():
        feeds_map[feed["id"]] = feed

    for entry in entries:
        feed = feeds_map.get(entry.get("feed_id"), {})
        entry["feed_title"] = feed.get("title", "")
        # Generate short link for display
        entry["short_url"] = f"/s/{entry.get('short_code', '')}" if entry.get("short_code") else ""

    # Simple pagination metadata
    total = db.entry_count() if not feed_id and not unread_only else len(entries) + offset
    total_pages = max(1, (total + per_page - 1) // per_page)
    feeds = db.get_all_feeds()

    return templates.TemplateResponse(
        request,
        "entries.html",
                {            "entries": entries,
            "page": page,
            "per_page": per_page,
            "total_pages": total_pages,
            "feed_id": feed_id,
            "unread_only": unread_only,
            "feeds": feeds,
        },
    )


@app.get("/entries/{entry_id}", response_class=HTMLResponse)
async def entry_detail(request: Request, entry_id: int):
    """Read a single entry, auto-mark as read."""
    entry = db.get_entry(entry_id)
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")

    # Auto-mark as read
    if not entry.get("is_read"):
        db.mark_read(entry_id)
        entry["is_read"] = 1

    # Enrich with feed title
    feed = db.get_feed(entry.get("feed_id"))
    entry["feed_title"] = feed.get("title", "") if feed else ""

    return templates.TemplateResponse(
        request,
        "entry_detail.html",
                { "entry": entry},
    )


@app.post("/entries/{entry_id}/read")
async def mark_entry_read(entry_id: int):
    """Mark a single entry as read."""
    if not db.mark_read(entry_id):
        raise HTTPException(status_code=404, detail="Entry not found")
    return RedirectResponse(url="/entries", status_code=303)


@app.post("/entries/read-all")
async def mark_all_read(feed_id: Optional[int] = Form(None)):
    """Mark all entries as read, optionally scoped to a feed."""
    if feed_id is not None:
        db.mark_all_read(feed_id)
    else:
        # Mark ALL entries across all feeds
        feeds = db.get_all_feeds()
        for feed in feeds:
            db.mark_all_read(feed["id"])
    return RedirectResponse(url="/entries", status_code=303)


# ---------------------------------------------------------------------------
# Short-link routes
# ---------------------------------------------------------------------------


@app.get("/links", response_class=HTMLResponse)
async def links_page(request: Request):
    """List all short links with click stats."""
    # Gather short links directly from the database
    rows = db._conn.execute(
        "SELECT * FROM short_links ORDER BY created_at DESC"
    ).fetchall()
    links = [dict(r) for r in rows]
    return templates.TemplateResponse(
        request,
        "links.html",
                { "links": links},
    )


@app.get("/s/{code}")
async def redirect_short_link(code: str, request: Request):
    """Redirect to original URL and record the click."""
    link = db.get_short_link(code)
    if not link:
        raise HTTPException(status_code=404, detail="Short link not found")

    db.record_click(code)
    return RedirectResponse(url=link["original_url"], status_code=307)


# ---------------------------------------------------------------------------
# OPML import / export
# ---------------------------------------------------------------------------


@app.get("/import", response_class=HTMLResponse)
async def import_page(request: Request):
    """Show the OPML import form."""
    return templates.TemplateResponse(request, "import.html")


@app.post("/import")
async def import_opml(request: Request, file: UploadFile = File(...)):
    """Handle OPML file upload and import feeds."""
    if not file.filename or not file.filename.endswith((".opml", ".xml", ".opml.xml")):
        raise HTTPException(
            status_code=400,
            detail="Please upload a valid .opml or .xml file",
        )

    content_bytes = await file.read()
    try:
        content = content_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="File must be UTF-8 encoded")

    feeds = parser.parse_opml(content)
    if not feeds:
        raise HTTPException(status_code=422, detail="No valid feeds found in OPML file")

    imported = 0
    skipped = 0
    errors: list[str] = []

    for feed_desc in feeds:
        url = feed_desc.get("url", "")
        if not url:
            skipped += 1
            continue
        try:
            parsed = parser.parse_feed(url)
            if parsed is None:
                skipped += 1
                errors.append(f"{feed_desc.get('title', url)}: could not parse feed")
                continue

            db.add_feed(
                url=url,
                title=parsed.get("title", feed_desc.get("title", "")),
                description=parsed.get("description", ""),
                site_url=parsed.get("site_url", ""),
            )
            # Store entries
            feed = db.get_all_feeds()
            feed_obj = next((f for f in feed if f["url"] == url), None)
            if feed_obj:
                for entry in parsed.get("entries", []):
                    db.add_entry(
                        feed_id=feed_obj["id"],
                        title=entry.get("title", ""),
                        url=entry.get("link", entry.get("url", "")),
                        content=entry.get("content", ""),
                        summary=entry.get("summary", ""),
                        published=entry.get("published"),
                        author=entry.get("author", ""),
                    )
            imported += 1
        except Exception as exc:
            skipped += 1
            errors.append(f"{feed_desc.get('title', url)}: {exc}")

    return templates.TemplateResponse(
        request,
        "import_result.html",
                {            "imported": imported,
            "skipped": skipped,
            "errors": errors,
        },
    )


@app.get("/export")
async def export_opml():
    """Download the current feed list as an OPML file."""
    feeds = db.get_all_feeds()
    opml_text = _generate_opml(feeds)

    from io import StringIO

    buf = StringIO(opml_text)
    return StreamingResponse(
        buf,
        media_type="application/xml",
        headers={"Content-Disposition": "attachment; filename=content-curator.opml"},
    )


# ---------------------------------------------------------------------------
# JSON API endpoints
# ---------------------------------------------------------------------------


@app.get("/api/stats")
async def api_stats():
    """Global statistics as JSON."""
    return db.get_stats()


@app.get("/api/entries")
async def api_entries(
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    feed_id: Optional[int] = Query(None),
    unread_only: bool = Query(False),
):
    """Entries as JSON with pagination."""
    offset = (page - 1) * per_page
    entries = db.get_entries(
        feed_id=feed_id,
        unread_only=unread_only,
        limit=per_page,
        offset=offset,
    )
    # Enrich with feed title
    feeds_map = {f["id"]: f for f in db.get_all_feeds()}
    for entry in entries:
        entry["feed_title"] = feeds_map.get(entry.get("feed_id"), {}).get("title", "")

    return {
        "page": page,
        "per_page": per_page,
        "entries": entries,
    }


@app.get("/api/feeds")
async def api_feeds():
    """All feeds as JSON with entry counts."""
    feeds = db.get_all_feeds()
    for feed in feeds:
        feed["unread_count"] = len(
            db.get_entries(feed_id=feed["id"], unread_only=True, limit=10000)
        )
    return {"feeds": feeds}


# ---------------------------------------------------------------------------
# OPML generation helper
# ---------------------------------------------------------------------------


def _generate_opml(feeds: list[dict]) -> str:
    """Build a minimal OPML 2.0 document from the feeds list."""
    now = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<opml version="2.0">',
        "  <head>",
        "    <title>Content Curator Subscriptions</title>",
        f"    <dateCreated>{now}</dateCreated>",
        "  </head>",
        "  <body>",
    ]
    for feed in feeds:
        title = _xml_escape(feed.get("title", ""))
        xml_url = _xml_escape(feed.get("url", ""))
        html_url = _xml_escape(feed.get("site_url", ""))
        lines.append(
            f'    <outline text="{title}" title="{title}" type="rss" '
            f'xmlUrl="{xml_url}" htmlUrl="{html_url}" />'
        )
    lines.append("  </body>")
    lines.append("</opml>")
    return "\n".join(lines)


def _xml_escape(text: str) -> str:
    """Escape XML special characters."""
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


# ---------------------------------------------------------------------------
# Error handlers
# ---------------------------------------------------------------------------


@app.exception_handler(404)
async def not_found_handler(request: Request, exc: HTTPException):
    """Return HTML 404 for browser requests, JSON for API requests."""
    if request.url.path.startswith("/api/"):
        return HTMLResponse(
            content='{"detail": "Not found"}',
            status_code=404,
            media_type="application/json",
        )
    return templates.TemplateResponse(
        request,
        "error.html",
                { "status_code": 404, "detail": "Page not found"},
        status_code=404,
    )


@app.exception_handler(500)
async def server_error_handler(request: Request, exc: Exception):
    """Catch-all for unhandled server errors."""
    logger.exception("Unhandled exception: %s", exc)
    if request.url.path.startswith("/api/"):
        return HTMLResponse(
            content='{"detail": "Internal server error"}',
            status_code=500,
            media_type="application/json",
        )
    return templates.TemplateResponse(
        request,
        "error.html",
                { "status_code": 500, "detail": "Internal server error"},
        status_code=500,
    )
