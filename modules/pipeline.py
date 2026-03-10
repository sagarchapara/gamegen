"""
Generation pipeline — orchestrates the full flow from YouTube URL to course.
Accepts a progress_callback so the server can stream live updates via SSE.

Progress event schema:
  {
    "type":     "step" | "chapter_done" | "chapter_fail" | "done" | "error",
    "step":     human-readable step name,
    "message":  detail string,
    "progress": 0–100 int,
    # for chapter events:
    "chapter_number": int,
    "chapter_title":  str,
    # for done event:
    "course_id":   str,
    "course_url":  str,   # relative URL for the served course
    "output_dir":  str,
  }
"""

import json
import logging
import re
import os
from pathlib import Path
from typing import Callable, Optional

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[dict], None]

# ─── Helpers ─────────────────────────────────────────────────────────────────

def _slugify(text: str, max_len: int = 40) -> str:
    text = text.lower().strip()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_-]+", "_", text)
    return text[:max_len].strip("_")


def _noop(_: dict) -> None:
    pass


# ─── Main pipeline ────────────────────────────────────────────────────────────

def run(
    youtube_url: str,
    output_base_dir: Path,
    gemini_api_key: str,
    model: str = "gemini-3.1-pro-preview",
    max_workers: int = 4,
    force: bool = False,
    on_progress: ProgressCallback = _noop,
) -> dict:
    """
    Full pipeline: YouTube URL → interactive gamified course.

    Calls on_progress(event_dict) at each meaningful step so callers
    (CLI, server SSE stream, tests) can display live progress.

    Returns a summary dict on success; raises on unrecoverable error.
    """

    # ── Lazy imports so the module loads fast ────────────────────────────────
    from google import genai
    from modules.downloader import download_and_prepare
    from modules.chapter_generator import generate_chapters
    from modules.content_generator import generate_all_chapters_parallel
    from modules.chapter_manager import assemble_course

    client = genai.Client(api_key=gemini_api_key)

    # ── Step 1: Download transcript ──────────────────────────────────────────
    on_progress({"type": "step", "step": "Fetching transcript", "message": "Connecting to YouTube…", "progress": 2})

    temp_dir = output_base_dir / "_temp"
    video_data = download_and_prepare(youtube_url, temp_dir)

    metadata        = video_data["metadata"]
    transcript_text = video_data["transcript_text"]
    video_id        = video_data["video_id"]

    title   = metadata["title"]
    channel = metadata.get("channel", "")

    on_progress({
        "type": "step",
        "step": "Transcript ready",
        "message": f'"{title}" by {channel} — {len(transcript_text):,} chars',
        "progress": 10,
    })

    # Determine course output dir
    slug = _slugify(title)
    course_dir = output_base_dir / (f"{video_id}_{slug}" if slug else video_id)
    manifest_path = course_dir / "manifest.json"

    # Check cache
    if not force and manifest_path.exists():
        try:
            cached = json.loads(manifest_path.read_text())
            on_progress({
                "type": "done",
                "step": "Loaded from cache",
                "message": f"Course already exists — {cached['total_chapters']} chapters",
                "progress": 100,
                "course_id": cached["course_id"],
                "course_url": f"/course/{cached['course_id']}",
                "output_dir": str(course_dir),
            })
            return cached
        except Exception:
            pass

    # Move temp files to final location
    course_dir.mkdir(parents=True, exist_ok=True)
    for fname in ("transcript.txt", "metadata.json"):
        src = temp_dir / fname
        if src.exists():
            src.rename(course_dir / fname)
    try:
        temp_dir.rmdir()
    except OSError:
        pass

    # ── Step 2: Generate chapters ────────────────────────────────────────────
    on_progress({"type": "step", "step": "Generating chapters", "message": "Thinking deeply about your content…", "progress": 15})

    chapters = generate_chapters(client, transcript_text, metadata, model=model)

    # Save chapters JSON
    (course_dir / "chapters.json").write_text(json.dumps(chapters, indent=2), encoding="utf-8")

    on_progress({
        "type": "step",
        "step": "Chapters ready",
        "message": f"{len(chapters)} chapters planned: " + ", ".join(ch["type"] for ch in chapters),
        "progress": 25,
    })

    total_chapters = len(chapters)

    # ── Step 3: Generate chapter HTML pages (parallel) ───────────────────────
    on_progress({
        "type": "step",
        "step": "Generating interactive pages",
        "message": f"Building {total_chapters} interactive pages in parallel…",
        "progress": 28,
    })

    # Progress per chapter: from 28 → 88 (60 points spread across chapters)
    progress_per_chapter = 60 / max(total_chapters, 1)
    chapter_progress_base = [28]  # mutable list so inner closure can mutate

    def on_chapter_done(num: int, title: str, success: bool):
        chapter_progress_base[0] += progress_per_chapter
        pct = min(88, round(chapter_progress_base[0]))
        on_progress({
            "type": "chapter_done" if success else "chapter_fail",
            "step": "Generating interactive pages",
            "message": f"{'✓' if success else '✗'} Chapter {num}: {title}",
            "progress": pct,
            "chapter_number": num,
            "chapter_title": title,
        })

    html_paths = generate_all_chapters_parallel(
        client=client,
        chapters=chapters,
        course_title=title,
        course_id=video_id,
        output_dir=course_dir,
        model=model,
        max_workers=max_workers,
        on_chapter_done=on_chapter_done,
    )

    on_progress({"type": "step", "step": "Assembling course", "message": "Connecting chapters and building home page…", "progress": 90})

    # ── Step 4: Assemble course ──────────────────────────────────────────────
    summary = assemble_course(
        metadata=metadata,
        chapters=chapters,
        html_paths=html_paths,
        output_dir=course_dir,
    )

    course_id = metadata.get("video_id", "unknown")

    on_progress({
        "type": "done",
        "step": "Complete",
        "message": f"Course ready — {summary['chapters_generated']}/{total_chapters} chapters",
        "progress": 100,
        "course_id": course_id,
        "course_url": f"/course/{course_id}/",
        "output_dir": str(course_dir),
    })

    return summary
