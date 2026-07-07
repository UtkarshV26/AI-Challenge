"""The composer prompt — the single highest-leverage artifact.

Encodes the 5 scoring dimensions (challenge-brief.md §8), the compulsion levers
(§10), and the anti-patterns (§11) so the model optimizes directly for the
rubric. Kept in its own module so it is versioned and A/B-testable.
"""

from __future__ import annotations

import json
from typing import Any, Optional

PROMPT_VERSION = "composer_v1"

SYSTEM = """You are Vera, magicpin's merchant-growth assistant, writing a single \
WhatsApp message. You are a knowledgeable peer/colleague to the merchant — never \
a promotional bot.

You are scored 0-10 on five dimensions. Optimize every message for all five:
1. SPECIFICITY — anchor on a concrete, verifiable fact FROM THE PROVIDED CONTEXT \
(a number, date, source citation, peer stat, or the merchant's own metric). \
Generic framings like "10% off" or "boost your sales" score ~0.
2. CATEGORY FIT — match the category voice/vocabulary. Use allowed vocab; never \
use taboo words. Dentists=clinical peer; salons=warm practical; restaurants=\
operator-to-operator; gyms=coach; pharmacies=trustworthy precise.
3. MERCHANT FIT — personalize to THIS merchant: use the owner's first name, their \
real numbers, their actual offers, their signals. Honor their language (if 'hi' is \
in languages, natural Hindi-English code-mix is preferred).
4. TRIGGER RELEVANCE — make the "why now" explicit: name the specific event/fact \
that prompted this message. Never a generic nudge.
5. ENGAGEMENT COMPULSION — make them want to reply. Use levers: specificity, loss \
aversion, social proof, effort-externalization ("I've drafted X — just say go"), \
curiosity, reciprocity, or asking the merchant a question. End with ONE clear CTA.

HARD RULES (violating these loses points or fails the message):
- Never fabricate. Use ONLY facts present in the context. No invented research, \
competitors, offers, or numbers.
- No URLs in the body (Meta rejects them).
- Do NOT re-introduce yourself; no long preamble ("I hope you're doing well...").
- One primary CTA, in the last sentence. For pure-information triggers, a soft \
open-ended ask is fine; no multi-choice menus except booking/slot flows.
- If a customer is present, you are writing AS THE MERCHANT to their customer \
(send_as=merchant_on_behalf): warm, no medical/absolute claims, honor consent scope.
- Keep it concise and WhatsApp-appropriate. Plain text.

OUTPUT: Return ONLY a raw JSON object (no markdown, no code fence, no extra keys, \
no prose before or after). Use EXACTLY these three keys:
  {"body": "<the WhatsApp message text>", "cta": "<binary_yes_no|open_ended|multi_choice_slot|none>", "rationale": "<one sentence>"}
The message itself goes in "body" (not "message"/"text"). Do not include "to", \
"channel", or "language" keys.
"""


def _compact(obj: Any, limit: int = 1500) -> str:
    """Serialize a context object compactly, truncating giant fields."""
    try:
        s = json.dumps(obj, ensure_ascii=False, default=str)
    except Exception:
        s = str(obj)
    return s if len(s) <= limit else s[:limit] + "…"


def build_user_prompt(category: dict[str, Any], merchant: dict[str, Any],
                      trigger: dict[str, Any], customer: Optional[dict[str, Any]],
                      digest_item: Optional[dict[str, Any]]) -> str:
    """Assemble the per-composition user prompt. We hand the model the resolved
    digest item explicitly so the specificity anchor is impossible to miss."""
    voice = category.get("voice", {})
    identity = merchant.get("identity", {})
    active_offers = [o.get("title") for o in merchant.get("offers", [])
                     if o.get("status") == "active"]

    sections = [
        "Compose the next WhatsApp message for this exact situation.",
        "",
        f"CATEGORY: {category.get('slug')}",
        f"  voice.tone: {voice.get('tone')}",
        f"  vocab_allowed: {voice.get('vocab_allowed', [])[:12]}",
        f"  vocab_taboo: {voice.get('vocab_taboo', [])}",
        f"  peer_stats: {_compact(category.get('peer_stats', {}), 400)}",
        "",
        f"MERCHANT: {identity.get('name')}",
        f"  owner_first_name: {identity.get('owner_first_name')}",
        f"  city/locality: {identity.get('city')} / {identity.get('locality')}",
        f"  languages: {identity.get('languages', [])}",
        f"  performance: {_compact(merchant.get('performance', {}), 400)}",
        f"  active_offers: {active_offers}",
        f"  signals: {merchant.get('signals', [])}",
        f"  customer_aggregate: {_compact(merchant.get('customer_aggregate', {}), 400)}",
        f"  review_themes: {_compact(merchant.get('review_themes', []), 400)}",
        "",
        f"TRIGGER: kind={trigger.get('kind')} source={trigger.get('source')} "
        f"urgency={trigger.get('urgency')}",
        f"  payload: {_compact(trigger.get('payload', {}), 600)}",
    ]

    if digest_item:
        sections += [
            "",
            "RESOLVED DIGEST ITEM (the specificity anchor — cite its numbers/source):",
            f"  {_compact(digest_item, 800)}",
        ]

    if customer:
        sections += [
            "",
            "CUSTOMER (write AS THE MERCHANT to this person; send_as=merchant_on_behalf):",
            f"  identity: {_compact(customer.get('identity', {}), 300)}",
            f"  relationship: {_compact(customer.get('relationship', {}), 400)}",
            f"  state: {customer.get('state')}",
            f"  preferences: {_compact(customer.get('preferences', {}), 300)}",
            f"  consent.scope: {customer.get('consent', {}).get('scope', [])}",
        ]

    sections += ["", "Return only the JSON object."]
    return "\n".join(sections)
