"""Cross-platform OS credential vault & AES-256-GCM RAM-only secret loader.

Pure Python stdlib for native OS vaults:
- macOS: Keychain via `/usr/bin/security`
- Windows: Credential Manager via `ctypes.windll.advapi32`
- Linux: SecretService via `secret-tool` (or WSL2 Windows DPAPI via `powershell.exe`)
- Headless / CI / containers: optional RAM-only `.secrets.enc` (AES-256-GCM via `cryptography`)
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

VAULT_SERVICE = "BigBerlinHack"
VAULT_ACCOUNT = "env_bundle_v1"
WIN_TARGET_NAME = f"{VAULT_SERVICE}/{VAULT_ACCOUNT}"
WIN_CRED_TYPE_GENERIC = 1
WIN_CRED_PERSIST_LOCAL_MACHINE = 2
WIN_MAX_BLOB_BYTES = 2560
PBKDF2_ITERATIONS = 600_000

SECRET_KEYS: tuple[str, ...] = (
    "GEMINI_API_KEY",
    "GRADIUM_API_KEY",
    "TAVILY_API_KEY",
    "VONAGE_API_KEY",
    "VONAGE_API_SECRET",
    "VONAGE_JWT",
    "POSTGRES_PASSWORD",
    "JWT_SECRET_KEY",
    "BRAND_EMPLOYEE_TOKEN",
    "BRAND_API_TOKEN",
    "INGEST_WEBHOOK_SECRET",
    "OPENAI_API_KEY",
    "IMAP_PASSWORD",
)

_INJECTED = False


class CREDENTIAL_ATTRIBUTEW(ctypes.Structure):
    """Windows CREDENTIAL_ATTRIBUTEW structure."""

    _fields_ = [
        ("Keyword", wintypes.LPWSTR),
        ("Flags", wintypes.DWORD),
        ("ValueSize", wintypes.DWORD),
        ("Value", ctypes.POINTER(ctypes.c_ubyte)),
    ]


class CREDENTIALW(ctypes.Structure):
    """Windows CREDENTIALW structure (32/64-bit safe)."""

    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


def _is_wsl2() -> bool:
    if not sys.platform.startswith("linux"):
        return False
    try:
        return "microsoft" in Path("/proc/version").read_text(encoding="utf-8", errors="ignore").lower()
    except OSError:
        return False


def _has_linux_dbus_session() -> bool:
    return bool(
        os.environ.get("DBUS_SESSION_BUS_ADDRESS")
        or os.environ.get("DISPLAY")
        or os.environ.get("WAYLAND_DISPLAY")
        or os.environ.get("XDG_RUNTIME_DIR")
    )


def detect_vault_backend() -> str:
    """Return the active native OS credential vault backend name."""
    if sys.platform == "darwin" and shutil.which("security"):
        return "macOS Keychain"
    if os.name == "nt":
        return "Windows Credential Manager"
    if sys.platform.startswith("linux"):
        if shutil.which("secret-tool") and _has_linux_dbus_session():
            return "Linux SecretService"
        if _is_wsl2() and shutil.which("powershell.exe"):
            return "WSL Windows DPAPI"
    return "None / Sandbox Fallback"


def _encode_bundle_b64(secrets_map: dict[str, str]) -> str:
    clean = {str(k): str(v) for k, v in secrets_map.items() if str(v).strip()}
    raw = json.dumps(clean, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


def _decode_bundle_b64(payload: str) -> dict[str, str]:
    text = payload.strip()
    if not text:
        return {}
    raw = base64.b64decode(text.encode("ascii"))
    return _parse_bundle_json(raw)


def _parse_bundle_json(raw: bytes) -> dict[str, str]:
    if not raw:
        return {}
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        return {}
    return {str(k): str(v) for k, v in data.items() if isinstance(v, str) and v.strip()}


def _macos_read() -> dict[str, str]:
    sec = shutil.which("security") or "/usr/bin/security"
    res = subprocess.run(
        [sec, "find-generic-password", "-s", VAULT_SERVICE, "-a", VAULT_ACCOUNT, "-w"],
        check=False,
        capture_output=True,
        text=True,
        timeout=3,
    )
    if res.returncode != 0:
        return {}
    return _decode_bundle_b64(res.stdout)


def _macos_write(secrets_map: dict[str, str]) -> None:
    sec = shutil.which("security") or "/usr/bin/security"
    b64_payload = _encode_bundle_b64(secrets_map)
    res = subprocess.run(
        [sec, "add-generic-password", "-U", "-s", VAULT_SERVICE, "-a", VAULT_ACCOUNT, "-w", b64_payload],
        check=False,
        capture_output=True,
        text=True,
        timeout=3,
    )
    if res.returncode != 0:
        raise RuntimeError(f"macOS Keychain write failed (exit {res.returncode}).")


def _macos_delete() -> None:
    sec = shutil.which("security") or "/usr/bin/security"
    subprocess.run(
        [sec, "delete-generic-password", "-s", VAULT_SERVICE, "-a", VAULT_ACCOUNT],
        check=False,
        capture_output=True,
        text=True,
        timeout=3,
    )


def _windows_advapi():
    advapi32 = ctypes.windll.advapi32  # type: ignore[attr-defined]
    advapi32.CredReadW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.POINTER(CREDENTIALW)),
    ]
    advapi32.CredReadW.restype = wintypes.BOOL
    advapi32.CredWriteW.argtypes = [ctypes.POINTER(CREDENTIALW), wintypes.DWORD]
    advapi32.CredWriteW.restype = wintypes.BOOL
    advapi32.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    advapi32.CredDeleteW.restype = wintypes.BOOL
    advapi32.CredFree.argtypes = [ctypes.c_void_p]
    advapi32.CredFree.restype = None
    return advapi32


def _windows_read() -> dict[str, str]:
    advapi32 = _windows_advapi()
    pcred = ctypes.POINTER(CREDENTIALW)()
    ok = advapi32.CredReadW(WIN_TARGET_NAME, WIN_CRED_TYPE_GENERIC, 0, ctypes.byref(pcred))
    if not ok:
        return {}
    try:
        cred = pcred.contents
        size = int(cred.CredentialBlobSize)
        if size <= 0 or not cred.CredentialBlob:
            return {}
        raw = bytes(ctypes.string_at(cred.CredentialBlob, size))
        return _parse_bundle_json(raw)
    finally:
        advapi32.CredFree(pcred)


def _windows_write(secrets_map: dict[str, str]) -> None:
    clean = {str(k): str(v) for k, v in secrets_map.items() if str(v).strip()}
    raw = json.dumps(clean, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(raw) > WIN_MAX_BLOB_BYTES:
        raise ValueError(
            f"Secret bundle ({len(raw)} bytes) exceeds Windows Credential Manager limit ({WIN_MAX_BLOB_BYTES} bytes)."
        )
    advapi32 = _windows_advapi()
    buf = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw) if raw else (ctypes.c_ubyte * 1)()
    cred = CREDENTIALW()
    cred.Flags = 0
    cred.Type = WIN_CRED_TYPE_GENERIC
    cred.TargetName = WIN_TARGET_NAME
    cred.Comment = "BigBerlinHack encrypted API keys"
    cred.CredentialBlobSize = len(raw)
    cred.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
    cred.Persist = WIN_CRED_PERSIST_LOCAL_MACHINE
    cred.AttributeCount = 0
    cred.Attributes = None
    cred.TargetAlias = None
    cred.UserName = VAULT_ACCOUNT
    if not advapi32.CredWriteW(ctypes.byref(cred), 0):
        raise ctypes.WinError()  # type: ignore[attr-defined]


def _windows_delete() -> None:
    advapi32 = _windows_advapi()
    advapi32.CredDeleteW(WIN_TARGET_NAME, WIN_CRED_TYPE_GENERIC, 0)


def _linux_read() -> dict[str, str]:
    if shutil.which("secret-tool") and _has_linux_dbus_session():
        res = subprocess.run(
            ["secret-tool", "lookup", "service", VAULT_SERVICE, "account", VAULT_ACCOUNT],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
        if res.returncode == 0:
            return _decode_bundle_b64(res.stdout)
        return {}
    if _is_wsl2() and shutil.which("powershell.exe"):
        ps_script = (
            "$p = Join-Path $env:LOCALAPPDATA 'BigBerlinHack\\vault.dpapi'; "
            "if (-not (Test-Path $p)) { exit 0 }; "
            "$enc = Get-Content -Raw $p; "
            "$sec = ConvertTo-SecureString $enc; "
            "$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec); "
            "try { [Runtime.InteropServices.Marshal]::PtrToStringAuto($ptr) } "
            "finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }"
        )
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            check=False,
            capture_output=True,
            text=True,
            timeout=6,
        )
        if res.returncode == 0 and res.stdout.strip():
            return _decode_bundle_b64(res.stdout)
    return {}


def _linux_write(secrets_map: dict[str, str]) -> None:
    b64_payload = _encode_bundle_b64(secrets_map)
    if shutil.which("secret-tool") and _has_linux_dbus_session():
        subprocess.run(
            [
                "secret-tool",
                "store",
                "--label=BigBerlinHack Secrets",
                "service",
                VAULT_SERVICE,
                "account",
                VAULT_ACCOUNT,
            ],
            input=b64_payload,
            capture_output=True,
            text=True,
            timeout=3,
            check=True,
        )
        return
    if _is_wsl2() and shutil.which("powershell.exe"):
        ps_script = (
            "$dir = Join-Path $env:LOCALAPPDATA 'BigBerlinHack'; "
            "New-Item -ItemType Directory -Force -Path $dir | Out-Null; "
            "$plain = [Console]::In.ReadToEnd().Trim(); "
            "$sec = ConvertTo-SecureString $plain -AsPlainText -Force; "
            "$enc = ConvertFrom-SecureString $sec; "
            "Set-Content -Path (Join-Path $dir 'vault.dpapi') -Value $enc -NoNewline"
        )
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            input=b64_payload,
            capture_output=True,
            text=True,
            timeout=6,
            check=True,
        )
        return
    raise RuntimeError(
        "No Linux GUI keyring (secret-tool + DBus) available. Use `.secrets.enc` with BIGBERLIN_VAULT_PASSPHRASE."
    )


def _linux_delete() -> None:
    if shutil.which("secret-tool") and _has_linux_dbus_session():
        subprocess.run(
            ["secret-tool", "clear", "service", VAULT_SERVICE, "account", VAULT_ACCOUNT],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )


def encrypt_bundle_bytes(secrets_map: dict[str, str], passphrase: str) -> bytes:
    """Encrypt secrets dict into an AES-256-GCM JSON envelope (never writes to disk)."""
    if not passphrase:
        raise ValueError("Passphrase must not be empty.")
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = hashlib.pbkdf2_hmac(
        "sha256",
        passphrase.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
        dklen=32,
    )
    clean = {str(k): str(v) for k, v in secrets_map.items() if str(v).strip()}
    plaintext = json.dumps(clean, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ct = AESGCM(key).encrypt(nonce, plaintext, None)
    envelope = {
        "v": 1,
        "alg": "AES-256-GCM",
        "kdf": "PBKDF2-HMAC-SHA256",
        "iter": PBKDF2_ITERATIONS,
        "salt": base64.b64encode(salt).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ct": base64.b64encode(ct).decode("ascii"),
    }
    return (json.dumps(envelope, indent=2, sort_keys=True) + "\n").encode("utf-8")


def decrypt_bundle_bytes(blob: bytes, passphrase: str) -> dict[str, str]:
    """Decrypt an AES-256-GCM `.secrets.enc` envelope in RAM."""
    if not passphrase:
        raise ValueError("Passphrase must not be empty.")
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    envelope = json.loads(blob.decode("utf-8"))
    if envelope.get("alg") != "AES-256-GCM" or int(envelope.get("v", 0)) != 1:
        raise ValueError("Unsupported encrypted secrets envelope format.")
    salt = base64.b64decode(envelope["salt"])
    nonce = base64.b64decode(envelope["nonce"])
    ct = base64.b64decode(envelope["ct"])
    iters = int(envelope.get("iter", PBKDF2_ITERATIONS))
    key = hashlib.pbkdf2_hmac(
        "sha256",
        passphrase.encode("utf-8"),
        salt,
        iters,
        dklen=32,
    )
    plaintext = AESGCM(key).decrypt(nonce, ct, None)
    return _parse_bundle_json(plaintext)


def _find_encrypted_bundle() -> Path | None:
    candidates: list[Path] = [Path.cwd() / ".secrets.enc"]
    here = Path(__file__).resolve()
    for parent in here.parents[:4]:
        candidates.append(parent / ".secrets.enc")
    seen: set[Path] = set()
    for path in candidates:
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        if resolved.is_file():
            return resolved
    return None


def read_vault_secrets() -> dict[str, str]:
    """Read secrets from native OS vault, or RAM-only `.secrets.enc` if passphrase env is set."""
    data: dict[str, str] = {}
    try:
        if sys.platform == "darwin" and shutil.which("security"):
            data = _macos_read()
        elif os.name == "nt":
            data = _windows_read()
        elif sys.platform.startswith("linux"):
            data = _linux_read()
    except (OSError, subprocess.SubprocessError, ValueError, RuntimeError):
        data = {}

    if data:
        return data

    passphrase = os.environ.get("BIGBERLIN_VAULT_PASSPHRASE", "").strip()
    if passphrase:
        enc_path = _find_encrypted_bundle()
        if enc_path is not None:
            try:
                return decrypt_bundle_bytes(enc_path.read_bytes(), passphrase)
            except (OSError, ValueError, KeyError, RuntimeError):
                return {}
    return {}


def write_vault_secrets(secrets_map: dict[str, str]) -> None:
    """Persist secrets dict into the native OS encrypted credential vault."""
    if sys.platform == "darwin" and shutil.which("security"):
        _macos_write(secrets_map)
        return
    if os.name == "nt":
        _windows_write(secrets_map)
        return
    if sys.platform.startswith("linux"):
        _linux_write(secrets_map)
        return
    raise RuntimeError(f"Unsupported platform for native OS vault: {sys.platform}")


def delete_vault_secrets() -> None:
    """Remove stored secrets bundle from the native OS credential vault."""
    if sys.platform == "darwin" and shutil.which("security"):
        _macos_delete()
    elif os.name == "nt":
        _windows_delete()
    elif sys.platform.startswith("linux"):
        _linux_delete()


def inject_os_vault_secrets(*, force: bool = False) -> dict[str, str]:
    """Load secrets from OS vault into `os.environ` in RAM (never overrides non-empty env)."""
    global _INJECTED
    if not force:
        if (
            ("pytest" in sys.modules or "PYTEST_CURRENT_TEST" in os.environ)
            and os.environ.get("BIGBERLIN_LOAD_VAULT_IN_TESTS") != "1"
        ):
            return {}
        if _INJECTED:
            return {}

    loaded = read_vault_secrets()
    injected: dict[str, str] = {}
    for key, val in loaded.items():
        if isinstance(val, str) and val.strip() and not os.environ.get(key, "").strip():
            os.environ[key] = val
            injected[key] = val
    _INJECTED = True
    return injected
