import ctypes
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = API_ROOT.parent
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app import secret_loader  # noqa: E402


def _load_secrets_vault_module():
    script_path = REPO_ROOT / "scripts" / "secrets_vault.py"
    spec = importlib.util.spec_from_file_location("secrets_vault", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_aes256_gcm_roundtrip_and_wrong_passphrase():
    payload = {
        "GEMINI_API_KEY": "AIza" + "SyDummyRoundtripKey123456789012345",
        "VONAGE_API_SECRET": "secret_value_abc",
    }
    blob = secret_loader.encrypt_bundle_bytes(payload, "correct-horse-battery")
    parsed = json.loads(blob.decode("utf-8"))
    assert parsed["alg"] == "AES-256-GCM"
    assert parsed["v"] == 1

    decrypted = secret_loader.decrypt_bundle_bytes(blob, "correct-horse-battery")
    assert decrypted == payload

    with pytest.raises(Exception):
        secret_loader.decrypt_bundle_bytes(blob, "wrong-passphrase")


def test_import_env_scrub_only_after_readback_verification(tmp_path: Path):
    sv = _load_secrets_vault_module()
    env_file = tmp_path / ".env"
    original_content = (
        "# Sample header\n"
        "API_PORT=8000\n"
        + "GEMINI_API_KEY=" + "AIza" + "DummySecretValue1234567890123456789\n"
        + "VONAGE_API_KEY=9bfc06d9\n"
        + "VONAGE_SANDBOX_FALLBACK=true\n"
    )
    env_file.write_text(original_content, encoding="utf-8")

    # 1. Simulate readback verification failure -> .env must stay untouched
    failing_store: dict[str, str] = {}

    def broken_reader() -> dict[str, str]:
        return {}

    def dummy_writer(data: dict[str, str]) -> None:
        failing_store.update(data)

    with pytest.raises(RuntimeError, match="readback verification failed"):
        sv.import_env_to_vault(env_file, scrub=True, reader=broken_reader, writer=dummy_writer)
    assert env_file.read_text(encoding="utf-8") == original_content

    # 2. Successful store + readback -> secret keys blanked, non-secrets intact
    vault_store: dict[str, str] = {}

    def ok_reader() -> dict[str, str]:
        return dict(vault_store)

    def ok_writer(data: dict[str, str]) -> None:
        vault_store.clear()
        vault_store.update(data)

    imported, scrubbed = sv.import_env_to_vault(
        env_file,
        scrub=True,
        reader=ok_reader,
        writer=ok_writer,
    )
    assert scrubbed is True
    assert imported == ["GEMINI_API_KEY", "VONAGE_API_KEY"]
    assert vault_store["GEMINI_API_KEY"] == "AIza" + "DummySecretValue1234567890123456789"
    assert vault_store["VONAGE_API_KEY"] == "9bfc06d9"

    new_text = env_file.read_text(encoding="utf-8")
    assert "API_PORT=8000" in new_text
    assert "VONAGE_SANDBOX_FALLBACK=true" in new_text
    assert "GEMINI_API_KEY=\n" in new_text
    assert "VONAGE_API_KEY=\n" in new_text
    assert "DummySecretValue" not in new_text


def test_check_staged_scanner_catches_secrets_and_allows_safe_files():
    sv = _load_secrets_vault_module()

    bad_diff = "\n".join(
        [
            "+++ b/api/app/main.py",
            '+KEY = "' + "AIza" + "SyAbCdEfGhIjKlMnOpQrStUvWxYz012345678" + '"',
            '+TAVILY = "' + "tvly-" + "dev-1234567890abcdef123456" + '"',
            "+" + "-----BEGIN " + "RSA PRIVATE KEY-----",
            "+++ b/docker-compose.yml",
            "+GEMINI_API_KEY=real_live_secret_token_value",
        ]
    )
    findings = sv.scan_staged_diff(
        bad_diff,
        ["api/app/main.py", ".env", "private.key"],
    )
    joined = "\n".join(findings)
    assert "Google/Gemini API key" in joined
    assert "Tavily API key" in joined
    assert "Private key PEM block" in joined
    assert "plaintext assignment to GEMINI_API_KEY" in joined
    assert ".env: forbidden env file" in joined
    assert "private.key: forbidden private key" in joined

    valid_enc = secret_loader.encrypt_bundle_bytes({"VONAGE_API_KEY": "abc"}, "pass12345")
    safe_diff = "\n".join(
        [
            "+++ b/.env.example",
            "+GEMINI_API_KEY=",
            "+VONAGE_JWT=",
            "+++ b/api/app/main.py",
            '+msg = "hello world"',
        ]
    )
    safe_findings = sv.scan_staged_diff(
        safe_diff,
        [".env.example", ".secrets.enc", "api/app/main.py"],
        staged_file_reader=lambda _p: valid_enc,
    )
    assert safe_findings == []


def test_windows_credentialw_struct_and_pytest_isolation(monkeypatch: pytest.MonkeyPatch):
    assert ctypes.sizeof(secret_loader.CREDENTIALW) > 0
    assert ctypes.sizeof(secret_loader.CREDENTIAL_ATTRIBUTEW) > 0

    called = {"read": False}

    def _spy_read() -> dict[str, str]:
        called["read"] = True
        return {"VONAGE_API_KEY": "should_not_inject_during_pytest"}

    monkeypatch.setattr(secret_loader, "read_vault_secrets", _spy_read)
    monkeypatch.delenv("BIGBERLIN_LOAD_VAULT_IN_TESTS", raising=False)
    injected = secret_loader.inject_os_vault_secrets()
    assert injected == {}
    assert called["read"] is False
