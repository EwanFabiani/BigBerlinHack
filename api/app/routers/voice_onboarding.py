"""Authenticated onboarding draft claim, voice discovery plan, and Gradium x Gemini WebSocket."""

import base64
import json
import time
from typing import Any
from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status
from fastapi.concurrency import run_in_threadpool
from sqlmodel import Session, col, select

from app.auth import CurrentCompany, DbSession, decode_admin_access_token
from app.brand_catalog import ALLOWED_VALUE_TYPES, RECOMMENDED_BRAND_BLOCKS, RECOMMENDED_BY_PAIR, slugify_identifier
from app.db import engine
from app.draft_claim import (
    asset_to_response,
    build_brand_bundle,
    claim_onboarding_draft,
    upsert_brand_block,
)
from app.gemini_client import call_gemini_sync
from app.gradium_voice import (
    GradiumVoiceError,
    is_gradium_configured,
    synthesize_tts_wav,
    transcribe_asr_pcm,
)
from app.models import BrandBlock, BrandProfile, OnboardingDraft, utc_now
from app.schemas import (
    OnboardingClaimResponse,
    RecommendedBlockSchema,
    VoicePlanRequest,
    VoicePlanResponse,
)

router = APIRouter(tags=["Voice Onboarding"])

MAX_SESSION_SECONDS = 240  # 4 minutes (within 3-5 minute max)
MAX_TURN_AUDIO_BYTES = 10 * 1024 * 1024


def _parse_json_obj(raw: str) -> dict[str, Any]:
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
    return {}


def _build_voice_plan_from_state(
    session: Session,
    company_id: UUID,
    fallback_company_name: str,
    draft_id: UUID | None = None,
) -> tuple[str, list[str], str, list[RecommendedBlockSchema]]:
    bundle = build_brand_bundle(session, company_id)
    company_name = bundle.profile.display_name if bundle.profile else fallback_company_name

    if draft_id is not None:
        draft = session.get(OnboardingDraft, draft_id)
        if draft is not None and (
            draft.claimed_by_company_id is None or draft.claimed_by_company_id == company_id
        ):
            questions = [str(q).strip() for q in (draft.interview_questions_json or []) if str(q).strip()][:4]
            greeting = (draft.opening_greeting or "").strip()
            if questions and greeting:
                return company_name, questions, greeting, bundle.missing_recommended

    missing_list = bundle.missing_recommended
    known_summary = bundle.profile.ai_summary_markdown if bundle.profile else ""
    existing_pairs = [f"{b.category}:{b.key} = {b.value}" for b in bundle.blocks]

    if missing_list:
        missing_text = "\n".join(f"- {m.qualified_key} ({m.label}): {m.hint}" for m in missing_list)
        prompt = (
            f"Company: {company_name}\n"
            f"Summary so far:\n{known_summary or '(Minimal context)'}\n\n"
            f"Existing attributes:\n" + ("\n".join(existing_pairs) if existing_pairs else "(None)") + "\n\n"
            f"Missing recommended pillars:\n{missing_text}\n\n"
            "Generate 3 to 4 open-ended, human-sounding founder interview questions that help uncover what makes "
            "this brand uniquely theirs and naturally cover these missing pillars in a 3-5 minute voice conversation.\n"
            "Return ONLY valid JSON: "
            '{"questions": ["q1", "q2", "q3"], "opening_greeting": "Warm 2-sentence spoken greeting asking question 1"}'
        )
        try:
            raw_txt, _ = call_gemini_sync(
                contents=prompt,
                system_instruction="You craft concise, warm, open-ended brand discovery interview questions.",
                temperature=0.5,
                response_mime_type="application/json",
            )
            parsed = _parse_json_obj(raw_txt)
            questions = [str(q).strip() for q in (parsed.get("questions") or []) if str(q).strip()][:4]
            greeting = str(parsed.get("opening_greeting") or "").strip()
            if questions:
                if not greeting:
                    greeting = (
                        f"Hi! Let's take three quick minutes to capture what makes {company_name} unmistakably yours. "
                        f"First up: {questions[0]}"
                    )
                return company_name, questions, greeting, missing_list
        except Exception:
            pass

    fallback_questions = [
        f"What originally sparked {company_name}, and what problem made you feel this had to exist?",
        "How do you want people to feel when they interact with your brand for the very first time?",
        "What makes your perspective genuinely different from everyone else in your category?",
        "Are there any core values or phrases you live by — or clichés you want to avoid completely?",
    ]
    greeting = (
        f"Hi! Let's spend three quick minutes capturing what makes {company_name} truly yours. "
        f"To start: {fallback_questions[0]}"
    )
    return company_name, fallback_questions, greeting, missing_list


@router.post(
    "/api/v1/admin/onboarding/claim/{draft_id}",
    response_model=OnboardingClaimResponse,
    status_code=status.HTTP_200_OK,
)
def claim_draft_endpoint(
    draft_id: UUID,
    current_company: CurrentCompany,
    session: DbSession,
) -> OnboardingClaimResponse:
    """Attach an OnboardingDraft's AI profile, blocks, and assets to the signed-in company."""
    _, _, assets = claim_onboarding_draft(session, current_company.id, draft_id)
    bundle = build_brand_bundle(session, current_company.id)
    draft = session.get(OnboardingDraft, draft_id)
    missing_topics = list(draft.missing_topics_json or []) if draft else []
    questions = list(draft.interview_questions_json or []) if draft else []
    greeting = (draft.opening_greeting or "") if draft else ""

    return OnboardingClaimResponse(
        draft_id=draft_id,
        bundle=bundle,
        assets=[asset_to_response(a) for a in assets],
        missing_topics=missing_topics,
        interview_questions=questions,
        opening_greeting=greeting,
    )


@router.post(
    "/api/v1/admin/onboarding/voice-plan",
    response_model=VoicePlanResponse,
    status_code=status.HTTP_200_OK,
)
def get_voice_discovery_plan(
    payload: VoicePlanRequest,
    current_company: CurrentCompany,
    session: DbSession,
) -> VoicePlanResponse:
    """Return 3-4 open-ended discovery questions targeting missing brand pillars."""
    company_name, questions, greeting, missing = _build_voice_plan_from_state(
        session,
        current_company.id,
        current_company.username,
        payload.draft_id,
    )
    return VoicePlanResponse(
        company_name=company_name,
        questions=questions,
        opening_greeting=greeting,
        missing_recommended=missing,
        gradium_configured=is_gradium_configured(),
        max_seconds=MAX_SESSION_SECONDS,
    )


def _generate_next_voice_turn(
    company_name: str,
    questions: list[str],
    history: list[dict[str, str]],
    next_q_idx: int,
    is_wrapup: bool,
) -> str:
    convo_text = "\n".join(f"{t['role'].upper()}: {t['text']}" for t in history)
    if is_wrapup:
        prompt = (
            f"Company: {company_name}\nConversation so far:\n{convo_text}\n\n"
            "Write a warm 1-2 sentence spoken closing thanking the founder and letting them know "
            "you are saving everything to their Brand Studio dashboard now."
        )
    else:
        next_q = questions[next_q_idx]
        prompt = (
            f"Company: {company_name}\nConversation so far:\n{convo_text}\n\n"
            f"Now briefly acknowledge one specific detail the founder just said (1 short warm sentence), "
            f"then smoothly ask the next open-ended question:\n\"{next_q}\"\n\n"
            "Keep your entire spoken response natural, conversational, and under 3 sentences (no bullet lists or markdown)."
        )
    reply, _ = call_gemini_sync(
        contents=prompt,
        system_instruction="You are a warm, concise voice brand strategist speaking aloud to a founder.",
        temperature=0.55,
    )
    return reply.replace("**", "").replace("*", "").strip()


def _apply_voice_insights_to_brand(
    company_id: UUID,
    company_name: str,
    history: list[dict[str, str]],
) -> int:
    """Distill the voice interview transcript into BrandBlocks and enrich BrandProfile."""
    with Session(engine) as session:
        bundle = build_brand_bundle(session, company_id)
        existing_profile = bundle.profile
        existing_blocks_text = "\n".join(
            f"- {b.category}:{b.key} ({b.label}) = {json.dumps(b.value)}" for b in bundle.blocks
        )
        recommended_spec = "\n".join(
            f"- category={cat!r}, key={key!r}, label={lbl!r}, value_type={vt!r}: {hint}"
            for cat, key, lbl, vt, hint in RECOMMENDED_BRAND_BLOCKS
        )
        transcript_text = "\n".join(f"{t['role'].upper()}: {t['text']}" for t in history)

        prompt = (
            f"Company: {company_name}\n"
            f"Existing summary:\n{existing_profile.ai_summary_markdown if existing_profile else ''}\n\n"
            f"Existing brand blocks:\n{existing_blocks_text or '(None)'}\n\n"
            f"Voice discovery conversation:\n{transcript_text}\n\n"
            f"Canonical recommended blocks:\n{recommended_spec}\n\n"
            "Extract everything learned from the voice conversation into structured brand updates. Return ONLY JSON:\n"
            "{\n"
            '  "profile_updates": {"tagline": "optional short tagline", "primary_color": "optional #hex", "secondary_color": "optional #hex", "main_font": "optional font name"},\n'
            '  "ai_summary_markdown": "Updated cohesive Markdown overview combining onboarding + voice insights",\n'
            '  "blocks": [\n'
            '    {"category": "identity|voice|typography|colors|custom", "key": "snake_case", "label": "Title", "value_type": "text|markdown|tags|color|font|url|json", "value": "..."}\n'
            "  ]\n"
            "}"
        )

        raw_json_str, _ = call_gemini_sync(
            contents=prompt,
            system_instruction="Extract structured brand attributes accurately from a founder voice interview.",
            temperature=0.35,
            response_mime_type="application/json",
        )
        parsed = _parse_json_obj(raw_json_str)

        profile = session.get(BrandProfile, company_id)
        if profile is None:
            profile = BrandProfile(company_id=company_id, display_name=company_name)

        prof_up = parsed.get("profile_updates") if isinstance(parsed.get("profile_updates"), dict) else {}
        if isinstance(prof_up.get("tagline"), str) and prof_up["tagline"].strip():
            profile.tagline = prof_up["tagline"].strip()
        if isinstance(prof_up.get("primary_color"), str) and prof_up["primary_color"].strip().startswith("#"):
            profile.primary_color = prof_up["primary_color"].strip()[:32]
        if isinstance(prof_up.get("secondary_color"), str) and prof_up["secondary_color"].strip().startswith("#"):
            profile.secondary_color = prof_up["secondary_color"].strip()[:32]
        if isinstance(prof_up.get("main_font"), str) and prof_up["main_font"].strip():
            profile.main_font = prof_up["main_font"].strip()[:120]

        new_summary = str(parsed.get("ai_summary_markdown") or "").strip()
        if new_summary:
            profile.ai_summary_markdown = new_summary
        profile.updated_at = utc_now()
        session.add(profile)

        saved_count = 0
        raw_blocks = parsed.get("blocks") if isinstance(parsed.get("blocks"), list) else []
        for idx, item in enumerate(raw_blocks):
            if not isinstance(item, dict):
                continue
            cat = slugify_identifier(str(item.get("category") or "custom"), fallback="custom")[:64]
            key = slugify_identifier(str(item.get("key") or ""), fallback="")[:80]
            if not key:
                continue
            val = item.get("value")
            if val is None or (isinstance(val, str) and not val.strip()) or (isinstance(val, (list, dict)) and not val):
                continue
            rec = RECOMMENDED_BY_PAIR.get((cat, key))
            vt = str(item.get("value_type") or (rec[3] if rec else "text")).strip().lower()
            if vt not in ALLOWED_VALUE_TYPES:
                vt = rec[3] if rec else "text"
            lbl = str(item.get("label") or (rec[2] if rec else key.replace("_", " ").title())).strip()[:160]
            upsert_brand_block(
                session,
                company_id,
                category=cat,
                key=key,
                label=lbl,
                value_type=vt,
                value=val,
                source="voice_interview",
                sort_order=idx,
            )
            saved_count += 1

        session.commit()
        return saved_count


@router.websocket("/api/v1/onboarding/voice-ws")
async def voice_onboarding_ws(websocket: WebSocket) -> None:
    """Real-time Gradium TTS/STT + Gemini voice discovery interview session (max 4 minutes)."""
    await websocket.accept()
    token = (websocket.query_params.get("token") or "").strip()
    draft_id_raw = (websocket.query_params.get("draft_id") or "").strip()

    try:
        draft_uuid = UUID(draft_id_raw) if draft_id_raw else None
    except ValueError:
        draft_uuid = None

    try:
        with Session(engine) as session:
            company = decode_admin_access_token(token, session)
            company_id = company.id
            company_name, questions, opening_greeting, _ = await run_in_threadpool(
                _build_voice_plan_from_state,
                session,
                company_id,
                company.username,
                draft_uuid,
            )
    except Exception as exc:
        await websocket.send_json({"type": "error", "detail": f"Authentication failed: {exc}"})
        await websocket.close(code=4401)
        return

    await websocket.send_json(
        {
            "type": "session_ready",
            "company_name": company_name,
            "questions": questions,
            "max_seconds": MAX_SESSION_SECONDS,
            "gradium_configured": is_gradium_configured(),
        }
    )

    if not is_gradium_configured():
        await websocket.send_json(
            {
                "type": "error",
                "detail": "GRADIUM_API_KEY is not configured in .env yet. Add GRADIUM_API_KEY to enable live voice.",
            }
        )
        await websocket.close()
        return

    try:
        opening_wav = await synthesize_tts_wav(opening_greeting)
    except GradiumVoiceError as exc:
        await websocket.send_json({"type": "error", "detail": str(exc)})
        await websocket.close()
        return

    history: list[dict[str, str]] = [{"role": "assistant", "text": opening_greeting}]
    await websocket.send_json(
        {
            "type": "agent_turn",
            "text": opening_greeting,
            "question_index": 1,
            "total_questions": len(questions),
            "audio_wav_b64": base64.b64encode(opening_wav).decode("ascii"),
            "is_final": False,
        }
    )

    started_at = time.monotonic()
    user_turns = 0
    pcm_buffer = bytearray()

    try:
        while True:
            raw_msg = await websocket.receive_text()
            msg = json.loads(raw_msg)
            msg_type = msg.get("type")

            if msg_type == "audio_chunk":
                b64_data = msg.get("audio_b64") or ""
                if b64_data:
                    chunk = base64.b64decode(b64_data)
                    if len(pcm_buffer) + len(chunk) <= MAX_TURN_AUDIO_BYTES:
                        pcm_buffer.extend(chunk)
                continue

            if msg_type in ("end_turn", "text_turn", "finish_now"):
                force_finish = msg_type == "finish_now"
                transcript = ""

                if msg_type == "end_turn":
                    audio_payload = bytes(pcm_buffer)
                    pcm_buffer.clear()
                    if audio_payload:
                        try:
                            transcript = await transcribe_asr_pcm(audio_payload)
                        except GradiumVoiceError as exc:
                            await websocket.send_json({"type": "error", "detail": str(exc)})
                            continue
                elif msg_type == "text_turn":
                    pcm_buffer.clear()
                    transcript = str(msg.get("text") or "").strip()

                if not force_finish and not transcript:
                    retry_msg = "I didn't quite catch that — feel free to answer again or type your thoughts below."
                    try:
                        retry_wav = await synthesize_tts_wav(retry_msg)
                        b64_retry = base64.b64encode(retry_wav).decode("ascii")
                    except GradiumVoiceError:
                        b64_retry = ""
                    await websocket.send_json(
                        {
                            "type": "agent_turn",
                            "text": retry_msg,
                            "question_index": min(user_turns + 1, len(questions)),
                            "total_questions": len(questions),
                            "audio_wav_b64": b64_retry,
                            "is_final": False,
                        }
                    )
                    continue

                if transcript:
                    await websocket.send_json({"type": "user_transcript", "text": transcript})
                    history.append({"role": "user", "text": transcript})
                    user_turns += 1

                elapsed = time.monotonic() - started_at
                should_wrap = force_finish or user_turns >= len(questions) or elapsed >= (MAX_SESSION_SECONDS - 20)

                next_text = await run_in_threadpool(
                    _generate_next_voice_turn,
                    company_name,
                    questions,
                    history,
                    min(user_turns, len(questions) - 1),
                    should_wrap,
                )
                history.append({"role": "assistant", "text": next_text})

                try:
                    next_wav = await synthesize_tts_wav(next_text)
                    b64_wav = base64.b64encode(next_wav).decode("ascii")
                except GradiumVoiceError as exc:
                    await websocket.send_json({"type": "error", "detail": str(exc)})
                    b64_wav = ""

                await websocket.send_json(
                    {
                        "type": "agent_turn",
                        "text": next_text,
                        "question_index": min(user_turns + (0 if should_wrap else 1), len(questions)),
                        "total_questions": len(questions),
                        "audio_wav_b64": b64_wav,
                        "is_final": should_wrap,
                    }
                )

                if should_wrap:
                    saved_count = await run_in_threadpool(
                        _apply_voice_insights_to_brand,
                        company_id,
                        company_name,
                        history,
                    )
                    await websocket.send_json(
                        {
                            "type": "completed",
                            "blocks_saved": saved_count,
                            "redirect": "dashboard.html",
                        }
                    )
                    break

    except WebSocketDisconnect:
        if user_turns > 0:
            try:
                await run_in_threadpool(_apply_voice_insights_to_brand, company_id, company_name, history)
            except Exception:
                pass
    except Exception as exc:
        try:
            await websocket.send_json({"type": "error", "detail": str(exc)})
        except Exception:
            pass
