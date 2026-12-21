"""Full-bleed browser-style Multi-Tab Article Reader (/reader) with middle-click tab close."""

from typing import Any, Optional

from nicegui import ui

from db.repository import get_article
from ui.components.article_reader import render_article_reader_content
from ui.components.reader_state import reader_state
from ui.components.source_badge import render_source_logo
from ui.layout import build_layout


def register_reader_page(register_route: bool = True) -> Any:
    def open_article_route(article_id: int) -> None:
        """Internal route for in-article links pointing to another stored article."""
        reader_state.open_tab(int(article_id))
        ui.navigate.to("/reader")

    def reader_page(quick_capture: Optional[Any] = None) -> None:
        if quick_capture is None:
            quick_capture = build_layout(page_title="Article Reader", active_route="/reader")

        # Full-bleed container (no boxed cards around the article — looks like a browser tab view)
        with ui.column().classes("w-full min-h-screen gap-0 p-0"):
            tab_bar_row = ui.row().classes(
                "w-full items-center gap-1.5 flex-wrap px-4 py-2 border-b border-gray-700/40 bg-black/15"
            )
            reader_canvas = ui.column().classes("w-full max-w-4xl mx-auto px-6 py-5 gap-3")

        def _select_tab(article_id: int) -> None:
            reader_state.set_active_tab(article_id)
            render_reader()

        def _close_tab(article_id: int) -> None:
            reader_state.close_tab(article_id)
            render_reader()

        def _on_middle_close(e) -> None:
            args = e.args if isinstance(e.args, dict) else {}
            aid = args.get("id")
            if aid is not None:
                _close_tab(int(aid))

        ui.on("reader_middle_close", _on_middle_close)
        ui.add_body_html(
            """
            <script>
              if (!window._readerMidClickBound) {
                window._readerMidClickBound = true;
                document.addEventListener('mousedown', function(e) {
                  if (e.button !== 1) return;
                  const tab = e.target && e.target.closest ? e.target.closest('.reader-tab-item[data-tab-id]') : null;
                  if (tab) {
                    e.preventDefault();
                  }
                }, true);
                document.addEventListener('auxclick', function(e) {
                  if (e.button !== 1) return;
                  const tab = e.target && e.target.closest ? e.target.closest('.reader-tab-item[data-tab-id]') : null;
                  if (tab) {
                    e.preventDefault();
                    e.stopPropagation();
                    emitEvent('reader_middle_close', { id: Number(tab.dataset.tabId) });
                  }
                }, true);
              }
            </script>
            """
        )

        def _close_all() -> None:
            reader_state.close_all_tabs()
            render_reader()

        def render_reader() -> None:
            tab_bar_row.clear()
            reader_canvas.clear()

            loaded_tabs = []
            for aid in list(reader_state.open_tab_ids):
                art = get_article(aid)
                if art:
                    loaded_tabs.append(art)
                else:
                    reader_state.close_tab(aid)

            if not loaded_tabs:
                tab_bar_row.set_visibility(False)
                with reader_canvas:
                    with ui.card().props("flat").classes(
                        "w-full max-w-lg mx-auto mt-14 p-8 items-center text-center gap-3 "
                        "border border-white/10 rounded-2xl bg-white/[0.02]"
                    ):
                        ui.icon("tab", size="46px").classes("text-sky-400 opacity-90")
                        ui.label("No articles open in tabs").classes("text-xl font-bold")
                        ui.label(
                            "Click 'Expand Fullscreen' on any article popup from the Dashboard or News page to read it here."
                        ).classes("text-sm opacity-70 max-w-md leading-relaxed")
                        ui.label(
                            "Tip: Middle-click any open tab to close it instantly."
                        ).classes("text-xs font-mono opacity-50")
                        with ui.row().classes("gap-2.5 mt-2"):
                            ui.button(
                                "Go to Dashboard",
                                icon="dashboard",
                                on_click=lambda: ui.navigate.to("/"),
                            ).props("outline no-caps color=primary")
                            ui.button(
                                "Go to News",
                                icon="newspaper",
                                on_click=lambda: ui.navigate.to("/news"),
                            ).props("unelevated no-caps color=primary")
                return

            tab_bar_row.set_visibility(True)
            if reader_state.active_tab_id not in [a["id"] for a in loaded_tabs]:
                reader_state.active_tab_id = loaded_tabs[0]["id"]

            # Flush browser-style closable tab strip (supports middle-click to close!)
            with tab_bar_row:
                for art in loaded_tabs:
                    is_active = art["id"] == reader_state.active_tab_id
                    tab_cls = (
                        "bg-sky-500/20 border-sky-500/70 text-sky-300 font-semibold"
                        if is_active
                        else "border-gray-700/40 opacity-80 hover:opacity-100"
                    )
                    tab_el = ui.row().classes(
                        f"reader-tab-item items-center gap-2 px-3 py-1.5 rounded-lg border cursor-pointer max-w-[280px] flex-nowrap select-none {tab_cls}"
                    )
                    tab_el.props(f'data-tab-id="{art["id"]}"')
                    with tab_el:
                        with ui.row().classes(
                            "items-center gap-2 flex-1 min-w-0 flex-nowrap"
                        ).on("click", lambda _, aid=art["id"]: _select_tab(aid)):
                            render_source_logo(art["feed_name"], url=art.get("url"), size_px=16)
                            ui.label(art["title"]).classes("text-sm truncate")

                        ui.button(
                            icon="close",
                            on_click=lambda aid=art["id"]: _close_tab(aid),
                        ).props("flat round dense size=xs")

                ui.space()
                if len(loaded_tabs) > 1:
                    ui.button(
                        "Close All",
                        icon="clear_all",
                        on_click=_close_all,
                    ).props("flat dense no-caps color=grey size=sm")

            active_art = next(
                (a for a in loaded_tabs if a["id"] == reader_state.active_tab_id),
                loaded_tabs[0],
            )
            with reader_canvas:
                render_article_reader_content(
                    art=active_art,
                    quick_capture=quick_capture,
                    on_triage_changed=render_reader,
                    show_dashboard_shortcuts=False,
                    show_open_in_tab=False,
                    show_expand_to_reader=False,
                    on_close=None,
                    full_bleed=True,
                )

        render_reader()

    if register_route:
        ui.page("/open-article/{article_id}")(open_article_route)
        ui.page("/reader")(reader_page)
    return reader_page, open_article_route
