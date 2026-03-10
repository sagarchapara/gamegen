"""
Chapter Manager: defines the interface connecting all chapters.
Builds the course manifest JSON and the landing index.html.
"""

import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# Emoji per chapter type
TYPE_EMOJI = {
    "Hook": "🎣",
    "Explore": "🔍",
    "Guided Concept": "📖",
    "Practice Puzzle": "🧩",
    "Simulation": "🎮",
    "Skill Drill": "⚡",
    "Build / Explain": "🔨",
    "Boss Battle": "⚔️",
    "Reflection": "🌟",
}

TYPE_COLOR = {
    "Hook": "#FF6B6B",
    "Explore": "#4ECDC4",
    "Guided Concept": "#45B7D1",
    "Practice Puzzle": "#96CEB4",
    "Simulation": "#FFEAA7",
    "Skill Drill": "#DDA0DD",
    "Build / Explain": "#98D8C8",
    "Boss Battle": "#FF7675",
    "Reflection": "#A8E6CF",
}

INDEX_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{course_title} — Interactive Course</title>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800;900&display=swap" rel="stylesheet" />
  <style>
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}

    :root {{
      --primary: #6C63FF;
      --secondary: #FF6584;
      --accent: #43E97B;
      --dark: #0F0F1A;
      --card: #1A1A2E;
      --card2: #16213E;
      --border: rgba(108,99,255,0.2);
      --text: #E8E8FF;
      --muted: #8888AA;
    }}

    body {{
      font-family: 'Inter', sans-serif;
      background: var(--dark);
      color: var(--text);
      min-height: 100vh;
      overflow-x: hidden;
    }}

    /* Animated background */
    body::before {{
      content: '';
      position: fixed;
      inset: 0;
      background:
        radial-gradient(ellipse at 20% 20%, rgba(108,99,255,0.12) 0%, transparent 60%),
        radial-gradient(ellipse at 80% 80%, rgba(255,101,132,0.08) 0%, transparent 60%);
      pointer-events: none;
    }}

    /* Header */
    .hero {{
      text-align: center;
      padding: 80px 24px 48px;
      position: relative;
    }}

    .hero-badge {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      background: rgba(108,99,255,0.15);
      border: 1px solid var(--border);
      border-radius: 100px;
      padding: 6px 16px;
      font-size: 12px;
      font-weight: 600;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: var(--primary);
      margin-bottom: 24px;
    }}

    .hero h1 {{
      font-size: clamp(2rem, 5vw, 3.5rem);
      font-weight: 900;
      line-height: 1.1;
      background: linear-gradient(135deg, #fff 0%, var(--primary) 50%, var(--secondary) 100%);
      -webkit-background-clip: text;
      -webkit-text-fill-color: transparent;
      background-clip: text;
      margin-bottom: 16px;
    }}

    .hero-meta {{
      display: flex;
      justify-content: center;
      gap: 24px;
      flex-wrap: wrap;
      color: var(--muted);
      font-size: 14px;
      margin-bottom: 32px;
    }}

    .hero-meta span {{
      display: flex;
      align-items: center;
      gap: 6px;
    }}

    .progress-bar-wrap {{
      max-width: 480px;
      margin: 0 auto;
      background: rgba(255,255,255,0.05);
      border-radius: 100px;
      height: 8px;
      overflow: hidden;
    }}

    .progress-bar-fill {{
      height: 100%;
      background: linear-gradient(90deg, var(--primary), var(--secondary));
      border-radius: 100px;
      transition: width 1s ease;
      width: 0%;
    }}

    .progress-label {{
      font-size: 12px;
      color: var(--muted);
      margin-top: 8px;
      text-align: center;
    }}

    /* Chapters grid */
    .chapters-section {{
      max-width: 900px;
      margin: 0 auto;
      padding: 0 24px 80px;
    }}

    .section-title {{
      font-size: 14px;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.1em;
      color: var(--muted);
      margin-bottom: 24px;
      display: flex;
      align-items: center;
      gap: 12px;
    }}

    .section-title::after {{
      content: '';
      flex: 1;
      height: 1px;
      background: var(--border);
    }}

    .chapters-list {{
      display: flex;
      flex-direction: column;
      gap: 12px;
    }}

    .chapter-card {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 20px 24px;
      display: grid;
      grid-template-columns: 48px 1fr auto;
      gap: 16px;
      align-items: center;
      text-decoration: none;
      color: inherit;
      transition: all 0.2s ease;
      position: relative;
      overflow: hidden;
      cursor: pointer;
    }}

    .chapter-card::before {{
      content: '';
      position: absolute;
      left: 0;
      top: 0;
      bottom: 0;
      width: 3px;
      background: var(--type-color, var(--primary));
      border-radius: 3px 0 0 3px;
    }}

    .chapter-card:hover {{
      border-color: var(--type-color, var(--primary));
      transform: translateX(4px);
      box-shadow: -4px 0 20px rgba(108,99,255,0.15);
    }}

    .chapter-card.completed {{
      opacity: 0.85;
    }}

    .chapter-card.completed::after {{
      content: '✓';
      position: absolute;
      top: 12px;
      right: 16px;
      width: 20px;
      height: 20px;
      border-radius: 50%;
      background: var(--accent);
      color: #000;
      font-size: 11px;
      font-weight: 800;
      display: flex;
      align-items: center;
      justify-content: center;
    }}

    .chapter-number {{
      width: 48px;
      height: 48px;
      border-radius: 12px;
      background: rgba(108,99,255,0.1);
      border: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 18px;
      font-weight: 800;
      color: var(--type-color, var(--primary));
      flex-shrink: 0;
    }}

    .chapter-info {{ min-width: 0; }}

    .chapter-type-badge {{
      display: inline-flex;
      align-items: center;
      gap: 4px;
      font-size: 10px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      color: var(--type-color, var(--primary));
      background: rgba(108,99,255,0.1);
      padding: 2px 8px;
      border-radius: 100px;
      margin-bottom: 6px;
    }}

    .chapter-title {{
      font-size: 16px;
      font-weight: 700;
      margin-bottom: 4px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }}

    .chapter-objective {{
      font-size: 12px;
      color: var(--muted);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }}

    .chapter-duration {{
      font-size: 12px;
      color: var(--muted);
      white-space: nowrap;
      flex-shrink: 0;
    }}

    .start-btn {{
      display: inline-flex;
      align-items: center;
      gap: 10px;
      background: linear-gradient(135deg, var(--primary), var(--secondary));
      color: #fff;
      font-size: 16px;
      font-weight: 700;
      padding: 16px 40px;
      border-radius: 100px;
      text-decoration: none;
      transition: all 0.2s;
      margin-top: 40px;
      border: none;
      cursor: pointer;
    }}

    .start-btn:hover {{
      transform: translateY(-2px);
      box-shadow: 0 12px 40px rgba(108,99,255,0.4);
    }}

    .hero-cta {{
      text-align: center;
    }}

    /* Stats row */
    .stats-row {{
      display: flex;
      justify-content: center;
      gap: 32px;
      flex-wrap: wrap;
      margin: 40px 0;
      padding: 24px;
      background: var(--card);
      border-radius: 20px;
      border: 1px solid var(--border);
      max-width: 600px;
      margin-left: auto;
      margin-right: auto;
    }}

    .stat {{
      text-align: center;
    }}

    .stat-value {{
      font-size: 28px;
      font-weight: 900;
      background: linear-gradient(135deg, var(--primary), var(--secondary));
      -webkit-background-clip: text;
      -webkit-text-fill-color: transparent;
      background-clip: text;
    }}

    .stat-label {{
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      color: var(--muted);
      margin-top: 4px;
    }}

    @media (max-width: 600px) {{
      .chapter-card {{ grid-template-columns: 40px 1fr; }}
      .chapter-duration {{ display: none; }}
    }}
  </style>
</head>
<body>

<div class="hero">
  <div class="hero-badge">🎓 Interactive Course</div>
  <h1>{course_title}</h1>
  <div class="hero-meta">
    <span>📺 {channel}</span>
    <span>📚 {chapter_count} Chapters</span>
    <span>⏱️ ~{total_minutes} min</span>
  </div>
  <div class="progress-bar-wrap">
    <div class="progress-bar-fill" id="progressFill"></div>
  </div>
  <p class="progress-label" id="progressLabel">Loading progress...</p>
</div>

<div class="chapters-section">
  <p class="section-title">Learning Journey</p>

  <div class="chapters-list">
{chapter_cards}
  </div>

  <div class="hero-cta">
    <a href="{first_chapter_link}" class="start-btn">
      🚀 Start Learning
    </a>
  </div>
</div>

<script>
  const COURSE_ID = '{course_id}';
  const TOTAL_CHAPTERS = {chapter_count};

  function getProgress() {{
    const key = `course_${{COURSE_ID}}_progress`;
    try {{
      return JSON.parse(localStorage.getItem(key) || '[]');
    }} catch {{ return []; }}
  }}

  function updateProgressUI() {{
    const completed = getProgress();
    const count = completed.length;
    const pct = TOTAL_CHAPTERS > 0 ? Math.round((count / TOTAL_CHAPTERS) * 100) : 0;

    document.getElementById('progressFill').style.width = pct + '%';
    document.getElementById('progressLabel').textContent =
      count === 0 ? 'Not started yet — begin your journey!' :
      count === TOTAL_CHAPTERS ? '🎉 Course Complete! Amazing work!' :
      `${{count}} of ${{TOTAL_CHAPTERS}} chapters completed (${{pct}}%)`;

    // Mark completed cards
    completed.forEach(num => {{
      const card = document.querySelector(`[data-chapter="${{num}}"]`);
      if (card) card.classList.add('completed');
    }});
  }}

  updateProgressUI();
</script>

</body>
</html>"""


CHAPTER_CARD_TEMPLATE = """    <a href="{link}" class="chapter-card" data-chapter="{num}" style="--type-color: {color}">
      <div class="chapter-number">{num}</div>
      <div class="chapter-info">
        <div class="chapter-type-badge">{emoji} {type}</div>
        <div class="chapter-title">{title}</div>
        <div class="chapter-objective">{objective}</div>
      </div>
      <div class="chapter-duration">~{duration}m</div>
    </a>"""


def build_manifest(
    metadata: dict,
    chapters: list[dict],
    html_paths: dict[int, Path],
    output_dir: Path,
) -> dict:
    """Build and save the course manifest JSON."""
    manifest = {
        "course_id": metadata.get("video_id", "unknown"),
        "title": metadata.get("title", "Untitled Course"),
        "channel": metadata.get("channel", ""),
        "thumbnail": metadata.get("thumbnail", ""),
        "video_id": metadata.get("video_id", ""),
        "total_chapters": len(chapters),
        "total_minutes": sum(c.get("estimated_duration_minutes", 3) for c in chapters),
        "chapters": [
            {
                "chapter_number": c["chapter_number"],
                "title": c["title"],
                "type": c["type"],
                "learning_objective": c.get("learning_objective", ""),
                "key_concepts": c.get("key_concepts", []),
                "estimated_duration_minutes": c.get("estimated_duration_minutes", 3),
                "html_path": str(html_paths.get(c["chapter_number"], "").relative_to(output_dir))
                if html_paths.get(c["chapter_number"])
                else None,
            }
            for c in chapters
        ],
    }

    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    logger.info(f"Manifest saved: {manifest_path}")
    return manifest


def build_index_html(
    metadata: dict,
    chapters: list[dict],
    html_paths: dict[int, Path],
    output_dir: Path,
) -> Path:
    """Build the course landing page index.html."""
    course_title = metadata.get("title", "Untitled Course")
    channel = metadata.get("channel", "")
    course_id = metadata.get("video_id", "course")
    chapter_count = len(chapters)
    total_minutes = sum(c.get("estimated_duration_minutes", 3) for c in chapters)

    # Build chapter cards HTML
    cards_html_parts = []
    for chapter in chapters:
        num = chapter["chapter_number"]
        ch_type = chapter.get("type", "Guided Concept")
        link = f"chapter_{num:02d}/index.html"
        color = TYPE_COLOR.get(ch_type, "#6C63FF")
        emoji = TYPE_EMOJI.get(ch_type, "📚")

        cards_html_parts.append(
            CHAPTER_CARD_TEMPLATE.format(
                link=link,
                num=num,
                color=color,
                emoji=emoji,
                type=ch_type,
                title=chapter.get("title", f"Chapter {num}"),
                objective=chapter.get("learning_objective", ""),
                duration=chapter.get("estimated_duration_minutes", 3),
            )
        )

    chapter_cards = "\n".join(cards_html_parts)
    first_chapter_link = f"chapter_01/index.html" if chapters else "#"

    html = INDEX_HTML_TEMPLATE.format(
        course_title=course_title,
        channel=channel,
        chapter_count=chapter_count,
        total_minutes=total_minutes,
        chapter_cards=chapter_cards,
        first_chapter_link=first_chapter_link,
        course_id=course_id,
    )

    index_path = output_dir / "index.html"
    index_path.write_text(html, encoding="utf-8")
    logger.info(f"Index HTML saved: {index_path}")
    return index_path


def assemble_course(
    metadata: dict,
    chapters: list[dict],
    html_paths: dict[int, Path],
    output_dir: Path,
) -> dict:
    """
    Full assembly: build manifest + index page.
    Returns summary dict with all paths.
    """
    logger.info("Assembling course...")

    manifest = build_manifest(metadata, chapters, html_paths, output_dir)
    index_path = build_index_html(metadata, chapters, html_paths, output_dir)

    summary = {
        "course_title": metadata.get("title", "Untitled"),
        "output_dir": str(output_dir),
        "index_html": str(index_path),
        "manifest": str(output_dir / "manifest.json"),
        "total_chapters": len(chapters),
        "chapters_generated": len(html_paths),
        "chapter_paths": {
            num: str(path) for num, path in sorted(html_paths.items())
        },
    }

    logger.info(f"Course assembled at: {output_dir}")
    logger.info(f"  Index: {index_path}")
    logger.info(f"  Chapters: {len(html_paths)}/{len(chapters)}")

    return summary
