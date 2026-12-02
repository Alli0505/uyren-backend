"""Read-only client for the tilmate speaking and writing API (PostgREST at api.tilmate.kz/v1)."""

import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx

logger = logging.getLogger("uyren.content")

DEFAULT_BASE_URL = "https://api.tilmate.kz/v1"
PAGE_SIZE = 1000
REQUIRED_FIELDS = (
    "id",
    "level",
    "type",
    "type_ord",
    "theme",
    "title_en",
    "situation_en",
    "card_en",
    "points_en",
    "status",
)
WRITING_REQUIRED_FIELDS = (
    "id",
    "level",
    "type",
    "title_en",
    "prompt_en",
    "points_en",
    "words_min",
    "words_max",
    "status",
)


class ContentUnavailable(Exception):
    """tilmate could not be reached or answered with something that is not its API."""


class TilmateClient:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    @classmethod
    def create(cls, base_url: str = DEFAULT_BASE_URL, timeout_s: float = 15) -> "TilmateClient":
        return cls(httpx.AsyncClient(base_url=base_url, timeout=timeout_s))

    async def aclose(self) -> None:
        await self._http.aclose()

    async def speaking_version(self) -> str:
        rows = await self._get("/version_writing_speaking", {})
        try:
            return str(rows[0]["speaking_version"])
        except (IndexError, KeyError, TypeError) as exc:
            raise ContentUnavailable("version answer has no speaking_version") from exc

    async def speaking_tasks(self, published_only: bool = False) -> list[dict[str, Any]]:
        """All tasks, page by page (tilmate returns at most 1000 rows per request)."""
        rows: list[Any] = []
        while True:
            params = {"order": "level_ord,type_ord,id", "limit": str(PAGE_SIZE), "offset": str(len(rows))}
            if published_only:
                params["status"] = "eq.published"
            page = await self._get("/speaking_tasks", params)
            rows.extend(page)
            if len(page) < PAGE_SIZE:
                break
        valid = [row for row in rows if isinstance(row, dict) and all(f in row for f in REQUIRED_FIELDS)]
        if len(valid) != len(rows):
            logger.warning("Skipped %d malformed speaking tasks", len(rows) - len(valid))
        return valid

    async def writing_version(self) -> str:
        rows = await self._get("/version_writing_speaking", {})
        try:
            return str(rows[0]["writing_version"])
        except (IndexError, KeyError, TypeError) as exc:
            raise ContentUnavailable("version answer has no writing_version") from exc

    async def writing_tasks(self, published_only: bool = False) -> list[dict[str, Any]]:
        rows = await self._all(
            "/writing_tasks", "level_ord,id", {"status": "eq.published"} if published_only else {}
        )
        valid = [row for row in rows if all(f in row for f in WRITING_REQUIRED_FIELDS)]
        if len(valid) != len(rows):
            logger.warning("Skipped %d malformed writing tasks", len(rows) - len(valid))
        return valid

    async def writing_models(self) -> list[dict[str, Any]]:
        return await self._all("/writing_models", "id")

    async def writing_reference(self) -> dict[str, Any]:
        return {
            "criteria": await self._all("/writing_criteria", "criterion"),
            "rubric": await self._all("/writing_rubric", "criterion,sub_ord"),
            "bands": await self._all("/writing_bands", "band_ord"),
        }

    async def _all(self, path: str, order: str, extra: dict[str, str] | None = None) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        while True:
            params = {"order": order, "limit": str(PAGE_SIZE), "offset": str(len(rows)), **(extra or {})}
            page = await self._get(path, params)
            rows.extend(row for row in page if isinstance(row, dict))
            if len(page) < PAGE_SIZE:
                return rows

    async def content_version(self) -> str:
        """tilmate's Listening/Reading version (`/version`)."""
        rows = await self._get("/version", {})
        try:
            return str(rows[0]["content_version"])
        except (IndexError, KeyError, TypeError) as exc:
            raise ContentUnavailable("version answer has no content_version") from exc

    async def pages(
        self, path: str, order: str, page_size: int = PAGE_SIZE
    ) -> AsyncIterator[list[dict[str, Any]]]:
        """Every row of a view, one page at a time (tilmate returns at most 1000 rows per request)."""
        offset = 0
        while True:
            params = {"order": order, "limit": str(page_size), "offset": str(offset)}
            page = [row for row in await self._get(path, params) if isinstance(row, dict)]
            if page:
                yield page
            if len(page) < page_size:
                return
            offset += page_size

    async def _get(self, path: str, params: dict[str, str]) -> list[Any]:
        try:
            response = await self._http.get(path, params=params)
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ContentUnavailable(f"tilmate {path}: {exc.__class__.__name__}") from exc
        if not isinstance(data, list):
            raise ContentUnavailable(f"tilmate {path}: expected a list")
        return data
