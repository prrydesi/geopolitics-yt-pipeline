"""
Geopolitics channel – fetches RSS from BBC, Reuters, CNN, Al Jazeera, RT, AP, France24.
Returns normalised story dicts: title, url, summary, source, published_ts.
"""

import re
import time
from email.utils import parsedate_to_datetime
from datetime import timezone

import feedparser

FEEDS = {
    "BBC World":   "http://feeds.bbci.co.uk/news/world/rss.xml",
    "Reuters":     "https://feeds.reuters.com/reuters/worldNews",
    "CNN World":   "http://rss.cnn.com/rss/edition_world.rss",
    "Al Jazeera":  "https://www.aljazeera.com/xml/rss/all.xml",
    "RT":          "https://www.rt.com/rss/news/",
    "AP News":     "https://rsshub.app/apnews/topics/world-news",
    "France 24":   "https://www.france24.com/en/rss",
    "FirstPost":   "https://www.firstpost.com/rss/world.xml",
}

# Source → domain for og:image fetching
SOURCE_DOMAINS = {
    "BBC World":  "bbc.com",
    "Reuters":    "reuters.com",
    "CNN World":  "cnn.com",
    "Al Jazeera": "aljazeera.com",
    "RT":         "rt.com",
    "AP News":    "apnews.com",
    "France 24":  "france24.com",
    "FirstPost":  "firstpost.com",
}


def _to_ts(entry) -> int:
    if hasattr(entry, "published_parsed") and entry.published_parsed:
        return int(time.mktime(entry.published_parsed))
    if hasattr(entry, "published") and entry.published:
        try:
            dt = parsedate_to_datetime(entry.published)
            return int(dt.astimezone(timezone.utc).timestamp())
        except Exception:
            pass
    return int(time.time())


def _clean(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text or "").strip()


def fetch(max_per_feed: int = 5) -> list:
    """
    Fetch stories from all geopolitics RSS feeds.
    Returns list of dicts: title, url, summary, source, published_ts.
    """
    stories = []
    for source, url in FEEDS.items():
        try:
            feed = feedparser.parse(url)
            for entry in feed.entries[:max_per_feed]:
                summary = _clean(
                    entry.get("summary")
                    or entry.get("description")
                    or entry.get("title", "")
                )
                title = _clean(entry.get("title", ""))
                link  = entry.get("link", "")
                if not title or not link:
                    continue
                stories.append({
                    "title":        title,
                    "url":          link,
                    "summary":      summary[:600],
                    "source":       source,
                    "published_ts": _to_ts(entry),
                })
        except Exception as exc:
            print(f"[geopolitics] feed error ({source}): {exc}")

    stories.sort(key=lambda s: s["published_ts"], reverse=True)
    return stories


if __name__ == "__main__":
    import json
    for s in fetch(max_per_feed=2):
        print(json.dumps(s, indent=2))
