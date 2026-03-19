"""
map_animator.py  –  Smooth animated map zoom using geopandas + FFmpeg.

Strategy:
  1. Render 3-4 geopandas frames at decreasing geographic extents
     (world-region → sub-region → country → city)
  2. Each frame has the target country highlighted in red
  3. Convert each frame to a short video clip with a subtle Ken Burns zoom
  4. Crossfade between clips (xfade=zoomin, 1.5s) for smooth transitions

No OpenStreetMap tile downloads → no network patching, always consistent.
"""

import asyncio
import hashlib
import json
import logging
import shutil
from pathlib import Path

log = logging.getLogger("MapAnimator")

OUTPUT_DIR = Path("output")
ASSETS_DIR = Path("/root/news_agent/assets")
ASSETS_DIR.mkdir(parents=True, exist_ok=True)

WORLD_GEOJSON = "https://raw.githubusercontent.com/datasets/geo-countries/master/data/countries.geojson"
WORLD_CACHE   = ASSETS_DIR / "world_countries.geojson"

FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_REG  = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"

COUNTRY_CODES = {
    "afghanistan":"af","albania":"al","algeria":"dz","angola":"ao","argentina":"ar",
    "armenia":"am","australia":"au","austria":"at","azerbaijan":"az","bahrain":"bh",
    "bangladesh":"bd","belarus":"by","belgium":"be","bolivia":"bo","brazil":"br",
    "cambodia":"kh","cameroon":"cm","canada":"ca","chile":"cl","china":"cn",
    "colombia":"co","croatia":"hr","cuba":"cu","cyprus":"cy","czech republic":"cz",
    "denmark":"dk","egypt":"eg","ethiopia":"et","finland":"fi","france":"fr",
    "georgia":"ge","germany":"de","ghana":"gh","greece":"gr","haiti":"ht",
    "hungary":"hu","india":"in","indonesia":"id","iran":"ir","iraq":"iq",
    "ireland":"ie","israel":"il","italy":"it","japan":"jp","jordan":"jo",
    "kazakhstan":"kz","kenya":"ke","kuwait":"kw","latvia":"lv","lebanon":"lb",
    "libya":"ly","lithuania":"lt","malaysia":"my","mali":"ml","mexico":"mx",
    "moldova":"md","mongolia":"mn","morocco":"ma","myanmar":"mm","nepal":"np",
    "netherlands":"nl","nigeria":"ng","north korea":"kp","norway":"no","oman":"om",
    "pakistan":"pk","palestine":"ps","gaza":"ps","gaza strip":"ps","west bank":"ps",
    "panama":"pa","peru":"pe","philippines":"ph","poland":"pl","portugal":"pt",
    "qatar":"qa","romania":"ro","russia":"ru","rwanda":"rw","saudi arabia":"sa",
    "senegal":"sn","serbia":"rs","somalia":"so","south africa":"za",
    "south korea":"kr","south sudan":"ss","spain":"es","sri lanka":"lk",
    "sudan":"sd","sweden":"se","switzerland":"ch","syria":"sy","taiwan":"tw",
    "tajikistan":"tj","tanzania":"tz","thailand":"th","tunisia":"tn","turkey":"tr",
    "ukraine":"ua","united arab emirates":"ae","uae":"ae",
    "united kingdom":"gb","uk":"gb","united states":"us","usa":"us",
    "venezuela":"ve","vietnam":"vn","yemen":"ye","zambia":"zm","zimbabwe":"zw",
}


def _ensure_world_data():
    """Download world GeoJSON once and cache."""
    if WORLD_CACHE.exists():
        return str(WORLD_CACHE)
    import requests
    log.info("Downloading world GeoJSON (one-time)...")
    r = requests.get(WORLD_GEOJSON, timeout=30)
    r.raise_for_status()
    WORLD_CACHE.write_bytes(r.content)
    log.info(f"World data saved: {WORLD_CACHE}")
    return str(WORLD_CACHE)


def _get_flag_img(country: str, width: int = 180):
    import requests, io
    from PIL import Image
    code = COUNTRY_CODES.get(country.lower().strip())
    if not code:
        return None
    try:
        r = requests.get(f"https://flagcdn.com/160x120/{code}.png", timeout=8)
        r.raise_for_status()
        flag = Image.open(io.BytesIO(r.content)).convert("RGBA")
        ratio = width / flag.width
        flag  = flag.resize((width, int(flag.height * ratio)), Image.LANCZOS)
        border = 5
        canvas = Image.new("RGBA", (flag.width + border*2, flag.height + border*2), (255,255,255,255))
        canvas.paste(flag, (border, border), flag)
        return canvas
    except Exception as e:
        log.warning(f"Flag failed ({country}): {e}")
        return None


def _render_geo_frame(lon: float, lat: float,
                      lon_range: float, lat_range: float,
                      country_name: str, sublabel: str,
                      out_path: Path) -> Path | None:
    """
    Render a geopandas world map frame showing the geographic window
    [lon±lon_range/2, lat±lat_range/2] with the target country highlighted.
    Output: 1080×1920 PNG.
    """
    if out_path.exists():
        return out_path

    try:
        import geopandas as gpd
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import FancyArrowPatch
        from PIL import Image, ImageDraw, ImageFont

        world_path = _ensure_world_data()
        world = gpd.read_file(world_path)

        # Clamp extents to valid geographic range
        lon_min = max(-180, lon - lon_range / 2)
        lon_max = min( 180, lon + lon_range / 2)
        lat_min = max( -90, lat - lat_range / 2)
        lat_max = min(  90, lat + lat_range / 2)

        # Figure at 1080×1920 (100 dpi)
        fig, ax = plt.subplots(figsize=(10.80, 19.20), dpi=100)
        fig.patch.set_facecolor("#0d1b2a")
        ax.set_facecolor("#0d2137")

        # All countries — subtle dark teal
        world.plot(ax=ax,
                   color="#1e3d59",
                   edgecolor="#3a6186",
                   linewidth=0.6,
                   zorder=1)

        # Highlighted country — vivid red
        name_col = "ADMIN" if "ADMIN" in world.columns else world.columns[0]
        mask = world[name_col].str.lower().str.strip() == country_name.lower().strip()
        if not mask.any():
            # fuzzy: contains
            mask = world[name_col].str.lower().str.contains(
                country_name.lower().split()[0], na=False)
        if mask.any():
            world[mask].plot(ax=ax,
                             color="#e63946",
                             edgecolor="#ff8899",
                             linewidth=1.2,
                             zorder=2)

        # Location pin: outer glow + white dot + red core
        for size, color, alpha in [(80, "#ff0000", 0.15),
                                   (40, "#ff3333", 0.30),
                                   (18, "#ffffff", 1.00),
                                   (10, "#ff0000", 1.00)]:
            ax.scatter([lon], [lat], s=size, c=color, alpha=alpha,
                       zorder=5, linewidths=0)

        ax.set_xlim(lon_min, lon_max)
        ax.set_ylim(lat_min, lat_max)
        ax.set_axis_off()
        plt.subplots_adjust(left=0, right=1, top=1, bottom=0)

        fig.savefig(str(out_path), dpi=100, facecolor="#0d1b2a",
                    bbox_inches=None, pad_inches=0)
        plt.close(fig)

        # ── PIL overlay: labels + flag ─────────────────────────────────────────
        img = Image.open(str(out_path)).convert("RGBA")
        W, H = img.size

        # Gradient overlay (bottom 30% only)
        from PIL import ImageDraw, ImageFont
        grad = Image.new("RGBA", (W, H), (0,0,0,0))
        d = ImageDraw.Draw(grad)
        grad_start = int(H * 0.70)
        for y in range(grad_start, H):
            a = int(180 * (y - grad_start) / (H - grad_start))
            d.line([(0,y),(W,y)], fill=(0,0,0,a))
        img = Image.alpha_composite(img, grad)

        draw = ImageDraw.Draw(img)
        try:
            f_sub  = ImageFont.truetype(FONT_REG,  32)
            f_main = ImageFont.truetype(FONT_BOLD, 54)
        except Exception:
            f_sub = f_main = ImageFont.load_default()

        # Sublabel (e.g. "REGIONAL FOCUS") — top-left
        draw.text((42, 72), sublabel, fill=(0,0,0,180), font=f_sub)
        draw.text((40, 70), sublabel, fill=(200,200,80,230), font=f_sub)

        # Country name — bottom-left
        cname = country_name.upper()
        draw.text((42, H-102), cname, fill=(0,0,0,210), font=f_main)
        draw.text((40, H-104), cname, fill=(255,255,255,245), font=f_main)

        # Flag — bottom-right
        flag = _get_flag_img(country_name, width=160)
        if flag:
            x = W - flag.width - 28
            y = H - flag.height - 28
            img.paste(flag, (x, y), flag)

        img.convert("RGB").save(str(out_path))
        return out_path

    except Exception as e:
        log.error(f"Geo frame render failed: {e}")
        return None


async def _frame_to_clip(img_path: Path, duration: float, out_path: Path) -> Path | None:
    """Convert PNG frame to video clip with a very subtle forward zoom."""
    if out_path.exists():
        return out_path
    N         = max(1, int(duration * 25))
    zoom_step = 0.06 / N   # zoom from 1.0 → 1.06 (very subtle)
    vf = (
        f"scale=1296:2304:force_original_aspect_ratio=increase,"
        f"crop=1296:2304,"
        f"zoompan=z='min(zoom+{zoom_step:.8f},1.06)':d={N}:"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)',"
        f"scale=1080:1920,setsar=1,fps=25"
    )
    cmd = [
        "ffmpeg", "-y", "-loop", "1", "-i", str(img_path),
        "-vf", vf, "-t", str(duration),
        "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
        str(out_path),
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    if proc.returncode != 0:
        log.warning(f"frame_to_clip failed: {err.decode()[-200:]}")
        return None
    return out_path


async def _smooth_concat(clips: list, out_path: Path) -> Path:
    """Crossfade-concat clips using xfade=zoomin (1.5s transition)."""
    if len(clips) == 1:
        shutil.copy(str(clips[0]), str(out_path))
        return out_path

    fade = 1.2  # seconds — long crossfade = smooth

    # Get durations via ffprobe
    durations = []
    for cp in clips:
        proc = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(cp),
            stdout=asyncio.subprocess.PIPE)
        out, _ = await proc.communicate()
        durations.append(float(json.loads(out)["format"]["duration"]))

    inputs = []
    for cp in clips:
        inputs += ["-i", str(cp)]

    n      = len(clips)
    parts  = []
    prev   = "[0:v]"
    offset = 0.0
    for i in range(1, n):
        offset  += durations[i-1] - fade
        out_lbl  = f"[v{i}]" if i < n-1 else "[vout]"
        # zoomin transition = second clip zooms in over first
        parts.append(
            f"{prev}[{i}:v]xfade=transition=zoomin:"
            f"duration={fade}:offset={offset:.3f}{out_lbl}"
        )
        prev = f"[v{i}]"

    cmd = (["ffmpeg", "-y"] + inputs +
           ["-filter_complex", ";".join(parts),
            "-map", "[vout]",
            "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
            str(out_path)])
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    if proc.returncode != 0:
        log.warning(f"xfade failed: {err.decode()[-200:]} — falling back to direct concat")
        lst = out_path.parent / f"fb_{out_path.stem}.txt"
        with open(lst, "w") as f:
            for cp in clips:
                f.write(f"file '{Path(cp).resolve()}'\n")
        cmd2 = ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
                "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p", str(out_path)]
        proc2 = await asyncio.create_subprocess_exec(
            *cmd2, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        await proc2.communicate()
    return out_path


async def create_zoom_clip(country: str, city: str | None,
                           total_duration: float, out_path: Path) -> Path | None:
    """
    Generate world→country→city animated map clip.
    Returns MP4 path or None on failure.
    """
    if out_path.exists():
        return out_path

    key     = hashlib.md5(f"{country}{city}{total_duration:.1f}v3".encode()).hexdigest()[:10]
    tmp_dir = out_path.parent / f"maptmp_{key}"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    loop = asyncio.get_running_loop()

    try:
        from geopy.geocoders import Nominatim
        geo = Nominatim(user_agent="news_agent_map_v3", timeout=12)

        country_loc = await loop.run_in_executor(None, lambda: geo.geocode(country))
        if not country_loc:
            log.warning(f"Cannot geocode: {country!r}")
            return None
        clon, clat = country_loc.longitude, country_loc.latitude

        city_loc = None
        if city:
            city_loc = await loop.run_in_executor(
                None, lambda: geo.geocode(f"{city}, {country}"))

        # ── Zoom levels (lon_range, lat_range in degrees) ──────────────────────
        # lat_range = lon_range * (16/9) to maintain 9:16 portrait proportions
        frames = [
            (140, 249, "GLOBAL VIEW"),    # wide regional / world context
            (50,   89, "REGIONAL FOCUS"), # sub-continent
            (12,   21, "COUNTRY FOCUS"),  # country level
        ]
        if city_loc:
            frames.append((3, 5, "CITY FOCUS"))

        frame_dur = total_duration / len(frames)

        # Render frames (sync, in executor)
        render_tasks = []
        for i, (lon_r, lat_r, sublabel) in enumerate(frames):
            lon  = city_loc.longitude if (i == len(frames)-1 and city_loc) else clon
            lat  = city_loc.latitude  if (i == len(frames)-1 and city_loc) else clat
            fp   = tmp_dir / f"frame_{i:02d}.png"
            render_tasks.append(
                loop.run_in_executor(
                    None, _render_geo_frame,
                    lon, lat, lon_r, lat_r, country, sublabel, fp
                )
            )

        frame_paths = await asyncio.gather(*render_tasks)

        # Convert frames to video clips
        clip_tasks = []
        for i, fp in enumerate(frame_paths):
            if fp is None:
                continue
            cp = tmp_dir / f"clip_{i:02d}.mp4"
            clip_tasks.append(_frame_to_clip(fp, frame_dur, cp))

        clip_paths = [c for c in await asyncio.gather(*clip_tasks) if c]

        if not clip_paths:
            return None

        return await _smooth_concat(clip_paths, out_path)

    except Exception as e:
        log.error(f"create_zoom_clip failed: {e}")
        return None
