"""Remote settings: read by the API from the database, refreshed there by the worker every minute
(docs/remote-config-v1.md). Requests never wait for Firebase, and an outage there changes nothing."""

import logging
import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.models import AuthIdentity
from app.modules.remote.firebase import RemoteConfigUnavailable, RemoteSource
from app.modules.remote.models import ONLY_ROW, RemoteConfig
from app.modules.remote.values import RemoteValues, checked, email_key, from_stored, id_key

logger = logging.getLogger("uyren.remote")


async def remote_values(session: AsyncSession) -> RemoteValues:
    stored = await session.scalar(select(RemoteConfig.values).where(RemoteConfig.id == ONLY_ROW))
    return from_stored(stored or {})


async def on_vip_list(session: AsyncSession, user_id: uuid.UUID, remote: RemoteValues) -> bool:
    """On Firebase's `vip_users`, by learner id or by the Google email they last signed in with."""
    if not remote.vip_users:
        return False
    codes = await session.scalars(
        select(AuthIdentity.email_code).where(
            AuthIdentity.user_id == user_id, AuthIdentity.email_code.is_not(None)
        )
    )
    return not remote.vip_users.isdisjoint({id_key(user_id), *(email_key(code) for code in codes)})


async def refresh(session: AsyncSession, source: RemoteSource, now: datetime, secret: str) -> str:
    """ "changed", "same", or "unavailable" (the last good values stay). `secret`: see `checked`."""
    try:
        template = await source.fetch()
    except RemoteConfigUnavailable as exc:
        logger.warning("Firebase Remote Config was not read (%s); keeping the last values", exc)
        return "unavailable"
    last = await session.scalar(select(RemoteConfig.values).where(RemoteConfig.id == ONLY_ROW))
    values = checked(template.values, last or {}, secret)
    if last is not None and values == last:
        return "same"
    row = {"values": values, "template_version": template.version, "changed_at": now}
    await session.execute(
        insert(RemoteConfig)
        .values(id=ONLY_ROW, **row)
        .on_conflict_do_update(index_elements=[RemoteConfig.id], set_=row)
    )
    await session.commit()
    shown = {name: len(v) if isinstance(v, list) else v for name, v in values.items()}
    logger.info("Remote settings changed to template %s: %s", template.version, shown)
    return "changed"
