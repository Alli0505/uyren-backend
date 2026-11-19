"""Shared FastAPI dependencies that read app-wide objects from `app.state`."""

import ipaddress
from typing import Annotated

from fastapi import Depends, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock
from app.core.config import Settings
from app.core.db import get_session
from app.core.ratelimit import enforce


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_redis(request: Request) -> Redis:
    return request.app.state.redis


def get_clock(request: Request) -> Clock:
    return request.app.state.clock


SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
ClockDep = Annotated[Clock, Depends(get_clock)]
RedisDep = Annotated[Redis, Depends(get_redis)]


def _parse_ip(raw: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(raw.strip())
    except ValueError:
        return None


def _bucket(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str:
    """IPv6 clients usually own a whole /64, so they share one rate-limit bucket."""
    if isinstance(ip, ipaddress.IPv6Address):
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


def rate_limit_ip(request: Request, settings: Settings) -> str:
    """The client address to rate-limit by.

    X-Forwarded-For is read only when the TCP peer is a configured proxy, walking from the right
    and skipping trusted hops, so a client cannot spoof its address by sending the header itself.
    """
    peer = _parse_ip(request.client.host) if request.client else None
    if peer is None:
        return "unknown"
    proxies = [ipaddress.ip_network(cidr) for cidr in settings.trusted_proxies]

    def trusted(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
        return any(ip in net for net in proxies)

    if not trusted(peer):
        return _bucket(peer)
    hops = [ip for ip in map(_parse_ip, request.headers.get("x-forwarded-for", "").split(",")) if ip]
    for hop in reversed(hops):
        if not trusted(hop):
            return _bucket(hop)
    return _bucket(peer)


def client_ip(request: Request) -> str:
    return rate_limit_ip(request, request.app.state.settings)


def ip_limit_key(name: str, request: Request) -> str:
    return f"rl:{name}:ip:{client_ip(request)}"


def ip_limit(name: str, setting: str, window_s: int):
    """A dependency: at most `settings.<setting>` requests per client address per window (open if Redis is
    down: these limits protect capacity, not accounts)."""

    async def limited(request: Request) -> None:
        settings: Settings = request.app.state.settings
        key = ip_limit_key(name, request)
        await enforce(request.app.state.redis, key, getattr(settings, setting), window_s, fail_open=True)

    return limited
