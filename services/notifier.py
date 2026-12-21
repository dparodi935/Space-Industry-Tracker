"""Windows native toast notifications with customizable rules, quiet hours, and deduplication."""

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any, Optional

from config import APP_TITLE, BASE_DIR
from db.repository import get_setting, list_upcoming_launches, set_setting

logger = logging.getLogger(__name__)

ICON_PATH = BASE_DIR / "assets" / "space_intel.ico"

# Default notification settings (all persisted in SQLite settings table as JSON under 'notifications_config_json')
DEFAULT_NOTIF_CONFIG: dict[str, Any] = {
    "enabled": True,
    "sound": "default",  # "default" | "reminder" | "silent"
    "quiet_hours_enabled": False,
    "quiet_start": "23:00",
    "quiet_end": "07:00",
    "max_per_sync": 3,  # Collapse into a single digest toast if > N items arrive at once
    # Launches
    "launches_enabled": True,
    "launches_starred_only": False,
    "launch_lead_minutes": [30, 15],  # e.g. [60, 30, 15, 5]
    "launch_provider_filter": "",  # comma-separated provider/vehicle substrings; empty = all
    # News & Press Releases
    "news_enabled": True,
    "press_enabled": True,
    "news_mode": "keywords",  # "keywords" | "all"
    "news_keywords": "",  # comma-separated keywords (e.g. Starship, Ariane 6, Neutron)
    "news_outlets": [],  # list of feed names; empty = all
    # X Feed
    "x_enabled": True,
    "x_mode": "priority",  # "priority" | "all" | "keywords"
    "x_priority_handles": "",  # comma-separated @handles
    "x_keywords": "",  # comma-separated keywords
}

# In-memory deduplication set (persisted keys for launches so restarts don't double-fire)
_NOTIFIED_LAUNCH_KEYS: set[str] = set()
_LAUNCH_KEYS_LOADED = False


def load_notification_config() -> dict[str, Any]:
    """Load notification preferences merged with defaults."""
    cfg = dict(DEFAULT_NOTIF_CONFIG)
    raw = get_setting("notifications_config_json", "")
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                cfg.update(parsed)
        except Exception:
            pass
    # Normalize list fields
    leads = cfg.get("launch_lead_minutes")
    if not isinstance(leads, list):
        cfg["launch_lead_minutes"] = [30, 15]
    else:
        cfg["launch_lead_minutes"] = sorted(
            {int(x) for x in leads if str(x).isdigit() and int(x) > 0},
            reverse=True,
        )
    if not isinstance(cfg.get("news_outlets"), list):
        cfg["news_outlets"] = []
    return cfg


def save_notification_config(cfg: dict[str, Any]) -> dict[str, Any]:
    merged = {**DEFAULT_NOTIF_CONFIG, **cfg}
    set_setting("notifications_config_json", json.dumps(merged))
    return merged


def _parse_hhmm(val: str) -> Optional[int]:
    try:
        parts = (val or "").strip().split(":")
        if len(parts) != 2:
            return None
        hh, mm = int(parts[0]), int(parts[1])
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return hh * 60 + mm
    except Exception:
        return None
    return None


def is_in_quiet_hours(cfg: Optional[dict[str, Any]] = None, now_local: Optional[datetime] = None) -> bool:
    """Return True if local time falls inside the configured quiet hours window."""
    c = cfg if cfg is not None else load_notification_config()
    if not c.get("quiet_hours_enabled"):
        return False
    start_m = _parse_hhmm(str(c.get("quiet_start") or "23:00"))
    end_m = _parse_hhmm(str(c.get("quiet_end") or "07:00"))
    if start_m is None or end_m is None or start_m == end_m:
        return False
    now = now_local or datetime.now().astimezone()
    cur_m = now.hour * 60 + now.minute
    if start_m < end_m:
        return start_m <= cur_m < end_m
    # Overnight wrap (e.g. 23:00 -> 07:00)
    return cur_m >= start_m or cur_m < end_m


def _parse_csv_terms(raw: str) -> list[str]:
    return [t.strip().lower() for t in (raw or "").replace("\n", ",").split(",") if t.strip()]


def _matches_any_term(text: str, terms: list[str]) -> bool:
    if not terms:
        return False
    low = (text or "").lower()
    return any(t in low for t in terms)


def send_windows_toast(
    title: str,
    message: str,
    url: Optional[str] = None,
    action_label: str = "Open Link",
    sound_override: Optional[str] = None,
    bypass_quiet_hours: bool = False,
) -> bool:
    """Fire a native Windows toast notification via winotify."""
    cfg = load_notification_config()
    if not bypass_quiet_hours:
        if not cfg.get("enabled", True):
            return False
        if is_in_quiet_hours(cfg):
            return False

    try:
        from winotify import Notification, audio
    except ImportError:
        logger.debug("winotify not installed — skipping Windows toast.")
        return False

    try:
        icon_str = str(ICON_PATH) if ICON_PATH.is_file() else ""
        toast = Notification(
            app_id=APP_TITLE,
            title=(title or APP_TITLE)[:120],
            msg=(message or "")[:240],
            duration="short",
            icon=icon_str,
        )
        snd = (sound_override or cfg.get("sound") or "default").lower()
        if snd == "silent":
            toast.set_audio(audio.Silent, loop=False)
        elif snd == "reminder":
            toast.set_audio(audio.Reminder, loop=False)
        else:
            toast.set_audio(audio.Default, loop=False)

        if url and (url.startswith("http://") or url.startswith("https://")):
            toast.add_actions(label=action_label, launch=url)

        toast.show()
        return True
    except Exception as exc:
        logger.warning("Windows toast failed: %s", exc)
        return False


def _load_persisted_launch_keys() -> set[str]:
    global _LAUNCH_KEYS_LOADED
    if not _LAUNCH_KEYS_LOADED:
        raw = get_setting("notif_sent_launch_keys_json", "")
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    _NOTIFIED_LAUNCH_KEYS.update(str(x) for x in parsed[-300:])
            except Exception:
                pass
        _LAUNCH_KEYS_LOADED = True
    return _NOTIFIED_LAUNCH_KEYS


def _persist_launch_keys() -> None:
    keys = list(_NOTIFIED_LAUNCH_KEYS)[-300:]
    set_setting("notif_sent_launch_keys_json", json.dumps(keys))


def check_and_notify_launches(now_utc: Optional[datetime] = None) -> int:
    """Check cached upcoming launches and fire Windows toasts for configured lead-time windows."""
    cfg = load_notification_config()
    if not cfg.get("enabled", True) or not cfg.get("launches_enabled", True):
        return 0
    if is_in_quiet_hours(cfg):
        return 0

    leads = cfg.get("launch_lead_minutes") or []
    if not leads:
        return 0

    provider_terms = _parse_csv_terms(cfg.get("launch_provider_filter") or "")
    starred_only = bool(cfg.get("launches_starred_only", False))
    now = now_utc or datetime.now(timezone.utc)
    sent_keys = _load_persisted_launch_keys()

    launches = list_upcoming_launches(limit=40)
    sent_count = 0
    keys_changed = False

    for ln in launches:
        if starred_only and not ln.get("is_starred"):
            continue
        net_raw = ln.get("net") or ""
        try:
            net_dt = datetime.fromisoformat(net_raw.replace("Z", "+00:00"))
        except Exception:
            continue

        mins_until = (net_dt - now).total_seconds() / 60.0
        if mins_until < -1.0 or mins_until > max(leads) + 2.0:
            continue

        if provider_terms:
            hay = f"{ln.get('provider_name') or ''} {ln.get('vehicle_name') or ''} {ln.get('name') or ''}"
            if not _matches_any_term(hay, provider_terms):
                continue

        ll2_id = str(ln.get("ll2_id") or ln.get("name") or "")
        # Trigger the tightest lead window that the launch has just entered (within [lead - 2, lead + 1] min)
        for lead in leads:
            if (lead - 2.0) <= mins_until <= (lead + 1.0):
                dedup_key = f"launch:{ll2_id}:{lead}"
                if dedup_key in sent_keys:
                    continue
                local_t = net_dt.astimezone().strftime("%H:%M %Z")
                mins_disp = max(1, int(round(mins_until)))
                title = f"Launch in {mins_disp} min — {ln.get('name') or 'Upcoming Launch'}"
                prov = ln.get("provider_name") or ""
                loc = ln.get("location_name") or ""
                msg = " · ".join(p for p in (prov, f"NET {local_t}", loc) if p)
                if send_windows_toast(
                    title=title,
                    message=msg,
                    url=ln.get("webcast_url") or None,
                    action_label="Watch Webcast",
                ):
                    sent_keys.add(dedup_key)
                    keys_changed = True
                    sent_count += 1
                break

    if keys_changed:
        _persist_launch_keys()
    return sent_count


def notify_new_articles(articles: list[dict[str, Any]]) -> int:
    """Evaluate newly inserted RSS/Press Release articles against user notification rules."""
    if not articles:
        return 0
    cfg = load_notification_config()
    if not cfg.get("enabled", True) or is_in_quiet_hours(cfg):
        return 0

    news_on = bool(cfg.get("news_enabled", True))
    press_on = bool(cfg.get("press_enabled", True))
    if not news_on and not press_on:
        return 0

    mode = (cfg.get("news_mode") or "keywords").lower()
    kw_terms = _parse_csv_terms(cfg.get("news_keywords") or "")
    allowed_outlets = {o.strip().lower() for o in (cfg.get("news_outlets") or []) if o.strip()}

    matched: list[dict[str, Any]] = []
    for art in articles:
        is_pr = bool(art.get("is_primary_source"))
        if is_pr and not press_on:
            continue
        if not is_pr and not news_on:
            continue
        feed_name = str(art.get("feed_name") or "").strip()
        if allowed_outlets and feed_name.lower() not in allowed_outlets:
            continue
        if mode == "keywords":
            if not kw_terms:
                continue
            hay = f"{art.get('title') or ''} {art.get('summary') or ''}"
            if not _matches_any_term(hay, kw_terms):
                continue
        matched.append(art)

    if not matched:
        return 0

    max_per = max(1, int(cfg.get("max_per_sync") or 3))
    if len(matched) > max_per:
        sample = ", ".join((a.get("feed_name") or "News") for a in matched[:3])
        sent = send_windows_toast(
            title=f"{len(matched)} New Space Monitor Articles",
            message=f"{matched[0].get('title') or ''} (+{len(matched) - 1} more from {sample})",
            url=matched[0].get("url"),
            action_label="Open First Article",
        )
        return 1 if sent else 0

    count = 0
    for art in matched:
        prefix = "Press Release" if art.get("is_primary_source") else (art.get("feed_name") or "News")
        if send_windows_toast(
            title=f"{prefix}: {art.get('title') or ''}",
            message=(art.get("summary") or "")[:180],
            url=art.get("url"),
            action_label="Read Article",
        ):
            count += 1
    return count


def notify_new_x_posts(posts: list[dict[str, Any]]) -> int:
    """Evaluate newly inserted X posts against user notification rules."""
    if not posts:
        return 0
    cfg = load_notification_config()
    if not cfg.get("enabled", True) or not cfg.get("x_enabled", True) or is_in_quiet_hours(cfg):
        return 0

    mode = (cfg.get("x_mode") or "priority").lower()
    priority_handles = {
        h.lstrip("@") for h in _parse_csv_terms(cfg.get("x_priority_handles") or "")
    }
    kw_terms = _parse_csv_terms(cfg.get("x_keywords") or "")

    matched: list[dict[str, Any]] = []
    for post in posts:
        handle = str(post.get("author") or "").strip().lstrip("@").lower()
        hay = f"{post.get('title') or ''} {post.get('summary') or ''}"
        if mode == "priority":
            if handle in priority_handles or (kw_terms and _matches_any_term(hay, kw_terms)):
                matched.append(post)
        elif mode == "keywords":
            if kw_terms and _matches_any_term(hay, kw_terms):
                matched.append(post)
        else:  # "all"
            matched.append(post)

    if not matched:
        return 0

    max_per = max(1, int(cfg.get("max_per_sync") or 3))
    if len(matched) > max_per:
        handles_str = ", ".join(dict.fromkeys(str(p.get("author") or "@x") for p in matched[:3]))
        sent = send_windows_toast(
            title=f"{len(matched)} New X Posts ({handles_str})",
            message=(matched[0].get("summary") or matched[0].get("title") or "")[:180],
            url=matched[0].get("url"),
            action_label="Open on X",
        )
        return 1 if sent else 0

    count = 0
    for post in matched:
        if send_windows_toast(
            title=f"X · {post.get('author') or '@x'}",
            message=(post.get("summary") or post.get("title") or "")[:180],
            url=post.get("url"),
            action_label="Open on X",
        ):
            count += 1
    return count
