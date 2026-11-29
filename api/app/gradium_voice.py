"""5-Minute Automated Gradium Voice Onboarding Agent (STT + TTS + Anti-Buzzword State Machine)."""

from __future__ import annotations

import base64
import io
import json
import logging
import math
import re
import struct
import wave
from dataclasses import dataclass
from typing import Any, Literal

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

PROTOCOL_VERSION = "1.1"
DEFAULT_VOICE_BUDGET_SEC = 300

_VAGUE_BUZZWORDS_RE = re.compile(
    r"\b(?:fast|innovative|seamless|customer[- ]first|best[- ]in[- ]class|ai[- ]powered|"
    r"synergy|modern|cutting[- ]edge|world[- ]class|revolutionary|high[- ]quality)\b",
    re.IGNORECASE,
)
_CONCRETE_EVIDENCE_RE = re.compile(
    r"(?:\d+|\b(?:ms|sec|seconds|minutes|hours|days|percent|%|eur|usd|github|api|cli|"
    r"thermal|chamber|bread|oven|sourdough|sensor|deploy|pipeline|invoice|check)\b)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class VoiceBlock:
    id: str
    time_budget_sec: int
    target_slots: tuple[str, ...]
    spoken_prompt: str
    probe_if_vague: str


VOICE_BLOCKS: tuple[VoiceBlock, ...] = (
    VoiceBlock(
        id="B1_VALUE_AND_MECHANIC",
        time_budget_sec=45,
        target_slots=("product_core_value", "sector_signal"),
        spoken_prompt=(
            "Forget branding for five minutes. In plain words, what concrete thing do you "
            "build or do, and what changes for the customer after they use it?"
        ),
        probe_if_vague=(
            "Give me one concrete example of what the user actually does or sees in the "
            "first two minutes."
        ),
    ),
    VoiceBlock(
        id="B2_TARGET_AND_TRIGGER",
        time_budget_sec=45,
        target_slots=("target_group", "switching_trigger"),
        spoken_prompt=(
            "Who specifically feels this problem badly enough to pay or switch today, "
            "and what usually breaks right before they look for you?"
        ),
        probe_if_vague=(
            "Think of one real person or role—what job title or daily situation are they in?"
        ),
    ),
    VoiceBlock(
        id="B3_INTERNAL_PROCEDURE",
        time_budget_sec=50,
        target_slots=("operational_procedures", "costly_signals"),
        spoken_prompt=(
            "How do you actually build, deliver, or verify quality behind the scenes? "
            "Name one step in your process that takes extra effort but you insist on doing."
        ),
        probe_if_vague=(
            "If I watched your team work for one hour, what habit or rule would I notice first?"
        ),
    ),
    VoiceBlock(
        id="B4_DELIBERATE_REFUSALS",
        time_budget_sec=45,
        target_slots=("non_negotiable_refusals", "usp_delta_signals"),
        spoken_prompt=(
            "What is standard in your industry that you deliberately refuse to do, "
            "or that annoys you about how competitors operate?"
        ),
        probe_if_vague=(
            "What shortcut could make you more money faster that you would still say no to?"
        ),
    ),
    VoiceBlock(
        id="B5_REAL_PROOF_AND_TRADEOFF",
        time_budget_sec=45,
        target_slots=("honest_tradeoffs", "trust_evidence"),
        spoken_prompt=(
            "What is your product intentionally worse at so it can be better at the main thing, "
            "and why should a skeptical customer trust your claim?"
        ),
        probe_if_vague="Who should definitely NOT buy your product?",
    ),
    VoiceBlock(
        id="B6_EMOTIONAL_AFTERSTATE",
        time_budget_sec=40,
        target_slots=("user_emotional_state", "tone_register_hints"),
        spoken_prompt=(
            "When a customer finishes using your product, what feeling should replace their "
            "frustration—calm relief, control, excitement, or something else?"
        ),
        probe_if_vague=(
            "If your product were a person explaining a problem to a friend, how would they talk?"
        ),
    ),
    VoiceBlock(
        id="B7_META_AND_WRAP",
        time_budget_sec=30,
        target_slots=("company_name_optional", "familiarity_vs_usp_preference"),
        spoken_prompt=(
            "Last two quick ones: do you already have a working name, and right now do you "
            "want to look familiar and safe in your market, or noticeably different?"
        ),
        probe_if_vague=(
            "On a zero to one hundred scale—zero is pure industry standard, one hundred is "
            "total outlier—where does your gut sit?"
        ),
    ),
)

COMPLETION_SPEECH = (
    "Clear. I have everything needed and I am generating your Brand DNA and visual board now."
)


class GradiumVoiceError(RuntimeError):
    """Raised when Gradium voice transcription/synthesis cannot complete."""


def _make_chime_wav(freq_hz: float = 520.0, duration_sec: float = 0.12, sample_rate: int = 24000) -> bytes:
    """Generate a valid minimal RIFF WAV chime for offline/no-key browser playback."""
    buf = io.BytesIO()
    n_samples = int(duration_sec * sample_rate)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n_samples):
            env = min(1.0, i / 200.0) * min(1.0, (n_samples - i) / 200.0)
            val = int(9000 * env * math.sin(2.0 * math.pi * freq_hz * (i / sample_rate)))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def _wrap_pcm_as_wav(pcm_bytes: bytes, sample_rate: int = 24000) -> bytes:
    """Wrap raw 16-bit mono PCM bytes into a standard RIFF WAV container."""
    if pcm_bytes[:4] == b"RIFF":
        return pcm_bytes
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def is_vague_answer(transcript: str) -> bool:
    """Detect short or buzzword-heavy founder answers lacking concrete mechanics."""
    cleaned = " ".join(transcript.split()).strip()
    words = cleaned.split()
    if len(words) < 7:
        return True
    has_buzzword = bool(_VAGUE_BUZZWORDS_RE.search(cleaned))
    has_concrete = bool(_CONCRETE_EVIDENCE_RE.search(cleaned))
    return has_buzzword and not has_concrete and len(words) < 18


class GradiumVoiceAdapter:
    """Adapter wrapping official `gradium` SDK (`GradiumClient`) with clean offline fallback."""

    def __init__(self, settings: Settings | None = None, client: Any = None) -> None:
        self.settings = settings or get_settings()
        self._injected_client = client

    @property
    def is_configured(self) -> bool:
        return self._injected_client is not None or bool(self.settings.gradium_api_key.strip())

    def _build_client(self) -> Any:
        if self._injected_client is not None:
            return self._injected_client
        from gradium.client import GradiumClient

        return GradiumClient(
            base_url=self.settings.gradium_base_url,
            api_key=self.settings.gradium_api_key.strip(),
        )

    async def synthesize_wav(
        self,
        text: str,
        *,
        voice_id: str | None = None,
    ) -> tuple[bytes, bool]:
        """Synthesize TTS prompt via Gradium (`gradium_live=True`) or offline WAV chime."""
        if not self.is_configured:
            return _make_chime_wav(), False

        chosen_voice = (voice_id or self.settings.gradium_voice_id or "").strip()
        setup: dict[str, Any] = {
            "model_name": "default",
            "output_format": "wav",
        }
        if chosen_voice:
            setup["voice_id"] = chosen_voice
        else:
            setup["voice"] = "default"

        try:
            client = self._build_client()
            result = await client.tts(setup, text)
            raw_bytes = bytes(getattr(result, "raw_data", b""))
            if not raw_bytes:
                raise GradiumVoiceError("Gradium TTS returned empty audio.")
            sr = int(getattr(result, "sample_rate", None) or 24000)
            return _wrap_pcm_as_wav(raw_bytes, sample_rate=sr), True
        except Exception as exc:
            if self.settings.gradium_sandbox_fallback and self._injected_client is None:
                logger.warning("Gradium TTS failed (%s); falling back to offline chime WAV.", exc)
                return _make_chime_wav(), False
            raise GradiumVoiceError(f"Gradium TTS failed: {exc}") from exc

    async def transcribe_audio(
        self,
        audio_bytes: bytes,
        *,
        audio_format: str = "wav",
    ) -> tuple[str, bool]:
        """Transcribe founder audio via Gradium realtime STT (`gradium.client.GradiumClient`)."""
        if not self.is_configured:
            raise GradiumVoiceError(
                "Set GRADIUM_API_KEY in BigBerlinHack/.env for live microphone transcription, "
                "or submit transcript text in demo mode."
            )
        if not audio_bytes:
            raise GradiumVoiceError("Empty audio payload.")

        fmt = audio_format.strip().lower() or "wav"
        if fmt not in ("wav", "pcm", "opus"):
            fmt = "wav"

        try:
            client = self._build_client()
            result = await client.stt(
                {"model_name": "default", "input_format": fmt},
                audio_bytes,
            )
            text = str(getattr(result, "text", "") or "").strip()
            return text, True
        except Exception as exc:
            raise GradiumVoiceError(f"Gradium STT failed: {exc}") from exc


def get_gradium_adapter() -> GradiumVoiceAdapter:
    """FastAPI dependency returning a configured GradiumVoiceAdapter."""
    return GradiumVoiceAdapter(get_settings())


def protocol_metadata(gradium_configured: bool) -> dict[str, Any]:
    """Return the machine-readable 5-minute protocol definition."""
    return {
        "protocol_version": PROTOCOL_VERSION,
        "default_duration_budget_sec": DEFAULT_VOICE_BUDGET_SEC,
        "max_probes_per_block": 1,
        "gradium_configured": gradium_configured,
        "blocks": [
            {
                "id": b.id,
                "time_budget_sec": b.time_budget_sec,
                "target_slots": list(b.target_slots),
                "spoken_prompt": b.spoken_prompt,
                "probe_if_vague": b.probe_if_vague,
            }
            for b in VOICE_BLOCKS
        ],
    }


def build_interview_raw(
    *,
    session_id: str,
    duration_sec: int,
    turns: list[dict[str, Any]],
    timeouts_or_skips: list[str],
) -> dict[str, Any]:
    """Build canonical 00_interview_raw.json matching voice_onboarding_protocol.md."""
    return {
        "schema_version": PROTOCOL_VERSION,
        "session_id": session_id,
        "duration_sec": max(1, int(duration_sec)),
        "turns": turns,
        "timeouts_or_skips": timeouts_or_skips,
    }


def interview_raw_to_text(interview_raw: dict[str, Any]) -> str:
    """Serialize InterviewRaw turns into tagged text accepted by brandpipe."""
    lines: list[str] = []
    for turn in interview_raw.get("turns") or []:
        if not isinstance(turn, dict):
            continue
        text = str(turn.get("transcript") or "").strip()
        if not text:
            continue
        block_id = str(turn.get("block_id") or "GENERAL")
        qtype = str(turn.get("question_type") or "primary")
        lines.append(f"[{block_id}] ({qtype}) {text}")
    return "\n".join(lines).strip()


def advance_interview_state(
    *,
    current_block_idx: int,
    probed_current_block: bool,
    turns: list[dict[str, Any]],
    timeouts_or_skips: list[str],
    total_time_budget_sec: int,
    elapsed_sec: int,
    user_transcript: str,
    skip: bool = False,
) -> dict[str, Any]:
    """Pure state transition for the 5-minute (300s) 7-block voice onboarding graph."""
    total_blocks = len(VOICE_BLOCKS)
    if current_block_idx >= total_blocks:
        return {
            "done": True,
            "action": "complete",
            "next_block_idx": total_blocks,
            "probed_current_block": False,
            "turns": turns,
            "timeouts_or_skips": timeouts_or_skips,
            "agent_text": COMPLETION_SPEECH,
        }

    block = VOICE_BLOCKS[current_block_idx]
    updated_turns = list(turns)
    updated_skips = list(timeouts_or_skips)
    remaining_sec = max(0, total_time_budget_sec - max(0, elapsed_sec))

    if not skip and user_transcript.strip():
        updated_turns.append(
            {
                "block_id": block.id,
                "question_type": "probe" if probed_current_block else "primary",
                "speaker": "founder",
                "timestamp_ms": max(0, elapsed_sec) * 1000,
                "transcript": user_transcript.strip(),
            }
        )

    # Check hard 5-minute (or custom) cap before probing/continuing
    if elapsed_sec >= total_time_budget_sec:
        start_missing = current_block_idx if (skip or not user_transcript.strip()) else current_block_idx + 1
        for missing_idx in range(start_missing, total_blocks):
            bid = VOICE_BLOCKS[missing_idx].id
            if bid not in updated_skips:
                updated_skips.append(bid)
        return {
            "done": True,
            "action": "complete",
            "next_block_idx": total_blocks,
            "probed_current_block": False,
            "turns": updated_turns,
            "timeouts_or_skips": updated_skips,
            "agent_text": COMPLETION_SPEECH,
        }

    if skip or not user_transcript.strip():
        if block.id not in updated_skips:
            updated_skips.append(block.id)
        next_idx = current_block_idx + 1
        if next_idx >= total_blocks:
            return {
                "done": True,
                "action": "complete",
                "next_block_idx": total_blocks,
                "probed_current_block": False,
                "turns": updated_turns,
                "timeouts_or_skips": updated_skips,
                "agent_text": COMPLETION_SPEECH,
            }
        return {
            "done": False,
            "action": "advance",
            "next_block_idx": next_idx,
            "probed_current_block": False,
            "turns": updated_turns,
            "timeouts_or_skips": updated_skips,
            "agent_text": f"Got it. {VOICE_BLOCKS[next_idx].spoken_prompt}",
        }

    # Anti-buzzword probe (max 1 per block, only while sufficient budget remains)
    if not probed_current_block and remaining_sec > 20 and is_vague_answer(user_transcript):
        return {
            "done": False,
            "action": "probe",
            "next_block_idx": current_block_idx,
            "probed_current_block": True,
            "turns": updated_turns,
            "timeouts_or_skips": updated_skips,
            "agent_text": block.probe_if_vague,
        }

    next_idx = current_block_idx + 1
    if next_idx >= total_blocks:
        return {
            "done": True,
            "action": "complete",
            "next_block_idx": total_blocks,
            "probed_current_block": False,
            "turns": updated_turns,
            "timeouts_or_skips": updated_skips,
            "agent_text": COMPLETION_SPEECH,
        }

    action: Literal["advance", "probe", "complete"] = "advance"
    return {
        "done": False,
        "action": action,
        "next_block_idx": next_idx,
        "probed_current_block": False,
        "turns": updated_turns,
        "timeouts_or_skips": updated_skips,
        "agent_text": f"Clear. {VOICE_BLOCKS[next_idx].spoken_prompt}",
    }


def encode_wav_b64(wav_bytes: bytes) -> str:
    return base64.b64encode(wav_bytes).decode("ascii")


def decode_audio_b64(audio_b64: str) -> bytes:
    cleaned = audio_b64.strip()
    if "," in cleaned and cleaned.startswith("data:"):
        cleaned = cleaned.split(",", 1)[1]
    return base64.b64decode(cleaned)


def parse_json_list(raw: str) -> list[Any]:
    try:
        parsed = json.loads(raw or "[]")
        return parsed if isinstance(parsed, list) else []
    except ValueError:
        return []
