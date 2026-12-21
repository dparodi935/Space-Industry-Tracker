"""Offline-first local logo/favicon cache for news outlets, space agencies, and launch providers."""

import asyncio
import logging
from pathlib import Path
import re
from typing import Optional
from urllib.parse import urlparse

import httpx

from config import LOGOS_DIR, USER_AGENT

logger = logging.getLogger(__name__)

# Known domains for seeded news outlets, space agencies, and major launch providers
KNOWN_DOMAINS: dict[str, str] = {
    # News outlets & agencies
    "ars technica (space)": "arstechnica.com",
    "ars technica": "arstechnica.com",
    "spacenews": "spacenews.com",
    "spaceflight now": "spaceflightnow.com",
    "payload space": "payloadspace.com",
    "european spaceflight": "europeanspaceflight.com",
    "china-in-space": "china-in-space.com",
    "spacepolicyonline": "spacepolicyonline.com",
    "the space review": "thespacereview.com",
    "nasa news releases": "nasa.gov",
    "nasa": "nasa.gov",
    "esa top news": "esa.int",
    "esa": "esa.int",
    "uk space agency": "gov.uk",
    "uksa": "gov.uk",
    # Launch providers
    "spacex": "spacex.com",
    "rocket lab": "rocketlabusa.com",
    "rocket lab ltd": "rocketlabusa.com",
    "united launch alliance": "ulalaunch.com",
    "ula": "ulalaunch.com",
    "blue origin": "blueorigin.com",
    "arianespace": "arianespace.com",
    "isro": "isro.gov.in",
    "indian space research organization": "isro.gov.in",
    "jaxa": "jaxa.jp",
    "japan aerospace exploration agency": "jaxa.jp",
    "roscosmos": "roscosmos.ru",
    "russian federal space agency (roscosmos)": "roscosmos.ru",
    "china aerospace science and technology corporation": "spacechina.com",
    "casc": "spacechina.com",
    "cast": "spacechina.com",
    "china academy of space technology": "spacechina.com",
    "cnsa": "cnsa.gov.cn",
    "china national space administration": "cnsa.gov.cn",
    "orienspace": "orienspace.com",
    "orienspace technology": "orienspace.com",
    "galactic energy": "galactic-energy.cn",
    "landspace": "landspace.com",
    "cas space": "cas-space.com",
    "space pioneer": "tianbingkeji.com",
    "firefly aerospace": "fireflyspace.com",
    "relativity space": "relativityspace.com",
    "stoke space": "stokespace.com",
    "northrop grumman": "northropgrumman.com",
    "northrop grumman space systems": "northropgrumman.com",
    "boeing": "boeing.com",
    "mitsubishi heavy industries": "mhi.com",
    "gilmour space": "gspace.com",
    "isar aerospace": "isaraerospace.com",
    "pld space": "pldspace.com",
    "pld aerospace": "pldspace.com",
    "rocket factory augsburg": "rfa.space",
    "the exploration company": "exploration.space",
    "avio": "avio.com",
    "avio s.p.a": "avio.com",
    "khrunichev state research and production space center": "khrunichev.ru",
}

# Clean high-res direct logo sources for providers whose default favicons are missing or low-quality
DIRECT_LOGO_URLS: dict[str, list[str]] = {
    "europeanspaceflight.com": [
        "https://europeanspaceflight.com/wp-content/uploads/2021/12/cropped-European-Spaceflight-logo-192x192.png",
        "https://europeanspaceflight.com/wp-content/uploads/2021/12/cropped-European-Spaceflight-logo.png",
    ],
    "avio.com": [
        "https://upload.wikimedia.org/wikipedia/commons/thumb/a/a3/Avio_logo.svg/240px-Avio_logo.svg.png",
        "https://www.avio.com/sites/default/files/logo-avio.png",
    ],
    "spacechina.com": [
        "https://upload.wikimedia.org/wikipedia/en/thumb/5/5d/CASC_logo.svg/240px-CASC_logo.svg.png",
        "https://upload.wikimedia.org/wikipedia/commons/thumb/3/3e/CASC_logo.svg/240px-CASC_logo.svg.png",
        "https://icons.duckduckgo.com/ip3/spacechina.com.ico",
    ],
    "ulalaunch.com": [
        "https://upload.wikimedia.org/wikipedia/commons/thumb/e/e1/United_Launch_Alliance_logo.svg/240px-United_Launch_Alliance_logo.svg.png",
        "https://icons.duckduckgo.com/ip3/ulalaunch.com.ico",
    ],
    "isro.gov.in": [
        "https://upload.wikimedia.org/wikipedia/commons/thumb/b/bd/Indian_Space_Research_Organisation_Logo.svg/240px-Indian_Space_Research_Organisation_Logo.svg.png",
        "https://icons.duckduckgo.com/ip3/isro.gov.in.ico",
    ],
    "jaxa.jp": [
        "https://upload.wikimedia.org/wikipedia/commons/thumb/8/85/Jaxa_logo.svg/240px-Jaxa_logo.svg.png",
        "https://icons.duckduckgo.com/ip3/jaxa.jp.ico",
    ],
    "roscosmos.ru": [
        "https://upload.wikimedia.org/wikipedia/commons/thumb/4/41/Roscosmos_logo_en.svg/240px-Roscosmos_logo_en.svg.png",
        "https://icons.duckduckgo.com/ip3/roscosmos.ru.ico",
    ],
}

_EXTS = (".png", ".ico", ".svg", ".jpg", ".webp")
_LOGO_URL_CACHE: dict[tuple[str, str], Optional[str]] = {}
_LOGOS_DIR_READY = False


def invalidate_logo_cache() -> None:
    """Clear the in-memory logo lookup cache (e.g. after downloading new logos)."""
    _LOGO_URL_CACHE.clear()


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
    return slug or "source"


def resolve_domain(name: Optional[str], url: Optional[str] = None) -> Optional[str]:
    """Resolve a canonical domain for a source/provider name or URL."""
    key = (name or "").strip().lower()
    if key in KNOWN_DOMAINS:
        return KNOWN_DOMAINS[key]
    for known_name, domain in KNOWN_DOMAINS.items():
        if known_name in key or (key and key in known_name):
            return domain
    if url:
        try:
            host = (urlparse(url).netloc or "").lower()
            if host.startswith("www."):
                host = host[4:]
            if host:
                return host
        except Exception:
            pass
    return None


def get_cached_logo_url(name: Optional[str], url: Optional[str] = None) -> Optional[str]:
    """Return local '/logos/<file>' path using an in-memory cache (0 disk syscalls after first lookup)."""
    global _LOGOS_DIR_READY
    cache_key = ((name or "").strip().lower(), (url or "").strip().lower())
    if cache_key in _LOGO_URL_CACHE:
        return _LOGO_URL_CACHE[cache_key]

    if not _LOGOS_DIR_READY:
        LOGOS_DIR.mkdir(parents=True, exist_ok=True)
        _LOGOS_DIR_READY = True

    domain = resolve_domain(name, url)
    candidates: list[str] = []
    if domain:
        candidates.append(_slugify(domain))
    if name:
        candidates.append(_slugify(name))

    found: Optional[str] = None
    for slug in candidates:
        for ext in _EXTS:
            path = LOGOS_DIR / f"{slug}{ext}"
            if path.is_file() and path.stat().st_size > 0:
                found = f"/logos/{path.name}"
                break
        if found:
            break

    _LOGO_URL_CACHE[cache_key] = found
    return found


def _guess_extension(content_type: str, data: bytes) -> str:
    ct = (content_type or "").lower()
    if "svg" in ct or data[:64].lstrip().startswith(b"<svg"):
        return ".svg"
    if "png" in ct or data.startswith(b"\x89PNG"):
        return ".png"
    if "jpeg" in ct or "jpg" in ct or data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if "webp" in ct or data[:4] == b"RIFF":
        return ".webp"
    if "icon" in ct or data.startswith(b"\x00\x00\x01\x00"):
        return ".ico"
    return ".png"


async def _download_domain_logo(
    client: httpx.AsyncClient, domain: str, force: bool = False
) -> bool:
    slug = _slugify(domain)
    if not force:
        for ext in _EXTS:
            if (LOGOS_DIR / f"{slug}{ext}").is_file():
                return True

    candidate_urls = [
        *DIRECT_LOGO_URLS.get(domain, []),
        f"https://www.google.com/s2/favicons?domain={domain}&sz=128",
        f"https://icons.duckduckgo.com/ip3/{domain}.ico",
        f"https://{domain}/apple-touch-icon.png",
        f"https://{domain}/favicon.ico",
    ]
    for target in candidate_urls:
        try:
            resp = await client.get(target)
            if resp.status_code == 200 and len(resp.content) >= 150:
                ct = resp.headers.get("content-type", "")
                if "html" in ct.lower():
                    continue
                ext = _guess_extension(ct, resp.content)
                # Remove stale extensions if force-refreshing
                if force:
                    for old_ext in _EXTS:
                        old_p = LOGOS_DIR / f"{slug}{old_ext}"
                        if old_p.is_file():
                            old_p.unlink(missing_ok=True)
                out_path = LOGOS_DIR / f"{slug}{ext}"
                out_path.write_bytes(resp.content)
                return True
        except Exception:
            continue
    return False


async def cache_logos_for_sources(sources: list[tuple[Optional[str], Optional[str]]]) -> int:
    """Download and cache missing logos locally in data/logos/. Fails silently offline."""
    LOGOS_DIR.mkdir(parents=True, exist_ok=True)
    domains: set[str] = set()
    for name, url in sources:
        dom = resolve_domain(name, url)
        if dom:
            domains.add(dom)

    if not domains:
        return 0

    saved = 0
    try:
        async with httpx.AsyncClient(
            timeout=8.0,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            results = await asyncio.gather(
                *(_download_domain_logo(client, d) for d in sorted(domains)),
                return_exceptions=True,
            )
            saved = sum(1 for r in results if r is True)
            if saved:
                invalidate_logo_cache()
    except Exception as exc:
        logger.debug("Logo caching skipped/offline: %s", exc)
    return saved
