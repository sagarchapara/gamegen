"""
Interactive HTML content generator — one page per chapter, generated in parallel.

Prompt template: prompts/html_generation.txt
Chapter type design guides: prompts/chapter_type_guides/
"""

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, Optional

from google import genai
from google.genai import types

from modules.prompts import render

logger = logging.getLogger(__name__)

# ─── Render-library injection ─────────────────────────────────────────────────
# These snippets are injected into every generated page as a post-processing
# step so markdown and math always render, even if Gemini omitted them.

_RENDER_LIBS_HEAD = """\
  <!-- KaTeX — math rendering -->
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/katex.min.css"/>
  <style>.katex{color:#E8E8FF}.katex-display{overflow-x:auto;padding:8px 0}</style>"""

_RENDER_LIBS_BODY = """\
  <!-- marked + KaTeX auto-render -->
  <script src="https://cdn.jsdelivr.net/npm/marked@9/marked.min.js"></script>
  <script src="https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/katex.min.js"></script>
  <script src="https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/contrib/auto-render.min.js"></script>
  <script>
    document.addEventListener("DOMContentLoaded", function () {
      if (typeof marked === "undefined") return;

      // 1. Explicit markdown containers (.markdown class or data-md attribute)
      document.querySelectorAll("[data-md], .markdown").forEach(function (el) {
        el.innerHTML = marked.parse(el.dataset.md || el.textContent);
      });

      // 2. Auto-detect raw markdown in leaf text elements (p, li, td, span, div)
      //    Only process elements whose text contains markdown syntax and have no
      //    child elements (so we don't double-render already-structured HTML).
      var MD_PATTERN = /(\*\*|__|\*[^*]|_[^_]|`[^`]|\[.+?\]\()/;
      document.querySelectorAll("p, li, td, th, span, div").forEach(function (el) {
        if (el.children.length > 0) return;           // skip non-leaf nodes
        var text = el.textContent || "";
        if (!MD_PATTERN.test(text)) return;           // no markdown detected
        var rendered = marked.parse(text).trim();
        // marked wraps output in <p>; unwrap if this is already a block element
        if (/^<p>/.test(rendered) && rendered.indexOf("</p>") === rendered.length - 4) {
          rendered = rendered.slice(3, -4);
        }
        el.innerHTML = rendered;
      });

      // 3. Render all math in the page (inline $ and display $$)
      if (typeof renderMathInElement !== "undefined") {
        renderMathInElement(document.body, {
          delimiters: [
            { left: "$$",  right: "$$",  display: true  },
            { left: "$",   right: "$",   display: false },
            { left: "\\\\(", right: "\\\\)", display: false },
            { left: "\\\\[", right: "\\\\]", display: true  }
          ],
          throwOnError: false
        });
      }
    });
  </script>"""


def _inject_render_libs(html: str) -> str:
    """
    Ensure KaTeX and marked.js are present in every generated HTML page.
    - Inserts KaTeX CSS into <head> if not already present.
    - Inserts the JS init block before </body> if not already present.
    Idempotent — safe to call on pages that already include the libs.
    """
    if "katex" not in html:
        # Inject CSS into <head>
        head_close = html.find("</head>")
        if head_close != -1:
            html = html[:head_close] + _RENDER_LIBS_HEAD + "\n" + html[head_close:]

    if "auto-render.min.js" not in html:
        # Inject JS before </body>
        body_close = html.rfind("</body>")
        if body_close != -1:
            html = html[:body_close] + _RENDER_LIBS_BODY + "\n" + html[body_close:]

    return html


# ─── Per-type design guidance (referenced inside the prompt) ──────────────────
# Each entry is injected into {type_guidance} in html_generation.txt.
# Edit these to change how each chapter type looks/behaves.

TYPE_GUIDANCE: dict[str, str] = {
    "Hook": """
• Bold dramatic hero section with animated text/word reveal
• One surprising fact or thought-provoking question front-and-centre
• Teaser of what will be learned — don't give it away yet
• Particle / floating orb CSS animations in the background
• A prominent "Begin" CTA button with pulse animation
• One-question curiosity poll at the bottom (no right answer)
""",
    "Explore": """
• Interactive discovery board — grid of clickable cards that flip/expand
• Each card reveals a concept, example, or question on click
• "Detective board" aesthetic with connecting lines between ideas (CSS/SVG)
• Hover tooltips explaining jargon
• A local scratchpad textarea: "What did you notice?"
• Unlock mechanism — all cards must be opened before proceeding
""",
    "Guided Concept": """
• Step-by-step visual walkthrough with numbered stage indicators
• Progressive disclosure — content reveals one step at a time on click/scroll
• Animated SVG/CSS diagram illustrating the core concept
• Inline comprehension check (2–3 MCQ) after the main explanation
• Visual summary card at the end with key takeaways highlighted
• Smooth slide-in transitions between steps
""",
    "Practice Puzzle": """
• Build a real interactive puzzle: drag-and-drop, fill-in-blank, or matching pairs
• Scoring system: points, combo multiplier, visual correct/wrong feedback
• Hints button that costs points — show hint count remaining
• Countdown timer adds pressure
• Detailed explanation revealed after each answer (right or wrong)
• Celebration animation (confetti burst) on perfect score
""",
    "Simulation": """
• Immersive narrative with a story framing the content
• Branching decision points — learner choices alter the outcome
• Dialogue-style UI with character speech bubbles and avatars
• Context/environment visuals built purely with CSS
• Consequence feedback after each decision (animated result panel)
• Multiple endings based on choices made — show summary at end
""",
    "Skill Drill": """
• Rapid-fire flashcard or Q&A interface
• Streak counter + XP bar that fills with correct answers
• Combo multiplier: +1x for every 3 correct in a row
• Keyboard shortcut support (1/2/3 or Y/N for speed)
• Speed metric displayed: answers per minute
• Wrong answers go to a review pile — must answer them again to finish
""",
    "Build / Explain": """
• Step-by-step builder: learner assembles concept components in order
• Lego/block metaphor — drag pieces into slots or click to place
• Checkmarks appear as each piece is correctly placed
• "Explain it back" text area at the end — keyword highlighting shows coverage
• Model answer revealed after submission with side-by-side comparison
• Locked "Next" button until all required pieces are placed
""",
    "Boss Battle": """
• Dramatic boss-battle aesthetic: boss health bar, player XP bar
• Boss takes damage for every correct answer; player loses HP for wrong ones
• Mixed question types in sequence: MCQ → true/false → fill-blank → ordering
• Escalating difficulty — boss gets harder after each "phase" (33% HP thresholds)
• Epic victory screen with fireworks CSS animation and score breakdown
• Defeat screen with "Try Again" and which questions to review
""",
    "Reflection": """
• Calm, serene visual aesthetic — cool blues, soft gradients, slow animations
• Visual journey timeline showing all completed chapters with icons
• Key concept cards with flip animation — front shows concept, back shows insight
• Personal journal textarea: "What surprised me? What will I use?"
• Export/copy button for the reflection notes
• Closing motivational message personalised to the course topic
""",
}


# ─── HTML generation for a single chapter ────────────────────────────────────

def generate_chapter_html(
    client: genai.Client,
    chapter: dict,
    chapters: list[dict],
    course_title: str,
    course_id: str,
    output_dir: Path,
    model: str = "gemini-3.1-pro-preview",
    on_progress: Optional[Callable[[str], None]] = None,
) -> tuple[int, Path]:
    """
    Generate the interactive HTML page for a single chapter.
    Returns (chapter_number, html_file_path).
    """
    num = chapter["chapter_number"]
    total = len(chapters)
    chapter_dir = output_dir / f"chapter_{num:02d}"
    chapter_dir.mkdir(parents=True, exist_ok=True)
    html_path = chapter_dir / "index.html"

    prev_ch = chapters[num - 2] if num > 1 else None
    next_ch = chapters[num] if num < total else None

    prev_link = f"../chapter_{num - 1:02d}/index.html" if prev_ch else "../index.html"
    next_link = f"../chapter_{num + 1:02d}/index.html" if next_ch else "../index.html"
    prev_title = prev_ch["title"] if prev_ch else "Course Home"
    next_title = next_ch["title"] if next_ch else "Course Home"

    ch_type = chapter.get("type", "Guided Concept")

    prompt = render(
        "html_generation",
        course_title=course_title,
        course_id=course_id,
        chapter_number=num,
        total_chapters=total,
        chapter_title=chapter.get("title", f"Chapter {num}"),
        chapter_type=ch_type,
        learning_objective=chapter.get("learning_objective", ""),
        key_concepts=", ".join(chapter.get("key_concepts", [])),
        duration=chapter.get("estimated_duration_minutes", 3),
        interaction_hints=chapter.get("interaction_hints", ""),
        summary=chapter.get("summary", ""),
        transcript_segment=chapter.get("transcript_segment", chapter.get("summary", "")),
        prev_chapter=prev_title,
        next_chapter=next_title,
        prev_link=prev_link,
        next_link=next_link,
        home_link="../index.html",
        type_guidance=TYPE_GUIDANCE.get(ch_type, ""),
    )

    logger.info(f"Generating HTML — Chapter {num}: {chapter['title']} [{ch_type}]")
    if on_progress:
        on_progress(f"Generating Chapter {num}: {chapter['title']} [{ch_type}]")

    max_retries = 3
    last_error = None

    for attempt in range(max_retries):
        try:
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    thinking_config=types.ThinkingConfig(thinking_budget=5000),
                    temperature=1.0,
                ),
            )
            html = response.text.strip()

            # Strip markdown fences if present
            html = re.sub(r"^```[a-z]*\n?", "", html)
            html = re.sub(r"\n?```$", "", html)
            html = html.strip()

            # Find the actual HTML start
            for marker in ("<!DOCTYPE", "<html"):
                idx = html.find(marker)
                if idx > 0:
                    html = html[idx:]
                    break

            html = _inject_render_libs(html)
            html_path.write_text(html, encoding="utf-8")
            logger.info(f"  Chapter {num} saved ({len(html):,} chars) → {html_path}")
            return num, html_path

        except Exception as exc:
            last_error = exc
            logger.warning(f"  Chapter {num} attempt {attempt + 1} failed: {exc}")
            if attempt < max_retries - 1:
                time.sleep(2 ** attempt)

    raise RuntimeError(f"Chapter {num} failed after {max_retries} attempts: {last_error}")


# ─── Parallel runner ──────────────────────────────────────────────────────────

def generate_all_chapters_parallel(
    client: genai.Client,
    chapters: list[dict],
    course_title: str,
    course_id: str,
    output_dir: Path,
    model: str = "gemini-3.1-pro-preview",
    max_workers: int = 4,
    on_chapter_done: Optional[Callable[[int, str, bool], None]] = None,
) -> dict[int, Path]:
    """
    Generate HTML for all chapters in parallel.

    Args:
        on_chapter_done: called after each chapter completes or fails.
                         Signature: (chapter_number, chapter_title, success)

    Returns:
        Dict mapping chapter_number → html_path for successful chapters.
    """
    results: dict[int, Path] = {}
    errors: dict[int, str] = {}

    logger.info(f"Parallel HTML generation: {len(chapters)} chapters, {max_workers} workers")

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {
            pool.submit(
                generate_chapter_html,
                client, chapter, chapters,
                course_title, course_id,
                output_dir, model,
            ): chapter
            for chapter in chapters
        }

        for future in as_completed(futures):
            chapter = futures[future]
            num = chapter["chapter_number"]
            title = chapter["title"]
            try:
                n, path = future.result()
                results[n] = path
                logger.info(f"  [{len(results)}/{len(chapters)}] Chapter {n} done")
                if on_chapter_done:
                    on_chapter_done(n, title, True)
            except Exception as exc:
                errors[num] = str(exc)
                logger.error(f"  Chapter {num} error: {exc}")
                if on_chapter_done:
                    on_chapter_done(num, title, False)

    if errors:
        logger.warning(f"Failed: {list(errors.keys())}")

    logger.info(f"Done: {len(results)}/{len(chapters)} chapters generated")
    return results
