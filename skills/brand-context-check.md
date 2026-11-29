---
name: brand-context-check
description: Use before writing or approving any customer-facing text. Loads the company brand context and checks the draft against it.
---

# Brand context check

Run this before you send, publish or approve copy.

## Steps

1. Call `GET /api/v1/employee/context` (or the MCP tool `get_brand_context`). Read the profile, the voice blocks and the colour and font blocks.
2. Read every file in `skills/` and `guidelines/` that the employee endpoint lists.
3. Compare the draft with the brand:
   - Tone: does it match `voice / tone_of_voice`?
   - Words: does it use anything listed under `voice / dos_and_donts` as a don't?
   - Visuals: do named colours and fonts match the brand profile?
4. If something is missing from the context, do not guess. Say which block is missing.
5. If the draft needs a brand change, send `POST /api/v1/employee/requests` with a reason. An admin approves it.

## Output

Return three lines: verdict (ok / revise), the concrete issues with the exact words, and the missing context blocks.
