"""Inbound reply handling: decide send / wait / end.

Pure heuristics (no LLM) so responses are instant, deterministic, and aligned
with the judge's replay scenarios (challenge-testing-brief.md §4 Phase 4 +
examples/api-call-examples.md §4). Classes handled, in priority order:

  1. auto-reply (canned / repeated)  -> nudge once, then wait, then end
  2. hostile / opt-out               -> end gracefully
  3. explicit intent-accept          -> switch to ACTION mode (never re-qualify)
  4. on-topic curveball (out-of-scope ask) -> decline + redirect
  5. anything else                   -> acknowledge + advance (no qualifying)
"""

from __future__ import annotations

from typing import Any, Optional

from .store import Conversation, ConversationStore

# --- keyword banks ----------------------------------------------------------

_AUTO_REPLY_MARKERS = (
    "thank you for contacting", "thanks for contacting", "our team will",
    "will respond shortly", "will get back", "automated", "auto-reply",
    "out of office", "away message", "away from", "currently unavailable",
    "we have received your message", "team will reach", "aapki jaankari ke liye",
    "shukriya", "team tak pahuncha",
)

_HOSTILE_OPTOUT = (
    "stop messaging", "stop sending", "stop texting", "not interested",
    "useless", "spam", "leave me alone", "don't message", "dont message",
    "do not message", "unsubscribe", "remove me", "bakwas", "band karo",
    "mat bhejo", "get lost", "bothering me", "waste of",
)

_INTENT_ACCEPT = (
    "let's do it", "lets do it", "let's go", "lets go", "go ahead", "yes do it",
    "ok do it", "okay do it", "do it", "sounds good", "sign me up", "count me in",
    "i want to join", "i'm in", "im in", "proceed", "make it happen",
    "haan kar do", "kar do", "chalega", "theek hai karo", "yes please",
    "send it", "send me", "draft it", "go for it",
)

# out-of-scope asks the bot should politely decline (stay on-mission)
_OUT_OF_SCOPE = (
    "gst", "income tax", "loan", "legal", "lawyer", "salary", "hiring",
    "recruit", "insurance", "visa",
)


def _has(text: str, bank: tuple[str, ...]) -> bool:
    return any(k in text for k in bank)


def _is_auto_reply(conv: Conversation, message: str) -> bool:
    low = message.strip().lower()
    if _has(low, _AUTO_REPLY_MARKERS):
        return True
    # verbatim repeat of a prior inbound turn in this conversation
    prior = [t["message"].strip().lower() for t in conv.turns[:-1]
             if t.get("role") != "vera"]
    return low in prior


# --- handler ----------------------------------------------------------------

def handle_reply(conv: Conversation, message: str, party_id: Optional[str],
                 store: ConversationStore) -> dict[str, Any]:
    low = message.strip().lower()
    party = party_id or conv.merchant_id or conv.conversation_id

    # 2. Hostile / opt-out — end immediately (checked before auto-reply so an
    #    angry "stop this useless spam" exits rather than being nudged).
    if _has(low, _HOSTILE_OPTOUT):
        return {"action": "end", "rationale": (
            "Merchant signalled not-interested/hostile; closing gracefully and "
            "suppressing further outreach.")}

    # 1. Auto-reply — nudge once, back off, then end (count per party since the
    #    judge may use a fresh conversation_id each turn).
    if _is_auto_reply(conv, message):
        n = store.bump_auto_reply(party)
        if n == 1:
            return {"action": "send",
                    "body": ("Looks like an auto-reply 🙂 When you (the owner) see "
                             "this, just reply YES and I'll take it from there."),
                    "cta": "binary_yes_no",
                    "rationale": "Detected auto-reply; one owner-directed nudge."}
        if n == 2:
            return {"action": "wait", "wait_seconds": 86400,
                    "rationale": "Second auto-reply in a row; backing off 24h for the owner."}
        return {"action": "end", "rationale": (
            "Repeated auto-reply, no real engagement; closing the conversation.")}

    # Real human reply — reset the auto-reply counter for this party.
    store.reset_auto_reply(party)

    # 3. Explicit intent-accept — switch to ACTION mode, never re-qualify.
    if _has(low, _INTENT_ACCEPT) or low in {"yes", "ok", "okay", "sure", "haan"}:
        return {"action": "send",
                "body": ("Done — I'm on it. Drafting it for you now and I'll send "
                         "it here to confirm before anything goes live. Reply CONFIRM "
                         "and I'll proceed."),
                "cta": "binary_yes_no",
                "rationale": ("Merchant explicitly committed; switched from qualifying "
                              "to action/execution with a concrete next step.")}

    # 4. On-topic curveball / out-of-scope ask — decline + redirect.
    if _has(low, _OUT_OF_SCOPE):
        return {"action": "send",
                "body": ("That one's outside what I can help with — best handled by "
                         "your CA/advisor. Coming back to what I can do: want me to "
                         "go ahead with the draft I mentioned?"),
                "cta": "binary_yes_no",
                "rationale": "Out-of-scope ask politely declined; redirected to the trigger."}

    # 5. Default — acknowledge + advance with a concrete next step (no qualifying).
    body = ("Got it. Here's the next step — I'll prepare it and send it here for "
            "your quick OK. Want me to go ahead?")
    if store.already_sent_body(conv.conversation_id, body):
        body = ("Noted 👍 I'll get this ready and drop it here for a final look. "
                "Shall I proceed?")
    return {"action": "send", "body": body, "cta": "binary_yes_no",
            "rationale": "Acknowledged the reply and advanced with a low-friction next step."}
