"""System clipboard access."""

import re
from collections.abc import Callable

from fabric.core.service import Signal
from fabric.utils import Gdk, Gtk

from services.base import SingletonService
from utils import process

_HTML_IMG_RE = re.compile(r"^\s*<img\s+")


class ClipboardService(SingletonService):
    """System clipboard and clipboard-history operations."""

    @Signal
    def changed(self) -> None:
        """Emitted when another process or widget changes clipboard ownership."""

    def __init__(self, clipboard=None, **kwargs):
        super().__init__(**kwargs)
        self._clipboard = (
            clipboard
            if clipboard is not None
            else Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        )
        self._clipboard.connect("owner-change", self._on_owner_change)

    def get_text(self) -> str:
        """Return current text, or an empty string when no text is available."""
        return self._clipboard.wait_for_text() or ""

    def set_text(self, text: str) -> None:
        """Replace clipboard contents with *text*."""
        self._clipboard.set_text(text, -1)
        self._clipboard.store()

    def clear(self) -> None:
        """Clear current clipboard contents."""
        self._clipboard.clear()

    def list_history(self, callback: Callable[[list[str]], None]) -> None:
        """Return raw `cliphist list` entries to *callback*."""

        def done(success: bool, stdout: bytes, _stderr: bytes) -> None:
            callback(_history_items(stdout) if success else [])

        process.run_command_bytes_async(["cliphist", "list"], done)

    def decode_item(self, item_id, callback: Callable[[bytes], None]) -> None:
        """Return decoded history item *item_id*, or empty bytes on failure."""

        def done(success: bool, stdout: bytes, _stderr: bytes) -> None:
            callback(stdout if success else b"")

        process.run_command_bytes_async(["cliphist", "decode", item_id], done)

    def paste_item(
        self, item_id, on_done: Callable[[bool], None] | None = None
    ) -> None:
        """Restore history item *item_id* to the system clipboard."""

        def finish(success: bool) -> None:
            if on_done:
                on_done(success)

        def decoded(success: bool, stdout: bytes, _stderr: bytes) -> None:
            if not success or not stdout:
                finish(False)
                return
            process.run_command_bytes_async(
                ["wl-copy"],
                lambda ok, _out, _err: finish(ok),
                stdin=stdout,
            )

        process.run_command_bytes_async(["cliphist", "decode", item_id], decoded)

    def delete_item(
        self, item_id, on_done: Callable[[bool], None] | None = None
    ) -> None:
        """Delete history item *item_id*."""

        def done(success: bool, _stdout: bytes, _stderr: bytes) -> None:
            if on_done:
                on_done(success)

        process.run_command_bytes_async(["cliphist", "delete", item_id], done)

    def clear_history(
        self, on_done: Callable[[bool], None] | None = None, *_args
    ) -> None:
        """Remove all clipboard history."""

        def done(success: bool, _stdout: bytes, _stderr: bytes) -> None:
            if on_done:
                on_done(success)

        process.run_command_bytes_async(["cliphist", "wipe"], done)

    @staticmethod
    def is_image_data(content: str) -> bool:
        """Determine if clipboard content is likely image data."""
        return (
            content.startswith("data:image/")
            or content.startswith("\x89PNG")
            or content.startswith("GIF8")
            or content.startswith("\xff\xd8\xff")
            or _HTML_IMG_RE.match(content) is not None
            or (
                "binary" in content.lower()
                and any(
                    ext in content.lower()
                    for ext in ["jpg", "jpeg", "png", "bmp", "gif"]
                )
            )
        )

    @staticmethod
    def is_file_image(content: str) -> bool:
        """Check whether *content* points to an image file URL."""
        return content.startswith("file:///") and content.endswith(
            (".png", ".jpg", ".jpeg", ".bmp", ".gif")
        )

    def _on_owner_change(self, *_args) -> None:
        self.emit("changed")


def _history_items(output: bytes | str) -> list[str]:
    """Decode and filter raw `cliphist list` output."""
    if isinstance(output, bytes):
        output = output.decode("utf-8", errors="replace")
    output = output.strip()
    if not output:
        return []
    return [
        line
        for line in output.splitlines()
        if line and "<meta http-equiv" not in line
    ]
