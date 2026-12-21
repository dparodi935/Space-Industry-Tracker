"""Cost/kg Launch Economics Database & Scatter Chart (/economics)."""

from typing import Any, Optional

from nicegui import ui

from db.repository import (
    create_vehicle_economics,
    delete_vehicle_economics,
    list_vehicle_economics,
    update_vehicle_economics,
)
from ui.components.source_badge import render_source_logo
from ui.layout import build_layout


def _parse_optional_float(val: Any) -> Optional[float]:
    s = str(val or "").strip().replace(",", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def register_economics_page(register_route: bool = True) -> Any:
    def economics_page(quick_capture: Optional[Any] = None) -> None:
        if quick_capture is None:
            build_layout(page_title="Launch Economics", active_route="/economics")

        state: dict[str, Any] = {
            "provider": None,
            "reusable": None,
            "log_scale": True,
        }

        editing_id: dict[str, Optional[int]] = {"id": None}

        # Add / Edit Vehicle Dialog
        with ui.dialog() as edit_dialog, ui.card().classes("w-full max-w-lg p-5 gap-2.5"):
            dialog_title = ui.label("Add Launch Vehicle").classes("text-base font-bold")
            in_vehicle = ui.input(label="Vehicle Name *").props("outlined dense").classes("w-full")
            in_provider = ui.input(label="Provider *").props("outlined dense").classes("w-full")
            with ui.row().classes("w-full gap-2.5"):
                in_leo = ui.input(label="Payload LEO (kg)", placeholder="e.g., 16667").props(
                    "outlined dense"
                ).classes("flex-1")
                in_gto = ui.input(label="Payload GTO (kg)", placeholder="optional").props(
                    "outlined dense"
                ).classes("flex-1")
                in_price = ui.input(label="Price ($M USD)", placeholder="e.g., 70").props(
                    "outlined dense"
                ).classes("flex-1")
            in_reusable = ui.select(
                options=["Expendable", "Partial (1st stage)", "Partial (experimental)", "Full"],
                label="Reusability",
                value="Partial (1st stage)",
            ).props("outlined dense").classes("w-full")
            in_notes = ui.textarea(label="Notes / Source").props("outlined rows=3").classes("w-full")
            with ui.row().classes("w-full justify-end gap-2 mt-2"):
                ui.button("Cancel", on_click=edit_dialog.close).props("flat no-caps")
                ui.button("Save", color="primary", on_click=lambda: _save_vehicle()).props(
                    "unelevated no-caps"
                )

        def _open_edit_dialog(row: Optional[dict[str, Any]] = None) -> None:
            if row:
                editing_id["id"] = int(row["id"])
                dialog_title.set_text("Edit Launch Vehicle Economics")
                in_vehicle.set_value(row["vehicle_name"])
                in_provider.set_value(row["provider"])
                in_leo.set_value(str(row["payload_leo_kg"]) if row.get("payload_leo_kg") is not None else "")
                in_gto.set_value(str(row["payload_gto_kg"]) if row.get("payload_gto_kg") is not None else "")
                in_price.set_value(
                    str(row["launch_price_usd_m"]) if row.get("launch_price_usd_m") is not None else ""
                )
                in_reusable.set_value(row.get("reusable") or "Expendable")
                in_notes.set_value(row.get("notes") or "")
            else:
                editing_id["id"] = None
                dialog_title.set_text("Add Launch Vehicle Economics")
                in_vehicle.set_value("")
                in_provider.set_value("")
                in_leo.set_value("")
                in_gto.set_value("")
                in_price.set_value("")
                in_reusable.set_value("Partial (1st stage)")
                in_notes.set_value("")
            edit_dialog.open()

        def _save_vehicle() -> None:
            try:
                leo = _parse_optional_float(in_leo.value)
                gto = _parse_optional_float(in_gto.value)
                price = _parse_optional_float(in_price.value)
                if editing_id["id"] is not None:
                    update_vehicle_economics(
                        econ_id=editing_id["id"],
                        vehicle_name=in_vehicle.value or "",
                        provider=in_provider.value or "",
                        payload_leo_kg=leo,
                        payload_gto_kg=gto,
                        launch_price_usd_m=price,
                        reusable=in_reusable.value,
                        notes=in_notes.value,
                    )
                    ui.notify("Vehicle updated.", type="positive")
                else:
                    create_vehicle_economics(
                        vehicle_name=in_vehicle.value or "",
                        provider=in_provider.value or "",
                        payload_leo_kg=leo,
                        payload_gto_kg=gto,
                        launch_price_usd_m=price,
                        reusable=in_reusable.value,
                        notes=in_notes.value,
                    )
                    ui.notify("Vehicle added.", type="positive")
            except Exception as exc:
                ui.notify(f"Error saving vehicle: {exc}", type="negative")
                return
            edit_dialog.close()
            render_all()

        with ui.column().classes("w-full max-w-[1600px] mx-auto p-4 gap-4"):
            # Top Control Bar
            with ui.card().classes("w-full p-3.5"):
                with ui.row().classes("w-full items-center justify-between flex-wrap gap-3"):
                    with ui.row().classes("items-center gap-2"):
                        ui.icon("attach_money", size="24px").classes("text-sky-400")
                        ui.label("Cost / kg Launch Economics").classes("text-lg font-bold")

                    with ui.row().classes("items-center gap-2.5 flex-wrap"):
                        provider_sel = ui.select(
                            options={"all": "All Providers"},
                            value="all",
                            label="Provider",
                            on_change=lambda e: _set_filter(
                                "provider", None if e.value == "all" else e.value
                            ),
                        ).props("outlined dense options-dense").classes("w-44")

                        ui.switch(
                            "Log Scale",
                            value=True,
                            on_change=lambda e: _set_filter("log_scale", bool(e.value)),
                        ).props("dense")

                        ui.button(
                            "Add Vehicle",
                            icon="add",
                            on_click=lambda: _open_edit_dialog(None),
                        ).props("color=primary unelevated no-caps")

            # Scatter Chart Card
            chart_card = ui.card().classes("w-full p-4")
            # Editable Table Card
            table_card = ui.card().classes("w-full p-3 gap-0")

        def _set_filter(key: str, val: Any) -> None:
            state[key] = val
            render_all()

        def render_all() -> None:
            all_rows = list_vehicle_economics()
            providers = sorted({r["provider"] for r in all_rows if r.get("provider")})
            provider_sel.options = {"all": "All Providers", **{p: p for p in providers}}
            provider_sel.update()

            rows = list_vehicle_economics(provider=state["provider"], reusable=state["reusable"])

            # 1. ECharts Scatter Plot: Payload to LEO (kg) vs $/kg (zero overlapping labels!)
            chart_card.clear()
            raw_pts = []
            for r in rows:
                leo = r.get("payload_leo_kg")
                cpkg = r.get("cost_per_kg_leo")
                if leo and cpkg and leo > 0 and cpkg > 0:
                    raw_pts.append(
                        {
                            "name": r["vehicle_name"],
                            "leo": round(leo, 1),
                            "cpkg": round(cpkg, 1),
                            "provider": r["provider"],
                            "price": r.get("launch_price_usd_m"),
                        }
                    )

            # Sort by LEO payload ascending so we can alternate left/right/top/bottom positions for close neighbors
            raw_pts.sort(key=lambda p: p["leo"])
            max_leo = max((p["leo"] for p in raw_pts), default=1.0)
            scatter_pts = []
            import math

            for idx, p in enumerate(raw_pts):
                pos = "right"
                # If near the far right edge of the chart, place label on the left
                if p["leo"] >= max_leo * 0.65:
                    pos = "left"
                elif idx + 1 < len(raw_pts):
                    nxt = raw_pts[idx + 1]
                    # Check proximity in log space; if close neighbor to the right, put this label on the left
                    dx = abs(math.log10(max(nxt["leo"], 1)) - math.log10(max(p["leo"], 1)))
                    dy = abs(math.log10(max(nxt["cpkg"], 1)) - math.log10(max(p["cpkg"], 1)))
                    if dx < 0.35 and dy < 0.35:
                        pos = "left"

                scatter_pts.append(
                    {
                        "name": p["name"],
                        "value": [p["leo"], p["cpkg"]],
                        "label": {"position": pos},
                    }
                )

            with chart_card:
                ui.label("Payload to LEO (kg) vs. Cost per kg ($/kg)").classes(
                    "text-base font-bold mb-2"
                )
                if not scatter_pts:
                    ui.label("Add vehicles with both LEO Payload and Launch Price to plot.").classes(
                        "text-sm opacity-60 py-6"
                    )
                else:
                    axis_type = "log" if state["log_scale"] else "value"
                    ui.echart(
                        {
                            "animation": False,
                            "tooltip": {
                                "trigger": "item",
                                "backgroundColor": "rgba(15, 23, 42, 0.96)",
                                "borderColor": "#334155",
                                "textStyle": {"color": "#f8fafc"},
                                "formatter": "{b}<br/>LEO (kg), $/kg: {c}",
                            },
                            "grid": {"left": 85, "right": 95, "bottom": 52, "top": 32},
                            "xAxis": {
                                "type": axis_type,
                                "name": "Payload to LEO (kg)",
                                "nameLocation": "middle",
                                "nameGap": 32,
                                "nameTextStyle": {"color": "#94a3b8"},
                                "axisLabel": {"color": "#cbd5e1"},
                                "splitLine": {"lineStyle": {"color": "rgba(148,163,184,0.14)"}},
                            },
                            "yAxis": {
                                "type": axis_type,
                                "name": "$ / kg (LEO)",
                                "nameTextStyle": {"color": "#94a3b8"},
                                "axisLabel": {"color": "#cbd5e1"},
                                "splitLine": {"lineStyle": {"color": "rgba(148,163,184,0.14)"}},
                            },
                            "series": [
                                {
                                    "type": "scatter",
                                    "symbolSize": 13,
                                    "data": scatter_pts,
                                    "label": {
                                        "show": True,
                                        "formatter": "{b}",
                                        "distance": 10,
                                        "color": "#f1f5f9",
                                        "backgroundColor": "rgba(15, 23, 42, 0.82)",
                                        "padding": [3, 6],
                                        "borderRadius": 4,
                                        "fontSize": 12,
                                    },
                                    "labelLayout": {
                                        "hideOverlap": False,
                                        "moveOverlap": "shiftY",
                                    },
                                    "itemStyle": {
                                        "color": "#38bdf8",
                                        "borderColor": "#e0f2fe",
                                        "borderWidth": 1.5,
                                    },
                                }
                            ],
                        }
                    ).classes("w-full h-72")

            # 2. Editable Sortable Table
            econ_sort: dict[str, Any] = state.setdefault("sort", {"col": "cost_per_kg_leo", "desc": False})

            def _toggle_econ_sort(col_key: str) -> None:
                if econ_sort["col"] == col_key:
                    econ_sort["desc"] = not econ_sort["desc"]
                else:
                    econ_sort["col"] = col_key
                    econ_sort["desc"] = False
                render_all()

            def _econ_sort_key(r: dict[str, Any]) -> Any:
                col = econ_sort["col"]
                v = r.get(col)
                if col in ("payload_leo_kg", "launch_price_usd_m", "cost_per_kg_leo"):
                    return (v is None, float(v) if v is not None else 0.0)
                return (0, str(v or "").lower())

            sorted_rows = sorted(rows, key=_econ_sort_key, reverse=bool(econ_sort["desc"]))

            def _ehdr(lbl: str, key: str, cls: str) -> None:
                is_act = econ_sort["col"] == key
                arrow = (" ▼" if econ_sort["desc"] else " ▲") if is_act else ""
                c_cls = "text-sky-400 opacity-100" if is_act else "hover:text-sky-300"
                ui.label(f"{lbl}{arrow}").classes(f"{cls} cursor-pointer select-none {c_cls}").on(
                    "click", lambda _, k=key: _toggle_econ_sort(k)
                )

            table_card.clear()
            with table_card:
                with ui.row().classes(
                    "w-full items-center gap-3 px-3 py-2 text-xs font-semibold uppercase tracking-wide "
                    "opacity-75 border-b border-gray-700/40 flex-nowrap"
                ):
                    _ehdr("Vehicle", "vehicle_name", "flex-1 min-w-[200px]")
                    _ehdr("LEO (kg)", "payload_leo_kg", "w-24 text-right shrink-0")
                    _ehdr("Price ($M)", "launch_price_usd_m", "w-24 text-right shrink-0")
                    _ehdr("$/kg LEO", "cost_per_kg_leo", "w-32 pr-5 text-right shrink-0")
                    _ehdr("Reusability", "reusable", "w-44 pl-2 shrink-0")
                    ui.label("Actions").classes("w-20 text-right shrink-0")

                for r in sorted_rows:
                    leo_str = f"{r['payload_leo_kg']:,.0f}" if r.get("payload_leo_kg") else "—"
                    price_str = (
                        f"${r['launch_price_usd_m']:,.2f}M"
                        if r.get("launch_price_usd_m") is not None
                        else "—"
                    )
                    cpkg_str = (
                        f"${r['cost_per_kg_leo']:,.0f}/kg"
                        if r.get("cost_per_kg_leo") is not None
                        else "—"
                    )
                    with ui.row().classes(
                        "quiet-row w-full items-center gap-3 px-3 py-2.5 border-b border-gray-700/20 "
                        "hover:bg-white/5 flex-nowrap"
                    ):
                        with ui.row().classes("items-center gap-2.5 flex-1 min-w-[200px] flex-nowrap"):
                            render_source_logo(r["provider"], size_px=22, with_tooltip=True)
                            with ui.column().classes("gap-0 min-w-0"):
                                ui.label(r["vehicle_name"]).classes("text-sm font-semibold truncate")
                                if r.get("notes"):
                                    ui.label(r["notes"]).classes("text-xs opacity-55 truncate max-w-md")

                        ui.label(leo_str).classes("w-24 text-right text-sm font-mono shrink-0")
                        ui.label(price_str).classes("w-24 text-right text-sm font-mono shrink-0")
                        ui.label(cpkg_str).classes(
                            "w-32 pr-5 text-right text-sm font-mono font-bold text-sky-400 shrink-0"
                        )
                        ui.label(r.get("reusable") or "—").classes(
                            "w-44 pl-2 text-xs opacity-75 truncate shrink-0"
                        )

                        with ui.row().classes("row-actions w-20 justify-end gap-0.5 shrink-0"):
                            ui.button(
                                icon="edit",
                                on_click=lambda row=r: _open_edit_dialog(row),
                            ).props('flat round dense size=sm color=primary title="Edit"')
                            ui.button(
                                icon="delete",
                                on_click=lambda eid=r["id"]: (
                                    delete_vehicle_economics(eid),
                                    ui.notify("Vehicle deleted.", type="info"),
                                    render_all(),
                                ),
                            ).props('flat round dense size=sm color=negative title="Delete"')

        render_all()

    if register_route:
        ui.page("/economics")(economics_page)
    return economics_page
