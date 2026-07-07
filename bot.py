"""Entrypoint so the harness' documented command works:

    uvicorn bot:app --host 0.0.0.0 --port 8080

`app` is the FastAPI instance defined in app/server.py.
"""

from app.server import app  # noqa: F401

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8080)
