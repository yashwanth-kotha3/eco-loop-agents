"""FastAPI application factory for the Eco-Loop orchestration/telemetry service."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from eco_loop.api.routes import runs, telemetry
from eco_loop.config import Settings, get_settings
from eco_loop.context import AppContext
from eco_loop.logging_config import setup_logging


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(settings.logging)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        context = AppContext.build(settings)
        app.state.context = context
        yield
        context.close()

    app = FastAPI(title="Eco-Loop Building Agent API", version="0.1.0", lifespan=lifespan)
    app.include_router(telemetry.router)
    app.include_router(runs.router)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
