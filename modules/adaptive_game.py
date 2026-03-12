"""
Adaptive game session management and on-the-fly challenge generation with Gemini.

Architecture:
  - Challenge 1 is always a "diagnostic" that gauges existing knowledge and
    sends back a session_plan + initial difficulty assessment.
  - Subsequent challenges use a rolling session context: concepts mastered,
    concepts the learner is struggling with, and a coverage summary.
  - Difficulty adjusts automatically: 2 correct → harder, 2 wrong → easier.
  - Each generated challenge reports back concepts_taught so the session
    context stays accurate without an extra Gemini summarizer call.
"""

import logging
import random
import threading
import uuid

from google.genai import types

logger = logging.getLogger(__name__)

# ─── Constants ────────────────────────────────────────────────────────────────

TOTAL_CHALLENGES = 10
ADAPTIVE_MODEL   = "gemini-3-flash-preview"

DIFFICULTIES = ["easy", "medium", "hard"]

# Challenge type rotation — Gemini picks the best; we suggest variety.
# diagnostic and boss_battle are auto-inserted by _pick_challenge_type().
CHALLENGE_TYPES = [
    "mini_lesson",
    "flashcard",
    "multiple_choice",
    "fill_blank",
    "true_false",
    "matching",
    "ordering",
    "speed_round",
    "memory_match",
    "code_trace",
    "spot_the_error",
    "word_scramble",
    "story_branch",
    "type_it",
    "elimination",
]

# ─── Session store ────────────────────────────────────────────────────────────

_sessions: dict[str, dict] = {}
_sessions_lock = threading.Lock()


def create_session(topic: str) -> dict:
    session = {
        "session_id":          str(uuid.uuid4()),
        "topic":               topic,
        "challenge_number":    0,
        "challenges":          [],
        "score":               0,
        "total_correct":       0,
        "streak":              0,
        "current_difficulty":  "medium",
        "complete":            False,
        # ── Session context (built up over time) ──
        "session_plan":        "",          # set by diagnostic (challenge 1)
        "concepts_mastered":   [],          # confirmed understood
        "concepts_struggling": [],          # got wrong, need revisiting
        "coverage_log":        [],          # (challenge_num, concept) tuples
        "_pending":            None,
    }
    with _sessions_lock:
        _sessions[session["session_id"]] = session
    return session


def get_session(session_id: str) -> dict | None:
    with _sessions_lock:
        return _sessions.get(session_id)


# ─── Adaptive difficulty ───────────────────────────────────────────────────────

def _adjust_difficulty(session: dict) -> str:
    challenges = session["challenges"]
    if len(challenges) < 2:
        return session["current_difficulty"]

    last_two = [c["correct"] for c in challenges[-2:]]
    idx = DIFFICULTIES.index(session["current_difficulty"])

    if all(last_two):        # 2 correct in a row → harder
        return DIFFICULTIES[min(idx + 1, len(DIFFICULTIES) - 1)]
    elif not any(last_two):  # 2 wrong in a row → easier
        return DIFFICULTIES[max(idx - 1, 0)]
    return session["current_difficulty"]


# ─── Session context builders ─────────────────────────────────────────────────

def _performance_summary(session: dict) -> str:
    if not session["challenges"]:
        return "First interaction — no history yet."
    total   = len(session["challenges"])
    correct = session["total_correct"]
    pct     = round(correct / total * 100)
    return (
        f"{correct}/{total} correct ({pct}%). "
        f"Streak: {session['streak']}. "
        f"Current difficulty: {session['current_difficulty']}."
    )


def _coverage_summary(session: dict) -> str:
    """Compact deduplicated list of what has been taught so far."""
    if not session["coverage_log"]:
        return "Nothing covered yet."
    # Deduplicate while preserving order
    seen = set()
    items = []
    for _, concept in session["coverage_log"]:
        if concept.lower() not in seen:
            seen.add(concept.lower())
            items.append(concept)
    return " | ".join(items) if items else "Nothing covered yet."


def _pick_challenge_type(session: dict) -> str:
    """Suggest a type, avoiding recent repeats. Challenge 1 is always diagnostic."""
    if session["challenge_number"] == 0:
        return "diagnostic"
    n = session["challenge_number"] + 1   # the upcoming challenge number
    if n >= TOTAL_CHALLENGES - 1:         # last 2 → boss battle
        return "boss_battle"
    used_recent = [c["type"] for c in session["challenges"][-2:]]
    available   = [t for t in CHALLENGE_TYPES if t not in used_recent]
    return random.choice(available or CHALLENGE_TYPES)


# ─── Challenge generation ─────────────────────────────────────────────────────

def generate_challenge_html(client, session: dict, model: str) -> str:
    """Generate the next interactive teaching challenge for a session."""
    from modules.prompts import render

    new_number     = session["challenge_number"] + 1
    difficulty     = _adjust_difficulty(session)
    session["current_difficulty"] = difficulty
    challenge_type = _pick_challenge_type(session)

    mastered   = session["concepts_mastered"]
    struggling = session["concepts_struggling"]

    prompt = render(
        "adaptive_challenge",
        topic              = session["topic"],
        challenge_number   = new_number,
        total_challenges   = TOTAL_CHALLENGES,
        difficulty         = difficulty,
        challenge_type     = challenge_type,
        session_plan       = session["session_plan"] or "Not yet determined — this IS the diagnostic.",
        concepts_mastered  = ", ".join(mastered) if mastered else "None yet.",
        concepts_struggling= ", ".join(struggling) if struggling else "None yet.",
        coverage_summary   = _coverage_summary(session),
        performance_summary= _performance_summary(session),
    )

    logger.info(
        f"Generating challenge {new_number}/{TOTAL_CHALLENGES} "
        f"({difficulty}/{challenge_type}) for session {session['session_id'][:8]}"
    )

    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0.9,
            max_output_tokens=8192,
        ),
    )

    html = response.text.strip()
    # Strip markdown code fences if present
    if html.startswith("```"):
        lines = html.split("\n", 1)
        html  = lines[1] if len(lines) > 1 else ""
        if html.endswith("```"):
            html = html[:-3]
        html = html.strip()

    session["challenge_number"] = new_number
    session["_pending"] = {
        "challenge_number": new_number,
        "type":             challenge_type,
        "difficulty":       difficulty,
        "correct":          None,
        "answer":           None,
        "score":            0,
        "concepts_taught":  [],
    }

    return html


# ─── Answer recording ─────────────────────────────────────────────────────────

def record_answer(
    session: dict,
    correct: bool,
    answer: str,
    score: int,
    concepts_taught: list[str] | None = None,
    session_plan: str | None = None,
):
    """Commit the pending challenge result and update session context."""
    pending = session.get("_pending")
    if not pending:
        return

    concepts_taught = concepts_taught or []

    pending["correct"]         = correct
    pending["answer"]          = answer
    pending["score"]           = score
    pending["concepts_taught"] = concepts_taught

    session["challenges"].append(pending)
    session["_pending"] = None
    session["score"]   += score

    if correct:
        session["total_correct"] += 1
        session["streak"]        += 1
        # Move newly-taught concepts to mastered
        for c in concepts_taught:
            if c and c not in session["concepts_mastered"]:
                session["concepts_mastered"].append(c)
            # Remove from struggling if they nailed it
            if c in session["concepts_struggling"]:
                session["concepts_struggling"].remove(c)
    else:
        session["streak"] = 0
        # Track what they struggled with
        for c in concepts_taught:
            if c and c not in session["concepts_struggling"]:
                session["concepts_struggling"].append(c)

    # Log coverage regardless of correctness
    num = pending["challenge_number"]
    for c in concepts_taught:
        if c:
            session["coverage_log"].append((num, c))

    # Store the session plan from the diagnostic
    if session_plan and not session["session_plan"]:
        session["session_plan"] = session_plan

    if session["challenge_number"] >= TOTAL_CHALLENGES:
        session["complete"] = True
