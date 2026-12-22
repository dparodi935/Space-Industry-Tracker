"""Shared in-memory state for internal multi-tab article reader and cross-page navigation."""

from typing import Any, Optional


class ReaderState:
    """Tracks open internal article tabs and pending navigation focus."""

    def __init__(self) -> None:
        self.open_tab_ids: list[int] = []
        self.active_tab_id: Optional[int] = None
        self.pending_news_focus: Optional[dict[str, Any]] = None
        self.current_route: str = "/"
        self.tab_return_routes: dict[int, str] = {}
        self.active_close_handler: Optional[Any] = None
        self.dirty_tabs: set[str] = set()
        self._badge_listeners: list[Any] = []
        self.last_news_state: dict[str, Any] = {
            "is_primary": 0,
            "triage_tab": "inbox",
            "feed_id": None,
            "query": "",
            "starred_only": False,
            "page": 0,
        }

    def mark_dirty(self, *routes: str) -> None:
        """Mark one or more keep-alive tabs as needing a refresh on next visit."""
        for r in routes:
            if r:
                self.dirty_tabs.add(r)

    def consume_dirty(self, route: str) -> bool:
        if route in self.dirty_tabs:
            self.dirty_tabs.discard(route)
            return True
        return False

    def register_badge_listener(self, fn: Any) -> None:
        if fn not in self._badge_listeners:
            self._badge_listeners.append(fn)

    def unregister_badge_listener(self, fn: Any) -> None:
        try:
            self._badge_listeners.remove(fn)
        except ValueError:
            pass

    def notify_badges_changed(self) -> None:
        """Immediately refresh sidebar unread/to-read badges without waiting for a poll."""
        dead: list[Any] = []
        for fn in list(self._badge_listeners):
            try:
                fn()
            except Exception:
                dead.append(fn)
        for fn in dead:
            self.unregister_badge_listener(fn)

    def save_news_state(
        self,
        is_primary: int,
        triage_tab: str,
        feed_id: Optional[int],
        query: str,
        starred_only: bool,
        page: int,
    ) -> None:
        self.last_news_state = {
            "is_primary": int(is_primary),
            "triage_tab": str(triage_tab or "inbox"),
            "feed_id": feed_id,
            "query": str(query or ""),
            "starred_only": bool(starred_only),
            "page": max(0, int(page)),
        }

    def open_tab(self, article_id: int, return_route: Optional[str] = None) -> None:
        """Explicitly open an article in a new internal reader tab (or focus if already open)."""
        aid = int(article_id)
        if aid not in self.open_tab_ids:
            self.open_tab_ids.append(aid)
        self.active_tab_id = aid
        effective_return = return_route if return_route is not None else self.current_route
        if effective_return and effective_return != "/reader":
            self.tab_return_routes[aid] = effective_return

    def replace_active_or_open(self, article_id: int) -> None:
        """Open article in the current active reader tab without spawning a new tab."""
        aid = int(article_id)
        if aid in self.open_tab_ids:
            self.active_tab_id = aid
            return
        if self.active_tab_id in self.open_tab_ids:
            idx = self.open_tab_ids.index(self.active_tab_id)
            self.open_tab_ids[idx] = aid
            self.active_tab_id = aid
        else:
            self.open_tab_ids.append(aid)
            self.active_tab_id = aid

    def close_tab(self, article_id: int) -> Optional[str]:
        aid = int(article_id)
        ret_route = self.tab_return_routes.pop(aid, None)
        if aid not in self.open_tab_ids:
            return ret_route
        idx = self.open_tab_ids.index(aid)
        self.open_tab_ids.remove(aid)
        if self.active_tab_id == aid:
            if not self.open_tab_ids:
                self.active_tab_id = None
            elif idx < len(self.open_tab_ids):
                self.active_tab_id = self.open_tab_ids[idx]
            else:
                self.active_tab_id = self.open_tab_ids[-1]
        return ret_route

    def close_all_tabs(self) -> None:
        self.open_tab_ids.clear()
        self.tab_return_routes.clear()
        self.active_tab_id = None

    def set_active_tab(self, article_id: int) -> None:
        aid = int(article_id)
        if aid in self.open_tab_ids:
            self.active_tab_id = aid

    def set_news_focus(
        self,
        article_id: Optional[int] = None,
        is_primary: int = 0,
        triage_status: str = "inbox",
    ) -> None:
        self.pending_news_focus = {
            "article_id": int(article_id) if article_id is not None else None,
            "is_primary": int(is_primary),
            "triage_status": triage_status,
        }

    def pop_news_focus(self) -> Optional[dict[str, Any]]:
        focus = self.pending_news_focus
        self.pending_news_focus = None
        return focus


reader_state = ReaderState()
