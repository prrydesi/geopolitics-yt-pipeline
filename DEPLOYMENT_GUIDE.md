# NewsShorts Agent — Contabo Deployment Guide
**Ubuntu 22.04/24.04 · SSH + Git · Google TTS · Geopolitics Channel**

---

## Prerequisites Checklist

Before starting, have these ready:
- [ ] Contabo server IP address
- [ ] SSH root password (from Contabo welcome email)
- [ ] Anthropic API key → https://console.anthropic.com
- [ ] Google Cloud service account JSON key (for TTS)
- [ ] Pexels API key → https://www.pexels.com/api (free)
- [ ] YouTube OAuth client secrets JSON (for upload)
- [ ] Your code pushed to a GitHub repository

---

## Step 1 — SSH Into Your Server

```bash
ssh root@YOUR_CONTABO_IP
# Enter your password when prompted
```

Tip: To avoid typing your password every time, set up SSH key auth:
```bash
# On your LOCAL machine (not server):
ssh-copy-id root@YOUR_CONTABO_IP
```

---

## Step 2 — Update System & Install System Dependencies

```bash
# Update package list
apt update && apt upgrade -y

# Install Python 3.11, pip, venv, git
apt install -y python3.11 python3.11-venv python3-pip git curl nano

# Install FFmpeg (required for video assembly)
apt install -y ffmpeg

# Verify installations
python3.11 --version     # Should show: Python 3.11.x
ffmpeg -version          # Should show: ffmpeg version 4.x or 5.x
git --version            # Should show: git version 2.x
```

---

## Step 3 — Clone Your Repository

```bash
# Navigate to home directory
cd /root

# Clone your GitHub repo
git clone https://github.com/YOUR_USERNAME/news_agent.git

# Enter the project directory
cd news_agent

# Confirm files are there
ls -la
# You should see: agent.py, run_geopolitics.py, channels/, pipeline/, etc.
```

---

## Step 4 — Create Python Virtual Environment

```bash
# Still inside /root/news_agent
python3.11 -m venv venv

# Activate it
source venv/bin/activate

# Your prompt should now show: (venv) root@...

# Upgrade pip first
pip install --upgrade pip

# Install all dependencies
pip install -r requirements.txt

# Confirm key packages installed
python -c "import aiohttp, feedparser, google.cloud.texttospeech; print('OK')"
```

---

## Step 5 — Create Secrets Folder & Upload API Keys

The `secrets/` folder holds your sensitive credential files.
**Never commit this folder to GitHub** — it is in `.gitignore`.

```bash
# Create secrets directory
mkdir -p /root/news_agent/secrets
```

### Upload Google TTS key (from your LOCAL machine):
Open a NEW terminal on your local machine (keep the SSH session open):
```bash
# Run this on your LOCAL machine:
scp /path/to/your/google_tts_key.json root@YOUR_CONTABO_IP:/root/news_agent/secrets/google_tts_key.json
```

### Upload YouTube OAuth secrets (from your LOCAL machine):
```bash
# Run this on your LOCAL machine:
scp /path/to/geo_youtube_client_secrets.json root@YOUR_CONTABO_IP:/root/news_agent/secrets/geo_youtube_client_secrets.json
```

### Verify files are in place (back on server SSH):
```bash
ls /root/news_agent/secrets/
# Should show:
# google_tts_key.json
# geo_youtube_client_secrets.json
```

---

## Step 6 — Configure Environment Variables

```bash
# Copy the example env file
cp .env.example .env

# Open for editing
nano .env
```

Fill in the following values:

```bash
# Claude script generation
ANTHROPIC_API_KEY=sk-ant-api03-XXXXXXXXXXXX

# Google TTS
GOOGLE_APPLICATION_CREDENTIALS=/root/news_agent/secrets/google_tts_key.json
TTS_PROVIDER=google

# Pexels (stock footage)
PEXELS_API_KEY=XXXXXXXXXXXX

# YouTube
YT_CLIENT_SECRETS_GEO=/root/news_agent/secrets/geo_youtube_client_secrets.json
YT_PLAYLIST_GEO=
```

Save and exit nano: `Ctrl+O` → Enter → `Ctrl+X`

Protect the file:
```bash
chmod 600 /root/news_agent/.env
```

---

## Step 7 — Authorize YouTube (One-Time Only)

YouTube requires a one-time browser OAuth flow to grant upload permissions.

Because your server has no browser, you need to do this via port forwarding:

```bash
# On your LOCAL machine, open a tunnel:
ssh -L 8080:localhost:8080 root@YOUR_CONTABO_IP

# On the SERVER (in SSH session), activate venv and run auth:
source /root/news_agent/venv/bin/activate
cd /root/news_agent
python -c "
from pipeline.youtube_uploader import YouTubeUploader
import asyncio
u = YouTubeUploader('geopolitics')
u._get_youtube_client()
print('YouTube auth complete!')
"
```

A URL will be printed — open it in your local browser, approve, and the
token gets saved to `secrets/geo_token.json` automatically.

This only needs to be done once. The token auto-refreshes after that.

---

## Step 8 — Test With Dry Run

Make sure everything is wired up before going live:

```bash
cd /root/news_agent
source venv/bin/activate

# Dry run: fetches stories + generates scripts only (no audio/video/upload)
python run_geopolitics.py --dry-run
```

Expected output:
```
2025-xx-xx [INFO] GeoAgent — ▶ Geopolitics channel — starting pipeline
2025-xx-xx [INFO] Stage 1: Fetching stories from primary sources...
2025-xx-xx [INFO]   8 stories fetched
2025-xx-xx [INFO]   2 new stories (after dedup)
2025-xx-xx [INFO] Stage 2: Generating script (Claude API)...
2025-xx-xx [INFO]   ✓ Script ready — 138 words (~69s spoken)

============================================================
  CHANNEL : Geopolitics
  SOURCE  : UN News
  TITLE   : UN Security Council Meets on Gaza Ceasefire Terms
  SCRIPT  :

  The United Nations Security Council convened on Tuesday...
============================================================
```

### Test voiceover only:
```bash
python run_geopolitics.py --voice-only
# Generates real audio file in output/geopolitics/audio/
```

### Test full pipeline (no upload):
Temporarily comment out the YouTube upload call in `run_geopolitics.py`
line ~70 to test video assembly without uploading.

---

## Step 9 — Run as a Permanent Background Service

This makes the agent run automatically at all times, even after reboots.

```bash
# Create the systemd service file
nano /etc/systemd/system/newsagent.service
```

Paste exactly:

```ini
[Unit]
Description=NewsShorts Geopolitics Agent
After=network.target
Wants=network-online.target

[Service]
Type=simple
User=root
WorkingDirectory=/root/news_agent
ExecStart=/root/news_agent/venv/bin/python scheduler.py
Restart=always
RestartSec=60
StandardOutput=journal
StandardError=journal
EnvironmentFile=/root/news_agent/.env

[Install]
WantedBy=multi-user.target
```

Save: `Ctrl+O` → Enter → `Ctrl+X`

```bash
# Reload systemd and enable the service
systemctl daemon-reload
systemctl enable newsagent
systemctl start newsagent

# Check it is running
systemctl status newsagent
```

Expected:
```
● newsagent.service - NewsShorts Geopolitics Agent
     Loaded: loaded (/etc/systemd/system/newsagent.service; enabled)
     Active: active (running) since ...
```

---

## Step 10 — Monitor Logs

```bash
# Live log stream (Ctrl+C to stop)
journalctl -u newsagent -f

# Last 100 lines
journalctl -u newsagent -n 100

# Logs from today only
journalctl -u newsagent --since today

# Check if any errors
journalctl -u newsagent -p err
```

---

## Updating Your Code

When you push changes to GitHub:

```bash
cd /root/news_agent
git pull origin main
source venv/bin/activate
pip install -r requirements.txt   # only if requirements changed
systemctl restart newsagent
systemctl status newsagent
```

---

## Useful Commands Reference

| Task | Command |
|---|---|
| Start agent | `systemctl start newsagent` |
| Stop agent | `systemctl stop newsagent` |
| Restart agent | `systemctl restart newsagent` |
| Check status | `systemctl status newsagent` |
| View live logs | `journalctl -u newsagent -f` |
| Run dry run manually | `cd /root/news_agent && source venv/bin/activate && python run_geopolitics.py --dry-run` |
| Run full pipeline now | `cd /root/news_agent && source venv/bin/activate && python scheduler.py --run-now` |
| Update from GitHub | `cd /root/news_agent && git pull && systemctl restart newsagent` |

---

## Schedule Reference

The agent runs automatically at:
- **06:00 UTC** — Morning run (posts at 08:00 UTC)
- **18:00 UTC** — Evening run (posts at 20:00 UTC)

To change times, edit `scheduler.py` and restart:
```bash
nano /root/news_agent/scheduler.py
# Edit the CronTrigger(hour=6) and CronTrigger(hour=18) values
systemctl restart newsagent
```

Dubai time is UTC+4, so 06:00 UTC = 10:00 AM Dubai time.

---

## Disk Space Check

Videos accumulate over time. Monitor disk usage:

```bash
# Check overall disk
df -h

# Check output folder size
du -sh /root/news_agent/output/

# Clean up old videos (keeps last 7 days)
find /root/news_agent/output -name "*.mp4" -mtime +7 -delete
find /root/news_agent/output -name "*.mp3" -mtime +7 -delete
```

Add automatic cleanup to cron:
```bash
crontab -e
# Add this line (runs cleanup every Sunday at 03:00):
0 3 * * 0 find /root/news_agent/output -name "*.mp4" -mtime +7 -delete && find /root/news_agent/output -name "*.mp3" -mtime +7 -delete
```

---

## Troubleshooting

### "ModuleNotFoundError"
```bash
source /root/news_agent/venv/bin/activate
pip install -r requirements.txt
```

### "ANTHROPIC_API_KEY not set"
```bash
cat /root/news_agent/.env   # check key is there
systemctl restart newsagent
```

### "FFmpeg not found"
```bash
apt install -y ffmpeg
which ffmpeg   # should return /usr/bin/ffmpeg
```

### "Google TTS credentials error"
```bash
ls /root/news_agent/secrets/google_tts_key.json   # confirm file exists
cat /root/news_agent/.env | grep GOOGLE            # confirm path matches
```

### Agent not running after reboot
```bash
systemctl enable newsagent   # make sure it's enabled
systemctl start newsagent
```

---

*Guide version: Geopolitics Channel · Google TTS · Ubuntu 22.04/24.04 · Contabo*
