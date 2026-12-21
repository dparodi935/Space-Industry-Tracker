"""Shared in-memory state for internal multi-tab article reader and cross-page navigation."""

from typing import Any, Optional


class ReaderState:
    """Tracks open internal article tabs and pending navigation focus."""

    def __init__(self) -> None:
        self.open_tab_ids: list[int] = []
        self.active_tab_id: Optional[int] = None
        self.pending_news_focus: Optional[dict[str, Any]] = None

    def open_tab(self, article_id: int) -> None:
        """Explicitly open an article in a new internal reader tab (or focus if already open)."""
        aid = int(article_id)
        if aid not in self.open_tab_ids:
            self.open_tab_ids.append(aid)
        self.active_tab_id = aid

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

    def close_tab(self, article_id: int) -> None:
        aid = int(article_id)
        if aid not in self.open_tab_ids:
            return
        idx = self.open_tab_ids.index(aid)
        self.open_tab_ids.remove(aid)
        if self.active_tab_id == aid:
            if not self.open_tab_ids:
                self.active_tab_id = None
            elif idx < len(self.open_tab_ids):
                self.active_tab_id = self.open_tab_ids[idx]
            else:
                self.active_tab_id = self.open_tab_ids[-1]

    def close_all_tabs(self) -> None:
        self.open_tab_ids.clear()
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
