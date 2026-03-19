# NewsShorts Agent 📺
**Automated YouTube Shorts — Facts Only. No Opinion.**

3 channels running on primary sources:
- 🌍 **Geopolitics** — UN, NATO, State Dept, EU, ICRC, World Bank
- 💻 **Technology** — ArXiv, NIST, FCC, USPTO, SEC EDGAR, EU Digital
- 📈 **Business** — SEC, Federal Reserve, BLS, IMF, World Bank, WTO, OECD

---

## Architecture

```
Primary Sources (RSS/Official APIs)
        │
        ▼
  Stage 1: News Ingestion (channels/)
        │  ← Deduplicate against seen stories
        ▼
  Stage 2: Script Generation (Claude API)
        │  ← Strict no-opinion prompt
        ▼
  Stage 3: Voiceover (ElevenLabs / OpenAI / Google TTS)
        │
        ▼
  Stage 4: Video Assembly (FFmpeg + Pexels footage)
        │  ← Captions + branding + source watermark
        ▼
  Stage 5: YouTube Upload (Data API v3)
        │  ← Scheduled publish time per channel
        ▼
    YouTube Shorts ✅
```

---

## Setup

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

Also install FFmpeg:
```bash
# macOS
brew install ffmpeg

# Ubuntu/Debian
sudo apt install ffmpeg

# Windows — download from ffmpeg.org
```

### 2. Configure environment
```bash
cp .env.example .env
# Edit .env with your API keys
```

### 3. YouTube OAuth Setup (one-time per channel)
1. Go to [Google Cloud Console](https://console.cloud.google.com)
2. Create a project → Enable **YouTube Data API v3**
3. Create OAuth 2.0 credentials → Download JSON → save to `secrets/`
4. Run once to authorize:
```bash
python -c "from pipeline.youtube_uploader import YouTubeUploader; import asyncio; asyncio.run(YouTubeUploader('geopolitics')._get_youtube_client())"
```
Repeat for `technology` and `business` channels.

### 4. Test with dry run (no video, no upload)
```bash
python agent.py --dry-run
```

### 5. Run once manually
```bash
python scheduler.py --run-now
```

### 6. Start the scheduler daemon
```bash
python scheduler.py
```
Runs at **06:00 UTC** and **18:00 UTC** daily.

---

## Voiceover Providers

| Provider | Quality | Cost | Setup |
|---|---|---|---|
| ElevenLabs | ⭐⭐⭐⭐⭐ | ~$0.30/min | `ELEVENLABS_API_KEY` |
| OpenAI TTS | ⭐⭐⭐⭐ | ~$0.015/1k chars | `OPENAI_API_KEY` |
| Google TTS | ⭐⭐⭐ | Free tier available | GCP credentials |

Set `TTS_PROVIDER=elevenlabs` in `.env` to select.

---

## The "Facts Only" Script Rules
Claude is instructed with a strict system prompt that **forbids**:
- Words like: *shocking, devastating, landmark, historic, crucial*
- Phrases like: *experts say, analysts believe, sources claim*
- Unnamed sources
- Predictions or speculation

Every script must answer: **Who? What? When? Where?** — nothing more.

---

## Directory Structure
```
news_agent/
├── agent.py              ← Main orchestrator
├── scheduler.py          ← Cron scheduler daemon
├── channels/
│   ├── geopolitics.py    ← UN, NATO, State Dept, EU, ICRC
│   ├── technology.py     ← ArXiv, NIST, FCC, USPTO
│   └── business.py       ← SEC, Fed, IMF, BLS, WTO
├── pipeline/
│   ├── script_generator.py  ← Claude API (strict factual prompt)
│   ├── voiceover.py         ← ElevenLabs / OpenAI / Google TTS
│   ├── video_assembler.py   ← FFmpeg + Pexels footage
│   └── youtube_uploader.py  ← YouTube Data API v3
├── utils/
│   └── deduplicator.py   ← Prevents re-publishing seen stories
├── output/               ← Generated audio/video files
├── data/seen/            ← Per-channel dedup records
├── secrets/              ← OAuth JSON files (gitignored)
├── .env.example          ← Environment variables template
└── requirements.txt
```

---

## Adding a New Channel
1. Create `channels/my_channel.py` modeled after `geopolitics.py`
2. Add RSS feeds from **official primary sources only**
3. Register in `agent.py` CHANNELS dict
4. Add voice mapping in `pipeline/voiceover.py`
5. Add branding in `pipeline/video_assembler.py`
6. Set up YouTube OAuth for the new channel
