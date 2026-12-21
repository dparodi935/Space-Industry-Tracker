"""Launch Library 2 (v2.3.0) async client."""

import asyncio
from datetime import datetime, timezone
import logging
from typing import Any

import httpx

from config import (
    HTTP_TIMEOUT_SECONDS,
    LL2_DEV_URL,
    LL2_PREVIOUS_DEV_URL,
    LL2_PREVIOUS_PROD_URL,
    LL2_PROD_URL,
    USER_AGENT,
)
from db.repository import get_setting, set_setting, upsert_launches

logger = logging.getLogger(__name__)


def _extract_webcast_url(item: dict[str, Any]) -> str | None:
    vid_urls = item.get("vid_urls") or item.get("vidURLs") or []
    if isinstance(vid_urls, list) and vid_urls:
        first = vid_urls[0]
        if isinstance(first, dict):
            return first.get("url")
        if isinstance(first, str):
            return first
    return None


def _parse_ll2_launch(item: dict[str, Any]) -> dict[str, Any] | None:
    ll2_id = item.get("id")
    name = item.get("name")
    net = item.get("net")
    if not ll2_id or not name or not net:
        return None

    status = item.get("status") or {}
    status_name = status.get("abbrev") or status.get("name") or "Unknown"

    lsp = item.get("launch_service_provider") or {}
    provider_name = lsp.get("name")

    rocket = item.get("rocket") or {}
    config = rocket.get("configuration") or {}
    vehicle_name = config.get("full_name") or config.get("name")

    pad = item.get("pad") or {}
    pad_name = pad.get("name")
    location = pad.get("location") or {}
    location_name = location.get("name")

    mission = item.get("mission") or {}
    mission_description = mission.get("description")

    return {
        "ll2_id": str(ll2_id),
        "name": str(name),
        "net": str(net),
        "status_name": status_name,
        "provider_name": provider_name,
        "vehicle_name": vehicle_name,
        "pad_name": pad_name,
        "location_name": location_name,
        "mission_description": mission_description,
        "webcast_url": _extract_webcast_url(item),
    }


async def sync_previous_launches() -> dict[str, Any]:
    """Fetch recent past launches from Launch Library 2 v2.3.0 and cache them in SQLite."""
    mode = get_setting("ll2_mode", "dev") or "dev"
    url = LL2_PREVIOUS_PROD_URL if mode == "prod" else LL2_PREVIOUS_DEV_URL
    try:
        async with httpx.AsyncClient(
            timeout=HTTP_TIMEOUT_SECONDS,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        ) as client:
            response = await client.get(url)
            response.raise_for_status()
            payload = response.json()
    except Exception as exc:
        logger.warning("LL2 previous launches sync failed (%s): %s", mode, exc)
        return {"ok": False, "count": 0, "mode": mode, "error": str(exc)}

    results = payload.get("results") or []
    parsed = [launch for item in results if (launch := _parse_ll2_launch(item)) is not None]
    count = await asyncio.to_thread(upsert_launches, parsed)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    await asyncio.to_thread(set_setting, "last_sync_past_launches", now_iso)
    return {"ok": True, "count": count, "mode": mode, "error": None}


async def sync_launches(include_previous: bool = True) -> dict[str, Any]:
    """Fetch upcoming (and optionally recent past) launches from Launch Library 2 v2.3.0."""
    mode = get_setting("ll2_mode", "dev") or "dev"
    url = LL2_PROD_URL if mode == "prod" else LL2_DEV_URL

    try:
        async with httpx.AsyncClient(
            timeout=HTTP_TIMEOUT_SECONDS,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        ) as client:
            response = await client.get(url)
            response.raise_for_status()
            payload = response.json()
    except Exception as exc:
        logger.warning("LL2 sync failed (%s): %s", mode, exc)
        return {"ok": False, "count": 0, "mode": mode, "error": str(exc)}

    results = payload.get("results") or []
    parsed = [launch for item in results if (launch := _parse_ll2_launch(item)) is not None]
    count = await asyncio.to_thread(upsert_launches, parsed)
    prev_count = 0
    if include_previous:
        prev_res = await sync_previous_launches()
        if prev_res.get("ok"):
            prev_count = prev_res.get("count", 0)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    set_setting("last_sync_launches", now_iso)
    set_setting("last_sync_at", now_iso)
    return {
        "ok": True,
        "count": count,
        "previous_count": prev_count,
        "mode": mode,
        "error": None,
    }
