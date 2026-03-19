"""
Video Assembler — Stage 4  (v6: person images, frozen-frame fix, looped clips)
Builds a 1080x1920 vertical YouTube Short using FFmpeg.

Visual sequence (adapts to available assets):
  1. Map zoom  world → country → city         (always)
  2. Political figure photo                    (if "early" in figures)
  3. Pexels b-roll #1                          (visual_queries[0])
  4. Political figure photo                    (if "mid"  in figures)
  5. Article og:image, full-bleed
  6. Political figure photo                    (if "late" in figures)
  7. Pexels b-roll #2                          (visual_queries[1])

Each segment loops if its source is shorter than required.
Each segment fades in/out (0.5 s) for smooth transitions.
Subtitles: top-left, Fontsize=16, white, thin outline, no box.
Keywords:  bottom pill boxes, timed across the video.
"""

import asyncio
import hashlib
import json
import logging
import shutil
from pathlib import Path

log = logging.getLogger("VideoAssembler")

OUTPUT_DIR = Path("output")

CHANNEL_BRAND = {
    "geopolitics": {"primary": "1a3a5c", "accent": "c8a84b", "label": "GEOPOLITICS"},
    "technology":  {"primary": "0d1f2d", "accent": "00d4ff", "label": "TECHNOLOGY"},
    "business":    {"primary": "1a2e1a", "accent": "4caf50", "label": "BUSINESS"},
}

FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_REG  = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"

FADE_DUR   = 0.5    # seconds fade in/out
FIG_CLIP_S = 6.0    # seconds per political figure photo


class VideoAssembler:

    def __init__(self, channel: str):
        self.channel = channel
        self.brand   = CHANNEL_BRAND.get(channel, CHANNEL_BRAND["geopolitics"])

    # ── Public entry ──────────────────────────────────────────────────────────

    async def build(self, script: dict, audio_path: Path, story: dict) -> Path:
        out_dir = OUTPUT_DIR / self.channel / "video"
        out_dir.mkdir(parents=True, exist_ok=True)

        slug     = hashlib.md5(script["title"].encode()).hexdigest()[:8]
        out_path = out_dir / f"{slug}.mp4"

        duration = await self._get_audio_duration(audio_path)
        log.info(f"Audio duration: {duration:.1f}s")

        tmp = OUTPUT_DIR / self.channel / "footage" / f"tmp_{slug}"
        tmp.mkdir(parents=True, exist_ok=True)

        # ── Parse script metadata ─────────────────────────────────────────────
        map_focus      = script.get("map_focus", {})
        locations      = script.get("locations", [])
        country        = map_focus.get("country") or (locations[0] if locations else None)
        city           = map_focus.get("city")
        visual_queries = script.get("visual_queries", [])
        figures        = script.get("figures", [])   # [{name, role, mention}]

        # ── Fetch all assets in parallel ──────────────────────────────────────
        q1 = visual_queries[0] if len(visual_queries) > 0 else None
        q2 = visual_queries[1] if len(visual_queries) > 1 else None

        # Per-segment durations (will be recalculated after we know which assets exist)
        # Allocate time: map=20%, each figure=~FIG_CLIP_S, article=18%, pexels fills rest
        map_dur = duration * 0.20

        # Fetch everything concurrently
        (map_clip,
         pexels1_raw,
         pexels2_raw,
         article_img,
         fig_imgs) = await asyncio.gather(
            self._make_map_clip(country, city, map_dur, tmp / "map_zoom.mp4"),
            self._fetch_pexels_raw(q1),
            self._fetch_pexels_raw(q2),
            self._fetch_article_image(story),
            self._fetch_figure_images(figures, tmp),
        )

        # ── Build ordered segment list ────────────────────────────────────────
        # Slots in timeline order:
        #   map | fig(early) | pexels1 | fig(mid) | article | fig(late) | pexels2
        # Each gets an equal share of the remaining duration after map & figures.

        total_fig_time = FIG_CLIP_S * len(fig_imgs)
        remaining      = duration - map_dur - total_fig_time
        remaining      = max(remaining, duration * 0.30)  # never starve other clips

        # Split remaining between pexels slots and article slot
        has_pexels1  = pexels1_raw is not None
        has_pexels2  = pexels2_raw is not None
        has_article  = article_img is not None
        n_remaining_slots = sum([has_pexels1, has_pexels2, has_article]) or 1
        slot_dur     = remaining / n_remaining_slots

        art_dur     = slot_dur if has_article  else 0.0
        pexels1_dur = slot_dur if has_pexels1  else 0.0
        pexels2_dur = slot_dur if has_pexels2  else 0.0

        # Build clips for pexels and article (figure clips already paths)
        (pexels1_clip,
         pexels2_clip,
         art_clip) = await asyncio.gather(
            self._pexels_to_clip(pexels1_raw, pexels1_dur, tmp / "pexels_0.mp4") if has_pexels1 else asyncio.sleep(0, result=None),
            self._pexels_to_clip(pexels2_raw, pexels2_dur, tmp / "pexels_1.mp4") if has_pexels2 else asyncio.sleep(0, result=None),
            self._image_to_clip(article_img,   art_dur,    tmp / "article.mp4")  if has_article else asyncio.sleep(0, result=None),
        )

        # ── Arrange timeline ──────────────────────────────────────────────────
        # fig_imgs is a dict: {mention: (path, clip_path)}
        def fig_clip(mention: str):
            entry = fig_imgs.get(mention)
            return entry[1] if entry else None   # entry = (img_path, clip_path)

        ordered = [
            (map_clip,         map_dur),
            (fig_clip("early"), FIG_CLIP_S),
            (pexels1_clip,     pexels1_dur),
            (fig_clip("mid"),   FIG_CLIP_S),
            (art_clip,         art_dur),
            (fig_clip("late"),  FIG_CLIP_S),
            (pexels2_clip,     pexels2_dur),
        ]

        segments = [(p, d) for p, d in ordered
                    if p is not None and Path(str(p)).exists() and d > 0]

        if not segments:
            log.warning("No visual segments — using solid background")
            bg = await self._solid_bg(duration, tmp / "bg.mp4")
            segments = [(bg, duration)]

        log.info(f"Segments: {len(segments)}")

        # ── Add fade in/out to each segment ───────────────────────────────────
        faded = []
        for i, (clip_path, clip_dur) in enumerate(segments):
            fp     = tmp / f"faded_{i}.mp4"
            result = await self._add_fades(clip_path, clip_dur, fp)
            faded.append(result if result and result.exists() else clip_path)

        # ── Concat all faded clips (with looping to fill duration) ────────────
        bg_path = await self._concat_clips(faded, duration, tmp / "bg_combined.mp4")

        # ── Caption & final assembly ──────────────────────────────────────────
        caption_path = self._write_caption_file(
            script["text"], duration, out_dir / f"{slug}.srt"
        )
        await self._assemble(
            bg_path, audio_path, caption_path, out_path,
            script.get("keywords", []), duration,
        )
        return out_path

    # ── Map clip ──────────────────────────────────────────────────────────────

    async def _make_map_clip(self, country, city, duration, out_path) -> Path | None:
        if not country:
            return None
        try:
            from pipeline.map_animator import create_zoom_clip
            return await create_zoom_clip(country, city, duration, out_path)
        except Exception as e:
            log.warning(f"Map zoom failed: {e}")
            return None

    # ── Political figure images ───────────────────────────────────────────────

    async def _fetch_figure_images(self, figures: list, tmp: Path) -> dict:
        """
        Returns dict {mention: (img_path, clip_path)} for each fetched figure.
        mention is "early", "mid", or "late".
        """
        result = {}
        loop = asyncio.get_running_loop()
        for i, fig in enumerate(figures[:3]):
            name    = fig.get("name", "").strip()
            mention = fig.get("mention", "mid")
            if not name or mention in result:
                continue
            try:
                from pipeline.person_image import fetch as fetch_person
                img_path = await loop.run_in_executor(None, fetch_person, name)
                if img_path and Path(str(img_path)).exists():
                    clip_path = tmp / f"figure_{i}.mp4"
                    clip = await self._image_to_clip(img_path, FIG_CLIP_S, clip_path,
                                                     zoom_start=1.0, zoom_end=1.04)
                    if clip and clip.exists():
                        result[mention] = (img_path, clip)
                        log.info(f"Figure clip ready: {name} [{mention}]")
            except Exception as e:
                log.warning(f"Figure image failed ({name}): {e}")
        return result

    # ── Pexels b-roll ─────────────────────────────────────────────────────────

    async def _fetch_pexels_raw(self, query: str | None) -> Path | None:
        if not query:
            return None
        try:
            from pipeline.pexels import download_clip
            loop = asyncio.get_running_loop()
            return await loop.run_in_executor(None, download_clip, query)
        except Exception as e:
            log.warning(f"Pexels fetch failed ({query}): {e}")
            return None

    async def _pexels_to_clip(self, src: Path | None, duration: float,
                               out_path: Path) -> Path | None:
        """Re-encode Pexels video to 1080x1920, looped to fill duration."""
        if not src or not Path(str(src)).exists():
            return None
        if out_path.exists():
            return out_path
        cmd = [
            "ffmpeg", "-y",
            "-stream_loop", "-1",       # loop source if shorter than duration
            "-i", str(src),
            "-vf", (
                "scale=1080:1920:force_original_aspect_ratio=increase,"
                "crop=1080:1920,setsar=1,fps=25"
            ),
            "-t", str(duration),
            "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p", "-an",
            str(out_path),
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        _, err = await proc.communicate()
        if proc.returncode != 0:
            log.warning(f"pexels_to_clip failed: {err.decode()[-200:]}")
            return None
        return out_path

    # ── Article image ─────────────────────────────────────────────────────────

    async def _fetch_article_image(self, story: dict) -> Path | None:
        url = story.get("url", "")
        if not url:
            return None
        try:
            from pipeline.article_image import fetch as fetch_imgs
            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(None, fetch_imgs, url)
            imgs = result if isinstance(result, list) else ([result] if result else [])
            for p in imgs:
                if p and Path(str(p)).exists():
                    return Path(str(p))
        except Exception as e:
            log.warning(f"Article image failed: {e}")
        return None

    # ── Generic image → video clip ────────────────────────────────────────────

    async def _image_to_clip(self, img_path, duration: float, out_path: Path,
                              zoom_start: float = 1.0,
                              zoom_end:   float = 1.06) -> Path | None:
        """
        Full-bleed Ken-Burns zoom from zoom_start to zoom_end.
        No overlays. Used for both article images and person photos.
        """
        if out_path.exists():
            return out_path
        if not img_path or not Path(str(img_path)).exists():
            return None

        frames    = max(1, int(duration * 25))
        zoom_step = (zoom_end - zoom_start) / frames

        vf = (
            f"scale=1080:1920:force_original_aspect_ratio=increase,"
            f"crop=1080:1920,"
            f"zoompan=z='min(zoom+{zoom_step:.8f},{zoom_end:.4f})':d={frames}:"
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
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        _, err = await proc.communicate()
        if proc.returncode != 0:
            log.warning(f"image_to_clip failed: {err.decode()[-200:]}")
            return None
        return out_path

    # ── Fade helper ───────────────────────────────────────────────────────────

    async def _add_fades(self, clip_path: Path, duration: float,
                         out_path: Path) -> Path | None:
        if out_path.exists():
            return out_path
        fade_out_st = max(0.0, duration - FADE_DUR)
        vf = (
            f"fade=type=in:start_time=0:duration={FADE_DUR},"
            f"fade=type=out:start_time={fade_out_st:.3f}:duration={FADE_DUR}"
        )
        cmd = [
            "ffmpeg", "-y", "-i", str(clip_path),
            "-vf", vf, "-t", str(duration),
            "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p", "-an",
            str(out_path),
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        _, err = await proc.communicate()
        if proc.returncode != 0:
            log.warning(f"add_fades failed: {err.decode()[-200:]}")
            return None
        return out_path

    # ── Concat (with looping to guarantee full duration) ──────────────────────

    async def _concat_clips(self, clips: list, total_duration: float,
                            out_path: Path) -> Path:
        if out_path.exists():
            return out_path
        if len(clips) == 1:
            shutil.copy(str(clips[0]), str(out_path))
            return out_path

        lst = out_path.parent / f"concat_{out_path.stem}.txt"
        # Write clips list twice to ensure we have enough footage for any rounding
        with open(lst, "w") as f:
            for _ in range(2):
                for c in clips:
                    f.write(f"file '{Path(c).resolve()}'\n")

        cmd = [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
            "-t", str(total_duration),
            "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p", "-an",
            str(out_path),
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        _, err = await proc.communicate()
        if proc.returncode != 0:
            log.error(f"concat_clips failed: {err.decode()[-300:]}")
        return out_path

    # ── Solid background fallback ─────────────────────────────────────────────

    async def _solid_bg(self, duration, out_path) -> Path:
        color = self.brand["primary"]
        cmd = [
            "ffmpeg", "-y", "-f", "lavfi",
            "-i", f"color=#{color}:s=1080x1920:r=25",
            "-t", str(duration), "-c:v", "libx264", str(out_path),
        ]
        proc = await asyncio.create_subprocess_exec(*cmd, stderr=asyncio.subprocess.PIPE)
        await proc.communicate()
        return out_path

    # ── Audio duration ─────────────────────────────────────────────────────────

    async def _get_audio_duration(self, audio_path: Path) -> float:
        proc = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "quiet", "-print_format", "json",
            "-show_format", str(audio_path),
            stdout=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        return float(json.loads(stdout)["format"]["duration"])

    # ── Caption file ───────────────────────────────────────────────────────────

    def _write_caption_file(self, text: str, duration: float, path: Path) -> Path:
        words    = text.split()
        seg_size = 6
        segs     = [words[i:i+seg_size] for i in range(0, len(words), seg_size)] or [["..."]]
        seg_dur  = duration / len(segs)
        lines    = []
        for i, seg in enumerate(segs):
            s = i * seg_dur
            e = s + seg_dur
            lines += [str(i+1), f"{self._t(s)} --> {self._t(e)}", " ".join(seg), ""]
        path.write_text("\n".join(lines))
        return path

    def _t(self, s: float) -> str:
        h  = int(s // 3600)
        m  = int((s % 3600) // 60)
        ss = int(s % 60)
        ms = int((s % 1) * 1000)
        return f"{h:02d}:{m:02d}:{ss:02d},{ms:03d}"

    # ── Final FFmpeg assembly ──────────────────────────────────────────────────

    async def _assemble(self, footage_path, audio_path, caption_path,
                        out_path, keywords, duration):
        """
        Subtitles top-left (Alignment=7), Fontsize=16, white, no box.
        Keyword pills timed across the video, white box, dark text.
        No channel label. No source overlay.
        """

        def esc(s: str) -> str:
            return (s.replace("\\", "\\\\")
                     .replace("'",  "\u2019")
                     .replace(":",  "\\:")
                     .replace(",",  "\\,")
                     .replace("[",  "\\[")
                     .replace("]",  "\\]"))

        sub_style = (
            "Fontsize=16,Alignment=7,MarginL=24,MarginV=40,"
            "PrimaryColour=&Hffffff,Bold=0,"
            "OutlineColour=&H000000,Outline=1,Shadow=1,BackColour=&H00000000"
        )

        filters = (
            f"[0:v]setsar=1[v0];"
            f"[v0]subtitles={caption_path}:force_style='{sub_style}'[v1]"
        )

        kw_list    = [str(k) for k in (keywords or []) if str(k).strip()][:3]
        last_label = "v1"

        if kw_list:
            third = duration / len(kw_list)
            for i, kw in enumerate(kw_list):
                t_s = i * third
                t_e = t_s + third
                lbl = f"v{2 + i}"
                filters += (
                    f";[{last_label}]drawtext="
                    f"text='{esc(kw)}':"
                    f"fontfile={FONT_BOLD}:fontsize=34:"
                    f"fontcolor=black:x=(w-text_w)/2:y=1780:"
                    f"box=1:boxcolor=white@0.92:boxborderw=22:"
                    f"enable='between(t,{t_s:.2f},{t_e:.2f})'[{lbl}]"
                )
                last_label = lbl

        filters += f";[{last_label}]null[vout]"

        cmd = [
            "ffmpeg", "-y",
            "-i", str(footage_path),
            "-i", str(audio_path),
            "-filter_complex", filters,
            "-map", "[vout]", "-map", "1:a",
            "-t", str(duration),
            "-c:v", "libx264", "-preset", "fast", "-crf", "22",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
            str(out_path),
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        _, err = await proc.communicate()
        if proc.returncode != 0:
            log.error(f"FFmpeg assembly failed: {err.decode()[-600:]}")
            raise RuntimeError("FFmpeg assembly failed")
        log.info(f"Assembled: {out_path}")
