"""Optional HTTP health surface. FastAPI is intentionally not a core dependency."""

from __future__ import annotations

from .engine import RULESET_VERSION


def health_payload() -> dict[str, str]:
    return {"status": "ok", "ruleset": RULESET_VERSION, "service": "triad-bluff"}


def create_app():
    try:
        from fastapi import FastAPI
    except ImportError as exc:
        raise RuntimeError("install triad-bluff[server] to use the HTTP server") from exc
    app = FastAPI(title="Triad Bluff evaluator")

    @app.get("/health")
    def health() -> dict[str, str]:
        return health_payload()

    return app
