"""FastAPI wiring of the 5 endpoints.

Contract source of truth: challenge-testing-brief.md §2 and
examples/api-call-examples.md. Each handler is thin — state lives in
app.store, message logic in app.composer / app.replies.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from . import config
from .composer import compose
from .replies import handle_reply
from .schemas import (
    ContextPush,
    HealthResponse,
    MetadataResponse,
    ReplyRequest,
    TickRequest,
)
from .store import ContextStore, ConversationStore

app = FastAPI(title="Vera Merchant Assistant", version=config.VERSION)

_START = time.time()
contexts = ContextStore()
conversations = ConversationStore()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


# --- POST /v1/context -------------------------------------------------------

@app.post("/v1/context")
async def push_context(body: ContextPush):
    accepted, current = contexts.upsert(
        body.scope, body.context_id, body.version, body.payload
    )
    if not accepted:
        return JSONResponse(
            status_code=409,
            content={
                "accepted": False,
                "reason": "stale_version",
                "current_version": current,
            },
        )
    return {
        "accepted": True,
        "ack_id": f"ack_{body.context_id}_v{body.version}",
        "stored_at": _now_iso(),
    }


# --- POST /v1/tick ----------------------------------------------------------

@app.post("/v1/tick")
async def tick(body: TickRequest):
    # 1. Resolve + filter (fast, in-memory) up to the per-tick action cap.
    selected: list[dict] = []
    for trigger_id in body.available_triggers:
        if len(selected) >= config.MAX_ACTIONS_PER_TICK:
            break
        bundle = contexts.resolve_bundle(trigger_id)
        if not bundle:
            continue  # trigger/merchant/category not loaded yet
        supp_key = bundle["trigger"].get("suppression_key", "")
        if conversations.suppression_seen(supp_key):
            continue  # already sent; restraint is rewarded
        selected.append({"trigger_id": trigger_id, "bundle": bundle})

    if not selected:
        return {"actions": []}

    # 2. Compose concurrently (composer may call the LLM; run off the event
    #    loop so several composes overlap and we stay under the tick budget).
    composed_list = await asyncio.gather(
        *(asyncio.to_thread(compose, s["bundle"]) for s in selected)
    )

    # 3. Assemble actions + record state.
    actions: list[dict] = []
    for sel, composed in zip(selected, composed_list):
        if not composed.get("body"):
            continue  # never emit an empty body
        bundle = sel["bundle"]
        trigger_id = sel["trigger_id"]
        merchant_id = bundle["merchant"]["merchant_id"]
        customer_id = (bundle.get("customer") or {}).get("customer_id")
        conv_id = f"conv_{merchant_id}_{trigger_id}"

        actions.append({
            "conversation_id": conv_id,
            "merchant_id": merchant_id,
            "customer_id": customer_id,
            "send_as": composed["send_as"],
            "trigger_id": trigger_id,
            "template_name": composed["template_name"],
            "template_params": composed["template_params"],
            "body": composed["body"],
            "cta": composed["cta"],
            "suppression_key": composed["suppression_key"],
            "rationale": composed["rationale"],
        })
        conversations.get_or_create(conv_id, merchant_id, customer_id)
        conversations.record_sent(conv_id, composed["body"])
        conversations.mark_suppression(bundle["trigger"].get("suppression_key", ""))

    return {"actions": actions}


# --- POST /v1/reply ---------------------------------------------------------

@app.post("/v1/reply")
async def reply(body: ReplyRequest):
    conv = conversations.record_inbound(
        body.conversation_id, body.from_role, body.message
    )
    conv.merchant_id = conv.merchant_id or body.merchant_id
    conv.customer_id = conv.customer_id or body.customer_id

    party_id = body.customer_id or body.merchant_id or conv.merchant_id
    result = handle_reply(conv, body.message, party_id, conversations)

    if result.get("action") == "send" and result.get("body"):
        conversations.record_sent(body.conversation_id, result["body"])
    if result.get("action") == "end":
        conversations.mark_ended(body.conversation_id)

    return result


# --- GET /v1/healthz --------------------------------------------------------

@app.get("/v1/healthz")
async def healthz():
    return {
        "status": "ok",
        "uptime_seconds": int(time.time() - _START),
        "contexts_loaded": contexts.counts(),
    }


# --- GET /v1/metadata -------------------------------------------------------

@app.get("/v1/metadata")
async def metadata():
    return {
        "team_name": config.TEAM_NAME,
        "team_members": config.TEAM_MEMBERS,
        "model": config.MODEL,
        "approach": config.APPROACH,
        "contact_email": config.CONTACT_EMAIL,
        "version": config.VERSION,
        "submitted_at": config.SUBMITTED_AT,
    }
