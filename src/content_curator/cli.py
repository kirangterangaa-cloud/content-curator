"""Rich CLI for Content Curator — *curate* command group."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table
from rich.text import Text
from rich import box

# ── Colour constants ──────────────────────────────────────────────────
AMBER = "#d4a574"
AMBER_DIM = "#a07850"
AMBER_LIGHT = "#e8c89e"
HEADER_STYLE = f"bold {AMBER}"
ROW_STYLE = ""

console = Console()

# ── Lazy imports for heavy deps (FastAPI, uvicorn, DB, aggregator) ────

_db = None
_parser = None
_aggregator = None


def _get_aggregator():
    """Return (and cache) a fully-wired FeedAggregator."""
    global _db, _parser, _aggregator
    if _aggregator is None:
        from .database import ContentDatabase
        from . import feed_parser as fp
        from .aggregator import FeedAggregator

        _db = ContentDatabase()
        _parser = fp
        _aggregator = FeedAggregator(_db, _parser)
    return _aggregator


# ═══════════════════════════════════════════════════════════════════════
# Sub-commands
# ═══════════════════════════════════════════════════════════════════════


def cmd_serve(args: argparse.Namespace) -> None:
    """Start the FastAPI dev server."""
    import uvicorn

    console.print(Panel("Starting Content Curator API …", style=HEADER_STYLE, box=box.ROUNDED))
    uvicorn.run(
        "content_curator.api:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
    )


def cmd_feeds(_args: argparse.Namespace) -> None:
    """List all feeds with unread count."""
    agg = _get_aggregator()
    stats = agg.get_feed_stats()

    table = Table(
        title="📡  Feeds",
        title_style=HEADER_STYLE,
        box=box.SIMPLE_HEAVY,
        header_style=HEADER_STYLE,
        border_style=AMBER_DIM,
    )
    table.add_column("ID", justify="right", style="dim")
    table.add_column("Title", style="bold")
    table.add_column("Total", justify="right")
    table.add_column("Unread", justify="right", style=f"bold {AMBER}")
    table.add_column("Last Fetched", style="dim")

    for fid, s in stats.items():
        table.add_row(
            str(fid),
            s["title"],
            str(s["total"]),
            str(s["unread"]),
            _fmt_dt(s["last_fetched"]),
        )
    console.print(table)


def cmd_add(args: argparse.Namespace) -> None:
    """Add a feed by URL."""
    agg = _get_aggregator()
    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), console=console) as prog:
        prog.add_task("Discovering and parsing feed …", total=None)
        info = agg.add_feed(args.url)

    action = "already exists" if info.get("already_exists") else "added"
    console.print(
        Panel(
            f"[bold]{info.get('title', '')}[/bold]\n"
            f"URL: {info.get('url', '')}\n"
            f"Site: {info.get('site_url', '')}\n"
            f"Description: {info.get('description', '')[:200]}",
            title=f"✅ Feed {action}",
            title_style=HEADER_STYLE,
            border_style=AMBER,
            box=box.ROUNDED,
        )
    )


def cmd_remove(args: argparse.Namespace) -> None:
    """Remove a feed by ID."""
    agg = _get_aggregator()
    ok = agg.remove_feed(args.feed_id)
    if ok:
        console.print(f"[bold {AMBER}]✔ Feed {args.feed_id} removed.[/]")
    else:
        console.print(f"[red]✘ Feed {args.feed_id} not found.[/red]")


def cmd_refresh(_args: argparse.Namespace) -> None:
    """Refresh all feeds."""
    agg = _get_aggregator()
    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), console=console) as prog:
        prog.add_task("Refreshing all feeds …", total=None)
        result = agg.refresh_all()

    table = Table(
        title="🔄  Refresh Results",
        title_style=HEADER_STYLE,
        box=box.SIMPLE_HEAVY,
        header_style=HEADER_STYLE,
        border_style=AMBER_DIM,
    )
    table.add_column("Feed", style="bold")
    table.add_column("New", justify="right", style=f"bold {AMBER}")
    table.add_column("Errors", style="red")

    for r in result["feed_results"]:
        errs = "; ".join(r.get("errors", [])) or "—"
        table.add_row(r.get("feed_title", ""), str(r["new_entries"]), errs)

    console.print(table)
    console.print(f"\n[bold {AMBER}]Total new entries:[/] {result['total_new']}")


def cmd_entries(args: argparse.Namespace) -> None:
    """List entries, optionally filtered."""
    agg = _get_aggregator()
    if args.unread:
        entries = agg.get_unread_entries(limit=args.limit)
    elif args.feed:
        entries = agg.get_all_entries(limit=args.limit)
        entries = [e for e in entries if e.get("feed_id") == args.feed]
    else:
        entries = agg.get_all_entries(limit=args.limit)

    table = Table(
        title="📰  Entries",
        title_style=HEADER_STYLE,
        box=box.SIMPLE_HEAVY,
        header_style=HEADER_STYLE,
        border_style=AMBER_DIM,
    )
    table.add_column("ID", justify="right", style="dim")
    table.add_column("Feed", style="dim")
    table.add_column("Title", style="bold")
    table.add_column("Read", justify="center")
    table.add_column("Short Link", style=f"dim {AMBER_DIM}")

    for e in entries:
        read_icon = "✔" if e.get("is_read") else f"[{AMBER}]●[/]"
        table.add_row(
            str(e.get("id", "")),
            e.get("feed_title", ""),
            (e.get("title", "")[:80] or "—"),
            read_icon,
            e.get("short_code", ""),
        )
    console.print(table)


def cmd_read(args: argparse.Namespace) -> None:
    """Show full entry content."""
    agg = _get_aggregator()
    entry = agg.get_entry(args.entry_id)
    if not entry:
        console.print(f"[red]Entry {args.entry_id} not found.[/red]")
        return

    agg.mark_entry_read(entry["id"])
    content = entry.get("content", "") or entry.get("title", "No content")
    header = Text()
    header.append(entry.get("title", ""), style=f"bold {AMBER}")
    header.append(f"\n{entry.get('feed_title', '')}", style="dim")
    header.append(f"\n{entry.get('link', '')}", style=f"underline {AMBER_LIGHT}")
    header.append(f"\nShort: {entry.get('short_code', '')}", style="dim")

    console.print(
        Panel(
            content,
            title=header,
            border_style=AMBER,
            box=box.ROUNDED,
            padding=(1, 2),
        )
    )


def cmd_links(_args: argparse.Namespace) -> None:
    """List short links with click stats."""
    agg = _get_aggregator()
    links = agg.get_links()

    table = Table(
        title="🔗  Short Links",
        title_style=HEADER_STYLE,
        box=box.SIMPLE_HEAVY,
        header_style=HEADER_STYLE,
        border_style=AMBER_DIM,
    )
    table.add_column("Code", style=f"bold {AMBER}")
    table.add_column("Target", max_width=60, style="dim")
    table.add_column("Clicks", justify="right")

    for lnk in links:
        table.add_row(lnk.get("code", ""), lnk.get("target_url", ""), str(lnk.get("clicks", 0)))
    console.print(table)


def cmd_import(args: argparse.Namespace) -> None:
    """Import an OPML file."""
    path = Path(args.file)
    if not path.exists():
        console.print(f"[red]File not found: {path}[/red]")
        sys.exit(1)

    text = path.read_text(encoding="utf-8")
    agg = _get_aggregator()
    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), console=console) as prog:
        prog.add_task("Importing OPML …", total=None)
        result = agg.import_opml(text)

    console.print(
        Panel(
            f"[bold]Imported:[/] {result['imported']}\n"
            f"[bold]Skipped:[/] {result['skipped']}\n"
            + (f"[red]Errors:[/]\n" + "\n".join(result["errors"]) if result["errors"] else ""),
            title="📥  OPML Import",
            title_style=HEADER_STYLE,
            border_style=AMBER,
            box=box.ROUNDED,
        )
    )


def cmd_export(_args: argparse.Namespace) -> None:
    """Export OPML to stdout."""
    agg = _get_aggregator()
    xml = agg.export_opml()
    console.print(xml)


def cmd_stats(_args: argparse.Namespace) -> None:
    """Show dashboard stats."""
    agg = _get_aggregator()
    stats = agg.get_feed_stats()

    total_feeds = len(stats)
    total_entries = sum(s["total"] for s in stats.values())
    total_unread = sum(s["unread"] for s in stats.values())
    links = agg.get_links()
    total_clicks = sum(lnk.get("clicks", 0) for lnk in links)

    panel_text = (
        f"[bold {AMBER}]Feeds:[/]       {total_feeds}\n"
        f"[bold {AMBER}]Entries:[/]     {total_entries}\n"
        f"[bold {AMBER}]Unread:[/]      {total_unread}\n"
        f"[bold {AMBER}]Short Links:[/] {len(links)}\n"
        f"[bold {AMBER}]Total Clicks:[/] {total_clicks}"
    )
    console.print(
        Panel(
            panel_text,
            title="📊  Dashboard",
            title_style=HEADER_STYLE,
            border_style=AMBER,
            box=box.DOUBLE,
            padding=(1, 4),
        )
    )


# ═══════════════════════════════════════════════════════════════════════
# Argument parsing
# ═══════════════════════════════════════════════════════════════════════


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="curate",
        description="Content Curator — RSS/Atom feed aggregator with a Rich CLI",
    )
    sub = parser.add_subparsers(dest="command", help="Available commands")

    # serve
    p_serve = sub.add_parser("serve", help="Start the FastAPI server")
    p_serve.add_argument("--host", default="0.0.0.0", help="Bind host")
    p_serve.add_argument("--port", type=int, default=8000, help="Bind port")
    p_serve.add_argument("--reload", action="store_true", help="Auto-reload on changes")
    p_serve.set_defaults(func=cmd_serve)

    # feeds
    p_feeds = sub.add_parser("feeds", help="List all feeds")
    p_feeds.set_defaults(func=cmd_feeds)

    # add
    p_add = sub.add_parser("add", help="Add a feed by URL")
    p_add.add_argument("url", help="Feed or site URL")
    p_add.set_defaults(func=cmd_add)

    # remove
    p_rm = sub.add_parser("remove", help="Remove a feed by ID")
    p_rm.add_argument("feed_id", type=int, help="Feed ID")
    p_rm.set_defaults(func=cmd_remove)

    # refresh
    p_ref = sub.add_parser("refresh", help="Refresh all feeds")
    p_ref.set_defaults(func=cmd_refresh)

    # entries
    p_ent = sub.add_parser("entries", help="List entries")
    p_ent.add_argument("--feed", type=int, default=None, help="Filter by feed ID")
    p_ent.add_argument("--unread", action="store_true", help="Only unread entries")
    p_ent.add_argument("--limit", type=int, default=50, help="Max entries to show")
    p_ent.set_defaults(func=cmd_entries)

    # read
    p_read = sub.add_parser("read", help="Show full entry content")
    p_read.add_argument("entry_id", type=int, help="Entry ID")
    p_read.set_defaults(func=cmd_read)

    # links
    p_links = sub.add_parser("links", help="List short links with click stats")
    p_links.set_defaults(func=cmd_links)

    # import
    p_imp = sub.add_parser("import", help="Import an OPML file")
    p_imp.add_argument("file", help="Path to .opml file")
    p_imp.set_defaults(func=cmd_import)

    # export
    p_exp = sub.add_parser("export", help="Export OPML to stdout")
    p_exp.set_defaults(func=cmd_export)

    # stats
    p_stats = sub.add_parser("stats", help="Show dashboard statistics")
    p_stats.set_defaults(func=cmd_stats)

    return parser


# ═══════════════════════════════════════════════════════════════════════
# Entry point
# ═══════════════════════════════════════════════════════════════════════


def main(argv: Sequence[str] | None = None) -> None:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        sys.exit(0)
    args.func(args)


# ── Helpers ───────────────────────────────────────────────────────────

def _fmt_dt(value) -> str:
    """Pretty-format a datetime string, return '—' for falsy values."""
    if not value:
        return "—"
    try:
        from datetime import datetime
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(value)[:19]
