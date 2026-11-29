#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(git -C "$SCRIPT_DIR/.." rev-parse --show-toplevel)"
cd "$REPO_ROOT"

CMD="${1:-status}"
shift || true

CUR_BRANCH="$(git symbolic-ref --short HEAD 2>/dev/null || true)"
if [ -z "$CUR_BRANCH" ]; then
  echo "[git_sync] Error: detached HEAD; run scripts/setup_sync.sh <backend|frontend> first." >&2
  exit 1
fi

default_peer_for() {
  case "$1" in
    sync/backend) echo "sync/frontend" ;;
    sync/frontend) echo "sync/backend" ;;
    *) echo "" ;;
  esac
}

PEER_BRANCH="${PEER_BRANCH:-$(default_peer_for "$CUR_BRANCH")}"

cmd_push() {
  local is_hook="false"
  if [ "${1:-}" = "--hook" ]; then
    is_hook="true"
  fi
  if git push -u origin "$CUR_BRANCH"; then
    echo "[git_sync] Pushed $CUR_BRANCH -> origin/$CUR_BRANCH"
  else
    if [ "$is_hook" = "true" ]; then
      echo "[git_sync] Warning: auto-push failed (offline or missing auth); commit kept locally on $CUR_BRANCH." >&2
      return 0
    fi
    return 1
  fi
}

cmd_pull() {
  git fetch origin --prune

  if git show-ref --verify --quiet "refs/remotes/origin/$CUR_BRANCH"; then
    local self_ahead
    self_ahead="$(git rev-list --count "HEAD..origin/$CUR_BRANCH" 2>/dev/null || echo 0)"
    if [ "$self_ahead" -gt 0 ] && [ -z "$(git status --porcelain)" ] && [ ! -e ".git/index.lock" ]; then
      git merge --ff-only "origin/$CUR_BRANCH" || true
    fi
  fi

  if [ -z "$PEER_BRANCH" ]; then
    echo "[git_sync] Info: no peer branch mapped for '$CUR_BRANCH'; skipping peer merge."
    return 0
  fi

  if ! git show-ref --verify --quiet "refs/remotes/origin/$PEER_BRANCH"; then
    echo "[git_sync] Peer branch origin/$PEER_BRANCH does not exist yet."
    return 0
  fi

  local new_commits
  new_commits="$(git log --oneline "HEAD..origin/$PEER_BRANCH" || true)"
  if [ -z "$new_commits" ]; then
    echo "[git_sync] Already up to date with origin/$PEER_BRANCH."
    return 0
  fi

  {
    printf "=== %s from origin/%s ===\n%s\n" "$(date -u +"%Y-%m-%dT%H:%M:%SZ")" "$PEER_BRANCH" "$new_commits"
  } >> .git/PEER_UPDATES.log

  echo "[git_sync] New commits on origin/$PEER_BRANCH:"
  printf "%s\n" "$new_commits"

  if [ -e ".git/index.lock" ]; then
    echo "[git_sync] .git/index.lock present; skipping auto-merge this cycle."
    return 0
  fi

  if [ -n "$(git status --porcelain)" ]; then
    echo "[git_sync] Working tree is dirty; fetched origin/$PEER_BRANCH without merging."
    return 0
  fi

  if git merge --no-edit "origin/$PEER_BRANCH"; then
    echo "[git_sync] Merged origin/$PEER_BRANCH into $CUR_BRANCH cleanly."
  else
    git merge --abort >/dev/null 2>&1 || true
    echo "[git_sync] Merge conflict with origin/$PEER_BRANCH — aborted merge. Resolve manually." >&2
    return 1
  fi
}

cmd_status() {
  git fetch origin --prune >/dev/null 2>&1 || true
  echo "Repo:   $REPO_ROOT"
  echo "Branch: $CUR_BRANCH (peer: ${PEER_BRANCH:-none})"
  git status -sb
  if git show-ref --verify --quiet "refs/remotes/origin/$CUR_BRANCH"; then
    echo "Self vs origin/$CUR_BRANCH (ahead/behind): $(git rev-list --left-right --count "HEAD...origin/$CUR_BRANCH")"
  else
    echo "Self: origin/$CUR_BRANCH not pushed yet"
  fi
  if [ -n "$PEER_BRANCH" ] && git show-ref --verify --quiet "refs/remotes/origin/$PEER_BRANCH"; then
    echo "Peer unmerged commits (HEAD..origin/$PEER_BRANCH):"
    git log -n 5 --oneline "HEAD..origin/$PEER_BRANCH" || true
  else
    echo "Peer: origin/${PEER_BRANCH:-none} not available"
  fi
}

cmd_watch() {
  local interval="${1:-60}"
  echo "[git_sync] Watching $CUR_BRANCH <-> ${PEER_BRANCH:-none} every ${interval}s (PID $$)"
  trap 'echo "[git_sync] Stopping watcher."; exit 0' INT TERM
  while true; do
    if [ ! -e ".git/index.lock" ]; then
      cmd_pull || true
      if ! git show-ref --verify --quiet "refs/remotes/origin/$CUR_BRANCH"; then
        cmd_push --hook || true
      else
        local unpushed
        unpushed="$(git rev-list --count "origin/$CUR_BRANCH..HEAD" 2>/dev/null || echo 0)"
        if [ "$unpushed" -gt 0 ]; then
          cmd_push --hook || true
        fi
      fi
    fi
    sleep "$interval"
  done
}

case "$CMD" in
  push) cmd_push "${1:-}" ;;
  pull) cmd_pull ;;
  sync) cmd_pull; cmd_push ;;
  status) cmd_status ;;
  watch) cmd_watch "${1:-60}" ;;
  *)
    echo "Usage: $0 {push [--hook]|pull|sync|status|watch [interval_sec]}" >&2
    exit 2
    ;;
esac
