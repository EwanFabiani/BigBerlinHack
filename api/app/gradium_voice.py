"""Gradium Voice AI adapter (TTS WAV synthesis + ASR PCM transcription)."""

import base64
import io
import json
import os
import ssl
import wave
from typing import Any

import websockets

from app.config import get_settings


class GradiumVoiceError(RuntimeError):
    """Raised when Gradium voice synthesis or transcription cannot complete."""


def resolve_gradium_api_key() -> str:
    """Resolve GRADIUM_API_KEY from settings or environment variables."""
    settings = get_settings()
    raw = settings.gradium_api_key or os.getenv("GRADIUM_API_KEY", "")
    return raw.strip().strip('"').strip("'")


def is_gradium_configured() -> bool:
    """Return True when a non-empty Gradium API key is configured."""
    return bool(resolve_gradium_api_key())


def _ws_base_url() -> str:
    region = get_settings().gradium_region.strip().lower()
    if region == "eu":
        return "wss://eu.api.gradium.ai"
    if region == "us":
        return "wss://us.api.gradium.ai"
    return "wss://api.gradium.ai"


def _is_cert_verify_error(exc: BaseException) -> bool:
    cur: BaseException | None = exc
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(cur):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


async def _connect_gradium_ws(url: str, api_key: str):
    """Open a Gradium WebSocket connection with fallback for corporate TLS inspection proxies."""
    headers = {"x-api-key": api_key}
    connect_kwargs: dict[str, Any] = {
        "additional_headers": headers,
        "max_size": 16 * 1024 * 1024,
        "open_timeout": 15,
    }
    try:
        return await websockets.connect(url, **connect_kwargs)
    except TypeError:
        connect_kwargs.pop("additional_headers", None)
        connect_kwargs["extra_headers"] = headers
        try:
            return await websockets.connect(url, **connect_kwargs)
        except Exception as exc:
            if _is_cert_verify_error(exc):
                ctx = ssl._create_unverified_context()
                return await websockets.connect(url, ssl=ctx, **connect_kwargs)
            raise
    except Exception as exc:
        if _is_cert_verify_error(exc):
            ctx = ssl._create_unverified_context()
            return await websockets.connect(url, ssl=ctx, **connect_kwargs)
        raise


def _wrap_pcm_as_wav(pcm_bytes: bytes, sample_rate: int = 48_000, channels: int = 1) -> bytes:
    """Wrap raw 16-bit signed mono PCM bytes into a valid RIFF WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm_bytes)
    return buf.getvalue()


async def synthesize_tts_wav(text: str, voice_id: str | None = None) -> bytes:
    """Synthesize spoken audio as WAV bytes using Gradium TTS."""
    api_key = resolve_gradium_api_key()
    if not api_key:
        raise GradiumVoiceError("GRADIUM_API_KEY is not configured in .env.")

    cleaned_text = text.strip()
    if not cleaned_text:
        raise GradiumVoiceError("Cannot synthesize empty TTS text.")

    settings = get_settings()
    selected_voice = (voice_id or settings.gradium_voice_id or "YTpq7expH9539ERJ").strip()

    # Use official Gradium Python SDK when pointing at the default global endpoint and available.
    if settings.gradium_region.strip().lower() not in ("eu", "us"):
        try:
            import gradium  # type: ignore

            client = gradium.client.GradiumClient(api_key=api_key)
            result = await client.tts(
                setup={"voice_id": selected_voice, "output_format": "wav"},
                text=cleaned_text,
            )
            raw = getattr(result, "raw_data", b"")
            if isinstance(raw, (bytes, bytearray)) and raw:
                return raw if bytes(raw).startswith(b"RIFF") else _wrap_pcm_as_wav(bytes(raw))
        except Exception as exc:
            if not _is_cert_verify_error(exc):
                # Fall through to direct WebSocket endpoint which works across all regions.
                pass

    ws_url = f"{_ws_base_url()}/api/speech/tts"
    audio_chunks: list[bytes] = []
    try:
        ws = await _connect_gradium_ws(ws_url, api_key)
    except Exception as exc:
        raise GradiumVoiceError(f"Could not connect to Gradium TTS ({ws_url}): {exc}") from exc

    try:
        async with ws:
            await ws.send(
                json.dumps(
                    {
                        "type": "setup",
                        "model_name": "default",
                        "voice_id": selected_voice,
                        "output_format": "wav",
                    }
                )
            )
            await ws.send(json.dumps({"type": "text", "text": cleaned_text}))
            await ws.send(json.dumps({"type": "end_of_stream"}))

            async for raw_msg in ws:
                if isinstance(raw_msg, (bytes, bytearray)):
                    audio_chunks.append(bytes(raw_msg))
                    continue

                data = json.loads(raw_msg)
                msg_type = data.get("type")
                if msg_type == "audio" and data.get("audio"):
                    audio_chunks.append(base64.b64decode(data["audio"]))
                elif msg_type == "error":
                    raise GradiumVoiceError(str(data.get("message") or data.get("error") or data))
                elif msg_type == "end_of_stream":
                    break
    except GradiumVoiceError:
        raise
    except Exception as exc:
        raise GradiumVoiceError(f"Gradium TTS streaming error: {exc}") from exc

    combined = b"".join(audio_chunks)
    if not combined:
        raise GradiumVoiceError("Gradium TTS returned no audio frames.")
    return combined if combined.startswith(b"RIFF") else _wrap_pcm_as_wav(combined)


def _merge_transcript_fragments(fragments: list[str]) -> str:
    """Merge streaming STT fragments into clean normalized text."""
    cleaned: list[str] = []
    for frag in fragments:
        part = frag.strip()
        if not part:
            continue
        if cleaned and part == cleaned[-1]:
            continue
        if cleaned and part.startswith(cleaned[-1]) and len(part) > len(cleaned[-1]):
            cleaned[-1] = part
            continue
        cleaned.append(part)
    return " ".join(cleaned).strip()


async def transcribe_asr_pcm(pcm_24k_bytes: bytes, language: str = "en") -> str:
    """Transcribe 24kHz 16-bit signed mono PCM audio via Gradium ASR WebSocket."""
    api_key = resolve_gradium_api_key()
    if not api_key:
        raise GradiumVoiceError("GRADIUM_API_KEY is not configured in .env.")
    if not pcm_24k_bytes:
        return ""

    ws_url = f"{_ws_base_url()}/api/speech/asr"
    try:
        ws = await _connect_gradium_ws(ws_url, api_key)
    except Exception as exc:
        raise GradiumVoiceError(f"Could not connect to Gradium ASR ({ws_url}): {exc}") from exc

    transcript_parts: list[str] = []
    final_transcript: str | None = None
    chunk_size = 3840  # 80 ms of 24kHz 16-bit mono PCM

    try:
        async with ws:
            await ws.send(
                json.dumps(
                    {
                        "type": "setup",
                        "model_name": "default",
                        "input_format": "pcm",
                        "json_config": {"language": language, "delay_in_frames": 10},
                    }
                )
            )
            for offset in range(0, len(pcm_24k_bytes), chunk_size):
                chunk = pcm_24k_bytes[offset : offset + chunk_size]
                await ws.send(
                    json.dumps(
                        {
                            "type": "audio",
                            "audio": base64.b64encode(chunk).decode("ascii"),
                        }
                    )
                )
            await ws.send(json.dumps({"type": "end_of_stream"}))

            async for raw_msg in ws:
                if isinstance(raw_msg, (bytes, bytearray)):
                    continue
                data = json.loads(raw_msg)
                msg_type = data.get("type")
                if msg_type == "error":
                    raise GradiumVoiceError(str(data.get("message") or data.get("error") or data))
                if msg_type in ("text", "transcript") and isinstance(data.get("text"), str):
                    text_val = data["text"]
                    if data.get("is_final") or msg_type == "transcript":
                        final_transcript = text_val.strip()
                    else:
                        transcript_parts.append(text_val)
                elif isinstance(data.get("text"), str) and msg_type not in ("ready", "step"):
                    transcript_parts.append(data["text"])
                if msg_type == "end_of_stream":
                    break
    except GradiumVoiceError:
        raise
    except Exception as exc:
        raise GradiumVoiceError(f"Gradium ASR streaming error: {exc}") from exc

    if final_transcript:
        return final_transcript
    return _merge_transcript_fragments(transcript_parts)
