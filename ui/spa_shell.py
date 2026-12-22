"""Single-Page App (SPA) shell with keep-alive tab caching for instant (<5ms) tab switching."""

from typing import Any, Callable, Optional

from nicegui import ui

from ui.components.reader_state import reader_state
from ui.layout import build_spa_layout
from ui.pages.analytics import register_statistics_page
from ui.pages.dashboard import register_dashboard_page
from ui.pages.economics import register_economics_page
from ui.pages.intel_log import register_intel_log_page
from ui.pages.launches import register_launches_page
from ui.pages.news import register_news_page
from ui.pages.reader import register_reader_page
from ui.pages.settings import register_settings_page
from ui.pages.x_feed import register_x_feed_page


def register_spa_shell() -> None:
    """Mount all Space Monitor views inside a persistent keep-alive tab stack."""
    render_dashboard = register_dashboard_page(register_route=False)
    render_launches = register_launches_page(register_route=False)
    render_news = register_news_page(register_route=False)
    render_x_feed = register_x_feed_page(register_route=False)
    render_reader, open_article_route = register_reader_page(register_route=False)
    render_intel_log = register_intel_log_page(register_route=False)
    render_statistics = register_statistics_page(register_route=False)
    render_economics = register_economics_page(register_route=False)
    render_settings = register_settings_page(register_route=False)

    @ui.page("/")
    @ui.page("/{_:path}")
    def spa_root() -> None:
        quick_capture, set_active_route = build_spa_layout(initial_route="/")

        # Keep-alive container stack: each route mounts lazily once and stays in the DOM.
        # Switching tabs only toggles CSS visibility (zero widget teardown/rebuild).
        pane_stack = ui.element("div").classes("w-full")
        panes: dict[str, Any] = {}
        activators: dict[str, Optional[Callable[..., None]]] = {}

        def _mount_and_show(
            route: str,
            builder: Callable[[], Optional[Callable[..., None]]],
            activate_kwargs: Optional[dict[str, Any]] = None,
        ) -> None:
            set_active_route(route)
            if route != "/intel-log":
                quick_capture.set_on_saved(None)

            # Hide other panes first
            for r_key, p_el in panes.items():
                if r_key != route:
                    p_el.classes(remove="spa-pane-active")
                    p_el.set_visibility(False)

            if route not in panes:
                with pane_stack:
                    pane = ui.element("div").classes("w-full spa-pane-active")
                panes[route] = pane
                with pane:
                    act_fn = builder()
                activators[route] = act_fn if callable(act_fn) else None
                # Clear dirty flag since we just rendered fresh
                reader_state.consume_dirty(route)
            else:
                panes[route].classes(add="spa-pane-active")
                panes[route].set_visibility(True)
                act_fn = activators.get(route)
                if callable(act_fn):
                    act_fn(**(activate_kwargs or {}))

        def _page_dashboard() -> None:
            _mount_and_show("/", lambda: render_dashboard(quick_capture=quick_capture))

        def _page_launches() -> None:
            _mount_and_show("/launches", lambda: render_launches(quick_capture=quick_capture))

        def _page_news(section: int = 0, tab: str = "inbox", feed: str = "all") -> None:
            _mount_and_show(
                "/news",
                lambda: render_news(section=section, tab=tab, feed=feed, quick_capture=quick_capture),
                activate_kwargs={"section": section, "tab": tab, "feed": feed},
            )

        def _page_x(tab: str = "inbox") -> None:
            _mount_and_show(
                "/x",
                lambda: render_x_feed(tab=tab, quick_capture=quick_capture),
                activate_kwargs={"tab": tab},
            )

        def _page_reader() -> None:
            _mount_and_show("/reader", lambda: render_reader(quick_capture=quick_capture))

        def _page_open_article(article_id: int) -> None:
            open_article_route(article_id)

        def _page_intel_log() -> None:
            _mount_and_show("/intel-log", lambda: render_intel_log(quick_capture=quick_capture))

        def _page_statistics() -> None:
            _mount_and_show("/statistics", lambda: render_statistics(quick_capture=quick_capture))

        def _page_economics() -> None:
            _mount_and_show("/economics", lambda: render_economics(quick_capture=quick_capture))

        def _page_settings() -> None:
            _mount_and_show("/settings", lambda: render_settings(quick_capture=quick_capture))

        # Hidden lightweight URL router: keeps all ui.navigate.to(...) URLs & history working
        ui.sub_pages(
            {
                "/": _page_dashboard,
                "/launches": _page_launches,
                "/news": _page_news,
                "/x": _page_x,
                "/reader": _page_reader,
                "/open-article/{article_id}": _page_open_article,
                "/intel-log": _page_intel_log,
                "/statistics": _page_statistics,
                "/economics": _page_economics,
                "/settings": _page_settings,
            }
        ).classes("hidden")
