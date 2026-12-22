"""Dedicated X / Twitter Feed page (/x): Unread, To Read, Read, Archived, Starred + per-account Replies/Retweets controls."""

from datetime import datetime, timedelta, timezone
import re
from typing import Any, Optional

from nicegui import ui

from db.repository import (
    bulk_update_article_triage,
    count_articles,
    get_article_counts_by_triage,
    get_articles_triage_snapshot,
    get_setting,
    list_articles,
    list_x_post_authors,
    mark_all_articles_triage_with_snapshot,
    restore_articles_triage,
    toggle_article_star,
    update_article_triage,
)
from services.scheduler import run_x_sync_now
from services.x_client import (
    build_batched_search_queries,
    load_x_accounts,
    parse_tracked_handles,
    save_x_accounts,
)
from ui.components.article_reader import ArticleReaderModal, format_iso_date
from ui.components.reader_state import reader_state
from ui.layout import build_layout


_LINKED_ARTICLE_RE = re.compile(r"🔗\s*\*\*Linked Article:\*\*\s*\[([^\]]+)\]\((https?://[^)\s]+)\)")
_REPLY_LINK_RE = re.compile(r"↩\s*\*Replying to \[([^\]]+)\]\((https?://[^)\s]+)\)\*")
_QUOTE_LINK_RE = re.compile(r">\s*\*\*Quoted \[([^\]]+)\]\((https?://[^)\s]+)\):\*\*")


def _format_exact_time(iso_str: str) -> tuple[str, str]:
    """Always show exact local clock time (e.g. 'Today 14:32', 'Yesterday 09:15', 'Dec 16 · 18:40')."""
    try:
        dt_local = datetime.fromisoformat(iso_str.replace("Z", "+00:00")).astimezone()
        now_local = datetime.now().astimezone()
        full = dt_local.strftime("%Y-%m-%d %H:%M:%S %Z")
        if dt_local.date() == now_local.date():
            return dt_local.strftime("Today %H:%M"), full
        if dt_local.date() == now_local.date() - timedelta(days=1):
            return dt_local.strftime("Yesterday %H:%M"), full
        return dt_local.strftime("%b %d · %H:%M"), full
    except Exception:
        s = (iso_str or "")[:16]
        return s, s


def _extract_tweet_links(full_text: str) -> dict[str, tuple[str, str]]:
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


def register_x_feed_page(register_route: bool = True) -> Any:
    def x_feed_page(tab: str = "inbox", quick_capture: Optional[Any] = None) -> None:
        if quick_capture is None:
            quick_capture = build_layout(page_title="X Feed", active_route="/x")
        reader_modal = ArticleReaderModal(quick_capture=quick_capture)

        valid_tabs = {"inbox", "to_read", "done", "archived", "starred"}
        initial_tab = tab if tab in valid_tabs else "inbox"

        state: dict[str, Any] = {
            "triage": initial_tab,   # inbox | to_read | done | archived | starred
            "author": None,          # e.g. "@SpaceX" or None
            "query": "",
            "view_mode": "cards",    # cards | table
            "page_size": 25,
            "page_offset": 0,
            "selected_ids": set(),
            "last_undo": None,       # {"label": str, "snapshot": list[tuple[int, str]]}
        }

        # ------------------------------------------------------------------
        # Per-Account Manager Dialog (Replies & Retweets toggles per account)
        # ------------------------------------------------------------------
        with (
            ui.dialog().props("transition-show=none transition-hide=none") as accounts_dialog,
            ui.card().classes("w-full max-w-2xl p-5 gap-3"),
        ):
            with ui.row().classes("w-full items-center justify-between"):
                with ui.row().classes("items-center gap-2"):
                    ui.icon("manage_accounts", size="22px").classes("text-sky-400")
                    ui.label("Tracked X Accounts").classes("text-lg font-bold")
                ui.button(icon="close", on_click=accounts_dialog.close).props("flat round dense")

            ui.label(
                "Replies and retweets are OFF by default to keep TwitterAPI.io credit usage minimal. "
                "Toggle them on only for specific accounts where you want replies or retweets."
            ).classes("text-xs opacity-70")

            with ui.row().classes("w-full items-center gap-2"):
                add_handle_inp = ui.input(
                    label="Add @handle(s)",
                    placeholder="e.g. SpaceX, RocketLab, SciGuySpace (comma or newline separated)",
                ).props("outlined dense clearable").classes("flex-1")
                add_handle_btn = ui.button("Add", icon="add").props(
                    "color=primary unelevated dense no-caps"
                )

            acc_filter_state: dict[str, str] = {"query": "", "status": "all"}
            with ui.row().classes("w-full items-center gap-2 flex-wrap"):
                acc_search_inp = ui.input(
                    placeholder="Search connected @accounts…",
                    on_change=lambda e: (
                        acc_filter_state.update({"query": (e.value or "").strip().lower()}),
                        _render_accounts_dialog(),
                    ),
                ).props("outlined dense clearable debounce=100").classes("flex-1 min-w-[200px]")
                with acc_search_inp.add_slot("prepend"):
                    ui.icon("search", size="18px").classes("opacity-60")

                ui.toggle(
                    {"all": "All", "active": "Active", "suspended": "Suspended"},
                    value="all",
                    on_change=lambda e: (
                        acc_filter_state.update({"status": e.value or "all"}),
                        _render_accounts_dialog(),
                    ),
                ).props("unelevated dense no-caps toggle-color=primary text-color=grey-4").classes(
                    "segmented-pill"
                )

            accounts_list_box = ui.column().classes(
                "x-accounts-scroll-box w-full max-h-[46vh] overflow-y-auto gap-1.5 border border-gray-700/40 rounded-lg p-2.5"
            )
            ui.add_head_html(
                """
                <script>
                  if (!window._xAccScrollBound) {
                    window._xAccScrollBound = true;
                    window._xAccScrollTop = 0;
                    document.addEventListener('pointerdown', (e) => {
                      const box = e.target && e.target.closest ? e.target.closest('.x-accounts-scroll-box') : null;
                      if (box) window._xAccScrollTop = box.scrollTop;
                    }, true);
                  }
                </script>
                """
            )
            batch_cost_lbl = ui.label("").classes("text-xs opacity-70 font-mono")

            def _render_accounts_dialog(preserve_scroll: bool = False) -> None:
                accs = load_x_accounts()
                q_acc = acc_filter_state["query"].lstrip("@")
                st_f = acc_filter_state["status"]
                filtered_accs = [
                    a
                    for a in accs
                    if (not q_acc or q_acc in a["handle"].lower())
                    and (
                        st_f == "all"
                        or (st_f == "active" and a.get("enabled", True))
                        or (st_f == "suspended" and not a.get("enabled", True))
                    )
                ]
                accounts_list_box.clear()
                with accounts_list_box:
                    if not accs:
                        ui.label("No X accounts tracked yet. Add handles above.").classes(
                            "text-sm opacity-60 py-6 text-center w-full"
                        )
                    elif not filtered_accs:
                        ui.label("No connected accounts match your search/filter.").classes(
                            "text-sm opacity-60 py-6 text-center w-full"
                        )
                    else:
                        with ui.row().classes(
                            "w-full items-center px-2 py-1 text-[11px] font-bold uppercase tracking-wider opacity-60 border-b border-gray-700/50"
                        ):
                            ui.label(f"Account ({len(filtered_accs)}/{len(accs)})").classes("flex-1")
                            ui.label("Replies").classes("w-16 text-center")
                            ui.label("Retweets").classes("w-20 text-center")
                            ui.label("Following").classes("w-24 text-center")
                            ui.label("").classes("w-9")

                        for acc in filtered_accs:
                            h = acc["handle"]
                            is_active = bool(acc.get("enabled", True))

                            def _toggle_flag(field: str, val: bool, handle_name: str = h) -> None:
                                cur_accs = load_x_accounts()
                                for item in cur_accs:
                                    if item["handle"].lower() == handle_name.lower():
                                        item[field] = bool(val)
                                        break
                                save_x_accounts(cur_accs)
                                _update_batch_summary()
                                if field == "enabled":
                                    _render_accounts_dialog(preserve_scroll=True)
                                    render_all()

                            def _delete_acc(handle_name: str = h) -> None:
                                cur_accs = [
                                    a for a in load_x_accounts()
                                    if a["handle"].lower() != handle_name.lower()
                                ]
                                save_x_accounts(cur_accs)
                                _render_accounts_dialog(preserve_scroll=True)
                                render_all()

                            row_cls = (
                                "w-full items-center px-2 py-1 rounded hover:bg-white/5"
                                if is_active
                                else "w-full items-center px-2 py-1 rounded bg-amber-500/[0.06] opacity-75 hover:opacity-100"
                            )
                            with ui.row().classes(row_cls):
                                with ui.row().classes("flex-1 items-center gap-2 min-w-0"):
                                    ui.label(f"@{h}").classes(
                                        "text-sm font-semibold truncate "
                                        + ("text-sky-300" if is_active else "text-gray-400 line-through")
                                    )
                                    if not is_active:
                                        ui.badge("Suspended", color="amber-9").classes("text-[10px] px-1.5")
                                with ui.row().classes("w-16 justify-center"):
                                    ui.checkbox(
                                        value=bool(acc.get("include_replies", False)),
                                        on_change=lambda e, fn=_toggle_flag: fn("include_replies", e.value),
                                    ).props("dense size=sm").set_enabled(is_active)
                                with ui.row().classes("w-20 justify-center"):
                                    ui.checkbox(
                                        value=bool(acc.get("include_retweets", False)),
                                        on_change=lambda e, fn=_toggle_flag: fn("include_retweets", e.value),
                                    ).props("dense size=sm").set_enabled(is_active)
                                with ui.row().classes("w-24 justify-center"):
                                    ui.button(
                                        "Suspend" if is_active else "Resume",
                                        icon="pause_circle" if is_active else "play_circle",
                                        on_click=lambda fn=_toggle_flag, cur=is_active: fn("enabled", not cur),
                                    ).props(
                                        f"flat dense no-caps size=xs color={'amber' if is_active else 'positive'}"
                                    )
                                ui.button(
                                    icon="delete",
                                    on_click=_delete_acc,
                                ).props('flat round dense size=xs color=negative title="Remove account"')

                _update_batch_summary()
                if preserve_scroll:
                    ui.run_javascript(
                        """
                        requestAnimationFrame(() => {
                          requestAnimationFrame(() => {
                            const box = document.querySelector('.x-accounts-scroll-box');
                            if (box && typeof window._xAccScrollTop === 'number') {
                              box.scrollTop = window._xAccScrollTop;
                            }
                          });
                        });
                        """
                    )

            def _update_batch_summary() -> None:
                accs = load_x_accounts()
                enabled_n = sum(1 for a in accs if a.get("enabled", True))
                suspended_n = len(accs) - enabled_n
                susp_txt = f" ({suspended_n} suspended)" if suspended_n else ""
                if enabled_n == 0:
                    batch_cost_lbl.set_text(f"0 active accounts{susp_txt} · 0 API calls per sync")
                    return
                queries = build_batched_search_queries(accs, datetime.now(timezone.utc))
                min_credits = len(queries) * 15
                min_usd = min_credits / 100_000.0
                batch_cost_lbl.set_text(
                    f"{enabled_n} active account{'s' if enabled_n != 1 else ''}{susp_txt} → "
                    f"{len(queries)} batched API call{'s' if len(queries) != 1 else ''}/sync "
                    f"(min {min_credits} credits = ${min_usd:.4f} if 0 new tweets)"
                )

            def _handle_add_handles() -> None:
                raw = add_handle_inp.value or ""
                new_handles = parse_tracked_handles(raw)
                if not new_handles:
                    ui.notify("Enter at least one @handle.", type="warning")
                    return
                cur = load_x_accounts()
                existing_low = {a["handle"].lower() for a in cur}
                added = 0
                for h in new_handles:
                    if h.lower() not in existing_low:
                        cur.append(
                            {
                                "handle": h,
                                "include_replies": False,
                                "include_retweets": False,
                                "enabled": True,
                            }
                        )
                        existing_low.add(h.lower())
                        added += 1
                save_x_accounts(cur)
                add_handle_inp.set_value("")
                _render_accounts_dialog()
                render_all()
                if added:
                    ui.notify(f"Added {added} X account{'s' if added != 1 else ''}.", type="positive")
                else:
                    ui.notify("Those handle(s) are already tracked.", type="info")

            add_handle_btn.on_click(_handle_add_handles)
            add_handle_inp.on("keydown.enter", lambda _: _handle_add_handles())

            with ui.row().classes("w-full justify-end pt-1"):
                ui.button("Done", on_click=accounts_dialog.close).props("color=primary unelevated no-caps")

        ui.on("popup_ctrl_w_close", lambda _: accounts_dialog.close() if accounts_dialog.value else None)

        # ------------------------------------------------------------------
        # Main Page Layout
        # ------------------------------------------------------------------
        with ui.column().classes("w-full max-w-[1600px] mx-auto p-4 gap-3"):
            # Header bar
            with ui.card().classes("w-full p-3.5"):
                with ui.row().classes("w-full items-center justify-between flex-wrap gap-3"):
                    with ui.row().classes("items-center gap-2.5 flex-wrap"):
                        ui.icon("alternate_email", size="24px").classes("text-sky-400")
                        ui.label("X Feed").classes("text-lg font-bold")
                        accounts_count_badge = ui.badge("0 accounts", color="grey-8").classes(
                            "text-xs font-mono"
                        )
                        credits_badge = ui.badge("0 credits", color="teal").classes(
                            "text-xs font-mono"
                        )

                    with ui.row().classes("items-center gap-2 flex-wrap"):
                        ui.button(
                            "Manage Accounts",
                            icon="manage_accounts",
                            on_click=lambda: (_render_accounts_dialog(), accounts_dialog.open()),
                        ).props("outline dense no-caps color=grey-3").classes("px-2.5")
                        sync_btn = ui.button("Sync X", icon="sync").props(
                            "color=primary unelevated dense no-caps"
                        ).classes("px-3")

            # Triage tabs + filters + bulk controls (clean compact layout)
            with ui.card().classes("w-full p-3 gap-2"):
                with ui.row().classes("w-full items-center justify-between flex-wrap gap-2"):
                    triage_bar = ui.row().classes("segmented-pill items-center gap-0.5 flex-wrap")

                    with ui.row().classes("items-center gap-2 flex-wrap"):
                        search_inp = ui.input(
                            placeholder="Search posts or @handles…",
                            on_change=lambda e: (
                                state.update({"query": e.value or "", "page_offset": 0}),
                                render_posts(),
                            ),
                        ).props("outlined dense clearable debounce=150").classes("w-48")

                        author_select = ui.select(
                            options={"all": "All Accounts"},
                            value="all",
                            with_input=True,
                            label="Account",
                            on_change=lambda e: (
                                state.update(
                                    {
                                        "author": None if (e.value in (None, "all")) else e.value,
                                        "page_offset": 0,
                                    }
                                ),
                                render_posts(),
                            ),
                        ).props("outlined dense options-dense input-debounce=0").classes("w-48")

                        reset_filter_btn = ui.button(
                            "Reset",
                            icon="filter_alt_off",
                            on_click=lambda: _reset_filters(),
                        ).props("flat dense no-caps size=sm color=amber")
                        reset_filter_btn.set_visibility(False)

                        with ui.row().classes("segmented-pill items-center"):
                            cards_btn = ui.button(
                                icon="view_agenda",
                                on_click=lambda: (state.update({"view_mode": "cards"}), render_posts()),
                            ).props('flat dense size=sm title="Cards View"')
                            table_btn = ui.button(
                                icon="table_rows",
                                on_click=lambda: (state.update({"view_mode": "table"}), render_posts()),
                            ).props('flat dense size=sm title="Table View"')

                # Bulk actions + Undo bar
                bulk_bar = ui.row().classes("w-full items-center justify-between flex-wrap gap-2 pt-1 border-t border-white/10")

            # Posts container + pagination
            posts_container = ui.column().classes("w-full gap-2")
            pagination_bar = ui.row().classes("w-full items-center justify-between pt-1")

        def _reset_filters() -> None:
            state["author"] = None
            state["query"] = ""
            state["page_offset"] = 0
            search_inp.set_value("")
            author_select.set_value("all")
            render_posts()

        def _do_undo() -> None:
            u = state.get("last_undo")
            if not u or not u.get("snapshot"):
                return
            restore_articles_triage(u["snapshot"])
            lbl = u["label"]
            state["last_undo"] = None
            render_all()
            ui.notify(f"Undid: {lbl}", type="info")

        def _single_triage(post_id: int, target_status: str, label: str) -> None:
            snap = get_articles_triage_snapshot([post_id])
            update_article_triage(post_id, target_status)
            state["selected_ids"].discard(post_id)
            state["last_undo"] = {"label": label, "snapshot": snap}
            reader_state.mark_dirty("/")
            reader_state.notify_badges_changed()
            if target_status != state["triage"] and state["triage"] != "starred":
                el = post_row_elements.pop(int(post_id), None)
                if int(post_id) in current_page_ids:
                    current_page_ids.remove(int(post_id))
                if el is not None and current_page_ids:
                    try:
                        el.delete()
                        _render_triage_tabs()
                        _render_bulk_bar()
                        return
                    except Exception:
                        pass
            render_all()

        def _bulk_triage_selected(target_status: str, label: str) -> None:
            ids = list(state["selected_ids"])
            if not ids:
                return
            snap = get_articles_triage_snapshot(ids)
            bulk_update_article_triage(ids, target_status)
            state["selected_ids"].clear()
            state["last_undo"] = {"label": f"{label} ({len(ids)})", "snapshot": snap}
            reader_state.mark_dirty("/")
            reader_state.notify_badges_changed()
            render_all()

        def _mark_all_in_tab(to_status: str, label: str) -> None:
            cur_t = state["triage"]
            if cur_t not in ("inbox", "to_read", "done", "archived"):
                return
            snap = mark_all_articles_triage_with_snapshot(
                from_status=cur_t,
                to_status=to_status,
                source_kind="x_post",
                author=state["author"],
            )
            if not snap:
                return
            state["selected_ids"].clear()
            state["last_undo"] = {"label": f"{label} ({len(snap)})", "snapshot": snap}
            reader_state.mark_dirty("/")
            reader_state.notify_badges_changed()
            render_all()
            ui.notify(f"{label}: {len(snap)} posts.", type="info")

        def _render_triage_tabs() -> None:
            counts = get_article_counts_by_triage(source_kind="x_post")
            starred_cnt = count_articles(triage_status=None, source_kind="x_post", starred_only=True)
            tabs = [
                ("inbox", f"Unread ({counts['inbox']})", "mark_email_unread"),
                ("to_read", f"To Read ({counts['to_read']})", "bookmark"),
                ("done", f"Read ({counts['done']})", "done_all"),
                ("archived", f"Archived ({counts['archived']})", "inventory_2"),
                ("starred", f"Starred ({starred_cnt})", "star"),
            ]
            triage_bar.clear()
            with triage_bar:
                for key, lbl, ic in tabs:
                    active = state["triage"] == key
                    ui.button(
                        lbl,
                        icon=ic,
                        on_click=lambda k=key: (
                            state.update({"triage": k, "page_offset": 0, "selected_ids": set()}),
                            render_all(),
                        ),
                    ).props(
                        f"{'unelevated color=primary' if active else 'flat color=grey-4'} dense no-caps size=sm"
                    ).classes("px-2.5 rounded-lg")

        def _render_post_card(post: dict[str, Any], all_posts: list[dict[str, Any]], idx: int) -> None:
            pid = post["id"]
            is_starred = bool(post.get("is_starred"))
            is_sel = pid in state["selected_ids"]
            author_handle = post.get("author") or "@x"
            t_short, t_full = _format_exact_time(post.get("published_at") or "")
            links = _extract_tweet_links(post.get("full_text") or "")

            border_cls = (
                "border-l-2 border-l-amber-400 border-amber-400/45 bg-amber-500/[0.06]"
                if is_starred
                else "border-gray-700/45"
            )
            with ui.card().classes(f"w-full p-3.5 gap-2 border {border_cls} hover:border-sky-400/50 transition-colors") as card_el:
                post_row_elements[int(pid)] = card_el
                with ui.row().classes("w-full items-start justify-between gap-2 flex-nowrap"):
                    with ui.row().classes("items-center gap-2 flex-wrap"):
                        ui.checkbox(
                            value=is_sel,
                            on_change=lambda e, i=pid: (
                                state["selected_ids"].add(i) if e.value else state["selected_ids"].discard(i),
                                _render_bulk_bar(),
                            ),
                        ).props("dense size=sm")
                        ui.badge(author_handle, color="sky").classes(
                            "text-xs font-semibold cursor-pointer px-2 py-0.5"
                        ).on(
                            "click",
                            lambda _, a=author_handle: (
                                state.update({"author": a, "page_offset": 0}),
                                author_select.set_value(a),
                                render_posts(),
                            ),
                        )
                        ui.label(t_short).classes(
                            "text-xs opacity-65 font-mono"
                        ).props(f'title="{t_full}"')

                    with ui.row().classes("items-center gap-0.5 shrink-0"):
                        ui.button(
                            icon="star" if is_starred else "star_border",
                            on_click=lambda i=pid: (toggle_article_star(i), render_all()),
                        ).props(
                            f'flat round dense size=md color={"amber" if is_starred else "grey-5"} '
                            f'title="{"Unstar" if is_starred else "Star"}"'
                        )
                        if post.get("triage_status") != "inbox":
                            ui.button(
                                icon="mark_email_unread",
                                on_click=lambda i=pid: _single_triage(i, "inbox", "Moved to Unread"),
                            ).props('flat round dense size=sm color=sky title="Move to Unread"')
                        if post.get("triage_status") != "done":
                            ui.button(
                                icon="check",
                                on_click=lambda i=pid: _single_triage(i, "done", "Marked Read"),
                            ).props('flat round dense size=sm color=positive title="Mark Read"')
                        if post.get("triage_status") != "to_read":
                            ui.button(
                                icon="bookmark_add",
                                on_click=lambda i=pid: _single_triage(i, "to_read", "Saved to To Read"),
                            ).props('flat round dense size=sm color=amber title="To Read"')
                        if post.get("triage_status") != "archived":
                            ui.button(
                                icon="archive",
                                on_click=lambda i=pid: _single_triage(i, "archived", "Archived"),
                            ).props('flat round dense size=sm color=grey-4 title="Archive"')
                        ui.button(
                            icon="note_add",
                            on_click=lambda p=post: quick_capture.open(
                                prefill={
                                    "title": f"{p.get('author') or 'X'}: {(p.get('title') or '')[:90]}",
                                    "source_url": p.get("url") or "",
                                    "linked_article_id": p["id"],
                                    "event_date": format_iso_date(p.get("published_at") or ""),
                                    "feed_name": p.get("author") or "X",
                                    "summary": p.get("summary") or "",
                                }
                            ),
                        ).props('flat round dense size=sm color=secondary title="Add Note to Intel Log"')
                        if post.get("url"):
                            ui.button(
                                icon="open_in_new",
                                on_click=lambda u=post["url"]: ui.navigate.to(u, new_tab=True),
                            ).props('flat round dense size=sm color=grey-4 title="Open on X"')

                ui.label(post.get("summary") or post.get("title") or "").props(
                    'tabindex="0" role="button"'
                ).classes(
                    "kb-focusable text-sm leading-relaxed cursor-pointer hover:text-sky-300 pl-7 whitespace-pre-wrap"
                ).on("click", lambda _, p=post, lst=all_posts, i=idx: reader_modal.open(p, render_all, items=lst, index=i))

                if links:
                    with ui.row().classes("items-center gap-2 flex-wrap pl-7 pt-0.5"):
                        if "reply" in links:
                            r_lbl, r_url = links["reply"]
                            ui.button(
                                f"↩ Replying to {r_lbl}",
                                on_click=lambda u=r_url: ui.navigate.to(u, new_tab=True),
                            ).props("outline dense no-caps size=xs color=grey-4")
                        if "quote" in links:
                            q_lbl, q_url = links["quote"]
                            ui.button(
                                f"❝ Quoted {q_lbl}",
                                on_click=lambda u=q_url: ui.navigate.to(u, new_tab=True),
                            ).props("outline dense no-caps size=xs color=sky")
                        if "article" in links:
                            a_lbl, a_url = links["article"]
                            ui.button(
                                f"🔗 {a_lbl[:72]}{'…' if len(a_lbl) > 72 else ''}",
                                on_click=lambda u=a_url: ui.navigate.to(u, new_tab=True),
                            ).props("outline dense no-caps size=xs color=teal")

        def _render_post_table_row(post: dict[str, Any], all_posts: list[dict[str, Any]], idx: int) -> None:
            pid = post["id"]
            is_starred = bool(post.get("is_starred"))
            is_sel = pid in state["selected_ids"]
            author_handle = post.get("author") or "@x"
            t_short, t_full = _format_exact_time(post.get("published_at") or "")

            hl = "bg-amber-500/10 border-l-2 border-l-amber-400" if is_starred else "hover:bg-white/5"
            with ui.row().classes(
                f"quiet-row w-full items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg {hl} flex-nowrap"
            ) as row_el:
                post_row_elements[int(pid)] = row_el
                with ui.row().classes("items-center gap-2 flex-1 min-w-0 flex-nowrap"):
                    ui.checkbox(
                        value=is_sel,
                        on_change=lambda e, i=pid: (
                            state["selected_ids"].add(i) if e.value else state["selected_ids"].discard(i),
                            _render_bulk_bar(),
                        ),
                    ).props("dense size=sm")
                    ui.label(author_handle).classes(
                        "w-32 text-xs font-semibold text-sky-400 truncate shrink-0 cursor-pointer"
                    ).on(
                        "click",
                        lambda _, a=author_handle: (
                            state.update({"author": a, "page_offset": 0}),
                            author_select.set_value(a),
                            render_posts(),
                        ),
                    )
                    ui.label(t_short).classes(
                        "w-32 text-xs opacity-60 font-mono shrink-0"
                    ).props(f'title="{t_full}"')
                    ui.label(post.get("title") or "").props('tabindex="0" role="button"').classes(
                        "kb-focusable text-sm truncate flex-1 cursor-pointer hover:text-sky-300"
                    ).on("click", lambda _, p=post, lst=all_posts, i=idx: reader_modal.open(p, render_all, items=lst, index=i))

                with ui.row().classes("row-actions items-center gap-0.5 shrink-0"):
                    ui.button(
                        icon="star" if is_starred else "star_border",
                        on_click=lambda i=pid: (toggle_article_star(i), render_all()),
                    ).props(f'flat round dense size=md color={"amber" if is_starred else "grey-5"}')
                    if post.get("triage_status") != "done":
                        ui.button(
                            icon="check",
                            on_click=lambda i=pid: _single_triage(i, "done", "Marked Read"),
                        ).props('flat round dense size=sm color=positive title="Mark Read"')
                    if post.get("triage_status") != "to_read":
                        ui.button(
                            icon="bookmark_add",
                            on_click=lambda i=pid: _single_triage(i, "to_read", "To Read"),
                        ).props('flat round dense size=sm color=amber title="To Read"')
                    if post.get("triage_status") != "archived":
                        ui.button(
                            icon="archive",
                            on_click=lambda i=pid: _single_triage(i, "archived", "Archived"),
                        ).props('flat round dense size=sm color=grey-4 title="Archive"')

        current_page_ids: list[int] = []
        post_row_elements: dict[int, Any] = {}

        def _render_bulk_bar() -> None:
            bulk_bar.clear()
            sel_n = len(state["selected_ids"])
            has_posts = len(current_page_ids) > 0
            has_undo = bool(state.get("last_undo"))
            bulk_bar.set_visibility(has_posts or has_undo)
            if not has_posts and not has_undo:
                return
            with bulk_bar:
                with ui.row().classes("items-center gap-2 flex-wrap"):
                    all_selected = bool(current_page_ids) and all(
                        i in state["selected_ids"] for i in current_page_ids
                    )
                    ui.checkbox(
                        f"Select All ({len(current_page_ids)})",
                        value=all_selected,
                        on_change=lambda e: (
                            state["selected_ids"].update(current_page_ids)
                            if e.value
                            else state["selected_ids"].difference_update(current_page_ids),
                            render_posts(),
                        ),
                    ).props("dense size=sm").classes("text-xs")

                    if sel_n > 0:
                        ui.label(f"{sel_n} selected").classes("text-xs font-semibold text-sky-400")
                        ui.button(
                            "Mark Read",
                            icon="check",
                            on_click=lambda: _bulk_triage_selected("done", "Marked Read"),
                        ).props("flat dense no-caps size=sm color=positive")
                        ui.button(
                            "To Read",
                            icon="bookmark_add",
                            on_click=lambda: _bulk_triage_selected("to_read", "Moved to To Read"),
                        ).props("flat dense no-caps size=sm color=amber")
                        ui.button(
                            "Archive",
                            icon="archive",
                            on_click=lambda: _bulk_triage_selected("archived", "Archived"),
                        ).props("flat dense no-caps size=sm color=grey-4")
                        if state["triage"] != "inbox":
                            ui.button(
                                "Unread",
                                icon="mark_email_unread",
                                on_click=lambda: _bulk_triage_selected("inbox", "Moved to Unread"),
                            ).props("flat dense no-caps size=sm color=sky")

                with ui.row().classes("items-center gap-2"):
                    if state["triage"] == "inbox":
                        ui.button(
                            "Mark All Read",
                            icon="done_all",
                            on_click=lambda: _mark_all_in_tab("done", "Marked All Read"),
                        ).props("outline dense no-caps size=sm color=positive")
                    if state.get("last_undo"):
                        ui.button(
                            f"Undo ({state['last_undo']['label']})",
                            icon="undo",
                            on_click=_do_undo,
                        ).props("outline dense no-caps size=sm color=amber")

        def render_posts() -> None:
            if state["view_mode"] == "cards":
                cards_btn.props("color=primary unelevated", remove="flat")
                table_btn.props("flat color=grey-4", remove="unelevated color=primary")
            else:
                table_btn.props("color=primary unelevated", remove="flat")
                cards_btn.props("flat color=grey-4", remove="unelevated color=primary")
            reset_filter_btn.set_visibility(bool(state["author"] or state["query"]))

            is_star_tab = state["triage"] == "starred"
            t_status = None if is_star_tab else state["triage"]
            total = count_articles(
                triage_status=t_status,
                source_kind="x_post",
                author=state["author"],
                query=state["query"],
                starred_only=is_star_tab,
            )
            posts = list_articles(
                triage_status=t_status,
                source_kind="x_post",
                author=state["author"],
                query=state["query"],
                starred_only=is_star_tab,
                limit=state["page_size"],
                offset=state["page_offset"],
            )
            current_page_ids.clear()
            current_page_ids.extend(p["id"] for p in posts)
            _render_bulk_bar()

            posts_container.clear()
            with posts_container:
                if not posts:
                    accs = load_x_accounts()
                    with ui.card().classes("w-full p-10 items-center text-center gap-2.5"):
                        ui.icon("alternate_email", size="36px").classes("text-sky-400 opacity-70")
                        if not accs:
                            ui.label("No X accounts tracked yet").classes("text-base font-semibold")
                            ui.label(
                                "Click 'Manage Accounts' to add handles and configure per-account Replies / Retweets."
                            ).classes("text-xs opacity-65")
                            ui.button(
                                "Manage Accounts",
                                icon="manage_accounts",
                                on_click=lambda: (_render_accounts_dialog(), accounts_dialog.open()),
                            ).props("color=primary unelevated dense no-caps")
                        else:
                            ui.label("No posts match this view.").classes("text-base font-semibold")
                            ui.label("Click 'Sync X' above to fetch new posts since your last check.").classes(
                                "text-xs opacity-65"
                            )
                else:
                    if state["view_mode"] == "table":
                        with ui.card().classes("w-full p-2 gap-0.5"):
                            for idx_p, p in enumerate(posts):
                                _render_post_table_row(p, posts, idx_p)
                    else:
                        for idx_p, p in enumerate(posts):
                            _render_post_card(p, posts, idx_p)

            pagination_bar.clear()
            if total > 0:
                start_i = state["page_offset"] + 1
                end_i = min(total, state["page_offset"] + len(posts))
                with pagination_bar:
                    ui.label(f"Showing {start_i}–{end_i} of {total}").classes("text-xs opacity-65")
                    with ui.row().classes("items-center gap-2"):
                        ui.select(
                            {25: "25 / page", 50: "50 / page", 100: "100 / page"},
                            value=state["page_size"],
                            on_change=lambda e: (
                                state.update({"page_size": int(e.value or 25), "page_offset": 0}),
                                render_posts(),
                            ),
                        ).props("outlined dense options-dense").classes("w-28")
                        ui.button(
                            "Prev",
                            icon="chevron_left",
                            on_click=lambda: (
                                state.update({"page_offset": max(0, state["page_offset"] - state["page_size"])}),
                                render_posts(),
                            ),
                        ).props("outline dense no-caps size=sm").set_enabled(state["page_offset"] > 0)
                        ui.button(
                            "Next",
                            icon="chevron_right",
                            on_click=lambda: (
                                state.update({"page_offset": state["page_offset"] + state["page_size"]}),
                                render_posts(),
                            ),
                        ).props("outline dense no-caps size=sm").set_enabled(end_i < total)

        def render_all() -> None:
            accs = load_x_accounts()
            enabled_n = sum(1 for a in accs if a.get("enabled", True))
            accounts_count_badge.set_text(
                f"{enabled_n} account{'s' if enabled_n != 1 else ''}"
            )
            creds = int(get_setting("x_api_credits_spent", "0") or 0)
            usd = creds / 100_000.0
            credits_badge.set_text(f"{creds:,} credits (${usd:.3f})")

            # Refresh account filter dropdown
            authors_in_db = list_x_post_authors()
            tracked_at = [f"@{a['handle']}" for a in accs]
            all_authors = list(dict.fromkeys(authors_in_db + tracked_at))
            author_select.options = {"all": "All Accounts", **{a: a for a in all_authors}}
            author_select.update()

            _render_triage_tabs()
            render_posts()

        async def _sync_x() -> None:
            sync_btn.disable()
            sync_btn.set_text("Syncing…")
            try:
                res = await run_x_sync_now()
                if res.get("ok"):
                    ui.notify(
                        f"Synced X: {res.get('inserted', 0)} new posts "
                        f"({res.get('calls', 0)} call(s), {res.get('credits_used', 0)} credits).",
                        type="positive",
                    )
                else:
                    ui.notify(res.get("error") or "X sync skipped.", type="warning")
                render_all()
            finally:
                sync_btn.set_text("Sync X")
                sync_btn.enable()

        sync_btn.on_click(_sync_x)
        render_all()

        def _on_activate(tab: str = "inbox") -> None:
            needs_refresh = reader_state.consume_dirty("/x")
            if tab in valid_tabs and tab != state["triage"] and tab != "inbox":
                state["triage"] = tab
                state["page_offset"] = 0
                needs_refresh = True
            if needs_refresh:
                render_all()

        return _on_activate

    if register_route:
        ui.page("/x")(x_feed_page)
    return x_feed_page
