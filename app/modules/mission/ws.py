"""FastAPI WebSocket route for mission runs, plus the real sign-in + consent check."""

import uuid

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from app.core.errors import AppError
from app.modules.consent.models import GRANTED
from app.modules.consent.service import consent_status
from app.modules.identity import repository as identity_repo
from app.modules.identity.tokens import AccessTokens
from app.modules.mission.session import MissionDeps, MissionSession, SessionRefused

router = APIRouter()


def make_authorizer(app_state):
    """Checks the access token, that the user exists, and that recording consent is granted."""

    async def authorize(token: str) -> uuid.UUID:
        try:
            user_id = AccessTokens(app_state.settings, app_state.clock).decode(token)
        except AppError as exc:
            raise SessionRefused(exc.code, 4401) from exc
        async with app_state.sessionmaker() as session:
            user = await identity_repo.get_user(session, user_id)
            if user is None:
                raise SessionRefused("token_invalid", 4401)
            if (await consent_status(session, user_id)).status != GRANTED:
                raise SessionRefused("consent_required", 4403, "Recording needs granted consent")
        return user_id

    return authorize


class _StarletteTransport:
    def __init__(self, ws: WebSocket) -> None:
        self._ws = ws

    async def receive(self) -> str | bytes | None:
        try:
            message = await self._ws.receive()
        except WebSocketDisconnect:
            return None
        if message["type"] == "websocket.disconnect":
            return None
        return message.get("text") if message.get("text") is not None else message.get("bytes")

    async def send_text(self, text: str) -> None:
        if self._ws.application_state == WebSocketState.CONNECTED:
            await self._ws.send_text(text)

    async def send_bytes(self, data: bytes) -> None:
        if self._ws.application_state == WebSocketState.CONNECTED:
            await self._ws.send_bytes(data)

    async def close(self, code: int) -> None:
        if self._ws.application_state == WebSocketState.CONNECTED:
            await self._ws.close(code)


@router.websocket("/v1/missions/ws")
async def mission_socket(ws: WebSocket) -> None:
    await ws.accept()
    state = ws.app.state
    deps = MissionDeps(
        stt=state.stt,
        reply=state.reply_model,
        tts=state.tts,
        authorize=state.mission_authorizer,
        limiter=state.mission_limiter,
        quota=state.mission_quota,
        catalog=state.mission_catalog,
        recorder=state.mission_recorder,
    )
    await MissionSession(_StarletteTransport(ws), deps).run()
