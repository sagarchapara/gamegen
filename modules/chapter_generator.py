"""
Chapter generator — uses Gemini with high thinking to break a transcript
into gamified learning chapters.

Prompt template: prompts/chapter_generation.txt
"""

import json
import logging
import re

from google import genai
from google.genai import types

from modules.prompts import render

logger = logging.getLogger(__name__)

# ─── Chapter type catalogue ───────────────────────────────────────────────────

CHAPTER_TYPES: dict[str, str] = {
    "Hook":            "Engaging introduction that captures attention, sparks curiosity, and sets the stakes",
    "Explore":         "Open-ended discovery — learner uncovers concepts through guided inquiry and exploration",
    "Guided Concept":  "Structured, clear explanation of a key concept with worked examples",
    "Practice Puzzle": "A puzzle, riddle, or problem the learner must solve using the newly learned concept",
    "Simulation":      "Real-world scenario, branching story, or simulation-based application of knowledge",
    "Skill Drill":     "Rapid, repetitive exercises to build fluency and pattern recognition",
    "Build / Explain": "Learner constructs something (diagram, flow, code, argument) or teaches the concept back",
    "Boss Battle":     "Culminating multi-part challenge that requires mastery of everything covered so far",
    "Reflection":      "Review, synthesize, and internalize — what was learned, why it matters, what's next",
}


def _chapter_types_str() -> str:
    return "\n".join(f"  • {name}: {desc}" for name, desc in CHAPTER_TYPES.items())


def _clean_json(text: str) -> str:
    """Strip markdown fences if Gemini wrapped the JSON."""
    text = text.strip()
    match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if match:
        return match.group(1).strip()
    # Find first '[' and last ']'
    start = text.find("[")
    end = text.rfind("]")
    if start != -1 and end != -1:
        return text[start : end + 1]
    return text


# ─── Public API ───────────────────────────────────────────────────────────────

def generate_chapters(
    client: genai.Client,
    transcript_text: str,
    metadata: dict,
    model: str = "gemini-3.1-pro-preview",
) -> list[dict]:
    """
    Use Gemini with high thinking to generate gamified chapters from a transcript.
    Prompt loaded from prompts/chapter_generation.txt.
    Returns a list of chapter dicts.
    """
    prompt = render(
        "chapter_generation",
        title=metadata.get("title", "Unknown Video"),
        channel=metadata.get("channel", ""),
        duration=metadata.get("duration", 0),
        chapter_types=_chapter_types_str(),
        transcript=transcript_text,
    )

    logger.info(f"Requesting chapters from Gemini ({model}) — transcript: {len(transcript_text):,} chars")

    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            thinking_config=types.ThinkingConfig(thinking_budget=16000),
            temperature=1.0,
        ),
    )

    raw = response.text
    logger.info(f"Gemini response: {len(raw):,} chars")

    chapters = json.loads(_clean_json(raw))

    if not isinstance(chapters, list):
        raise RuntimeError("Expected a JSON array of chapters from Gemini")

    # Normalise — fill missing fields with sensible defaults
    for i, ch in enumerate(chapters):
        ch["chapter_number"] = i + 1
        ch.setdefault("title", f"Chapter {i + 1}")
        ch.setdefault("type", "Guided Concept")
        ch.setdefault("learning_objective", "")
        ch.setdefault("summary", "")
        ch.setdefault("transcript_segment", "")
        ch.setdefault("key_concepts", [])
        ch.setdefault("estimated_duration_minutes", 3)
        ch.setdefault("interaction_hints", "interactive quiz")

    logger.info(f"Generated {len(chapters)} chapters:")
    for ch in chapters:
        logger.info(f"  {ch['chapter_number']:2d}. [{ch['type']:<20}] {ch['title']}")

    return chapters
