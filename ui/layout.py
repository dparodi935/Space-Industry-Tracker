"""Shared desktop layout: no top bar, prominent sidebar title, moved Quick Capture / Sync / Theme controls."""

from typing import Any, Callable, Optional

from nicegui import ui

from db.repository import get_setting, get_sidebar_badge_counts, set_setting
from services.scheduler import get_sync_status_info
from ui.components.quick_capture import QuickCaptureModal
from ui.components.reader_state import reader_state

NAV_ITEMS = [
    ("Dashboard", "/", "dashboard"),
    ("Launches", "/launches", "rocket_launch"),
    ("News", "/news", "newspaper"),
    ("X Feed", "/x", "alternate_email"),
    ("Reader", "/reader", "tab"),
    ("Intel Log", "/intel-log", "history_edu"),
    ("Statistics", "/statistics", "bar_chart"),
    ("Economics", "/economics", "attach_money"),
    ("Settings", "/settings", "settings"),
]

# Local-only CSS + safe image fallback + external links open in browser tab
GLOBAL_STYLE_HTML = """
<style>
  html {
    font-size: 15.5px;
  }
  body {
    line-height: 1.5;
  }
  :focus-visible {
    outline: 2px solid #38bdf8 !important;
    outline-offset: 2px !important;
    border-radius: 6px;
  }
  /* Snappy desktop-grade UI response (eliminate sluggish 300ms Quasar transitions) */
  .q-btn, .q-tab, .q-item, .q-card {
    transition-duration: 75ms !important;
  }
  .q-ripple {
    display: none !important;
  }
  .q-tab__label {
    font-size: 0.92rem;
    font-weight: 500;
  }
  .q-badge {
    font-size: 0.78rem;
  }
  .article-reader-md p {
    margin-bottom: 1rem;
    line-height: 1.72;
  }
  .article-reader-md h2, .article-reader-md h3 {
    font-weight: 700;
    margin-top: 1.25rem;
    margin-bottom: 0.6rem;
    line-height: 1.3;
  }
  .article-reader-md h2 { font-size: 1.2rem; }
  .article-reader-md h3 { font-size: 1.05rem; }
  .article-reader-md blockquote {
    border-left: 3px solid rgba(56, 189, 248, 0.7);
    padding-left: 0.9rem;
    margin: 0.9rem 0;
    opacity: 0.88;
    font-style: italic;
  }
  .article-reader-md ul, .article-reader-md ol {
    margin: 0.75rem 0 1rem 1.4rem;
  }
  .article-reader-md ul { list-style-type: disc; }
  .article-reader-md ol { list-style-type: decimal; }
  .article-reader-md li { margin-bottom: 0.35rem; }
  .article-reader-md img {
    max-width: 100%;
    max-height: 420px;
    object-fit: contain;
    border-radius: 8px;
    margin: 0.75rem 0;
    display: block;
  }
  /* Cap hero/inline image height inside reader popups so at least the opening lines of text are always visible */
  .article-popup-card .article-reader-md img,
  .news-floating-popup .article-reader-md img {
    max-height: min(210px, 26vh);
    margin: 0.25rem 0 0.65rem 0;
  }
  .article-reader-md a {
    color: #38bdf8;
    text-decoration: underline;
    text-underline-offset: 2px;
  }
  /* Sleek pill-track segmented control replacing boxy outlined q-btn-toggle */
  .segmented-pill {
    background: rgba(148, 163, 184, 0.12);
    border: 1px solid rgba(148, 163, 184, 0.22);
    border-radius: 10px !important;
    padding: 3px;
    gap: 2px;
  }
  .segmented-pill .q-btn {
    border-radius: 7px !important;
    min-height: 30px;
    padding: 0 12px;
    font-size: 0.86rem;
    font-weight: 500;
    text-transform: none;
  }
  .segmented-pill .q-btn::before {
    box-shadow: none !important;
    border: none !important;
  }
  /* Sleek thin dark scrollbars (removes chunky default Windows scrollbar) */
  ::-webkit-scrollbar {
    width: 6px;
    height: 6px;
  }
  ::-webkit-scrollbar-track {
    background: transparent;
  }
  ::-webkit-scrollbar-thumb {
    background: rgba(148, 163, 184, 0.28);
    border-radius: 999px;
  }
  ::-webkit-scrollbar-thumb:hover {
    background: rgba(148, 163, 184, 0.48);
  }
  /* Crisp dark card & nested surface hierarchy (prevents Quasar light-gray card flash) */
  body.body--dark .q-card {
    background-color: #161a20 !important;
  }
  body.body--dark .launch-inner-card {
    background-color: #1c222c !important;
  }
  body.body--dark .launch-inner-card:hover {
    background-color: #222a36 !important;
  }
  /* Subtle hover boost for dense list row action buttons while keeping colors recognizable */
  .quiet-row .row-actions {
    opacity: 0.62;
    transition: opacity 0.14s ease;
  }
  .quiet-row:hover .row-actions {
    opacity: 1;
  }
  /* Split-screen / mini icon-rail sidebar support (.q-drawer--mini is on outer <aside>) */
  .q-drawer--mini .sidebar-label {
    display: none !important;
  }
  .q-drawer:not(.q-drawer--mini) .sidebar-mini-only {
    display: none !important;
  }
  .q-drawer--mini .sidebar-nav-btn,
  .q-drawer--mini .sidebar-qc-btn {
    padding-left: 0 !important;
    padding-right: 0 !important;
    min-width: 0 !important;
  }
  .q-drawer--mini .sidebar-nav-btn .q-btn__content,
  .q-drawer--mini .sidebar-qc-btn .q-btn__content {
    justify-content: center !important;
  }
  .q-drawer--mini .sidebar-nav-btn .q-icon,
  .q-drawer--mini .sidebar-qc-btn .q-icon {
    margin-right: 0 !important;
  }
  .q-drawer--mini .sidebar-header-row {
    justify-content: center !important;
    padding-left: 0 !important;
    padding-right: 0 !important;
  }
  .q-drawer--mini .sidebar-footer-row {
    flex-direction: column !important;
    gap: 8px !important;
    padding-left: 0 !important;
    padding-right: 0 !important;
  }
  /* Seamless Intel Log card fade matching Quasar dark/light card surface */
  .intel-card-fade {
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    height: 44px;
    pointer-events: none;
    background: linear-gradient(transparent, #1d1d1d 90%);
  }
  .q-page:has(> .nicegui-content > .dashboard-viewport-lock),
  .q-page:has(.spa-pane-active .dashboard-viewport-lock) {
    height: 100vh !important;
    min-height: 100vh !important;
    max-height: 100vh !important;
    overflow: hidden !important;
  }
  .nicegui-content:has(> .dashboard-viewport-lock),
  .nicegui-content:has(.spa-pane-active .dashboard-viewport-lock) {
    padding: 0 !important;
    height: 100vh !important;
    max-height: 100vh !important;
    overflow: hidden !important;
    gap: 0 !important;
  }
  body:not(.body--dark) .intel-card-fade {
    background: linear-gradient(transparent, #ffffff 90%);
  }
</style>
<script>
  document.addEventListener('error', function(e) {
    if (e.target && e.target.tagName === 'IMG' && e.target.closest('.article-reader-md')) {
      e.target.style.display = 'none';
    }
  }, true);
  document.addEventListener('click', function(e) {
    const link = e.target && e.target.closest ? e.target.closest('.article-reader-md a[href]') : null;
    if (!link) return;
    const href = link.getAttribute('href') || '';
    if (href.startsWith('http://') || href.startsWith('https://')) {
      link.setAttribute('target', '_blank');
      link.setAttribute('rel', 'noopener noreferrer');
    }
  }, true);
  document.addEventListener('wheel', function(e) {
    const el = e.target && e.target.closest ? e.target.closest('.wheel-scroll-x') : null;
    if (!el || el.scrollWidth <= el.clientWidth + 1) return;
    if (Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;
    const atLeft = el.scrollLeft <= 0 && e.deltaY < 0;
    const atRight = el.scrollLeft + el.clientWidth >= el.scrollWidth - 1 && e.deltaY > 0;
    if (atLeft || atRight) return;
    e.preventDefault();
    el.scrollLeft += e.deltaY;
  }, { passive: false });
  if (!window._spaceGlobalKeysBound) {
    window._spaceGlobalKeysBound = true;
    window.addEventListener('keydown', function(e) {
      if (e.ctrlKey && !e.altKey && !e.metaKey && e.key === 'Tab') {
        e.preventDefault();
        e.stopPropagation();
        emitEvent('sidebar_tab_cycle', { delta: e.shiftKey ? -1 : 1 });
        return;
      }
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key >= '1' && e.key <= '9') {
        e.preventDefault();
        e.stopPropagation();
        emitEvent('sidebar_tab_jump', { index: Number(e.key) - 1 });
        return;
      }
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && (e.code === 'KeyW' || (e.key || '').toLowerCase() === 'w')) {
        const tagW = (e.target && e.target.tagName) ? e.target.tagName.toLowerCase() : '';
        if (tagW !== 'input' && tagW !== 'textarea' && !(e.target && e.target.isContentEditable)) {
          const anyDialog = document.querySelector('.q-dialog');
          const dialogOpen = !!(anyDialog && anyDialog.getBoundingClientRect().width > 0);
          const floatElW = document.querySelector('.news-floating-popup');
          const floatOpenW = !!(
            floatElW &&
            getComputedStyle(floatElW).display !== 'none' &&
            floatElW.getBoundingClientRect().width > 0
          );
          if (dialogOpen || floatOpenW) {
            e.preventDefault();
            e.stopPropagation();
            emitEvent('popup_ctrl_w_close', {});
            return;
          }
          if (window.location.pathname.startsWith('/reader')) {
            e.preventDefault();
            e.stopPropagation();
            emitEvent('reader_ctrl_w_close', {});
            return;
          }
        }
      }
      if (!e.ctrlKey && !e.altKey && !e.metaKey && (e.key === 'Enter' || e.key === ' ')) {
        const active = document.activeElement;
        if (active && active.classList && active.classList.contains('kb-focusable')) {
          e.preventDefault();
          e.stopPropagation();
          active.click();
          return;
        }
      }
      if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey) return;
      const k = (e.key || '').toLowerCase();
      if (k !== 'd' && k !== 'a') return;
      const tag = (e.target && e.target.tagName) ? e.target.tagName.toLowerCase() : '';
      if (tag === 'input' || tag === 'textarea' || (e.target && e.target.isContentEditable)) return;
      const modalEl = document.querySelector('.q-dialog .article-popup-card');
      const modalOpen = !!(modalEl && modalEl.getBoundingClientRect().width > 0);
      const floatEl = document.querySelector('.news-floating-popup');
      const floatOpen = !!(
        floatEl &&
        getComputedStyle(floatEl).display !== 'none' &&
        floatEl.getBoundingClientRect().width > 0
      );
      if (!modalOpen && !floatOpen) return;
      e.preventDefault();
      e.stopPropagation();
      emitEvent('reader_triage_shortcut', { action: k === 'd' ? 'mark_read' : 'to_read' });
    }, true);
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


# Custom inline SVG emblem for Space Monitor (orbital ring + delta vehicle silhouette)
SPACE_INTEL_LOGO_SVG = """
<svg width="34" height="34" viewBox="0 0 36 36" fill="none" xmlns="http://www.w3.org/2000/svg" style="flex-shrink:0">
  <rect width="36" height="36" rx="9" fill="#0f172a" stroke="#38bdf8" stroke-opacity="0.35" stroke-width="1.2"/>
  <ellipse cx="18" cy="19" rx="13" ry="5.2" transform="rotate(-24 18 19)" stroke="#38bdf8" stroke-width="1.5" stroke-opacity="0.85"/>
  <path d="M18 7.5L23.2 22.5L18 19.6L12.8 22.5L18 7.5Z" fill="#e0f2fe"/>
  <circle cx="28.8" cy="13.8" r="2.2" fill="#f59e0b"/>
</svg>
"""


def build_layout(
    page_title: str,
    active_route: str,
    on_note_saved: Optional[Callable[[], None]] = None,
    spa_mode: bool = False,
) -> Any:
    """Render sidebar-only desktop shell (no big top header bar).

    In standard mode returns QuickCaptureModal; in spa_mode returns (QuickCaptureModal, set_active_route).
    """
    ui.add_head_html(GLOBAL_STYLE_HTML)

    saved_theme = get_setting("theme", "dark") or "dark"
    dark_mode = ui.dark_mode(value=(saved_theme == "dark"))

    quick_capture = QuickCaptureModal(on_saved=on_note_saved)

    # Left navigation sidebar — always visible (breakpoint=0); collapses to sleek 58px icon rail on split-screen (<1050px)
    sidebar_state = {"mini": False, "manual": False}

    drawer = (
        ui.left_drawer(value=True, bordered=True)
        .props("breakpoint=0 :width=224 :mini-width=58")
        .classes("space-sidebar p-2.5 gap-1.5")
    )

    mini_only_tooltips: list[Any] = []

    def _apply_mini(is_mini: bool) -> None:
        sidebar_state["mini"] = is_mini
        if is_mini:
            drawer.props("mini")
        else:
            drawer.props(remove="mini")
        collapse_btn.props(
            f"icon={'chevron_right' if is_mini else 'chevron_left'}"
        )
        for tip in mini_only_tooltips:
            tip.set_visibility(is_mini)

    def _toggle_sidebar_manual() -> None:
        sidebar_state["manual"] = True
        _apply_mini(not sidebar_state["mini"])

    def _on_viewport_check(e: Any) -> None:
        if sidebar_state["manual"]:
            return
        args = e.args if isinstance(e.args, dict) else {}
        want_mini = bool(args.get("mini", False))
        if want_mini != sidebar_state["mini"]:
            _apply_mini(want_mini)

    ui.on("sidebar_viewport_mode", _on_viewport_check)
    ui.run_javascript(
        """
        (() => {
          function checkSidebarWidth() {
            emitEvent('sidebar_viewport_mode', { mini: window.innerWidth < 1050 });
          }
          checkSidebarWidth();
          if (!window._spaceSidebarResizeBound) {
            window._spaceSidebarResizeBound = true;
            window.addEventListener('resize', () => {
              clearTimeout(window._spaceSidebarResizeT);
              window._spaceSidebarResizeT = setTimeout(checkSidebarWidth, 120);
            });
          }
        })();
        """
    )

    with drawer:
        # Bespoke Space Monitor emblem + prominent title + collapse toggle
        with ui.row().classes(
            "sidebar-header-row w-full items-center justify-between gap-1.5 px-1 pt-1 pb-2 flex-nowrap"
        ):
            with ui.row().classes("items-center gap-2.5 cursor-pointer flex-nowrap min-w-0").on(
                "click", lambda: ui.navigate.to("/")
            ):
                ui.html(
                    '<img src="/assets/space_intel_logo_v1.svg" width="36" height="36" '
                    'alt="Space Monitor" style="border-radius:9px;flex-shrink:0;display:block;" />'
                )
                ui.label("Space Monitor").classes(
                    "sidebar-label text-xl font-extrabold tracking-tight leading-none truncate"
                )
            collapse_btn = ui.button(
                icon="chevron_left",
                on_click=_toggle_sidebar_manual,
            ).props("flat round dense size=xs color=grey-5").classes("sidebar-label shrink-0")
            with collapse_btn:
                ui.tooltip("Collapse Sidebar")

        # Persistent Quick Capture button in unified primary accent
        qc_btn = ui.button(
            icon="add",
            on_click=lambda: quick_capture.open(),
        ).props("color=primary unelevated no-caps").classes(
            "sidebar-qc-btn w-full py-1.5 mb-1 font-semibold text-sm rounded-lg"
        )
        with qc_btn:
            ui.label("Quick Capture").classes("sidebar-label ml-1.5")
            qc_tip = ui.tooltip("Quick Capture")
            qc_tip.set_visibility(False)
            mini_only_tooltips.append(qc_tip)

        ui.separator().classes("mb-1")

        # Navigation tabs (client-side SPA switching in spa_mode; native href fallback otherwise)
        dash_unread_dot = None
        nav_badges: dict[str, dict[str, Any]] = {}
        nav_buttons: dict[str, Any] = {}
        active_cls = "bg-sky-500/20 text-sky-400 font-semibold border-l-2 border-sky-400"
        idle_cls = "opacity-80 hover:opacity-100 hover:bg-white/5"

        for label, route, icon_name in NAV_ITEMS:
            is_active = route == active_route
            if spa_mode:
                btn = ui.button(
                    icon=icon_name,
                    on_click=lambda r=route: ui.navigate.to(r),
                ).classes(
                    "sidebar-nav-btn w-full justify-start rounded-lg px-2.5 py-2 text-sm transition-colors"
                ).props(
                    f"flat no-caps align=left color={'primary' if is_active else 'grey-4'}"
                )
            else:
                btn = ui.button(
                    icon=icon_name,
                ).classes(
                    "sidebar-nav-btn w-full justify-start rounded-lg px-2.5 py-2 text-sm transition-colors"
                ).props(
                    f"flat no-caps align=left href='{route}' color={'primary' if is_active else 'grey-4'}"
                )
            btn.classes(active_cls if is_active else idle_cls)
            nav_buttons[route] = btn
            with btn:
                ui.label(label).classes("sidebar-label ml-2.5")
                nav_tip = ui.tooltip(label)
                nav_tip.set_visibility(False)
                mini_only_tooltips.append(nav_tip)
                if route == "/":
                    ui.space().classes("sidebar-label")
                    dash_unread_dot = ui.element("span").classes("sidebar-label shrink-0").style(
                        "width: 8px; height: 8px; border-radius: 50%; background: #38bdf8; "
                        "box-shadow: 0 0 6px rgba(56, 189, 248, 0.7);"
                    )
                    dash_unread_dot.set_visibility(False)
                elif route in ("/news", "/x"):
                    ui.space().classes("sidebar-label")
                    with ui.row().classes("sidebar-label items-center gap-1 flex-nowrap shrink-0"):
                        u_badge = ui.badge("0", color="primary").classes(
                            "text-[11px] font-bold px-1.5 py-0.5 leading-none"
                        )
                        u_badge.set_visibility(False)
                        tr_badge = ui.badge("0", color="amber-8").classes(
                            "text-[11px] font-bold px-1.5 py-0.5 leading-none"
                        )
                        tr_badge.set_visibility(False)
                    nav_badges[route] = {"unread": u_badge, "to_read": tr_badge}

        ui.space()
        ui.separator().classes("my-1.5")

        # Quiet Sync status + Theme toggle + Expand button (when in mini mode)
        with ui.row().classes("sidebar-footer-row w-full items-center justify-between gap-1 px-1.5"):
            with ui.row().classes("items-center gap-2 min-w-0 flex-nowrap") as status_wrap:
                status_dot = ui.element("span").style(
                    "width: 7px; height: 7px; border-radius: 50%; background: #64748b; flex-shrink: 0;"
                )
                status_label = ui.label("").classes(
                    "sidebar-label text-xs opacity-65 truncate cursor-default"
                )

            def _toggle_theme() -> None:
                dark_mode.toggle()
                new_theme = "dark" if dark_mode.value else "light"
                set_setting("theme", new_theme)
                theme_btn.props(f"icon={'light_mode' if dark_mode.value else 'dark_mode'}")

            with ui.row().classes("items-center gap-0.5"):
                expand_btn = ui.button(
                    icon="chevron_right",
                    on_click=_toggle_sidebar_manual,
                ).props("flat round dense color=grey-5").classes("sidebar-mini-only")
                with expand_btn:
                    ui.tooltip("Expand Sidebar")
                theme_btn = ui.button(
                    icon="light_mode" if dark_mode.value else "dark_mode",
                    on_click=_toggle_theme,
                ).props("flat round dense color=grey-5").tooltip("Toggle Dark / Light Mode")

        _dot_colors = {
            "positive": "#22c55e",
            "amber": "#f59e0b",
            "grey": "#64748b",
        }

        def _refresh_sidebar_indicators() -> None:
            info = get_sync_status_info()
            status_label.set_text(info["label"])
            dot_hex = _dot_colors.get(info["color"], "#64748b")
            status_dot.style(
                f"width: 7px; height: 7px; border-radius: 50%; background: {dot_hex}; flex-shrink: 0;"
            )
            safe_tip = (info["tooltip"] or "").replace('"', "'")
            status_wrap.props(f'title="{safe_tip}"')

            try:
                counts = get_sidebar_badge_counts()
                if dash_unread_dot is not None:
                    has_new = counts["total_unread"] > 0
                    dash_unread_dot.set_visibility(has_new)
                    if has_new:
                        dash_unread_dot.props(
                            f'title="{counts["total_unread"]} unread items"'
                        )
                route_map = {
                    "/news": (counts["news_unread"], counts["news_to_read"]),
                    "/x": (counts["x_unread"], counts["x_to_read"]),
                }
                for r_key, (u_cnt, tr_cnt) in route_map.items():
                    pair = nav_badges.get(r_key)
                    if not pair:
                        continue
                    u_b, tr_b = pair["unread"], pair["to_read"]
                    u_b.set_text(str(u_cnt))
                    u_b.set_visibility(u_cnt > 0)
                    u_b.props(f'title="{u_cnt} unread"')
                    tr_b.set_text(str(tr_cnt))
                    tr_b.set_visibility(tr_cnt > 0)
                    tr_b.props(f'title="{tr_cnt} in To Read"')
            except Exception:
                pass

        current_route_ref = {"route": active_route}
        nav_route_order = [r for _, r, _ in NAV_ITEMS]
        cycle_timer_ref: dict[str, Any] = {"timer": None}

        def set_active_route(new_route: str) -> None:
            norm = "/" if not new_route or new_route == "/" else "/" + new_route.strip("/").split("?")[0]
            current_route_ref["route"] = norm
            reader_state.current_route = norm
            for r_key, b in nav_buttons.items():
                is_act = r_key == norm
                if is_act:
                    b.props("color=primary", remove="color=grey-4")
                    b.classes(add=active_cls, remove=idle_cls)
                else:
                    b.props("color=grey-4", remove="color=primary")
                    b.classes(add=idle_cls, remove=active_cls)

        def _on_sidebar_tab_cycle(e: Any) -> None:
            args = e.args if isinstance(e.args, dict) else {}
            delta = 1 if int(args.get("delta", 1)) >= 0 else -1
            cur = current_route_ref["route"]
            idx = nav_route_order.index(cur) if cur in nav_route_order else 0
            nxt = nav_route_order[(idx + delta) % len(nav_route_order)]
            # Instant visual highlight on sidebar; debounce heavy page mount by 140ms so rapid cycling skips intermediate tabs
            set_active_route(nxt)
            prev_t = cycle_timer_ref.get("timer")
            if prev_t is not None:
                try:
                    prev_t.cancel()
                except Exception:
                    pass

            def _commit_nav(target: str = nxt) -> None:
                cycle_timer_ref["timer"] = None
                ui.navigate.to(target)
                ui.run_javascript(
                    "setTimeout(() => {"
                    " const p = document.querySelector('.q-page');"
                    " if (p) { if (!p.hasAttribute('tabindex')) p.setAttribute('tabindex', '-1'); p.focus({ preventScroll: true }); }"
                    "}, 30);"
                )

            cycle_timer_ref["timer"] = ui.timer(0.02, _commit_nav, once=True)

        def _on_sidebar_tab_jump(e: Any) -> None:
            args = e.args if isinstance(e.args, dict) else {}
            idx = int(args.get("index", 0))
            if 0 <= idx < len(nav_route_order):
                prev_t = cycle_timer_ref.get("timer")
                if prev_t is not None:
                    try:
                        prev_t.cancel()
                    except Exception:
                        pass
                    cycle_timer_ref["timer"] = None
                target = nav_route_order[idx]
                set_active_route(target)
                ui.navigate.to(target)
                ui.run_javascript(
                    "setTimeout(() => {"
                    " const p = document.querySelector('.q-page');"
                    " if (p) { if (!p.hasAttribute('tabindex')) p.setAttribute('tabindex', '-1'); p.focus({ preventScroll: true }); }"
                    "}, 30);"
                )

        def _on_reader_ctrl_w(_e: Any) -> None:
            if current_route_ref["route"] != "/reader":
                return
            aid = reader_state.active_tab_id
            if aid is None and reader_state.open_tab_ids:
                aid = reader_state.open_tab_ids[-1]
            if aid is None:
                return
            if callable(reader_state.active_close_handler):
                reader_state.active_close_handler(int(aid))
            else:
                ret = reader_state.close_tab(int(aid))
                if ret and ret != "/reader":
                    ui.navigate.to(ret)

        def _on_reader_mid_close(e: Any) -> None:
            args = e.args if isinstance(e.args, dict) else {}
            aid = args.get("id")
            if aid is None:
                return
            if callable(reader_state.active_close_handler):
                reader_state.active_close_handler(int(aid))
            else:
                ret = reader_state.close_tab(int(aid))
                if ret and ret != "/reader":
                    ui.navigate.to(ret)

        ui.on("sidebar_tab_cycle", _on_sidebar_tab_cycle)
        ui.on("sidebar_tab_jump", _on_sidebar_tab_jump)
        ui.on("reader_ctrl_w_close", _on_reader_ctrl_w)
        ui.on("reader_middle_close", _on_reader_mid_close)

        _refresh_sidebar_indicators()
        reader_state.register_badge_listener(_refresh_sidebar_indicators)
        # Gentle 30s fallback for background sync status dot (badges update immediately via events)
        ui.timer(30.0, _refresh_sidebar_indicators)

    if spa_mode:
        return quick_capture, set_active_route
    return quick_capture


def build_spa_layout(initial_route: str = "/") -> tuple[QuickCaptureModal, Callable[[str], None]]:
    """Build persistent Single-Page App shell and return (QuickCaptureModal, set_active_route)."""
    return build_layout(page_title="Space Monitor", active_route=initial_route, spa_mode=True)
