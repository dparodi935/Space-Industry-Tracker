"""Phase 2: Lightweight httpx + BeautifulSoup company page watchers (SpaceX, Blue Origin, ULA)."""

import asyncio
from datetime import datetime, timezone
import logging
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup
import httpx

from config import HTTP_TIMEOUT_SECONDS, USER_AGENT
from db.connection import db_session
from db.repository import insert_article_if_new, mark_feed_fetched, set_setting
from services.rss_fetcher import _clean_plain_summary, html_to_structured_markdown

logger = logging.getLogger(__name__)

WATCHER_TARGETS = [
    {
        "name": "SpaceX Updates",
        "url": "https://www.spacex.com/updates",
        "category": "Company Update",
        "link_prefix": "/updates/",
    },
    {
        "name": "Blue Origin News",
        "url": "https://www.blueorigin.com/news",
        "category": "Company Update",
        "link_prefix": "/news/",
    },
    {
        "name": "ULA Newsroom",
        "url": "https://newsroom.ulalaunch.com/releases",
        "category": "Company Update",
        "link_prefix": "/releases/",
    },
]


def _ensure_watcher_feed_id(name: str, url: str, category: str) -> int:
    with db_session() as conn:
        row = conn.execute("SELECT id FROM feeds WHERE url = ?", (url,)).fetchone()
        if row:
            return int(row["id"])
        cur = conn.execute(
            """
            INSERT INTO feeds (name, url, category, is_primary_source, source_type, enabled)
            VALUES (?, ?, ?, 1, 'watcher', 1)
            """,
            (name, url, category),
        )
        return int(cur.lastrowid)


def _extract_article_links(html: str, base_url: str, link_prefix: str) -> list[tuple[str, str]]:
    """Extract (title, absolute_url) pairs matching the company's release/update path."""
    soup = BeautifulSoup(html, "html.parser")
    seen: set[str] = set()
    links: list[tuple[str, str]] = []
    for a in soup.find_all("a", href=True):
        href = str(a["href"]).strip()
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        abs_url = urljoin(base_url, href).split("#")[0].rstrip("/")
        if link_prefix.rstrip("/") not in abs_url or abs_url == base_url.rstrip("/"):
            continue
        if abs_url in seen:
            continue
        title = a.get_text(" ", strip=True)
        if not title or len(title) < 8:
            # Check for heading inside link or nearby parent
            h = a.find(["h1", "h2", "h3", "h4"])
            if h:
                title = h.get_text(" ", strip=True)
        if not title or len(title) < 8:
            continue
        seen.add(abs_url)
        links.append((title[:240], abs_url))
        if len(links) >= 12:
            break
    return links


async def _fetch_article_full_text(client: httpx.AsyncClient, url: str) -> tuple[str | None, str | None]:
    """Fetch a company update page and return (summary, full_markdown)."""
    try:
        resp = await client.get(url, timeout=12.0)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        main_el = soup.find("article") or soup.find("main") or soup.body
        raw_html = str(main_el) if main_el else resp.text
        md, _ = html_to_structured_markdown(raw_html, base_url=url)
        summary = _clean_plain_summary(raw_html, max_chars=500)
        return summary, md
    except Exception:
        return None, None


async def _watch_single_target(
    client: httpx.AsyncClient, target: dict[str, str]
) -> dict[str, Any]:
    name = target["name"]
    url = target["url"]
    feed_id = _ensure_watcher_feed_id(name, url, target["category"])

    try:
        resp = await client.get(url)
        resp.raise_for_status()
    except Exception as exc:
        logger.warning("Watcher failed for %s: %s", name, exc)
        return {"ok": False, "watcher": name, "inserted": 0, "error": str(exc)}

    links = _extract_article_links(resp.text, url, target["link_prefix"])
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    inserted = 0

    for title, art_url in links:
        summary, full_md = await _fetch_article_full_text(client, art_url)
        if insert_article_if_new(
            feed_id=feed_id,
            external_id=art_url,
            title=title,
            url=art_url,
            author=name,
            summary=summary or title,
            full_text=full_md or summary or title,
            published_at=now_iso,
            source_kind="primary_watcher",
            is_primary_source=1,
        ):
            inserted += 1

    mark_feed_fetched(feed_id, now_iso)
    return {"ok": True, "watcher": name, "inserted": inserted, "error": None}


async def sync_page_watchers() -> dict[str, Any]:
    """Run all Phase 2 company page watchers (SpaceX, Blue Origin, ULA)."""
    async with httpx.AsyncClient(
        timeout=HTTP_TIMEOUT_SECONDS,
        follow_redirects=True,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
            )
        },
    ) as client:
        results = await asyncio.gather(
            *(_watch_single_target(client, t) for t in WATCHER_TARGETS),
            return_exceptions=False,
        )

    ok_count = sum(1 for r in results if r["ok"])
    inserted = sum(r["inserted"] for r in results)
    errors = [f"{r['watcher']}: {r['error']}" for r in results if not r["ok"]]
    if ok_count > 0:
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        set_setting("last_sync_watchers", now_iso)
        set_setting("last_sync_at", now_iso)

    return {
        "ok": ok_count > 0,
        "watchers_ok": ok_count,
        "inserted": inserted,
        "errors": errors,
    }
