"""
Flask server — dashboard UI, job management, SSE progress streaming,
and static course serving.

Routes:
  GET  /                           → Dashboard (all courses + generate form)
  POST /api/generate               → Start generation job, returns {job_id}
  GET  /api/progress/<job_id>      → SSE stream of progress events
  GET  /api/jobs                   → JSON list of all jobs
  GET  /api/courses                → JSON list of all courses
  GET  /course/<course_id>         → Course landing page
  GET  /course/<course_id>/<path>  → Course static assets
"""

import json
import logging
import os
import queue
import threading
import time
import uuid
from pathlib import Path

from flask import (
    Flask, Response, abort, jsonify,
    request, send_file, stream_with_context,
)

STATIC_DIR = Path(__file__).parent.parent / "static"

logger = logging.getLogger(__name__)

# ─── Job store ────────────────────────────────────────────────────────────────

# job_id → job dict  (access under _jobs_lock)
_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


def _new_job(url: str) -> dict:
    job = {
        "job_id":       str(uuid.uuid4()),
        "url":          url,
        "status":       "queued",   # queued | running | done | error
        "progress":     0,
        "current_step": "Queued",
        "logs":         [],
        "result":       None,
        "error":        None,
        "created_at":   time.time(),
        "completed_at": None,
        "_subscribers": [],         # list of queue.Queue objects (SSE clients)
    }
    with _jobs_lock:
        _jobs[job["job_id"]] = job
    return job


def _push_event(job: dict, event: dict):
    """Append to logs and fan-out to all SSE subscribers."""
    event.setdefault("ts", time.time())
    with _jobs_lock:
        job["logs"].append(event)
        job["progress"]     = event.get("progress", job["progress"])
        job["current_step"] = event.get("step", job["current_step"])
        if event["type"] == "done":
            job["status"]       = "done"
            job["result"]       = event
            job["completed_at"] = time.time()
        elif event["type"] == "error":
            job["status"]       = "error"
            job["error"]        = event.get("message", "Unknown error")
            job["completed_at"] = time.time()
        else:
            job["status"] = "running"
        subs = list(job["_subscribers"])

    for q in subs:
        try:
            q.put_nowait(event)
        except queue.Full:
            pass


def _subscribe(job: dict) -> queue.Queue:
    q = queue.Queue(maxsize=200)
    with _jobs_lock:
        job["_subscribers"].append(q)
    return q


def _unsubscribe(job: dict, q: queue.Queue):
    with _jobs_lock:
        try:
            job["_subscribers"].remove(q)
        except ValueError:
            pass


def _job_public(job: dict) -> dict:
    """Strip internal-only keys before sending to client."""
    return {k: v for k, v in job.items() if not k.startswith("_")}


# ─── Background runner ────────────────────────────────────────────────────────

def _run_pipeline_thread(job: dict, output_base_dir: Path, gemini_api_key: str,
                          model: str, max_workers: int, force: bool):
    from modules.pipeline import run as pipeline_run

    def on_progress(event: dict):
        _push_event(job, event)

    try:
        pipeline_run(
            youtube_url=job["url"],
            output_base_dir=output_base_dir,
            gemini_api_key=gemini_api_key,
            model=model,
            max_workers=max_workers,
            force=force,
            on_progress=on_progress,
        )
    except Exception as exc:
        logger.exception(f"Pipeline failed for job {job['job_id']}")
        _push_event(job, {
            "type":    "error",
            "step":    "Failed",
            "message": str(exc),
            "progress": job["progress"],
        })



# ─── Flask app factory ────────────────────────────────────────────────────────

def create_app(output_base_dir: Path, gemini_api_key: str = "",
               model: str = "gemini-3.1-pro-preview",
               max_workers: int = 4) -> Flask:

    app = Flask(__name__)
    app.config.update(
        OUTPUT_DIR=output_base_dir,
        GEMINI_API_KEY=gemini_api_key,
        MODEL=model,
        MAX_WORKERS=max_workers,
    )

    # ── Dashboard ──────────────────────────────────────────────────────────

    @app.route("/")
    def dashboard():
        return send_file(STATIC_DIR / "index.html")

    # ── Generate API ───────────────────────────────────────────────────────

    @app.route("/api/generate", methods=["POST"])
    def api_generate():
        data = request.get_json(force=True, silent=True) or {}
        url = (data.get("url") or "").strip()
        if not url:
            return jsonify({"error": "url is required"}), 400

        api_key = app.config["GEMINI_API_KEY"]
        if not api_key:
            return jsonify({"error": "GEMINI_API_KEY not configured on the server"}), 500

        workers = int(data.get("workers") or app.config["MAX_WORKERS"])
        force   = bool(data.get("force", False))

        job = _new_job(url)
        t = threading.Thread(
            target=_run_pipeline_thread,
            args=(job, app.config["OUTPUT_DIR"], api_key,
                  app.config["MODEL"], workers, force),
            daemon=True,
        )
        t.start()

        logger.info(f"Started job {job['job_id']} for {url}")
        return jsonify({"job_id": job["job_id"]})

    # ── SSE progress stream ────────────────────────────────────────────────

    @app.route("/api/progress/<job_id>")
    def api_progress(job_id: str):
        with _jobs_lock:
            job = _jobs.get(job_id)
        if job is None:
            abort(404)

        def stream():
            q = _subscribe(job)
            try:
                # Replay existing logs first
                with _jobs_lock:
                    backlog = list(job["logs"])
                for event in backlog:
                    yield f"data: {json.dumps(event)}\n\n"

                # If already done, close immediately
                if job["status"] in ("done", "error"):
                    return

                # Stream new events
                while True:
                    try:
                        event = q.get(timeout=25)
                        yield f"data: {json.dumps(event)}\n\n"
                        if event["type"] in ("done", "error"):
                            return
                    except queue.Empty:
                        yield ": keepalive\n\n"  # SSE comment to keep connection alive
            finally:
                _unsubscribe(job, q)

        return Response(
            stream_with_context(stream()),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    # ── Jobs API ───────────────────────────────────────────────────────────

    @app.route("/api/jobs")
    def api_jobs():
        with _jobs_lock:
            jobs = [_job_public(j) for j in _jobs.values()]
        jobs.sort(key=lambda j: j["created_at"], reverse=True)
        return jsonify(jobs)

    @app.route("/api/jobs/<job_id>")
    def api_job(job_id: str):
        with _jobs_lock:
            job = _jobs.get(job_id)
        if not job:
            abort(404)
        return jsonify(_job_public(job))

    # ── Courses API ────────────────────────────────────────────────────────

    @app.route("/api/courses")
    def api_courses():
        courses = _list_courses(app.config["OUTPUT_DIR"])
        return jsonify(courses)

    # ── Course static serving ──────────────────────────────────────────────
    # The trailing slash on the index route is critical: it makes the browser
    # resolve relative links like "chapter_01/index.html" against
    # "/course/<id>/" → "/course/<id>/chapter_01/index.html" (correct).
    # Without the slash the browser strips the last segment and gets
    # "/course/chapter_01/index.html" (404).

    @app.route("/course/<course_id>/")
    def course_index(course_id: str):
        course_dir = _find_course_dir(app.config["OUTPUT_DIR"], course_id)
        if not course_dir:
            abort(404)
        p = course_dir / "index.html"
        return send_file(p) if p.exists() else abort(404)

    @app.route("/course/<course_id>")
    def course_index_redirect(course_id: str):
        from flask import redirect
        return redirect(f"/course/{course_id}/", code=301)

    @app.route("/course/<course_id>/<path:filename>")
    def course_static(course_id: str, filename: str):
        course_dir = _find_course_dir(app.config["OUTPUT_DIR"], course_id)
        if not course_dir:
            abort(404)
        file_path = (course_dir / filename).resolve()
        # Security: must stay inside course_dir
        try:
            file_path.relative_to(course_dir.resolve())
        except ValueError:
            abort(403)
        if not file_path.is_file():
            abort(404)
        return send_file(file_path)

    return app


# ─── Helpers ─────────────────────────────────────────────────────────────────

def _list_courses(output_dir: Path) -> list[dict]:
    courses = []
    if not output_dir.exists():
        return courses
    for d in sorted(output_dir.iterdir()):
        if d.name.startswith("_"):
            continue
        mp = d / "manifest.json"
        if mp.exists():
            try:
                courses.append(json.loads(mp.read_text()))
            except Exception:
                pass
    return courses


def _find_course_dir(output_dir: Path, course_id: str) -> Path | None:
    if not output_dir.exists():
        return None
    # Direct dir name match
    direct = output_dir / course_id
    if direct.is_dir():
        return direct
    # Match by manifest course_id
    for d in output_dir.iterdir():
        mp = d / "manifest.json"
        if mp.exists():
            try:
                m = json.loads(mp.read_text())
                if m.get("course_id") == course_id:
                    return d
            except Exception:
                pass
    return None


# ─── Entry point ─────────────────────────────────────────────────────────────

def run_server(
    output_base_dir: Path,
    gemini_api_key: str = "",
    model: str = "gemini-3.1-pro-preview",
    max_workers: int = 4,
    host: str = "127.0.0.1",
    port: int = 5000,
    debug: bool = False,
):
    app = create_app(output_base_dir, gemini_api_key, model, max_workers)
    logger.info(f"LearnQuest server → http://{host}:{port}")
    app.run(host=host, port=port, debug=debug, threaded=True)
