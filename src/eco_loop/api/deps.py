"""Shared FastAPI request dependencies."""

from __future__ import annotations

from fastapi import Request

from eco_loop.context import AppContext


def get_context(request: Request) -> AppContext:
    return request.app.state.context  # type: ignore[no-any-return]
