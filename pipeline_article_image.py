"""
article_image.py  –  Fetches news imagery from article URLs.
Returns og:image (primary) + up to 3 embedded article images.
These are the actual news outlet photos: satellite imagery, press photos, etc.
"""

import hashlib
import logging
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

log = logging.getLogger("ArticleImage")

CACHE_DIR = Path("/root/news_agent/output/geopolitics/article_images")
CACHE_DIR.mkdir(parents=True, exist_ok=True)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}

MIN_IMG_SIZE = 30_000   # bytes — skip tiny icons/logos
MIN_DIMENSION = 400     # pixels — skip small images


def _ext_from_url(url: str, content_type: str = "") -> str:
    for ct, ext in [("png","png"),("webp","webp"),("jpeg","jpg"),("jpg","jpg")]:
        if ct in content_type or url.lower().endswith(ct):
            return ext
    return "jpg"


def _download_image(url: str, out_path: Path) -> Path | None:
    """Download a single image URL. Returns path or None if too small/fails."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=12, stream=True)
        r.raise_for_status()

        content_type = r.headers.get("content-type", "")
        if "image" not in content_type and not any(
            url.lower().endswith(e) for e in (".jpg",".jpeg",".png",".webp")):
            return None

        data = r.content
        if len(data) < MIN_IMG_SIZE:
            return None

        # Quick dimension check via PIL
        try:
            from PIL import Image
            import io
            img = Image.open(io.BytesIO(data))
            w, h = img.size
            if w < MIN_DIMENSION or h < MIN_DIMENSION:
                return None
        except Exception:
            pass

        out_path.write_bytes(data)
        log.info(f"Downloaded: {out_path.name} ({len(data)//1024}KB)")
        return out_path

    except Exception as e:
        log.debug(f"Image download failed ({url[:60]}): {e}")
        return None


def fetch(article_url: str, max_images: int = 4) -> list:
    """
    Fetch news images from article_url.
    Returns list of local Paths (primary og:image first, then embedded images).
    Returns empty list on failure.
    """
    url_hash = hashlib.md5(article_url.encode()).hexdigest()[:12]
    results  = []

    try:
        r = requests.get(article_url, headers=HEADERS, timeout=12)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        base = f"{urlparse(article_url).scheme}://{urlparse(article_url).netloc}"

        collected_urls = []

        # 1. og:image / twitter:image (always first)
        for attr in ("og:image", "og:image:secure_url", "twitter:image"):
            tag = (soup.find("meta", property=attr) or
                   soup.find("meta", attrs={"name": attr}))
            if tag and tag.get("content"):
                collected_urls.append(tag["content"].strip())
                break

        # 2. Scrape embedded <img> tags — large images from the article body
        article_tags = (
            soup.find("article") or
            soup.find(class_=lambda c: c and any(
                x in c for x in ("article","content","story","body","post")))
            or soup
        )
        for img in article_tags.find_all("img"):
            src = (img.get("data-src") or img.get("data-lazy-src") or
                   img.get("data-original") or img.get("src") or "")
            if not src or src.startswith("data:"):
                continue
            src = src if src.startswith("http") else urljoin(base, src)
            # Skip tracking pixels and icons
            if any(x in src for x in ("pixel","icon","logo","avatar","thumb",
                                       "1x1","spacer","ad","banner")):
                continue
            if src not in collected_urls:
                collected_urls.append(src)
            if len(collected_urls) >= max_images + 2:
                break

        # Download each, keep up to max_images
        for i, img_url in enumerate(collected_urls[:max_images + 2]):
            ext      = _ext_from_url(img_url)
            out_path = CACHE_DIR / f"art_{url_hash}_{i}.{ext}"
            if out_path.exists():
                results.append(out_path)
                continue
            p = _download_image(img_url, out_path)
            if p:
                results.append(p)
            if len(results) >= max_images:
                break

    except Exception as e:
        log.warning(f"Article fetch failed ({article_url[:60]}): {e}")

    return results
