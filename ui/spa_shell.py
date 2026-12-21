"""Single-Page App (SPA) shell using NiceGUI ui.sub_pages for instant zero-reload tab switching."""

from nicegui import ui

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
    """Mount all Space Monitor views inside a single persistent sidebar shell via ui.sub_pages."""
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

        def _page_dashboard() -> None:
            set_active_route("/")
            quick_capture.set_on_saved(None)
            render_dashboard(quick_capture=quick_capture)

        def _page_launches() -> None:
            set_active_route("/launches")
            quick_capture.set_on_saved(None)
            render_launches(quick_capture=quick_capture)

        def _page_news(section: int = 0, tab: str = "inbox", feed: str = "all") -> None:
            set_active_route("/news")
            quick_capture.set_on_saved(None)
            render_news(section=section, tab=tab, feed=feed, quick_capture=quick_capture)

        def _page_x(tab: str = "inbox") -> None:
            set_active_route("/x")
            quick_capture.set_on_saved(None)
            render_x_feed(tab=tab, quick_capture=quick_capture)

        def _page_reader() -> None:
            set_active_route("/reader")
            quick_capture.set_on_saved(None)
            render_reader(quick_capture=quick_capture)

        def _page_open_article(article_id: int) -> None:
            open_article_route(article_id)

        def _page_intel_log() -> None:
            set_active_route("/intel-log")
            render_intel_log(quick_capture=quick_capture)

        def _page_statistics() -> None:
            set_active_route("/statistics")
            quick_capture.set_on_saved(None)
            render_statistics(quick_capture=quick_capture)

        def _page_economics() -> None:
            set_active_route("/economics")
            quick_capture.set_on_saved(None)
            render_economics(quick_capture=quick_capture)

        def _page_settings() -> None:
            set_active_route("/settings")
            quick_capture.set_on_saved(None)
            render_settings(quick_capture=quick_capture)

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
        ).classes("w-full")
