"""Dedicated Launches page: Upcoming (All/Ongoing/24h/7d), Recent Past (LL2), & Full History (1957-Now)."""

from typing import Any

from nicegui import ui

from config import (
    MASTER_LAUNCH_COUNTRIES,
    MASTER_LAUNCH_PROVIDERS,
    MASTER_LAUNCH_STATUSES,
    MASTER_LAUNCH_VEHICLES,
)
from db.repository import (
    count_launch_history,
    get_launch_history_count,
    get_launch_history_filters,
    get_setting,
    list_past_launches,
    list_upcoming_launches,
    query_launch_history,
    toggle_launch_star,
)
from services.scheduler import run_launchlog_sync_now, run_ll2_sync_now
from ui.components.launch_modal import (
    LaunchDetailsModal,
    format_launch_timing,
    status_badge_color,
)
from ui.components.reader_state import reader_state
from ui.components.source_badge import render_source_logo
from ui.layout import build_layout


def extract_country(location_name: str | None) -> str:
    """Extract country from Launch Library 2 location string."""
    if not location_name:
        return "Unknown"
    parts = [p.strip() for p in location_name.split(",") if p.strip()]
    if not parts:
        return "Unknown"
    last = parts[-1]
    if last in ("People's Republic of China", "PRC"):
        return "China"
    if last in ("United States", "United States of America"):
        return "USA"
    return last


def register_launches_page(register_route: bool = True) -> Any:
    def launches_page(quick_capture: Optional[Any] = None) -> None:
        if quick_capture is None:
            quick_capture = build_layout(page_title="Launches", active_route="/launches")
        launch_modal = LaunchDetailsModal()

        state: dict[str, Any] = {
            "window": "all",  # all | ongoing | 24h | week | past | history
            "view_mode": "cards",  # cards | table
            "countries": [],
            "providers": [],
            "vehicles": [],
            "statuses": [],
            "starred_only": False,
            "filters_open": False,
            "table_sort_col": "net",
            "table_sort_desc": False,
        }

        hist_state: dict[str, Any] = {
            "sort_by": "launch_date",
            "sort_desc": True,
            "query": "",
            "year_from": None,
            "year_to": None,
            "lv_type": "all",
            "agency": "all",
            "outcome": "all",
            "page": 0,
            "page_size": 25,
            "total": 0,
        }

        with ui.column().classes("w-full max-w-[1600px] mx-auto p-4 gap-4"):
            # Top Toolbar
            with ui.card().classes("w-full p-3 gap-3"):
                with ui.row().classes("w-full items-center justify-between flex-wrap gap-2"):
                    with ui.row().classes("items-center gap-2 flex-wrap"):
                        ui.toggle(
                            {
                                "all": "All",
                                "ongoing": "Ongoing",
                                "24h": "24 Hours",
                                "week": "7 Days",
                                "past": "Past",
                                "history": "History",
                            },
                            value="all",
                            on_change=lambda e: _set_window(e.value),
                        ).props("unelevated no-caps toggle-color=primary text-color=grey-4").classes(
                            "segmented-pill"
                        )

                        filters_btn = ui.button(
                            "Filters",
                            icon="filter_list",
                            on_click=lambda: _toggle_filters_panel(),
                        ).props("outline dense no-caps color=grey-4")

                        starred_btn = ui.button(
                            "Starred",
                            icon="star_border",
                            on_click=lambda: _toggle_starred_only(),
                        ).props("outline dense no-caps color=grey-5")

                        active_reset_btn = ui.button(
                            "Reset",
                            icon="filter_alt_off",
                            on_click=lambda: _reset_filters(),
                        ).props("flat dense no-caps color=grey")
                        active_reset_btn.set_visibility(False)

                        count_label = ui.label("0 launches").classes(
                            "text-xs font-mono opacity-60 ml-1"
                        )

                    with ui.row().classes("items-center gap-2"):
                        view_toggle_box = ui.row().classes("segmented-pill items-center")
                        with view_toggle_box:
                            cards_view_btn = ui.button(
                                icon="grid_view",
                                on_click=lambda: _set_view_mode("cards"),
                            ).props("flat dense")
                            with cards_view_btn:
                                ui.tooltip("Card View")
                            table_view_btn = ui.button(
                                icon="table_rows",
                                on_click=lambda: _set_view_mode("table"),
                            ).props("flat dense")
                            with table_view_btn:
                                ui.tooltip("Table View")

                        sync_btn = ui.button(icon="rss_feed").props(
                            "outline round dense color=primary title='Sync Launches (Upcoming + Recent Past)'"
                        )

                # Collapsible Click-Only Filters Panel (for LL2 views)
                filters_panel = ui.element("div").classes(
                    "w-full grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 pt-2 border-t border-gray-700/30"
                )
                filters_panel.set_visibility(False)

                with filters_panel:
                    country_select = ui.select(
                        options=[],
                        label="Country",
                        multiple=True,
                        with_input=True,
                        value=[],
                        on_change=lambda e: _set_list_filter("countries", e.value),
                    ).props("outlined dense use-chips clearable options-dense input-debounce=0").classes("w-full")

                    provider_select = ui.select(
                        options=[],
                        label="Provider",
                        multiple=True,
                        with_input=True,
                        value=[],
                        on_change=lambda e: _set_list_filter("providers", e.value),
                    ).props("outlined dense use-chips clearable options-dense input-debounce=0").classes("w-full")

                    vehicle_select = ui.select(
                        options=[],
                        label="Vehicle",
                        multiple=True,
                        with_input=True,
                        value=[],
                        on_change=lambda e: _set_list_filter("vehicles", e.value),
                    ).props("outlined dense use-chips clearable options-dense input-debounce=0").classes("w-full")

                    status_select = ui.select(
                        options=[],
                        label="Status",
                        multiple=True,
                        with_input=True,
                        value=[],
                        on_change=lambda e: _set_list_filter("statuses", e.value),
                    ).props("outlined dense use-chips clearable options-dense input-debounce=0").classes("w-full")

            content_container = ui.column().classes("w-full gap-3")

        def _refresh_filter_options(all_launches: list[dict[str, Any]]) -> None:
            countries = sorted(
                set(MASTER_LAUNCH_COUNTRIES)
                | {extract_country(l.get("location_name")) for l in all_launches if l.get("location_name")}
            )
            providers = sorted(
                set(MASTER_LAUNCH_PROVIDERS)
                | {l["provider_name"] for l in all_launches if l.get("provider_name")}
            )
            vehicles = sorted(
                set(MASTER_LAUNCH_VEHICLES)
                | {l["vehicle_name"] for l in all_launches if l.get("vehicle_name")}
            )
            statuses = sorted(
                set(MASTER_LAUNCH_STATUSES)
                | {l["status_name"] for l in all_launches if l.get("status_name")}
            )

            country_select.options = countries
            provider_select.options = providers
            vehicle_select.options = vehicles
            status_select.options = statuses
            country_select.update()
            provider_select.update()
            vehicle_select.update()
            status_select.update()

        def _update_filters_badge() -> None:
            is_hist = state["window"] == "history"
            filters_btn.set_visibility(not is_hist)
            starred_btn.set_visibility(not is_hist)
            view_toggle_box.set_visibility(not is_hist)
            if is_hist:
                filters_panel.set_visibility(False)
                active_reset_btn.set_visibility(False)
                return
            active_count = sum(
                len(state[k]) for k in ("countries", "providers", "vehicles", "statuses")
            )
            filters_btn.set_text(f"Filters ({active_count})" if active_count else "Filters")
            active_reset_btn.set_visibility(active_count > 0 or bool(state["starred_only"]))

        def _toggle_starred_only() -> None:
            state["starred_only"] = not state["starred_only"]
            if state["starred_only"]:
                starred_btn.props("color=amber unelevated icon=star", remove="outline")
            else:
                starred_btn.props("outline color=grey-5 icon=star_border", remove="unelevated")
            _update_filters_badge()
            render_launches()

        def _toggle_star_launch(ll2_id: str) -> None:
            toggle_launch_star(ll2_id)
            render_launches()

        def _toggle_filters_panel() -> None:
            state["filters_open"] = not state["filters_open"]
            if state["filters_open"] and not state.get("_filters_loaded"):
                _refresh_filter_options(state.get("_last_launches") or [])
                state["_filters_loaded"] = True
            filters_panel.set_visibility(state["filters_open"])

        def _set_window(val: str) -> None:
            state["window"] = val
            state["visible_limit"] = 20
            render_launches()

        def _update_view_buttons() -> None:
            if state["view_mode"] == "cards":
                cards_view_btn.props("color=primary unelevated", remove="flat")
                table_view_btn.props("flat color=grey-4", remove="unelevated color=primary")
            else:
                table_view_btn.props("color=primary unelevated", remove="flat")
                cards_view_btn.props("flat color=grey-4", remove="unelevated color=primary")

        def _set_view_mode(val: str) -> None:
            state["view_mode"] = val
            _update_view_buttons()
            render_launches()

        def _set_list_filter(key: str, val: Any) -> None:
            state[key] = list(val or [])
            _update_filters_badge()
            render_launches()

        def _reset_filters() -> None:
            for k in ("countries", "providers", "vehicles", "statuses"):
                state[k] = []
            state["starred_only"] = False
            starred_btn.props("outline color=grey-5 icon=star_border", remove="unelevated")
            country_select.set_value([])
            provider_select.set_value([])
            vehicle_select.set_value([])
            status_select.set_value([])
            _update_filters_badge()
            render_launches()

        launch_cd_refs: list[tuple[Any, str, Optional[str], str]] = []

        def _render_table_view(filtered: list[tuple[dict[str, Any], str, str, str]]) -> None:
            def _toggle_tb_sort(col_key: str) -> None:
                if state["table_sort_col"] == col_key:
                    state["table_sort_desc"] = not state["table_sort_desc"]
                else:
                    state["table_sort_col"] = col_key
                    state["table_sort_desc"] = False
                render_launches()

            def _tb_sort_key(item: tuple[dict[str, Any], str, str, str]) -> str:
                ln = item[0]
                col = state["table_sort_col"]
                if col == "country":
                    return extract_country(ln.get("location_name")).lower()
                if col == "net":
                    return str(ln.get("net") or "")
                return str(ln.get(col) or "").lower()

            ordered = sorted(filtered, key=_tb_sort_key, reverse=bool(state["table_sort_desc"]))

            def _thdr(lbl: str, key: str, cls: str) -> None:
                is_act = state["table_sort_col"] == key
                arrow = (" ▼" if state["table_sort_desc"] else " ▲") if is_act else ""
                c_cls = "text-sky-400 opacity-100" if is_act else "hover:text-sky-300"
                ui.label(f"{lbl}{arrow}").classes(f"{cls} cursor-pointer select-none {c_cls}").on(
                    "click", lambda _, k=key: _toggle_tb_sort(k)
                )

            with ui.card().classes("w-full p-2 gap-0"):
                with ui.row().classes(
                    "w-full items-center gap-3 px-3 py-2 text-xs font-semibold uppercase tracking-wide "
                    "opacity-75 border-b border-gray-700/40 flex-nowrap"
                ):
                    _thdr("Mission", "name", "flex-1 min-w-0")
                    _thdr("Provider", "provider_name", "w-40 shrink-0")
                    _thdr("Country", "country", "w-28 shrink-0")
                    _thdr("Launch Time", "net", "w-40 shrink-0")
                    _thdr("Status / T-", "status_name", "w-36 text-right shrink-0")

                for launch, local_str, countdown, bucket in ordered:
                    is_launched = bucket in ("ongoing", "past")
                    is_starred = bool(launch.get("is_starred"))
                    status_raw = (launch.get("status_name") or "").strip()
                    row_hl = (
                        "border-l-2 border-l-amber-400 bg-amber-500/10 hover:bg-amber-500/15"
                        if is_starred
                        else "hover:bg-gray-500/10"
                    )
                    with (
                        ui.row()
                        .props('tabindex="0" role="button"')
                        .classes(
                            f"kb-focusable w-full items-center gap-3 px-3 py-2 border-b border-gray-700/20 "
                            f"{row_hl} cursor-pointer flex-nowrap"
                        )
                        .on("click", lambda _, l=launch: launch_modal.open(l, render_launches))
                    ):
                        with ui.row().classes("items-center gap-2 flex-1 min-w-0 flex-nowrap"):
                            tb_star = ui.button(
                                icon="star" if is_starred else "star_border",
                            ).props(
                                f'flat round dense size=md color={"amber" if is_starred else "grey-5"} '
                                f'title="{"Unstar" if is_starred else "Star Launch"}"'
                            )
                            tb_star.on(
                                "click.stop",
                                lambda _, lid=launch["ll2_id"]: _toggle_star_launch(lid),
                            )
                            render_source_logo(launch.get("provider_name"), size_px=20)
                            if bucket == "past" and status_raw and status_raw.lower() != "go":
                                ui.badge(
                                    status_raw, color=status_badge_color(status_raw)
                                ).classes("text-[11px] font-semibold shrink-0")
                            elif bucket == "ongoing":
                                ui.badge("Launched", color="amber").classes(
                                    "text-[11px] font-semibold shrink-0"
                                )
                            ui.label(launch["name"]).classes("text-sm font-medium truncate")

                        ui.label(launch.get("provider_name") or "—").classes(
                            "w-40 text-xs opacity-75 truncate shrink-0"
                        )
                        ui.label(extract_country(launch.get("location_name"))).classes(
                            "w-28 text-xs opacity-75 truncate shrink-0"
                        )
                        ui.label(local_str).classes("w-40 text-xs font-mono opacity-80 shrink-0")

                        cd_cls = "text-amber-400" if is_launched else "text-sky-400"
                        tb_cd_lbl = ui.label(countdown).classes(
                            f"w-36 text-xs font-mono font-bold text-right shrink-0 {cd_cls}"
                        )
                        launch_cd_refs.append((tb_cd_lbl, launch["net"], launch.get("status_name"), bucket))

        def _render_cards_view(filtered: list[tuple[dict[str, Any], str, str, str]]) -> None:
            with ui.element("div").classes("w-full grid grid-cols-1 xl:grid-cols-2 gap-4"):
                for launch, local_str, countdown, bucket in filtered:
                    is_launched = bucket in ("ongoing", "past")
                    is_starred = bool(launch.get("is_starred"))
                    status_raw = (launch.get("status_name") or "").strip()
                    show_status = status_raw and status_raw.lower() != "go"

                    border = (
                        "border-l-2 border-l-amber-400 border-amber-400/70 bg-amber-500/10"
                        if is_starred
                        else "border-l-2 border-l-amber-400 border-amber-500/50"
                        if bucket == "ongoing"
                        else "border-l-2 border-l-sky-400/80 border-slate-700/65"
                        if bucket == "24h"
                        else "border-slate-700/60"
                    )
                    with ui.card().classes(
                        f"launch-inner-card w-full p-4 border {border} hover:border-sky-400/60 transition-colors gap-2"
                    ):
                        with ui.row().classes("w-full items-center justify-between gap-2 flex-wrap"):
                            with ui.row().classes("items-center gap-2 flex-wrap"):
                                render_source_logo(launch.get("provider_name"), size_px=24)
                                if bucket == "past" and show_status:
                                    ui.badge(
                                        status_raw,
                                        color=status_badge_color(status_raw),
                                    ).classes("text-xs font-semibold")
                                elif bucket == "ongoing":
                                    ui.badge("Launched", color="amber").classes(
                                        "text-xs font-semibold"
                                    )
                                elif show_status:
                                    ui.badge(
                                        status_raw,
                                        color=status_badge_color(status_raw),
                                    ).classes("text-xs")
                                ui.label(local_str).classes("text-sm opacity-80")
                            with ui.row().classes("items-center gap-1.5"):
                                cd_cls = "text-amber-400" if is_launched else "text-sky-400"
                                card_cd_lbl = ui.label(countdown).classes(f"text-base font-mono font-bold {cd_cls}")
                                launch_cd_refs.append((card_cd_lbl, launch["net"], launch.get("status_name"), bucket))
                                ui.button(
                                    icon="star" if is_starred else "star_border",
                                    on_click=lambda lid=launch["ll2_id"]: _toggle_star_launch(lid),
                                ).props(
                                    f'flat round dense size=md color={"amber" if is_starred else "grey-5"} '
                                    f'title="{"Unstar" if is_starred else "Star / Highlight"}"'
                                )

                        ui.label(launch["name"]).props('tabindex="0" role="button"').classes(
                            "kb-focusable text-base font-bold leading-snug cursor-pointer hover:text-sky-400"
                        ).on("click", lambda _, l=launch: launch_modal.open(l, render_launches))

                        vehicle = (launch.get("vehicle_name") or "").strip()
                        provider = (launch.get("provider_name") or "Unknown Provider").strip()
                        pad = (launch.get("pad_name") or "Pad TBD").strip()
                        loc = (launch.get("location_name") or "").strip()
                        pad_full = f"{pad} · {loc}" if loc else pad
                        vehicle_in_title = vehicle and vehicle.lower() in launch["name"].lower()
                        provider_line = provider if vehicle_in_title else f"{vehicle} · {provider}"

                        with ui.column().classes("w-full gap-1 text-xs opacity-75"):
                            with ui.row().classes("w-full items-center gap-1.5 flex-nowrap min-w-0"):
                                ui.icon("business", size="15px").classes("opacity-60 shrink-0")
                                ui.label(provider_line).classes("truncate")
                            with ui.row().classes("w-full items-center gap-1.5 flex-nowrap min-w-0"):
                                ui.icon("place", size="15px").classes("opacity-60 shrink-0")
                                ui.label(pad_full).classes("truncate")

                        if launch.get("mission_description"):
                            ui.label(launch["mission_description"]).classes(
                                "text-sm opacity-75 line-clamp-2 leading-relaxed"
                            )

                        ui.space()
                        with ui.row().classes("w-full items-center justify-end gap-1 pt-1"):
                            if launch.get("webcast_url"):
                                ui.button(
                                    "Webcast",
                                    icon="live_tv",
                                    on_click=lambda u=launch["webcast_url"]: ui.navigate.to(
                                        u, new_tab=True
                                    ),
                                ).props("flat dense no-caps size=sm color=primary")
                            ui.button(
                                "Note",
                                icon="note_add",
                                on_click=lambda l=launch: quick_capture.open(
                                    prefill={
                                        "title": l["name"],
                                        "event_date": (l.get("net") or "")[:10],
                                        "category": "Schedule",
                                        "source_url": l.get("webcast_url") or "",
                                    }
                                ),
                            ).props("flat dense no-caps size=sm color=secondary")
                            ui.button(
                                "Details",
                                icon="open_in_full",
                                on_click=lambda l=launch: launch_modal.open(l, render_launches),
                            ).props("flat dense no-caps size=sm color=primary")

        def _render_history_view() -> None:
            total_cached = get_launch_history_count()
            last_sync = (get_setting("last_sync_launch_history", "") or "")[:10]
            filter_opts = get_launch_history_filters()

            async def _sync_history() -> None:
                sync_hist_btn.disable()
                sync_hist_btn.set_text("Syncing…")
                try:
                    res = await run_launchlog_sync_now()
                    if res["ok"]:
                        ui.notify(
                            f"Imported {res['count']:,} historical orbital launches (1957–present).",
                            type="positive",
                        )
                    else:
                        ui.notify(f"History sync failed/offline: {res['error']}", type="warning")
                    render_launches()
                finally:
                    sync_hist_btn.set_text("Sync History")
                    sync_hist_btn.enable()

            with ui.card().classes("w-full p-3.5 gap-3"):
                with ui.row().classes("w-full items-center justify-between flex-wrap gap-2"):
                    with ui.row().classes("items-center gap-2.5"):
                        ui.icon("history", size="22px").classes("text-sky-400")
                        ui.label("Orbital Launch Archive (1957–Present)").classes(
                            "text-base font-bold"
                        )
                        ui.badge(f"{total_cached:,} launches", color="primary").classes(
                            "text-xs font-mono"
                        )
                        if last_sync:
                            ui.label(f"Updated {last_sync}").classes("text-xs opacity-60")

                    sync_hist_btn = ui.button(
                        "Sync History", icon="cloud_download", on_click=_sync_history
                    ).props("outline dense no-caps color=primary")

                if total_cached == 0:
                    with ui.column().classes("w-full items-center py-8 gap-2 text-center"):
                        ui.label("Historical launch log not downloaded yet.").classes(
                            "text-base font-semibold"
                        )
                        ui.label(
                            "Click 'Sync History' above to download Jonathan McDowell's launchlog.tsv (~1.5 MB) "
                            "for full offline browsing of every orbital launch since 1957."
                        ).classes("text-sm opacity-70 max-w-xl")
                    count_label.set_text("0 historical launches")
                    return

                # History Search & Filters Row
                with ui.row().classes("w-full items-center gap-2 flex-wrap"):
                    h_search = ui.input(
                        placeholder="Search mission, rocket, agency, or acronym (e.g. ULA)…",
                        value=hist_state["query"],
                    ).props("outlined dense clearable debounce=180").classes("flex-1 min-w-[220px]")

                    h_yfrom = ui.number(
                        label="From Year",
                        value=hist_state["year_from"],
                        min=1957,
                        max=2030,
                    ).props("outlined dense clearable debounce=200").classes("w-28")

                    h_yto = ui.number(
                        label="To Year",
                        value=hist_state["year_to"],
                        min=1957,
                        max=2030,
                    ).props("outlined dense clearable debounce=200").classes("w-28")

                    veh_opts = {"all": "All Vehicles", **{v: v for v in filter_opts["vehicles"]}}
                    h_veh = ui.select(
                        options=veh_opts,
                        value=hist_state["lv_type"],
                        with_input=True,
                        label="Vehicle",
                    ).props("outlined dense options-dense input-debounce=0").classes("w-44")

                    ag_opts = {"all": "All Agencies", **{a: a for a in filter_opts["agencies"]}}
                    h_ag = ui.select(
                        options=ag_opts,
                        value=hist_state["agency"],
                        with_input=True,
                        label="Agency",
                    ).props("outlined dense options-dense input-debounce=0").classes("w-40")

                    out_opts = {"all": "All Outcomes", **{o: o for o in filter_opts["outcomes"]}}
                    h_out = ui.select(
                        options=out_opts,
                        value=hist_state["outcome"],
                        label="Outcome",
                    ).props("outlined dense options-dense").classes("w-36")

                    def _apply_hist_filters() -> None:
                        hist_state["query"] = (h_search.value or "").strip()
                        hist_state["year_from"] = int(h_yfrom.value) if h_yfrom.value else None
                        hist_state["year_to"] = int(h_yto.value) if h_yto.value else None
                        hist_state["lv_type"] = h_veh.value or "all"
                        hist_state["agency"] = h_ag.value or "all"
                        hist_state["outcome"] = h_out.value or "all"
                        hist_state["page"] = 0
                        _render_hist_table()

                    def _clear_hist_filters() -> None:
                        hist_state.update(
                            {
                                "query": "",
                                "year_from": None,
                                "year_to": None,
                                "lv_type": "all",
                                "agency": "all",
                                "outcome": "all",
                                "page": 0,
                            }
                        )
                        h_search.set_value("")
                        h_yfrom.set_value(None)
                        h_yto.set_value(None)
                        h_veh.set_value("all")
                        h_ag.set_value("all")
                        h_out.set_value("all")
                        _render_hist_table()

                    h_search.on_value_change(lambda _: _apply_hist_filters())
                    h_yfrom.on_value_change(lambda _: _apply_hist_filters())
                    h_yto.on_value_change(lambda _: _apply_hist_filters())
                    h_veh.on_value_change(lambda _: _apply_hist_filters())
                    h_ag.on_value_change(lambda _: _apply_hist_filters())
                    h_out.on_value_change(lambda _: _apply_hist_filters())

                    ui.button("Clear", icon="filter_alt_off", on_click=_clear_hist_filters).props(
                        "flat dense no-caps color=grey"
                    )

            hist_table_box = ui.column().classes("w-full gap-2")

            def _render_hist_table() -> None:
                hist_table_box.clear()
                total = count_launch_history(
                    query=hist_state["query"] or None,
                    year_from=hist_state["year_from"],
                    year_to=hist_state["year_to"],
                    lv_type=hist_state["lv_type"],
                    agency=hist_state["agency"],
                    outcome=hist_state["outcome"],
                )
                hist_state["total"] = total
                count_label.set_text(f"{total:,} matching launches")

                ps = hist_state["page_size"]
                max_page = max(0, (total - 1) // ps)
                if hist_state["page"] > max_page:
                    hist_state["page"] = max_page
                offset = hist_state["page"] * ps

                rows = query_launch_history(
                    query=hist_state["query"] or None,
                    year_from=hist_state["year_from"],
                    year_to=hist_state["year_to"],
                    lv_type=hist_state["lv_type"],
                    agency=hist_state["agency"],
                    outcome=hist_state["outcome"],
                    sort_by=hist_state.get("sort_by", "launch_date"),
                    sort_desc=bool(hist_state.get("sort_desc", True)),
                    limit=ps,
                    offset=offset,
                )

                def _toggle_hist_sort(col_key: str) -> None:
                    if hist_state.get("sort_by") == col_key:
                        hist_state["sort_desc"] = not bool(hist_state.get("sort_desc", True))
                    else:
                        hist_state["sort_by"] = col_key
                        hist_state["sort_desc"] = (col_key == "launch_date")
                    hist_state["page"] = 0
                    _render_hist_table()

                def _hhdr(lbl: str, key: str, cls: str) -> None:
                    is_act = hist_state.get("sort_by", "launch_date") == key
                    arrow = (" ▼" if hist_state.get("sort_desc", True) else " ▲") if is_act else ""
                    c_cls = "text-sky-400 opacity-100" if is_act else "hover:text-sky-300"
                    ui.label(f"{lbl}{arrow}").classes(f"{cls} cursor-pointer select-none {c_cls}").on(
                        "click", lambda _, k=key: _toggle_hist_sort(k)
                    )

                with hist_table_box:
                    if not rows:
                        with ui.card().classes("w-full p-8 items-center text-center opacity-65"):
                            ui.label("No historical launches match these filters.").classes("text-base")
                        return

                    with ui.card().classes("w-full p-2 gap-0"):
                        with ui.row().classes(
                            "w-full items-center gap-3 px-3 py-2 text-xs font-semibold uppercase "
                            "tracking-wide opacity-75 border-b border-gray-700/40 flex-nowrap"
                        ):
                            _hhdr("Date (UTC)", "launch_date", "w-36 shrink-0")
                            _hhdr("Mission / Payload", "mission", "flex-1 min-w-0")
                            _hhdr("Rocket", "lv_type", "w-44 shrink-0")
                            _hhdr("Operator", "agency", "w-24 shrink-0")
                            _hhdr("Site", "launch_site", "w-28 shrink-0")
                            _hhdr("Outcome", "outcome", "w-24 text-right shrink-0")

                        for row in rows:
                            out = row.get("outcome") or "Unknown"
                            out_col = (
                                "positive"
                                if out == "Success"
                                else "negative"
                                if out == "Failure"
                                else "grey"
                            )
                            lv_full = row.get("lv_type") or "—"
                            if row.get("variant"):
                                lv_full = f"{lv_full} ({row['variant']})"
                            date_str = (row.get("launch_date") or "")[:16]
                            with ui.row().classes(
                                "w-full items-center gap-3 px-3 py-2 border-b border-gray-700/20 "
                                "hover:bg-gray-500/10 flex-nowrap"
                            ):
                                ui.label(date_str).classes("w-36 text-xs font-mono opacity-80 shrink-0")
                                ui.label(row.get("mission") or row["launch_tag"]).classes(
                                    "flex-1 min-w-0 text-sm font-medium truncate"
                                )
                                ui.label(lv_full).classes("w-44 text-xs opacity-80 truncate shrink-0")
                                ui.label(row.get("agency") or "—").classes(
                                    "w-24 text-xs font-mono opacity-75 truncate shrink-0"
                                )
                                ui.label(row.get("launch_site") or "—").classes(
                                    "w-28 text-xs opacity-75 truncate shrink-0"
                                )
                                with ui.row().classes("w-24 justify-end items-center gap-1 shrink-0"):
                                    ui.badge(out, color=out_col).classes("text-[11px] font-semibold")

                    # Pagination bar
                    with ui.row().classes("w-full items-center justify-between flex-wrap gap-2 pt-1"):
                        start_i = offset + 1
                        end_i = min(offset + len(rows), total)
                        ui.label(f"Showing {start_i:,}–{end_i:,} of {total:,}").classes(
                            "text-xs font-mono opacity-70"
                        )
                        with ui.row().classes("items-center gap-2"):
                            def _change_hp(delta: int) -> None:
                                hist_state["page"] = max(0, min(max_page, hist_state["page"] + delta))
                                _render_hist_table()

                            def _set_hps(sz: int) -> None:
                                hist_state["page_size"] = sz
                                hist_state["page"] = 0
                                _render_hist_table()

                            prev_b = ui.button(
                                f"Previous {ps}", icon="chevron_left", on_click=lambda: _change_hp(-1)
                            ).props("outline dense no-caps size=sm")
                            if hist_state["page"] <= 0:
                                prev_b.disable()

                            next_b = ui.button(
                                f"Next {ps}", icon="chevron_right", on_click=lambda: _change_hp(1)
                            ).props("outline dense no-caps size=sm")
                            if hist_state["page"] >= max_page:
                                next_b.disable()

                            ui.select(
                                options={25: "25 / page", 50: "50 / page", 100: "100 / page"},
                                value=ps,
                                on_change=lambda e: _set_hps(int(e.value)),
                            ).props("outlined dense options-dense").classes("w-28")

            _render_hist_table()

        def render_launches() -> None:
            launch_cd_refs.clear()
            content_container.clear()
            _update_filters_badge()
            win = state["window"]

            if win == "history":
                with content_container:
                    _render_history_view()
                return

            if win == "past":
                all_launches = list_past_launches(limit=100)
            else:
                all_launches = list_upcoming_launches(limit=60)

            state["_last_launches"] = all_launches
            if state["filters_open"]:
                _refresh_filter_options(all_launches)
                state["_filters_loaded"] = True

            filtered: list[tuple[dict[str, Any], str, str, str]] = []
            sel_countries = set(state["countries"])
            sel_providers = set(state["providers"])
            sel_vehicles = set(state["vehicles"])
            sel_statuses = set(state["statuses"])

            for launch in all_launches:
                local_str, countdown, bucket = format_launch_timing(
                    launch["net"], launch.get("status_name")
                )
                if win == "all" and bucket == "past":
                    continue
                if win == "ongoing" and bucket != "ongoing":
                    continue
                if win == "24h" and bucket != "24h":
                    continue
                if win == "week" and bucket not in ("24h", "week"):
                    continue
                if sel_countries and extract_country(launch.get("location_name")) not in sel_countries:
                    continue
                if sel_providers and (launch.get("provider_name") or "") not in sel_providers:
                    continue
                if sel_vehicles and (launch.get("vehicle_name") or "") not in sel_vehicles:
                    continue
                if sel_statuses and (launch.get("status_name") or "") not in sel_statuses:
                    continue
                if state["starred_only"] and not bool(launch.get("is_starred")):
                    continue
                filtered.append((launch, local_str, countdown, bucket))

            count_label.set_text(f"{len(filtered)} launch{'es' if len(filtered) != 1 else ''}")

            with content_container:
                if not filtered:
                    with ui.card().classes("w-full p-8 items-center text-center opacity-65"):
                        msg = (
                            "No recent past launches cached yet. Click the sync button to fetch recent past launches."
                            if win == "past"
                            else "No launches match the selected filters."
                        )
                        ui.label(msg).classes("text-base")
                    return
                vis_limit = int(state.get("visible_limit") or 20)
                shown = filtered[:vis_limit]
                remaining = len(filtered) - len(shown)
                if state["view_mode"] == "table":
                    _render_table_view(shown)
                else:
                    _render_cards_view(shown)
                if remaining > 0:
                    step_n = min(20, remaining)
                    with ui.row().classes("w-full items-center justify-center gap-2 pt-2"):
                        ui.button(
                            f"Show more (+{step_n})",
                            icon="expand_more",
                            on_click=lambda: (
                                state.update({"visible_limit": vis_limit + 20}),
                                render_launches(),
                            ),
                        ).props("outline dense no-caps color=sky")
                        if remaining > step_n:
                            ui.button(
                                f"Show all ({len(filtered)})",
                                on_click=lambda: (
                                    state.update({"visible_limit": len(filtered)}),
                                    render_launches(),
                                ),
                            ).props("flat dense no-caps color=grey-4")

        async def _sync() -> None:
            sync_btn.disable()
            try:
                res = await run_ll2_sync_now()
                if res["ok"]:
                    prev_n = res.get("previous_count", 0)
                    ui.notify(
                        f"Synced {res['count']} upcoming + {prev_n} past launches ({res['mode']}).",
                        type="positive",
                    )
                else:
                    ui.notify(f"Launch sync offline/failed: {res['error']}", type="warning")
                render_launches()
            finally:
                sync_btn.enable()

        def _tick_launch_countdowns() -> None:
            if reader_state.current_route != "/launches" or state["window"] == "history" or not launch_cd_refs:
                return
            for cd_lbl, net_iso, st_name, prev_bucket in list(launch_cd_refs):
                _, new_cd, new_bucket = format_launch_timing(net_iso, st_name)
                if new_bucket != prev_bucket:
                    render_launches()
                    return
                cd_lbl.set_text(new_cd)

        sync_btn.on_click(_sync)
        _update_view_buttons()
        render_launches()
        ui.timer(15.0, _tick_launch_countdowns)

        def _on_activate() -> None:
            if reader_state.consume_dirty("/launches"):
                render_launches()
            else:
                _tick_launch_countdowns()

        return _on_activate

    if register_route:
        ui.page("/launches")(launches_page)
    return launches_page
