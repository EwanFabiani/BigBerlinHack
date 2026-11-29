#!/usr/bin/env python3
"""Single-command launcher & CLI raw-doc dumper for the Gradium Voice Onboarding Preview."""

from __future__ import annotations

import argparse
import os
import sys
import threading
import webbrowser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
API_DIR = REPO_ROOT / "api"
ENV_FILE = REPO_ROOT / ".env"


def _load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _configure_preview_env(*, default_root: bool = False) -> None:
    _load_env_file(ENV_FILE)
    if str(API_DIR) not in sys.path:
        sys.path.insert(0, str(API_DIR))
    try:
        from app.secret_loader import inject_os_vault_secrets

        inject_os_vault_secrets()
    except Exception:
        pass
    db_url = os.environ.get("DATABASE_URL", "").strip()
    if not db_url or "@db:" in db_url:
        sqlite_path = API_DIR / ".preview_voice.db"
        os.environ["DATABASE_URL"] = f"sqlite:///{sqlite_path}"
    existing_pp = os.environ.get("PYTHONPATH", "").strip()
    if str(API_DIR) not in existing_pp.split(os.pathsep):
        os.environ["PYTHONPATH"] = (
            f"{API_DIR}{os.pathsep}{existing_pp}" if existing_pp else str(API_DIR)
        )
    if default_root:
        os.environ.setdefault("VOICE_PREVIEW_DEFAULT_ROOT", "1")


def _dump_latest_raw_doc() -> int:
    if str(API_DIR) not in sys.path:
        sys.path.insert(0, str(API_DIR))
    from app.config import get_settings
    from app.gradium_voice import resolve_voice_runs_dir

    get_settings.cache_clear()
    runs_dir = resolve_voice_runs_dir(get_settings())
    latest_marker = runs_dir / "latest_session.txt"
    if not latest_marker.is_file():
        print(f"No voice onboarding sessions written yet in: {runs_dir}")
        return 1

    session_id = latest_marker.read_text(encoding="utf-8").strip()
    session_dir = runs_dir / session_id
    md_path = session_dir / "00_interview_raw.md"
    json_path = session_dir / "00_interview_raw.json"
    print(f"Latest Session: {session_id}")
    print(f"Markdown Doc:   {md_path}")
    print(f"JSON Artifact:  {json_path}")
    print("-" * 72)
    if md_path.is_file():
        print(md_path.read_text(encoding="utf-8"))
        return 0
    if json_path.is_file():
        print(json_path.read_text(encoding="utf-8"))
        return 0
    print("Session directory exists, but raw docs have not been written yet.")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Launch Gradium Onboarding Interview Preview or dump the latest raw doc."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")
    parser.add_argument(
        "--open",
        action="store_true",
        help="Automatically open the preview URL in your browser.",
    )
    parser.add_argument(
        "--dump-latest",
        action="store_true",
        help="Print the latest session's 00_interview_raw.md and file paths, then exit.",
    )
    args = parser.parse_args()

    _configure_preview_env(default_root=not args.dump_latest)
    if args.dump_latest:
        return _dump_latest_raw_doc()

    if str(API_DIR) not in sys.path:
        sys.path.insert(0, str(API_DIR))

    from app.config import get_settings

    get_settings.cache_clear()
    settings = get_settings()
    url = f"http://{args.host}:{args.port}/preview/voice"

    print("=" * 72)
    print("  Gradium Voice Onboarding Preview")
    print(f"  Preview URL:   {url}")
    print(f"  Database:      {settings.database_url}")
    print(f"  Gradium Live:  {'YES (API key loaded)' if settings.gradium_api_key.strip() else 'NO (offline WAV chime fallback)'}")
    print("  Pre-End Shortcuts:")
    print("    - Browser:   Cmd+. (macOS) / Ctrl+. (Win/Linux), or type /end + Enter")
    print("    - Terminal:  BigBerlinHack/.venv/bin/python BigBerlinHack/scripts/preview_voice_onboarding.py --dump-latest")
    print("=" * 72)

    if args.open:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()

    import uvicorn

    os.chdir(str(API_DIR))
    uvicorn.run(
        "app.main:app",
        app_dir=str(API_DIR),
        host=args.host,
        port=args.port,
        reload=True,
        reload_dirs=[str(API_DIR / "app")],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
