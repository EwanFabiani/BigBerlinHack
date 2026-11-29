#!/usr/bin/env bash
set -euo pipefail

ROLE="${1:-}"
if [ "$ROLE" != "backend" ] && [ "$ROLE" != "frontend" ]; then
  echo "Usage: $0 <backend|frontend>" >&2
  exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(git -C "$SCRIPT_DIR/.." rev-parse --show-toplevel)"
cd "$REPO_ROOT"

chmod +x "$REPO_ROOT/scripts/git_sync.sh" "$REPO_ROOT/scripts/setup_sync.sh"

TARGET_BRANCH="sync/$ROLE"

if [ -z "$(git config user.name || true)" ]; then
  if [ "$ROLE" = "backend" ]; then
    git config user.name "M3rlinius"
  else
    git config user.name "BigBerlinFrontend"
  fi
fi

if [ -z "$(git config user.email || true)" ]; then
  if [ "$ROLE" = "backend" ]; then
    git config user.email "felix.binz@outlook.com"
  else
    git config user.email "frontend@bigberlinhack.local"
  fi
fi

git fetch origin --prune >/dev/null 2>&1 || true

CURRENT_BRANCH="$(git symbolic-ref --short HEAD 2>/dev/null || true)"
if [ "$CURRENT_BRANCH" != "$TARGET_BRANCH" ]; then
  if git show-ref --verify --quiet "refs/heads/$TARGET_BRANCH"; then
    git checkout "$TARGET_BRANCH"
  elif git show-ref --verify --quiet "refs/remotes/origin/$TARGET_BRANCH"; then
    git checkout -b "$TARGET_BRANCH" "origin/$TARGET_BRANCH"
  elif [ "$ROLE" = "frontend" ] && git show-ref --verify --quiet "refs/remotes/origin/sync/backend"; then
    git checkout -b "$TARGET_BRANCH" "origin/sync/backend"
  else
    git checkout -b "$TARGET_BRANCH"
  fi
fi

HOOK_PATH="$REPO_ROOT/.git/hooks/post-commit"
cat > "$HOOK_PATH" <<'EOF'
#!/usr/bin/env bash
REPO_ROOT="$(git rev-parse --show-toplevel)"
if [ -x "$REPO_ROOT/scripts/git_sync.sh" ]; then
  "$REPO_ROOT/scripts/git_sync.sh" push --hook || true
fi
EOF
chmod +x "$HOOK_PATH"

PRE_HOOK_PATH="$REPO_ROOT/.git/hooks/pre-commit"
cat > "$PRE_HOOK_PATH" <<'EOF'
#!/usr/bin/env sh
REPO_ROOT="$(git rev-parse --show-toplevel)"
if command -v python3 >/dev/null 2>&1; then
  PY="python3"
else
  PY="python"
fi
if [ -f "$REPO_ROOT/scripts/secrets_vault.py" ]; then
  "$PY" "$REPO_ROOT/scripts/secrets_vault.py" check-staged
fi
EOF
chmod +x "$PRE_HOOK_PATH"

echo "[setup_sync] Role=$ROLE | Branch=$TARGET_BRANCH | Pre-commit secret guard + Post-commit auto-push enabled"
echo "[setup_sync] Git identity: $(git config user.name) <$(git config user.email)>"
echo "[setup_sync] Next: run ./scripts/git_sync.sh sync && ./scripts/git_sync.sh watch 60"
