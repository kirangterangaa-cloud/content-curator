# 📰 Content Curator

> RSS feed aggregator with automatic short-link generation. Curate your feeds, read in peace, share with short links.

[![version](https://img.shields.io/badge/version-1.0.0-8b7355?style=flat-square&labelColor=faf6f0)](https://github.com/kirangterangaa-cloud/content-curator)
[![python](https://img.shields.io/badge/python-3.10+-8b7355?style=flat-square&labelColor=faf6f0&logo=python&logoColor=8b7355)](https://python.org)
[![tests](https://img.shields.io/badge/tests-40%20passing-8b7355?style=flat-square&labelColor=faf6f0)](https://github.com/kirangterangaa-cloud/content-curator)
[![license](https://img.shields.io/badge/license-MIT-8b7355?style=flat-square&labelColor=faf6f0)](https://github.com/kirangterangaa-cloud/content-curator)
[![live](https://img.shields.io/badge/live-demo-8b7355?style=flat-square&labelColor=faf6f0)](https://kirangterangaa-cloud.github.io/content-curator/)

---

## What It Does

**Aggregate** RSS/Atom feeds from any source.
**Read** entries in a clean, distraction-free reader.
**Share** any entry with an auto-generated short link.
**Import/Export** your subscriptions via OPML.

```
    ┌─────────────┐     ┌──────────────┐     ┌───────────────┐
    │  RSS Feeds  │────▶│  Aggregator  │────▶│   Dashboard   │
    └─────────────┘     └──────┬───────┘     └───────────────┘
                               │                     │
                        ┌──────▼───────┐     ┌───────▼───────┐
                        │  Short Link  │     │  Entry Reader │
                        │  Generator   │     │  (web + CLI)  │
                        └──────────────┘     └───────────────┘
```

---

## Install

```bash
git clone https://github.com/kirangterangaa-cloud/content-curator.git
cd content-curator
pip install -e .
```

---

## Quick Start

```bash
# Add a feed
curate add https://hnrss.org/frontpage

# Refresh all feeds
curate refresh

# Read entries
curate entries --unread

# Start web server
curate serve --port 8000
```

Open `http://localhost:8000` for the web dashboard.

---

## CLI Commands

| Command | What it does |
|---|---|
| `curate serve` | Start FastAPI web server |
| `curate feeds` | List all feeds with unread counts |
| `curate add <url>` | Add a new RSS feed |
| `curate remove <id>` | Remove a feed |
| `curate refresh` | Fetch new entries from all feeds |
| `curate entries` | List entries (with --unread, --feed filters) |
| `curate read <id>` | Read full entry content |
| `curate links` | List short links with click stats |
| `curate import <file.opml>` | Import feeds from OPML |
| `curate export` | Export feeds as OPML |
| `curate stats` | Show dashboard statistics |

---

## Web Dashboard

Warm newspaper aesthetic — cream background, serif typography, card-based layout.

- **Dashboard** — stats overview, recent entries, feed list with unread counts
- **Feeds** — manage subscriptions, add/refresh/delete
- **Entries** — browse with filters, pagination, read/unread state
- **Reader** — distraction-free article view with short link sharing
- **Links** — short link management with click analytics
- **Import/Export** — OPML file upload and download

---

## API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/stats` | Global statistics |
| GET | `/api/feeds` | All feeds with unread counts |
| GET | `/api/entries` | Paginated entries with filters |
| GET | `/s/{code}` | Redirect short link |

---

## Features

- **RSS + Atom** support via feedparser
- **Auto-discovery** of feed URLs from site HTML
- **Short links** — 6-char codes, click tracking, analytics
- **OPML import/export** — migrate from any reader
- **Full-text search** across all entries
- **Read state** — mark read/unread, per-feed or bulk
- **Rich CLI** — warm amber tables, progress spinners
- **FastAPI web app** — responsive, clean, fast
- **SQLite** — zero-config, portable database

---

## Python API

```python
from content_curator import Database, FeedParser, FeedAggregator, URLShortener

db = Database()
parser = FeedParser()
aggregator = FeedAggregator(db, parser)

# Add and refresh feeds
aggregator.add_feed("https://hnrss.org/frontpage")
aggregator.refresh_all()

# Read entries
for entry in aggregator.get_unread_entries():
    print(f"{entry['title']} — {entry['feed_title']}")

# Short links
shortener = URLShortener()
url = shortener.generate_short_url("https://example.com/long-article")
```

---

## Project Structure

```
content-curator/
├── src/content_curator/
│   ├── database.py      # SQLite schema + CRUD (feeds, entries, links, categories)
│   ├── feed_parser.py   # RSS/Atom parsing + OPML + feed discovery
│   ├── shortener.py     # Short link generation + click tracking
│   ├── aggregator.py    # Feed management + refresh + search
│   ├── app.py           # FastAPI web application
│   └── cli.py           # Rich CLI (12 commands)
├── templates/           # Jinja2 HTML templates (warm newspaper theme)
├── static/              # CSS styles
├── tests/               # 40 tests
└── pyproject.toml
```

---

## Dependencies

| Package | Purpose |
|---|---|
| `fastapi` | Web framework |
| `uvicorn` | ASGI server |
| `feedparser` | RSS/Atom parsing |
| `rich` | Terminal UI |
| `jinja2` | HTML templates |
| `httpx` | HTTP client |

---

## License

MIT

---

<p align="center">
  <sub>built by <a href="https://github.com/kirangterangaa-cloud">kirangterangaa-cloud</a> · curate your feeds, own your reading</sub>
</p>
