"""
FastAPI server — dashboard UI, job management, async SSE progress streaming,
and static course serving.

Routes:
  GET  /                           → Dashboard
  POST /api/generate               → Start generation job, returns {job_id}
  GET  /api/progress/<job_id>      → SSE stream of progress events
  GET  /api/jobs                   → JSON list of all jobs
  GET  /api/jobs/<job_id>          → Single job
  GET  /api/courses                → JSON list of all courses
  GET  /course/<course_id>/        → Course landing page
  GET  /course/<course_id>/<path>  → Course static assets

Multi-worker note:
  Job state is in-process memory. For multiple uvicorn workers add a
  shared store (Redis, DB) and replace _jobs / _push_event / _subscribe.
"""

import asyncio
import json
import logging
import queue
import threading
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, RedirectResponse, Response, StreamingResponse
from pydantic import BaseModel

from modules.storage import FileStorage

STATIC_DIR = Path(__file__).parent.parent / "static"

logger = logging.getLogger(__name__)

# ─── Job store (in-process) ───────────────────────────────────────────────────

_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


def _new_job(url: str) -> dict:
    job = {
        "job_id":       str(uuid.uuid4()),
        "url":          url,
        "status":       "queued",
        "progress":     0,
        "current_step": "Queued",
        "logs":         [],
        "result":       None,
        "error":        None,
        "created_at":   time.time(),
        "completed_at": None,
        "_subscribers": [],   # list[queue.Queue]
    }
    with _jobs_lock:
        _jobs[job["job_id"]] = job
    return job


def _push_event(job: dict, event: dict):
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
    return {k: v for k, v in job.items() if not k.startswith("_")}


# ─── Background pipeline runner ───────────────────────────────────────────────

def _run_pipeline_thread(job: dict, storage: FileStorage, gemini_api_key: str,
                          model: str, max_workers: int, force: bool):
    from modules.pipeline import run as pipeline_run

    try:
        pipeline_run(
            youtube_url=job["url"],
            storage=storage,
            gemini_api_key=gemini_api_key,
            model=model,
            max_workers=max_workers,
            force=force,
            on_progress=lambda event: _push_event(job, event),
        )
    except Exception as exc:
        logger.exception(f"Pipeline failed for job {job['job_id']}")
        _push_event(job, {
            "type":     "error",
            "step":     "Failed",
            "message":  str(exc),
            "progress": job["progress"],
        })


# ─── Request models ───────────────────────────────────────────────────────────

class GenerateRequest(BaseModel):
    url: str
    workers: int | None = None
    force: bool = False


class AdaptiveStartRequest(BaseModel):
    topic: str


class AdaptiveNextRequest(BaseModel):
    session_id:       str
    correct:          bool
    answer:           str
    score:            int
    concepts_taught:  list[str] = []
    session_plan:     str = ""


# ─── App factory ─────────────────────────────────────────────────────────────

def create_app(
    storage: FileStorage,
    gemini_api_key: str = "",
    model: str = "gemini-2.5-pro-preview-03-25",
    max_workers: int = 4,
) -> FastAPI:

    app = FastAPI(title="LearnQuest")

    # ── Dashboard ──────────────────────────────────────────────────────────

    @app.get("/", include_in_schema=False)
    def dashboard():
        return FileResponse(STATIC_DIR / "index.html")

    # ── Generate API ───────────────────────────────────────────────────────

    @app.post("/api/generate")
    def api_generate(body: GenerateRequest):
        if not body.url.strip():
            raise HTTPException(status_code=400, detail="url is required")
        if not gemini_api_key:
            raise HTTPException(status_code=500, detail="GEMINI_API_KEY not configured")

        workers = body.workers or max_workers
        job = _new_job(body.url.strip())
        threading.Thread(
            target=_run_pipeline_thread,
            args=(job, storage, gemini_api_key, model, workers, body.force),
            daemon=True,
        ).start()

        logger.info(f"Started job {job['job_id']} for {body.url}")
        return {"job_id": job["job_id"]}

    # ── SSE progress stream ────────────────────────────────────────────────

    @app.get("/api/progress/{job_id}")
    async def api_progress(job_id: str):
        with _jobs_lock:
            job = _jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404)

        async def stream():
            q = _subscribe(job)
            loop = asyncio.get_event_loop()
            try:
                with _jobs_lock:
                    backlog = list(job["logs"])
                for event in backlog:
                    yield f"data: {json.dumps(event)}\n\n"

                if job["status"] in ("done", "error"):
                    return

                while True:
                    try:
                        event = await loop.run_in_executor(
                            None, lambda: q.get(timeout=25)
                        )
                        yield f"data: {json.dumps(event)}\n\n"
                        if event["type"] in ("done", "error"):
                            return
                    except queue.Empty:
                        yield ": keepalive\n\n"
            finally:
                _unsubscribe(job, q)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # ── Jobs API ───────────────────────────────────────────────────────────

    @app.get("/api/jobs")
    def api_jobs():
        with _jobs_lock:
            jobs = [_job_public(j) for j in _jobs.values()]
        return sorted(jobs, key=lambda j: j["created_at"], reverse=True)

    @app.get("/api/jobs/{job_id}")
    def api_job(job_id: str):
        with _jobs_lock:
            job = _jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404)
        return _job_public(job)

    # ── Adaptive Game API ──────────────────────────────────────────────────

    @app.post("/api/adaptive/start")
    async def api_adaptive_start(body: AdaptiveStartRequest):
        if not body.topic.strip():
            raise HTTPException(status_code=400, detail="topic is required")
        if not gemini_api_key:
            raise HTTPException(status_code=500, detail="GEMINI_API_KEY not configured")

        from google import genai
        from modules import adaptive_game

        client  = genai.Client(api_key=gemini_api_key)
        session = adaptive_game.create_session(body.topic.strip())

        loop = asyncio.get_event_loop()
        html = await loop.run_in_executor(
            None,
            lambda: adaptive_game.generate_challenge_html(client, session, adaptive_game.ADAPTIVE_MODEL),
        )

        return {
            "session_id":       session["session_id"],
            "challenge_number": session["challenge_number"],
            "total_challenges": adaptive_game.TOTAL_CHALLENGES,
            "difficulty":       session["current_difficulty"],
            "html":             html,
        }

    @app.post("/api/adaptive/next")
    async def api_adaptive_next(body: AdaptiveNextRequest):
        from google import genai
        from modules import adaptive_game

        session = adaptive_game.get_session(body.session_id)
        if not session:
            raise HTTPException(status_code=404, detail="session not found")

        adaptive_game.record_answer(
            session,
            body.correct,
            body.answer,
            body.score,
            concepts_taught=body.concepts_taught,
            session_plan=body.session_plan,
        )

        if session["complete"]:
            return {
                "complete":         True,
                "score":            session["score"],
                "total_correct":    session["total_correct"],
                "total_challenges": adaptive_game.TOTAL_CHALLENGES,
                "html":             None,
            }

        client = genai.Client(api_key=gemini_api_key)
        loop   = asyncio.get_event_loop()
        html   = await loop.run_in_executor(
            None,
            lambda: adaptive_game.generate_challenge_html(client, session, adaptive_game.ADAPTIVE_MODEL),
        )

        return {
            "complete":         False,
            "session_id":       session["session_id"],
            "challenge_number": session["challenge_number"],
            "total_challenges": adaptive_game.TOTAL_CHALLENGES,
            "difficulty":       session["current_difficulty"],
            "score":            session["score"],
            "total_correct":    session["total_correct"],
            "html":             html,
        }

    # ── Courses API ────────────────────────────────────────────────────────

    @app.get("/api/courses")
    def api_courses():
        return _list_courses(storage)

    # ── Course static serving ──────────────────────────────────────────────

    @app.get("/course/{course_id}")
    def course_redirect(course_id: str):
        return RedirectResponse(url=f"/course/{course_id}/", status_code=301)

    @app.get("/course/{course_id}/")
    def course_index(course_id: str):
        course_path = _find_course_path(storage, course_id)
        if not course_path:
            raise HTTPException(status_code=404)
        key = f"{course_path}/index.html"
        local = storage.local_path(key)
        if local and local.exists():
            return FileResponse(local)
        if storage.exists(key):
            return Response(storage.read_bytes(key), media_type="text/html")
        raise HTTPException(status_code=404)

    @app.get("/course/{course_id}/{filename:path}")
    def course_static(course_id: str, filename: str):
        course_path = _find_course_path(storage, course_id)
        if not course_path:
            raise HTTPException(status_code=404)
        if ".." in filename:
            raise HTTPException(status_code=403)
        key = f"{course_path}/{filename}"
        local = storage.local_path(key)
        if local:
            if not local.is_file():
                raise HTTPException(status_code=404)
            return FileResponse(local)
        if storage.exists(key):
            return Response(storage.read_bytes(key))
        raise HTTPException(status_code=404)

    return app


# ─── Storage helpers ──────────────────────────────────────────────────────────

def _list_courses(storage: FileStorage) -> list[dict]:
    courses = []
    for dir_name in storage.list_dirs():
        if dir_name.startswith("_"):
            continue
        manifest_key = f"{dir_name}/manifest.json"
        if storage.exists(manifest_key):
            try:
                courses.append(json.loads(storage.read_text(manifest_key)))
            except Exception:
                pass
    return courses


def _find_course_path(storage: FileStorage, course_id: str) -> str | None:
    """Return storage-relative dir for a course_id, or None."""
    if storage.exists(f"{course_id}/manifest.json"):
        return course_id
    for dir_name in storage.list_dirs():
        manifest_key = f"{dir_name}/manifest.json"
        if storage.exists(manifest_key):
            try:
                m = json.loads(storage.read_text(manifest_key))
                if m.get("course_id") == course_id:
                    return dir_name
            except Exception:
                pass
    return None


# ─── Entry point ─────────────────────────────────────────────────────────────

def run_server(
    storage: FileStorage,
    gemini_api_key: str = "",
    model: str = "gemini-2.5-pro-preview-03-25",
    max_workers: int = 4,
    host: str = "127.0.0.1",
    port: int = 5000,
    uvicorn_workers: int = 1,
    reload: bool = False,
):
    import uvicorn

    app = create_app(storage, gemini_api_key, model, max_workers)
    logger.info(f"LearnQuest → http://{host}:{port}  (uvicorn workers={uvicorn_workers})")
    uvicorn.run(app, host=host, port=port, workers=uvicorn_workers, reload=reload)
