"""
pipeline/pexels.py — Pexels video clip fetcher.

Searches Pexels for a short video clip matching a query,
downloads it, and returns a local Path.
Clips are cached by query hash so re-runs are instant.
"""

import hashlib
import logging
import os
from pathlib import Path

import requests

log = logging.getLogger("Pexels")

CACHE_DIR = Path("/root/news_agent/output/geopolitics/pexels_cache")
CACHE_DIR.mkdir(parents=True, exist_ok=True)

_API_KEY = ""   # loaded lazily from env


def _key() -> str:
    global _API_KEY
    if not _API_KEY:
        _API_KEY = os.environ.get("PEXELS_API_KEY", "")
    return _API_KEY


def search_video_url(query: str) -> str | None:
    """Return the URL of a suitable Pexels video clip, or None."""
    try:
        r = requests.get(
            "https://api.pexels.com/videos/search",
            headers={"Authorization": _key()},
            params={"query": query, "per_page": 8, "size": "medium"},
            timeout=12,
        )
        r.raise_for_status()
        videos = r.json().get("videos", [])
        if not videos:
            log.debug(f"No Pexels results for: {query}")
            return None

        # Prefer clips 5–45s long; take first viable one
        for v in videos:
            dur = v.get("duration", 0)
            if not (5 <= dur <= 45):
                continue
            files = sorted(
                [f for f in v.get("video_files", [])
                 if f.get("file_type") == "video/mp4"],
                key=lambda f: f.get("width", 0),
            )
            # Pick highest-res file ≤ 1920px wide
            for f in reversed(files):
                if f.get("width", 9999) <= 1920:
                    return f["link"]

        # Fallback: first video, any file
        v = videos[0]
        files = [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4"]
        if files:
            return files[0]["link"]
        return None

    except Exception as e:
        log.warning(f"Pexels search error ({query}): {e}")
        return None


def download_clip(query: str) -> Path | None:
    """
    Download a Pexels clip for *query*.
    Returns local Path on success, None on failure.
    Uses a disk cache keyed by query hash.
    """
    if not _key():
        log.warning("PEXELS_API_KEY not set — skipping")
        return None

    key = hashlib.md5(query.lower().strip().encode()).hexdigest()[:12]

    # Return cached file if it exists and is non-empty
    cached = list(CACHE_DIR.glob(f"{key}*.mp4"))
    if cached and cached[0].stat().st_size > 10_000:
        log.info(f"Pexels cache hit: {query}")
        return cached[0]

    url = search_video_url(query)
    if not url:
        return None

    try:
        r = requests.get(url, timeout=60, stream=True)
        r.raise_for_status()
        out = CACHE_DIR / f"{key}.mp4"
        out.write_bytes(r.content)
        log.info(f"Pexels downloaded: '{query}' -> {out.name} ({out.stat().st_size//1024}KB)")
        return out
    except Exception as e:
        log.warning(f"Pexels download failed ({query}): {e}")
        return None
