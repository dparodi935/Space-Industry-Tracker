"""Reusable offline-first source/provider logo + badge component."""

import hashlib
from typing import Callable, Optional

from nicegui import ui

from services.logo_cache import get_cached_logo_url

SHORT_SOURCE_NAMES: dict[str, str] = {
    "esa top news": "ESA",
    "nasa news releases": "NASA",
    "ars technica (space)": "Ars",
    "european spaceflight": "Eur. Spaceflight",
    "the space review": "Space Review",
    "spaceflight now": "SFN",
    "spacepolicyonline": "SpacePolicy",
    "payload space": "Payload",
}


def short_source_name(name: Optional[str]) -> str:
    """Return a concise display name for compact chips (e.g. 'ESA Top News' -> 'ESA')."""
    raw = (name or "Unknown").strip()
    return SHORT_SOURCE_NAMES.get(raw.lower(), raw)

_FALLBACK_COLORS = [
    "#0284c7",  # sky
    "#0d9488",  # teal
    "#7c3aed",  # violet
    "#d97706",  # amber
    "#2563eb",  # blue
    "#059669",  # emerald
    "#db2777",  # pink
    "#4f46e5",  # indigo
]


def _initials(name: str) -> str:
    words = [w for w in name.replace("-", " ").split() if w and w[0].isalnum()]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


def _color_for_name(name: str) -> str:
    digest = hashlib.md5(name.lower().encode("utf-8")).digest()
    return _FALLBACK_COLORS[digest[0] % len(_FALLBACK_COLORS)]


def render_source_logo(
    name: Optional[str],
    url: Optional[str] = None,
    size_px: int = 20,
    with_tooltip: bool = False,
) -> None:
    """Render a locally cached logo using a lightweight native <img> (instant paint, zero Quasar overhead)."""
    display_name = (name or "Unknown").strip()
    logo_url = get_cached_logo_url(display_name, url)

    if logo_url:
        el = ui.element("img").props(f'src="{logo_url}" alt="{display_name}"').style(
            f"width: {size_px}px; height: {size_px}px; border-radius: 5px; "
            "object-fit: contain; overflow: hidden; background: transparent; flex-shrink: 0; display: block;"
        )
        if with_tooltip:
            el.props(f'title="{display_name.replace(chr(34), chr(39))}"')
    else:
        bg = _color_for_name(display_name)
        font_px = max(9, int(size_px * 0.48))
        el = ui.label(_initials(display_name)).style(
            f"width: {size_px}px; height: {size_px}px; border-radius: 5px; "
            f"background: {bg}; color: #fff; font-size: {font_px}px; font-weight: 700; "
            "display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0;"
        )
        if with_tooltip:
            el.props(f'title="{display_name.replace(chr(34), chr(39))}"')


def render_source_chip(
    name: Optional[str],
    url: Optional[str] = None,
    is_primary: bool = False,
    logo_size: int = 18,
    compact: bool = False,
    on_click: Optional[Callable[[], None]] = None,
) -> None:
    """Render a compact logo + source name chip (optionally clickable to filter by outlet)."""
    raw_name = (name or "Unknown").strip()
    display_name = short_source_name(raw_name) if compact else raw_name
    border_cls = "border-amber-500/45 text-amber-300" if is_primary else "border-sky-500/35"
    click_cls = "cursor-pointer hover:bg-sky-500/15 transition-colors" if on_click else ""
    row = ui.row().classes(
        f"items-center gap-1.5 px-2 py-0.5 rounded border {border_cls} {click_cls} shrink-0 flex-nowrap"
    )
    if on_click:
        row.on("click", lambda _: on_click())
        row.props(f'title="Show all articles from {raw_name}"')
    with row:
        render_source_logo(raw_name, url=url, size_px=logo_size)
        ui.label(display_name).classes("text-xs font-medium whitespace-nowrap")
