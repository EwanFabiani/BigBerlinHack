#!/usr/bin/env python3
"""Cross-platform OS secret vault CLI & Git staged secret scanner for BigBerlinHack.

Supports macOS Keychain, Windows Credential Manager, Linux SecretService / WSL2 DPAPI,
and AES-256-GCM `.secrets.enc` team sharing without storing plaintext secrets on disk.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable

REPO_ROOT = Path(__file__).resolve().parents[1]
API_DIR = REPO_ROOT / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.secret_loader import (  # noqa: E402
    SECRET_KEYS,
    decrypt_bundle_bytes,
    detect_vault_backend,
    encrypt_bundle_bytes,
    read_vault_secrets,
    write_vault_secrets,
)

SCRUB_HEADER = "# Secrets migrated to native OS vault — manage via: python3 scripts/secrets_vault.py status"

FORBIDDEN_EXACT_NAMES = {".env"}
FORBIDDEN_SUFFIXES = (".key", ".pem", ".p12", ".pfx")

SECRET_VALUE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Google/Gemini API key", re.compile(r"AIza[0-9A-Za-z_-]{35}")),
    ("Tavily API key", re.compile(r"tvly-[0-9A-Za-z_-]{16,}")),
    ("Private key PEM block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("GitHub token", re.compile(r"(?:ghp|gho|github_pat)_[0-9A-Za-z_]{20,}")),
)

ASSIGNMENT_PATTERN = re.compile(
    r"""^\s*(?:export\s+)?(GEMINI_API_KEY|GRADIUM_API_KEY|TAVILY_API_KEY|VONAGE_API_SECRET|VONAGE_JWT)\s*=\s*(.+?)\s*$"""
)

PLACEHOLDER_PREFIXES = ("${", "<", "your_", "replace_with_", "example", "dummy", "changeme")


def _maybe_reexec_with_venv_for_crypto() -> None:
    try:
        import cryptography  # noqa: F401
        return
    except ImportError:
        pass
    candidates = [
        REPO_ROOT / ".venv" / "bin" / "python",
        REPO_ROOT / ".venv" / "Scripts" / "python.exe",
    ]
    for candidate in candidates:
        if candidate.is_file() and Path(sys.executable).resolve() != candidate.resolve():
            os.execv(str(candidate), [str(candidate), *sys.argv])


def _parse_env_lines(env_text: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for raw_line in env_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        if key:
            parsed[key] = value
    return parsed


def _is_scrubbable_database_url(value: str) -> bool:
    cleaned = value.strip()
    if not cleaned:
        return False
    if "@db:" in cleaned or "brand_dev_password_change_me" in cleaned:
        return False
    return True


def _scrub_env_text(env_text: str, scrubbed_keys: set[str]) -> str:
    lines = env_text.splitlines()
    out_lines: list[str] = []
    has_header = any(SCRUB_HEADER in line for line in lines)
    if not has_header:
        out_lines.append(SCRUB_HEADER)

    for raw_line in lines:
        stripped = raw_line.strip()
        if stripped and not stripped.startswith("#") and "=" in raw_line:
            key, _ = raw_line.split("=", 1)
            clean_key = key.strip()
            if clean_key in scrubbed_keys:
                out_lines.append(f"{clean_key}=")
                continue
        out_lines.append(raw_line)
    return "\n".join(out_lines) + ("\n" if env_text.endswith("\n") or out_lines else "")


def import_env_to_vault(
    env_file: Path,
    *,
    scrub: bool = False,
    reader: Callable[[], dict[str, str]] = read_vault_secrets,
    writer: Callable[[dict[str, str]], None] = write_vault_secrets,
) -> tuple[list[str], bool]:
    """Import secret keys from env_file into OS vault, verify readback, and optionally scrub."""
    if not env_file.is_file():
        raise FileNotFoundError(f"Env file not found: {env_file}")

    original_text = env_file.read_text(encoding="utf-8")
    parsed = _parse_env_lines(original_text)

    to_import: dict[str, str] = {}
    for key in SECRET_KEYS:
        val = parsed.get(key, "").strip()
        if val:
            to_import[key] = val

    db_url = parsed.get("DATABASE_URL", "").strip()
    if _is_scrubbable_database_url(db_url):
        to_import["DATABASE_URL"] = db_url

    if not to_import:
        return [], False

    existing = reader()
    merged = dict(existing)
    merged.update(to_import)
    writer(merged)

    readback = reader()
    for key, expected_val in to_import.items():
        if readback.get(key) != expected_val:
            raise RuntimeError(
                f"Vault readback verification failed for {key}; leaving {env_file} untouched."
            )

    scrubbed = False
    if scrub:
        scrubbed_text = _scrub_env_text(original_text, set(to_import.keys()))
        env_file.write_text(scrubbed_text, encoding="utf-8")
        scrubbed = True

    return sorted(to_import.keys()), scrubbed


def _is_valid_encrypted_bundle_bytes(raw: bytes) -> bool:
    try:
        data = json.loads(raw.decode("utf-8"))
        return (
            isinstance(data, dict)
            and data.get("alg") == "AES-256-GCM"
            and isinstance(data.get("ct"), str)
            and bool(data.get("ct"))
        )
    except Exception:
        return False


def _is_test_path(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/")
    parts = norm.split("/")
    name = parts[-1] if parts else ""
    return "tests" in parts or name.startswith("test_") or name.endswith("_test.py")


def _is_placeholder_value(raw_val: str) -> bool:
    val = raw_val.strip().strip('"').strip("'").strip()
    if not val:
        return True
    low = val.lower()
    return any(low.startswith(prefix) for prefix in PLACEHOLDER_PREFIXES)


def scan_staged_diff(
    diff_text: str,
    staged_files: list[str],
    *,
    staged_file_reader: Callable[[str], bytes] | None = None,
) -> list[str]:
    """Scan staged filenames and added diff lines for plaintext secrets."""
    findings: list[str] = []

    for rel_path in staged_files:
        norm = rel_path.replace("\\", "/").strip()
        if not norm:
            continue
        name = Path(norm).name
        low_name = name.lower()

        if low_name == ".secrets.enc":
            if staged_file_reader is not None:
                raw = staged_file_reader(rel_path)
                if not _is_valid_encrypted_bundle_bytes(raw):
                    findings.append(f"{norm}: .secrets.enc is not a valid AES-256-GCM envelope")
            continue

        if low_name in FORBIDDEN_EXACT_NAMES or (
            low_name.startswith(".env.") and low_name != ".env.example"
        ):
            findings.append(f"{norm}: forbidden env file staged for commit")
            continue

        if any(low_name.endswith(sfx) for sfx in FORBIDDEN_SUFFIXES):
            findings.append(f"{norm}: forbidden private key/certificate file staged")
            continue

        if "credentials" in low_name and low_name.endswith(".json"):
            findings.append(f"{norm}: forbidden credentials JSON file staged")
            continue

    current_file = ""
    for line in diff_text.splitlines():
        if line.startswith("+++ "):
            target = line[4:].strip()
            if target.startswith("b/"):
                target = target[2:]
            current_file = "" if target == "/dev/null" else target
            continue
        if line.startswith("--- ") or line.startswith("@@ ") or not line.startswith("+"):
            continue

        added = line[1:]
        if Path(current_file).name == ".secrets.enc":
            continue

        for label, pattern in SECRET_VALUE_PATTERNS:
            if pattern.search(added):
                findings.append(f"{current_file or '<staged>'}: matched {label} pattern")

        if not _is_test_path(current_file):
            match = ASSIGNMENT_PATTERN.match(added)
            if match and not _is_placeholder_value(match.group(2)):
                findings.append(
                    f"{current_file or '<staged>'}: plaintext assignment to {match.group(1)}"
                )

    return findings


def _cmd_status() -> int:
    backend = detect_vault_backend()
    enc_path = REPO_ROOT / ".secrets.enc"
    secrets_map = read_vault_secrets()

    print(f"Vault Backend: {backend}")
    print(f"Team Bundle:   {enc_path} ({'present' if enc_path.is_file() else 'absent'})")
    print("")
    print(f"{'KEY':<24} {'STATE'}")
    print("-" * 40)
    keys_to_show = list(SECRET_KEYS)
    if "DATABASE_URL" in secrets_map:
        keys_to_show.append("DATABASE_URL")
    for key in keys_to_show:
        val = secrets_map.get(key, "")
        state = f"SET (len={len(val)})" if val.strip() else "EMPTY"
        print(f"{key:<24} {state}")
    return 0


def _cmd_import_env(env_path: str, scrub: bool) -> int:
    target = Path(env_path)
    if not target.is_absolute():
        target = (Path.cwd() / target).resolve()
        if not target.is_file():
            target = (REPO_ROOT / env_path).resolve()
    imported, did_scrub = import_env_to_vault(target, scrub=scrub)
    if not imported:
        print(f"No non-empty secrets found in {target}.")
        return 0
    print(
        f"Imported {len(imported)} key(s) into {detect_vault_backend()} and verified readback: "
        + ", ".join(imported)
    )
    if did_scrub:
        print(f"Scrubbed migrated secrets from {target}.")
    return 0


def _cmd_set(items: list[str]) -> int:
    if not items:
        print("Provide KEY or KEY=VALUE arguments.", file=sys.stderr)
        return 2
    current = read_vault_secrets()
    updated: list[str] = []
    for item in items:
        if "=" in item:
            key, val = item.split("=", 1)
            key = key.strip()
        else:
            key = item.strip()
            val = getpass.getpass(f"{key}: ")
        if not key:
            continue
        if val.strip():
            current[key] = val.strip()
            updated.append(key)
        elif key in current:
            del current[key]
            updated.append(f"{key} (cleared)")
    write_vault_secrets(current)
    print(f"Updated {detect_vault_backend()}: {', '.join(updated)}")
    return 0


def _cmd_seal(out_path: str) -> int:
    _maybe_reexec_with_venv_for_crypto()
    secrets_map = read_vault_secrets()
    if not secrets_map:
        print("OS vault is empty — import or set keys first.", file=sys.stderr)
        return 1

    passphrase = os.environ.get("BIGBERLIN_VAULT_PASSPHRASE", "").strip()
    if not passphrase:
        p1 = getpass.getpass("New team vault passphrase (min 8 chars): ")
        p2 = getpass.getpass("Confirm passphrase: ")
        if p1 != p2:
            print("Error: passphrases do not match.", file=sys.stderr)
            return 1
        passphrase = p1
    if len(passphrase) < 8:
        print("Error: passphrase must be at least 8 characters.", file=sys.stderr)
        return 1

    dest = Path(out_path)
    if not dest.is_absolute():
        dest = (REPO_ROOT / dest).resolve()
    blob = encrypt_bundle_bytes(secrets_map, passphrase)
    dest.write_bytes(blob)
    print(f"Encrypted {len(secrets_map)} secret(s) -> {dest}")
    print("Teammates on macOS / Windows / Linux can now run:")
    print("  python scripts/secrets_vault.py unlock")
    return 0


def _cmd_unlock(in_path: str) -> int:
    _maybe_reexec_with_venv_for_crypto()
    src = Path(in_path)
    if not src.is_absolute():
        src = (REPO_ROOT / src).resolve()
    if not src.is_file():
        print(f"Encrypted bundle not found: {src}", file=sys.stderr)
        return 1

    passphrase = os.environ.get("BIGBERLIN_VAULT_PASSPHRASE", "").strip()
    if not passphrase:
        passphrase = getpass.getpass("Team vault passphrase: ")

    try:
        secrets_map = decrypt_bundle_bytes(src.read_bytes(), passphrase)
    except Exception as exc:
        print(f"Failed to decrypt {src}: {exc}", file=sys.stderr)
        return 1

    backend = detect_vault_backend()
    try:
        existing = read_vault_secrets()
        merged = dict(existing)
        merged.update(secrets_map)
        write_vault_secrets(merged)
        print(f"Unlocked {len(secrets_map)} key(s) into {backend}.")
        return 0
    except Exception:
        print(
            f"Decrypted {len(secrets_map)} key(s), but OS vault backend ({backend}) is unavailable here.",
            file=sys.stderr,
        )
        print("Run with RAM-only passphrase instead (zero plaintext written to disk):")
        if os.name == "nt":
            print('  set "BIGBERLIN_VAULT_PASSPHRASE=<your-passphrase>"')
        else:
            print('  export BIGBERLIN_VAULT_PASSPHRASE="<your-passphrase>"')
        return 1


def _cmd_run(cmd: list[str]) -> int:
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        print("Usage: secrets_vault.py run -- <command> [args...]", file=sys.stderr)
        return 2

    child_env = os.environ.copy()
    loaded = read_vault_secrets()
    for key, val in loaded.items():
        if isinstance(val, str) and val.strip() and not child_env.get(key, "").strip():
            child_env[key] = val

    if not child_env.get("POSTGRES_PASSWORD", "").strip():
        child_env["POSTGRES_PASSWORD"] = "local_dev_ephemeral_pw"
    if not child_env.get("JWT_SECRET_KEY", "").strip():
        child_env["JWT_SECRET_KEY"] = secrets.token_hex(32)

    res = subprocess.run(cmd, env=child_env)
    return res.returncode


def _cmd_check_staged() -> int:
    names_res = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
    )
    if names_res.returncode != 0:
        print(f"[secrets_vault] git diff failed: {names_res.stderr.strip()}", file=sys.stderr)
        return 1

    staged_files = [line.strip() for line in names_res.stdout.splitlines() if line.strip()]
    diff_res = subprocess.run(
        ["git", "diff", "--cached", "-U0", "--diff-filter=ACMR"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        errors="replace",
    )

    def _read_staged(rel_path: str) -> bytes:
        show_res = subprocess.run(
            ["git", "show", f":{rel_path}"],
            cwd=str(REPO_ROOT),
            capture_output=True,
        )
        return show_res.stdout if show_res.returncode == 0 else b""

    findings = scan_staged_diff(
        diff_res.stdout,
        staged_files,
        staged_file_reader=_read_staged,
    )
    if findings:
        print("[pre-commit] BLOCKED — potential secret(s) detected in staged changes:", file=sys.stderr)
        for item in findings:
            print(f"  - {item}", file=sys.stderr)
        print(
            "Move secrets to OS vault (`python3 scripts/secrets_vault.py set KEY`) and unstage.",
            file=sys.stderr,
        )
        return 1
    return 0


def install_pre_commit_hook(repo_root: Path = REPO_ROOT) -> Path:
    """Install cross-platform pre-commit secret guard without disturbing post-commit."""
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


def _cmd_install_hooks() -> int:
    path = install_pre_commit_hook(REPO_ROOT)
    print(f"Installed pre-commit secret guard: {path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Cross-platform secret vault & git secret guard")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="Show vault backend and set/empty status (never prints values)")

    p_import = sub.add_parser("import-env", help="Import secrets from .env into native OS vault")
    p_import.add_argument("--env-file", default=str(REPO_ROOT / ".env"))
    p_import.add_argument("--scrub", action="store_true", help="Blank imported secrets in .env after verification")

    p_set = sub.add_parser("set", help="Set KEY or KEY=VALUE in native OS vault")
    p_set.add_argument("items", nargs="+")

    p_seal = sub.add_parser("seal", help="Encrypt OS vault secrets into .secrets.enc for team sharing")
    p_seal.add_argument("--out", default=".secrets.enc")

    p_unlock = sub.add_parser("unlock", help="Decrypt .secrets.enc into teammate's native OS vault")
    p_unlock.add_argument("--in", dest="in_path", default=".secrets.enc")

    p_run = sub.add_parser("run", help="Run a command with OS vault secrets injected into RAM")
    p_run.add_argument("cmd", nargs=argparse.REMAINDER)

    sub.add_parser("check-staged", help="Scan staged git diff for accidental secrets")
    sub.add_parser("install-hooks", help="Install git pre-commit secret blocker")

    args = parser.parse_args()
    if args.command == "status":
        return _cmd_status()
    if args.command == "import-env":
        return _cmd_import_env(args.env_file, args.scrub)
    if args.command == "set":
        return _cmd_set(args.items)
    if args.command == "seal":
        return _cmd_seal(args.out)
    if args.command == "unlock":
        return _cmd_unlock(args.in_path)
    if args.command == "run":
        return _cmd_run(args.cmd)
    if args.command == "check-staged":
        return _cmd_check_staged()
    if args.command == "install-hooks":
        return _cmd_install_hooks()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
