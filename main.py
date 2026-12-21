"""Space Monitor — Entry point (NiceGUI native offline desktop app)."""

import ctypes
import logging
import os
from pathlib import Path
import sys
import threading
import time

# Ensure pythonw.exe (GUI-only, no console) never fails when uvicorn/logging writes to stdout/stderr
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

# Give Windows Taskbar & Alt-Tab a dedicated AppUserModelID (before pywebview creates its window)
if sys.platform == "win32":
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SpaceMonitor.DesktopApp")
    except Exception:
        pass

from nicegui import app, ui

from config import APP_TITLE, ARTICLE_IMAGES_DIR, BASE_DIR, LOGOS_DIR, WINDOW_SIZE
from db.connection import init_db, optimize_db
from db.repository import (
    get_gcat_filter_options,
    get_launch_entities_by_country,
    get_sidebar_badge_counts,
)
from services.scheduler import start_scheduler, stop_scheduler
from ui.spa_shell import register_spa_shell

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

# Configure native pywebview settings OUTSIDE the __main__ guard so the child process inherits them
app.native.window_args["resizable"] = True
app.native.settings["ALLOW_DOWNLOADS"] = True

# Initialize SQLite database (loads db/schema.sql via executescript() + seeds 10 default feeds)
init_db()

# Serve locally cached logos & article images (100% offline-first)
LOGOS_DIR.mkdir(parents=True, exist_ok=True)
ARTICLE_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
app.add_static_files("/logos", str(LOGOS_DIR), max_cache_age=86400)
app.add_static_files("/article-images", str(ARTICLE_IMAGES_DIR), max_cache_age=86400)
app.add_static_files("/assets", str(BASE_DIR / "assets"), max_cache_age=86400)

# Register Single-Page App shell (instant zero-reload tab switching via ui.sub_pages)
register_spa_shell()

ICON_PATH = BASE_DIR / "assets" / "space_intel.ico"


def _apply_windows_window_icon() -> None:
    """Set the native Win32 window icon (Alt-Tab, Taskbar, and Titlebar) to space_intel.ico."""
    if sys.platform != "win32" or not ICON_PATH.is_file():
        return

    def _worker() -> None:
        try:
            user32 = ctypes.windll.user32
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x0010
            WM_SETICON = 0x0080
            ICON_SMALL = 0
            ICON_BIG = 1
            GCLP_HICON = -14
            GCLP_HICONSM = -34

            ico_str = str(ICON_PATH)
            hicon_big = user32.LoadImageW(None, ico_str, IMAGE_ICON, 48, 48, LR_LOADFROMFILE)
            hicon_small = user32.LoadImageW(None, ico_str, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
            if not hicon_big and not hicon_small:
                return

            WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            applied: set[int] = set()

            def _scan_once() -> bool:
                found_any = False

                def _cb(hwnd: int, _lparam: int) -> bool:
                    nonlocal found_any
                    if not user32.IsWindowVisible(hwnd):
                        return True
                    length = user32.GetWindowTextLengthW(hwnd)
                    if length <= 0:
                        return True
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    title = buf.value
                    if APP_TITLE.lower() in title.lower():
                        found_any = True
                        if hwnd not in applied:
                            if hicon_big:
                                user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, hicon_big)
                                try:
                                    user32.SetClassLongPtrW(hwnd, GCLP_HICON, hicon_big)
                                except Exception:
                                    pass
                            if hicon_small:
                                user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, hicon_small)
                                try:
                                    user32.SetClassLongPtrW(hwnd, GCLP_HICONSM, hicon_small)
                                except Exception:
                                    pass
                            applied.add(hwnd)
                    return True

                user32.EnumWindows(WNDENUMPROC(_cb), 0)
                return found_any

            # Poll briefly until the pywebview window appears (and re-apply once after WebView2 finishes init)
            for _ in range(50):
                if _scan_once():
                    time.sleep(1.0)
                    applied.clear()
                    _scan_once()
                    return
                time.sleep(0.3)
        except Exception as exc:
            logging.getLogger(__name__).debug("Window icon hook skipped: %s", exc)

    threading.Thread(target=_worker, daemon=True).start()


def _prewarm_caches() -> None:
    """Pre-warm heavy Statistics & sidebar caches in a background thread on startup."""
    def _worker() -> None:
        try:
            get_sidebar_badge_counts()
            get_gcat_filter_options()
            get_launch_entities_by_country()
        except Exception as exc:
            logging.getLogger(__name__).debug("Cache pre-warm skipped: %s", exc)

    threading.Thread(target=_worker, daemon=True).start()


# Wire APScheduler, cache pre-warming, and Windows icon hook into startup
app.on_startup(start_scheduler)
app.on_startup(_prewarm_caches)
app.on_startup(_apply_windows_window_icon)
app.on_shutdown(stop_scheduler)
app.on_shutdown(optimize_db)

if __name__ == "__main__":
    ui.run(
        native=True,
        window_size=WINDOW_SIZE,
        title=APP_TITLE,
        favicon=str(ICON_PATH) if ICON_PATH.is_file() else None,
        reload=False,
    )
