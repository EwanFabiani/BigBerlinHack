#!/usr/bin/env python3
"""Cross-platform step-by-step Frontend setup & Git sync wizard for BigBerlinHack.

Pure Python 3 stdlib (macOS / Linux / Windows). Supports:
  python3 scripts/frontend_wizard.py                 # Interactive 5-step wizard
  python3 scripts/frontend_wizard.py --non-interactive
  python3 scripts/frontend_wizard.py --status        # Show branch & peer sync state
  python3 scripts/frontend_wizard.py --push-hook     # Called by .git/hooks/post-commit
  python3 scripts/frontend_wizard.py --watch 60      # Background auto-sync loop
"""

from __future__ import annotations

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

TARGET_BRANCH = "sync/frontend"
DEFAULT_BACKEND_BRANCH = "sync/backend"
EXPECTED_REMOTE_SUBSTR = "BigBerlinHack"

AGENT_BOOTSTRAP_PROMPT = (
    "Read `STRATEGY.md` in `BigBerlinHack/` first. You are on branch `sync/frontend` and own "
    "ONLY `frontend/`, `api/app/static/`, `brand-updating/frontend/`, and "
    "`brandit-onboarding/index.html`—never edit backend-owned files. Pull latest backend changes "
    "before major tasks (`python3 scripts/frontend_wizard.py --status`) and commit frequently "
    "(auto-push is active). Build the unified UI against the fixed ports/contracts in `STRATEGY.md`: "
    "`:8000` (Central Brand API: auth/2FA, onboarding `1–2σ` slider + Brand Board, `dimensions`, "
    "`exemplars`, change requests, verifier demo), `:8002` (`brand-updating` review queue), "
    "`:8003` (`Brandit` URL crawler + Publish)."
)


def run_git(
    repo_root: Path, *args: str, check: bool = False
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(repo_root),
        text=True,
        capture_output=True,
        check=check,
    )


def resolve_repo_root() -> Path:
    script_parent = Path(__file__).resolve().parent.parent
    res = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=str(script_parent),
        text=True,
        capture_output=True,
    )
    if res.returncode != 0 or not res.stdout.strip():
        print("[wizard] Error: must live inside the BigBerlinHack git repository.", file=sys.stderr)
        sys.exit(1)
    return Path(res.stdout.strip())


def current_branch(repo_root: Path) -> str:
    res = run_git(repo_root, "symbolic-ref", "--short", "HEAD")
    return res.stdout.strip() if res.returncode == 0 else ""


def peer_branch_for(branch: str) -> str:
    if branch == "sync/frontend":
        return "sync/backend"
    if branch == "sync/backend":
        return "sync/frontend"
    return DEFAULT_BACKEND_BRANCH


def ref_exists(repo_root: Path, ref: str) -> bool:
    return run_git(repo_root, "show-ref", "--verify", "--quiet", ref).returncode == 0


def cmd_push(repo_root: Path, *, is_hook: bool) -> int:
    branch = current_branch(repo_root)
    if not branch:
        return 0 if is_hook else 1
    res = run_git(repo_root, "push", "-u", "origin", branch)
    if res.returncode == 0:
        print(f"[git_sync] Pushed {branch} -> origin/{branch}")
        return 0
    msg = (res.stderr or res.stdout).strip().splitlines()[-1:] or ["push failed"]
    if is_hook:
        print(
            f"[git_sync] Warning: auto-push failed ({msg[0]}); commit kept locally on {branch}.",
            file=sys.stderr,
        )
        return 0
    print(f"[git_sync] Error pushing {branch}: {res.stderr.strip()}", file=sys.stderr)
    return res.returncode


def cmd_pull(repo_root: Path) -> int:
    branch = current_branch(repo_root)
    peer = peer_branch_for(branch)
    fetch = run_git(repo_root, "fetch", "origin", "--prune")
    if fetch.returncode != 0:
        print(f"[git_sync] Fetch skipped/failed: {fetch.stderr.strip()}", file=sys.stderr)
        return 1

    lock_file = repo_root / ".git" / "index.lock"

    if branch and ref_exists(repo_root, f"refs/remotes/origin/{branch}"):
        ahead_self = run_git(repo_root, "rev-list", "--count", f"HEAD..origin/{branch}")
        dirty = bool(run_git(repo_root, "status", "--porcelain").stdout.strip())
        if (
            ahead_self.returncode == 0
            and int(ahead_self.stdout.strip() or "0") > 0
            and not dirty
            and not lock_file.exists()
        ):
            run_git(repo_root, "merge", "--ff-only", f"origin/{branch}")

    if not ref_exists(repo_root, f"refs/remotes/origin/{peer}"):
        print(f"[git_sync] Peer branch origin/{peer} does not exist yet.")
        return 0

    log_res = run_git(repo_root, "log", "--oneline", f"HEAD..origin/{peer}")
    new_commits = log_res.stdout.strip()
    if not new_commits:
        print(f"[git_sync] Up to date with origin/{peer}.")
        return 0

    peer_log = repo_root / ".git" / "PEER_UPDATES.log"
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with peer_log.open("a", encoding="utf-8") as fh:
        fh.write(f"=== {ts} from origin/{peer} ===\n{new_commits}\n")

    print(f"[git_sync] New commits on origin/{peer}:\n{new_commits}")

    if lock_file.exists():
        print("[git_sync] .git/index.lock exists; skipping auto-merge this cycle.")
        return 0

    if run_git(repo_root, "status", "--porcelain").stdout.strip():
        print(f"[git_sync] Working tree dirty; fetched origin/{peer} without merging.")
        return 0

    merge_res = run_git(repo_root, "merge", "--no-edit", f"origin/{peer}")
    if merge_res.returncode == 0:
        print(f"[git_sync] Merged origin/{peer} into {branch} cleanly.")
        return 0

    run_git(repo_root, "merge", "--abort")
    print(
        f"[git_sync] Merge conflict with origin/{peer} — aborted merge. Resolve manually.",
        file=sys.stderr,
    )
    return 1


def cmd_status(repo_root: Path) -> int:
    run_git(repo_root, "fetch", "origin", "--prune")
    branch = current_branch(repo_root) or "(detached)"
    peer = peer_branch_for(branch)
    print(f"Repo:   {repo_root}")
    print(f"Branch: {branch} (peer: {peer})")
    print(run_git(repo_root, "status", "-sb").stdout.strip())

    if branch != "(detached)" and ref_exists(repo_root, f"refs/remotes/origin/{branch}"):
        lr = run_git(repo_root, "rev-list", "--left-right", "--count", f"HEAD...origin/{branch}")
        print(f"Self vs origin/{branch} (ahead/behind): {lr.stdout.strip()}")
    else:
        print(f"Self: origin/{branch} not pushed yet")

    if ref_exists(repo_root, f"refs/remotes/origin/{peer}"):
        unmerged = run_git(repo_root, "log", "-n", "5", "--oneline", f"HEAD..origin/{peer}")
        print(f"Peer unmerged commits (HEAD..origin/{peer}):")
        print(unmerged.stdout.strip() or "  (none)")
    else:
        print(f"Peer: origin/{peer} not available")

    pid_file = repo_root / ".git" / "sync_watch.pid"
    if pid_file.exists():
        print(f"Watcher PID file: {pid_file.read_text(encoding='utf-8').strip()}")
    return 0


def cmd_watch(repo_root: Path, interval: int) -> int:
    branch = current_branch(repo_root)
    peer = peer_branch_for(branch)
    print(f"[git_sync] Watching {branch} <-> {peer} every {interval}s (PID {os.getpid()})", flush=True)

    stop = False

    def _handle_sig(_signum: int, _frame: object) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, _handle_sig)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_sig)

    lock_file = repo_root / ".git" / "index.lock"
    while not stop:
        if not lock_file.exists():
            cmd_pull(repo_root)
            cur = current_branch(repo_root)
            if cur:
                if not ref_exists(repo_root, f"refs/remotes/origin/{cur}"):
                    cmd_push(repo_root, is_hook=True)
                else:
                    cnt = run_git(repo_root, "rev-list", "--count", f"origin/{cur}..HEAD")
                    if cnt.returncode == 0 and int(cnt.stdout.strip() or "0") > 0:
                        cmd_push(repo_root, is_hook=True)
        for _ in range(max(1, interval)):
            if stop:
                break
            time.sleep(1)

    print("[git_sync] Stopping watcher.", flush=True)
    return 0


def copy_to_clipboard(text: str) -> bool:
    candidates: list[list[str]] = []
    if sys.platform == "darwin" and shutil.which("pbcopy"):
        candidates.append(["pbcopy"])
    elif os.name == "nt" and shutil.which("clip"):
        candidates.append(["clip"])
    else:
        if shutil.which("wl-copy"):
            candidates.append(["wl-copy"])
        if shutil.which("xclip"):
            candidates.append(["xclip", "-selection", "clipboard"])

    for cmd in candidates:
        try:
            subprocess.run(cmd, input=text, text=True, timeout=3, check=True)
            return True
        except Exception:
            continue
    return False


def stop_existing_watcher(pid_file: Path) -> None:
    if not pid_file.exists():
        return
    try:
        old_pid = int(pid_file.read_text(encoding="utf-8").strip())
        if old_pid > 0 and old_pid != os.getpid():
            os.kill(old_pid, signal.SIGTERM)
            time.sleep(0.3)
    except Exception:
        pass


def start_watcher_daemon(repo_root: Path, interval: int = 60) -> int | None:
    git_dir = repo_root / ".git"
    pid_file = git_dir / "sync_watch.pid"
    log_file = git_dir / "sync_watch.log"
    stop_existing_watcher(pid_file)

    cmd = [sys.executable, str(Path(__file__).resolve()), "--watch", str(interval)]
    kwargs: dict[str, object] = {
        "cwd": str(repo_root),
        "stdin": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        detached = getattr(subprocess, "DETACHED_PROCESS", 0)
        new_group = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        kwargs["creationflags"] = detached | new_group
    else:
        kwargs["start_new_session"] = True

    with log_file.open("a", encoding="utf-8") as log_fh:
        kwargs["stdout"] = log_fh
        kwargs["stderr"] = log_fh
        proc = subprocess.Popen(cmd, **kwargs)  # type: ignore[arg-type]

    time.sleep(0.4)
    if proc.poll() is not None:
        return None
    pid_file.write_text(f"{proc.pid}\n", encoding="utf-8")
    return proc.pid


def install_pre_commit_hook(repo_root: Path) -> Path:
    hook_path = repo_root / ".git" / "hooks" / "pre-commit"
    hook_path.parent.mkdir(parents=True, exist_ok=True)
    hook_body = (
        "#!/usr/bin/env sh\n"
        'REPO_ROOT="$(git rev-parse --show-toplevel)"\n'
        "if command -v python3 >/dev/null 2>&1; then\n"
        '  PY="python3"\n'
        "else\n"
        '  PY="python"\n'
        "fi\n"
        'if [ -f "$REPO_ROOT/scripts/secrets_vault.py" ]; then\n'
        '  "$PY" "$REPO_ROOT/scripts/secrets_vault.py" check-staged\n'
        "fi\n"
    )
    hook_path.write_text(hook_body, encoding="utf-8")
    try:
        hook_path.chmod(0o755)
    except Exception:
        pass
    return hook_path


def install_post_commit_hook(repo_root: Path) -> Path:
    hook_path = repo_root / ".git" / "hooks" / "post-commit"
    hook_path.parent.mkdir(parents=True, exist_ok=True)
    hook_body = (
        "#!/usr/bin/env sh\n"
        'REPO_ROOT="$(git rev-parse --show-toplevel)"\n'
        "if command -v python3 >/dev/null 2>&1; then\n"
        '  PY="python3"\n'
        "else\n"
        '  PY="python"\n'
        "fi\n"
        'if [ -f "$REPO_ROOT/scripts/frontend_wizard.py" ]; then\n'
        '  "$PY" "$REPO_ROOT/scripts/frontend_wizard.py" --push-hook || true\n'
        "fi\n"
    )
    hook_path.write_text(hook_body, encoding="utf-8")
    try:
        hook_path.chmod(0o755)
    except Exception:
        pass
    return hook_path


def run_wizard(repo_root: Path, *, non_interactive: bool) -> int:
    print("\n=== BigBerlinHack Frontend Setup & Sync Wizard ===")
    print("This 5-step guide connects you to sync/frontend <-> sync/backend.\n")

    # Step 1/5: Repo & Remote check
    print("[Step 1/5] Checking repository & GitHub remote...")
    remote = run_git(repo_root, "remote", "get-url", "origin")
    remote_url = remote.stdout.strip()
    if remote.returncode != 0 or EXPECTED_REMOTE_SUBSTR not in remote_url:
        print(f"  Warning: unexpected origin URL '{remote_url}' (expected {EXPECTED_REMOTE_SUBSTR}).")
    else:
        print(f"  OK: {repo_root} -> {remote_url}")

    # Step 2/5: Safe working tree check
    print("\n[Step 2/5] Checking for uncommitted local changes...")
    dirty_lines = [
        line for line in run_git(repo_root, "status", "--porcelain").stdout.splitlines() if line.strip()
    ]
    did_stash = False
    if dirty_lines:
        print(f"  Found {len(dirty_lines)} uncommitted change(s):")
        for line in dirty_lines[:6]:
            print(f"    {line}")
        if not non_interactive:
            ans = input("  Press [Enter] to stash safely & re-apply after setup, or type 'q' to stop: ").strip().lower()
            if ans == "q":
                print("  Stopped cleanly. Commit or stash your changes, then re-run this script.")
                return 0
        stash_res = run_git(repo_root, "stash", "push", "-u", "-m", "frontend_wizard auto-stash")
        if stash_res.returncode != 0:
            print(f"  Error stashing changes: {stash_res.stderr.strip()}", file=sys.stderr)
            return 1
        did_stash = True
        print("  OK: Changes stashed safely.")
    else:
        print("  OK: Working tree is clean.")

    # Step 3/5: Git identity & sync/frontend branch setup
    print(f"\n[Step 3/5] Configuring Git identity & '{TARGET_BRANCH}' branch...")
    uname = run_git(repo_root, "config", "user.name").stdout.strip()
    uemail = run_git(repo_root, "config", "user.email").stdout.strip()
    if not uname:
        if non_interactive:
            uname = "BigBerlinFrontend"
        else:
            uname = input("  Enter your Git display name [BigBerlinFrontend]: ").strip() or "BigBerlinFrontend"
        run_git(repo_root, "config", "user.name", uname, check=True)
    if not uemail:
        if non_interactive:
            uemail = "frontend@bigberlinhack.local"
        else:
            uemail = (
                input("  Enter your Git email [frontend@bigberlinhack.local]: ").strip()
                or "frontend@bigberlinhack.local"
            )
        run_git(repo_root, "config", "user.email", uemail, check=True)
    print(f"  Git identity: {uname} <{uemail}>")

    fetch_res = run_git(repo_root, "fetch", "origin", "--prune")
    if fetch_res.returncode != 0:
        print(f"  Warning: git fetch failed ({fetch_res.stderr.strip()}). Continuing offline.")

    cur = current_branch(repo_root)
    if cur != TARGET_BRANCH:
        if ref_exists(repo_root, f"refs/heads/{TARGET_BRANCH}"):
            co = run_git(repo_root, "checkout", TARGET_BRANCH)
        elif ref_exists(repo_root, f"refs/remotes/origin/{TARGET_BRANCH}"):
            co = run_git(repo_root, "checkout", "-b", TARGET_BRANCH, f"origin/{TARGET_BRANCH}")
        elif ref_exists(repo_root, f"refs/remotes/origin/{DEFAULT_BACKEND_BRANCH}"):
            co = run_git(repo_root, "checkout", "-b", TARGET_BRANCH, f"origin/{DEFAULT_BACKEND_BRANCH}")
        else:
            co = run_git(repo_root, "checkout", "-b", TARGET_BRANCH)
        if co.returncode != 0:
            print(f"  Error switching to {TARGET_BRANCH}: {co.stderr.strip()}", file=sys.stderr)
            return 1

    if ref_exists(repo_root, f"refs/remotes/origin/{DEFAULT_BACKEND_BRANCH}"):
        ahead_be = run_git(repo_root, "log", "--oneline", f"HEAD..origin/{DEFAULT_BACKEND_BRANCH}").stdout.strip()
        if ahead_be:
            merge_be = run_git(repo_root, "merge", "--no-edit", f"origin/{DEFAULT_BACKEND_BRANCH}")
            if merge_be.returncode != 0:
                run_git(repo_root, "merge", "--abort")
                print("  Warning: merge conflict pulling origin/sync/backend; resolve manually.")

    push_res = run_git(repo_root, "push", "-u", "origin", TARGET_BRANCH)
    if push_res.returncode == 0:
        print(f"  OK: '{TARGET_BRANCH}' synced & pushed to origin/{TARGET_BRANCH}.")
    else:
        print(
            f"  Warning: Could not push origin/{TARGET_BRANCH} yet ({push_res.stderr.strip()}).\n"
            "  Run `git push -u origin sync/frontend` after signing into GitHub."
        )

    if did_stash:
        pop_res = run_git(repo_root, "stash", "pop")
        if pop_res.returncode == 0:
            print("  OK: Re-applied your stashed local changes.")
        else:
            print("  Note: Stash preserved (run `git stash list` / `git stash pop` manually).")

    # Step 4/5: Auto-push hook, pre-commit secret guard & background watcher
    print("\n[Step 4/5] Enabling pre-commit secret guard, post-commit auto-push & 60s sync watcher...")
    pre_hook_path = install_pre_commit_hook(repo_root)
    print(f"  OK: Secret guard hook installed at {pre_hook_path}")
    hook_path = install_post_commit_hook(repo_root)
    print(f"  OK: Hook installed at {hook_path}")
    watcher_pid = start_watcher_daemon(repo_root, interval=60)
    if watcher_pid is not None:
        print(f"  OK: Background sync watcher running (PID {watcher_pid}, log: .git/sync_watch.log)")
    else:
        print(
            "  Warning: Background watcher could not stay alive. "
            "Run `python3 scripts/frontend_wizard.py --watch 60` in a separate terminal."
        )

    enc_bundle = repo_root / ".secrets.enc"
    if not non_interactive and enc_bundle.is_file():
        try:
            api_dir = repo_root / "api"
            if str(api_dir) not in sys.path:
                sys.path.insert(0, str(api_dir))
            from app.secret_loader import read_vault_secrets

            if not read_vault_secrets():
                ans = input(
                    "\n  Found encrypted team secrets (.secrets.enc). Unlock into your OS vault now? [y/N]: "
                ).strip().lower()
                if ans in ("y", "yes"):
                    subprocess.run(
                        [sys.executable, str(repo_root / "scripts" / "secrets_vault.py"), "unlock"],
                        cwd=str(repo_root),
                    )
                else:
                    print("  OK: Continuing in instant sandbox fallback mode (unlock later via `python scripts/secrets_vault.py unlock`).")
        except Exception:
            pass

    # Step 5/5: Handoff
    print("\n[Step 5/5] Ready to build! Here is your contract:")
    print("  • You OWN: frontend/, api/app/static/, brand-updating/frontend/, brandit-onboarding/index.html")
    print("  • NEVER edit: api/app/*.py, brandpipe/, mcp_server/, brand-updating/backend/, scripts/")
    print("  • Backend ports: :8000 (Central API), :8001 (MCP), :8002 (Updating), :8003 (Brandit)")
    print("  • Full strategy: STRATEGY.md\n")

    copied = copy_to_clipboard(AGENT_BOOTSTRAP_PROMPT)
    print("--- COPY-PASTE THIS PROMPT INTO YOUR AI AGENT ---")
    print(AGENT_BOOTSTRAP_PROMPT)
    print("-------------------------------------------------")
    if copied:
        print("OK: Prompt already copied to your clipboard — just press Cmd+V / Ctrl+V!\n")
    else:
        print("Copy the prompt block above and paste it into your AI agent.\n")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="BigBerlinHack Frontend Setup & Git Sync Wizard")
    parser.add_argument("--non-interactive", action="store_true", help="Run setup without prompts")
    parser.add_argument("--status", action="store_true", help="Print branch & peer sync status")
    parser.add_argument("--push-hook", action="store_true", help="Auto-push hook handler")
    parser.add_argument("--watch", type=int, nargs="?", const=60, metavar="SEC", help="Run sync loop")
    args = parser.parse_args()

    repo_root = resolve_repo_root()
    if args.status:
        return cmd_status(repo_root)
    if args.push_hook:
        return cmd_push(repo_root, is_hook=True)
    if args.watch is not None:
        return cmd_watch(repo_root, max(10, args.watch))
    return run_wizard(repo_root, non_interactive=args.non_interactive)


if __name__ == "__main__":
    raise SystemExit(main())
