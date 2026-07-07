"""Composition: (category, merchant, trigger, customer?) -> message dict.

Two paths, same output contract:
  - LLM path (preferred): prompt-driven Claude composition optimized for the
    5-dimension rubric. Guarded by timeout; any failure falls back.
  - Template path (fallback): deterministic, penalty-free message. Used when no
    credential is present, the LLM errors/times out, or output fails validation.

The caller (server tick) does resolution and stores/suppresses; this module only
turns a resolved bundle into a validated message dict.
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from . import llm
from .prompt import SYSTEM, build_user_prompt

_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)

_VALID_CTAS = {"binary_yes_no", "open_ended", "multi_choice_slot", "none"}


# --- shared helpers ---------------------------------------------------------

def digest_item(category: dict[str, Any], trigger: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Resolve trigger.payload.top_item_id against category.digest."""
    payload = trigger.get("payload") or {}
    top_id = payload.get("top_item_id")
    if not top_id:
        return None
    for item in category.get("digest", []):
        if item.get("id") == top_id:
            return item
    return None


def _owner_name(merchant: dict[str, Any]) -> str:
    identity = merchant.get("identity", {})
    return identity.get("owner_first_name") or identity.get("name") or "there"


def _strip_urls(text: str) -> str:
    return _URL_RE.sub("", text).replace("  ", " ").strip()


# --- template fallback (from M0) -------------------------------------------

def _active_offer(merchant: dict[str, Any]) -> Optional[str]:
    for o in merchant.get("offers", []):
        if o.get("status") == "active":
            return o.get("title")
    return None


def _template_body(bundle: dict[str, Any]) -> str:
    """Deterministic but SPECIFIC: pulls real numbers from the trigger payload,
    digest, offers, and performance so the fallback still scores on specificity."""
    category, merchant, trigger = bundle["category"], bundle["merchant"], bundle["trigger"]
    customer = bundle.get("customer")
    payload = trigger.get("payload") or {}
    owner = _owner_name(merchant)
    biz = merchant.get("identity", {}).get("name", "your business")
    item = digest_item(category, trigger)

    # --- customer-facing -----------------------------------------------------
    if customer:
        cust = customer.get("identity", {}).get("name", "there")
        offer = _active_offer(merchant)
        slots = payload.get("available_slots") or []
        slot_labels = [s.get("label") for s in slots if s.get("label")]
        if slot_labels:
            slot_txt = " ya ".join(slot_labels[:2])
            price = f" {offer}." if offer else ""
            return (f"Hi {cust}, {biz} here 🙂 Aapka "
                    f"{payload.get('service_due', 'next visit').replace('_', ' ')} due hai. "
                    f"2 slots ready hain: {slot_txt}.{price} "
                    f"Reply 1 ya 2, ya apna time bata dein.")
        return (f"Hi {cust}, {biz} here 🙂 It's time for your "
                f"{trigger.get('kind', 'visit').replace('_', ' ')}."
                + (f" {offer} is on right now." if offer else "")
                + " Reply here and we'll help you book a slot.")

    # --- research / compliance digest ---------------------------------------
    if item:
        source = item.get("source", "")
        return (f"{owner}, quick one — {item.get('title', 'a new update')}. "
                f"{item.get('summary', '')} "
                + (f"— {source}. " if source else "")
                + "Want me to pull the details + draft something you can share?")

    # --- performance dip/spike ----------------------------------------------
    perf = merchant.get("performance", {})
    delta = (perf.get("delta_7d") or {})
    kind = trigger.get("kind", "")
    if "dip" in kind and delta:
        metric = payload.get("metric", "calls")
        pct = payload.get("delta_pct")
        pct_txt = f"{int(pct*100)}%" if isinstance(pct, (int, float)) else "sharply"
        return (f"{owner}, heads-up on {biz}: {metric} down {pct_txt} week-on-week. "
                f"Likely fixable this week — want me to draft one move to recover it?")

    # --- generic merchant nudge (still anchored on a real number) -----------
    offer = _active_offer(merchant)
    return (f"{owner}, {biz} did {perf.get('views', 'a lot of')} views in the last "
            f"{perf.get('window_days', 30)} days but only {perf.get('calls', 'a few')} calls. "
            + (f"Your '{offer}' could convert more of those — " if offer else "")
            + "want me to suggest one move to lift calls this week?")


def _template_compose(bundle: dict[str, Any]) -> dict[str, Any]:
    body = _strip_urls(_template_body(bundle))
    trigger = bundle["trigger"]
    customer = bundle.get("customer")
    kind = trigger.get("kind", "")
    payload = trigger.get("payload") or {}
    if customer and (payload.get("available_slots")):
        cta = "multi_choice_slot"
    elif customer or "dip" in kind or "renewal" in kind:
        cta = "binary_yes_no"
    else:
        cta = "open_ended"
    return {
        "body": body,
        "cta": cta,
        "rationale": (f"Deterministic composition for kind={kind}, anchored on "
                      f"context numbers (fallback path)."),
    }


# --- LLM path ---------------------------------------------------------------

def _parse_llm_json(raw: str) -> Optional[dict[str, Any]]:
    """Extract the JSON object from the model output; tolerate stray prose."""
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        raw = raw[raw.find("{"):] if "{" in raw else raw
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group())
    except json.JSONDecodeError:
        return None


def _llm_compose(bundle: dict[str, Any]) -> Optional[dict[str, Any]]:
    category, merchant, trigger = bundle["category"], bundle["merchant"], bundle["trigger"]
    customer = bundle.get("customer")
    user = build_user_prompt(category, merchant, trigger, customer,
                             digest_item(category, trigger))
    try:
        raw = llm.complete(user, SYSTEM)
    except Exception:
        return None

    data = _parse_llm_json(raw)
    if not data:
        return None

    # Tolerate common key aliases some models emit instead of "body".
    body_raw = (data.get("body") or data.get("message")
                or data.get("text") or data.get("whatsapp") or "")
    body = _strip_urls(str(body_raw).strip())
    if not body:
        return None  # empty body would score as malformed

    cta = data.get("cta", "open_ended")
    if cta not in _VALID_CTAS:
        cta = "open_ended"

    rationale = data.get("rationale", "")
    if isinstance(rationale, dict):  # some models emit a structured rationale
        rationale = "; ".join(f"{k}: {v}" for k, v in rationale.items())
    rationale = str(rationale).strip() or f"Composed for kind={trigger.get('kind')}."

    return {"body": body, "cta": cta, "rationale": rationale}


# --- public API -------------------------------------------------------------

def compose(bundle: dict[str, Any]) -> dict[str, Any]:
    """Return the composed-message dict. Prefers the LLM; always returns a
    valid, URL-free, non-empty message via the template fallback."""
    trigger = bundle["trigger"]
    merchant = bundle["merchant"]
    customer = bundle.get("customer")

    result = None
    if llm.available():
        result = _llm_compose(bundle)
    if result is None:
        result = _template_compose(bundle)

    send_as = "merchant_on_behalf" if customer else "vera"
    return {
        "body": result["body"],
        "cta": result["cta"],
        "send_as": send_as,
        "suppression_key": trigger.get("suppression_key", ""),
        "template_name": ("merchant_on_behalf_v1" if customer else "vera_generic_v1"),
        "template_params": [_owner_name(merchant), result["body"]],
        "rationale": result["rationale"],
    }
