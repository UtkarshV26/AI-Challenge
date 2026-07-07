"""Static bot identity + tunables. Edit TEAM_* before submitting."""

from __future__ import annotations

import os

from . import __version__

TEAM_NAME = "Team Vera"
TEAM_MEMBERS = ["Your Name"]
CONTACT_EMAIL = "you@example.com"
MODEL = os.environ.get("VERA_COMPOSER_MODEL", "claude-haiku-4-5-20251001")
APPROACH = "prompt-driven Claude composer over resolved 4-context bundle; digest dereference; guardrailed output with deterministic fallback"
SUBMITTED_AT = "2026-07-06T00:00:00Z"
VERSION = __version__

# One action per tick: keeps a single LLM compose within the tick budget with no
# concurrent-call contention (the judge advances every 5 sim-min, so restraint is
# rewarded and multi-send to one merchant per tick is disallowed anyway).
MAX_ACTIONS_PER_TICK = 1
