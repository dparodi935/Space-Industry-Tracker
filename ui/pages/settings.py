"""Settings page: RSS Feed Manager, Entities Manager, LL2 Dev/Prod Toggle, CSV Export."""

import asyncio
from datetime import datetime
from typing import Any, Optional

from nicegui import ui

from config import ARTICLE_IMAGES_DIR, DB_PATH, ENTITY_TYPES, EXPORT_DIR
from db.connection import vacuum_db
from services.rss_fetcher import compress_existing_article_images
from db.repository import (
    create_entity,
    create_feed,
    delete_entity,
    delete_feed,
    export_articles_csv_bytes,
    export_notes_csv_bytes,
    get_setting,
    list_entities,
    list_feeds,
    set_setting,
    toggle_feed,
    update_entity,
    update_feed,
)
from services.scheduler import (
    run_gcat_sync_now,
    run_launchlog_sync_now,
    run_ll2_sync_now,
    run_rss_sync_now,
    run_watchers_sync_now,
    run_x_sync_now,
)
from services.notifier import (
    load_notification_config,
    save_notification_config,
    send_windows_toast,
)
from services.x_client import load_x_accounts, parse_tracked_handles, save_x_accounts
from ui.layout import build_layout


def register_settings_page(register_route: bool = True) -> Any:
    def settings_page(quick_capture: Optional[Any] = None) -> None:
        if quick_capture is None:
            build_layout(page_title="Settings", active_route="/settings")

        with ui.column().classes("w-full max-w-6xl mx-auto p-4 gap-5"):
            # ---------------------------------------------------------------
            # 1. Sync Controls & Launch Library 2 Mode
            # ---------------------------------------------------------------
            with ui.card().classes("w-full p-4"):
                with ui.row().classes("items-center gap-2 mb-3"):
                    ui.icon("sync", size="22px").classes("text-sky-400")
                    ui.label("Sync Controls & Launch Library 2").classes("text-base font-bold")

                current_ll2 = get_setting("ll2_mode", "dev") or "dev"

                def _on_ll2_mode_change(e: Any) -> None:
                    set_setting("ll2_mode", e.value)
                    ui.notify(f"Launch Library 2 mode set to '{e.value}'.", type="info")

                with ui.row().classes("w-full items-center justify-between flex-wrap gap-4"):
                    with ui.column().classes("gap-1"):
                        ui.label("Launch Library 2 Endpoint Mode").classes("text-sm font-medium")
                        ui.label(
                            "Use Development (lldev) while testing; Production (ll) enforces a 15 req/hr unauthenticated limit."
                        ).classes("text-xs opacity-70")
                        ui.toggle(
                            {"dev": "Development (lldev)", "prod": "Production (ll)"},
                            value=current_ll2,
                            on_change=_on_ll2_mode_change,
                        ).props("unelevated no-caps toggle-color=primary text-color=grey-4").classes(
                            "segmented-pill"
                        )

                    with ui.row().classes("gap-2 flex-wrap"):
                        sync_ll2_btn = ui.button("Sync Launches", icon="rocket_launch").props(
                            "outline dense no-caps color=primary"
                        ).classes("px-3")
                        sync_rss_btn = ui.button("Sync RSS Feeds", icon="rss_feed").props(
                            "outline dense no-caps color=primary"
                        ).classes("px-3")
                        sync_watchers_btn = ui.button(
                            "Sync Company Watchers", icon="travel_explore"
                        ).props("outline dense no-caps color=primary").classes("px-3")
                        sync_gcat_btn = ui.button(
                            "Sync GCAT Catalog", icon="cloud_download"
                        ).props("outline dense no-caps color=primary").classes("px-3")
                        sync_hist_btn = ui.button(
                            "Sync Launch History", icon="history"
                        ).props("outline dense no-caps color=primary").classes("px-3")

                async def _sync_ll2() -> None:
                    sync_ll2_btn.disable()
                    try:
                        res = await run_ll2_sync_now()
                        if res["ok"]:
                            ui.notify(
                                f"Synced {res['count']} launches ({res['mode']}).", type="positive"
                            )
                        else:
                            ui.notify(f"LL2 sync failed: {res['error']}", type="warning")
                    finally:
                        sync_ll2_btn.enable()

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
                            ui.notify("RSS sync failed/offline.", type="warning")
                        render_feeds()
                    finally:
                        sync_rss_btn.enable()

                async def _sync_watchers() -> None:
                    sync_watchers_btn.disable()
                    try:
                        res = await run_watchers_sync_now()
                        if res["ok"]:
                            ui.notify(
                                f"Synced {res['watchers_ok']} company watchers · {res['inserted']} new updates.",
                                type="positive",
                            )
                        else:
                            ui.notify("Company watchers sync failed/offline.", type="warning")
                    finally:
                        sync_watchers_btn.enable()

                async def _sync_gcat() -> None:
                    sync_gcat_btn.disable()
                    try:
                        res = await run_gcat_sync_now()
                        if res["ok"]:
                            ui.notify(f"Imported {res['count']:,} GCAT objects.", type="positive")
                        else:
                            ui.notify(f"GCAT sync failed/offline: {res['error']}", type="warning")
                    finally:
                        sync_gcat_btn.enable()

                async def _sync_hist() -> None:
                    sync_hist_btn.disable()
                    try:
                        res = await run_launchlog_sync_now()
                        if res["ok"]:
                            ui.notify(
                                f"Imported {res['count']:,} historical launches (1957–present).",
                                type="positive",
                            )
                        else:
                            ui.notify(f"History sync failed/offline: {res['error']}", type="warning")
                    finally:
                        sync_hist_btn.enable()

                sync_ll2_btn.on_click(_sync_ll2)
                sync_rss_btn.on_click(_sync_rss)
                sync_watchers_btn.on_click(_sync_watchers)
                sync_gcat_btn.on_click(_sync_gcat)
                sync_hist_btn.on_click(_sync_hist)

            # ---------------------------------------------------------------
            # 1b. X / Twitter Integration (TwitterAPI.io)
            # ---------------------------------------------------------------
            with ui.card().classes("w-full p-4 gap-3"):
                with ui.row().classes("w-full items-center justify-between flex-wrap gap-2"):
                    with ui.row().classes("items-center gap-2"):
                        ui.icon("alternate_email", size="22px").classes("text-sky-400")
                        ui.label("X / Twitter Integration (TwitterAPI.io)").classes(
                            "text-base font-bold"
                        )

                    with ui.row().classes("items-center gap-3"):
                        x_calls_lbl = ui.badge(
                            f"API Calls: {get_setting('x_api_calls', '0')}", color="grey-8"
                        ).classes("text-xs px-2 py-1")
                        x_credits_lbl = ui.badge(
                            f"Est. Credits: {get_setting('x_api_credits_spent', '0')}",
                            color="amber-9",
                        ).classes("text-xs px-2 py-1")

                ui.label(
                    "Paste your TwitterAPI.io X-API-Key below (stored locally in SQLite). "
                    "Add handles whenever you're ready, one per line or comma-separated."
                ).classes("text-xs opacity-70")

                with ui.row().classes("w-full gap-3 flex-wrap"):
                    x_key_in = ui.input(
                        label="TwitterAPI.io X-API-Key",
                        value=get_setting("x_api_key", "") or "",
                        password=True,
                        password_toggle_button=True,
                    ).props("outlined dense").classes("flex-1 min-w-[260px]")

                    x_interval_in = ui.number(
                        label="Poll Interval (minutes)",
                        value=int(get_setting("x_poll_interval_minutes", "60") or 60),
                        min=15,
                        max=1440,
                    ).props("outlined dense").classes("w-44")

                x_handles_in = ui.textarea(
                    label="Tracked X Handles (manage per-account Replies / Retweets in X Feed)",
                    value=get_setting("x_tracked_handles", "") or "",
                    placeholder="e.g., SpaceX, RocketLab, SciGuySpace",
                ).props("outlined rows=3").classes("w-full")

                def _save_x_settings() -> None:
                    set_setting("x_api_key", (x_key_in.value or "").strip())
                    set_setting(
                        "x_poll_interval_minutes", str(max(15, int(x_interval_in.value or 60)))
                    )
                    # Preserve per-account Replies/Retweets flags while syncing handles list
                    existing_map = {a["handle"].lower(): a for a in load_x_accounts()}
                    new_handles = parse_tracked_handles(x_handles_in.value or "")
                    merged = []
                    for h in new_handles:
                        prev = existing_map.get(h.lower())
                        merged.append(
                            prev
                            if prev
                            else {
                                "handle": h,
                                "include_replies": False,
                                "include_retweets": False,
                                "enabled": True,
                            }
                        )
                    save_x_accounts(merged)
                    ui.notify("X / TwitterAPI.io settings saved locally.", type="positive")

                def _reset_x_spend() -> None:
                    set_setting("x_api_calls", "0")
                    set_setting("x_api_credits_spent", "0")
                    x_calls_lbl.set_text("API Calls: 0")
                    x_credits_lbl.set_text("Est. Credits: 0")
                    ui.notify("X API spend counter reset.", type="info")

                async def _sync_x() -> None:
                    _save_x_settings()
                    sync_x_btn.disable()
                    try:
                        res = await run_x_sync_now()
                        x_calls_lbl.set_text(f"API Calls: {get_setting('x_api_calls', '0')}")
                        x_credits_lbl.set_text(
                            f"Est. Credits: {get_setting('x_api_credits_spent', '0')}"
                        )
                        if res["ok"]:
                            ui.notify(
                                f"Synced {res.get('accounts_checked', 0)} account(s) in "
                                f"{res.get('calls', 0)} call(s) · {res.get('inserted', 0)} new posts "
                                f"({res.get('credits_used', 0)} credits).",
                                type="positive",
                            )
                        else:
                            ui.notify(res.get("error") or "X sync skipped/failed.", type="warning")
                    finally:
                        sync_x_btn.enable()

                with ui.row().classes("w-full items-center justify-between flex-wrap gap-2"):
                    with ui.row().classes("gap-2"):
                        ui.button(
                            "Reset Spend Counter", icon="restart_alt", on_click=_reset_x_spend
                        ).props("outline dense no-caps color=grey-5")
                        ui.button(
                            "Per-Account Replies / Retweets",
                            icon="manage_accounts",
                            on_click=lambda: ui.navigate.to("/x"),
                        ).props("outline dense no-caps color=sky")
                    with ui.row().classes("gap-2"):
                        ui.button("Save X Settings", icon="save", on_click=_save_x_settings).props(
                            "color=primary unelevated no-caps"
                        )
                        sync_x_btn = ui.button(
                            "Sync X Posts Now", icon="sync", on_click=_sync_x
                        ).props("outline no-caps color=primary")

            # ---------------------------------------------------------------
            # 1c. Windows Native Notifications
            # ---------------------------------------------------------------
            ncfg = load_notification_config()
            all_feed_names = [f["name"] for f in list_feeds(enabled_only=False)]
            with ui.card().classes("w-full p-4 gap-3"):
                with ui.row().classes("w-full items-center justify-between flex-wrap gap-2"):
                    with ui.row().classes("items-center gap-2"):
                        ui.icon("notifications_active", size="22px").classes("text-sky-400")
                        ui.label("Windows Notifications").classes("text-base font-bold")
                    with ui.row().classes("items-center gap-3"):
                        n_enabled = ui.switch("Enabled", value=bool(ncfg.get("enabled", True)))
                        ui.button(
                            "Send Test Toast",
                            icon="notifications",
                            on_click=lambda: (
                                ui.notify("Test notification sent!", type="positive")
                                if send_windows_toast(
                                    title="Space Monitor — Test Notification",
                                    message="Windows toast notifications are active and working.",
                                    sound_override=n_sound.value or "default",
                                    bypass_quiet_hours=True,
                                )
                                else ui.notify("Could not send Windows toast.", type="warning")
                            ),
                        ).props("outline dense no-caps color=sky")

                # General sound, digest threshold, quiet hours
                with ui.row().classes("w-full items-center gap-3 flex-wrap"):
                    n_sound = ui.select(
                        {"default": "Default Sound", "reminder": "Reminder Chime", "silent": "Silent"},
                        value=ncfg.get("sound") or "default",
                        label="Alert Sound",
                    ).props("outlined dense options-dense").classes("w-40")

                    n_max_sync = ui.select(
                        {1: "1 (always digest)", 2: "2", 3: "3", 5: "5"},
                        value=int(ncfg.get("max_per_sync") or 3),
                        label="Max Toasts / Sync",
                    ).props("outlined dense options-dense").classes("w-40")

                    n_quiet_on = ui.switch(
                        "Quiet Hours", value=bool(ncfg.get("quiet_hours_enabled", False))
                    )
                    n_quiet_start = ui.input(
                        label="Start (24h)", value=str(ncfg.get("quiet_start") or "23:00")
                    ).props("outlined dense").classes("w-28")
                    n_quiet_end = ui.input(
                        label="End (24h)", value=str(ncfg.get("quiet_end") or "07:00")
                    ).props("outlined dense").classes("w-28")

                ui.separator().classes("opacity-25")

                # Launch Alerts subsection
                with ui.column().classes("w-full gap-2"):
                    with ui.row().classes("items-center gap-3 flex-wrap"):
                        ui.icon("rocket_launch", size="18px").classes("text-sky-400")
                        ui.label("Launch Countdown Alerts").classes("text-sm font-bold")
                        n_ln_on = ui.switch("Enable", value=bool(ncfg.get("launches_enabled", True)))
                        n_ln_star = ui.switch(
                            "Starred Launches Only",
                            value=bool(ncfg.get("launches_starred_only", False)),
                        )

                    cur_leads = set(ncfg.get("launch_lead_minutes") or [30, 15])
                    with ui.row().classes("items-center gap-3 flex-wrap pl-1"):
                        ui.label("Notify before liftoff:").classes("text-xs opacity-75")
                        n_lead_60 = ui.checkbox("T-60 min", value=(60 in cur_leads)).props("dense")
                        n_lead_30 = ui.checkbox("T-30 min", value=(30 in cur_leads)).props("dense")
                        n_lead_15 = ui.checkbox("T-15 min", value=(15 in cur_leads)).props("dense")
                        n_lead_5 = ui.checkbox("T-5 min", value=(5 in cur_leads)).props("dense")
                        n_ln_prov = ui.input(
                            label="Provider / Rocket filter (optional)",
                            value=str(ncfg.get("launch_provider_filter") or ""),
                            placeholder="e.g. SpaceX, Ariane, Rocket Lab (blank = all)",
                        ).props("outlined dense clearable").classes("flex-1 min-w-[240px]")

                ui.separator().classes("opacity-25")

                # News & Press Releases Alerts subsection
                with ui.column().classes("w-full gap-2"):
                    with ui.row().classes("items-center gap-3 flex-wrap"):
                        ui.icon("newspaper", size="18px").classes("text-sky-400")
                        ui.label("News & Press Release Alerts").classes("text-sm font-bold")
                        n_news_on = ui.switch("News", value=bool(ncfg.get("news_enabled", True)))
                        n_pr_on = ui.switch(
                            "Press Releases", value=bool(ncfg.get("press_enabled", True))
                        )
                        n_news_mode = ui.select(
                            {"keywords": "Keyword Matches Only", "all": "All New Articles"},
                            value=ncfg.get("news_mode") or "keywords",
                            label="Trigger Mode",
                        ).props("outlined dense options-dense").classes("w-56")

                    with ui.row().classes("w-full items-center gap-3 flex-wrap"):
                        n_news_kw = ui.input(
                            label="Alert Keywords (comma-separated)",
                            value=str(ncfg.get("news_keywords") or ""),
                            placeholder="e.g. Starship, Ariane 6, Neutron, ESA, SpaceX",
                        ).props("outlined dense clearable").classes("flex-1 min-w-[240px]")

                        n_news_outlets = ui.select(
                            options=all_feed_names,
                            value=[o for o in (ncfg.get("news_outlets") or []) if o in all_feed_names],
                            multiple=True,
                            label="Limit to Outlets (optional)",
                        ).props("outlined dense options-dense use-chips clearable").classes(
                            "flex-1 min-w-[240px]"
                        )

                ui.separator().classes("opacity-25")

                # X Feed Alerts subsection
                with ui.column().classes("w-full gap-2"):
                    with ui.row().classes("items-center gap-3 flex-wrap"):
                        ui.icon("alternate_email", size="18px").classes("text-sky-400")
                        ui.label("X Feed Alerts").classes("text-sm font-bold")
                        n_x_on = ui.switch("Enable", value=bool(ncfg.get("x_enabled", True)))
                        n_x_mode = ui.select(
                            {
                                "priority": "Priority @handles (+ Keywords)",
                                "keywords": "Keyword Matches Only",
                                "all": "All Tracked Accounts",
                            },
                            value=ncfg.get("x_mode") or "priority",
                            label="Trigger Mode",
                        ).props("outlined dense options-dense").classes("w-64")

                    with ui.row().classes("w-full items-center gap-3 flex-wrap"):
                        n_x_prio = ui.input(
                            label="Priority @handles (comma-separated)",
                            value=str(ncfg.get("x_priority_handles") or ""),
                            placeholder="e.g. SpaceX, RocketLab, SciGuySpace, Peter_J_Beck",
                        ).props("outlined dense clearable").classes("flex-1 min-w-[240px]")

                        n_x_kw = ui.input(
                            label="X Alert Keywords (optional)",
                            value=str(ncfg.get("x_keywords") or ""),
                            placeholder="e.g. static fire, scrub, anomaly, launch",
                        ).props("outlined dense clearable").classes("flex-1 min-w-[240px]")

                def _save_notif_settings() -> None:
                    leads: list[int] = []
                    if n_lead_60.value:
                        leads.append(60)
                    if n_lead_30.value:
                        leads.append(30)
                    if n_lead_15.value:
                        leads.append(15)
                    if n_lead_5.value:
                        leads.append(5)
                    save_notification_config(
                        {
                            "enabled": bool(n_enabled.value),
                            "sound": n_sound.value or "default",
                            "quiet_hours_enabled": bool(n_quiet_on.value),
                            "quiet_start": (n_quiet_start.value or "23:00").strip(),
                            "quiet_end": (n_quiet_end.value or "07:00").strip(),
                            "max_per_sync": int(n_max_sync.value or 3),
                            "launches_enabled": bool(n_ln_on.value),
                            "launches_starred_only": bool(n_ln_star.value),
                            "launch_lead_minutes": leads,
                            "launch_provider_filter": (n_ln_prov.value or "").strip(),
                            "news_enabled": bool(n_news_on.value),
                            "press_enabled": bool(n_pr_on.value),
                            "news_mode": n_news_mode.value or "keywords",
                            "news_keywords": (n_news_kw.value or "").strip(),
                            "news_outlets": list(n_news_outlets.value or []),
                            "x_enabled": bool(n_x_on.value),
                            "x_mode": n_x_mode.value or "priority",
                            "x_priority_handles": (n_x_prio.value or "").strip(),
                            "x_keywords": (n_x_kw.value or "").strip(),
                        }
                    )
                    ui.notify("Notification settings saved.", type="positive")

                with ui.row().classes("w-full justify-end pt-1"):
                    ui.button(
                        "Save Notification Settings", icon="save", on_click=_save_notif_settings
                    ).props("color=primary unelevated no-caps")

            # ---------------------------------------------------------------
            # 2. Data Export (CSV)
            # ---------------------------------------------------------------
            with ui.card().classes("w-full p-4"):
                with ui.row().classes("items-center gap-2 mb-2"):
                    ui.icon("download", size="22px").classes("text-sky-400")
                    ui.label("One-Click CSV Export").classes("text-base font-bold")
                ui.label(
                    f"Exports are saved locally to {EXPORT_DIR} and downloaded directly."
                ).classes("text-xs opacity-70 mb-3")

                def _export_csv(kind: str) -> None:
                    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
                    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    if kind == "notes":
                        data = export_notes_csv_bytes()
                        filename = f"space_intel_notes_{stamp}.csv"
                    else:
                        data = export_articles_csv_bytes()
                        filename = f"space_intel_articles_{stamp}.csv"
                    out_path = EXPORT_DIR / filename
                    out_path.write_bytes(data)
                    ui.download(data, filename=filename)
                    ui.notify(f"Exported to {out_path}", type="positive")

                with ui.row().classes("gap-3"):
                    ui.button(
                        "Export Intel Notes (CSV)",
                        icon="description",
                        on_click=lambda: _export_csv("notes"),
                    ).props("color=secondary unelevated no-caps")
                    ui.button(
                        "Export Articles (CSV)",
                        icon="article",
                        on_click=lambda: _export_csv("articles"),
                    ).props("outline no-caps color=secondary")

            # ---------------------------------------------------------------
            # 3. RSS Feed Manager
            # ---------------------------------------------------------------
            editing_feed: dict[str, Optional[int]] = {"id": None}
            with ui.dialog() as feed_dialog, ui.card().classes("w-full max-w-lg p-5"):
                feed_dialog_title = ui.label("Add RSS Feed").classes("text-base font-bold mb-2")
                feed_name_in = ui.input(label="Feed Name *").classes("w-full")
                feed_url_in = ui.input(label="RSS URL *").classes("w-full")
                feed_cat_in = ui.input(label="Category *", value="Core & Launches").classes("w-full")
                feed_primary_cb = ui.checkbox("Primary Source (NASA / ESA / Official Agency)")
                feed_enabled_cb = ui.checkbox("Enabled", value=True)
                with ui.row().classes("w-full justify-end gap-2 mt-3"):
                    ui.button("Cancel", on_click=feed_dialog.close).props("flat no-caps")
                    ui.button("Save Feed", color="primary", on_click=lambda: _save_feed()).props(
                        "unelevated no-caps"
                    )

            def _open_feed_dialog(feed: Optional[dict[str, Any]] = None) -> None:
                if feed:
                    editing_feed["id"] = feed["id"]
                    feed_dialog_title.set_text("Edit RSS Feed")
                    feed_name_in.set_value(feed["name"])
                    feed_url_in.set_value(feed["url"])
                    feed_cat_in.set_value(feed["category"])
                    feed_primary_cb.set_value(bool(feed["is_primary_source"]))
                    feed_enabled_cb.set_value(bool(feed["enabled"]))
                else:
                    editing_feed["id"] = None
                    feed_dialog_title.set_text("Add RSS Feed")
                    feed_name_in.set_value("")
                    feed_url_in.set_value("")
                    feed_cat_in.set_value("Core & Launches")
                    feed_primary_cb.set_value(False)
                    feed_enabled_cb.set_value(True)
                feed_dialog.open()

            def _save_feed() -> None:
                try:
                    if editing_feed["id"] is not None:
                        update_feed(
                            feed_id=editing_feed["id"],
                            name=feed_name_in.value or "",
                            url=feed_url_in.value or "",
                            category=feed_cat_in.value or "General",
                            is_primary_source=1 if feed_primary_cb.value else 0,
                            enabled=1 if feed_enabled_cb.value else 0,
                        )
                        ui.notify("Feed updated.", type="positive")
                    else:
                        create_feed(
                            name=feed_name_in.value or "",
                            url=feed_url_in.value or "",
                            category=feed_cat_in.value or "General",
                            is_primary_source=1 if feed_primary_cb.value else 0,
                            enabled=1 if feed_enabled_cb.value else 0,
                        )
                        ui.notify("Feed added.", type="positive")
                except Exception as exc:
                    ui.notify(f"Error saving feed: {exc}", type="negative")
                    return
                feed_dialog.close()
                render_feeds()

            with ui.card().classes("w-full p-4"):
                with ui.row().classes("w-full items-center justify-between mb-3"):
                    with ui.row().classes("items-center gap-2"):
                        ui.icon("rss_feed", size="22px").classes("text-sky-400")
                        ui.label("RSS Feeds").classes("text-base font-bold")
                    ui.button(
                        "Add Feed",
                        icon="add",
                        on_click=lambda: _open_feed_dialog(None),
                    ).props("color=primary dense unelevated no-caps")

                feeds_container = ui.column().classes("w-full gap-2")

            def render_feeds() -> None:
                feeds_container.clear()
                feeds = list_feeds(enabled_only=False)
                with feeds_container:
                    if not feeds:
                        ui.label("No RSS feeds configured.").classes("text-sm opacity-60")
                        return
                    for f in feeds:
                        with ui.row().classes(
                            "w-full items-center justify-between p-2 rounded border border-gray-700/30 flex-wrap gap-2"
                        ):
                            with ui.column().classes("gap-0 flex-1 min-w-[240px]"):
                                with ui.row().classes("items-center gap-2"):
                                    ui.label(f["name"]).classes("text-sm font-semibold")
                                    ui.badge(f["category"], color="primary").props("outline")
                                    if f["is_primary_source"]:
                                        ui.badge("PRIMARY", color="amber-9").classes("text-[10px] px-1.5")
                                ui.label(f["url"]).classes("text-xs opacity-60 truncate max-w-xl")
                                if f.get("last_fetched_at"):
                                    ui.label(f"Last fetched: {f['last_fetched_at']}").classes(
                                        "text-[11px] opacity-50"
                                    )

                            with ui.row().classes("items-center gap-1"):
                                ui.switch(
                                    value=bool(f["enabled"]),
                                    on_change=lambda e, fid=f["id"]: (
                                        toggle_feed(fid, bool(e.value)),
                                        ui.notify("Feed status updated.", type="info"),
                                    ),
                                ).props("dense")
                                ui.button(
                                    icon="edit",
                                    on_click=lambda feed=f: _open_feed_dialog(feed),
                                ).props("flat round dense size=sm").tooltip("Edit Feed")
                                ui.button(
                                    icon="delete",
                                    on_click=lambda fid=f["id"]: (
                                        delete_feed(fid),
                                        ui.notify("Feed deleted.", type="info"),
                                        render_feeds(),
                                    ),
                                ).props("flat round dense size=sm color=negative").tooltip(
                                    "Delete Feed"
                                )

            render_feeds()

            # ---------------------------------------------------------------
            # Local Storage & Image Cache Card
            # ---------------------------------------------------------------
            with ui.card().classes("w-full p-4 gap-2"):
                with ui.row().classes("w-full items-center justify-between flex-wrap gap-2"):
                    with ui.row().classes("items-center gap-2"):
                        ui.icon("storage", size="22px").classes("text-sky-400")
                        ui.label("Local Storage & Image Cache").classes("text-base font-bold")
                    cache_stats_lbl = ui.label("").classes("text-xs font-mono opacity-75")

                def _refresh_cache_stats() -> None:
                    db_mb = (DB_PATH.stat().st_size / (1024 * 1024)) if DB_PATH.is_file() else 0.0
                    imgs = [f for f in ARTICLE_IMAGES_DIR.iterdir() if f.is_file()] if ARTICLE_IMAGES_DIR.exists() else []
                    img_mb = sum(f.stat().st_size for f in imgs) / (1024 * 1024)
                    cache_stats_lbl.set_text(
                        f"DB: {db_mb:.1f} MB · Cached Images: {len(imgs)} files ({img_mb:.1f} MB)"
                    )

                async def _optimize_cache_now() -> None:
                    opt_btn.props("loading")
                    try:
                        n_opt, saved_mb = await asyncio.to_thread(compress_existing_article_images)
                        _refresh_cache_stats()
                        if n_opt:
                            ui.notify(
                                f"Optimized {n_opt} images — saved {saved_mb:.1f} MB.",
                                type="positive",
                            )
                        else:
                            ui.notify("All cached images are already optimized.", type="info")
                    finally:
                        opt_btn.props(remove="loading")

                async def _vacuum_db_now() -> None:
                    vac_btn.props("loading")
                    try:
                        before_mb, after_mb = await asyncio.to_thread(vacuum_db)
                        _refresh_cache_stats()
                        saved = max(0.0, before_mb - after_mb)
                        ui.notify(
                            f"Database compacted: {before_mb:.1f} MB → {after_mb:.1f} MB (saved {saved:.1f} MB).",
                            type="positive",
                        )
                    finally:
                        vac_btn.props(remove="loading")

                with ui.row().classes("items-center gap-2 flex-wrap"):
                    opt_btn = ui.button(
                        "Optimize Image Cache",
                        icon="compress",
                        on_click=_optimize_cache_now,
                    ).props("outline dense no-caps color=sky")
                    vac_btn = ui.button(
                        "Compact DB (VACUUM)",
                        icon="cleaning_services",
                        on_click=_vacuum_db_now,
                    ).props("outline dense no-caps color=teal")
                    ui.label(
                        "Downscales oversized images (>1200px) in place and reclaims free SQLite space."
                    ).classes("text-xs opacity-65")

                _refresh_cache_stats()

    if register_route:
        ui.page("/settings")(settings_page)
    return settings_page
