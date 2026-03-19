"""
run_geopolitics.py  -  Full 5-stage pipeline for the Geopolitics channel.

Stages
------
1. fetch      - Pull stories via channels/geopolitics.py
2. script     - Generate video script with Gemini 2.0 Flash
3. voiceover  - Google TTS Neural2-D
4. video      - Assemble video with FFmpeg (VideoAssembler)
5. upload     - Publish to YouTube (YouTubeUploader)

Flags
-----
--dry-run    Run stages 1-3 only (no video render, no upload)
--voice-only Alias for --dry-run
"""

import argparse
import asyncio
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
load_dotenv(dotenv_path=Path(__file__).parent / ".env")

from channels.geopolitics import fetch as fetch_stories

SEEN_DIR  = Path("/root/news_agent/data/seen")
SEEN_FILE = SEEN_DIR / "geopolitics_seen.json"
SEEN_DIR.mkdir(parents=True, exist_ok=True)

GEMINI_MODEL = "gemini-2.5-flash"

GEMINI_SYSTEM = (
    "You are a strict factual news script writer for YouTube Shorts.\n\n"
    "RULES (non-negotiable):\n"
    "1. Write ONLY verifiable facts from the provided story.\n"
    "2. Script must be 120-150 words for a 45-60 second voiceover.\n"
    "3. Structure: [Hook] -> [Facts 4-5 sentences] -> [Closing fact]\n"
    "4. No hype words: shocking, devastating, landmark, historic, crucial.\n"
    "5. Only named official sources (UN, IMF, government body).\n"
    "6. No rhetorical questions. No calls to action.\n"
    "7. Numbers must be exact as stated in the source.\n"
    "8. Plain spoken English only.\n\n"
    "For visual_queries: generate 3 highly specific Pexels video search terms that match\n"
    "the EXACT location, people, or event in the story. Use real place names, country names,\n"
    "government buildings, conflict zones, or recognisable landmarks. Do NOT use generic terms\n"
    "like 'news' or 'geopolitics'. Examples: 'Beirut Lebanon city', 'UN General Assembly hall',\n"
    "'refugee camp Middle East', 'NATO headquarters Brussels', 'Gaza aerial view'.\n\n"
    "OUTPUT: valid JSON only, no markdown fences:\n"
    '{"title": "Short factual title under 60 chars", '
    '"text": "Full voiceover script...", '
    '"description": "2-sentence YouTube description with source attribution", '
    '"tags": ["tag1", "tag2", "tag3", "tag4", "tag5"], '
    '"visual_queries": ["specific search term 1", "specific search term 2", "specific search term 3"], '
    '"locations": ["Country or City name 1", "Country or City name 2"], '
    '"map_focus": {"country": "Primary Country Name", "city": "City Name or null"}, '
    '"keywords": ["key stat or phrase 1", "key stat or phrase 2", "key stat or phrase 3"], '
    '"figures": [{"name": "Full Name", "role": "official title", "mention": "early"}]}'
    "\n\n"
    "For keywords: extract 3 key stats, numbers, or short phrases from the script (e.g. '17 killed', '$4.2 billion', 'runway 29'). "
    "These will appear as highlighted pill captions at the bottom of the video. Keep each under 20 chars.\n"
    "For figures: list up to 2 NAMED political figures mentioned in the script (presidents, ministers, generals, etc). "
    "Include their full name exactly as it appears in the story, their official role, and when they are first mentioned: "
    "'early' = first 40% of script, 'mid' = middle 40-70%, 'late' = last 30%. "
    "Leave empty [] if no named individual is mentioned.\n"
    "For map_focus: identify the PRIMARY country and city (if mentioned) in the story for map animation. "
    "Use full English country names (e.g. 'Lebanon' not 'LB'). City should be a real city in that country. "
    "If no specific city is mentioned set city to null. "
    "For locations: list up to 2 specific countries or regions mentioned. "
    "Leave empty [] if no specific location is mentioned."
)


# ── Seen-URL tracking ─────────────────────────────────────────────────────────

def load_seen() -> set:
    if SEEN_FILE.exists():
        return set(json.loads(SEEN_FILE.read_text()))
    return set()


def save_seen(seen: set):
    SEEN_FILE.write_text(json.dumps(list(seen), indent=2))


# Hard blocklist — never show these on a geopolitics channel
_BLOCKLIST = {
    "champions league", "premier league", "la liga", "serie a", "bundesliga",
    "europa league", "fa cup", "world cup final",
    "nba", "nfl", "mlb", "nhl", "cricket", "ipl", "tennis", "wimbledon",
    "formula 1", "f1 grand prix", "golf", "olympics", "paralympics",
    "football match", "soccer", "basketball", "baseball", "rugby",
    "box office", "oscars", "grammy", "emmy", "bafta", "golden globe",
    "celebrity", "hollywood", "bollywood", "pop star", "singer", "album",
    "fashion week", "reality tv", "streaming show", "netflix series",
    "social media", "tiktok", "instagram", "smartphone", "screen time",
    "mental health report", "happiness report", "climate report",
}

# Whitelist — at least one must appear for the story to qualify
_GEO_SIGNALS = {
    "government", "minister", "president", "prime minister", "parliament",
    "military", "troops", "army", "navy", "air force", "missile", "drone",
    "sanction", "treaty", "ceasefire", "invasion", "occupation", "border",
    "war", "conflict", "attack", "strike", "offensive", "withdrawal",
    "diplomat", "diplomatic", "ambassador", "embassy", "summit", "talks",
    "united nations", " un ", "nato", "eu ", "european union", "imf", "world bank",
    "election", "vote", "coup", "protest", "crackdown", "detained", "arrested",
    "refugee", "displaced", "humanitarian",
    "killed", "dead", "wounded", "casualties",
    "foreign minister", "secretary of state", "chancellor", "foreign policy",
}


def _is_geopolitics(story: dict) -> bool:
    """Must NOT hit any blocklist term AND must contain at least one geopolitics signal."""
    text = (story.get("title", "") + " " + story.get("summary", "")).lower()
    if any(kw in text for kw in _BLOCKLIST):
        return False
    return any(sig in text for sig in _GEO_SIGNALS)


def pick_story(stories: list, seen: set):
    for story in stories:
        if story["url"] not in seen and _is_geopolitics(story):
            return story
    return None


# ── Stage 1: Fetch ────────────────────────────────────────────────────────────

def stage_fetch() -> list:
    print("[1/5] Fetching geopolitics stories ...")
    stories = fetch_stories(max_per_feed=10)
    for s in stories:
        if "published" not in s:
            s["published"] = datetime.fromtimestamp(
                s.get("published_ts", time.time()), tz=timezone.utc
            ).strftime("%Y-%m-%d %H:%M UTC")
    print(f"      {len(stories)} stories fetched")
    return stories


# ── Stage 2: Script (Gemini) ──────────────────────────────────────────────────

async def stage_script(story: dict, dry_run: bool) -> dict:
    print(f"[2/5] Generating script for: {story['title'][:80]}")
    if dry_run:
        script = {
            "title":       story["title"][:60],
            "text":        (
                "Welcome to the geopolitics briefing.\n\n"
                + story["title"] + ".\n\n"
                + story["summary"] + "\n\n"
                + "Source: " + story["source"] + ". Stay informed."
            ),
            "description": story["summary"][:200] + "  Source: " + story["source"] + ".",
            "tags":        ["Geopolitics", "WorldNews", "UN", "GlobalAffairs", "Shorts"],
        }
        print("      [dry-run] using placeholder script")
    else:
        import aiohttp
        api_key = os.environ.get("GEMINI_API_KEY", "")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY not set in .env")

        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            + GEMINI_MODEL + ":generateContent?key=" + api_key
        )
        user_prompt = (
            "Geopolitics news channel: Focus on governments/organizations involved, "
            "official actions, when/where it happened, verified outcomes. No speculation.\n\n"
            "Story:\n"
            "SOURCE: " + story["source"] + "\n"
            "TITLE: " + story["title"] + "\n"
            "URL: " + story["url"] + "\n"
            "PUBLISHED: " + story["published"] + "\n"
            "SUMMARY: " + story["summary"]
        )
        payload = {
            "system_instruction": {"parts": [{"text": GEMINI_SYSTEM}]},
            "contents": [{"parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": 0.3,
                "maxOutputTokens": 4096,
                "responseMimeType": "application/json",
            },
        }
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=payload) as resp:
                if resp.status != 200:
                    body = await resp.text()
                    raise RuntimeError(f"Gemini API error {resp.status}: {body[:300]}")
                data = await resp.json()

        if "candidates" not in data:
            raise RuntimeError(f"Unexpected Gemini response: {json.dumps(data)[:300]}")

        raw = data["candidates"][0]["content"]["parts"][0]["text"].strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        script = json.loads(raw.strip())

    script["source"]     = story["source"]
    script["source_url"] = story["url"]
    script["channel"]    = "geopolitics"
    print(f"      script length: {len(script.get('text', ''))} chars")
    return script


# ── Stage 3: Voiceover (Google TTS) ──────────────────────────────────────────

async def stage_voiceover(script: dict, slug: str) -> Path:
    print("[3/5] Synthesising voiceover (Google TTS Neural2-D) ...")
    from pipeline.voiceover_google import synthesise
    loop = asyncio.get_running_loop()
    audio_path = await loop.run_in_executor(
        None, lambda: synthesise(script["text"], filename=slug)
    )
    print(f"      audio saved -> {audio_path}")
    return audio_path


# ── Stage 4: Video (VideoAssembler) ──────────────────────────────────────────

async def stage_video(script: dict, audio_path: Path, story: dict) -> Path:
    print("[4/5] Assembling video with FFmpeg ...")
    from pipeline.video_assembler import VideoAssembler
    assembler  = VideoAssembler("geopolitics")
    video_path = await assembler.build(script, audio_path, story)
    print(f"      video saved -> {video_path}")
    return video_path


# ── Stage 5: Upload (YouTubeUploader) ────────────────────────────────────────

async def stage_upload(script: dict, video_path: Path) -> str:
    print("[5/5] Uploading to YouTube ...")
    from pipeline.youtube_uploader import YouTubeUploader
    uploader = YouTubeUploader("geopolitics")
    video_id = await uploader.upload(
        video_path=video_path,
        title=script["title"],
        description=script["description"],
        tags=script.get("tags", []),
    )
    print(f"      uploaded -> https://youtu.be/{video_id}")
    return video_id


# ── Main pipeline ─────────────────────────────────────────────────────────────

async def run(dry_run: bool = False):
    print("=" * 60)
    print("  GEOPOLITICS PIPELINE")
    print(f"  mode: {'DRY-RUN' if dry_run else 'FULL'}")
    print("=" * 60)

    seen    = load_seen()
    stories = stage_fetch()

    story = pick_story(stories, seen)
    if story is None:
        print("[!] No new stories found - all already processed.")
        return

    print(f"\n  Selected story:")
    print(f"  title  : {story['title']}")
    print(f"  source : {story['source']}")
    print(f"  url    : {story['url']}")
    print()

    slug   = f"geo_{int(time.time())}"
    script = await stage_script(story, dry_run=dry_run)
    audio  = await stage_voiceover(script, slug)

    if dry_run:
        print("[4/5] Skipped (dry-run)")
        print("[5/5] Skipped (dry-run)")
        print()
        print("=" * 60)
        print("  DRY-RUN COMPLETE - no video rendered, no upload.")
        print("=" * 60)
        return

    video    = await stage_video(script, audio, story)
    video_id = await stage_upload(script, video)

    seen.add(story["url"])
    save_seen(seen)

    print()
    print("=" * 60)
    print("  PIPELINE COMPLETE")
    print(f"  YouTube: https://youtu.be/{video_id}")
    print("=" * 60)


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Geopolitics news video pipeline")
    parser.add_argument("--dry-run",    action="store_true", help="Skip video & upload stages")
    parser.add_argument("--voice-only", action="store_true", help="Alias for --dry-run")
    args = parser.parse_args()
    asyncio.run(run(dry_run=args.dry_run or args.voice_only))
