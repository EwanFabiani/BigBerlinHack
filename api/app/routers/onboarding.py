"""Public onboarding website check and Gemini structured brand extraction endpoint."""

from array import array
import io
import json
import sys
import wave
from pathlib import Path
from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from google.genai import types

from app.auth import DbSession
from app.brand_catalog import (
    ALLOWED_VALUE_TYPES,
    RECOMMENDED_BRAND_BLOCKS,
    RECOMMENDED_BY_PAIR,
    slugify_identifier,
)
from app.config import get_settings
from app.draft_claim import sanitize_filename
from app.gemini_client import call_gemini_sync, resolve_gemini_api_key
from app.gradium_voice import (
    GradiumVoiceError,
    _wrap_pcm_as_wav,
    is_gradium_configured,
    transcribe_asr_pcm,
)
from app.models import OnboardingDraft
from app.schemas import (
    OnboardingFileMeta,
    OnboardingSummarizeResponse,
    OnboardingTranscribeResponse,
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
MAX_TRANSCRIBE_BYTES = 15 * 1024 * 1024
MAX_TEXT_CHARS = 150_000
MAX_PROMPT_PREVIEW_CHARS = 120_000

_TARGET_ASR_SAMPLE_RATE = 24_000
_SUPPORTED_ASR_LANGS = {"en", "de", "fr", "es", "pt"}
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

_RECOMMENDED_CATALOG_TEXT = "\n".join(
    f"- category={cat!r}, key={key!r}, label={label!r}, value_type={vt!r}: {hint}"
    for cat, key, label, vt, hint in RECOMMENDED_BRAND_BLOCKS
)

_SYSTEM_INSTRUCTION = (
    "You are a senior brand strategist analyzing a company's onboarding materials.\n"
    "Synthesize every provided input (company name, brand stage, live website HTML & CSS stylesheets, "
    "free-form notes, text/SVG/Markdown documents, PDFs, and visual images) and return ONLY a single valid JSON object "
    "matching this exact schema:\n"
    "{\n"
    '  "summary_markdown": "string — Markdown report with exact headings: ## Executive Overview, ## Brand Identity & Voice, ## Visual & Asset Takeaways, ## Key Signals & Next Steps",\n'
    '  "profile": {\n'
    '    "primary_color": "#RRGGBB hex string",\n'
    '    "secondary_color": "#RRGGBB hex string",\n'
    '    "main_font": "font family name",\n'
    '    "tagline": "short memorable positioning line or empty string"\n'
    "  },\n"
    '  "blocks": [\n'
    "    {\n"
    '      "category": "identity | voice | typography | colors | design_tokens | custom",\n'
    '      "key": "snake_case_identifier",\n'
    '      "label": "Human Readable Title",\n'
    '      "value_type": "text | markdown | tags | color | font | url | json",\n'
    '      "value": "string (or array of strings for tags)",\n'
    '      "source": "website_css | onboarding_ai"\n'
    "    }\n"
    "  ],\n"
    '  "missing_topics": ["3 to 5 crucial missing or vague brand pillars"],\n'
    '  "interview_questions": [\n'
    '    "3 to 4 warm, open-ended founder interview questions targeting the most important gaps above so a 3-5 minute voice conversation reveals what makes this brand truly theirs"\n'
    "  ],\n"
    '  "opening_greeting": "Warm, conversational 2-sentence spoken greeting thanking the founder and asking interview_questions[0]"\n'
    "}\n\n"
    "Recommended brand blocks to populate ONLY when genuine evidence exists in the submitted inputs:\n"
    f"{_RECOMMENDED_CATALOG_TEXT}\n\n"
    "Strict Rules:\n"
    "- ONLY create a block in `blocks` when real evidence exists in the user's notes, website HTML/CSS, or uploaded files. "
    "Leave genuinely missing recommended pillars OUT of `blocks` so gap detection highlights them and `interview_questions` explores them.\n"
    "- If website HTML/CSS is present, extract CSS custom properties, hex palette, font-family stacks, and copy signals.\n"
    "- For `profile.primary_color`, `profile.secondary_color`, and `profile.main_font`, use observed colors/fonts when present, "
    "or sensible brand-fitting starter hex codes and Google Font names if starting fresh.\n"
    "- Make `interview_questions` open-ended, human, and specific to this company (never robotic checklists)."
)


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


def _parse_json_object(raw: str) -> dict[str, Any]:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    return {"summary_markdown": raw.strip()}


def _normalize_extracted_payload(
    raw_json: dict[str, Any],
    company_name: str,
) -> tuple[str, dict[str, Any], list[dict[str, Any]], list[str], list[str], str]:
    summary_markdown = str(raw_json.get("summary_markdown") or "").strip()
    if not summary_markdown:
        summary_markdown = f"## Executive Overview\nInitial onboarding notes captured for **{company_name}**."

    prof_in = raw_json.get("profile") if isinstance(raw_json.get("profile"), dict) else {}
    profile = {
        "primary_color": str(prof_in.get("primary_color") or "#8B5CF6").strip()[:32] or "#8B5CF6",
        "secondary_color": str(prof_in.get("secondary_color") or "#E0479E").strip()[:32] or "#E0479E",
        "main_font": str(prof_in.get("main_font") or "Inter").strip()[:120] or "Inter",
        "tagline": str(prof_in.get("tagline") or "").strip(),
    }

    blocks_out: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()
    raw_blocks = raw_json.get("blocks") if isinstance(raw_json.get("blocks"), list) else []
    for item in raw_blocks:
        if not isinstance(item, dict):
            continue
        cat = slugify_identifier(str(item.get("category") or "custom"), fallback="custom")[:64]
        key = slugify_identifier(str(item.get("key") or ""), fallback="")[:80]
        if not key or (cat, key) in seen_pairs:
            continue
        val = item.get("value")
        if val is None or (isinstance(val, str) and not val.strip()) or (isinstance(val, (list, dict)) and not val):
            continue
        rec = RECOMMENDED_BY_PAIR.get((cat, key))
        vt = str(item.get("value_type") or (rec[3] if rec else "text")).strip().lower()
        if vt not in ALLOWED_VALUE_TYPES:
            vt = rec[3] if rec else "text"
        label = str(item.get("label") or (rec[2] if rec else key.replace("_", " ").title())).strip()[:160]
        source = str(item.get("source") or "onboarding_ai").strip()[:32]
        seen_pairs.add((cat, key))
        blocks_out.append(
            {
                "category": cat,
                "key": key,
                "label": label,
                "value_type": vt,
                "value": val,
                "source": source,
            }
        )

    raw_missing = raw_json.get("missing_topics") if isinstance(raw_json.get("missing_topics"), list) else []
    missing_topics = [str(x).strip() for x in raw_missing if str(x).strip()][:6]

    raw_questions = raw_json.get("interview_questions") if isinstance(raw_json.get("interview_questions"), list) else []
    interview_questions = [str(x).strip() for x in raw_questions if str(x).strip()][:4]
    if not interview_questions:
        interview_questions = [
            f"What originally sparked {company_name}, and what moment made you realize this had to exist?",
            "When a customer describes working with you to a friend, what words or feeling do you hope they use?",
            "What makes your approach noticeably different from every lookalike in your space?",
            "Who is your ideal customer at their best, and what do you never want your brand to sound like?",
        ]

    opening_greeting = str(raw_json.get("opening_greeting") or "").strip()
    if not opening_greeting:
        opening_greeting = (
            f"Hi there! I just reviewed what you shared for {company_name} and I'd love to spend three quick minutes "
            f"capturing the heart behind your brand. To kick things off: {interview_questions[0]}"
        )

    return summary_markdown, profile, blocks_out, missing_topics, interview_questions, opening_greeting


@router.post(
    "/check-website",
    response_model=WebsiteCheckResponse,
    status_code=status.HTTP_200_OK,
)
async def verify_onboarding_website(payload: WebsiteCheckRequest) -> WebsiteCheckResponse:
    """Verify that the submitted website URL returns a 2xx HTML document and inspect stylesheets."""
    return await check_website_url(payload.url)


def _normalize_audio_to_24k_pcm16(raw_bytes: bytes, sample_rate: int) -> bytes:
    """Normalize uploaded mono/multi-channel PCM16 or WAV audio to 24kHz 16-bit mono PCM."""
    src_rate = max(8_000, min(96_000, int(sample_rate or _TARGET_ASR_SAMPLE_RATE)))
    channels = 1
    if raw_bytes.startswith(b"RIFF"):
        try:
            with wave.open(io.BytesIO(raw_bytes), "rb") as wf:
                channels = max(1, wf.getnchannels())
                sampwidth = wf.getsampwidth()
                src_rate = wf.getframerate() or src_rate
                frames = wf.readframes(wf.getnframes())
        except wave.Error as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid WAV audio payload: {exc}",
            ) from exc

        if sampwidth != 2:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Only 16-bit PCM WAV audio is supported.",
            )
        pcm_bytes = frames[: len(frames) & ~1]
    else:
        pcm_bytes = raw_bytes[: len(raw_bytes) & ~1]

    if not pcm_bytes:
        return b""

    samples = array("h")
    samples.frombytes(pcm_bytes)
    if sys.byteorder != "little":
        samples.byteswap()

    if channels > 1:
        usable = len(samples) - (len(samples) % channels)
        samples = array(
            "h",
            (
                max(-32768, min(32767, sum(samples[i + c] for c in range(channels)) // channels))
                for i in range(0, usable, channels)
            ),
        )

    n = len(samples)
    if n == 0:
        return b""

    if src_rate != _TARGET_ASR_SAMPLE_RATE:
        out_len = max(1, int(round(n * _TARGET_ASR_SAMPLE_RATE / src_rate)))
        resampled = array("h")
        scale = src_rate / _TARGET_ASR_SAMPLE_RATE
        for i in range(out_len):
            pos = i * scale
            idx = int(pos)
            if idx >= n - 1:
                val = samples[n - 1]
            else:
                frac = pos - idx
                val = int(round(samples[idx] * (1.0 - frac) + samples[idx + 1] * frac))
            resampled.append(max(-32768, min(32767, val)))
        samples = resampled

    if sys.byteorder != "little":
        samples.byteswap()
    return samples.tobytes()


@router.post(
    "/transcribe",
    response_model=OnboardingTranscribeResponse,
    status_code=status.HTTP_200_OK,
)
async def transcribe_onboarding_notes(
    audio: Annotated[UploadFile, File()],
    sample_rate: Annotated[int, Form()] = _TARGET_ASR_SAMPLE_RATE,
    language: Annotated[str, Form()] = "en",
) -> OnboardingTranscribeResponse:
    """Transcribe dictated brand-note audio verbatim using Gradium ASR (with Gemini audio fallback)."""
    try:
        data = await audio.read()
    finally:
        await audio.close()

    if not data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Audio recording payload cannot be empty.",
        )
    if len(data) > MAX_TRANSCRIBE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Audio recording exceeds the 15 MB limit.",
        )

    pcm_24k = _normalize_audio_to_24k_pcm16(data, sample_rate)
    if not pcm_24k:
        return OnboardingTranscribeResponse(text="", provider="none")

    raw_lang = (language or "en").strip().lower()[:2]
    gradium_lang = raw_lang if raw_lang in _SUPPORTED_ASR_LANGS else "en"

    last_gradium_error: GradiumVoiceError | None = None
    if is_gradium_configured():
        try:
            transcript = await transcribe_asr_pcm(pcm_24k, language=gradium_lang)
            return OnboardingTranscribeResponse(text=transcript.strip(), provider="gradium")
        except GradiumVoiceError as exc:
            last_gradium_error = exc
            if not resolve_gemini_api_key():
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=str(exc),
                ) from exc

    if not resolve_gemini_api_key():
        detail = str(last_gradium_error) if last_gradium_error else "No speech transcription provider is configured."
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=detail,
        )

    wav_bytes = _wrap_pcm_as_wav(pcm_24k, sample_rate=_TARGET_ASR_SAMPLE_RATE, channels=1)
    audio_part = types.Part.from_bytes(data=wav_bytes, mime_type="audio/wav")
    text, used_model = await run_in_threadpool(
        lambda: call_gemini_sync(
            contents=[
                "Transcribe the spoken audio verbatim. Return only the spoken words with punctuation. If the audio is silent or unintelligible, return nothing.",
                audio_part,
            ],
            system_instruction="You are a verbatim speech-to-text transcriber. Output only the spoken transcript without commentary.",
            temperature=0.0,
        )
    )
    return OnboardingTranscribeResponse(text=text.strip(), provider=used_model)


@router.post(
    "/summarize",
    response_model=OnboardingSummarizeResponse,
    status_code=status.HTTP_200_OK,
)
async def summarize_onboarding(
    session: DbSession,
    brand_stage: Annotated[str, Form()],
    company_name: Annotated[str, Form()],
    website_url: Annotated[str, Form()] = "",
    free_text: Annotated[str, Form()] = "",
    files: Annotated[list[UploadFile], File()] = [],
) -> OnboardingSummarizeResponse:
    """Analyze inputs/website/files with Gemini, extract structured brand data, and create a claimable draft."""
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
    saved_draft_files: list[dict[str, Any]] = []
    draft_id = uuid4()
    total_bytes = 0

    settings = get_settings()
    draft_dir = Path(settings.upload_dir) / "drafts" / str(draft_id)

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

    for idx, upload in enumerate(files):
        try:
            data = await upload.read()
        finally:
            await upload.close()

        name = (upload.filename or "").strip() or f"uploaded-file-{idx + 1}"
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

        draft_dir.mkdir(parents=True, exist_ok=True)
        safe_name = f"{idx}_{sanitize_filename(name)}"
        rel_path = f"drafts/{draft_id}/{safe_name}"
        (Path(settings.upload_dir) / rel_path).write_bytes(data)
        saved_draft_files.append(
            {
                "name": name,
                "content_type": meta.content_type,
                "size_bytes": len(data),
                "rel_path": rel_path,
            }
        )

    if not files_processed:
        contents.append("No brand files or website assets were attached.")

    gemini_prompt = _format_prompt_preview(contents)
    raw_text, used_model = await run_in_threadpool(
        lambda: call_gemini_sync(
            contents=contents,
            system_instruction=_SYSTEM_INSTRUCTION,
            temperature=0.4,
            response_mime_type="application/json",
        )
    )

    parsed_json = _parse_json_object(raw_text)
    (
        summary_markdown,
        extracted_profile,
        extracted_blocks,
        missing_topics,
        interview_questions,
        opening_greeting,
    ) = _normalize_extracted_payload(parsed_json, cleaned_company)

    detected_logos = (
        [{"url": u, "description": d} for u, d in bundle.logo_urls]
        if bundle is not None
        else []
    )

    draft = OnboardingDraft(
        id=draft_id,
        brand_stage=normalized_stage,
        company_name=cleaned_company,
        website_url=bundle.final_url if bundle else None,
        free_text=cleaned_notes,
        summary_markdown=summary_markdown,
        gemini_prompt=gemini_prompt,
        extracted_profile_json=extracted_profile,
        extracted_blocks_json=extracted_blocks,
        detected_logos_json=detected_logos,
        draft_files_json=saved_draft_files,
        missing_topics_json=missing_topics,
        interview_questions_json=interview_questions,
        opening_greeting=opening_greeting,
    )
    session.add(draft)
    session.commit()

    return OnboardingSummarizeResponse(
        draft_id=draft_id,
        company_name=cleaned_company,
        brand_stage=normalized_stage,
        website_url=bundle.final_url if bundle else None,
        summary_markdown=summary_markdown,
        gemini_prompt=gemini_prompt,
        model=used_model,
        files_processed=files_processed,
        extracted_profile=extracted_profile,
        extracted_blocks=extracted_blocks,
        missing_topics=missing_topics,
        interview_questions=interview_questions,
        opening_greeting=opening_greeting,
    )
