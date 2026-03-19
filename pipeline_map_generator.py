"""
map_generator.py  –  Generates a location-aware map PNG using OpenStreetMap tiles.
Uses geopy (Nominatim) for geocoding and staticmap for rendering.
Overlays the country flag (via flagcdn.com) in the bottom-right corner.
"""

import io
import logging
import hashlib
import requests
from pathlib import Path
from PIL import Image

log = logging.getLogger("MapGenerator")

CACHE_DIR = Path("/root/news_agent/output/geopolitics/maps")
CACHE_DIR.mkdir(parents=True, exist_ok=True)

ZOOM_COUNTRY = 5
ZOOM_CITY    = 9

# ISO-3166 alpha-2 codes for common geopolitics locations
COUNTRY_CODES = {
    "afghanistan": "af", "albania": "al", "algeria": "dz", "angola": "ao",
    "argentina": "ar", "armenia": "am", "australia": "au", "austria": "at",
    "azerbaijan": "az", "bahrain": "bh", "bangladesh": "bd", "belarus": "by",
    "belgium": "be", "bolivia": "bo", "bosnia": "ba", "brazil": "br",
    "bulgaria": "bg", "cambodia": "kh", "cameroon": "cm", "canada": "ca",
    "chile": "cl", "china": "cn", "colombia": "co", "congo": "cg",
    "croatia": "hr", "cuba": "cu", "cyprus": "cy", "czech republic": "cz",
    "denmark": "dk", "egypt": "eg", "ethiopia": "et", "finland": "fi",
    "france": "fr", "georgia": "ge", "germany": "de", "ghana": "gh",
    "greece": "gr", "guatemala": "gt", "haiti": "ht", "honduras": "hn",
    "hungary": "hu", "india": "in", "indonesia": "id", "iran": "ir",
    "iraq": "iq", "ireland": "ie", "israel": "il", "italy": "it",
    "japan": "jp", "jordan": "jo", "kazakhstan": "kz", "kenya": "ke",
    "kuwait": "kw", "kyrgyzstan": "kg", "laos": "la", "latvia": "lv",
    "lebanon": "lb", "libya": "ly", "lithuania": "lt", "malaysia": "my",
    "mali": "ml", "mexico": "mx", "moldova": "md", "mongolia": "mn",
    "morocco": "ma", "mozambique": "mz", "myanmar": "mm", "nepal": "np",
    "netherlands": "nl", "new zealand": "nz", "nicaragua": "ni",
    "nigeria": "ng", "north korea": "kp", "norway": "no", "oman": "om",
    "pakistan": "pk", "palestine": "ps", "panama": "pa", "paraguay": "py",
    "peru": "pe", "philippines": "ph", "poland": "pl", "portugal": "pt",
    "qatar": "qa", "romania": "ro", "russia": "ru", "rwanda": "rw",
    "saudi arabia": "sa", "senegal": "sn", "serbia": "rs", "somalia": "so",
    "south africa": "za", "south korea": "kr", "south sudan": "ss",
    "spain": "es", "sri lanka": "lk", "sudan": "sd", "sweden": "se",
    "switzerland": "ch", "syria": "sy", "taiwan": "tw", "tajikistan": "tj",
    "tanzania": "tz", "thailand": "th", "tunisia": "tn", "turkey": "tr",
    "turkmenistan": "tm", "uganda": "ug", "ukraine": "ua",
    "united arab emirates": "ae", "uae": "ae",
    "united kingdom": "gb", "uk": "gb",
    "united states": "us", "usa": "us", "us": "us",
    "uruguay": "uy", "uzbekistan": "uz", "venezuela": "ve", "vietnam": "vn",
    "yemen": "ye", "zambia": "zm", "zimbabwe": "zw",
    "gaza": "ps", "west bank": "ps", "gaza strip": "ps",
    "nato": None, "un": None, "eu": None,
}


def _get_flag(location_name: str, size: int = 120) -> Image.Image | None:
    """Download flag PNG from flagcdn.com for the given location."""
    code = COUNTRY_CODES.get(location_name.lower().strip())
    if not code:
        return None
    try:
        url  = f"https://flagcdn.com/160x120/{code}.png"
        resp = requests.get(url, timeout=8)
        resp.raise_for_status()
        flag = Image.open(io.BytesIO(resp.content)).convert("RGBA")
        # Add a thin white border around the flag
        border = 4
        bordered = Image.new("RGBA",
                             (flag.width + border*2, flag.height + border*2),
                             (255, 255, 255, 255))
        bordered.paste(flag, (border, border), flag)
        return bordered
    except Exception as e:
        log.warning(f"Flag fetch failed for '{location_name}': {e}")
        return None


def _guess_zoom(location_name: str) -> int:
    words = location_name.strip().split()
    return ZOOM_CITY if len(words) >= 2 else ZOOM_COUNTRY


def generate(location_name: str, width: int = 1080, height: int = 720) -> Path | None:
    """
    Geocode location_name, render an OSM map PNG centred on it,
    and overlay the country flag in the bottom-right corner.

    Returns path to saved PNG, or None if geocoding fails.
    """
    cache_key  = hashlib.md5(f"{location_name}{width}x{height}v2".encode()).hexdigest()[:12]
    cache_path = CACHE_DIR / f"map_{cache_key}.png"

    if cache_path.exists():
        log.info(f"Map cache hit: {location_name}")
        return cache_path

    try:
        from geopy.geocoders import Nominatim
        from staticmap import StaticMap, CircleMarker

        geocoder = Nominatim(user_agent="news_agent_geo_v2", timeout=10)
        loc      = geocoder.geocode(location_name)

        if loc is None:
            log.warning(f"Could not geocode: '{location_name}'")
            return None

        zoom = _guess_zoom(location_name)
        m    = StaticMap(width, height,
                         url_template="https://tile.openstreetmap.org/{z}/{x}/{y}.png")

        # Outer red ring + white inner dot
        m.add_marker(CircleMarker((loc.longitude, loc.latitude), "#cc0000", 22))
        m.add_marker(CircleMarker((loc.longitude, loc.latitude), "white", 10))

        map_img = m.render(zoom=zoom, center=[loc.longitude, loc.latitude])
        map_img = map_img.convert("RGBA")

        # ── Overlay flag bottom-right ─────────────────────────────────────────
        flag = _get_flag(location_name)
        if flag:
            # Scale flag to ~18% of map width
            flag_w  = int(width * 0.18)
            ratio   = flag_w / flag.width
            flag_h  = int(flag.height * ratio)
            flag    = flag.resize((flag_w, flag_h), Image.LANCZOS)

            margin  = 20
            x = width  - flag_w - margin
            y = height - flag_h - margin
            map_img.paste(flag, (x, y), flag)
            log.info(f"Flag overlaid for: {location_name}")

        # Add location name label at bottom-left
        from PIL import ImageDraw, ImageFont
        draw = ImageDraw.Draw(map_img)
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 28)
        except Exception:
            font = ImageFont.load_default()

        label = location_name.upper()
        # Shadow
        draw.text((22, height - 42), label, fill=(0, 0, 0, 180), font=font)
        # White text
        draw.text((20, height - 44), label, fill=(255, 255, 255, 240), font=font)

        map_img.save(str(cache_path))
        log.info(f"Map generated: {location_name} → {cache_path}")
        return cache_path

    except Exception as exc:
        log.warning(f"Map generation failed for '{location_name}': {exc}")
        return None
