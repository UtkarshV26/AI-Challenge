"""Pydantic models for the 5-endpoint contract.

Shapes mirror `challenge-testing-brief.md` §2-3 and `examples/api-call-examples.md`.
Request models are permissive on optional fields so a slightly-varied judge
payload never 422s us into an operational penalty; response models are explicit
so we always emit the schema the judge scores against.
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

# --- Scope enum -------------------------------------------------------------

Scope = Literal["category", "merchant", "customer", "trigger"]


# --- POST /v1/context -------------------------------------------------------

class ContextPush(BaseModel):
    scope: Scope
    context_id: str
    version: int
    payload: dict[str, Any]
    delivered_at: Optional[str] = None


class ContextAccepted(BaseModel):
    accepted: bool = True
    ack_id: str
    stored_at: str


class ContextRejected(BaseModel):
    accepted: bool = False
    reason: str
    current_version: Optional[int] = None
    details: Optional[str] = None


# --- POST /v1/tick ----------------------------------------------------------

class TickRequest(BaseModel):
    now: str
    available_triggers: list[str] = Field(default_factory=list)


class Action(BaseModel):
    """One proactive outbound message."""

    conversation_id: str
    merchant_id: str
    customer_id: Optional[str] = None
    send_as: Literal["vera", "merchant_on_behalf"] = "vera"
    trigger_id: str
    template_name: str = "vera_generic_v1"
    template_params: list[str] = Field(default_factory=list)
    body: str
    cta: str = "open_ended"
    suppression_key: str = ""
    rationale: str = ""


class TickResponse(BaseModel):
    actions: list[Action] = Field(default_factory=list)


# --- POST /v1/reply ---------------------------------------------------------

class ReplyRequest(BaseModel):
    conversation_id: str
    merchant_id: Optional[str] = None
    customer_id: Optional[str] = None
    from_role: str = "merchant"
    message: str
    received_at: Optional[str] = None
    turn_number: int = 1


class ReplyResponse(BaseModel):
    """Exactly one of the three action shapes.

    - action=send  -> body (+ cta) required
    - action=wait  -> wait_seconds required
    - action=end   -> rationale only
    """

    action: Literal["send", "wait", "end"]
    body: Optional[str] = None
    cta: Optional[str] = None
    wait_seconds: Optional[int] = None
    rationale: str = ""


# --- GET /v1/healthz --------------------------------------------------------

class HealthResponse(BaseModel):
    status: str = "ok"
    uptime_seconds: int
    contexts_loaded: dict[str, int]


# --- GET /v1/metadata -------------------------------------------------------

class MetadataResponse(BaseModel):
    team_name: str
    team_members: list[str]
    model: str
    approach: str
    contact_email: str
    version: str
    submitted_at: str
