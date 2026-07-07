# Vera — magicpin Merchant AI Assistant (candidate submission)

A stateful FastAPI bot implementing the 5-endpoint judge contract
(`challenge-testing-brief.md`). It composes merchant- and customer-facing
WhatsApp messages from the 4-context framework and handles multi-turn replies.

## Run

```bash
pip install -r requirements.txt
export ANTHROPIC_AUTH_TOKEN=...        # composer credential (Anthropic-compatible)
export ANTHROPIC_BASE_URL=...          # optional; default api.anthropic.com
uvicorn bot:app --host 0.0.0.0 --port 8080
```

Optional env: `VERA_COMPOSER_MODEL` (default `claude-haiku-4-5-20251001`; set to
`claude-sonnet-4-6` for higher quality when latency budget allows).

## Endpoints

`POST /v1/context` (version-aware, idempotent) · `POST /v1/tick` (proactive
sends) · `POST /v1/reply` (send/wait/end) · `GET /v1/healthz` · `GET /v1/metadata`.

## Approach

- **Modular** (`app/`): `store` (version-aware context + conversation state),
  `composer` (message generation), `replies` (reply routing), `server` (wiring).
- **Composition** resolves `trigger → merchant → category → customer?`, then
  dereferences the trigger's digest item so the specificity anchor (numbers,
  source) is always present. Prompt encodes the 5 scoring dimensions, compulsion
  levers, and anti-patterns directly.
- **Two-path reliability**: prefers the LLM composer; on any error/timeout falls
  back to a **deterministic, context-specific** template (pulls real slots,
  prices, deltas) — so a flaky gateway never yields a generic or empty message.
  `send_as` is `merchant_on_behalf` iff a customer is present.
- **Reply routing** (heuristic, instant): auto-reply detection (nudge→wait→end),
  intent-accept → action mode (never re-qualify), hostile/opt-out → end,
  out-of-scope → decline+redirect.
- **Guardrails**: URL stripping, empty-body suppression, anti-repetition,
  per-trigger suppression, CTA/schema validation.
- **Adaptation**: always reads the latest stored context version, so mid-test
  context injections are picked up for free.

## Tradeoffs / what would help

Single action per tick keeps one compose within budget under gateway latency.
A faster/more reliable composer endpoint would let the LLM path fire every time
(the deterministic fallback is the score floor, not the ceiling). More explicit
per-trigger payloads (e.g. competitor names, exact deltas) would raise
specificity further.
