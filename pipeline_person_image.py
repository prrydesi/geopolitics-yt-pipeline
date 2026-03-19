"""
pipeline/person_image.py — Fetch headshot photos of political figures.

Strategy:
  1. Wikipedia REST summary API (fast, clean thumbnails)
  2. Wikipedia search API (for names that don't have a direct page slug)
Results are cached on disk by name hash.
"""

import hashlib
import logging
from pathlib import Path

import requests

log = logging.getLogger("PersonImage")

CACHE_DIR = Path("/root/news_agent/output/geopolitics/person_images")
CACHE_DIR.mkdir(parents=True, exist_ok=True)

_HEADERS = {"User-Agent": "NewsAgentBot/1.0 (geopolitics-shorts)"}
MIN_SIZE = 20_000   # bytes — skip tiny thumbnails


def fetch(name: str) -> Path | None:
    """Return a local Path to a headshot for *name*, or None."""
    key = hashlib.md5(name.strip().lower().encode()).hexdigest()[:10]

    # Cache hit
    for p in CACHE_DIR.glob(f"{key}.*"):
        if p.stat().st_size > MIN_SIZE:
            log.info(f"Person image cache hit: {name}")
            return p

    img_url = _find_image_url(name)
    if not img_url:
        log.debug(f"No image found for: {name}")
        return None

    return _download(img_url, key, name)


# ── Lookup strategies ──────────────────────────────────────────────────────────

def _find_image_url(name: str) -> str | None:
    # 1. Direct Wikipedia page
    url = _wiki_summary_image(name.replace(" ", "_"))
    if url:
        return url

    # 2. Wikipedia search → first result → image
    try:
        r = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={"action": "query", "list": "search",
                    "srsearch": name, "srlimit": 3, "format": "json"},
            headers=_HEADERS, timeout=8,
        )
        if r.status_code == 200:
            for hit in r.json().get("query", {}).get("search", []):
                url = _wiki_summary_image(hit["title"].replace(" ", "_"))
                if url:
                    return url
    except Exception as e:
        log.debug(f"Wikipedia search failed ({name}): {e}")

    return None


def _wiki_summary_image(slug: str) -> str | None:
    """Return the original/thumbnail image URL from a Wikipedia page summary."""
    try:
        r = requests.get(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}",
            headers=_HEADERS, timeout=8,
        )
        if r.status_code != 200:
            return None
        data = r.json()
        # Prefer original (higher res), fall back to thumbnail
        img = (data.get("originalimage") or data.get("thumbnail") or {})
        url = img.get("source", "")
        if url and any(url.lower().endswith(e) for e in (".jpg", ".jpeg", ".png", ".webp")):
            return url
    except Exception as e:
        log.debug(f"Wiki summary failed ({slug}): {e}")
    return None


# ── Download ───────────────────────────────────────────────────────────────────

def _download(url: str, key: str, name: str) -> Path | None:
    try:
        r = requests.get(url, headers=_HEADERS, timeout=15)
        r.raise_for_status()
        ct = r.headers.get("content-type", "")
        ext = "png" if "png" in ct else "jpg"
        if len(r.content) < MIN_SIZE:
            log.debug(f"Person image too small for {name}")
            return None
        out = CACHE_DIR / f"{key}.{ext}"
        out.write_bytes(r.content)
        log.info(f"Person image saved: {name} ({len(r.content)//1024}KB) -> {out.name}")
        return out
    except Exception as e:
        log.warning(f"Person image download failed ({name}): {e}")
        return None
