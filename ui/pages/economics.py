"""Cost/kg Launch Economics Database & Scatter Chart (/economics)."""

import math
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
            "y_metric": "cost_per_kg_leo",  # cost_per_kg_leo | launch_price_usd_m
            "show_labels": True,
            "show_trendline": False,
            "color_by_reuse": True,
            "excluded_ids": set(),          # temporarily hidden from chart (not deleted!)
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
                            with_input=True,
                            label="Provider",
                            on_change=lambda e: _set_filter(
                                "provider", None if e.value == "all" else e.value
                            ),
                        ).props("outlined dense options-dense input-debounce=0").classes("w-44")

                        reuse_sel = ui.select(
                            options={
                                "all": "All Reusability",
                                "Full": "Full",
                                "Partial (1st stage)": "Partial (1st stage)",
                                "Partial (experimental)": "Partial (experimental)",
                                "Expendable": "Expendable",
                            },
                            value="all",
                            label="Reusability",
                            on_change=lambda e: _set_filter(
                                "reusable", None if e.value == "all" else e.value
                            ),
                        ).props("outlined dense options-dense").classes("w-44")

                        ui.select(
                            options={
                                "cost_per_kg_leo": "$ / kg (LEO)",
                                "launch_price_usd_m": "Launch Price ($M)",
                            },
                            value="cost_per_kg_leo",
                            label="Y-Axis",
                            on_change=lambda e: _set_filter("y_metric", e.value or "cost_per_kg_leo"),
                        ).props("outlined dense options-dense").classes("w-40")

                        ui.button(
                            "Add Vehicle",
                            icon="add",
                            on_click=lambda: _open_edit_dialog(None),
                        ).props("color=primary unelevated no-caps")

                with ui.row().classes(
                    "w-full items-center gap-4 flex-wrap pt-2.5 mt-2.5 border-t border-white/10"
                ):
                    ui.switch(
                        "Log Scale",
                        value=True,
                        on_change=lambda e: _set_filter("log_scale", bool(e.value)),
                    ).props("dense")
                    ui.switch(
                        "Color by Reusability",
                        value=True,
                        on_change=lambda e: _set_filter("color_by_reuse", bool(e.value)),
                    ).props("dense")
                    ui.switch(
                        "Trendline",
                        value=False,
                        on_change=lambda e: _set_filter("show_trendline", bool(e.value)),
                    ).props("dense")
                    ui.switch(
                        "Labels",
                        value=True,
                        on_change=lambda e: _set_filter("show_labels", bool(e.value)),
                    ).props("dense")
                    ui.label("Tip: click any point on the chart (or the eye icon below) to temporarily exclude it.").classes(
                        "text-xs opacity-55 ml-auto"
                    )

            # Scatter Chart Card
            chart_card = ui.card().classes("w-full p-4")
            # Editable Table Card
            table_card = ui.card().classes("w-full p-3 gap-0")

        def _set_filter(key: str, val: Any) -> None:
            state[key] = val
            render_all()

        def _toggle_exclude(vid: int, vname: Optional[str] = None) -> None:
            ex = state["excluded_ids"]
            if vid in ex:
                ex.remove(vid)
                if vname:
                    ui.notify(f"Restored {vname} to plot.", type="info")
            else:
                ex.add(vid)
                if vname:
                    ui.notify(f"Temporarily excluded {vname} from plot.", type="info")
            render_all()

        def _restore_all_excluded() -> None:
            if state["excluded_ids"]:
                state["excluded_ids"].clear()
                render_all()

        def _reuse_bucket(reusable_str: str) -> str:
            low = (reusable_str or "").lower()
            if "full" in low:
                return "Full Reuse"
            if "partial" in low:
                return "Partial Reuse"
            return "Expendable"

        def render_all() -> None:
            all_rows = list_vehicle_economics()
            providers = sorted({r["provider"] for r in all_rows if r.get("provider")})
            provider_sel.options = {"all": "All Providers", **{p: p for p in providers}}
            provider_sel.update()

            rows = list_vehicle_economics(provider=state["provider"], reusable=state["reusable"])
            excluded_ids: set[int] = state["excluded_ids"]
            y_key = state["y_metric"]
            y_label = "$ / kg (LEO)" if y_key == "cost_per_kg_leo" else "Launch Price ($M)"

            # 1. ECharts Scatter Plot: Payload to LEO (kg) vs selected Y metric
            chart_card.clear()
            raw_pts = []
            for r in rows:
                if int(r["id"]) in excluded_ids:
                    continue
                leo = r.get("payload_leo_kg")
                y_val = r.get(y_key)
                if leo and y_val and leo > 0 and y_val > 0:
                    raw_pts.append(
                        {
                            "id": int(r["id"]),
                            "name": r["vehicle_name"],
                            "leo": round(float(leo), 1),
                            "yval": round(float(y_val), 2),
                            "cpkg": round(float(r.get("cost_per_kg_leo") or 0), 1),
                            "provider": r.get("provider") or "",
                            "price": r.get("launch_price_usd_m"),
                            "reusable": r.get("reusable") or "",
                            "bucket": _reuse_bucket(r.get("reusable") or ""),
                        }
                    )

            # Sort by LEO payload ascending so we can alternate left/right positions for close neighbors
            raw_pts.sort(key=lambda p: p["leo"])
            max_leo = max((p["leo"] for p in raw_pts), default=1.0)
            scatter_pts = []
            for idx, p in enumerate(raw_pts):
                pos = "right"
                if p["leo"] >= max_leo * 0.65:
                    pos = "left"
                elif idx + 1 < len(raw_pts):
                    nxt = raw_pts[idx + 1]
                    dx = abs(math.log10(max(nxt["leo"], 1)) - math.log10(max(p["leo"], 1)))
                    dy = abs(math.log10(max(nxt["yval"], 1)) - math.log10(max(p["yval"], 1)))
                    if dx < 0.35 and dy < 0.35:
                        pos = "left"

                scatter_pts.append(
                    {
                        "id": p["id"],
                        "name": p["name"],
                        "value": [p["leo"], p["yval"]],
                        "cpkg": p["cpkg"],
                        "provider": p["provider"],
                        "price": p["price"],
                        "reusable": p["reusable"],
                        "bucket": p["bucket"],
                        "label": {"position": pos},
                    }
                )

            with chart_card:
                with ui.row().classes("w-full items-center justify-between flex-wrap gap-2 mb-2"):
                    ui.label(f"Payload to LEO (kg) vs. {y_label}").classes("text-base font-bold")
                    if excluded_ids:
                        ex_rows = [r for r in all_rows if int(r["id"]) in excluded_ids]
                        with ui.row().classes("items-center gap-1.5 flex-wrap"):
                            ui.label("Excluded:").classes("text-xs opacity-65")
                            for er in ex_rows:
                                ui.button(
                                    er["vehicle_name"],
                                    icon="close",
                                    on_click=lambda vid=int(er["id"]), vn=er["vehicle_name"]: _toggle_exclude(vid, vn),
                                ).props("outline dense no-caps size=xs color=amber").classes("px-2")
                            ui.button(
                                "Show All",
                                on_click=_restore_all_excluded,
                            ).props("flat dense no-caps size=xs color=sky")

                if not scatter_pts:
                    ui.label("No visible vehicles to plot. Restore excluded points or add vehicles.").classes(
                        "text-sm opacity-60 py-6"
                    )
                else:
                    axis_type = "log" if state["log_scale"] else "value"
                    lbl_cfg = {
                        "show": bool(state["show_labels"]),
                        "formatter": "{b}",
                        "distance": 10,
                        "color": "#f1f5f9",
                        "backgroundColor": "rgba(15, 23, 42, 0.82)",
                        "padding": [3, 6],
                        "borderRadius": 4,
                        "fontSize": 12,
                    }
                    lbl_layout = {"hideOverlap": False, "moveOverlap": "shiftY"}

                    bucket_colors = {
                        "Full Reuse": ("#22c55e", "#bbf7d0"),
                        "Partial Reuse": ("#38bdf8", "#e0f2fe"),
                        "Expendable": ("#f59e0b", "#fef3c7"),
                    }
                    series_list: list[dict[str, Any]] = []
                    if state["color_by_reuse"]:
                        for bname in ("Full Reuse", "Partial Reuse", "Expendable"):
                            bpts = [pt for pt in scatter_pts if pt["bucket"] == bname]
                            if not bpts:
                                continue
                            fill_c, border_c = bucket_colors[bname]
                            series_list.append(
                                {
                                    "name": bname,
                                    "type": "scatter",
                                    "symbolSize": 13,
                                    "data": bpts,
                                    "label": lbl_cfg,
                                    "labelLayout": lbl_layout,
                                    "itemStyle": {
                                        "color": fill_c,
                                        "borderColor": border_c,
                                        "borderWidth": 1.5,
                                    },
                                }
                            )
                    else:
                        series_list.append(
                            {
                                "name": "Vehicles",
                                "type": "scatter",
                                "symbolSize": 13,
                                "data": scatter_pts,
                                "label": lbl_cfg,
                                "labelLayout": lbl_layout,
                                "itemStyle": {
                                    "color": "#38bdf8",
                                    "borderColor": "#e0f2fe",
                                    "borderWidth": 1.5,
                                },
                            }
                        )

                    # Optional OLS Trendline (power-law in log-log space, linear in linear space)
                    if state["show_trendline"] and len(raw_pts) >= 2:
                        xs = [p["leo"] for p in raw_pts]
                        ys = [p["yval"] for p in raw_pts]
                        if state["log_scale"]:
                            lx = [math.log10(x) for x in xs]
                            ly = [math.log10(y) for y in ys]
                        else:
                            lx, ly = xs, ys
                        n = len(lx)
                        mx = sum(lx) / n
                        my = sum(ly) / n
                        denom = sum((x - mx) ** 2 for x in lx)
                        if denom > 1e-9:
                            slope = sum((x - mx) * (y - my) for x, y in zip(lx, ly)) / denom
                            intercept = my - slope * mx
                            x_min, x_max = min(xs), max(xs)
                            trend_pts = []
                            for step in range(25):
                                t = step / 24.0
                                if state["log_scale"]:
                                    xv = 10 ** (math.log10(x_min) + t * (math.log10(x_max) - math.log10(x_min)))
                                    yv = 10 ** (slope * math.log10(xv) + intercept)
                                else:
                                    xv = x_min + t * (x_max - x_min)
                                    yv = slope * xv + intercept
                                if yv > 0:
                                    trend_pts.append([round(xv, 1), round(yv, 2)])
                            series_list.append(
                                {
                                    "name": "Trendline",
                                    "type": "line",
                                    "showSymbol": False,
                                    "silent": True,
                                    "data": trend_pts,
                                    "lineStyle": {
                                        "color": "#94a3b8",
                                        "width": 1.8,
                                        "type": "dashed",
                                    },
                                }
                            )

                    chart_opt: dict[str, Any] = {
                        "animation": False,
                        "tooltip": {
                            "trigger": "item",
                            "confine": True,
                            "backgroundColor": "rgba(15, 23, 42, 0.96)",
                            "borderColor": "#38bdf8",
                            "borderWidth": 1,
                            "padding": [10, 12],
                            "textStyle": {"color": "#f8fafc", "fontSize": 12},
                            ":formatter": (
                                "(p) => {"
                                " const d = p.data || {};"
                                " if (!d.name) return '';"
                                " const v = d.value || [];"
                                " const leo = Number(v[0] || 0).toLocaleString(undefined, { maximumFractionDigits: 0 });"
                                " const cpkg = Number(d.cpkg || 0).toLocaleString(undefined, { maximumFractionDigits: 0 });"
                                " const price = d.price != null ? `$${Number(d.price).toLocaleString(undefined, { maximumFractionDigits: 1 })}M` : '—';"
                                " const prov = d.provider ? `<div style='font-size:11px;opacity:0.7;margin-bottom:6px;'>${d.provider}</div>` : '';"
                                " const reus = d.reusable ? `<div style='display:flex;justify-content:space-between;gap:16px;margin-top:2px;'><span style='opacity:0.7;'>Reusability</span><span style='font-weight:600;'>${d.reusable}</span></div>` : '';"
                                " return `<div style='min-width:195px;'>"
                                "   <div style='font-weight:700;font-size:13px;'>${d.name}</div>${prov}"
                                "   <div style='display:flex;justify-content:space-between;gap:16px;'><span style='opacity:0.7;'>Payload (LEO)</span><span style='font-family:monospace;font-weight:600;'>${leo} kg</span></div>"
                                "   <div style='display:flex;justify-content:space-between;gap:16px;margin-top:2px;'><span style='opacity:0.7;'>Launch Price</span><span style='font-family:monospace;font-weight:600;'>${price}</span></div>"
                                "   <div style='display:flex;justify-content:space-between;gap:16px;margin-top:2px;'><span style='opacity:0.7;'>Cost / kg</span><span style='font-family:monospace;font-weight:700;color:#38bdf8;'>$${cpkg} / kg</span></div>"
                                "   ${reus}"
                                "   <div style='font-size:10px;opacity:0.5;margin-top:6px;'>Click point to temporarily exclude</div>"
                                " </div>`;"
                                "}"
                            ),
                        },
                        "grid": {
                            "left": 85,
                            "right": 95,
                            "bottom": 88 if state["color_by_reuse"] else 52,
                            "top": 32,
                        },
                        "xAxis": {
                            "type": axis_type,
                            "name": "Payload to LEO (kg)",
                            "nameLocation": "middle",
                            "nameGap": 30,
                            "nameTextStyle": {"color": "#94a3b8"},
                            "axisLabel": {"color": "#cbd5e1"},
                            "splitLine": {"lineStyle": {"color": "rgba(148,163,184,0.14)"}},
                        },
                        "yAxis": {
                            "type": axis_type,
                            "name": y_label,
                            "nameTextStyle": {"color": "#94a3b8"},
                            "axisLabel": {"color": "#cbd5e1"},
                            "splitLine": {"lineStyle": {"color": "rgba(148,163,184,0.14)"}},
                        },
                        "series": series_list,
                    }
                    if state["color_by_reuse"]:
                        chart_opt["legend"] = {
                            "bottom": 4,
                            "left": "center",
                            "itemGap": 18,
                            "backgroundColor": "rgba(15, 23, 42, 0.72)",
                            "borderColor": "rgba(148, 163, 184, 0.25)",
                            "borderWidth": 1,
                            "borderRadius": 6,
                            "padding": [5, 14],
                            "textStyle": {"color": "#e2e8f0", "fontSize": 12},
                        }

                    def _on_point_click(ev: Any) -> None:
                        d = getattr(ev, "data", None)
                        if isinstance(d, dict) and d.get("id") is not None:
                            _toggle_exclude(int(d["id"]), str(d.get("name") or ""))

                    ui.echart(chart_opt, on_point_click=_on_point_click).classes("w-full h-96")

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
                    ui.label("Actions").classes("w-28 text-right shrink-0")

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
                    is_excluded = int(r["id"]) in excluded_ids
                    row_op = "opacity-45" if is_excluded else ""
                    with ui.row().classes(
                        f"quiet-row w-full items-center gap-3 px-3 py-2.5 border-b border-gray-700/20 "
                        f"hover:bg-white/5 flex-nowrap {row_op}"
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

                        with ui.row().classes("row-actions w-28 justify-end gap-0.5 shrink-0"):
                            ui.button(
                                icon="visibility_off" if is_excluded else "visibility",
                                on_click=lambda vid=int(r["id"]), vn=r["vehicle_name"]: _toggle_exclude(vid, vn),
                            ).props(
                                f'flat round dense size=sm color={"amber" if is_excluded else "grey-5"} '
                                f'title="{"Restore to plot" if is_excluded else "Temporarily exclude from plot"}"'
                            )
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
