"""APScheduler background jobs and sync state tracking."""

import asyncio
from dataclasses import dataclass
from datetime import datetime
import logging
from typing import Any, Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from config import DEFAULT_LL2_INTERVAL_MINUTES, DEFAULT_RSS_INTERVAL_MINUTES
from db.repository import get_setting, list_feeds, list_upcoming_launches
from services.gcat_importer import download_and_import_gcat, download_and_import_launchlog
from services.ll2_client import sync_launches
from services.logo_cache import cache_logos_for_sources
from services.notifier import check_and_notify_launches
from services.page_watchers import sync_page_watchers
from services.rss_fetcher import sync_rss_feeds
from services.x_client import fetch_x_posts

logger = logging.getLogger(__name__)


@dataclass
class SyncState:
    online: Optional[bool] = None  # None = not yet synced this session
    is_syncing: bool = False
    last_sync_at: Optional[str] = None
    last_error: Optional[str] = None


sync_state = SyncState()
_scheduler: Optional[AsyncIOScheduler] = None


def _format_local_timestamp(iso_str: Optional[str]) -> str:
    if not iso_str:
        return "Never"
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        local_dt = dt.astimezone()
        return local_dt.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return iso_str


def get_sync_status_info() -> dict[str, Any]:
    """Return subtle header indicator text and visual state."""
    last_sync = sync_state.last_sync_at or get_setting("last_sync_at")
    formatted = _format_local_timestamp(last_sync)

    if sync_state.is_syncing:
        return {"label": "Syncing…", "color": "amber", "icon": "sync", "tooltip": "Syncing feeds and launches"}
    if sync_state.online is False:
        return {
            "label": f"Offline · Last synced: {formatted}",
            "color": "grey",
            "icon": "cloud_off",
            "tooltip": sync_state.last_error or "No network connection — showing cached data",
        }
    if sync_state.online is True:
        return {
            "label": f"Synced · {formatted}",
            "color": "positive",
            "icon": "cloud_done",
            "tooltip": "Online — data up to date",
        }
    return {
        "label": f"Last synced: {formatted}",
        "color": "grey",
        "icon": "schedule",
        "tooltip": "Cached local data",
    }


async def run_rss_sync_now() -> dict[str, Any]:
    """Run RSS sync immediately and update global sync_state."""
    sync_state.is_syncing = True
    try:
        result = await sync_rss_feeds()
        if result["ok"]:
            sync_state.online = True
            sync_state.last_sync_at = get_setting("last_sync_at")
            sync_state.last_error = None
        else:
            sync_state.online = False
            sync_state.last_error = "; ".join(result["errors"][:2]) if result["errors"] else "RSS sync failed"
        return result
    except Exception as exc:
        logger.warning("Unexpected error during RSS sync: %s", exc)
        sync_state.online = False
        sync_state.last_error = str(exc)
        return {"ok": False, "inserted": 0, "feeds_ok": 0, "feeds_failed": 0, "errors": [str(exc)]}
    finally:
        sync_state.is_syncing = False


async def run_ll2_sync_now() -> dict[str, Any]:
    """Run Launch Library 2 sync immediately and update global sync_state."""
    sync_state.is_syncing = True
    try:
        result = await sync_launches()
        if result["ok"]:
            sync_state.online = True
            sync_state.last_sync_at = get_setting("last_sync_at")
            sync_state.last_error = None
        else:
            sync_state.online = False
            sync_state.last_error = result.get("error") or "LL2 sync failed"
        return result
    except Exception as exc:
        logger.warning("Unexpected error during LL2 sync: %s", exc)
        sync_state.online = False
        sync_state.last_error = str(exc)
        return {"ok": False, "count": 0, "mode": "dev", "error": str(exc)}
    finally:
        sync_state.is_syncing = False


async def run_watchers_sync_now() -> dict[str, Any]:
    """Run Phase 2 company page watchers (SpaceX, Blue Origin, ULA)."""
    sync_state.is_syncing = True
    try:
        result = await sync_page_watchers()
        if result["ok"]:
            sync_state.online = True
            sync_state.last_sync_at = get_setting("last_sync_at")
            sync_state.last_error = None
        return result
    except Exception as exc:
        logger.warning("Unexpected error during watchers sync: %s", exc)
        return {"ok": False, "watchers_ok": 0, "inserted": 0, "errors": [str(exc)]}
    finally:
        sync_state.is_syncing = False


async def run_x_sync_now() -> dict[str, Any]:
    """Run Phase 2 TwitterAPI.io X sync (no-ops cleanly if unconfigured)."""
    sync_state.is_syncing = True
    try:
        result = await fetch_x_posts()
        if result["ok"]:
            sync_state.online = True
            sync_state.last_sync_at = get_setting("last_sync_at")
            sync_state.last_error = None
        return result
    except Exception as exc:
        logger.warning("Unexpected error during X sync: %s", exc)
        return {"ok": False, "inserted": 0, "handles_ok": 0, "error": str(exc)}
    finally:
        sync_state.is_syncing = False


async def run_gcat_sync_now() -> dict[str, Any]:
    """Download & import Jonathan McDowell's GCAT satcat.tsv catalog (plus launchlog.tsv)."""
    sync_state.is_syncing = True
    try:
        res = await download_and_import_gcat()
        try:
            await download_and_import_launchlog()
        except Exception:
            pass
        return res
    except Exception as exc:
        logger.warning("Unexpected error during GCAT import: %s", exc)
        return {"ok": False, "count": 0, "error": str(exc)}
    finally:
        sync_state.is_syncing = False


async def run_launchlog_sync_now() -> dict[str, Any]:
    """Download & import Jonathan McDowell's launchlog.tsv (all orbital launches since 1957)."""
    sync_state.is_syncing = True
    try:
        return await download_and_import_launchlog()
    except Exception as exc:
        logger.warning("Unexpected error during launch history import: %s", exc)
        return {"ok": False, "count": 0, "error": str(exc)}
    finally:
        sync_state.is_syncing = False


async def _initial_background_sync() -> None:
    """Attempt a gentle initial sync after startup without ever blocking or failing offline."""
    try:
        await asyncio.sleep(3.0)
        await run_ll2_sync_now()
        await run_rss_sync_now()
        feeds = await asyncio.to_thread(list_feeds, False)
        launches = await asyncio.to_thread(list_upcoming_launches, 50)
        sources = [(f["name"], f["url"]) for f in feeds]
        sources.extend((l.get("provider_name"), None) for l in launches)
        await cache_logos_for_sources(sources)
    except Exception as exc:
        logger.debug("Initial background sync skipped/offline: %s", exc)


async def _run_launch_notif_check() -> None:
    try:
        await asyncio.to_thread(check_and_notify_launches)
    except Exception as exc:
        logger.debug("Launch notification check skipped: %s", exc)


def start_scheduler() -> None:
    """Start APScheduler inside the NiceGUI/FastAPI asyncio event loop."""
    global _scheduler
    sync_state.last_sync_at = get_setting("last_sync_at")

    if _scheduler is not None and _scheduler.running:
        return

    try:
        rss_mins = int(get_setting("rss_interval_minutes", str(DEFAULT_RSS_INTERVAL_MINUTES)) or DEFAULT_RSS_INTERVAL_MINUTES)
    except ValueError:
        rss_mins = DEFAULT_RSS_INTERVAL_MINUTES
    try:
        ll2_mins = int(get_setting("ll2_interval_minutes", str(DEFAULT_LL2_INTERVAL_MINUTES)) or DEFAULT_LL2_INTERVAL_MINUTES)
    except ValueError:
        ll2_mins = DEFAULT_LL2_INTERVAL_MINUTES

    _scheduler = AsyncIOScheduler()
    _scheduler.add_job(
        run_rss_sync_now,
        trigger="interval",
        minutes=max(5, rss_mins),
        id="rss_sync_job",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )
    _scheduler.add_job(
        run_ll2_sync_now,
        trigger="interval",
        minutes=max(10, ll2_mins),
        id="ll2_sync_job",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )
    _scheduler.add_job(
        run_watchers_sync_now,
        trigger="interval",
        minutes=60,
        id="watchers_sync_job",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )
    _scheduler.add_job(
        run_x_sync_now,
        trigger="interval",
        minutes=max(15, int(get_setting("x_poll_interval_minutes", "60") or 60)),
        id="x_sync_job",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )
    _scheduler.add_job(
        run_gcat_sync_now,
        trigger="interval",
        days=7,
        id="gcat_weekly_job",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )
    _scheduler.add_job(
        _run_launch_notif_check,
        trigger="interval",
        minutes=1,
        id="launch_notification_job",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )
    _scheduler.start()
    logger.info("Scheduler started (RSS every %sm, LL2 every %sm).", rss_mins, ll2_mins)

    # Fire a non-blocking initial sync task
    try:
        asyncio.get_running_loop().create_task(_initial_background_sync())
    except RuntimeError:
        pass


def stop_scheduler() -> None:
    """Shut down APScheduler cleanly on app exit."""
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
        _scheduler = None
