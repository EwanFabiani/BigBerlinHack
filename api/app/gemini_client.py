"""Shared Gemini client helper supporting multimodal and structured JSON calls."""

import os
from typing import Any

from fastapi import HTTPException, status
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.config import get_settings

_FALLBACK_MODELS = (
    "gemini-3-flash-preview",
    "gemini-3.1-flash-lite",
    "gemini-3.1-pro-preview",
    "gemini-3.8-flash",
)


def resolve_gemini_api_key() -> str:
    """Resolve Gemini/DeepMind API key from settings or environment variables."""
    settings = get_settings()
    raw = settings.deepmind_key or os.getenv("DEEPMIND_KEY", "") or os.getenv("GEMINI_API_KEY", "")
    return raw.strip().strip('"').strip("'")


def _sanitize_error(exc: Exception, api_key: str) -> str:
    msg = str(exc)
    if api_key:
        msg = msg.replace(api_key, "***")
    return msg[:400]


def _extract_response_text(response: types.GenerateContentResponse) -> str:
    if response.text and response.text.strip():
        return response.text.strip()
    chunks: list[str] = []
    for candidate in response.candidates or []:
        content = getattr(candidate, "content", None)
        for part in getattr(content, "parts", None) or []:
            text = getattr(part, "text", None)
            if text:
                chunks.append(text)
    return "\n".join(chunks).strip()


def _build_http_options() -> types.HttpOptions | None:
    if not hasattr(types, "HttpOptions"):
        return None
    try:
        kwargs: dict[str, Any] = {"timeout": 45_000}
        if hasattr(types, "HttpRetryOptions"):
            kwargs["retry_options"] = types.HttpRetryOptions(attempts=2)
        return types.HttpOptions(**kwargs)
    except Exception:
        return None


def _is_auth_client_error(exc: genai_errors.ClientError) -> bool:
    code = getattr(exc, "code", None)
    msg_upper = str(exc).upper()
    return code in (400, 401, 403) or "API_KEY_INVALID" in msg_upper or "PERMISSION_DENIED" in msg_upper


def _is_retryable_client_error(exc: genai_errors.ClientError) -> bool:
    code = getattr(exc, "code", None)
    msg_upper = str(exc).upper()
    return code in (404, 429) or "NOT_FOUND" in msg_upper or "RESOURCE_EXHAUSTED" in msg_upper


def call_gemini_sync(
    *,
    contents: Any,
    system_instruction: str,
    temperature: float = 0.4,
    response_mime_type: str | None = None,
    response_schema: Any = None,
) -> tuple[str, str]:
    """Execute a synchronous Gemini generate_content call with endpoint/model fallback."""
    api_key = resolve_gemini_api_key()
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="DEEPMIND_KEY is not configured in the environment.",
        )

    config_kwargs: dict[str, Any] = {
        "system_instruction": system_instruction,
        "temperature": temperature,
    }
    if response_mime_type:
        config_kwargs["response_mime_type"] = response_mime_type
    if response_schema is not None:
        config_kwargs["response_schema"] = response_schema
    config = types.GenerateContentConfig(**config_kwargs)

    http_options = _build_http_options()
    settings = get_settings()
    candidates = list(dict.fromkeys([settings.gemini_model.strip(), *_FALLBACK_MODELS]))
    candidates = [model for model in candidates if model]

    last_error: Exception | None = None
    for use_vertexai in (False, True):
        client_kwargs: dict[str, Any] = {"vertexai": use_vertexai, "api_key": api_key}
        if http_options is not None:
            client_kwargs["http_options"] = http_options
        client = genai.Client(**client_kwargs)

        try_next_endpoint = False
        for model_name in candidates:
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=config,
                )
                text = _extract_response_text(response)
                if not text:
                    raise HTTPException(
                        status_code=status.HTTP_502_BAD_GATEWAY,
                        detail=f"Gemini returned an empty response for model '{model_name}'.",
                    )
                return text, model_name
            except genai_errors.ServerError as exc:
                last_error = exc
                continue
            except genai_errors.ClientError as exc:
                last_error = exc
                if _is_retryable_client_error(exc):
                    continue
                if not use_vertexai and _is_auth_client_error(exc):
                    try_next_endpoint = True
                    break
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"Gemini API error ({getattr(exc, 'code', 'error')}): {_sanitize_error(exc, api_key)}",
                ) from exc
            except HTTPException:
                raise
            except Exception as exc:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"Failed to generate content with Gemini: {_sanitize_error(exc, api_key)}",
                ) from exc

        if not try_next_endpoint:
            break

    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=f"No supported Gemini model succeeded ({_sanitize_error(last_error or Exception('Unavailable'), api_key)}).",
    )
