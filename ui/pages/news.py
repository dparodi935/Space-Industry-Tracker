"""Dedicated News & Press Releases page: direct open in Reader tab + explicit Open in New Tab."""

from typing import Any, Optional

from nicegui import ui

from db.repository import (
    bulk_update_article_triage,
    count_articles,
    get_article,
    get_article_counts_by_triage,
    get_articles_triage_snapshot,
    list_articles,
    list_feeds,
    mark_all_articles_triage_with_snapshot,
    restore_articles_triage,
    toggle_article_star,
    update_article_triage,
)
from services.scheduler import run_rss_sync_now
from ui.components.article_reader import (
    ReusableArticleReaderPane,
    format_iso_date,
    format_short_date,
)
from ui.components.reader_state import reader_state
from ui.components.source_badge import render_source_chip
from ui.layout import build_layout


def register_news_page(register_route: bool = True) -> Any:
    def news_page(
        section: int = 0, tab: str = "inbox", feed: str = "all", quick_capture: Optional[Any] = None
    ) -> None:
        if quick_capture is None:
            quick_capture = build_layout(page_title="News & Press Releases", active_route="/news")

        focus = reader_state.pop_news_focus()
        has_explicit_query = not (section == 0 and tab == "inbox" and feed == "all")
        if focus is not None:
            initial_primary = int(focus.get("is_primary", section))
            initial_tab = focus.get("triage_status") or tab
            initial_popup_id = focus.get("article_id")
            initial_feed_id = None if feed in ("all", "", None) else int(feed)
            initial_query = ""
            initial_starred = False
            initial_page = 0
        elif has_explicit_query:
            initial_primary = int(section)
            initial_tab = tab
            initial_popup_id = None
            initial_feed_id = None if feed in ("all", "", None) else int(feed)
            initial_query = ""
            initial_starred = False
            initial_page = 0
        else:
            saved = reader_state.last_news_state
            initial_primary = int(saved.get("is_primary", 0))
            initial_tab = str(saved.get("triage_tab") or "inbox")
            initial_popup_id = None
            initial_feed_id = saved.get("feed_id")
            initial_query = str(saved.get("query") or "")
            initial_starred = bool(saved.get("starred_only", False))
            initial_page = int(saved.get("page", 0))

        state: dict[str, Any] = {
            "is_primary": initial_primary,
            "triage_tab": initial_tab,
            "feed_id": initial_feed_id,
            "query": initial_query,
            "starred_only": initial_starred,
            "selected_ids": set(),
            "visible_ids": [],
            "popup_article_id": initial_popup_id,
            "page": initial_page,
            "page_size": 25,
            "total_count": 0,
        }

        row_checkboxes: dict[int, Any] = {}
        _syncing_select_all = {"flag": False}

        def _feed_options_for_section(is_primary: int) -> dict[Any, str]:
            opts: dict[Any, str] = {"all": "All Sources"}
            for f in list_feeds(enabled_only=False):
                if int(f.get("is_primary_source") or 0) == is_primary:
                    opts[f["id"]] = f["name"]
            return opts

        with ui.column().classes("w-full max-w-[1600px] mx-auto p-4 gap-4"):
            with ui.card().classes("w-full p-3.5 gap-3"):
                with ui.row().classes("w-full items-center justify-between flex-wrap gap-3"):
                    with ui.row().classes("items-center gap-3 flex-wrap"):
                        ui.toggle(
                            {0: "News Articles", 1: "Press Releases"},
                            value=initial_primary,
                            on_change=lambda e: _switch_section(int(e.value)),
                        ).props("unelevated no-caps toggle-color=primary text-color=grey-4").classes(
                            "segmented-pill"
                        )

                        source_select = ui.select(
                            options=_feed_options_for_section(initial_primary),
                            value=initial_feed_id if initial_feed_id is not None else "all",
                            on_change=lambda e: _set_feed_filter(e.value),
                        ).props("dense outlined").classes("w-52")

                        search_in = ui.input(
                            placeholder="Filter headlines…",
                            value=initial_query,
                            on_change=lambda e: _set_query((e.value or "").strip().lower()),
                        ).props("dense outlined clearable debounce=150").classes("w-56")
                        with search_in.add_slot("prepend"):
                            ui.icon("search", size="20px")

                        starred_filter_btn = ui.button(
                            "Starred",
                            icon="star" if initial_starred else "star_border",
                            on_click=lambda: _toggle_starred_filter(),
                        ).props(
                            "unelevated dense no-caps color=amber"
                            if initial_starred
                            else "outline dense no-caps color=grey-5"
                        )

                        reset_filters_btn = ui.button(
                            "Reset Filters",
                            icon="filter_alt_off",
                            on_click=lambda: _reset_filters(),
                        ).props("flat dense no-caps color=grey")
                        reset_filters_btn.set_visibility(
                            bool(initial_feed_id is not None or initial_query or initial_starred)
                        )

                    sync_btn = ui.button("Sync Feeds", icon="rss_feed").props(
                        "outline no-caps color=primary"
                    )

                with ui.tabs(
                    value=initial_tab,
                    on_change=lambda e: _set_tab(e.value),
                ).props(
                    "align=left active-color=primary indicator-color=primary narrow-indicator no-caps dense"
                ).classes("w-full"):
                    tab_inbox = ui.tab("inbox", label="Unread (0)", icon="inbox")
                    tab_to_read = ui.tab("to_read", label="To Read (0)", icon="bookmark")
                    tab_past = ui.tab("done", label="Read (0)", icon="history")
                    tab_archived = ui.tab("archived", label="Archived (0)", icon="archive")

                ui.separator()

                # Bulk Selection & Action Toolbar (hidden when empty unless Undo is available)
                with ui.row().classes(
                    "w-full items-center justify-between flex-wrap gap-2 px-1"
                ) as bulk_action_bar:
                    with ui.row().classes("items-center gap-2"):
                        select_all_cb = ui.checkbox(
                            "Select All",
                            value=False,
                            on_change=lambda e: _toggle_select_all(bool(e.value)),
                        )
                        selected_label = ui.label("").classes("text-sm opacity-70")

                    with ui.row().classes("items-center gap-1.5 flex-wrap"):
                        btn_bulk_past = ui.button(
                            "Mark Read",
                            icon="check",
                            on_click=lambda: _apply_bulk("done"),
                        ).props("flat dense no-caps color=positive")
                        btn_bulk_to_read = ui.button(
                            "To Read",
                            icon="bookmark_add",
                            on_click=lambda: _apply_bulk("to_read"),
                        ).props("flat dense no-caps color=amber")
                        btn_bulk_unread = ui.button(
                            "Unread",
                            icon="mark_email_unread",
                            on_click=lambda: _apply_bulk("inbox"),
                        ).props("flat dense no-caps")
                        btn_bulk_archive = ui.button(
                            "Archive",
                            icon="archive",
                            on_click=lambda: _apply_bulk("archived"),
                        ).props("flat dense no-caps color=grey")

                        bulk_sep = ui.separator().props("vertical").classes("h-5 mx-1")

                        undo_btn = ui.button(
                            "Undo",
                            icon="undo",
                            on_click=lambda: _undo_last(),
                        ).props("outline dense no-caps color=amber")
                        undo_btn.set_visibility(False)

                        btn_mark_all_past = ui.button(
                            "Mark All Read",
                            icon="clear_all",
                            on_click=lambda: _mark_all_current_past(),
                        ).props("outline dense no-caps color=positive")

                articles_container = ui.column().classes("w-full gap-1.5 mt-1")

                # Pagination Footer (default 25 rows, options for 25/50/100 + Prev/Next)
                with ui.row().classes(
                    "w-full items-center justify-between flex-wrap gap-2 pt-3 mt-1 border-t border-gray-700/30"
                ) as pagination_bar:
                    with ui.row().classes("items-center gap-2"):
                        page_info_label = ui.label("").classes("text-xs opacity-70 font-mono")
                        ui.select(
                            options={25: "25 / page", 50: "50 / page", 100: "100 / page"},
                            value=25,
                            on_change=lambda e: _set_page_size(int(e.value)),
                        ).props("dense outlined").classes("w-32")

                    with ui.row().classes("items-center gap-2"):
                        prev_page_btn = ui.button(
                            "Previous 25",
                            icon="chevron_left",
                            on_click=lambda: _change_page(-1),
                        ).props("outline dense no-caps")
                        next_page_btn = ui.button(
                            "Next 25",
                            icon="chevron_right",
                            on_click=lambda: _change_page(1),
                        ).props("outline dense no-caps")

        # Non-blocking floating popup card (click another headline to replace; click anywhere else outside to close)
        floating_popup = ui.card().classes(
            "news-floating-popup fixed right-6 bottom-6 w-[min(720px,54vw)] max-h-[82vh] z-40 "
            "p-5 gap-3 shadow-2xl border border-sky-500/50"
        )
        floating_popup.set_visibility(False)
        with floating_popup:
            floating_pane = ReusableArticleReaderPane(
                quick_capture=quick_capture,
                scroll_height_cls="h-[52vh]",
            )

        def _close_floating_popup() -> None:
            if state.get("popup_article_id") is None:
                return
            state["popup_article_id"] = None
            floating_popup.set_visibility(False)

        ui.on("close_news_popup", lambda _: _close_floating_popup())
        ui.on("popup_ctrl_w_close", lambda _: _close_floating_popup())
        ui.add_body_html(
            """
            <script>
              document.addEventListener('click', function(e) {
                const popup = document.querySelector('.news-floating-popup');
                if (!popup) return;
                if (window.getComputedStyle(popup).display === 'none') return;
                if (popup.contains(e.target)) return;
                if (e.target.closest && (
                  e.target.closest('.news-article-trigger') ||
                  e.target.closest('.q-dialog') ||
                  e.target.closest('.q-menu')
                )) return;
                emitEvent('close_news_popup');
              }, true);
              window._newsSavedScrollY = 0;
              function _captureNewsScroll() {
                window._newsSavedScrollY = window.scrollY || document.documentElement.scrollTop || 0;
              }
              document.addEventListener('pointerdown', _captureNewsScroll, true);
              window.addEventListener('scroll', _captureNewsScroll, { passive: true });
            </script>
            """
        )

        def _step_floating_popup(delta: int) -> None:
            vids = state.get("visible_ids") or []
            aid = state.get("popup_article_id")
            if not vids or aid is None:
                return
            try:
                idx = vids.index(int(aid))
            except ValueError:
                return
            new_idx = idx + delta
            if 0 <= new_idx < len(vids):
                _open_in_floating_popup(vids[new_idx])

        def _advance_popup_after_triage(
            new_status: Optional[str] = None, precomputed_next_id: Optional[int] = None
        ) -> None:
            """Advance floating popup to the next visible article after Mark Read / To Read."""
            vids = list(state.get("visible_ids") or [])
            aid = state.get("popup_article_id")
            if aid is None:
                return
            next_id: Optional[int] = precomputed_next_id
            if next_id is None:
                if int(aid) in vids:
                    idx = vids.index(int(aid))
                    remaining = [v for v in vids if v != int(aid)]
                    if remaining:
                        next_id = remaining[min(idx, len(remaining) - 1)]
                elif vids:
                    next_id = vids[0]
            if new_status is not None:
                update_article_triage(int(aid), new_status)
                ui.notify(
                    "Marked as Read." if new_status == "done" else "Moved to To Read.",
                    type="positive" if new_status == "done" else "info",
                )
            state["popup_article_id"] = next_id
            _remove_row_in_place(int(aid))
            if next_id is not None:
                _render_floating_popup()
            else:
                floating_popup.set_visibility(False)

        def _on_news_triage_shortcut(e: Any) -> None:
            if reader_state.current_route != "/news" or state.get("popup_article_id") is None:
                return
            args = e.args if isinstance(e.args, dict) else {}
            action = args.get("action")
            if action == "mark_read" and state.get("triage_tab") != "done":
                _advance_popup_after_triage("done")
            elif action == "to_read" and state.get("triage_tab") != "to_read":
                _advance_popup_after_triage("to_read")

        ui.on("reader_triage_shortcut", _on_news_triage_shortcut)

        def _on_news_key(e: Any) -> None:
            if reader_state.current_route != "/news" or not e.action.keydown or state.get("popup_article_id") is None:
                return
            if e.key in ("ArrowLeft", "ArrowUp"):
                _step_floating_popup(-1)
            elif e.key in ("ArrowRight", "ArrowDown"):
                _step_floating_popup(1)
            elif e.key == "Escape":
                _close_floating_popup()

        ui.keyboard(on_key=_on_news_key)

        def _render_floating_popup() -> None:
            aid = state.get("popup_article_id")
            if aid is None:
                floating_popup.set_visibility(False)
                return
            art = get_article(int(aid))
            if not art:
                state["popup_article_id"] = None
                floating_popup.set_visibility(False)
                return
            vids = state.get("visible_ids") or []
            nav_pos: Optional[str] = None
            has_prev = False
            has_next = False
            next_after_remove: Optional[int] = None
            if int(aid) in vids:
                cur_i = vids.index(int(aid))
                if len(vids) > 1:
                    nav_pos = f"{cur_i + 1} / {len(vids)}"
                    has_prev = cur_i > 0
                    has_next = cur_i < len(vids) - 1
                    rem = [v for v in vids if v != int(aid)]
                    next_after_remove = rem[min(cur_i, len(rem) - 1)]
            floating_pane.update(
                art=art,
                on_triage_changed=lambda: render_articles(preserve_scroll=True),
                show_dashboard_shortcuts=False,
                show_expand_to_reader=True,
                on_close=_close_floating_popup,
                on_marked_read=lambda nid=next_after_remove: _advance_popup_after_triage(
                    None, precomputed_next_id=nid
                ),
                on_moved_to_read=lambda nid=next_after_remove: _advance_popup_after_triage(
                    None, precomputed_next_id=nid
                ),
                on_prev=(lambda: _step_floating_popup(-1)) if has_prev else None,
                on_next=(lambda: _step_floating_popup(1)) if has_next else None,
                nav_position=nav_pos,
            )
            floating_popup.set_visibility(True)

        def _open_in_floating_popup(article_id: int) -> None:
            """Open article in the non-blocking floating popup (replaces current popup in-place, zero list rebuild)."""
            state["popup_article_id"] = int(article_id)
            _render_floating_popup()

        def _open_in_new_reader_tab(article_id: int) -> None:
            """Explicitly open article in a fullscreen internal Reader tab."""
            reader_state.open_tab(article_id)
            ui.navigate.to("/reader")

        def _update_selection_ui() -> None:
            count = len(state["selected_ids"])
            selected_label.set_text(f"{count} selected" if count else "")
            for btn in (btn_bulk_past, btn_bulk_to_read, btn_bulk_unread, btn_bulk_archive):
                if count > 0:
                    btn.enable()
                    btn.classes(remove="opacity-35")
                else:
                    btn.disable()
                    btn.classes(add="opacity-35")
            btn_mark_all_past.set_visibility(
                state["triage_tab"] in ("inbox", "to_read") and len(state["visible_ids"]) > 0
            )

        def _toggle_select_all(checked: bool) -> None:
            if _syncing_select_all["flag"]:
                return
            if checked:
                state["selected_ids"] = set(state["visible_ids"])
            else:
                state["selected_ids"].clear()
            for aid, cb in row_checkboxes.items():
                cb.set_value(aid in state["selected_ids"])
            _update_selection_ui()

        def _toggle_row(article_id: int, checked: bool) -> None:
            if checked:
                state["selected_ids"].add(article_id)
            else:
                state["selected_ids"].discard(article_id)
            _syncing_select_all["flag"] = True
            try:
                all_sel = bool(state["visible_ids"]) and len(state["selected_ids"]) == len(
                    state["visible_ids"]
                )
                select_all_cb.set_value(all_sel)
            finally:
                _syncing_select_all["flag"] = False
            _update_selection_ui()

        undo_stack: list[tuple[str, list[tuple[int, str]]]] = []

        def _refresh_undo_btn() -> None:
            if undo_stack:
                desc, _ = undo_stack[-1]
                undo_btn.set_visibility(True)
                undo_btn.props(f'title="Undo: {desc}"')
            else:
                undo_btn.set_visibility(False)

        def _undo_last() -> None:
            if not undo_stack:
                return
            desc, snap = undo_stack.pop()
            restored = restore_articles_triage(snap)
            _refresh_undo_btn()
            ui.notify(f"Undid {desc} ({restored} item{'s' if restored != 1 else ''} restored).", type="info")
            render_articles(preserve_scroll=True)

        def _refresh_tab_counts() -> None:
            counts = get_article_counts_by_triage(is_primary_source=state["is_primary"])
            tab_inbox._props["label"] = f"Unread ({counts['inbox']})"
            tab_to_read._props["label"] = f"To Read ({counts['to_read']})"
            tab_past._props["label"] = f"Read ({counts['done']})"
            tab_archived._props["label"] = f"Archived ({counts['archived']})"
            tab_inbox.update()
            tab_to_read.update()
            tab_past.update()
            tab_archived.update()

        row_elements: dict[int, Any] = {}

        def _remove_row_in_place(article_id: int) -> None:
            """Delete a single triaged row from the DOM without rebuilding the whole list."""
            reader_state.mark_dirty("/")
            reader_state.notify_badges_changed()
            row_el = row_elements.pop(int(article_id), None)
            row_checkboxes.pop(int(article_id), None)
            state["selected_ids"].discard(int(article_id))
            if int(article_id) in state["visible_ids"]:
                state["visible_ids"].remove(int(article_id))
            state["total_count"] = max(0, int(state.get("total_count", 0)) - 1)
            if row_el is not None:
                try:
                    row_el.delete()
                except Exception:
                    render_articles(preserve_scroll=True)
                    return
            if not state["visible_ids"]:
                render_articles()
                return
            _refresh_tab_counts()
            _update_selection_ui()
            ps = state["page_size"]
            offset = state["page"] * ps
            total = state["total_count"]
            start_idx = offset + 1
            end_idx = min(offset + len(state["visible_ids"]), total)
            page_info_label.set_text(f"Showing {start_idx}–{end_idx} of {total}")

        def _single_triage(article_id: int, target_status: str) -> None:
            snap = get_articles_triage_snapshot([article_id])
            if snap:
                undo_stack.append((f"Move item to {target_status}", snap))
                _refresh_undo_btn()
            update_article_triage(article_id, target_status)
            if target_status != state["triage_tab"]:
                _remove_row_in_place(article_id)
            else:
                reader_state.mark_dirty("/")
                reader_state.notify_badges_changed()
                render_articles(preserve_scroll=True)

        def _toggle_star(article_id: int) -> None:
            toggle_article_star(article_id)
            render_articles(preserve_scroll=True)
            if state.get("popup_article_id") == article_id:
                _render_floating_popup()

        def _toggle_starred_filter() -> None:
            state["starred_only"] = not state["starred_only"]
            state["page"] = 0
            if state["starred_only"]:
                starred_filter_btn.props("color=amber unelevated icon=star", remove="outline")
            else:
                starred_filter_btn.props("outline color=grey-5 icon=star_border", remove="unelevated")
            _update_reset_btn()
            render_articles()

        def _apply_bulk(target_status: str) -> None:
            ids = list(state["selected_ids"])
            if not ids:
                return
            snap = get_articles_triage_snapshot(ids)
            updated = bulk_update_article_triage(ids, target_status)
            names = {"done": "Read", "inbox": "Unread", "to_read": "To Read", "archived": "Archived"}
            label = names.get(target_status, target_status)
            if snap:
                undo_stack.append((f"Move {len(snap)} to {label}", snap))
                _refresh_undo_btn()
            ui.notify(f"Moved {updated} item(s) to {label}.", type="positive")
            reader_state.mark_dirty("/")
            reader_state.notify_badges_changed()
            render_articles(preserve_scroll=True)

        def _mark_all_current_past() -> None:
            snap = mark_all_articles_triage_with_snapshot(
                from_status=state["triage_tab"],
                to_status="done",
                is_primary_source=state["is_primary"],
                feed_id=state["feed_id"],
            )
            if snap:
                undo_stack.append((f"Mark All Read ({len(snap)})", snap))
                _refresh_undo_btn()
            ui.notify(f"Marked {len(snap)} item(s) as Read.", type="positive")
            reader_state.mark_dirty("/")
            reader_state.notify_badges_changed()
            render_articles()

        def _switch_section(is_primary: int) -> None:
            state["is_primary"] = is_primary
            state["feed_id"] = None
            state["page"] = 0
            source_select.options = _feed_options_for_section(is_primary)
            source_select.set_value("all")
            source_select.update()
            render_articles()

        def _set_tab(tab_name: str) -> None:
            state["triage_tab"] = tab_name
            state["page"] = 0
            render_articles()

        def _set_page_size(size: int) -> None:
            state["page_size"] = size
            state["page"] = 0
            render_articles()

        def _change_page(delta: int) -> None:
            ps = state["page_size"]
            max_page = max(0, (state["total_count"] - 1) // ps)
            new_page = max(0, min(max_page, state["page"] + delta))
            if new_page != state["page"]:
                state["page"] = new_page
                render_articles()

        def _build_news_url(is_primary: int, triage_tab: str, feed_id: Any) -> str:
            feed_param = "all" if feed_id is None else str(feed_id)
            return f"/news?section={is_primary}&tab={triage_tab}&feed={feed_param}"

        def _update_reset_btn() -> None:
            reset_filters_btn.set_visibility(
                state["feed_id"] is not None or bool(state["query"]) or bool(state["starred_only"])
            )

        def _set_feed_filter(val: Any) -> None:
            new_fid = None if val == "all" else int(val)
            if new_fid == state["feed_id"]:
                return
            ui.navigate.to(_build_news_url(state["is_primary"], state["triage_tab"], new_fid))

        def _toggle_paper_filter(feed_id: Any) -> None:
            if feed_id is None:
                return
            fid = int(feed_id)
            target_fid = None if state["feed_id"] == fid else fid
            # Navigate with query params so side-mouse Back button undoes the paper filter natively
            ui.navigate.to(_build_news_url(state["is_primary"], state["triage_tab"], target_fid))

        def _reset_filters() -> None:
            state["query"] = ""
            state["starred_only"] = False
            starred_filter_btn.props("outline color=grey-5 icon=star_border", remove="unelevated")
            search_in.set_value("")
            if state["feed_id"] is not None:
                ui.navigate.to(_build_news_url(state["is_primary"], state["triage_tab"], None))
            else:
                _update_reset_btn()
                render_articles()

        def _set_query(q: str) -> None:
            state["query"] = q
            state["page"] = 0
            _update_reset_btn()
            render_articles()

        def render_articles(preserve_scroll: bool = False) -> None:
            reader_state.save_news_state(
                is_primary=state["is_primary"],
                triage_tab=state["triage_tab"],
                feed_id=state["feed_id"],
                query=state["query"],
                starred_only=state["starred_only"],
                page=state["page"],
            )
            _refresh_tab_counts()

            state["selected_ids"].clear()
            row_checkboxes.clear()
            row_elements.clear()
            _syncing_select_all["flag"] = True
            try:
                select_all_cb.set_value(False)
            finally:
                _syncing_select_all["flag"] = False

            ps = state["page_size"]
            total = count_articles(
                triage_status=state["triage_tab"],
                feed_id=state["feed_id"],
                is_primary_source=state["is_primary"],
                query=state["query"] or None,
                starred_only=state["starred_only"],
            )
            state["total_count"] = total
            max_page = max(0, (total - 1) // ps)
            if state["page"] > max_page:
                state["page"] = max_page
            offset = state["page"] * ps

            articles = list_articles(
                triage_status=state["triage_tab"],
                feed_id=state["feed_id"],
                is_primary_source=state["is_primary"],
                query=state["query"] or None,
                starred_only=state["starred_only"],
                include_full_text=False,
                limit=ps,
                offset=offset,
            )

            state["visible_ids"] = [a["id"] for a in articles]

            # Hide bulk toolbar when tab is empty (unless Undo is pending) and hide stray divider
            has_undo = bool(undo_stack)
            bulk_action_bar.set_visibility(total > 0 or has_undo)
            show_mark_all = total > 0 and state["triage_tab"] in ("inbox", "to_read")
            bulk_sep.set_visibility(has_undo or show_mark_all)

            # Update pagination controls
            if total == 0:
                pagination_bar.set_visibility(False)
            else:
                pagination_bar.set_visibility(True)
                start_idx = offset + 1
                end_idx = min(offset + len(articles), total)
                page_info_label.set_text(f"Showing {start_idx}–{end_idx} of {total}")
                prev_page_btn.set_text(f"Previous {ps}")
                next_page_btn.set_text(f"Next {ps}")
                if state["page"] > 0:
                    prev_page_btn.enable()
                else:
                    prev_page_btn.disable()
                if state["page"] < max_page:
                    next_page_btn.enable()
                else:
                    next_page_btn.disable()

            articles_container.clear()
            with articles_container:
                if not articles:
                    ui.label("No items in this view.").classes(
                        "text-base opacity-55 py-8 text-center w-full"
                    )
                else:
                    for art in articles:
                        is_selected_popup = state.get("popup_article_id") == art["id"]
                        is_starred = bool(art.get("is_starred"))
                        if is_selected_popup:
                            row_cls = "bg-sky-500/15 border-sky-500/60"
                        elif is_starred:
                            row_cls = "border-l-2 border-l-amber-400 bg-amber-500/10 border-amber-500/35 hover:bg-amber-500/15"
                        else:
                            row_cls = "border-gray-700/25 hover:bg-gray-500/10"
                        with ui.row().classes(
                            f"quiet-row w-full items-center justify-between gap-2.5 px-2.5 py-2 rounded-lg "
                            f"border {row_cls} flex-nowrap"
                        ) as art_row_el:
                            row_elements[art["id"]] = art_row_el
                            with ui.row().classes("items-center gap-2.5 flex-1 min-w-0 flex-nowrap"):
                                cb = ui.checkbox(
                                    value=False,
                                    on_change=lambda e, aid=art["id"]: _toggle_row(
                                        aid, bool(e.value)
                                    ),
                                ).props("dense")
                                row_checkboxes[art["id"]] = cb

                                with ui.row().classes("w-40 shrink-0 items-center overflow-hidden"):
                                    render_source_chip(
                                        art["feed_name"],
                                        url=art.get("url"),
                                        is_primary=bool(state["is_primary"]),
                                        logo_size=18,
                                        compact=True,
                                        on_click=lambda fid=art["feed_id"]: _toggle_paper_filter(fid),
                                    )

                                ui.label(format_short_date(art["published_at"])).classes(
                                    "text-xs font-mono opacity-55 shrink-0 w-12"
                                )

                                ui.label(art["title"]).props('tabindex="0" role="button"').classes(
                                    "kb-focusable news-article-trigger text-sm font-medium truncate flex-1 cursor-pointer hover:text-sky-400"
                                ).on(
                                    "click",
                                    lambda _, aid=art["id"]: _open_in_floating_popup(aid),
                                )

                            with ui.row().classes("row-actions items-center gap-0.5 shrink-0"):
                                ui.button(
                                    icon="star" if is_starred else "star_border",
                                    on_click=lambda aid=art["id"]: _toggle_star(aid),
                                ).props(
                                    f'flat round dense size=md color={"amber" if is_starred else "grey-5"} '
                                    f'title="{"Unstar" if is_starred else "Star / Highlight"}"'
                                )

                                ui.button(
                                    icon="tab",
                                    on_click=lambda aid=art["id"]: _open_in_new_reader_tab(aid),
                                ).props('flat round dense size=sm color=sky title="Open in New App Tab"')

                                if state["triage_tab"] != "inbox":
                                    ui.button(
                                        icon="mark_email_unread",
                                        on_click=lambda aid=art["id"]: _single_triage(aid, "inbox"),
                                    ).props('flat round dense size=sm color=sky title="Move to Unread"')

                                if state["triage_tab"] != "done":
                                    ui.button(
                                        icon="check_circle",
                                        on_click=lambda aid=art["id"]: _single_triage(aid, "done"),
                                    ).props('flat round dense size=sm color=positive title="Mark Read"')

                                if state["triage_tab"] != "to_read":
                                    ui.button(
                                        icon="bookmark_add",
                                        on_click=lambda aid=art["id"]: _single_triage(aid, "to_read"),
                                    ).props('flat round dense size=sm color=amber title="Move to To Read"')

                                if state["triage_tab"] != "archived":
                                    ui.button(
                                        icon="archive",
                                        on_click=lambda aid=art["id"]: _single_triage(aid, "archived"),
                                    ).props('flat round dense size=sm color=grey-5 title="Archive"')

                                ui.button(
                                    icon="note_add",
                                    on_click=lambda a=art: quick_capture.open(
                                        prefill={
                                            "title": a["title"],
                                            "source_url": a["url"],
                                            "linked_article_id": a["id"],
                                            "event_date": format_iso_date(
                                                a.get("published_at") or ""
                                            ),
                                            "feed_name": a.get("feed_name") or "",
                                            "summary": a.get("summary") or "",
                                        }
                                    ),
                                ).props('flat round dense size=sm color=secondary title="Add Note to Intel Log"')

            _update_selection_ui()
            if preserve_scroll:
                ui.run_javascript(
                    "(() => {"
                    "  const y = window._newsSavedScrollY || 0;"
                    "  const restore = () => window.scrollTo({ top: y, behavior: 'instant' });"
                    "  requestAnimationFrame(() => requestAnimationFrame(restore));"
                    "  setTimeout(restore, 50);"
                    "})();"
                )

        async def _sync() -> None:
            sync_btn.disable()
            sync_btn.set_text("Syncing…")
            try:
                res = await run_rss_sync_now()
                if res["ok"]:
                    ui.notify(
                        f"Synced {res['feeds_ok']} feeds · {res['inserted']} new articles.",
                        type="positive",
                    )
                else:
                    ui.notify("RSS sync offline/failed.", type="warning")
                render_articles()
            finally:
                sync_btn.set_text("Sync Feeds")
                sync_btn.enable()

        sync_btn.on_click(_sync)
        render_articles()
        if state.get("popup_article_id") is not None:
            _render_floating_popup()

        def _on_activate(section: int = 0, tab: str = "inbox", feed: str = "all") -> None:
            focus = reader_state.pop_news_focus()
            needs_refresh = reader_state.consume_dirty("/news")
            if focus:
                new_sec = int(focus.get("is_primary", 0))
                new_tab = focus.get("triage_status", "inbox")
                if new_sec != state["is_primary"]:
                    state["is_primary"] = new_sec
                    section_toggle.set_value(new_sec)
                    source_select.options = _feed_options_for_section(new_sec)
                    source_select.set_value("all")
                    source_select.update()
                    state["feed_id"] = None
                state["triage_tab"] = new_tab
                tabs_el.set_value(new_tab)
                state["page"] = 0
                needs_refresh = True
            else:
                # Apply explicit query-param filter changes (e.g. paper filter clicks / browser back)
                target_fid = None if (not feed or feed == "all") else int(feed)
                if target_fid != state["feed_id"] and (feed != "all" or state["feed_id"] is not None):
                    state["feed_id"] = target_fid
                    source_select.set_value("all" if target_fid is None else str(target_fid))
                    state["page"] = 0
                    _update_reset_btn()
                    needs_refresh = True
            if needs_refresh:
                render_articles()

        return _on_activate

    if register_route:
        ui.page("/news")(news_page)
    return news_page
