"""Intel Log (Intel Files) page: clean FTS5 search, Cards & Table view, file viewer, and Undo Delete."""

from datetime import date
from typing import Any

from nicegui import ui

from db.repository import create_note, delete_note, get_note, search_intel_log
from ui.components.reader_state import reader_state
from ui.layout import build_layout


def register_intel_log_page(register_route: bool = True) -> Any:
    def intel_log_page(quick_capture: Optional[Any] = None) -> None:
        filters: dict[str, Any] = {
            "query": "",
            "view_mode": "cards",  # "cards" or "table"
            "sort_desc": False,
            "page": 0,
            "page_size": 25,
            "total": 0,
        }
        deleted_stack: list[dict[str, Any]] = []

        timeline_container: Any = None
        count_label: Any = None
        undo_delete_btn: Any = None
        pagination_bar: Any = None
        page_info_lbl: Any = None
        prev_btn: Any = None
        next_btn: Any = None

        def _refresh_undo_btn() -> None:
            if undo_delete_btn is None:
                return
            if deleted_stack:
                last = deleted_stack[-1]
                short_t = (last.get("title") or "File")[:28]
                undo_delete_btn.set_text(f'Undo Delete "{short_t}"')
                undo_delete_btn.set_visibility(True)
            else:
                undo_delete_btn.set_visibility(False)

        def _undo_delete() -> None:
            if not deleted_stack:
                return
            snap = deleted_stack.pop()
            create_note(
                title=snap["title"],
                body=snap["body"],
                event_date=snap.get("event_date") or date.today().isoformat(),
                category=snap.get("category") or "General",
                source_url=snap.get("source_url"),
                access_tier=snap.get("access_tier") or "Public",
                linked_article_id=snap.get("linked_article_id"),
                entity_ids=[],
            )
            _refresh_undo_btn()
            render_timeline()
            ui.notify(f'Restored "{snap["title"]}".', type="positive")

        # File Viewer Popup (used when clicking a title in Cards or Table View)
        with (
            ui.dialog().props("transition-show=none transition-hide=none") as file_viewer_dialog,
            ui.card().classes("w-[90vw] max-w-4xl p-5 gap-3"),
        ):
            file_viewer_body = ui.column().classes("w-full gap-3")
        ui.on("popup_ctrl_w_close", lambda _: file_viewer_dialog.close() if file_viewer_dialog.value else None)

        def _open_file_viewer(note_id: int) -> None:
            note = get_note(note_id)
            if not note:
                return
            file_viewer_body.clear()
            with file_viewer_body:
                with ui.row().classes("w-full items-center justify-between gap-2 flex-wrap"):
                    ui.label(note["title"]).classes("text-xl font-bold leading-snug flex-1 min-w-0")
                    with ui.row().classes("items-center gap-1.5 shrink-0"):
                        ui.button(
                            "Append Note",
                            icon="post_add",
                            on_click=lambda nid=note["id"]: (
                                file_viewer_dialog.close(),
                                quick_capture.open(target_file_id=nid),
                            ),
                        ).props("color=secondary unelevated dense no-caps")
                        ui.button(
                            "Edit Full File",
                            icon="edit",
                            on_click=lambda nid=note["id"]: (
                                file_viewer_dialog.close(),
                                quick_capture.open(note_id=nid),
                            ),
                        ).props("outline dense no-caps")
                        ui.button(icon="close", on_click=file_viewer_dialog.close).props(
                            "flat round dense"
                        )

                with ui.scroll_area().classes(
                    "w-full h-[64vh] border border-gray-700/30 rounded-lg p-4 bg-black/10"
                ):
                    ui.markdown(note["body"]).classes("article-reader-md text-base w-full")

            file_viewer_dialog.open()

        def render_timeline() -> None:
            if timeline_container is None:
                return
            timeline_container.clear()
            all_items = search_intel_log(
                query=filters["query"],
                item_type="notes",
                limit=500,
            )
            total = len(all_items)
            filters["total"] = total
            ps = filters["page_size"]
            max_page = max(0, (total - 1) // ps)
            if filters["page"] > max_page:
                filters["page"] = max_page
            offset = filters["page"] * ps
            items = all_items[offset : offset + ps]

            count_label.set_text(f"{total} file{'s' if total != 1 else ''}")

            if pagination_bar is not None:
                if total <= ps and filters["page"] == 0:
                    pagination_bar.set_visibility(False)
                else:
                    pagination_bar.set_visibility(True)
                    page_info_lbl.set_text(
                        f"Showing {offset + 1}–{min(offset + len(items), total)} of {total}"
                    )
                    prev_btn.set_text(f"Previous {ps}")
                    next_btn.set_text(f"Next {ps}")
                    if filters["page"] > 0:
                        prev_btn.enable()
                    else:
                        prev_btn.disable()
                    if filters["page"] < max_page:
                        next_btn.enable()
                    else:
                        next_btn.disable()

            with timeline_container:
                if not items:
                    with ui.column().classes("w-full items-center py-12 opacity-65 gap-2"):
                        ui.icon("history_edu", size="44px")
                        if filters["query"]:
                            ui.label("No Intel Files match your search.").classes("text-base")
                        else:
                            ui.label("Your Intel Log is empty.").classes("text-lg font-medium")
                            ui.label(
                                "Click 'New File' above or save a note while reading any article."
                            ).classes("text-sm")
                    return

                if filters["view_mode"] == "table":
                    _render_table_view(items)
                else:
                    for note in items:
                        _render_note_card(note)

        if quick_capture is None:
            quick_capture = build_layout(
                page_title="Intel Log",
                active_route="/intel-log",
                on_note_saved=render_timeline,
            )
        else:
            quick_capture.set_on_saved(render_timeline)

        # Delete confirmation dialog (with Undo snapshot)
        pending_delete: dict[str, Any] = {"note_id": None}
        with ui.dialog() as delete_dialog, ui.card().classes("p-4 max-w-sm"):
            ui.label("Delete Intel File?").classes("text-base font-bold mb-1")
            ui.label("You can restore it immediately with Undo Delete.").classes(
                "text-sm opacity-80 mb-3"
            )
            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("Cancel", on_click=delete_dialog.close).props("flat no-caps")
                ui.button(
                    "Delete",
                    color="negative",
                    on_click=lambda: _confirm_delete(),
                ).props("unelevated no-caps")

        def _ask_delete(note_id: int) -> None:
            pending_delete["note_id"] = note_id
            delete_dialog.open()

        def _confirm_delete() -> None:
            nid = pending_delete.get("note_id")
            if nid is not None:
                existing = get_note(int(nid))
                if existing:
                    deleted_stack.append(
                        {
                            "title": existing["title"],
                            "body": existing["body"],
                            "event_date": existing.get("event_date"),
                            "category": existing.get("category") or "General",
                            "access_tier": existing.get("access_tier") or "Public",
                            "source_url": existing.get("source_url"),
                            "linked_article_id": existing.get("linked_article_id"),
                        }
                    )
                delete_note(int(nid))
                _refresh_undo_btn()
                ui.notify("Intel File deleted — click Undo Delete to restore.", type="info")
            delete_dialog.close()
            render_timeline()

        def _render_table_view(items: list[dict[str, Any]]) -> None:
            ordered = sorted(
                items,
                key=lambda n: str(n.get("title") or "").lower(),
                reverse=bool(filters["sort_desc"]),
            )
            arrow = " ▼" if filters["sort_desc"] else " ▲"
            with ui.card().classes("w-full p-2 gap-0"):
                with ui.row().classes(
                    "w-full items-center gap-3 px-3 py-2 text-xs font-semibold uppercase tracking-wide "
                    "opacity-75 border-b border-gray-700/40 flex-nowrap"
                ):
                    ui.label(f"Intel File{arrow}").classes(
                        "flex-1 min-w-0 cursor-pointer select-none text-sky-400"
                    ).on(
                        "click",
                        lambda _: (
                            filters.update({"sort_desc": not filters["sort_desc"]}),
                            render_timeline(),
                        ),
                    )
                    ui.label("Actions").classes("w-28 text-right shrink-0")

                for note in ordered:
                    with ui.row().classes(
                        "quiet-row w-full items-center gap-3 px-3 py-2 border-b border-gray-700/20 "
                        "hover:bg-white/5 flex-nowrap"
                    ):
                        ui.label(note["title"]).classes(
                            "text-sm font-medium truncate flex-1 min-w-0 cursor-pointer hover:text-sky-400"
                        ).on("click", lambda _, nid=note["id"]: _open_file_viewer(nid))

                        with ui.row().classes("row-actions w-28 justify-end items-center gap-0.5 shrink-0"):
                            ui.button(
                                icon="post_add",
                                on_click=lambda nid=note["id"]: quick_capture.open(target_file_id=nid),
                            ).props('flat round dense size=sm color=secondary title="Append Note to File"')
                            ui.button(
                                icon="edit",
                                on_click=lambda nid=note["id"]: quick_capture.open(note_id=nid),
                            ).props('flat round dense size=sm color=primary title="Edit Full File"')
                            ui.button(
                                icon="delete",
                                on_click=lambda nid=note["id"]: _ask_delete(nid),
                            ).props('flat round dense size=sm color=negative title="Delete File"')

        def _render_note_card(note: dict[str, Any]) -> None:
            with ui.card().classes(
                "quiet-row w-full p-4 border border-slate-700/55 border-l-2 border-l-sky-400/80 "
                "hover:border-sky-400/55 transition-colors gap-2"
            ):
                with ui.row().classes("w-full items-center justify-between gap-2 flex-nowrap"):
                    ui.label(note["title"]).classes(
                        "text-lg font-bold leading-snug cursor-pointer hover:text-sky-400 flex-1 min-w-0 truncate"
                    ).on("click", lambda _, nid=note["id"]: _open_file_viewer(nid))

                    with ui.row().classes("row-actions items-center gap-1 shrink-0"):
                        ui.button(
                            icon="post_add",
                            on_click=lambda nid=note["id"]: quick_capture.open(target_file_id=nid),
                        ).props('flat round dense size=sm color=secondary title="Append Note to this File"')
                        ui.button(
                            icon="edit",
                            on_click=lambda nid=note["id"]: quick_capture.open(note_id=nid),
                        ).props('flat round dense size=sm color=primary title="Edit Full File"')
                        ui.button(
                            icon="delete",
                            on_click=lambda nid=note["id"]: _ask_delete(nid),
                        ).props('flat round dense size=sm color=negative title="Delete File"')

                body_txt = note["body"] or ""
                is_long = len(body_txt) > 480 or body_txt.count("\n") > 9
                if is_long:
                    with ui.element("div").classes("w-full max-h-56 overflow-hidden relative"):
                        ui.markdown(body_txt).classes("article-reader-md text-sm leading-relaxed")
                        ui.element("div").classes("intel-card-fade")
                    with ui.row().classes("w-full justify-start pt-1.5"):
                        ui.button(
                            "Read Full File",
                            icon="open_in_full",
                            on_click=lambda _, nid=note["id"]: _open_file_viewer(nid),
                        ).props("outline dense no-caps size=sm color=primary").classes("px-3")
                else:
                    ui.markdown(body_txt).classes("article-reader-md text-sm leading-relaxed")

                if note.get("source_url"):
                    with ui.row().classes("items-center gap-1.5 mt-1 text-xs opacity-75"):
                        ui.icon("link", size="16px")
                        if note["source_url"].startswith(("http://", "https://")):
                            ui.link(note["source_url"], note["source_url"], new_tab=True).classes(
                                "hover:underline truncate max-w-xl"
                            )
                        else:
                            ui.label(note["source_url"])

        # -------------------------------------------------------------------
        # Clean Single-Row Toolbar: Search + Count + Undo Delete + View + New
        # -------------------------------------------------------------------
        with ui.column().classes("w-full max-w-[1600px] mx-auto p-4 gap-4"):
            with ui.card().classes("w-full p-3.5"):
                with ui.row().classes("w-full items-center gap-3 flex-wrap"):
                    search_input = ui.input(
                        placeholder="Search across all Intel Files…",
                        on_change=lambda e: _update_filter("query", e.value or ""),
                    ).props("outlined dense clearable debounce=120").classes("flex-1 min-w-[260px]")
                    with search_input.add_slot("prepend"):
                        ui.icon("search")

                    count_label = ui.label("0 files").classes("text-sm opacity-70 font-mono")

                    undo_delete_btn = ui.button(
                        "Undo Delete",
                        icon="undo",
                        on_click=_undo_delete,
                    ).props("outline dense no-caps color=amber")
                    undo_delete_btn.set_visibility(False)

                    with ui.row().classes("segmented-pill items-center"):
                        cards_view_btn = ui.button(
                            icon="grid_view",
                            on_click=lambda: _set_view_mode("cards"),
                        ).props('flat dense title="Card View"')
                        table_view_btn = ui.button(
                            icon="table_rows",
                            on_click=lambda: _set_view_mode("table"),
                        ).props('flat dense title="Table View (Browse Titles)"')

                    ui.button(
                        "New File",
                        icon="add",
                        on_click=lambda: quick_capture.open(),
                    ).props("color=primary unelevated no-caps")

            def _update_view_buttons() -> None:
                if filters["view_mode"] == "cards":
                    cards_view_btn.props("color=primary unelevated", remove="flat")
                    table_view_btn.props("flat color=grey-4", remove="unelevated color=primary")
                else:
                    table_view_btn.props("color=primary unelevated", remove="flat")
                    cards_view_btn.props("flat color=grey-4", remove="unelevated color=primary")

            def _set_view_mode(mode: str) -> None:
                filters["view_mode"] = mode
                _update_view_buttons()
                render_timeline()

            def _update_filter(key: str, val: Any) -> None:
                filters[key] = val
                filters["page"] = 0
                render_timeline()

            def _set_page_size(size: int) -> None:
                filters["page_size"] = size
                filters["page"] = 0
                render_timeline()

            def _change_page(delta: int) -> None:
                ps = filters["page_size"]
                max_page = max(0, (filters["total"] - 1) // ps)
                new_p = max(0, min(max_page, filters["page"] + delta))
                if new_p != filters["page"]:
                    filters["page"] = new_p
                    render_timeline()

            timeline_container = ui.column().classes("w-full gap-3")

            with ui.row().classes(
                "w-full items-center justify-between flex-wrap gap-2 pt-2"
            ) as pagination_bar:
                with ui.row().classes("items-center gap-2"):
                    page_info_lbl = ui.label("").classes("text-xs opacity-70 font-mono")
                    ui.select(
                        options={25: "25 / page", 50: "50 / page", 100: "100 / page"},
                        value=25,
                        on_change=lambda e: _set_page_size(int(e.value)),
                    ).props("dense outlined").classes("w-32")
                with ui.row().classes("items-center gap-2"):
                    prev_btn = ui.button(
                        "Previous 25", icon="chevron_left", on_click=lambda: _change_page(-1)
                    ).props("outline dense no-caps")
                    next_btn = ui.button(
                        "Next 25", icon="chevron_right", on_click=lambda: _change_page(1)
                    ).props("outline dense no-caps")
            pagination_bar.set_visibility(False)

            _update_view_buttons()
            render_timeline()

        def _on_activate() -> None:
            quick_capture.set_on_saved(render_timeline)
            if reader_state.consume_dirty("/intel-log"):
                render_timeline()

        return _on_activate

    if register_route:
        ui.page("/intel-log")(intel_log_page)
    return intel_log_page
