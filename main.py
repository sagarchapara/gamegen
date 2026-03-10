#!/usr/bin/env python3
"""
LearnQuest — Interactive Gamified Course Generator
===================================================
Turns any YouTube video into an interactive, gamified learning experience.

Usage:
  python main.py <youtube_url>              # Generate course (CLI)
  python main.py <youtube_url> --serve      # Generate + start dashboard
  python main.py --serve                    # Dashboard only (use UI to generate)
  python main.py --serve --port 8080        # Custom port

Environment:
  GEMINI_API_KEY  — required for generation
"""

import argparse
import logging
import os
import sys
import webbrowser
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(name)s  %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("learnquest")

BASE_DIR   = Path(__file__).parent
OUTPUT_DIR = BASE_DIR / "output"


def get_api_key() -> str:
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        logger.error("GEMINI_API_KEY is not set. Add it to .env or your environment.")
        sys.exit(1)
    return key


def make_storage():
    from modules.storage import LocalFileStorage
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    return LocalFileStorage(OUTPUT_DIR)


def cli_generate(args):
    """Run the pipeline directly from the CLI with a live console progress log."""
    from modules.pipeline import run as pipeline_run

    def on_progress(event: dict):
        icon = {"step": "→", "done": "✓", "error": "✗",
                "chapter_done": "  ✓", "chapter_fail": "  ✗"}.get(event["type"], " ")
        pct = event.get("progress", 0)
        msg = event.get("message", "")
        step = event.get("step", "")
        print(f"  [{pct:3d}%] {icon} {step}: {msg}")

    print("\n" + "═" * 64)
    print("  LearnQuest — Interactive Course Generator")
    print("═" * 64)

    summary = pipeline_run(
        youtube_url=args.url,
        storage=make_storage(),
        gemini_api_key=get_api_key(),
        model=args.model,
        max_workers=args.workers,
        force=args.force,
        on_progress=on_progress,
    )

    index = Path(summary.get("index_html", summary.get("output_dir", "")))
    print(f"\n  Open: file://{index.absolute()}\n")

    if args.open_browser and not args.serve:
        webbrowser.open(f"file://{index.absolute()}")


def cli_serve(args):
    from modules.server import run_server

    url = f"http://{args.host}:{args.port}"
    print(f"\n  LearnQuest dashboard → {url}\n")

    if args.open_browser:
        webbrowser.open(url)

    run_server(
        storage=make_storage(),
        gemini_api_key=os.environ.get("GEMINI_API_KEY", ""),
        model=args.model,
        max_workers=args.workers,
        host=args.host,
        port=args.port,
        uvicorn_workers=args.uvicorn_workers,
    )


def parse_args():
    p = argparse.ArgumentParser(
        description="LearnQuest — Gamified course generator",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("url",       nargs="?",            help="YouTube URL to process")
    p.add_argument("--serve",   action="store_true",  help="Start the web dashboard")
    p.add_argument("--port",    type=int, default=5000)
    p.add_argument("--host",    default="127.0.0.1")
    p.add_argument("--workers",         type=int, default=4,  help="Parallel HTML generation workers")
    p.add_argument("--uvicorn-workers", type=int, default=1,  dest="uvicorn_workers", help="Uvicorn server worker processes")
    p.add_argument("--model",           default="gemini-2.5-pro-preview-03-25")
    p.add_argument("--force",           action="store_true",  help="Re-generate even if cached")
    p.add_argument("--open",            action="store_true",  dest="open_browser")
    return p.parse_args()


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    args = parse_args()

    if args.url:
        cli_generate(args)

    if args.serve or not args.url:
        cli_serve(args)


if __name__ == "__main__":
    main()
