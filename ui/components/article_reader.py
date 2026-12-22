"""Shared Article Reader renderer + Dashboard popup modal with popup note capture & full-bleed mode."""

from datetime import datetime, timezone
import json
import re
from typing import Any, Callable, Optional

from nicegui import ui

from db.repository import get_article, get_article_by_url, toggle_article_star, update_article_triage
from services.rss_fetcher import fetch_and_save_full_article
from ui.components.reader_state import reader_state
from ui.components.source_badge import render_source_chip

_MD_IMG_LINE = re.compile(r"^\s*!\[[^\]]*\]\([^)]+\)\s*$")
_MD_LINK_RE = re.compile(r"(?<!!)\[([^\]]+)\]\((https?://[^)\s]+)\)")


def _prepare_reader_markdown(raw_md: str) -> str:
    """Remove duplicate leading images and route internal links to stored articles when available."""
    blocks = [b for b in raw_md.split("\n\n") if b.strip()]
    if len(blocks) >= 2 and _MD_IMG_LINE.match(blocks[0]) and _MD_IMG_LINE.match(blocks[1]):
        blocks.pop(1)
    cleaned = "\n\n".join(blocks)

    def _replace_link(match: re.Match[str]) -> str:
        label, href = match.group(1), match.group(2)
        stored = get_article_by_url(href)
        if stored:
            return f"[{label}](/open-article/{stored['id']})"
        return match.group(0)

    return _MD_LINK_RE.sub(_replace_link, cleaned)


def format_short_date(iso_str: str) -> str:
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00")).astimezone()
        return dt.strftime("%b %d")
    except Exception:
        return (iso_str or "")[:10]


def format_iso_date(iso_str: str) -> str:
    if iso_str and len(iso_str) >= 10:
        return iso_str[:10]
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def format_exact_local_datetime(iso_str: str) -> str:
    """Format ISO UTC timestamp into exact local date + HH:MM (e.g. '2026-12-18 14:32')."""
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00")).astimezone()
        return dt.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return (iso_str or "")[:16]


def render_article_reader_content(
    art: dict[str, Any],
    quick_capture: Optional[Any] = None,
    on_triage_changed: Optional[Callable[[], None]] = None,
    show_dashboard_shortcuts: bool = False,
    show_open_in_tab: bool = True,
    show_expand_to_reader: bool = False,
    on_close: Optional[Callable[[], None]] = None,
    on_marked_read: Optional[Callable[[], None]] = None,
    on_moved_to_read: Optional[Callable[[], None]] = None,
    on_prev: Optional[Callable[[], None]] = None,
    on_next: Optional[Callable[[], None]] = None,
    nav_position: Optional[str] = None,
    scroll_height_cls: str = "h-[54vh]",
    full_bleed: bool = False,
) -> None:
    """Render an article/tweet view with compact icon-only toolbar, rich Markdown/images, and optional Prev/Next skim arrows."""
    # Lazy-load full_text if the list query omitted it for fast headline rendering
    if art.get("full_text") is None and art.get("id"):
        full_row = get_article(int(art["id"]))
        if full_row and full_row.get("full_text"):
            art["full_text"] = full_row["full_text"]
    is_x_post = (art.get("source_kind") or "") == "x_post"
    pub_date = (
        format_exact_local_datetime(art.get("published_at") or "")
        if is_x_post
        else format_iso_date(art.get("published_at") or "")
    )
    is_primary = bool(art.get("is_primary_source"))
    triage_status = art.get("triage_status") or "inbox"

    # Compact single-row header: source logo + date/author on left, Prev/Next + icon-only toolbar on right
    with ui.row().classes("w-full items-center justify-between gap-2 flex-wrap"):
        with ui.row().classes("items-center gap-2 flex-wrap"):
            if is_x_post:
                ui.badge(art.get("author") or "@x", color="sky").classes("text-xs font-semibold px-2 py-0.5")
            else:
                render_source_chip(
                    art["feed_name"],
                    url=art.get("url"),
                    is_primary=is_primary,
                    logo_size=20,
                    compact=is_primary,
                )
            if is_primary:
                ui.badge("PRESS RELEASE", color="amber").classes("text-xs font-semibold")
            ui.label(pub_date).classes("text-sm font-mono opacity-75")
            if art.get("author") and not is_x_post:
                ui.label(f"· {art['author']}").classes("text-sm opacity-70")

        # Compact icon-only action toolbar with hover tooltips
        with ui.row().classes("items-center gap-1"):
            if on_prev is not None or on_next is not None:
                with ui.row().classes("items-center gap-0.5 mr-2 px-1.5 py-0.5 rounded-lg bg-white/5 border border-white/10"):
                    prev_btn = ui.button(
                        icon="chevron_left",
                        on_click=on_prev if on_prev else (lambda: None),
                    ).props("flat dense round size=sm color=sky")
                    prev_btn.set_enabled(on_prev is not None)
                    with prev_btn:
                        ui.tooltip("Previous")
                    if nav_position:
                        ui.label(nav_position).classes("text-xs font-mono opacity-75 px-1")
                    next_btn = ui.button(
                        icon="chevron_right",
                        on_click=on_next if on_next else (lambda: None),
                    ).props("flat dense round size=sm color=sky")
                    next_btn.set_enabled(on_next is not None)
                    with next_btn:
                        ui.tooltip("Next")
            is_starred_now = bool(art.get("is_starred"))

            def _toggle_star_reader() -> None:
                new_val = toggle_article_star(art["id"])
                art["is_starred"] = 1 if new_val else 0
                star_btn.props(
                    f"icon={'star' if new_val else 'star_border'} "
                    f"color={'amber' if new_val else 'grey-5'}"
                )
                if on_triage_changed:
                    on_triage_changed()

            star_btn = ui.button(
                icon="star" if is_starred_now else "star_border",
                on_click=_toggle_star_reader,
            ).props(f"flat dense round size=md color={'amber' if is_starred_now else 'grey-5'}")
            with star_btn:
                ui.tooltip("Star / Highlight Article")

            if triage_status != "inbox":
                def _move_to_unread() -> None:
                    update_article_triage(art["id"], "inbox")
                    art["triage_status"] = "inbox"
                    ui.notify("Moved to Unread.", type="info")
                    if on_triage_changed:
                        on_triage_changed()

                with ui.button(icon="mark_email_unread", on_click=_move_to_unread).props(
                    "flat dense round color=sky"
                ):
                    ui.tooltip("Move to Unread")

            if triage_status != "done":
                def _mark_read() -> None:
                    update_article_triage(art["id"], "done")
                    art["triage_status"] = "done"
                    ui.notify("Marked as Read.", type="positive")
                    if on_triage_changed:
                        on_triage_changed()
                    if on_marked_read:
                        on_marked_read()
                    elif on_close and show_dashboard_shortcuts:
                        on_close()

                with ui.button(icon="check_circle", on_click=_mark_read).props(
                    "flat dense round color=positive"
                ):
                    ui.tooltip("Mark Read (Ctrl+D)")

            if triage_status != "to_read":
                def _move_to_read() -> None:
                    update_article_triage(art["id"], "to_read")
                    art["triage_status"] = "to_read"
                    ui.notify("Moved to To Read.", type="info")
                    if on_triage_changed:
                        on_triage_changed()
                    if on_moved_to_read:
                        on_moved_to_read()

                with ui.button(icon="bookmark_add", on_click=_move_to_read).props(
                    "flat dense round color=amber"
                ):
                    ui.tooltip("Move to To Read (Ctrl+A)")

            if triage_status != "archived":
                with ui.button(
                    icon="archive",
                    on_click=lambda: (
                        update_article_triage(art["id"], "archived"),
                        ui.notify("Archived.", type="info"),
                        on_triage_changed() if on_triage_changed else None,
                    ),
                ).props("flat dense round color=grey"):
                    ui.tooltip("Archive")

            if quick_capture is not None:
                def _open_note_popup() -> None:
                    quick_capture.open(
                        prefill={
                            "title": art["title"],
                            "source_url": art["url"],
                            "linked_article_id": art["id"],
                            "event_date": pub_date,
                            "feed_name": art.get("feed_name") or "",
                            "summary": art.get("summary") or "",
                        }
                    )

                with ui.button(icon="note_add", on_click=_open_note_popup).props(
                    "flat dense round color=secondary"
                ):
                    ui.tooltip("Add Note to Intel Log")

            ui.separator().props("vertical").classes("h-5 mx-0.5")

            if show_expand_to_reader:
                def _expand_to_fullscreen_reader() -> None:
                    ret = reader_state.current_route if reader_state.current_route != "/reader" else None
                    reader_state.open_tab(art["id"], return_route=ret)
                    if on_close:
                        on_close()
                    ui.navigate.to("/reader")

                ui.button(
                    "Expand Fullscreen",
                    icon="open_in_full",
                    on_click=_expand_to_fullscreen_reader,
                ).props("color=primary unelevated dense no-caps").classes("px-3 mr-1")

            if show_dashboard_shortcuts:
                def _open_in_news_tab() -> None:
                    reader_state.set_news_focus(
                        article_id=art["id"],
                        is_primary=1 if is_primary else 0,
                        triage_status=art.get("triage_status") or "inbox",
                    )
                    if on_close:
                        on_close()
                    ui.navigate.to("/news")

                section_label = "Press Releases Tab" if is_primary else "News Tab"
                with ui.button(icon="newspaper", on_click=_open_in_news_tab).props(
                    "flat dense round color=primary"
                ):
                    ui.tooltip(f"Open in {section_label}")

            if show_open_in_tab:
                def _open_in_new_app_tab() -> None:
                    ret = reader_state.current_route if reader_state.current_route != "/reader" else None
                    reader_state.open_tab(art["id"], return_route=ret)
                    if on_close:
                        on_close()
                    ui.navigate.to("/reader")

                with ui.button(icon="tab", on_click=_open_in_new_app_tab).props(
                    "flat dense round color=sky"
                ):
                    ui.tooltip("Open in New App Tab")

            md_ref: dict[str, Any] = {"el": None}

            if not is_x_post and art.get("url"):
                async def _fetch_full_now() -> None:
                    fetch_btn.props("loading")
                    try:
                        new_md = await fetch_and_save_full_article(art["id"], art["url"])
                        if new_md:
                            art["full_text"] = new_md
                            if md_ref["el"] is not None:
                                md_ref["el"].set_content(_prepare_reader_markdown(new_md))
                            ui.notify("Full article downloaded and saved offline.", type="positive")
                        else:
                            ui.notify("Could not extract more text from this page.", type="warning")
                    finally:
                        fetch_btn.props(remove="loading")

                with ui.button(icon="cloud_download", on_click=_fetch_full_now).props(
                    "flat dense round color=sky"
                ) as fetch_btn:
                    ui.tooltip("Fetch Full Article Text (offline cache)")

            if art.get("url"):
                def _copy_link(url_to_copy: str = art["url"]) -> None:
                    js_url = json.dumps(url_to_copy)
                    ui.run_javascript(
                        f"(() => {{"
                        f" const u = {js_url};"
                        f" if (navigator.clipboard && navigator.clipboard.writeText) {{"
                        f"   navigator.clipboard.writeText(u).catch(() => {{"
                        f"     const t = document.createElement('textarea');"
                        f"     t.value = u; document.body.appendChild(t); t.select();"
                        f"     document.execCommand('copy'); document.body.removeChild(t);"
                        f"   }});"
                        f" }} else {{"
                        f"   const t = document.createElement('textarea');"
                        f"   t.value = u; document.body.appendChild(t); t.select();"
                        f"   document.execCommand('copy'); document.body.removeChild(t);"
                        f" }}"
                        f"}})()"
                    )
                    ui.notify("Link copied to clipboard.", type="positive")

                with ui.button(icon="link", on_click=_copy_link).props("flat dense round"):
                    ui.tooltip("Copy Link")

            with ui.button(
                icon="open_in_new",
                on_click=lambda u=art["url"]: ui.navigate.to(u, new_tab=True),
            ).props("flat dense round"):
                ui.tooltip("Open Original in Browser")

            if on_close:
                with ui.button(icon="close", on_click=on_close).props("flat dense round"):
                    ui.tooltip("Close")

    # Headline
    headline_cls = "text-2xl font-bold leading-snug mt-2 mb-1" if full_bleed else "text-xl font-bold leading-snug"
    ui.label(art["title"]).classes(headline_cls)

    # Main Reading Area
    raw_body = (
        art.get("full_text")
        or art.get("summary")
        or "*No cached preview text available. Click the browser icon above to view the original article.*"
    )
    body_text = _prepare_reader_markdown(raw_body)

    if full_bleed:
        ui.separator().classes("my-2 opacity-30")
        md_ref["el"] = ui.markdown(body_text).classes("article-reader-md text-base w-full pb-12")
    else:
        with ui.scroll_area().classes(
            f"w-full {scroll_height_cls} border border-gray-700/30 rounded-lg p-5 bg-black/10"
        ):
            md_ref["el"] = ui.markdown(body_text).classes("article-reader-md text-base w-full")

    # Auto-fetch full text on open for archived Ars Technica articles that only have a summary
    art_url_low = (art.get("url") or "").lower()
    if (
        not is_x_post
        and "arstechnica.com" in art_url_low
        and len((art.get("full_text") or "").strip()) < 900
    ):
        async def _auto_fetch_ars() -> None:
            try:
                new_md = await fetch_and_save_full_article(art["id"], art["url"])
                if new_md and md_ref["el"] is not None:
                    art["full_text"] = new_md
                    md_ref["el"].set_content(_prepare_reader_markdown(new_md))
            except Exception:
                pass

        ui.timer(0.05, _auto_fetch_ars, once=True)


class ReusableArticleReaderPane:
    """Mounted-once article reader pane whose widgets update in-place for instant arrow-key stepping."""

    def __init__(
        self,
        quick_capture: Optional[Any] = None,
        scroll_height_cls: str = "h-[58vh]",
    ) -> None:
        self._quick_capture = quick_capture
        self._art: dict[str, Any] = {}
        self._on_triage_changed: Optional[Callable[[], None]] = None
        self._on_close: Optional[Callable[[], None]] = None
        self._on_marked_read: Optional[Callable[[], None]] = None
        self._on_moved_to_read: Optional[Callable[[], None]] = None
        self._on_prev: Optional[Callable[[], None]] = None
        self._on_next: Optional[Callable[[], None]] = None
        self._show_dashboard_shortcuts: bool = False
        self._last_source_key: tuple[Any, ...] = ()

        with ui.row().classes("w-full items-center justify-between gap-2 flex-wrap"):
            with ui.row().classes("items-center gap-2 flex-wrap"):
                self._source_box = ui.row().classes("items-center gap-2 flex-nowrap")
                self._pr_badge = ui.badge("PRESS RELEASE", color="amber").classes(
                    "text-xs font-semibold"
                )
                self._pr_badge.set_visibility(False)
                self._date_lbl = ui.label("").classes("text-sm font-mono opacity-75")
                self._author_lbl = ui.label("").classes("text-sm opacity-70")
                self._author_lbl.set_visibility(False)

            with ui.row().classes("items-center gap-1"):
                with ui.row().classes(
                    "items-center gap-0.5 mr-2 px-1.5 py-0.5 rounded-lg bg-white/5 border border-white/10"
                ) as self._nav_row:
                    self._prev_btn = ui.button(
                        icon="chevron_left",
                        on_click=lambda: self._on_prev() if self._on_prev else None,
                    ).props('flat dense round size=sm color=sky title="Previous"')
                    self._nav_pos_lbl = ui.label("").classes("text-xs font-mono opacity-75 px-1")
                    self._next_btn = ui.button(
                        icon="chevron_right",
                        on_click=lambda: self._on_next() if self._on_next else None,
                    ).props('flat dense round size=sm color=sky title="Next"')
                self._nav_row.set_visibility(False)

                self._star_btn = ui.button(
                    icon="star_border",
                    on_click=self._handle_toggle_star,
                ).props('flat dense round size=md color=grey-5 title="Star / Highlight Article"')

                self._unread_btn = ui.button(
                    icon="mark_email_unread",
                    on_click=self._handle_move_unread,
                ).props('flat dense round color=sky title="Move to Unread"')

                self._mark_read_btn = ui.button(
                    icon="check_circle",
                    on_click=self._handle_mark_read,
                ).props('flat dense round color=positive title="Mark Read (Ctrl+D)"')

                self._to_read_btn = ui.button(
                    icon="bookmark_add",
                    on_click=self._handle_move_to_read,
                ).props('flat dense round color=amber title="Move to To Read (Ctrl+A)"')

                self._archive_btn = ui.button(
                    icon="archive",
                    on_click=self._handle_archive,
                ).props('flat dense round color=grey title="Archive"')

                self._note_btn = ui.button(
                    icon="note_add",
                    on_click=self._handle_open_note,
                ).props('flat dense round color=secondary title="Add Note to Intel Log"')
                self._note_btn.set_visibility(quick_capture is not None)

                ui.separator().props("vertical").classes("h-5 mx-0.5")

                self._expand_btn = ui.button(
                    "Expand Fullscreen",
                    icon="open_in_full",
                    on_click=self._handle_expand,
                ).props("color=primary unelevated dense no-caps").classes("px-3 mr-1")

                self._news_tab_btn = ui.button(
                    icon="newspaper",
                    on_click=self._handle_open_in_news,
                ).props('flat dense round color=primary title="Open in News Tab"')

                self._fetch_btn = ui.button(
                    icon="cloud_download",
                    on_click=self._handle_fetch_full,
                ).props('flat dense round color=sky title="Fetch Full Article Text (offline cache)"')

                self._copy_btn = ui.button(
                    icon="link",
                    on_click=self._handle_copy_link,
                ).props('flat dense round title="Copy Link"')

                self._ext_btn = ui.button(
                    icon="open_in_new",
                    on_click=self._handle_open_ext,
                ).props('flat dense round title="Open Original in Browser"')

                self._close_btn = ui.button(
                    icon="close",
                    on_click=lambda: self._on_close() if self._on_close else None,
                ).props('flat dense round title="Close (Esc / Ctrl+W)"')

        self._headline_lbl = ui.label("").classes("text-xl font-bold leading-snug")

        with ui.scroll_area().classes(
            f"w-full {scroll_height_cls} border border-gray-700/30 rounded-lg p-5 bg-black/10"
        ) as self._scroll_area:
            self._md_el = ui.markdown("").classes("article-reader-md text-base w-full")

    def _handle_toggle_star(self) -> None:
        if not self._art.get("id"):
            return
        new_val = toggle_article_star(self._art["id"])
        self._art["is_starred"] = 1 if new_val else 0
        self._star_btn.props(
            f"icon={'star' if new_val else 'star_border'} color={'amber' if new_val else 'grey-5'}"
        )
        if self._on_triage_changed:
            self._on_triage_changed()

    def _handle_move_unread(self) -> None:
        if not self._art.get("id"):
            return
        update_article_triage(self._art["id"], "inbox")
        self._art["triage_status"] = "inbox"
        reader_state.notify_badges_changed()
        ui.notify("Moved to Unread.", type="info")
        if self._on_triage_changed:
            self._on_triage_changed()

    def _handle_mark_read(self) -> None:
        if not self._art.get("id"):
            return
        update_article_triage(self._art["id"], "done")
        self._art["triage_status"] = "done"
        reader_state.notify_badges_changed()
        ui.notify("Marked as Read.", type="positive")
        if self._on_marked_read:
            self._on_marked_read()
        else:
            if self._on_triage_changed:
                self._on_triage_changed()
            if self._on_close and self._show_dashboard_shortcuts:
                self._on_close()

    def _handle_move_to_read(self) -> None:
        if not self._art.get("id"):
            return
        update_article_triage(self._art["id"], "to_read")
        self._art["triage_status"] = "to_read"
        reader_state.notify_badges_changed()
        ui.notify("Moved to To Read.", type="info")
        if self._on_moved_to_read:
            self._on_moved_to_read()
        elif self._on_triage_changed:
            self._on_triage_changed()

    def _handle_archive(self) -> None:
        if not self._art.get("id"):
            return
        update_article_triage(self._art["id"], "archived")
        self._art["triage_status"] = "archived"
        reader_state.notify_badges_changed()
        ui.notify("Archived.", type="info")
        if self._on_triage_changed:
            self._on_triage_changed()

    def _handle_open_note(self) -> None:
        if self._quick_capture is None or not self._art:
            return
        is_x = (self._art.get("source_kind") or "") == "x_post"
        pub_d = (
            format_exact_local_datetime(self._art.get("published_at") or "")
            if is_x
            else format_iso_date(self._art.get("published_at") or "")
        )
        self._quick_capture.open(
            prefill={
                "title": self._art.get("title") or "",
                "source_url": self._art.get("url") or "",
                "linked_article_id": self._art.get("id"),
                "event_date": pub_d,
                "feed_name": self._art.get("feed_name") or "",
                "summary": self._art.get("summary") or "",
            }
        )

    def _handle_expand(self) -> None:
        if not self._art.get("id"):
            return
        ret = reader_state.current_route if reader_state.current_route != "/reader" else None
        reader_state.open_tab(self._art["id"], return_route=ret)
        if self._on_close:
            self._on_close()
        ui.navigate.to("/reader")

    def _handle_open_in_news(self) -> None:
        if not self._art.get("id"):
            return
        reader_state.set_news_focus(
            article_id=self._art["id"],
            is_primary=1 if self._art.get("is_primary_source") else 0,
            triage_status=self._art.get("triage_status") or "inbox",
        )
        if self._on_close:
            self._on_close()
        ui.navigate.to("/news")

    async def _handle_fetch_full(self) -> None:
        art = self._art
        if not art.get("id") or not art.get("url"):
            return
        aid = art["id"]
        self._fetch_btn.props("loading")
        try:
            new_md = await fetch_and_save_full_article(aid, art["url"])
            if new_md:
                art["full_text"] = new_md
                if self._art.get("id") == aid:
                    self._md_el.set_content(_prepare_reader_markdown(new_md))
                ui.notify("Full article downloaded and saved offline.", type="positive")
            else:
                ui.notify("Could not extract more text from this page.", type="warning")
        finally:
            self._fetch_btn.props(remove="loading")

    def _handle_copy_link(self) -> None:
        u = self._art.get("url") or ""
        if not u:
            return
        js_url = json.dumps(u)
        ui.run_javascript(
            f"(() => {{"
            f" const u = {js_url};"
            f" if (navigator.clipboard && navigator.clipboard.writeText) {{"
            f"   navigator.clipboard.writeText(u).catch(() => {{"
            f"     const t = document.createElement('textarea');"
            f"     t.value = u; document.body.appendChild(t); t.select();"
            f"     document.execCommand('copy'); document.body.removeChild(t);"
            f"   }});"
            f" }} else {{"
            f"   const t = document.createElement('textarea');"
            f"   t.value = u; document.body.appendChild(t); t.select();"
            f"   document.execCommand('copy'); document.body.removeChild(t);"
            f" }}"
            f"}})()"
        )
        ui.notify("Link copied to clipboard.", type="positive")

    def _handle_open_ext(self) -> None:
        u = self._art.get("url") or ""
        if u:
            ui.navigate.to(u, new_tab=True)

    def update(
        self,
        art: dict[str, Any],
        on_triage_changed: Optional[Callable[[], None]] = None,
        show_dashboard_shortcuts: bool = False,
        show_expand_to_reader: bool = False,
        on_close: Optional[Callable[[], None]] = None,
        on_marked_read: Optional[Callable[[], None]] = None,
        on_moved_to_read: Optional[Callable[[], None]] = None,
        on_prev: Optional[Callable[[], None]] = None,
        on_next: Optional[Callable[[], None]] = None,
        nav_position: Optional[str] = None,
    ) -> None:
        if art.get("full_text") is None and art.get("id"):
            full_row = get_article(int(art["id"]))
            if full_row and full_row.get("full_text"):
                art["full_text"] = full_row["full_text"]

        self._art = art
        self._on_triage_changed = on_triage_changed
        self._on_close = on_close
        self._on_marked_read = on_marked_read
        self._on_moved_to_read = on_moved_to_read
        self._on_prev = on_prev
        self._on_next = on_next
        self._show_dashboard_shortcuts = show_dashboard_shortcuts

        is_x_post = (art.get("source_kind") or "") == "x_post"
        is_primary = bool(art.get("is_primary_source"))
        triage_status = art.get("triage_status") or "inbox"
        pub_date = (
            format_exact_local_datetime(art.get("published_at") or "")
            if is_x_post
            else format_iso_date(art.get("published_at") or "")
        )

        # Only rebuild the tiny source chip when switching to a different outlet/author
        src_key = (is_x_post, art.get("author") if is_x_post else art.get("feed_name"), is_primary)
        if src_key != self._last_source_key:
            self._last_source_key = src_key
            self._source_box.clear()
            with self._source_box:
                if is_x_post:
                    ui.badge(art.get("author") or "@x", color="sky").classes(
                        "text-xs font-semibold px-2 py-0.5"
                    )
                else:
                    render_source_chip(
                        art.get("feed_name") or "Unknown",
                        url=art.get("url"),
                        is_primary=is_primary,
                        logo_size=20,
                        compact=is_primary,
                    )

        self._pr_badge.set_visibility(is_primary)
        self._date_lbl.set_text(pub_date)
        has_author = bool(art.get("author")) and not is_x_post
        self._author_lbl.set_visibility(has_author)
        if has_author:
            self._author_lbl.set_text(f"· {art['author']}")

        show_nav = on_prev is not None or on_next is not None
        self._nav_row.set_visibility(show_nav)
        if show_nav:
            self._prev_btn.set_enabled(on_prev is not None)
            self._next_btn.set_enabled(on_next is not None)
            self._nav_pos_lbl.set_text(nav_position or "")
            self._nav_pos_lbl.set_visibility(bool(nav_position))

        is_starred = bool(art.get("is_starred"))
        self._star_btn.props(
            f"icon={'star' if is_starred else 'star_border'} color={'amber' if is_starred else 'grey-5'}"
        )
        self._unread_btn.set_visibility(triage_status != "inbox")
        self._mark_read_btn.set_visibility(triage_status != "done")
        self._to_read_btn.set_visibility(triage_status != "to_read")
        self._archive_btn.set_visibility(triage_status != "archived")
        self._expand_btn.set_visibility(show_expand_to_reader)
        self._news_tab_btn.set_visibility(show_dashboard_shortcuts)
        if show_dashboard_shortcuts:
            sec_lbl = "Press Releases Tab" if is_primary else "News Tab"
            self._news_tab_btn.props(f'title="Open in {sec_lbl}"')
        self._fetch_btn.set_visibility(not is_x_post and bool(art.get("url")))
        self._copy_btn.set_visibility(bool(art.get("url")))
        self._ext_btn.set_visibility(bool(art.get("url")))
        self._close_btn.set_visibility(on_close is not None)

        self._headline_lbl.set_text(art.get("title") or "")
        raw_body = (
            art.get("full_text")
            or art.get("summary")
            or "*No cached preview text available. Click the browser icon above to view the original article.*"
        )
        self._md_el.set_content(_prepare_reader_markdown(raw_body))
        try:
            self._scroll_area.scroll_to(pixels=0)
        except Exception:
            pass

        art_url_low = (art.get("url") or "").lower()
        if (
            not is_x_post
            and "arstechnica.com" in art_url_low
            and len((art.get("full_text") or "").strip()) < 900
        ):
            target_id = art.get("id")
            target_url = art.get("url")

            async def _auto_fetch_ars() -> None:
                try:
                    new_md = await fetch_and_save_full_article(target_id, target_url)
                    if new_md:
                        art["full_text"] = new_md
                        if self._art.get("id") == target_id:
                            self._md_el.set_content(_prepare_reader_markdown(new_md))
                except Exception:
                    pass

            ui.timer(0.05, _auto_fetch_ars, once=True)


class ArticleReaderModal:
    """Large reader-focused popup modal for Dashboard articles, press releases, and X posts (with Prev/Next skim)."""

    def __init__(self, quick_capture: Optional[Any] = None) -> None:
        self._quick_capture = quick_capture
        self._items: list[dict[str, Any]] = []
        self._index: int = 0
        self._on_triage_changed: Optional[Callable[[], None]] = None
        with (
            ui.dialog().props("transition-show=none transition-hide=none") as self.dialog,
            ui.card().classes("article-popup-card w-[90vw] max-w-4xl p-5 gap-3"),
        ):
            self._pane = ReusableArticleReaderPane(
                quick_capture=quick_capture,
                scroll_height_cls="h-[58vh]",
            )
        ui.keyboard(on_key=self._on_key)
        ui.on("reader_triage_shortcut", self._on_triage_shortcut)
        ui.on("popup_ctrl_w_close", lambda _: self.dialog.close() if self.dialog.value else None)

    def _advance_after_remove(self) -> None:
        """Advance to the next item after marking current item Read / To Read; close only if none left."""
        if self._on_triage_changed:
            self._on_triage_changed()
        if not self._items:
            self.dialog.close()
            return
        if 0 <= self._index < len(self._items):
            self._items.pop(self._index)
        if not self._items:
            self.dialog.close()
            return
        if self._index >= len(self._items):
            self._index = len(self._items) - 1
        self._render_current()

    def _on_triage_shortcut(self, e: Any) -> None:
        if not self.dialog.value or not self._items:
            return
        args = e.args if isinstance(e.args, dict) else {}
        action = args.get("action")
        art = self._items[self._index]
        if action == "mark_read":
            if (art.get("triage_status") or "inbox") != "done":
                update_article_triage(art["id"], "done")
                art["triage_status"] = "done"
                reader_state.notify_badges_changed()
                ui.notify("Marked as Read.", type="positive")
            self._advance_after_remove()
        elif action == "to_read":
            if (art.get("triage_status") or "inbox") != "to_read":
                update_article_triage(art["id"], "to_read")
                art["triage_status"] = "to_read"
                reader_state.notify_badges_changed()
                ui.notify("Moved to To Read.", type="info")
            self._advance_after_remove()

    def _on_key(self, e: Any) -> None:
        if not e.action.keydown or not self.dialog.value or len(self._items) <= 1:
            return
        if e.key in ("ArrowLeft", "ArrowUp") and self._index > 0:
            self._index -= 1
            self._render_current()
        elif e.key in ("ArrowRight", "ArrowDown") and self._index < len(self._items) - 1:
            self._index += 1
            self._render_current()

    def _render_current(self) -> None:
        if not self._items:
            return
        art = self._items[self._index]
        total = len(self._items)
        has_prev = self._index > 0
        has_next = self._index < total - 1

        def _go_prev() -> None:
            if self._index > 0:
                self._index -= 1
                self._render_current()

        def _go_next() -> None:
            if self._index < len(self._items) - 1:
                self._index += 1
                self._render_current()

        self._pane.update(
            art=art,
            on_triage_changed=self._on_triage_changed,
            show_dashboard_shortcuts=((art.get("source_kind") or "") != "x_post"),
            show_expand_to_reader=((art.get("source_kind") or "") != "x_post"),
            on_close=self.dialog.close,
            on_marked_read=self._advance_after_remove,
            on_moved_to_read=self._advance_after_remove,
            on_prev=_go_prev if has_prev else None,
            on_next=_go_next if has_next else None,
            nav_position=f"{self._index + 1} / {total}" if total > 1 else None,
        )

        # Pre-warm the next item's full_text from SQLite so stepping Next / ArrowRight is instant
        if has_next:
            nxt = self._items[self._index + 1]
            if nxt.get("full_text") is None and nxt.get("id"):
                full_nxt = get_article(int(nxt["id"]))
                if full_nxt and full_nxt.get("full_text"):
                    nxt["full_text"] = full_nxt["full_text"]

    def open(
        self,
        art: dict[str, Any],
        on_triage_changed: Optional[Callable[[], None]] = None,
        items: Optional[list[dict[str, Any]]] = None,
        index: int = 0,
    ) -> None:
        self._on_triage_changed = on_triage_changed
        if items and len(items) > 0:
            self._items = list(items)
            self._index = max(0, min(int(index), len(self._items) - 1))
        else:
            self._items = [art]
            self._index = 0
        self._render_current()
        self.dialog.open()
