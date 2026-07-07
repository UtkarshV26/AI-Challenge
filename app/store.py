"""In-memory, version-aware state.

The brief permits in-memory storage (no restarts during a test). Two stores:

- ContextStore: idempotent on (scope, context_id); a higher version replaces
  atomically, an equal/lower version is rejected. Always reading the latest
  version is what earns the Phase-3 "adaptive context injection" bonus for free.
- ConversationStore: per-conversation turn log + sent-message history, used by
  reply handling (auto-reply / repetition detection) and tick suppression.

Both are guarded by a lock so concurrent judge calls (≤10 req/s) are safe.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class StoredContext:
    version: int
    payload: dict[str, Any]


class ContextStore:
    def __init__(self) -> None:
        self._data: dict[tuple[str, str], StoredContext] = {}
        self._lock = threading.RLock()

    def upsert(self, scope: str, context_id: str, version: int,
               payload: dict[str, Any]) -> tuple[bool, Optional[int]]:
        """Return (accepted, current_version_if_rejected).

        Rejects if we already hold an equal-or-higher version (idempotent).
        """
        with self._lock:
            existing = self._data.get((scope, context_id))
            if existing and existing.version >= version:
                return False, existing.version
            self._data[(scope, context_id)] = StoredContext(version, payload)
            return True, None

    def get(self, scope: str, context_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            entry = self._data.get((scope, context_id))
            return entry.payload if entry else None

    def counts(self) -> dict[str, int]:
        counts = {"category": 0, "merchant": 0, "customer": 0, "trigger": 0}
        with self._lock:
            for (scope, _cid) in self._data:
                counts[scope] = counts.get(scope, 0) + 1
        return counts

    # --- resolution helpers (trigger -> merchant -> category -> customer) ---

    def resolve_bundle(self, trigger_id: str) -> Optional[dict[str, Any]]:
        """Assemble the 4-context bundle for a trigger id, or None if the
        trigger (or its merchant/category) isn't loaded yet."""
        trigger = self.get("trigger", trigger_id)
        if not trigger:
            return None

        merchant_id = trigger.get("merchant_id")
        merchant = self.get("merchant", merchant_id) if merchant_id else None
        if not merchant:
            return None

        category_slug = merchant.get("category_slug")
        category = self.get("category", category_slug) if category_slug else None
        if not category:
            return None

        customer = None
        customer_id = trigger.get("customer_id")
        if customer_id:
            customer = self.get("customer", customer_id)

        return {
            "trigger": trigger,
            "merchant": merchant,
            "category": category,
            "customer": customer,
        }


@dataclass
class Conversation:
    conversation_id: str
    merchant_id: Optional[str] = None
    customer_id: Optional[str] = None
    turns: list[dict[str, Any]] = field(default_factory=list)   # {role, message}
    sent_bodies: list[str] = field(default_factory=list)        # what we've sent
    ended: bool = False


class ConversationStore:
    def __init__(self) -> None:
        self._data: dict[str, Conversation] = {}
        self._sent_suppression_keys: set[str] = set()
        self._auto_reply_count: dict[str, int] = {}   # merchant/customer id -> canned hits
        self._lock = threading.RLock()

    def get_or_create(self, conversation_id: str, merchant_id: Optional[str] = None,
                      customer_id: Optional[str] = None) -> Conversation:
        with self._lock:
            conv = self._data.get(conversation_id)
            if conv is None:
                conv = Conversation(conversation_id, merchant_id, customer_id)
                self._data[conversation_id] = conv
            return conv

    def record_inbound(self, conversation_id: str, role: str, message: str) -> Conversation:
        with self._lock:
            conv = self.get_or_create(conversation_id)
            conv.turns.append({"role": role, "message": message})
            return conv

    def record_sent(self, conversation_id: str, body: str) -> None:
        with self._lock:
            conv = self.get_or_create(conversation_id)
            conv.sent_bodies.append(body)

    def already_sent_body(self, conversation_id: str, body: str) -> bool:
        with self._lock:
            conv = self._data.get(conversation_id)
            return bool(conv and body in conv.sent_bodies)

    def mark_ended(self, conversation_id: str) -> None:
        with self._lock:
            conv = self.get_or_create(conversation_id)
            conv.ended = True

    # --- trigger-level suppression (dedup across ticks) ---------------------

    def suppression_seen(self, key: str) -> bool:
        if not key:
            return False
        with self._lock:
            return key in self._sent_suppression_keys

    def mark_suppression(self, key: str) -> None:
        if not key:
            return
        with self._lock:
            self._sent_suppression_keys.add(key)

    # --- auto-reply counter (per merchant/customer, survives new conv ids) ---

    def bump_auto_reply(self, party_id: str) -> int:
        with self._lock:
            self._auto_reply_count[party_id] = self._auto_reply_count.get(party_id, 0) + 1
            return self._auto_reply_count[party_id]

    def reset_auto_reply(self, party_id: str) -> None:
        with self._lock:
            self._auto_reply_count.pop(party_id, None)
