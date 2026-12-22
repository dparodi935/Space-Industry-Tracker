"""Dashboard page: Compact overview with 24h/7d launch split, 24h recent news, and short source chips."""

from datetime import datetime, timedelta, timezone
import re
from typing import Any

from nicegui import ui

from db.repository import (
    get_article_counts_by_triage,
    get_articles_triage_snapshot,
    list_articles,
    list_upcoming_launches,
    mark_all_articles_triage_with_snapshot,
    restore_articles_triage,
    toggle_article_star,
    toggle_launch_star,
    update_article_triage,
)
from services.scheduler import run_ll2_sync_now, run_rss_sync_now, run_x_sync_now
from services.x_client import load_x_accounts
from ui.components.article_reader import (
    ArticleReaderModal,
    format_iso_date,
)
from ui.components.launch_modal import (
    LaunchDetailsModal,
    format_launch_timing,
    get_local_timezone_display,
    status_badge_color,
)
from ui.components.reader_state import reader_state
from ui.components.source_badge import render_source_chip, render_source_logo
from ui.layout import build_layout


def _format_relative_date(iso_str: str) -> str:
    """Return 'Today', 'Yesterday', or 'Dec 15'."""
    try:
        dt_local = datetime.fromisoformat(iso_str.replace("Z", "+00:00")).astimezone()
        today = datetime.now().astimezone().date()
        if dt_local.date() == today:
            return "Today"
        if dt_local.date() == today - timedelta(days=1):
            return "Yesterday"
        return dt_local.strftime("%b %d")
    except Exception:
        return (iso_str or "")[:10]


def _is_within_last_24h(iso_str: str) -> bool:
    try:
        dt_utc = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return (datetime.now(timezone.utc) - dt_utc) <= timedelta(hours=24)
    except Exception:
        return False


_LINKED_ARTICLE_RE = re.compile(r"🔗\s*\*\*Linked Article:\*\*\s*\[([^\]]+)\]\((https?://[^)\s]+)\)")
_REPLY_LINK_RE = re.compile(r"↩\s*\*Replying to \[([^\]]+)\]\((https?://[^)\s]+)\)\*")
_QUOTE_LINK_RE = re.compile(r">\s*\*\*Quoted \[([^\]]+)\]\((https?://[^)\s]+)\):\*\*")


def _format_exact_tweet_time(iso_str: str) -> tuple[str, str]:
    """Return (compact_exact_time, full_local_timestamp) for X posts."""
    try:
        dt_local = datetime.fromisoformat(iso_str.replace("Z", "+00:00")).astimezone()
        today = datetime.now().astimezone().date()
        full = dt_local.strftime("%Y-%m-%d %H:%M:%S %Z")
        if dt_local.date() == today:
            return dt_local.strftime("%H:%M"), full
        if dt_local.date() == today - timedelta(days=1):
            return dt_local.strftime("Yest %H:%M"), full
        return dt_local.strftime("%b %d %H:%M"), full
    except Exception:
        s = (iso_str or "")[:16]
        return s, s


def _extract_tweet_badges(full_text: str) -> dict[str, tuple[str, str]]:
    """Extract first linked article, reply link, and quote link from stored tweet Markdown."""
    out: dict[str, tuple[str, str]] = {}
    if not full_text:
        return out
    m_art = _LINKED_ARTICLE_RE.search(full_text)
    if m_art:
        out["article"] = (m_art.group(1), m_art.group(2))
    m_rep = _REPLY_LINK_RE.search(full_text)
    if m_rep:
        out["reply"] = (m_rep.group(1), m_rep.group(2))
    m_qt = _QUOTE_LINK_RE.search(full_text)
    if m_qt:
        out["quote"] = (m_qt.group(1), m_qt.group(2))
    return out


def register_dashboard_page(register_route: bool = True) -> Any:
    def dashboard_page(quick_capture: Optional[Any] = None) -> None:
        if quick_capture is None:
            quick_capture = build_layout(page_title="Dashboard", active_route="/")
        launch_modal = LaunchDetailsModal()
        reader_modal = ArticleReaderModal(quick_capture=quick_capture)

        with ui.column().classes(
            "dashboard-viewport-lock w-full max-w-[1600px] mx-auto h-screen max-h-screen "
            "overflow-hidden flex-nowrap p-3.5 gap-3"
        ):
            # ---------------------------------------------------------------
            # 1. Nearest Launches — Physically Split: Next 24 Hours | Next 7 Days
            # ---------------------------------------------------------------
            with ui.card().classes("w-full shrink-0 p-3.5 gap-2"):
                with ui.row().classes("w-full items-center justify-between gap-2"):
                    with ui.row().classes("items-center gap-2"):
                        ui.icon("rocket_launch", size="24px").classes("text-sky-400")
                        ui.label("Upcoming Launches").classes("text-lg font-bold")
                        tz_badge_txt, tz_tip = get_local_timezone_display()
                        with ui.row().classes(
                            "items-center gap-1 px-2 py-0.5 rounded-full border border-white/10 "
                            "bg-white/5 text-xs font-mono opacity-75 cursor-default"
                        ):
                            ui.icon("public", size="13px").classes("text-sky-400")
                            ui.label(tz_badge_txt)
                            ui.tooltip(tz_tip)

                    with ui.row().classes("items-center gap-1.5"):
                        sync_launches_btn = ui.button(icon="refresh").props(
                            "flat round dense color=primary"
                        ).tooltip("Sync Launches")
                        ui.button(
                            "All Launches",
                            icon="arrow_forward",
                            on_click=lambda: ui.navigate.to("/launches"),
                        ).props("flat dense no-caps color=primary")

                with ui.element("div").classes(
                    "w-full grid grid-cols-1 lg:grid-cols-12 gap-4 items-stretch"
                ):
                    with ui.column().classes("lg:col-span-5 w-full gap-2 min-w-0"):
                        with ui.row().classes("items-center gap-2"):
                            ui.label("NEXT 24 HOURS").classes(
                                "text-xs font-bold uppercase tracking-wider text-sky-400"
                            )
                            count_24h_lbl = ui.label("0").classes("text-xs font-mono opacity-55")
                        launches_24h_box = ui.row().classes(
                            "wheel-scroll-x w-full flex-nowrap overflow-x-auto gap-2.5 pb-1.5"
                        )

                    with ui.column().classes(
                        "lg:col-span-7 w-full gap-2 min-w-0 lg:border-l lg:border-white/10 lg:pl-4 "
                        "border-t border-white/10 pt-3 lg:border-t-0 lg:pt-0"
                    ):
                        with ui.row().classes("items-center gap-2"):
                            ui.label("NEXT 7 DAYS").classes(
                                "text-xs font-bold uppercase tracking-wider text-teal-400"
                            )
                            count_7d_lbl = ui.label("0").classes("text-xs font-mono opacity-55")
                        launches_7d_box = ui.row().classes(
                            "wheel-scroll-x w-full flex-nowrap overflow-x-auto gap-2.5 pb-1.5"
                        )

            launch_cd_refs: list[tuple[Any, str, Optional[str], str]] = []

            def _render_launch_card(
                launch: dict[str, Any], local_str: str, countdown: str, bucket: str
            ) -> None:
                is_ongoing = bucket == "ongoing"
                is_starred = bool(launch.get("is_starred"))
                status_raw = (launch.get("status_name") or "").strip()
                show_status = status_raw and status_raw.lower() != "go"

                accent_border = (
                    "border-l-2 border-l-amber-400 border-amber-400/60 bg-amber-500/10"
                    if is_starred
                    else "border-l-2 border-l-amber-400 border-slate-700/70"
                    if is_ongoing
                    else "border-l-2 border-l-sky-400/80 border-slate-700/70"
                    if bucket == "24h"
                    else "border-slate-700/65"
                )
                with (
                    ui.card()
                    .props('flat tabindex="0" role="button"')
                    .classes(
                        f"kb-focusable launch-inner-card min-w-[265px] max-w-[285px] shrink-0 p-3.5 border {accent_border} "
                        "cursor-pointer hover:border-sky-400/65 transition-colors gap-1.5"
                    )
                    .on("click", lambda _, l=launch: launch_modal.open(l, render_nearest_launches))
                ):
                    with ui.row().classes("w-full items-center justify-between gap-1.5"):
                        with ui.row().classes("items-center gap-1.5"):
                            render_source_logo(launch.get("provider_name"), size_px=20)
                            if is_ongoing:
                                ui.badge("Launched", color="amber").classes("text-xs font-semibold")
                            elif show_status:
                                ui.badge(
                                    status_raw,
                                    color=status_badge_color(status_raw),
                                ).classes("text-xs")
                        with ui.row().classes("items-center gap-1"):
                            cd_cls = "text-amber-400" if is_ongoing else "text-sky-400"
                            cd_lbl = ui.label(countdown).classes(f"text-xs font-mono font-bold {cd_cls}")
                            launch_cd_refs.append((cd_lbl, launch["net"], launch.get("status_name"), bucket))
                            star_b = ui.button(
                                icon="star" if is_starred else "star_border",
                            ).props(
                                f'flat round dense size=sm color={"amber" if is_starred else "grey-5"} '
                                f'title="{"Unstar" if is_starred else "Star Launch"}"'
                            )
                            star_b.on(
                                "click.stop",
                                lambda _, lid=launch["ll2_id"]: (
                                    toggle_launch_star(lid),
                                    render_nearest_launches(),
                                ),
                            )

                    ui.label(launch["name"]).classes(
                        "text-sm font-semibold leading-snug line-clamp-2"
                    )
                    sub_time = f"Launched · {local_str}" if is_ongoing else local_str
                    ui.label(sub_time).classes("text-xs opacity-70")

            def render_nearest_launches() -> None:
                launch_cd_refs.clear()
                launches_24h_box.clear()
                launches_7d_box.clear()
                all_launches = list_upcoming_launches(limit=40)

                next_24h: list[tuple[dict[str, Any], str, str, str]] = []
                next_7d: list[tuple[dict[str, Any], str, str, str]] = []

                for launch in all_launches:
                    local_str, countdown, bucket = format_launch_timing(
                        launch["net"], launch.get("status_name")
                    )
                    if bucket in ("ongoing", "24h"):
                        next_24h.append((launch, local_str, countdown, bucket))
                    elif bucket == "week":
                        next_7d.append((launch, local_str, countdown, bucket))

                count_24h_lbl.set_text(f"({len(next_24h)})")
                count_7d_lbl.set_text(f"({len(next_7d)})")

                with launches_24h_box:
                    if not next_24h:
                        with ui.row().classes(
                            "w-full items-center gap-2 py-4 px-3 rounded-lg border border-dashed border-gray-600/40 opacity-65"
                        ):
                            ui.icon("schedule", size="20px")
                            ui.label("No launches in the next 24 hours").classes("text-sm")
                    else:
                        for launch, local_str, countdown, bucket in next_24h:
                            _render_launch_card(launch, local_str, countdown, bucket)

                with launches_7d_box:
                    if not next_7d:
                        with ui.row().classes(
                            "w-full items-center gap-2 py-4 px-3 rounded-lg border border-dashed border-gray-600/40 opacity-65"
                        ):
                            ui.icon("event_busy", size="20px")
                            ui.label("No launches in the next 7 days").classes("text-sm")
                    else:
                        for launch, local_str, countdown, bucket in next_7d:
                            _render_launch_card(launch, local_str, countdown, bucket)

            async def _sync_launches() -> None:
                sync_launches_btn.disable()
                try:
                    res = await run_ll2_sync_now()
                    if res["ok"]:
                        ui.notify(
                            f"Synced {res['count']} launches ({res['mode']}).", type="positive"
                        )
                    else:
                        ui.notify(f"Launch sync offline/failed: {res['error']}", type="warning")
                    render_nearest_launches()
                finally:
                    sync_launches_btn.enable()

            sync_launches_btn.on_click(_sync_launches)

            # ---------------------------------------------------------------
            # 2. Side-by-Side Recent News (7/12) & Press Releases (5/12), each scrolling internally
            # ---------------------------------------------------------------
            with ui.element("div").classes(
                "w-full flex-[1.15] min-h-0 overflow-hidden grid grid-cols-1 lg:grid-cols-12 gap-3"
            ):
                # --- Recent News Card (7/12) ---
                with ui.card().classes(
                    "lg:col-span-7 w-full h-full min-h-0 flex flex-col flex-nowrap overflow-hidden p-3.5 gap-2"
                ):
                    with ui.row().classes("w-full shrink-0 items-center justify-between gap-2"):
                        with ui.row().classes("items-center gap-2"):
                            ui.icon("newspaper", size="24px").classes("text-sky-400")
                            ui.label("Recent News").classes("text-lg font-bold")
                            news_unread_badge = ui.badge("0", color="primary").classes(
                                "text-xs font-bold px-2"
                            )
                            with news_unread_badge:
                                ui.tooltip("Unread news articles")
                            news_toread_btn = ui.button(
                                "0",
                                icon="bookmark",
                                on_click=lambda: (
                                    reader_state.set_news_focus(
                                        None, is_primary=0, triage_status="to_read"
                                    ),
                                    ui.navigate.to("/news"),
                                ),
                            ).props("unelevated dense no-caps size=xs color=amber-8").classes(
                                "px-1.5 text-xs font-bold rounded"
                            )
                            with news_toread_btn:
                                ui.tooltip("News in To Read")
                            news_toread_btn.set_visibility(False)

                        with ui.row().classes("items-center gap-1.5"):
                            news_undo_btn = ui.button(
                                "Undo",
                                icon="undo",
                                on_click=lambda: _undo_last_action(),
                            ).props("outline dense no-caps size=sm color=amber")
                            news_undo_btn.set_visibility(False)
                            news_mark_all_btn = ui.button(
                                icon="done_all",
                                on_click=lambda: _mark_all_past(0),
                            ).props("flat round dense color=positive")
                            with news_mark_all_btn:
                                ui.tooltip("Mark All Read")
                            sync_rss_btn = ui.button(icon="rss_feed").props(
                                "flat round dense color=primary"
                            ).tooltip("Sync Feeds")
                            with ui.button(
                                icon="arrow_forward",
                                on_click=lambda: (
                                    reader_state.set_news_focus(
                                        None, is_primary=0, triage_status="inbox"
                                    ),
                                    ui.navigate.to("/news"),
                                ),
                            ).props("flat round dense color=primary"):
                                ui.tooltip("All News")

                    news_list = ui.column().classes("w-full flex-1 min-h-0 overflow-y-auto flex-nowrap gap-1 pr-1")

                # --- Press Releases Card (5/12) ---
                with ui.card().classes(
                    "lg:col-span-5 w-full h-full min-h-0 flex flex-col flex-nowrap overflow-hidden p-3.5 gap-2"
                ):
                    with ui.row().classes("w-full shrink-0 items-center justify-between gap-2 flex-nowrap"):
                        with ui.row().classes("items-center gap-2 min-w-0 flex-nowrap"):
                            ui.icon("campaign", size="24px").classes("text-sky-400 shrink-0")
                            ui.label("Press Releases").classes("text-lg font-bold truncate")
                            pr_unread_badge = ui.badge("0", color="primary").classes(
                                "text-xs font-bold px-2 shrink-0"
                            )
                            with pr_unread_badge:
                                ui.tooltip("Unread press releases")
                            pr_toread_btn = ui.button(
                                "0",
                                icon="bookmark",
                                on_click=lambda: (
                                    reader_state.set_news_focus(
                                        None, is_primary=1, triage_status="to_read"
                                    ),
                                    ui.navigate.to("/news"),
                                ),
                            ).props("unelevated dense no-caps size=xs color=amber-8").classes(
                                "px-1.5 text-xs font-bold rounded shrink-0"
                            )
                            with pr_toread_btn:
                                ui.tooltip("Press Releases in To Read")
                            pr_toread_btn.set_visibility(False)

                        with ui.row().classes("items-center gap-1 shrink-0 flex-nowrap"):
                            pr_undo_btn = ui.button(
                                "Undo",
                                icon="undo",
                                on_click=lambda: _undo_last_action(),
                            ).props("outline dense no-caps size=sm color=amber")
                            pr_undo_btn.set_visibility(False)
                            pr_mark_all_btn = ui.button(
                                icon="done_all",
                                on_click=lambda: _mark_all_past(1),
                            ).props("flat round dense color=positive")
                            with pr_mark_all_btn:
                                ui.tooltip("Mark All Read")
                            with ui.button(
                                icon="arrow_forward",
                                on_click=lambda: (
                                    reader_state.set_news_focus(
                                        None, is_primary=1, triage_status="inbox"
                                    ),
                                    ui.navigate.to("/news"),
                                ),
                            ).props("flat round dense color=primary"):
                                ui.tooltip("All Press Releases")

                    pr_list = ui.column().classes("w-full flex-1 min-h-0 overflow-y-auto flex-nowrap gap-1 pr-1")

            # ---------------------------------------------------------------
            # 3. X Feed Section (Always fully visible in viewport; scrolls internally)
            # ---------------------------------------------------------------
            with ui.card().classes(
                "w-full flex-[0.85] min-h-0 flex flex-col flex-nowrap overflow-hidden p-3.5 gap-2"
            ):
                with ui.row().classes("w-full shrink-0 items-center justify-between gap-2 flex-nowrap"):
                    with ui.row().classes("items-center gap-2"):
                        ui.icon("alternate_email", size="24px").classes("text-sky-400")
                        ui.label("X Feed").classes("text-lg font-bold")
                        x_unread_badge = ui.badge("0", color="primary").classes(
                            "text-xs font-bold px-2"
                        )
                        with x_unread_badge:
                            ui.tooltip("Unread tweets")
                        x_toread_btn = ui.button(
                            "0",
                            icon="bookmark",
                            on_click=lambda: ui.navigate.to("/x?tab=to_read"),
                        ).props("unelevated dense no-caps size=xs color=amber-8").classes(
                            "px-1.5 text-xs font-bold rounded"
                        )
                        with x_toread_btn:
                            ui.tooltip("Tweets in To Read")
                        x_toread_btn.set_visibility(False)

                    with ui.row().classes("items-center gap-1"):
                        x_skim_prev_btn = ui.button(
                            icon="chevron_left",
                            on_click=lambda: _step_x_skim(-1),
                        ).props('flat round dense size=sm color=sky title="Previous Tweet"')
                        x_skim_pos_lbl = ui.label("").classes("text-xs font-mono opacity-65 px-0.5")
                        x_skim_next_btn = ui.button(
                            icon="chevron_right",
                            on_click=lambda: _step_x_skim(1),
                        ).props('flat round dense size=sm color=sky title="Next Tweet"')
                        x_undo_btn = ui.button(
                            "Undo",
                            icon="undo",
                            on_click=lambda: _undo_last_action(),
                        ).props("outline dense no-caps size=sm color=amber")
                        x_undo_btn.set_visibility(False)
                        x_mark_all_btn = ui.button(
                            icon="done_all",
                            on_click=lambda: _mark_all_x_read(),
                        ).props("flat round dense color=positive")
                        with x_mark_all_btn:
                            ui.tooltip("Mark All Read")
                        sync_x_btn = ui.button(icon="sync").props(
                            "flat round dense color=primary"
                        ).tooltip("Sync X")
                        with ui.button(
                            icon="arrow_forward",
                            on_click=lambda: ui.navigate.to("/x"),
                        ).props("flat round dense color=primary"):
                            ui.tooltip("Open X Feed")

                x_list = ui.column().classes("w-full flex-1 min-h-0 overflow-y-auto flex-nowrap gap-1.5 pr-1")

            x_skim_state: dict[str, Any] = {"posts": [], "idx": 0}

            def _update_x_skim_controls() -> None:
                posts = x_skim_state["posts"]
                n = len(posts)
                has_any = n > 0
                x_skim_prev_btn.set_visibility(has_any)
                x_skim_next_btn.set_visibility(has_any)
                x_skim_pos_lbl.set_visibility(has_any)
                if has_any:
                    idx = max(0, min(x_skim_state["idx"], n - 1))
                    x_skim_state["idx"] = idx
                    x_skim_pos_lbl.set_text(f"{idx + 1}/{n}")
                    x_skim_prev_btn.set_enabled(idx > 0)
                    x_skim_next_btn.set_enabled(idx < n - 1)

            def _step_x_skim(delta: int) -> None:
                posts = x_skim_state["posts"]
                if not posts:
                    return
                new_idx = max(0, min(len(posts) - 1, x_skim_state["idx"] + delta))
                x_skim_state["idx"] = new_idx
                _update_x_skim_controls()
                reader_modal.open(
                    posts[new_idx],
                    render_all_feeds,
                    items=posts,
                    index=new_idx,
                )

            undo_stack: list[tuple[str, int, list[tuple[int, str]]]] = []

            def _refresh_undo_buttons() -> None:
                if not undo_stack:
                    news_undo_btn.set_visibility(False)
                    pr_undo_btn.set_visibility(False)
                    x_undo_btn.set_visibility(False)
                    return
                desc, section_primary, _ = undo_stack[-1]
                news_undo_btn.set_visibility(section_primary == 0)
                pr_undo_btn.set_visibility(section_primary == 1)
                x_undo_btn.set_visibility(section_primary == 2)
                if section_primary == 0:
                    news_undo_btn.props(f'title="Undo: {desc}"')
                elif section_primary == 1:
                    pr_undo_btn.props(f'title="Undo: {desc}"')
                else:
                    x_undo_btn.props(f'title="Undo: {desc}"')

            row_elements_by_section: dict[int, dict[int, Any]] = {0: {}, 1: {}, 2: {}}

            def _refresh_section_badges(section_primary: int) -> None:
                if section_primary == 0:
                    c = get_article_counts_by_triage(is_primary_source=0)
                    news_unread_badge.set_text(str(c["inbox"]))
                    news_toread_btn.set_text(str(c["to_read"]))
                    news_toread_btn.set_visibility(c["to_read"] > 0)
                    news_mark_all_btn.set_visibility(c["inbox"] > 0)
                elif section_primary == 1:
                    c = get_article_counts_by_triage(is_primary_source=1)
                    pr_unread_badge.set_text(str(c["inbox"]))
                    pr_toread_btn.set_text(str(c["to_read"]))
                    pr_toread_btn.set_visibility(c["to_read"] > 0)
                    pr_mark_all_btn.set_visibility(c["inbox"] > 0)
                else:
                    c = get_article_counts_by_triage(source_kind="x_post")
                    x_unread_badge.set_text(str(c["inbox"]))
                    x_toread_btn.set_text(str(c["to_read"]))
                    x_toread_btn.set_visibility(c["to_read"] > 0)
                    x_mark_all_btn.set_visibility(c["inbox"] > 0)

            def _render_section(section_primary: int) -> None:
                if section_primary == 0:
                    render_news_feed()
                elif section_primary == 1:
                    render_pr_feed()
                else:
                    render_x_feed()

            def _record_and_update_single(article_id: int, new_status: str, is_primary: int) -> None:
                snap = get_articles_triage_snapshot([article_id])
                if snap:
                    undo_stack.append((f"Move item to {new_status}", is_primary, snap))
                update_article_triage(article_id, new_status)
                _refresh_undo_buttons()
                reader_state.mark_dirty("/x" if is_primary == 2 else "/news")
                reader_state.notify_badges_changed()
                sec_map = row_elements_by_section.get(is_primary, {})
                row_el = sec_map.pop(int(article_id), None)
                if is_primary == 2:
                    x_skim_state["posts"] = [
                        p for p in x_skim_state.get("posts", []) if p["id"] != int(article_id)
                    ]
                    if x_skim_state["idx"] >= len(x_skim_state["posts"]):
                        x_skim_state["idx"] = max(0, len(x_skim_state["posts"]) - 1)
                    _update_x_skim_controls()
                if row_el is not None and sec_map:
                    try:
                        row_el.delete()
                        _refresh_section_badges(is_primary)
                        return
                    except Exception:
                        pass
                _render_section(is_primary)

            def _undo_last_action() -> None:
                if not undo_stack:
                    return
                desc, section_primary, snap = undo_stack.pop()
                restored = restore_articles_triage(snap)
                _refresh_undo_buttons()
                reader_state.mark_dirty("/x" if section_primary == 2 else "/news")
                reader_state.notify_badges_changed()
                ui.notify(f"Undid {desc} ({restored} item{'s' if restored != 1 else ''} restored).", type="info")
                _render_section(section_primary)

            def _render_headline_row(
                art: dict[str, Any],
                is_primary: int,
                items: Optional[list[dict[str, Any]]] = None,
                idx: int = 0,
            ) -> None:
                is_starred = bool(art.get("is_starred"))
                row_hl = (
                    "border-l-2 border-l-amber-400 bg-amber-500/10 hover:bg-amber-500/15"
                    if is_starred
                    else "hover:bg-white/5"
                )
                with ui.row().classes(
                    f"quiet-row w-full items-center justify-between gap-2 px-2 py-1.5 rounded-lg "
                    f"{row_hl} flex-nowrap"
                ) as row_el:
                    row_elements_by_section[is_primary][int(art["id"])] = row_el
                    with ui.row().classes("items-center gap-2 flex-1 min-w-0 flex-nowrap"):
                        if is_primary:
                            render_source_logo(
                                art["feed_name"],
                                url=art.get("url"),
                                size_px=20,
                                with_tooltip=True,
                            )
                        else:
                            with ui.row().classes("w-32 shrink-0 items-center overflow-hidden"):
                                render_source_chip(
                                    art["feed_name"],
                                    url=art.get("url"),
                                    is_primary=False,
                                    logo_size=18,
                                    compact=True,
                                )
                            ui.label(_format_relative_date(art["published_at"])).classes(
                                "w-16 text-xs opacity-50 shrink-0"
                            )

                        ui.label(art["title"]).props('tabindex="0" role="button"').classes(
                            "kb-focusable text-sm font-medium truncate flex-1 cursor-pointer hover:text-sky-400"
                        ).on(
                            "click",
                            lambda _, a=art, lst=items, i=idx, p=is_primary: reader_modal.open(
                                a, lambda sp=p: _render_section(sp), items=lst, index=i
                            ),
                        )

                    with ui.row().classes("row-actions items-center gap-0.5 shrink-0"):
                        ui.button(
                            icon="star" if is_starred else "star_border",
                            on_click=lambda aid=art["id"], p=is_primary: (
                                toggle_article_star(aid),
                                _render_section(p),
                            ),
                        ).props(
                            f'flat round dense size=md color={"amber" if is_starred else "grey-5"} '
                            f'title="{"Unstar" if is_starred else "Star / Highlight"}"'
                        )
                        ui.button(
                            icon="check",
                            on_click=lambda aid=art["id"], p=is_primary: _record_and_update_single(
                                aid, "done", p
                            ),
                        ).props('flat round dense size=sm color=positive title="Mark Read"')
                        ui.button(
                            icon="bookmark_add",
                            on_click=lambda aid=art["id"], p=is_primary: _record_and_update_single(
                                aid, "to_read", p
                            ),
                        ).props('flat round dense size=sm color=amber title="To Read"')
                        ui.button(
                            icon="note_add",
                            on_click=lambda a=art: quick_capture.open(
                                prefill={
                                    "title": a["title"],
                                    "source_url": a["url"],
                                    "linked_article_id": a["id"],
                                    "event_date": format_iso_date(a.get("published_at") or ""),
                                    "feed_name": a.get("feed_name") or "",
                                    "summary": a.get("summary") or "",
                                }
                            ),
                        ).props('flat round dense size=sm color=secondary title="Add Note to Intel Log"')

            def render_news_feed() -> None:
                # 1. Recent News Articles (last 24h unread + older unread indicator)
                news_counts = get_article_counts_by_triage(is_primary_source=0)
                total_news_unread = news_counts["inbox"]
                total_news_toread = news_counts["to_read"]
                news_unread_badge.set_text(str(total_news_unread))
                news_toread_btn.set_text(str(total_news_toread))
                news_toread_btn.set_visibility(total_news_toread > 0)
                news_mark_all_btn.set_visibility(total_news_unread > 0)

                all_unread_news = list_articles(
                    triage_status="inbox", is_primary_source=0, include_full_text=False, limit=150
                )
                recent_24h_news = [a for a in all_unread_news if _is_within_last_24h(a["published_at"])]
                older_unread_news_count = max(0, total_news_unread - len(recent_24h_news))

                news_list.clear()
                row_elements_by_section[0].clear()
                with news_list:
                    if not recent_24h_news and older_unread_news_count == 0:
                        with ui.column().classes(
                            "w-full items-center justify-center py-6 px-3 rounded-lg "
                            "border border-dashed border-gray-600/40 gap-1.5"
                        ):
                            ui.label("Nothing new in the last 24 hours").classes(
                                "text-sm font-medium opacity-75"
                            )
                            ui.button(
                                "View read articles",
                                icon="history",
                                on_click=lambda: (
                                    reader_state.set_news_focus(
                                        None, is_primary=0, triage_status="done"
                                    ),
                                    ui.navigate.to("/news"),
                                ),
                            ).props("flat dense no-caps size=sm color=primary")
                    else:
                        shown_news = recent_24h_news[:15]
                        for idx_n, art in enumerate(shown_news):
                            _render_headline_row(art, is_primary=0, items=shown_news, idx=idx_n)
                        if older_unread_news_count > 0:
                            with ui.row().classes(
                                "w-full items-center justify-between px-2.5 py-2 mt-1 rounded-lg "
                                "border border-dashed border-sky-500/35 bg-sky-500/5"
                            ):
                                ui.label(
                                    f"{older_unread_news_count} older unread article"
                                    f"{'s' if older_unread_news_count != 1 else ''} (beyond 24h)"
                                ).classes("text-xs opacity-80")
                                ui.button(
                                    "View in News",
                                    icon="arrow_forward",
                                    on_click=lambda: (
                                        reader_state.set_news_focus(
                                            None, is_primary=0, triage_status="inbox"
                                        ),
                                        ui.navigate.to("/news"),
                                    ),
                                ).props("flat dense no-caps size=sm color=primary")

            def render_pr_feed() -> None:
                # 2. Press Releases (last 24h unread + older unread indicator, or compact "Nothing new")
                pr_counts = get_article_counts_by_triage(is_primary_source=1)
                total_pr_unread = pr_counts["inbox"]
                total_pr_toread = pr_counts["to_read"]
                pr_unread_badge.set_text(str(total_pr_unread))
                pr_toread_btn.set_text(str(total_pr_toread))
                pr_toread_btn.set_visibility(total_pr_toread > 0)
                pr_mark_all_btn.set_visibility(total_pr_unread > 0)

                all_unread_pr = list_articles(
                    triage_status="inbox", is_primary_source=1, include_full_text=False, limit=100
                )
                recent_24h_pr = [a for a in all_unread_pr if _is_within_last_24h(a["published_at"])]
                older_unread_pr_count = max(0, total_pr_unread - len(recent_24h_pr))

                pr_list.clear()
                row_elements_by_section[1].clear()
                with pr_list:
                    if not recent_24h_pr and older_unread_pr_count == 0:
                        with ui.column().classes(
                            "w-full items-center justify-center py-6 px-3 rounded-lg "
                            "border border-dashed border-gray-600/40 gap-2"
                        ):
                            ui.label("Nothing new").classes("text-sm font-medium opacity-75")
                            ui.button(
                                "View read press releases",
                                icon="history",
                                on_click=lambda: (
                                    reader_state.set_news_focus(
                                        None, is_primary=1, triage_status="done"
                                    ),
                                    ui.navigate.to("/news"),
                                ),
                            ).props("flat dense no-caps size=sm color=primary")
                    else:
                        shown_pr = recent_24h_pr[:10]
                        for idx_p, art in enumerate(shown_pr):
                            _render_headline_row(art, is_primary=1, items=shown_pr, idx=idx_p)
                        if older_unread_pr_count > 0:
                            with ui.row().classes(
                                "w-full items-center justify-between px-2.5 py-2 mt-1 rounded-lg "
                                "border border-dashed border-amber-500/35 bg-amber-500/5"
                            ):
                                ui.label(
                                    f"{older_unread_pr_count} older unread release"
                                    f"{'s' if older_unread_pr_count != 1 else ''}"
                                ).classes("text-xs opacity-80")
                                ui.button(
                                    "View",
                                    icon="arrow_forward",
                                    on_click=lambda: (
                                        reader_state.set_news_focus(
                                            None, is_primary=1, triage_status="inbox"
                                        ),
                                        ui.navigate.to("/news"),
                                    ),
                                ).props("flat dense no-caps size=sm color=amber")

            def render_x_feed() -> None:
                # 3. X Feed (recent unread X posts with exact time, quick-skim arrows, and direct links)
                x_counts = get_article_counts_by_triage(source_kind="x_post")
                total_x_unread = x_counts["inbox"]
                total_x_toread = x_counts["to_read"]
                x_unread_badge.set_text(str(total_x_unread))
                x_toread_btn.set_text(str(total_x_toread))
                x_toread_btn.set_visibility(total_x_toread > 0)
                x_mark_all_btn.set_visibility(total_x_unread > 0)

                unread_x_posts = list_articles(
                    triage_status="inbox", source_kind="x_post", limit=50
                )
                x_skim_state["posts"] = unread_x_posts
                if x_skim_state["idx"] >= len(unread_x_posts):
                    x_skim_state["idx"] = 0
                _update_x_skim_controls()

                x_list.clear()
                row_elements_by_section[2].clear()
                with x_list:
                    if not unread_x_posts:
                        accs = load_x_accounts()
                        with ui.column().classes(
                            "w-full items-center justify-center py-6 px-3 rounded-lg "
                            "border border-dashed border-gray-600/40 gap-1.5"
                        ):
                            ui.label(
                                "No X accounts configured yet" if not accs else "Nothing new on X"
                            ).classes("text-sm font-medium opacity-75")
                            ui.button(
                                "Manage X Accounts" if not accs else "Open X Feed",
                                icon="manage_accounts" if not accs else "arrow_forward",
                                on_click=lambda: ui.navigate.to("/x"),
                            ).props("flat dense no-caps size=sm color=primary")
                    else:
                        for idx_p, post in enumerate(unread_x_posts):
                            is_starred = bool(post.get("is_starred"))
                            time_short, time_full = _format_exact_tweet_time(
                                post.get("published_at") or ""
                            )
                            badges = _extract_tweet_badges(post.get("full_text") or "")
                            row_hl = (
                                "border-l-2 border-l-amber-400 bg-amber-500/10 hover:bg-amber-500/15"
                                if is_starred
                                else "border border-white/5 bg-white/[0.02] hover:bg-white/[0.05]"
                            )
                            with ui.column().classes(
                                f"quiet-row w-full gap-1 px-2.5 py-2 rounded-lg {row_hl}"
                            ) as x_row_el:
                                row_elements_by_section[2][int(post["id"])] = x_row_el
                                with ui.row().classes("w-full items-center justify-between gap-1.5 flex-nowrap"):
                                    with ui.row().classes("items-center gap-1.5 min-w-0 flex-nowrap"):
                                        ui.badge(post.get("author") or "@x", color="sky").classes(
                                            "text-[11px] font-semibold px-1.5 py-0.5 shrink-0"
                                        )
                                        ui.label(time_short).classes(
                                            "text-[11px] font-mono opacity-65 shrink-0"
                                        ).props(f'title="{time_full}"')
                                    with ui.row().classes("row-actions items-center gap-0.5 shrink-0"):
                                        ui.button(
                                            icon="star" if is_starred else "star_border",
                                            on_click=lambda pid=post["id"]: (
                                                toggle_article_star(pid),
                                                render_x_feed(),
                                            ),
                                        ).props(
                                            f'flat round dense size=sm color={"amber" if is_starred else "grey-5"} '
                                            f'title="{"Unstar" if is_starred else "Star"}"'
                                        )
                                        ui.button(
                                            icon="check",
                                            on_click=lambda pid=post["id"]: _record_and_update_single(
                                                pid, "done", 2
                                            ),
                                        ).props('flat round dense size=xs color=positive title="Mark Read"')
                                        ui.button(
                                            icon="bookmark_add",
                                            on_click=lambda pid=post["id"]: _record_and_update_single(
                                                pid, "to_read", 2
                                            ),
                                        ).props('flat round dense size=xs color=amber title="To Read"')
                                        ui.button(
                                            icon="note_add",
                                            on_click=lambda p=post: quick_capture.open(
                                                prefill={
                                                    "title": f"{p.get('author') or 'X'}: {(p.get('title') or '')[:90]}",
                                                    "source_url": p["url"],
                                                    "linked_article_id": p["id"],
                                                    "event_date": format_iso_date(p.get("published_at") or ""),
                                                    "feed_name": p.get("author") or "X",
                                                    "summary": p.get("summary") or "",
                                                }
                                            ),
                                        ).props('flat round dense size=xs color=secondary title="Add Note"')

                                ui.label(post.get("title") or "").props('tabindex="0" role="button"').classes(
                                    "kb-focusable text-xs leading-snug line-clamp-2 cursor-pointer hover:text-sky-300"
                                ).on(
                                    "click",
                                    lambda _, p=post, i=idx_p, lst=unread_x_posts: (
                                        x_skim_state.update({"idx": i}),
                                        _update_x_skim_controls(),
                                        reader_modal.open(p, render_x_feed, items=lst, index=i),
                                    ),
                                )

                                if badges:
                                    with ui.row().classes("items-center gap-1.5 flex-wrap pt-0.5"):
                                        if "reply" in badges:
                                            r_lbl, r_url = badges["reply"]
                                            ui.button(
                                                f"↩ {r_lbl}",
                                                on_click=lambda u=r_url: ui.navigate.to(u, new_tab=True),
                                            ).props("flat dense no-caps size=xs color=grey-4").classes("px-1 py-0 text-[11px]")
                                        if "quote" in badges:
                                            q_lbl, q_url = badges["quote"]
                                            ui.button(
                                                f"❝ {q_lbl}",
                                                on_click=lambda u=q_url: ui.navigate.to(u, new_tab=True),
                                            ).props("flat dense no-caps size=xs color=sky").classes("px-1 py-0 text-[11px]")
                                        if "article" in badges:
                                            a_lbl, a_url = badges["article"]
                                            short_a = a_lbl[:46] + ("…" if len(a_lbl) > 46 else "")
                                            ui.button(
                                                f"🔗 {short_a}",
                                                on_click=lambda u=a_url: ui.navigate.to(u, new_tab=True),
                                            ).props("flat dense no-caps size=xs color=teal").classes("px-1 py-0 text-[11px]")

            def render_all_feeds() -> None:
                render_news_feed()
                render_pr_feed()
                render_x_feed()

            def _mark_all_x_read() -> None:
                snap = mark_all_articles_triage_with_snapshot(
                    from_status="inbox", to_status="done", source_kind="x_post"
                )
                if snap:
                    undo_stack.append((f"Mark All X Read ({len(snap)})", 2, snap))
                    _refresh_undo_buttons()
                ui.notify(f"Marked {len(snap)} X post(s) as Read.", type="positive")
                reader_state.mark_dirty("/x")
                reader_state.notify_badges_changed()
                render_x_feed()

            async def _sync_x_dash() -> None:
                sync_x_btn.disable()
                try:
                    res = await run_x_sync_now()
                    if res.get("ok"):
                        ui.notify(
                            f"Synced X · {res.get('inserted', 0)} new posts "
                            f"({res.get('credits_used', 0)} credits).",
                            type="positive",
                        )
                    else:
                        ui.notify(res.get("error") or "X sync skipped.", type="warning")
                    render_x_feed()
                finally:
                    sync_x_btn.enable()

            def _mark_all_past(is_primary: int) -> None:
                snap = mark_all_articles_triage_with_snapshot(
                    from_status="inbox", to_status="done", is_primary_source=is_primary
                )
                if snap:
                    undo_stack.append((f"Mark All Read ({len(snap)})", is_primary, snap))
                    _refresh_undo_buttons()
                ui.notify(f"Marked {len(snap)} item(s) as Read.", type="positive")
                reader_state.mark_dirty("/news")
                reader_state.notify_badges_changed()
                _render_section(is_primary)

            async def _sync_rss() -> None:
                sync_rss_btn.disable()
                try:
                    res = await run_rss_sync_now()
                    if res["ok"]:
                        ui.notify(
                            f"Synced {res['feeds_ok']} feeds · {res['inserted']} new articles.",
                            type="positive",
                        )
                    else:
                        ui.notify("RSS sync offline/failed.", type="warning")
                    render_all_feeds()
                finally:
                    sync_rss_btn.enable()

            sync_rss_btn.on_click(_sync_rss)
            sync_x_btn.on_click(_sync_x_dash)

            def _tick_launch_countdowns() -> None:
                if reader_state.current_route != "/" or not launch_cd_refs:
                    return
                for cd_lbl, net_iso, st_name, prev_bucket in list(launch_cd_refs):
                    _, new_cd, new_bucket = format_launch_timing(net_iso, st_name)
                    if new_bucket != prev_bucket:
                        render_nearest_launches()
                        return
                    cd_lbl.set_text(new_cd)

            render_nearest_launches()
            render_all_feeds()
            ui.timer(15.0, _tick_launch_countdowns)

            def _on_activate() -> None:
                if reader_state.consume_dirty("/"):
                    render_all_feeds()
                _tick_launch_countdowns()

            return _on_activate

    if register_route:
        ui.page("/")(dashboard_page)
    return dashboard_page
