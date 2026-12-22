"""Shared Launch timing helpers and Launch Details popup dialog."""

from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from nicegui import ui

from db.repository import toggle_launch_star
from ui.components.source_badge import render_source_logo


def parse_net_utc(net_iso: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(net_iso.replace("Z", "+00:00"))
    except Exception:
        return None


def launch_time_bucket(net_iso: str, status_name: Optional[str] = None) -> str:
    """Return 'ongoing', '24h', 'week', 'later', or 'past' relative to now."""
    s = (status_name or "").lower()
    if "in flight" in s or "ongoing" in s:
        return "ongoing"

    dt_utc = parse_net_utc(net_iso)
    if dt_utc is None:
        return "later"
    now_utc = datetime.now(timezone.utc)
    delta = dt_utc - now_utc

    not_launched = any(
        word in s for word in ("success", "failure", "hold", "tbd", "tbc", "scrub", "delay")
    )
    if delta < timedelta(0):
        # Only treat an unconfirmed 'Go' launch as ongoing for up to 2h past NET (not 12h),
        # so scrubbed/stale API entries aren't falsely labelled 'Launched' all day.
        if not not_launched and delta >= timedelta(hours=-2):
            return "ongoing"
        return "past"
    if delta <= timedelta(hours=24):
        return "24h"
    if delta <= timedelta(days=7):
        return "week"
    return "later"


_WINDOWS_TZ_ABBREV: dict[str, str] = {
    "W. Europe Standard Time": "CET",
    "W. Europe Daylight Time": "CEST",
    "Central Europe Standard Time": "CET",
    "Central Europe Daylight Time": "CEST",
    "Central European Standard Time": "CET",
    "Central European Daylight Time": "CEST",
    "Romance Standard Time": "CET",
    "Romance Daylight Time": "CEST",
    "GMT Standard Time": "GMT",
    "GMT Daylight Time": "BST",
    "UTC": "UTC",
    "Coordinated Universal Time": "UTC",
    "Eastern Standard Time": "EST",
    "Eastern Daylight Time": "EDT",
    "Central Standard Time": "CST",
    "Central Daylight Time": "CDT",
    "Mountain Standard Time": "MST",
    "Mountain Daylight Time": "MDT",
    "Pacific Standard Time": "PST",
    "Pacific Daylight Time": "PDT",
    "Tokyo Standard Time": "JST",
    "China Standard Time": "CST",
    "India Standard Time": "IST",
}


def _format_utc_offset(dt_local: datetime) -> str:
    off = dt_local.utcoffset()
    if off is None:
        return "UTC"
    total_mins = int(off.total_seconds() // 60)
    if total_mins == 0:
        return "UTC+0"
    sign = "+" if total_mins > 0 else "-"
    hrs, mins = divmod(abs(total_mins), 60)
    return f"UTC{sign}{hrs}:{mins:02d}" if mins else f"UTC{sign}{hrs}"


def _short_tz_abbrev(dt_local: datetime) -> str:
    """Return a clean short timezone label (e.g. CET, CEST, GMT, BST, EST, UTC+1)."""
    tz_name = (dt_local.tzname() or "").strip()
    if not tz_name:
        return _format_utc_offset(dt_local)
    if tz_name in _WINDOWS_TZ_ABBREV:
        return _WINDOWS_TZ_ABBREV[tz_name]
    if len(tz_name) <= 5 and tz_name.isalpha() and tz_name.isupper():
        return tz_name
    return _format_utc_offset(dt_local)


def get_local_timezone_display() -> tuple[str, str]:
    """Return (short_badge_text, full_tooltip_text) for the OS system timezone."""
    now_local = datetime.now().astimezone()
    abbrev = _short_tz_abbrev(now_local)
    offset = _format_utc_offset(now_local)
    raw_name = (now_local.tzname() or "System Local Time").strip()
    badge = abbrev if abbrev.startswith("UTC") else f"{abbrev} ({offset})"
    tooltip = f"Times shown in your Windows/OS timezone: {raw_name} ({offset})"
    return badge, tooltip


def format_launch_timing(net_iso: str, status_name: Optional[str] = None) -> tuple[str, str, str]:
    """Return (local_time_with_tz_str, countdown_or_elapsed_str, bucket)."""
    dt_utc = parse_net_utc(net_iso)
    if dt_utc is None:
        return net_iso, "", "later"

    dt_local = dt_utc.astimezone()
    now_local = datetime.now().astimezone()
    delta = dt_local - now_local
    total_seconds = int(delta.total_seconds())
    bucket = launch_time_bucket(net_iso, status_name)
    tz_abbrev = _short_tz_abbrev(dt_local)
    local_str = f"{dt_local.strftime('%b %d · %H:%M')} {tz_abbrev}"

    if total_seconds < 0:
        elapsed = abs(total_seconds)
        hours, rem = divmod(elapsed, 3600)
        days, hours = divmod(hours, 24)
        elapsed_str = f"T+{days}d {hours}h" if days > 0 else f"T+{hours}h {rem // 60}m"
        countdown = f"LAUNCHED · {elapsed_str}" if bucket == "ongoing" else elapsed_str
    else:
        days, rem = divmod(total_seconds, 86400)
        hours, rem = divmod(rem, 3600)
        mins = rem // 60
        if days > 0:
            countdown = f"T-{days}d {hours}h"
        elif hours > 0:
            countdown = f"T-{hours}h {mins}m"
        else:
            countdown = f"T-{mins}m"

    return local_str, countdown, bucket


def status_badge_color(status_name: Optional[str]) -> str:
    s = (status_name or "").lower()
    if "go" in s or "success" in s:
        return "positive"
    if "tbc" in s or "in flight" in s:
        return "amber-9"
    if "hold" in s or "fail" in s:
        return "negative"
    return "grey"


class LaunchDetailsModal:
    """Reusable popup dialog showing full details for a clicked launch."""

    def __init__(self) -> None:
        with (
            ui.dialog().props("transition-show=none transition-hide=none") as self.dialog,
            ui.card().classes("w-full max-w-lg p-5"),
        ):
            self._body = ui.column().classes("w-full gap-2")
        ui.on("popup_ctrl_w_close", lambda _: self.dialog.close() if self.dialog.value else None)

    def open(
        self, launch: dict[str, Any], on_change: Optional[Callable[[], None]] = None
    ) -> None:
        local_str, countdown, bucket = format_launch_timing(
            launch["net"], launch.get("status_name")
        )
        is_starred = bool(launch.get("is_starred"))
        self._body.clear()
        with self._body:
            with ui.row().classes("w-full items-start justify-between gap-2"):
                with ui.row().classes("items-center gap-2 flex-wrap"):
                    render_source_logo(launch.get("provider_name"), size_px=26)
                    ui.badge(
                        launch.get("status_name") or "TBD",
                        color=status_badge_color(launch.get("status_name")),
                    )
                    if bucket == "ongoing":
                        ui.badge("ONGOING · MISSION IN PROGRESS", color="amber").classes(
                            "font-semibold"
                        )
                    elif bucket == "24h":
                        ui.badge("NEXT 24H", color="sky")
                    elif bucket == "week":
                        ui.badge("NEXT 7 DAYS", color="teal")
                    cd_cls = (
                        "text-amber-400" if bucket == "ongoing" else "text-sky-400"
                    )
                    ui.label(countdown).classes(f"text-base font-mono font-bold {cd_cls}")
                with ui.row().classes("items-center gap-0.5"):
                    def _toggle_star_modal() -> None:
                        new_val = toggle_launch_star(launch["ll2_id"])
                        launch["is_starred"] = 1 if new_val else 0
                        m_star.props(
                            f"icon={'star' if new_val else 'star_border'} "
                            f"color={'amber' if new_val else 'grey-5'}"
                        )
                        if on_change:
                            on_change()

                    m_star = ui.button(
                        icon="star" if is_starred else "star_border",
                        on_click=_toggle_star_modal,
                    ).props(
                        f"flat round dense size=md color={'amber' if is_starred else 'grey-5'}"
                    )
                    with m_star:
                        ui.tooltip("Star / Highlight Launch")
                    ui.button(icon="close", on_click=self.dialog.close).props("flat round dense")

            ui.label(launch["name"]).classes("text-xl font-bold leading-snug")
            ui.separator().classes("my-1.5")

            details = [
                ("Vehicle", launch.get("vehicle_name") or "Unknown"),
                ("Provider", launch.get("provider_name") or "Unknown"),
                ("Pad", launch.get("pad_name") or "TBD"),
                ("Location", launch.get("location_name") or "TBD"),
                ("Local Time", local_str),
                ("NET (UTC)", launch.get("net") or ""),
            ]
            for label, val in details:
                with ui.row().classes("w-full items-baseline gap-3 text-base"):
                    ui.label(f"{label}:").classes("w-28 font-semibold opacity-70 shrink-0")
                    ui.label(val).classes("flex-1")

            if launch.get("mission_description"):
                ui.separator().classes("my-1.5")
                ui.label("Mission Description").classes("text-sm font-semibold opacity-70")
                ui.label(launch["mission_description"]).classes("text-base leading-relaxed")

            with ui.row().classes("w-full justify-end gap-2 mt-3"):
                if launch.get("webcast_url"):
                    ui.button(
                        "Open Webcast",
                        icon="live_tv",
                        on_click=lambda u=launch["webcast_url"]: ui.navigate.to(u, new_tab=True),
                    ).props("outline no-caps color=primary")
                ui.button("Close", on_click=self.dialog.close).props("flat no-caps")

        self.dialog.open()
