"""Cost-optimized X / Twitter client using TwitterAPI.io batched advanced_search."""

import asyncio
from datetime import datetime, timedelta, timezone
import html as _html
import json
import logging
import re
from typing import Any, Optional, Protocol
from urllib.parse import urlparse

import httpx

from config import HTTP_TIMEOUT_SECONDS, USER_AGENT
from db.repository import (
    get_article_by_url,
    get_setting,
    increment_setting_int,
    insert_article_if_new,
    set_setting,
)
from services.notifier import notify_new_x_posts

logger = logging.getLogger(__name__)

TWITTERAPI_IO_SEARCH_URL = "https://api.twitterapi.io/twitter/tweet/advanced_search"
CREDITS_PER_TWEET = 15
MIN_CREDITS_PER_CALL = 15
MAX_QUERY_LEN = 460
MAX_HANDLES_PER_BATCH = 15
BATCH_SPACING_SECONDS = 5.5


# ---------------------------------------------------------------------------
# Per-account configuration helpers (stored in settings['x_accounts_json'])
# ---------------------------------------------------------------------------

def parse_tracked_handles(raw_handles: Optional[str]) -> list[str]:
    """Parse comma/newline-separated X handles into clean usernames (no @)."""
    if not raw_handles:
        return []
    tokens = [h.strip().lstrip("@") for h in raw_handles.replace("\n", ",").split(",")]
    seen: set[str] = set()
    out: list[str] = []
    for t in tokens:
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out


def load_x_accounts() -> list[dict[str, Any]]:
    """Load structured per-account X configs (migrates legacy x_tracked_handles if needed)."""
    raw_json = get_setting("x_accounts_json", "")
    if raw_json:
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, list):
                cleaned: list[dict[str, Any]] = []
                seen: set[str] = set()
                for item in parsed:
                    if not isinstance(item, dict):
                        continue
                    h = str(item.get("handle") or "").strip().lstrip("@")
                    if not h or h.lower() in seen:
                        continue
                    seen.add(h.lower())
                    cleaned.append(
                        {
                            "handle": h,
                            "include_replies": bool(item.get("include_replies", False)),
                            "include_retweets": bool(item.get("include_retweets", False)),
                            "enabled": bool(item.get("enabled", True)),
                        }
                    )
                return cleaned
        except Exception:
            pass

    legacy = parse_tracked_handles(get_setting("x_tracked_handles", ""))
    return [
        {
            "handle": h,
            "include_replies": False,
            "include_retweets": False,
            "enabled": True,
        }
        for h in legacy
    ]


def save_x_accounts(accounts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Persist structured per-account X configs and mirror handles to x_tracked_handles."""
    cleaned: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in accounts:
        h = str(item.get("handle") or "").strip().lstrip("@")
        if not h or h.lower() in seen:
            continue
        seen.add(h.lower())
        cleaned.append(
            {
                "handle": h,
                "include_replies": bool(item.get("include_replies", False)),
                "include_retweets": bool(item.get("include_retweets", False)),
                "enabled": bool(item.get("enabled", True)),
            }
        )
    set_setting("x_accounts_json", json.dumps(cleaned))
    set_setting("x_tracked_handles", ", ".join(a["handle"] for a in cleaned))
    return cleaned


def build_batched_search_queries(
    accounts: list[dict[str, Any]],
    since_dt_utc: datetime,
) -> list[str]:
    """Group enabled accounts by (include_replies, include_retweets) into minimal search queries."""
    since_token = since_dt_utc.astimezone(timezone.utc).strftime("%Y-%m-%d_%H:%M:%S_UTC")
    groups: dict[tuple[bool, bool], list[str]] = {}
    for acc in accounts:
        if not acc.get("enabled", True):
            continue
        h = str(acc.get("handle") or "").strip().lstrip("@")
        if not h:
            continue
        key = (bool(acc.get("include_replies", False)), bool(acc.get("include_retweets", False)))
        groups.setdefault(key, []).append(h)

    queries: list[str] = []
    for (inc_replies, inc_retweets), handles in groups.items():
        suffix_parts = [f"since:{since_token}"]
        if not inc_replies:
            suffix_parts.append("-filter:replies")
        if not inc_retweets:
            suffix_parts.append("-filter:retweets")
        suffix = " " + " ".join(suffix_parts)

        batch: list[str] = []
        for h in handles:
            cand = batch + [h]
            from_clause = (
                f"from:{cand[0]}"
                if len(cand) == 1
                else "(" + " OR ".join(f"from:{x}" for x in cand) + ")"
            )
            if batch and (len(from_clause) + len(suffix) > MAX_QUERY_LEN or len(cand) > MAX_HANDLES_PER_BATCH):
                prev_clause = (
                    f"from:{batch[0]}"
                    if len(batch) == 1
                    else "(" + " OR ".join(f"from:{x}" for x in batch) + ")"
                )
                queries.append(prev_clause + suffix)
                batch = [h]
            else:
                batch = cand
        if batch:
            final_clause = (
                f"from:{batch[0]}"
                if len(batch) == 1
                else "(" + " OR ".join(f"from:{x}" for x in batch) + ")"
            )
            queries.append(final_clause + suffix)
    return queries


# ---------------------------------------------------------------------------
# Tweet parsing & provider interface
# ---------------------------------------------------------------------------

def _normalize_tweet_date(raw: Optional[str]) -> str:
    if not raw:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        if raw.endswith("Z") or "T" in raw:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        else:
            dt = datetime.strptime(raw, "%a %b %d %H:%M:%S %z %Y")
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _extract_tweet_media_urls(tw: dict[str, Any]) -> list[str]:
    urls: list[str] = []
    for container_key in ("extendedEntities", "entities"):
        ent = tw.get(container_key)
        if not isinstance(ent, dict):
            continue
        for m in ent.get("media") or []:
            if not isinstance(m, dict):
                continue
            u = (m.get("media_url_https") or m.get("media_url") or m.get("url") or "").strip()
            if u and u.startswith("http") and u not in urls:
                urls.append(u)
    return urls[:4]


_OG_TITLE_RE = re.compile(
    r'<meta[^>]+(?:property=["\']og:title["\']|name=["\']twitter:title["\'])[^>]+content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)
_HTML_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def _is_external_article_url(url: str) -> bool:
    try:
        host = (urlparse(url).netloc or "").lower()
    except Exception:
        return False
    if not host:
        return False
    skip_hosts = (
        "x.com", "www.x.com", "twitter.com", "www.twitter.com",
        "mobile.twitter.com", "t.co", "pic.twitter.com", "pic.x.com",
        "pbs.twimg.com", "video.twimg.com",
    )
    return host not in skip_hosts


async def _resolve_article_headline(client: httpx.AsyncClient, url: str) -> Optional[str]:
    """Fetch og:title or <title> for a linked external article (fast 4s timeout, safe offline)."""
    stored = await asyncio.to_thread(get_article_by_url, url)
    if stored and stored.get("title"):
        return str(stored["title"]).strip()
    try:
        resp = await client.get(url, timeout=4.0)
        if resp.status_code != 200:
            return None
        ct = (resp.headers.get("content-type") or "").lower()
        if "html" not in ct:
            return None
        snippet = resp.text[:40000]
        m = _OG_TITLE_RE.search(snippet) or _HTML_TITLE_RE.search(snippet)
        if m:
            title = _html.unescape(" ".join(m.group(1).split())).strip()
            if title and len(title) >= 4:
                return title[:200]
    except Exception:
        return None
    return None


def _extract_external_links(tw: dict[str, Any]) -> list[dict[str, str]]:
    """Extract external article links from tweet entities/card with any embedded title."""
    found: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    ent = tw.get("entities") if isinstance(tw.get("entities"), dict) else {}
    for uobj in ent.get("urls") or []:
        if not isinstance(uobj, dict):
            continue
        exp = (uobj.get("unwound_url") or uobj.get("expanded_url") or uobj.get("url") or "").strip()
        short_u = (uobj.get("url") or "").strip()
        disp = (uobj.get("display_url") or exp).strip()
        title = (uobj.get("title") or "").strip()
        if exp and _is_external_article_url(exp) and exp not in seen_urls:
            seen_urls.add(exp)
            found.append({"url": exp, "short_url": short_u, "display": disp, "title": title})

    card = tw.get("card") if isinstance(tw.get("card"), dict) else {}
    c_url = (card.get("url") or "").strip()
    c_title = (card.get("title") or "").strip()
    if c_url and _is_external_article_url(c_url):
        if c_url in seen_urls:
            for item in found:
                if item["url"] == c_url and not item["title"] and c_title:
                    item["title"] = c_title
        else:
            seen_urls.add(c_url)
            found.append({"url": c_url, "short_url": "", "display": c_url, "title": c_title})

    return found[:3]


def _parse_tweet_item(tw: dict[str, Any]) -> Optional[dict[str, Any]]:
    tid = str(tw.get("id") or "").strip()
    text = (tw.get("text") or "").strip()
    if not tid or not text:
        return None

    author_obj = tw.get("author") if isinstance(tw.get("author"), dict) else {}
    handle = (
        str(
            author_obj.get("userName")
            or author_obj.get("username")
            or author_obj.get("screen_name")
            or tw.get("userName")
            or "x"
        )
        .strip()
        .lstrip("@")
    )
    url = (tw.get("url") or f"https://x.com/{handle}/status/{tid}").strip()
    created = _normalize_tweet_date(tw.get("createdAt"))

    ext_links = _extract_external_links(tw)
    # Replace raw t.co links in body text with readable links
    body_text = text
    for lk in ext_links:
        if lk["short_url"] and lk["short_url"] in body_text:
            lbl = lk["title"] or lk["display"]
            body_text = body_text.replace(lk["short_url"], f"[{lbl}]({lk['url']})")

    md_parts: list[str] = []

    # Direct link to replied-to tweet (if this is a reply)
    reply_id = str(tw.get("inReplyToId") or tw.get("in_reply_to_status_id_str") or "").strip()
    reply_user = str(
        tw.get("inReplyToUsername") or tw.get("in_reply_to_screen_name") or ""
    ).strip().lstrip("@")
    if reply_id:
        reply_url = (
            f"https://x.com/{reply_user}/status/{reply_id}"
            if reply_user
            else f"https://x.com/i/web/status/{reply_id}"
        )
        reply_lbl = f"@{reply_user}'s tweet" if reply_user else "original tweet"
        md_parts.append(f"↩ *Replying to [{reply_lbl}]({reply_url})*")

    md_parts.append(body_text)

    # Linked external articles (populated with headline in _enrich_tweet_links if needed)
    for lk in ext_links:
        lbl = lk["title"] or lk["display"]
        md_parts.append(f"🔗 **Linked Article:** [{lbl}]({lk['url']})")

    media_urls = _extract_tweet_media_urls(tw)
    for mu in media_urls:
        md_parts.append(f"![]({mu})")

    # Direct link to quote-tweeted tweet (if this is a quote tweet)
    quoted = tw.get("quoted_tweet") or tw.get("quotedTweet")
    if isinstance(quoted, dict) and quoted.get("text"):
        q_id = str(quoted.get("id") or "").strip()
        q_auth = quoted.get("author") if isinstance(quoted.get("author"), dict) else {}
        q_handle = str(
            q_auth.get("userName") or q_auth.get("username") or quoted.get("userName") or ""
        ).strip().lstrip("@")
        q_url = (
            quoted.get("url")
            or (f"https://x.com/{q_handle}/status/{q_id}" if (q_handle and q_id) else "")
            or (f"https://x.com/i/web/status/{q_id}" if q_id else "")
        ).strip()
        if q_handle and q_url:
            q_header = f"> **Quoted [@{q_handle}]({q_url}):**"
        elif q_handle:
            q_header = f"> **Quoted @{q_handle}:**"
        elif q_url:
            q_header = f"> **[Quoted tweet]({q_url}):**"
        else:
            q_header = "> **Quoted tweet:**"
        q_lines = "\n".join(f"> {line}" for line in str(quoted["text"]).strip().splitlines())
        md_parts.append(f"{q_header}\n{q_lines}")

    full_md = "\n\n".join(md_parts)
    first_line = " ".join(text.splitlines()).strip()
    short_title = f"{first_line[:140]}{'…' if len(first_line) > 140 else ''}"

    return {
        "external_id": f"x:{tid}",
        "title": short_title,
        "url": url,
        "author": f"@{handle}",
        "summary": first_line[:500],
        "full_text": full_md,
        "published_at": created,
        "_ext_links": ext_links,
    }


async def _enrich_tweet_article_headlines(posts: list[dict[str, Any]]) -> None:
    """Resolve real article headlines for external URLs linked in tweets (best-effort, fast timeout)."""
    to_fetch: list[tuple[dict[str, Any], dict[str, str]]] = []
    for p in posts:
        for lk in (p.get("_ext_links") or [])[:2]:
            if not lk.get("title") and lk.get("url"):
                to_fetch.append((p, lk))
    if not to_fetch:
        return
    async with httpx.AsyncClient(
        timeout=4.0,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        for post, lk in to_fetch[:12]:
            headline = await _resolve_article_headline(client, lk["url"])
            if headline:
                old_lbl = lk["display"]
                post["full_text"] = post["full_text"].replace(
                    f"[{old_lbl}]({lk['url']})", f"[{headline}]({lk['url']})"
                )


class XProvider(Protocol):
    """Pluggable interface for fetching X posts via batched search queries."""

    async def search_tweets(self, query: str) -> tuple[list[dict[str, Any]], int]:
        ...


class TwitterApiIoProvider:
    """TwitterAPI.io implementation using batched /twitter/tweet/advanced_search."""

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key.strip()

    async def search_tweets(self, query: str) -> tuple[list[dict[str, Any]], int]:
        if not query or not self.api_key:
            return [], 0

        async with httpx.AsyncClient(
            timeout=HTTP_TIMEOUT_SECONDS,
            follow_redirects=True,
            headers={
                "User-Agent": USER_AGENT,
                "X-API-Key": self.api_key,
                "Accept": "application/json",
            },
        ) as client:
            resp = await client.get(
                TWITTERAPI_IO_SEARCH_URL,
                params={"query": query, "queryType": "Latest"},
            )
            resp.raise_for_status()
            payload = resp.json()

        data = payload.get("data") if isinstance(payload, dict) else {}
        raw_tweets = (
            (data.get("tweets") if isinstance(data, dict) else None)
            or (payload.get("tweets") if isinstance(payload, dict) else None)
            or []
        )
        credits_used = max(MIN_CREDITS_PER_CALL, CREDITS_PER_TWEET * len(raw_tweets))
        await asyncio.to_thread(increment_setting_int, "x_api_calls", 1)
        await asyncio.to_thread(increment_setting_int, "x_api_credits_spent", credits_used)

        parsed: list[dict[str, Any]] = []
        for tw in raw_tweets:
            if isinstance(tw, dict):
                item = _parse_tweet_item(tw)
                if item:
                    parsed.append(item)
        if parsed:
            await _enrich_tweet_article_headlines(parsed)
        return parsed, credits_used


async def fetch_x_posts(
    accounts: Optional[list[dict[str, Any]]] = None,
    provider: Optional[XProvider] = None,
    lookback_hours: int = 24,
) -> dict[str, Any]:
    """Fetch new X posts for all enabled accounts using minimal batched advanced_search calls."""
    target_accounts = accounts if accounts is not None else await asyncio.to_thread(load_x_accounts)
    enabled_accounts = [a for a in target_accounts if a.get("enabled", True)]
    if not enabled_accounts:
        return {
            "ok": False,
            "inserted": 0,
            "calls": 0,
            "credits_used": 0,
            "accounts_checked": 0,
            "error": "No enabled X accounts configured.",
        }

    if provider is None:
        api_key = (get_setting("x_api_key", "") or "").strip()
        if not api_key:
            return {
                "ok": False,
                "inserted": 0,
                "calls": 0,
                "credits_used": 0,
                "accounts_checked": 0,
                "error": "No TwitterAPI.io API key configured in Settings.",
            }
        provider = TwitterApiIoProvider(api_key)

    # Determine since_dt_utc: last_sync_x minus 2 min overlap, or lookback_hours on first sync
    now_utc = datetime.now(timezone.utc)
    last_sync_x = get_setting("last_sync_x", "")
    since_dt = now_utc - timedelta(hours=max(1, lookback_hours))
    if last_sync_x:
        try:
            parsed_last = datetime.fromisoformat(last_sync_x.replace("Z", "+00:00"))
            # Cap at 7 days so an old last_sync never pulls a giant expensive backlog unexpectedly
            since_dt = max(parsed_last - timedelta(minutes=2), now_utc - timedelta(days=7))
        except Exception:
            pass

    queries = build_batched_search_queries(enabled_accounts, since_dt)
    inserted = 0
    new_posts: list[dict[str, Any]] = []
    total_calls = 0
    total_credits = 0
    errors: list[str] = []

    for idx, q in enumerate(queries):
        if idx > 0:
            await asyncio.sleep(BATCH_SPACING_SECONDS)
        try:
            posts, credits_used = await provider.search_tweets(q)
            total_calls += 1
            total_credits += credits_used
            for post in posts:
                ok_ins = await asyncio.to_thread(
                    insert_article_if_new,
                    feed_id=None,
                    external_id=post["external_id"],
                    title=post["title"],
                    url=post["url"],
                    author=post["author"],
                    summary=post["summary"],
                    full_text=post["full_text"],
                    published_at=post["published_at"],
                    source_kind="x_post",
                    is_primary_source=0,
                )
                if ok_ins:
                    inserted += 1
                    new_posts.append(post)
        except Exception as exc:
            logger.warning("X batched search failed (%s): %s", q[:80], exc)
            errors.append(str(exc))

    if new_posts:
        await asyncio.to_thread(notify_new_x_posts, new_posts)

    if total_calls > 0:
        now_iso = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
        await asyncio.to_thread(set_setting, "last_sync_x", now_iso)
        await asyncio.to_thread(set_setting, "last_sync_at", now_iso)

    return {
        "ok": total_calls > 0 and not errors,
        "inserted": inserted,
        "calls": total_calls,
        "credits_used": total_credits,
        "accounts_checked": len(enabled_accounts),
        "error": "; ".join(errors[:2]) if errors else None,
    }
