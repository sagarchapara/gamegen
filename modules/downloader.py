"""
YouTube video downloader and transcript fetcher.
Uses yt-dlp for metadata and youtube-transcript-api for transcripts.
"""

import os
import re
import json
import logging
from pathlib import Path
from typing import Optional

import yt_dlp
from youtube_transcript_api import YouTubeTranscriptApi, NoTranscriptFound, TranscriptsDisabled

logger = logging.getLogger(__name__)

# v1.x uses instances; create one at module level (stateless, thread-safe)
_yta = YouTubeTranscriptApi()


def extract_video_id(url: str) -> str:
    """Extract YouTube video ID from various URL formats."""
    patterns = [
        r"(?:v=|\/)([0-9A-Za-z_-]{11}).*",
        r"(?:youtu\.be\/)([0-9A-Za-z_-]{11})",
        r"(?:embed\/)([0-9A-Za-z_-]{11})",
    ]
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    raise ValueError(f"Could not extract video ID from URL: {url}")


def fetch_video_metadata(url: str) -> dict:
    """Fetch video title, description, duration without downloading."""
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": False,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
        return {
            "title": info.get("title", "Unknown Title"),
            "description": info.get("description", ""),
            "duration": info.get("duration", 0),
            "channel": info.get("uploader", "Unknown"),
            "video_id": info.get("id", ""),
            "thumbnail": info.get("thumbnail", ""),
            "upload_date": info.get("upload_date", ""),
            "view_count": info.get("view_count", 0),
        }


def fetch_transcript(video_id: str, languages: list[str] = None) -> list[dict]:
    """
    Fetch transcript for a YouTube video.
    Returns list of {text, start, duration} dicts.

    Compatible with youtube-transcript-api v1.x (instance-based API).
    """
    if languages is None:
        languages = ["en", "en-US", "en-GB"]

    try:
        transcript_list = _yta.list(video_id)

        # Try manual transcripts first, then auto-generated
        try:
            transcript = transcript_list.find_manually_created_transcript(languages)
            logger.info("Found manually created transcript")
        except Exception:
            try:
                transcript = transcript_list.find_generated_transcript(languages)
                logger.info("Found auto-generated transcript")
            except Exception:
                # Fall back to any available language, then translate to English
                all_codes = [t.language_code for t in transcript_list]
                transcript = transcript_list.find_generated_transcript(all_codes)
                transcript = transcript.translate("en")
                logger.info("Translated transcript to English")

        fetched = transcript.fetch()
        # v1.x returns FetchedTranscript (iterable of FetchedTranscriptSnippet objects)
        # Normalise to plain dicts for the rest of the codebase
        return [
            {"text": s.text, "start": s.start, "duration": s.duration}
            for s in fetched
        ]

    except TranscriptsDisabled:
        logger.error("Transcripts are disabled for this video")
        raise RuntimeError("Transcripts are disabled for this video")
    except NoTranscriptFound:
        logger.error("No transcript found for this video")
        raise RuntimeError("No transcript found for this video")


def format_transcript_text(transcript_entries: list[dict]) -> str:
    """Convert transcript entries to plain readable text with timestamps."""
    lines = []
    for entry in transcript_entries:
        start_sec = int(entry["start"])
        minutes = start_sec // 60
        seconds = start_sec % 60
        timestamp = f"[{minutes:02d}:{seconds:02d}]"
        text = entry["text"].replace("\n", " ").strip()
        lines.append(f"{timestamp} {text}")
    return "\n".join(lines)


def format_transcript_chunks(transcript_entries: list[dict], chunk_duration: int = 60) -> list[dict]:
    """
    Group transcript entries into time-based chunks.
    Returns list of {start, end, text} dicts.
    """
    if not transcript_entries:
        return []

    chunks = []
    current_chunk = {"start": transcript_entries[0]["start"], "end": 0, "texts": []}

    for entry in transcript_entries:
        entry_start = entry["start"]
        chunk_start = current_chunk["start"]

        if entry_start - chunk_start > chunk_duration and current_chunk["texts"]:
            current_chunk["end"] = entry_start
            current_chunk["text"] = " ".join(current_chunk["texts"])
            del current_chunk["texts"]
            chunks.append(current_chunk)
            current_chunk = {"start": entry_start, "end": 0, "texts": []}

        current_chunk["texts"].append(entry["text"].replace("\n", " ").strip())

    # Add the last chunk
    if current_chunk["texts"]:
        last_entry = transcript_entries[-1]
        current_chunk["end"] = last_entry["start"] + last_entry.get("duration", 0)
        current_chunk["text"] = " ".join(current_chunk["texts"])
        del current_chunk["texts"]
        chunks.append(current_chunk)

    return chunks


def download_and_prepare(url: str, output_dir: Path) -> dict:
    """
    Main function: fetch metadata + transcript for a YouTube URL.
    Saves transcript to output_dir and returns all data.
    """
    logger.info(f"Processing YouTube URL: {url}")

    # Extract video ID
    video_id = extract_video_id(url)
    logger.info(f"Video ID: {video_id}")

    # Fetch metadata
    logger.info("Fetching video metadata...")
    metadata = fetch_video_metadata(url)
    logger.info(f"Title: {metadata['title']}")

    # Fetch transcript
    logger.info("Fetching transcript...")
    transcript_entries = fetch_transcript(video_id)
    logger.info(f"Got {len(transcript_entries)} transcript entries")

    # Format transcript
    full_transcript = format_transcript_text(transcript_entries)
    transcript_chunks = format_transcript_chunks(transcript_entries)

    # Save to output directory
    output_dir.mkdir(parents=True, exist_ok=True)

    transcript_path = output_dir / "transcript.txt"
    transcript_path.write_text(full_transcript, encoding="utf-8")
    logger.info(f"Transcript saved to {transcript_path}")

    metadata_path = output_dir / "metadata.json"
    metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    return {
        "metadata": metadata,
        "transcript_text": full_transcript,
        "transcript_entries": transcript_entries,
        "transcript_chunks": transcript_chunks,
        "video_id": video_id,
    }
