"""Deleting an account on the public page, without the app: sign in with Google, confirm, done.

Google returns a signed ID token in a form post (OpenID Connect, `response_mode=form_post`), so the pages need
no scripts and we need no client secret. A cookie ties Google's reply to the browser that asked: `state` and
`nonce` are both derived from its random value. We ask for the `openid` scope only: no name, no email.
"""

import hashlib
import secrets
from typing import Annotated
from urllib.parse import parse_qs, urlencode

from fastapi import APIRouter, Depends, Request
from fastapi import Path as PathParam
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.core.deps import ClockDep, SessionDep, SettingsDep, client_ip
from app.core.errors import AppError
from app.modules.account.service import close_account
from app.modules.account.ticket import DeletionTickets
from app.modules.identity import repository as repo
from app.modules.identity.deps import SignInLimitsDep
from app.modules.legal.delete_account import (
    CONFIRM_HEADERS,
    SECURITY_HEADERS,
    page_path,
    render_confirm,
    render_message,
)
from app.modules.legal.delete_account_google_texts import GOOGLE_TEXTS, Message
from app.modules.legal.texts import LANGS, Lang
from app.modules.profile.models import LearnerProfile

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
CALLBACK_PATH = "/legal/delete-account/google"  # one address for all languages: it is registered at Google
COOKIE = "__Host-uyren_delete"  # the prefix makes browsers insist on Secure, Path=/ and no Domain
COOKIE_TTL_S = 600
MAX_FORM_BYTES = 16_384
SEE_OTHER = 303
DEFAULT_LANG: Lang = "en"

LangPath = Annotated[Lang, PathParam()]


def _web_client_id(settings: SettingsDep) -> str:
    if settings.google_web_client_id is None:
        raise AppError("not_found", "Not Found", 404)
    return settings.google_web_client_id


WebClientId = Annotated[str, Depends(_web_client_id)]
router = APIRouter(prefix="/legal", tags=["legal"], dependencies=[Depends(_web_client_id)])


def _derive(secret: str, purpose: str) -> str:
    return hashlib.sha256(f"{purpose}:{secret}".encode()).hexdigest()


async def _form(request: Request) -> dict[str, str]:
    """The posted fields; empty when the body is too large or not a form."""
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_FORM_BYTES:
            return {}
    try:
        return {name: values[0] for name, values in parse_qs(body.decode("ascii")).items()}
    except ValueError:
        return {}


def _html(body: str, status: int = 200, headers: dict[str, str] = SECURITY_HEADERS) -> HTMLResponse:
    return HTMLResponse(body, status_code=status, headers={"Cache-Control": "no-store", **headers})


def _message(lang: Lang, message: Message, status: int, retry: bool = True) -> HTMLResponse:
    return _html(render_message(lang, message, retry=retry), status)


def _lang_of(state: str) -> Lang:
    """`state` is "<lang>.<hash>"; a broken one still gets a readable page."""
    prefix = state.partition(".")[0]
    return next((lang for lang in LANGS if lang == prefix), DEFAULT_LANG)


@router.get("/{lang}/delete-account/google", include_in_schema=False)
async def ask_google(lang: LangPath, client_id: WebClientId, settings: SettingsDep) -> RedirectResponse:
    secret = secrets.token_urlsafe(32)
    query = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": settings.public_base_url.rstrip("/") + CALLBACK_PATH,
            "response_type": "id_token",
            "response_mode": "form_post",
            "scope": "openid",
            "state": f"{lang}.{_derive(secret, 'state')}",
            "nonce": _derive(secret, "nonce"),
            "prompt": "select_account",
        }
    )
    response = RedirectResponse(
        f"{GOOGLE_AUTH_URL}?{query}", SEE_OTHER, headers={"Cache-Control": "no-store"}
    )
    # SameSite=None: Google's reply is a post from Google's site, and Lax cookies are not sent with it.
    response.set_cookie(COOKIE, secret, max_age=COOKIE_TTL_S, secure=True, httponly=True, samesite="none")
    return response


@router.post(CALLBACK_PATH.removeprefix("/legal"), include_in_schema=False)
async def google_reply(
    request: Request, session: SessionDep, settings: SettingsDep, clock: ClockDep, limits: SignInLimitsDep
) -> Response:
    form = await _form(request)
    lang = _lang_of(form.get("state", ""))
    secret = request.cookies.get(COOKIE, "")
    expected = f"{lang}.{_derive(secret, 'state')}"
    if not secret or not secrets.compare_digest(form.get("state", "").encode(), expected.encode()):
        # The cookie stays: a post from some other site must not break a sign-in in progress.
        return _message(lang, GOOGLE_TEXTS[lang].failed, 400)
    response = await _answer(request, form, lang, secret, session, settings, clock, limits)
    response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="none")  # one reply per visit
    return response


async def _answer(
    request: Request,
    form: dict[str, str],
    lang: Lang,
    secret: str,
    session: SessionDep,
    settings: SettingsDep,
    clock: ClockDep,
    limits: SignInLimitsDep,
) -> Response:
    text = GOOGLE_TEXTS[lang]
    if "error" in form:  # the person pressed Cancel at Google
        return RedirectResponse(page_path(lang), SEE_OTHER)
    try:
        await limits.limit_social(client_ip(request))
        subject = await request.app.state.social_verifier.verify(
            "google",
            form.get("id_token", ""),
            _derive(secret, "nonce"),
            max_age_s=settings.social_sign_in_max_age_s,
        )
    except AppError as error:
        limited = error.code == "rate_limited"
        return _message(lang, text.too_many if limited else text.failed, 429 if limited else 400)
    identity = await repo.live_identity(session, "google", subject)
    if identity is None:
        return _message(lang, text.not_found, 404)
    profile = await session.get(LearnerProfile, identity.user_id)
    ticket = DeletionTickets(settings, clock).issue(identity.user_id)
    name = profile.display_name if profile is not None else None
    return _html(render_confirm(lang, name, ticket), headers=CONFIRM_HEADERS)


@router.post("/{lang}/delete-account/confirm", include_in_schema=False)
async def confirm(
    request: Request, lang: LangPath, session: SessionDep, settings: SettingsDep, clock: ClockDep
) -> HTMLResponse:
    text = GOOGLE_TEXTS[lang]
    user_id = DeletionTickets(settings, clock).read((await _form(request)).get("ticket", ""))
    if user_id is None:
        return _message(lang, text.failed, 400)
    user = await repo.get_user(session, user_id)
    if user is not None:  # None: already deleted, e.g. the button was tapped twice
        await close_account(session, user, request.app.state.purge_queue, clock())
    return _message(lang, text.done, 200, retry=False)
