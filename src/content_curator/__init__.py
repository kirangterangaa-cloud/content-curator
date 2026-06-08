"""Content Curator — RSS feed aggregator with automatic short-link generation."""

from content_curator.database import Database
from content_curator.feed_parser import FeedParser
from content_curator.shortener import URLShortener
from content_curator.aggregator import FeedAggregator

__version__ = "1.0.0"
__all__ = [
    "Database",
    "FeedParser",
    "URLShortener",
    "FeedAggregator",
]
