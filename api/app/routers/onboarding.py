"""Public onboarding summarization endpoint powered by Gemini."""

import os
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.config import get_settings
from app.schemas import (
    OnboardingFileMeta,
    OnboardingSummarizeResponse,
    WebsiteCheckRequest,
    WebsiteCheckResponse,
)
from app.website_scraper import (
    WebsiteBundle,
    WebsiteFetchError,
    check_website_url,
    download_website_bundle,
)

router = APIRouter(prefix="/api/v1/onboarding", tags=["Onboarding"])

MAX_FILES = 15
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_TOTAL_BYTES = 30 * 1024 * 1024
MAX_TEXT_CHARS = 150_000

_ALLOWED_STAGES = {"established", "new"}
_TEXT_EXTENSIONS = {
    "svg",
    "md",
    "markdown",
    "txt",
    "csv",
    "json",
    "rtf",
    "yaml",
    "yml",
    "xml",
    "html",
    "css",
}
_TEXT_MIME_TYPES = {
    "image/svg+xml",
    "application/json",
    "application/xml",
    "application/rtf",
}
_IMAGE_EXT_TO_MIME = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "heic": "image/heic",
    "heif": "image/heif",
}
_SUPPORTED_IMAGE_MIMES = set(_IMAGE_EXT_TO_MIME.values())
_FALLBACK_MODELS = (
    "gemini-3-flash-preview",
    "gemini-3.1-flash-lite",
    "gemini-3.1-pro-preview",
    "gemini-3.8-flash",
)

_SYSTEM_INSTRUCTION = (
    "You are a senior brand strategist summarizing a company's onboarding materials.\n"
    "Synthesize every provided input (company name, brand stage, live website HTML & CSS stylesheets, "
    "free-form notes, text/SVG/Markdown documents, PDFs, and visual images) into a crisp, executive-ready Markdown summary.\n"
    "Organize your response using these exact section headings:\n"
    "## Executive Overview\n"
    "## Brand Identity & Voice\n"
    "## Visual & Asset Takeaways\n"
    "## Key Signals & Next Steps\n\n"
    "Rules:\n"
    "- Ground every observation strictly in the submitted text, website HTML/CSS, documents, and attached visuals/PDFs.\n"
    "- When website HTML/CSS is included, analyze its CSS custom properties (`--*`), hex/RGB color palette, "
    "`font-family` stacks, headlines/value propositions, meta descriptions, and visual styling cues.\n"
    "- Call out specific hex color codes wrapped in backticks (for example `#8B5CF6`), typography cues, "
    "logo/mark traits, positioning claims, target audience signals, or document themes whenever observed.\n"
    "- If little detail or no files were provided, summarize what was given concisely and note concrete "
    "gaps to fill next rather than inventing facts."
)


def _resolve_api_key() -> str:
    settings = get_settings()
    raw = settings.deepmind_key or os.getenv("DEEPMIND_KEY", "") or os.getenv("GEMINI_API_KEY", "")
    return raw.strip().strip('"').strip("'")


def _sanitize_error(exc: Exception, api_key: str) -> str:
    msg = str(exc)
    if api_key:
        msg = msg.replace(api_key, "***")
    return msg[:400]


def _decode_text_asset(data: bytes) -> str:
    text = data.decode("utf-8", errors="replace").strip()
    if len(text) > MAX_TEXT_CHARS:
        return f"{text[:MAX_TEXT_CHARS]}\n\n...[truncated after {MAX_TEXT_CHARS} characters]"
    return text


def _process_uploaded_file(
    name: str,
    raw_content_type: str,
    data: bytes,
) -> tuple[list[str | types.Part], OnboardingFileMeta]:
    """Convert an uploaded file into Gemini-compatible prompt parts plus metadata."""
    ext = Path(name).suffix.lstrip(".").lower()
    content_type = (raw_content_type or "").split(";")[0].strip().lower()
    if content_type == "image/jpg":
        content_type = "image/jpeg"

    # SVG and text-based files must go in as UTF-8 text rather than binary Parts.
    is_text_like = (
        ext in _TEXT_EXTENSIONS
        or content_type.startswith("text/")
        or content_type in _TEXT_MIME_TYPES
    )
    if is_text_like:
        kind_label = "SVG markup" if ext == "svg" or content_type == "image/svg+xml" else (ext.upper() or "text")
        decoded = _decode_text_asset(data)
        resolved_ct = content_type or ("image/svg+xml" if ext == "svg" else "text/plain")
        block = f"=== Uploaded File: {name} ({kind_label}, {len(data)} bytes) ===\n{decoded}"
        return [block], OnboardingFileMeta(name=name, content_type=resolved_ct, size_bytes=len(data), kind="text")

    if ext == "pdf" or content_type == "application/pdf":
        part = types.Part.from_bytes(data=data, mime_type="application/pdf")
        meta = OnboardingFileMeta(name=name, content_type="application/pdf", size_bytes=len(data), kind="pdf")
        return [f"Attached PDF document: {name} ({len(data)} bytes)", part], meta

    resolved_image_mime = content_type if content_type in _SUPPORTED_IMAGE_MIMES else _IMAGE_EXT_TO_MIME.get(ext)
    if resolved_image_mime:
        part = types.Part.from_bytes(data=data, mime_type=resolved_image_mime)
        meta = OnboardingFileMeta(name=name, content_type=resolved_image_mime, size_bytes=len(data), kind="image")
        return [f"Attached image asset: {name} ({len(data)} bytes)", part], meta

    if b"\x00" not in data[:4096]:
        decoded = _decode_text_asset(data)
        resolved_ct = content_type or "text/plain"
        block = f"=== Uploaded File: {name} ({ext.upper() or 'text'}, {len(data)} bytes) ===\n{decoded}"
        return [block], OnboardingFileMeta(name=name, content_type=resolved_ct, size_bytes=len(data), kind="text")

    resolved_ct = content_type or "application/octet-stream"
    note = f"Uploaded binary file (unsupported inline preview): {name} ({resolved_ct}, {len(data)} bytes)"
    return [note], OnboardingFileMeta(name=name, content_type=resolved_ct, size_bytes=len(data), kind="other")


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
        kwargs: dict[str, object] = {"timeout": 45_000}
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


def _generate_gemini_summary(
    api_key: str,
    primary_model: str,
    contents: list[str | types.Part],
) -> tuple[str, str]:
    """Call Gemini synchronously (intended for threadpool execution) with model/endpoint fallback."""
    config = types.GenerateContentConfig(
        system_instruction=_SYSTEM_INSTRUCTION,
        temperature=0.4,
    )
    http_options = _build_http_options()

    candidates = list(dict.fromkeys([primary_model.strip(), *_FALLBACK_MODELS]))
    candidates = [model for model in candidates if model]

    last_error: Exception | None = None
    for use_vertexai in (False, True):
        client_kwargs: dict[str, object] = {"vertexai": use_vertexai, "api_key": api_key}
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
                summary = _extract_response_text(response)
                if not summary:
                    raise HTTPException(
                        status_code=status.HTTP_502_BAD_GATEWAY,
                        detail=f"Gemini returned an empty response for model '{model_name}'.",
                    )
                return summary, model_name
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
                    detail=f"Failed to generate summary with Gemini: {_sanitize_error(exc, api_key)}",
                ) from exc

        if not try_next_endpoint:
            break

    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=f"No supported Gemini model succeeded ({_sanitize_error(last_error or Exception('Unavailable'), api_key)}).",
    )


MAX_PROMPT_PREVIEW_CHARS = 120_000


def _format_prompt_preview(contents: list[str | types.Part]) -> str:
    """Format the full system instruction + user prompt sent to Gemini for UI transparency."""
    rendered_parts: list[str] = []
    for item in contents:
        if isinstance(item, str):
            rendered_parts.append(item)
        else:
            inline = getattr(item, "inline_data", None)
            mime = getattr(inline, "mime_type", None) or "application/octet-stream"
            data = getattr(inline, "data", b"") or b""
            rendered_parts.append(f"[Binary Attachment: {mime}, {len(data)} bytes]")

    full_text = (
        f"[SYSTEM INSTRUCTION]\n{_SYSTEM_INSTRUCTION}\n\n"
        f"[USER PROMPT & ATTACHMENTS]\n" + "\n\n".join(rendered_parts)
    )
    if len(full_text) > MAX_PROMPT_PREVIEW_CHARS:
        return f"{full_text[:MAX_PROMPT_PREVIEW_CHARS]}\n\n...[display truncated after {MAX_PROMPT_PREVIEW_CHARS} characters]"
    return full_text


@router.post(
    "/check-website",
    response_model=WebsiteCheckResponse,
    status_code=status.HTTP_200_OK,
)
async def verify_onboarding_website(payload: WebsiteCheckRequest) -> WebsiteCheckResponse:
    """Verify that the submitted website URL returns a 2xx HTML document and inspect stylesheets."""
    return await check_website_url(payload.url)


@router.post(
    "/summarize",
    response_model=OnboardingSummarizeResponse,
    status_code=status.HTTP_200_OK,
)
async def summarize_onboarding(
    brand_stage: Annotated[str, Form()],
    company_name: Annotated[str, Form()],
    website_url: Annotated[str, Form()] = "",
    free_text: Annotated[str, Form()] = "",
    files: Annotated[list[UploadFile], File()] = [],
) -> OnboardingSummarizeResponse:
    """Summarize onboarding form inputs, downloaded website HTML/CSS, and uploaded assets with Gemini."""
    normalized_stage = brand_stage.strip().lower()
    if normalized_stage not in _ALLOWED_STAGES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="brand_stage must be 'established' or 'new'.",
        )

    cleaned_company = company_name.strip()
    if not cleaned_company:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="company_name is required.",
        )
    if len(cleaned_company) > 255:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="company_name cannot exceed 255 characters.",
        )

    api_key = _resolve_api_key()
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="DEEPMIND_KEY is not configured in the environment.",
        )

    if len(files) > MAX_FILES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Too many files uploaded (maximum is {MAX_FILES}).",
        )

    bundle: WebsiteBundle | None = None
    cleaned_website = website_url.strip()
    if cleaned_website:
        try:
            bundle = await download_website_bundle(cleaned_website)
        except WebsiteFetchError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

    stage_label = "Established brand" if normalized_stage == "established" else "New brand"
    cleaned_notes = free_text.strip()

    header_lines = [
        f"Company Name: {cleaned_company}",
        f"Brand Stage: {stage_label} ({normalized_stage})",
        f"Website URL: {bundle.final_url}" if bundle else "Website URL: (None provided)",
    ]
    if bundle and bundle.title:
        header_lines.append(f"Website Title: {bundle.title}")
    header_lines.extend(
        [
            "",
            "Founder / Team Free-Form Notes:",
            cleaned_notes if cleaned_notes else "(No free-form notes provided.)",
        ]
    )

    contents: list[str | types.Part] = ["\n".join(header_lines)]
    files_processed: list[OnboardingFileMeta] = []
    total_bytes = 0

    if bundle is not None:
        contents.append(
            f"=== Downloaded Website HTML: {bundle.final_url} ({bundle.html_bytes_len} bytes) ===\n{bundle.html_text}"
        )
        files_processed.append(
            OnboardingFileMeta(
                name=f"website: {bundle.final_url}",
                content_type="text/html",
                size_bytes=bundle.html_bytes_len,
                kind="web_html",
            )
        )
        for css_url, short_name, css_text, css_len in bundle.css_files:
            contents.append(
                f"=== Downloaded Website CSS: {css_url} ({css_len} bytes) ===\n{css_text}"
            )
            files_processed.append(
                OnboardingFileMeta(
                    name=f"css: {short_name}",
                    content_type="text/css",
                    size_bytes=css_len,
                    kind="web_css",
                )
            )

    for upload in files:
        try:
            data = await upload.read()
        finally:
            await upload.close()

        name = (upload.filename or "").strip() or "uploaded-file"
        if not upload.filename and not data:
            continue
        if len(data) == 0:
            continue

        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File '{name}' exceeds the 20 MB per-file limit.",
            )
        total_bytes += len(data)
        if total_bytes > MAX_TOTAL_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Total uploaded payload exceeds the 30 MB limit.",
            )

        parts, meta = _process_uploaded_file(name, upload.content_type or "", data)
        contents.extend(parts)
        files_processed.append(meta)

    if not files_processed:
        contents.append("No brand files or website assets were attached.")

    gemini_prompt = _format_prompt_preview(contents)
    settings = get_settings()
    summary_markdown, used_model = await run_in_threadpool(
        _generate_gemini_summary,
        api_key,
        settings.gemini_model,
        contents,
    )

    return OnboardingSummarizeResponse(
        company_name=cleaned_company,
        brand_stage=normalized_stage,
        website_url=bundle.final_url if bundle else None,
        summary_markdown=summary_markdown,
        gemini_prompt=gemini_prompt,
        model=used_model,
        files_processed=files_processed,
    )
