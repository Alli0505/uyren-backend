"""Counts and times every HTTP request by its route template (pure ASGI, so WebSockets pass untouched)."""

import time
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.modules.ops.metrics import UNMATCHED_ROUTE, Metrics

ERROR_CODE_KEY = "error_code"  # set on `request.state` by the AppError handler


def route_template(scope: Scope) -> str:
    """`/v1/runs/{run_id}/report`, never the raw path, so label values stay few."""
    route = scope.get("route")
    template = getattr(route, "path_format", None) or getattr(route, "path", None)
    return template if isinstance(template, str) else UNMATCHED_ROUTE


class HttpMetricsMiddleware:
    def __init__(self, app: ASGIApp, metrics: Metrics) -> None:
        self._app = app
        self._metrics = metrics

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        started = time.perf_counter()
        status = 500  # an exception escaping the app becomes a 500 in the outer error middleware

        async def send_and_note_status(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self._app(scope, receive, send_and_note_status)
        finally:
            state: dict[str, Any] = scope.get("state") or {}
            self._metrics.observe_http(
                scope["method"],
                route_template(scope),
                status,
                time.perf_counter() - started,
                state.get(ERROR_CODE_KEY),
            )
