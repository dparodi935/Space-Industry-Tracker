"""Global Quick Capture popup modal: append to an existing Intel File or create/edit a full Intel File."""

from datetime import date
from typing import Any, Callable, Optional

from nicegui import ui

from db.repository import (
    append_to_note_file,
    create_note,
    get_note,
    list_note_files,
    update_note,
)
from ui.components.reader_state import reader_state


class QuickCaptureModal:
    """Clean popup modal to append a note to an Intel File or create/edit a full Intel File."""

    def __init__(self, on_saved: Optional[Callable[[], None]] = None) -> None:
        self.on_saved = on_saved
        self._editing_note_id: Optional[int] = None
        self._linked_article_id: Optional[int] = None
        self._build_dialog()

    def set_on_saved(self, on_saved: Optional[Callable[[], None]]) -> None:
        self.on_saved = on_saved

    def _file_options(self) -> dict[Any, str]:
        opts: dict[Any, str] = {"new": "+ Create New Intel File"}
        for f in list_note_files():
            opts[f["id"]] = f["title"]
        return opts

    def _build_dialog(self) -> None:
        with (
            ui.dialog().props("transition-show=none transition-hide=none") as self.dialog,
            ui.card().classes("w-full max-w-2xl p-5 gap-2.5"),
        ):
            with ui.row().classes("w-full items-center justify-between"):
                self.heading = ui.label("Add Note to Intel File").classes("text-lg font-bold")
                ui.button(icon="close", on_click=self.dialog.close).props("flat round dense")

            # Target Intel File selector (lazy-populated on open() to keep page switches fast)
            self.target_file_select = ui.select(
                options={"new": "+ Create New Intel File"},
                label="Target Intel File",
                value="new",
                with_input=True,
                on_change=lambda _: self._update_save_button_label(),
            ).props("outlined dense").classes("w-full")

            self.title_input = ui.input(
                label="Entry / File Title *",
                placeholder="e.g., Ariane 64 booster qualification update",
            ).props("outlined dense").classes("w-full")

            self.source_url_input = ui.input(
                label="Source URL (optional)",
                placeholder="https://... or reference link",
            ).props("outlined dense").classes("w-full")

            self.body_input = ui.textarea(
                label="Notes (Markdown) *",
                placeholder="Key facts, technical specs, quotes, analytical takeaways...",
            ).classes("w-full").props("rows=8 outlined")

            with ui.row().classes("w-full justify-end gap-2 mt-2"):
                ui.button("Cancel", on_click=self.dialog.close).props("flat no-caps")
                self.save_btn = ui.button(
                    "Save",
                    icon="save",
                    on_click=self._handle_save,
                ).props("color=primary unelevated no-caps")

        ui.on("popup_ctrl_w_close", lambda _: self.dialog.close() if self.dialog.value else None)

    def _update_save_button_label(self) -> None:
        if self._editing_note_id is not None:
            self.save_btn.set_text("Update File")
        elif self.target_file_select.value and self.target_file_select.value != "new":
            self.save_btn.set_text("Append to File")
        else:
            self.save_btn.set_text("Create File")

    def open(
        self,
        prefill: Optional[dict[str, Any]] = None,
        note_id: Optional[int] = None,
        target_file_id: Optional[int] = None,
    ) -> None:
        """Open modal to append to a target Intel File, create a new File, or edit an existing File."""
        self.target_file_select.options = self._file_options()
        self.target_file_select.update()

        if note_id is not None:
            note = get_note(note_id)
            if not note:
                ui.notify("Intel File not found.", type="warning")
                return
            self._editing_note_id = note_id
            self._linked_article_id = note.get("linked_article_id")
            self.heading.set_text("Edit Intel File")
            self.target_file_select.set_visibility(False)
            self.title_input.set_value(note["title"])
            self.source_url_input.set_value(note.get("source_url") or "")
            self.body_input.set_value(note["body"])
        else:
            data = prefill or {}
            self._editing_note_id = None
            self._linked_article_id = data.get("linked_article_id")
            self.heading.set_text("Add Note to Intel File")
            self.target_file_select.set_visibility(True)

            default_target: Any = int(target_file_id) if target_file_id is not None else "new"
            self.target_file_select.set_value(default_target)
            self.title_input.set_value(data.get("title", ""))
            self.source_url_input.set_value(data.get("source_url") or "")
            self.body_input.set_value(data.get("body") or "")

        self._update_save_button_label()
        self.dialog.open()

    def _handle_save(self) -> None:
        title = (self.title_input.value or "").strip()
        body = (self.body_input.value or "").strip()
        today_iso = date.today().isoformat()
        source_url = (self.source_url_input.value or "").strip() or None

        if not body:
            ui.notify("Notes body is required.", type="warning")
            return

        target_val = self.target_file_select.value
        is_appending = self._editing_note_id is None and target_val and target_val != "new"

        if not is_appending and not title:
            ui.notify("File Title is required when creating a new file.", type="warning")
            return

        try:
            if self._editing_note_id is not None:
                update_note(
                    note_id=self._editing_note_id,
                    title=title,
                    body=body,
                    event_date=today_iso,
                    category="General",
                    source_url=source_url,
                    access_tier="Public",
                    entity_ids=[],
                )
                ui.notify("Intel File updated.", type="positive")
            elif is_appending:
                append_to_note_file(
                    note_id=int(target_val),
                    entry_title=title,
                    entry_body=body,
                    event_date=today_iso,
                    source_url=source_url,
                    extra_entity_ids=[],
                )
                ui.notify("Appended note to Intel File.", type="positive")
            else:
                create_note(
                    title=title,
                    body=body,
                    event_date=today_iso,
                    category="General",
                    source_url=source_url,
                    access_tier="Public",
                    linked_article_id=self._linked_article_id,
                    entity_ids=[],
                )
                ui.notify("New Intel File created.", type="positive")
        except Exception as exc:
            ui.notify(f"Failed to save: {exc}", type="negative")
            return

        self.dialog.close()
        reader_state.mark_dirty("/intel-log")
        if self.on_saved:
            self.on_saved()
