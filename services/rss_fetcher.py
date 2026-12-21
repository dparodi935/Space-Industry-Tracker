"""Async RSS ingestion service using httpx + feedparser, preserving formatting & offline images."""

import asyncio
from calendar import timegm
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import logging
import re
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup, NavigableString, Tag
import feedparser
import httpx

from config import ARTICLE_IMAGES_DIR, HTTP_TIMEOUT_SECONDS, USER_AGENT
from db.repository import (
    get_existing_article_external_ids,
    insert_article_if_new,
    list_feeds,
    mark_feed_fetched,
    set_setting,
    update_article_full_text,
)
from services.notifier import notify_new_articles

logger = logging.getLogger(__name__)

SPONSORED_KEYWORDS = (
    "sponsored",
    "brand studio",
    "partner content",
    "advertorial",
    "paid content",
    "paid post",
)

_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif")
_MAX_IMAGES_PER_ARTICLE = 8
_MAX_IMAGE_BYTES = 3 * 1024 * 1024

_FULL_FETCH_DOMAINS = ("arstechnica.com",)
_TRUNCATED_MARKERS = (
    "[read full article]",
    "read full article",
    "continue reading",
    "read the rest of this story",
)


def _clean_plain_summary(raw_html: str | None, max_chars: int | None = 600) -> str | None:
    if not raw_html:
        return None
    soup = BeautifulSoup(raw_html, "html.parser")
    text = soup.get_text(" ", strip=True)
    text = " ".join(text.split())
    if not text:
        return None
    if max_chars and len(text) > max_chars:
        return text[: max_chars - 1].rstrip() + "…"
    return text


def _is_tracking_pixel(tag: Tag, src: str) -> bool:
    low = src.lower()
    if any(skip in low for skip in ("pixel", "tracker", "1x1", "gravatar", "doubleclick", "feeds.feedburner")):
        return True
    w = str(tag.get("width") or "").strip()
    h = str(tag.get("height") or "").strip()
    if w in ("0", "1", "2") or h in ("0", "1", "2"):
        return True
    return False


def _render_inline(node: Any, base_url: str, image_urls: list[str]) -> str:
    if isinstance(node, NavigableString):
        return re.sub(r"\s+", " ", str(node))
    if not isinstance(node, Tag):
        return ""
    name = node.name.lower()
    if name in ("script", "style", "noscript", "iframe"):
        return ""
    if name == "br":
        return "\n"
    if name == "img":
        src = (node.get("src") or node.get("data-src") or "").strip()
        if src and not src.startswith("data:") and not _is_tracking_pixel(node, src):
            abs_url = urljoin(base_url, src)
            if abs_url not in image_urls:
                image_urls.append(abs_url)
            alt = (node.get("alt") or "").strip().replace("]", "")
            return f"\n\n![{alt}]({abs_url})\n\n"
        return ""

    inner = "".join(_render_inline(child, base_url, image_urls) for child in node.children)
    inner_stripped = inner.strip()
    if not inner_stripped:
        return ""

    if name in ("strong", "b"):
        return f"**{inner_stripped}**"
    if name in ("em", "i"):
        return f"*{inner_stripped}*"
    if name == "a":
        href = (node.get("href") or "").strip()
        if href and not href.startswith(("javascript:", "#")):
            abs_href = urljoin(base_url, href)
            if inner_stripped.startswith("!["):
                return inner_stripped
            return f"[{inner_stripped}]({abs_href})"
        return inner_stripped
    if name == "code":
        return f"`{inner_stripped}`"
    return inner


def html_to_structured_markdown(
    raw_html: str | None, base_url: str = ""
) -> tuple[str | None, list[str]]:
    """Convert article HTML into clean Markdown preserving paragraphs, headings, quotes, lists, and images."""
    if not raw_html:
        return None, []
    soup = BeautifulSoup(raw_html, "html.parser")
    for junk in soup.find_all(["script", "style", "noscript", "iframe", "form"]):
        junk.decompose()

    blocks: list[str] = []
    image_urls: list[str] = []

    def _walk(container: Tag) -> None:
        inline_buf: list[str] = []

        def _flush_inline() -> None:
            txt = "".join(inline_buf).strip()
            inline_buf.clear()
            if txt:
                blocks.append(txt)

        for child in container.children:
            if isinstance(child, NavigableString):
                s = re.sub(r"\s+", " ", str(child))
                if s.strip():
                    inline_buf.append(s)
                continue
            if not isinstance(child, Tag):
                continue

            tag = child.name.lower()
            if tag in ("h1", "h2", "h3", "h4"):
                _flush_inline()
                level = "##" if tag in ("h1", "h2") else "###"
                txt = "".join(_render_inline(c, base_url, image_urls) for c in child.children).strip()
                if txt:
                    blocks.append(f"{level} {txt}")
            elif tag == "p":
                _flush_inline()
                txt = "".join(_render_inline(c, base_url, image_urls) for c in child.children).strip()
                if txt:
                    blocks.append(txt)
            elif tag == "blockquote":
                _flush_inline()
                txt = "".join(_render_inline(c, base_url, image_urls) for c in child.children).strip()
                if txt:
                    quoted = "\n".join(f"> {line.strip()}" for line in txt.splitlines() if line.strip())
                    blocks.append(quoted)
            elif tag in ("ul", "ol"):
                _flush_inline()
                items: list[str] = []
                for idx, li in enumerate(child.find_all("li", recursive=False), start=1):
                    txt = "".join(_render_inline(c, base_url, image_urls) for c in li.children).strip()
                    if txt:
                        prefix = f"{idx}." if tag == "ol" else "-"
                        items.append(f"{prefix} {txt}")
                if items:
                    blocks.append("\n".join(items))
            elif tag == "figure":
                _flush_inline()
                img = child.find("img")
                if img:
                    md_img = _render_inline(img, base_url, image_urls).strip()
                    if md_img:
                        blocks.append(md_img)
                cap = child.find("figcaption")
                if cap:
                    cap_txt = cap.get_text(" ", strip=True)
                    if cap_txt:
                        blocks.append(f"*{cap_txt}*")
            elif tag == "img":
                _flush_inline()
                md_img = _render_inline(child, base_url, image_urls).strip()
                if md_img:
                    blocks.append(md_img)
            elif tag in ("div", "section", "article", "main"):
                _flush_inline()
                _walk(child)
            else:
                rendered = _render_inline(child, base_url, image_urls)
                if rendered:
                    inline_buf.append(rendered)

        _flush_inline()

    root = soup.body or soup
    _walk(root)

    if not blocks:
        fallback = _clean_plain_summary(raw_html, max_chars=None)
        return fallback, image_urls

    md = "\n\n".join(blocks)
    md = re.sub(r"\n{3,}", "\n\n", md).strip()
    return md, image_urls


def _extract_entry_media_images(entry: Any) -> list[str]:
    urls: list[str] = []
    for media in entry.get("media_content") or []:
        if isinstance(media, dict):
            u = (media.get("url") or "").strip()
            mtype = (media.get("type") or "").lower()
            if u and (not mtype or mtype.startswith("image/") or u.lower().endswith(_IMAGE_EXTS)):
                if u not in urls:
                    urls.append(u)
    for thumb in entry.get("media_thumbnail") or []:
        if isinstance(thumb, dict):
            u = (thumb.get("url") or "").strip()
            if u and u not in urls:
                urls.append(u)
    for enc in entry.get("enclosures") or []:
        if isinstance(enc, dict):
            u = (enc.get("href") or enc.get("url") or "").strip()
            mtype = (enc.get("type") or "").lower()
            if u and mtype.startswith("image/") and u not in urls:
                urls.append(u)
    return urls


def _guess_image_ext(content_type: str, data: bytes) -> str:
    ct = (content_type or "").lower()
    if "png" in ct or data.startswith(b"\x89PNG"):
        return ".png"
    if "webp" in ct or data[:4] == b"RIFF":
        return ".webp"
    if "gif" in ct or data.startswith(b"GIF8"):
        return ".gif"
    return ".jpg"


def _compress_image_bytes(
    data: bytes, ext: str, max_width: int = 1200, quality: int = 82, to_webp: bool = True
) -> tuple[bytes, str]:
    """Downscale oversized article images and compress with Pillow (skipping animated GIFs)."""
    if ext == ".gif":
        return data, ext
    try:
        from PIL import Image

        with Image.open(BytesIO(data)) as im:
            if getattr(im, "is_animated", False):
                return data, ext
            if im.width > max_width:
                new_h = max(1, int(im.height * (max_width / im.width)))
                im = im.resize((max_width, new_h), Image.Resampling.LANCZOS)
            buf = BytesIO()
            if to_webp:
                if im.mode not in ("RGB", "RGBA"):
                    im = im.convert("RGB")
                im.save(buf, format="WEBP", quality=quality, method=4)
                out = buf.getvalue()
                if len(out) < len(data):
                    return out, ".webp"
            else:
                fmt = "PNG" if ext == ".png" else ("WEBP" if ext == ".webp" else "JPEG")
                if fmt == "JPEG" and im.mode not in ("RGB", "L"):
                    im = im.convert("RGB")
                save_kw = {"optimize": True}
                if fmt in ("JPEG", "WEBP"):
                    save_kw["quality"] = quality
                im.save(buf, format=fmt, **save_kw)
                out = buf.getvalue()
                if len(out) < len(data):
                    return out, ext
    except Exception:
        pass
    return data, ext


def compress_existing_article_images(max_width: int = 1200, quality: int = 82) -> tuple[int, float]:
    """Optimize existing images in data/article_images/ in place (preserving filenames). Returns (count, saved_mb)."""
    if not ARTICLE_IMAGES_DIR.exists():
        return 0, 0.0
    optimized = 0
    saved_bytes = 0
    for f in ARTICLE_IMAGES_DIR.iterdir():
        if not f.is_file() or f.suffix.lower() not in _IMAGE_EXTS:
            continue
        try:
            raw = f.read_bytes()
            new_bytes, _ = _compress_image_bytes(
                raw, f.suffix.lower(), max_width=max_width, quality=quality, to_webp=False
            )
            if len(new_bytes) < len(raw) - 2048:
                f.write_bytes(new_bytes)
                saved_bytes += len(raw) - len(new_bytes)
                optimized += 1
        except Exception:
            continue
    return optimized, saved_bytes / (1024 * 1024)


async def _cache_article_image(client: httpx.AsyncClient, img_url: str) -> str | None:
    """Download, downscale, and cache an article image locally into data/article_images/."""
    ARTICLE_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(img_url.encode("utf-8")).hexdigest()[:16]
    for ext in _IMAGE_EXTS:
        existing = ARTICLE_IMAGES_DIR / f"{digest}{ext}"
        if existing.is_file() and existing.stat().st_size > 1024:
            return f"/article-images/{existing.name}"

    try:
        resp = await client.get(img_url, timeout=8.0)
        if resp.status_code != 200:
            return None
        ct = resp.headers.get("content-type", "")
        if "image" not in ct.lower():
            return None
        if len(resp.content) < 1024 or len(resp.content) > _MAX_IMAGE_BYTES:
            return None
        ext = _guess_image_ext(ct, resp.content)
        img_bytes, final_ext = await asyncio.to_thread(
            _compress_image_bytes, resp.content, ext, 1200, 82, True
        )
        out_path = ARTICLE_IMAGES_DIR / f"{digest}{final_ext}"
        out_path.write_bytes(img_bytes)
        return f"/article-images/{out_path.name}"
    except Exception:
        return None


def _is_truncated_article(url: str, full_md: str | None) -> bool:
    """Detect RSS entries that only include a teaser/excerpt and should be fetched in full."""
    u_low = (url or "").lower()
    if any(dom in u_low for dom in _FULL_FETCH_DOMAINS):
        return True
    txt_low = (full_md or "").lower()
    if any(m in txt_low for m in _TRUNCATED_MARKERS):
        return True
    return False


def _extract_full_page_html(page_html: str, url: str) -> str:
    """Extract clean article body HTML from a full web page (specialized for Ars Technica + general fallback)."""
    soup = BeautifulSoup(page_html, "html.parser")
    for junk in soup.find_all(["script", "style", "noscript", "iframe", "form", "svg", "button"]):
        junk.decompose()

    u_low = (url or "").lower()
    if "arstechnica.com" in u_low:
        art = soup.select_one("article") or soup
        parts: list[str] = []
        # Optional lead/hero figure outside post-content
        hero_fig = art.select_one("figure.intro-image, figure.ars-hero-image, header figure")
        if hero_fig:
            for j in hero_fig.select(".enlarge-link, .gallery-controls, .credit-overlay"):
                j.decompose()
            parts.append(str(hero_fig))
        # Ars Technica splits long articles (including Rocket Report) across multiple div.post-content blocks
        content_blocks = art.select("div.post-content")
        for blk in content_blocks:
            for junk_sel in (
                ".ars-interlude-container",
                ".ad-wrapper",
                ".ad-container",
                ".newsletter-signup",
                ".story-sidebar",
                ".enlarge-link",
                ".gallery-controls",
                "aside",
                "nav",
                "footer",
            ):
                for j in blk.select(junk_sel):
                    j.decompose()
            parts.append(str(blk))
        if parts:
            return "\n".join(parts)

    # General fallback for other outlets
    container = (
        soup.select_one("article .entry-content")
        or soup.select_one("article .article-body")
        or soup.select_one("article .post-content")
        or soup.select_one("article")
        or soup.select_one("main")
    )
    if container is None:
        return ""
    for junk_sel in (
        "nav",
        "header",
        "footer",
        "aside",
        ".share",
        ".social",
        ".related",
        ".comments",
        ".newsletter",
        ".advertisement",
        ".ad-wrapper",
    ):
        for j in container.select(junk_sel):
            j.decompose()
    return str(container)


async def fetch_full_article_markdown(
    client: httpx.AsyncClient, url: str
) -> tuple[str | None, list[str]]:
    """Fetch full web article HTML, extract clean body (handling multi-page Ars articles), and cache images."""
    if not url or not url.startswith(("http://", "https://")):
        return None, []
    try:
        resp = await client.get(url, timeout=15.0)
        if resp.status_code != 200 or not resp.text:
            return None, []
        html_parts = [await asyncio.to_thread(_extract_full_page_html, resp.text, url)]

        # Check for multi-page Ars Technica articles (e.g. /2/, /3/ inside .page-numbers)
        if "arstechnica.com" in url.lower():
            soup = BeautifulSoup(resp.text, "html.parser")
            seen_pages = {url.rstrip("/")}
            next_urls: list[str] = []
            for a in soup.select(".page-numbers a[href], nav.page-numbers a[href]"):
                href = urljoin(url, str(a.get("href") or "")).rstrip("/")
                if (
                    href
                    and href not in seen_pages
                    and href.startswith(url.rstrip("/"))
                    and re.search(r"/\d+$", href)
                ):
                    seen_pages.add(href)
                    next_urls.append(href)
            for pg_url in next_urls[:4]:
                try:
                    pg_resp = await client.get(pg_url, timeout=12.0)
                    if pg_resp.status_code == 200 and pg_resp.text:
                        html_parts.append(
                            await asyncio.to_thread(_extract_full_page_html, pg_resp.text, pg_url)
                        )
                except Exception:
                    break

        combined_html = "\n".join(p for p in html_parts if p and p.strip())
        if not combined_html:
            return None, []
        full_md, imgs = await asyncio.to_thread(html_to_structured_markdown, combined_html, url)
        if not full_md:
            return None, []
        for img_url in imgs[:_MAX_IMAGES_PER_ARTICLE]:
            local_path = await _cache_article_image(client, img_url)
            if local_path:
                full_md = full_md.replace(img_url, local_path)
        return full_md, imgs
    except Exception as exc:
        logger.debug("Full article fetch failed for %s: %s", url, exc)
        return None, []


async def fetch_and_save_full_article(article_id: int, url: str) -> str | None:
    """On-demand helper: fetch full article text from web, cache images, and persist to DB."""
    async with httpx.AsyncClient(
        timeout=HTTP_TIMEOUT_SECONDS,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        full_md, _ = await fetch_full_article_markdown(client, url)
    if full_md and len(full_md) > 120:
        await asyncio.to_thread(update_article_full_text, article_id, full_md)
        return full_md
    return None


def _extract_published_iso(entry: Any) -> str:
    struct = entry.get("published_parsed") or entry.get("updated_parsed")
    if struct:
        try:
            dt = datetime.fromtimestamp(timegm(struct), tz=timezone.utc)
            return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            pass
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def is_sponsored_entry(feed_name: str, entry: Any, summary: str | None = None) -> bool:
    """Detect sponsored / brand-studio articles (notably from SpaceNews RSS)."""
    author = (entry.get("author") or "").strip().lower()
    title = (entry.get("title") or "").strip().lower()
    url = (entry.get("link") or "").strip().lower()

    if any(kw in author for kw in SPONSORED_KEYWORDS):
        return True
    if any(kw in url for kw in ("/sponsored/", "/partner-content/", "/brand-studio/")):
        return True
    if title.startswith(("sponsored:", "[sponsored]", "(sponsored)")):
        return True

    tags = entry.get("tags") or []
    for tag in tags:
        term = str((tag.get("term") if isinstance(tag, dict) else getattr(tag, "term", "")) or "").lower()
        label = str((tag.get("label") if isinstance(tag, dict) else getattr(tag, "label", "")) or "").lower()
        combined = f"{term} {label}"
        if any(kw in combined for kw in SPONSORED_KEYWORDS):
            return True
        if "spacenews" in feed_name.lower() and ("press release" in combined or "sponsored" in combined):
            return True

    if summary and any(
        phrase in summary.lower()
        for phrase in ("sponsored content", "spacenews brand studio", "paid partnership")
    ):
        return True

    return False


def is_spaceminds_podcast_entry(
    feed_name: str, entry: Any, summary: str | None = None
) -> bool:
    """Filter out SpaceNews 'SpaceMinds' podcast episodes from the news feed."""
    author = (entry.get("author") or "").strip().lower()
    title = (entry.get("title") or "").strip().lower()
    url = (entry.get("link") or "").strip().lower()
    is_spacenews = "spacenews" in (feed_name or "").lower()

    if any(k in title for k in ("spaceminds", "space minds")):
        return True
    if any(k in url for k in ("spaceminds", "space-minds")):
        return True
    if any(k in author for k in ("spaceminds", "space minds")):
        return True
    if is_spacenews and "/podcast" in url:
        return True

    tags = entry.get("tags") or []
    for tag in tags:
        term = str((tag.get("term") if isinstance(tag, dict) else getattr(tag, "term", "")) or "").lower()
        label = str((tag.get("label") if isinstance(tag, dict) else getattr(tag, "label", "")) or "").lower()
        combined = f"{term} {label}"
        if any(k in combined for k in ("spaceminds", "space minds")):
            return True
        if is_spacenews and "podcast" in combined:
            return True

    if summary and any(k in summary.lower() for k in ("spaceminds", "space minds podcast")):
        return True

    return False


async def _fetch_single_feed(
    client: httpx.AsyncClient, feed: dict[str, Any]
) -> dict[str, Any]:
    feed_id = feed["id"]
    feed_name = feed["name"]
    feed_url = feed["url"]
    is_primary = int(feed.get("is_primary_source") or 0)

    cond_headers: dict[str, str] = {}
    if feed.get("etag"):
        cond_headers["If-None-Match"] = str(feed["etag"])
    if feed.get("last_modified"):
        cond_headers["If-Modified-Since"] = str(feed["last_modified"])

    resp_etag: str | None = None
    resp_last_mod: str | None = None
    try:
        response = await client.get(feed_url, headers=cond_headers)
        if response.status_code == 304:
            now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            await asyncio.to_thread(mark_feed_fetched, feed_id, now_iso)
            return {"ok": True, "feed": feed_name, "inserted": 0, "new_articles": [], "error": None}
        response.raise_for_status()
        resp_etag = response.headers.get("etag")
        resp_last_mod = response.headers.get("last-modified")
        parsed = await asyncio.to_thread(feedparser.parse, response.text)
    except Exception as exc:
        logger.warning("RSS fetch failed for %s (%s): %s", feed_name, feed_url, exc)
        return {"ok": False, "feed": feed_name, "inserted": 0, "error": str(exc)}

    # Fast batch pre-check: skip already-stored articles before running BeautifulSoup / image checks
    candidate_ids = [
        (e.get("link") or "").strip() or (e.get("id") or "").strip()
        for e in parsed.entries
    ]
    existing_ids = await asyncio.to_thread(get_existing_article_external_ids, candidate_ids)

    inserted = 0
    new_articles: list[dict[str, Any]] = []
    for entry in parsed.entries:
        url = (entry.get("link") or "").strip()
        external_id = url or (entry.get("id") or "").strip()
        title = (entry.get("title") or "").strip()
        if not external_id or not title:
            continue
        if external_id in existing_ids:
            continue
        if not url:
            url = external_id

        author = (entry.get("author") or "").strip() or None
        raw_summary = entry.get("summary") or entry.get("description") or ""
        summary = await asyncio.to_thread(_clean_plain_summary, raw_summary, 600)

        if is_sponsored_entry(feed_name, entry, summary):
            logger.debug("Filtered sponsored article from %s: %s", feed_name, title)
            continue

        if is_spaceminds_podcast_entry(feed_name, entry, summary):
            logger.debug("Filtered SpaceMinds podcast episode from %s: %s", feed_name, title)
            continue

        # Prefer rich entry.content HTML, falling back to raw_summary HTML
        content_list = entry.get("content") or []
        raw_rich_html = ""
        if isinstance(content_list, list) and content_list:
            raw_rich_html = "\n".join(
                c.get("value", "") for c in content_list if isinstance(c, dict) and c.get("value")
            )
        if not raw_rich_html.strip():
            raw_rich_html = raw_summary

        full_md, body_imgs = await asyncio.to_thread(html_to_structured_markdown, raw_rich_html, url)
        media_imgs = _extract_entry_media_images(entry)

        # If the RSS entry is only a truncated teaser (e.g. Ars Technica Rocket Report), fetch the full web article
        fetched_full = False
        if _is_truncated_article(url, full_md):
            web_md, _ = await fetch_full_article_markdown(client, url)
            if web_md and len(web_md) > len(full_md or "") + 150:
                full_md = web_md
                fetched_full = True

        if not fetched_full:
            # Only prepend lead media image when the article body doesn't already have an image
            all_imgs = list(body_imgs)
            if media_imgs and not body_imgs:
                lead = media_imgs[0]
                all_imgs.insert(0, lead)
                full_md = f"![]({lead})\n\n{full_md or ''}".strip()

            # Cache up to _MAX_IMAGES_PER_ARTICLE images locally for offline reading
            if full_md and all_imgs:
                for img_url in all_imgs[:_MAX_IMAGES_PER_ARTICLE]:
                    local_path = await _cache_article_image(client, img_url)
                    if local_path:
                        full_md = full_md.replace(img_url, local_path)

        published_at = _extract_published_iso(entry)

        if await asyncio.to_thread(
            insert_article_if_new,
            feed_id=feed_id,
            external_id=external_id,
            title=title,
            url=url,
            author=author,
            summary=summary,
            full_text=full_md,
            published_at=published_at,
            source_kind="rss",
            is_primary_source=is_primary,
        ):
            inserted += 1
            existing_ids.add(external_id)
            new_articles.append(
                {
                    "title": title,
                    "summary": summary,
                    "url": url,
                    "feed_name": feed_name,
                    "is_primary_source": is_primary,
                }
            )

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    await asyncio.to_thread(mark_feed_fetched, feed_id, now_iso, resp_etag, resp_last_mod)
    return {"ok": True, "feed": feed_name, "inserted": inserted, "new_articles": new_articles, "error": None}


async def sync_rss_feeds() -> dict[str, Any]:
    """Fetch all enabled RSS feeds concurrently and store deduplicated articles."""
    feeds = [f for f in list_feeds(enabled_only=True) if f.get("source_type") == "rss"]
    if not feeds:
        return {"ok": True, "inserted": 0, "feeds_ok": 0, "feeds_failed": 0, "errors": []}

    async with httpx.AsyncClient(
        timeout=HTTP_TIMEOUT_SECONDS,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        results = await asyncio.gather(
            *(_fetch_single_feed(client, feed) for feed in feeds),
            return_exceptions=False,
        )

    feeds_ok = sum(1 for r in results if r["ok"])
    feeds_failed = len(results) - feeds_ok
    inserted = sum(r["inserted"] for r in results)
    errors = [f"{r['feed']}: {r['error']}" for r in results if not r["ok"]]
    all_new: list[dict[str, Any]] = []
    for r in results:
        all_new.extend(r.get("new_articles") or [])
    if all_new:
        await asyncio.to_thread(notify_new_articles, all_new)

    if feeds_ok > 0:
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        set_setting("last_sync_rss", now_iso)
        set_setting("last_sync_at", now_iso)

    return {
        "ok": feeds_ok > 0,
        "inserted": inserted,
        "feeds_ok": feeds_ok,
        "feeds_failed": feeds_failed,
        "errors": errors,
    }
