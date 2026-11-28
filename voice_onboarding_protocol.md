# 10-Minute Zero-Input AI Voice Onboarding Protocol

* **Author:** M3rlinius
* **Date:** 2026-11-29
* **Purpose:** Machine-readable interview protocol for an automated AI voice agent to extract raw, non-branding operational data from a founder who starts with nothing else, and feed it directly into `01_profile.json`.

---

## 1. Core Design Rules (For the Voice Agent)

1. **Ban branding questions:** Never ask about logos, colors, "brand values," or "mission statements." Ask only about concrete product mechanics, real procedures, customer moments, and deliberate refusals.
2. **TTS-safe phrasing:** Every spoken prompt is 1–2 short sentences (under 25 words), zero bullet lists, zero jargon.
3. **Anti-buzzword rule:** If the founder answers with abstract adjectives (e.g., *"fast," "innovative," "customer-first," "seamless"*), fire the block's `probe_if_vague` once to force a concrete example.
4. **Hard 600-second time cap:** Track elapsed time. Each block has a strict `time_budget_sec`. Maximum 1 follow-up probe per block. If time runs out or the founder doesn't know, tag the slot `low_confidence: true` and advance.
5. **No validation fluff:** Acknowledge briefly (*"Got it," "Clear"*) and move to the next question.

---

## 2. Machine-Readable Interview State Machine (YAML)

An AI voice orchestrator (e.g., LiveKit / Vapi / Pipecat / Gemini Live API) can ingest this block directly as its conversation graph:

```yaml
protocol_version: "1.0"
total_time_budget_sec: 600
max_probes_per_block: 1
output_artifact: "00_interview_raw.json"
downstream_target: "01_profile.json"

blocks:
  - id: "B1_VALUE_AND_MECHANIC"
    time_budget_sec: 90
    target_slots:
      - "product_core_value"
      - "sector_signal"
    spoken_prompt: >-
      Forget branding for ten minutes. In plain words, what concrete thing do you
      build or do, and what changes for the customer after they use it?
    probe_if_vague: >-
      Give me one concrete example of what the user actually does or sees in the
      first two minutes.
    exit_condition: "Contains a concrete artifact/service and an observable customer outcome."
    fallback_on_timeout: "Mark product_core_value as low_confidence and proceed."

  - id: "B2_TARGET_AND_TRIGGER"
    time_budget_sec: 90
    target_slots:
      - "target_group"
      - "switching_trigger"
    spoken_prompt: >-
      Who specifically feels this problem badly enough to pay or switch today,
      and what usually breaks right before they look for you?
    probe_if_vague: >-
      Think of one real person or role—what job title or daily situation are they in?
    exit_condition: "Identifies a specific buyer/user role and a concrete pain trigger."
    fallback_on_timeout: "Infer target_group from B1; flag target_group as low_confidence."

  - id: "B3_INTERNAL_PROCEDURE"
    time_budget_sec: 100
    target_slots:
      - "operational_procedures"
      - "costly_signals"
    spoken_prompt: >-
      How do you actually build, deliver, or verify quality behind the scenes?
      Name one step in your process that takes extra effort but you insist on doing.
    probe_if_vague: >-
      If I watched your team work for one hour, what habit or rule would I notice first?
    exit_condition: "Captures at least one verifiable internal procedure or engineering/service habit."
    fallback_on_timeout: "Flag operational_procedures as sparse; note weak costly-signaling evidence."

  - id: "B4_DELIBERATE_REFUSALS"
    time_budget_sec: 90
    target_slots:
      - "non_negotiable_refusals"
      - "usp_delta_signals"
    spoken_prompt: >-
      What is standard in your industry that you deliberately refuse to do,
      or that annoys you about how competitors operate?
    probe_if_vague: >-
      What shortcut could make you more money faster that you would still say no to?
    exit_condition: "Captures at least one explicit boundary or anti-pattern vs. sector incumbents."
    fallback_on_timeout: "Mark usp_delta_signals as low_confidence (higher sector conformity expected)."

  - id: "B5_REAL_PROOF_AND_TRADEOFF"
    time_budget_sec: 90
    target_slots:
      - "honest_tradeoffs"
      - "trust_evidence"
    spoken_prompt: >-
      What is your product intentionally worse at so it can be better at the main thing,
      and why should a skeptical customer trust your claim?
    probe_if_vague: >-
      Who should definitely NOT buy your product?
    exit_condition: "Captures an explicit product tradeoff or disqualifier (strong trust signal)."
    fallback_on_timeout: "Mark honest_tradeoffs as low_confidence and proceed."

  - id: "B6_EMOTIONAL_AFTERSTATE"
    time_budget_sec: 80
    target_slots:
      - "user_emotional_state"
      - "tone_register_hints"
    spoken_prompt: >-
      When a customer finishes using your product, what feeling should replace their
      frustration—calm relief, control, excitement, or something else?
    probe_if_vague: >-
      If your product were a person explaining a problem to a friend, how would they talk?
    exit_condition: "Captures target emotional shift and natural communication register."
    fallback_on_timeout: "Infer tone_register_hints from founder's own speech style in B1–B5."

  - id: "B7_META_AND_WRAP"
    time_budget_sec: 60
    target_slots:
      - "company_name_optional"
      - "familiarity_vs_usp_preference"
    spoken_prompt: >-
      Last two quick ones: do you already have a working name, and right now do you
      want to look familiar and safe in your market, or noticeably different?
    probe_if_vague: >-
      On a zero to one hundred scale—zero is pure industry standard, one hundred is
      total outlier—where does your gut sit?
    exit_condition: "Captures optional name and initial 0-100 slider seed (default: auto green-zone midpoint)."
    fallback_on_timeout: "Set company_name_optional=null and slider_seed=auto_green_zone."
```

---

## 3. Data Ingestion Contract: From Voice to `01_profile.json`

### Step A — Voice Session Output (`00_interview_raw.json`)
The voice agent writes one structured JSON object at call end (no post-hoc guessing of which question was answered):

```json
{
  "schema_version": "1.0",
  "session_id": "uuid",
  "duration_sec": 542,
  "turns": [
    {
      "block_id": "B3_INTERNAL_PROCEDURE",
      "question_type": "primary | probe",
      "speaker": "founder",
      "timestamp_ms": 214500,
      "transcript": "We test every sensor unit for 48 hours in a thermal chamber before shipping..."
    }
  ],
  "timeouts_or_skips": ["B5_REAL_PROOF_AND_TRADEOFF"]
}
```

### Step B — Ingestion & Extraction Pipeline (`00_interview_raw.json` → `01_profile.json`)
1. **Transcript Normalization:** Concatenate founder turns grouped by `block_id`, keeping `turn_id` and `timestamp_ms` for exact provenance. Strip filler words only for analysis—keep raw quotes verbatim for citations.
2. **Structured Extraction (1 Pydantic LLM call):** Map each `block_id` directly into `01_profile.json`:
   * `B1 + B2` → `inferred_sector`, `target_group`, `product_core_value`, `switching_trigger`
   * `B3 + B4 + B5` → `inferred_product_beliefs[]`, where **every belief MUST carry** `{claim, source_block_id, verbatim_quote, confidence}`
   * `B6` → `target_emotional_state`, `speech_register_signals` (extracted both from *what* the founder said and *how* they phrased it across B1–B5)
   * `B7` → `working_name` (optional), `initial_slider_seed` (or `null` → auto-center in the green `1–2σ` band)
3. **Confidence & Sparsity Tagging (deterministic):**
   * Any block in `timeouts_or_skips`, or any founder answer under 20 words, automatically flags its target slot in `low_confidence_assumptions[]`.
   * Those flagged slots are surfaced in the UI as the highlighted optional correction chips (without blocking first-pass visual generation).
4. **Hand-off to Brand Synthesis:**
   * `01_profile.json` is saved immutably.
   * Downstream stages (`02_brand_dna.json` → `zlib` NCD + Delta-E green-zone calculation → deterministic Brand Board) run automatically with zero extra user input.

---

## 4. Hackathon Demo Note (Fallback)

For the hackathon MVP, a live voice call is optional: the exact same `00_interview_raw.json` schema accepts either (a) live AI voice transcript output, (b) a pasted plain-text interview transcript, or (c) a pre-recorded demo interview fixture—so the core branding pipeline never depends on voice API uptime during a live pitch.
