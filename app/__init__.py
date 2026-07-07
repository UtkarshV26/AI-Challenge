"""magicpin AI Challenge — Vera merchant-assistant bot.

Package layout:
    app.schemas   — pydantic request/response models (the HTTP contract)
    app.store     — in-memory, version-aware context + conversation state
    app.composer  — turns the 4 contexts into a message (LLM plugs in here)
    app.replies   — decides send / wait / end for an inbound merchant reply
    app.server    — FastAPI wiring of the 5 endpoints

The ASGI app is exposed as ``bot:app`` (see bot.py) to match the harness'
documented run command: ``uvicorn bot:app --host 0.0.0.0 --port 8080``.
"""

__version__ = "0.1.0"
