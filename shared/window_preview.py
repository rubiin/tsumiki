"""Shared popup content for window capture previews."""

from collections.abc import Callable
from io import BytesIO
from typing import Any

from fabric.utils import GdkPixbuf, logger
from fabric.widgets.box import Box
from fabric.widgets.image import Image
from fabric.widgets.label import Label

from utils.i18n import _


def pixbuf_from_preview(image) -> GdkPixbuf.Pixbuf | None:
    """Encode a captured Pillow image into a pixbuf for GTK."""
    data = BytesIO()
    try:
        image.save(data, format="PNG")
        loader = GdkPixbuf.PixbufLoader()
        loader.write(data.getvalue())
        loader.close()
        return loader.get_pixbuf()
    except Exception as err:
        logger.debug(f"[window_preview] Could not decode window preview: {err}")
        return None


class WindowPreviewPopover(Box):
    """Popup content that shows a loading state and a window preview."""

    def __init__(
        self,
        *,
        name: str = "window-preview",
        image_name: str = "window-preview-image",
        status_name: str = "window-preview-status",
        parent=None,
        **kwargs,
    ):
        super().__init__(
            name=name,
            orientation="v",
            spacing=6,
            h_align="center",
            **kwargs,
        )
        self._parent = parent
        self._generation = 0
        self._destroyed = False
        self._capture: Callable[..., Any] | None = None
        self.connect("destroy", self._on_destroy)

        self.image = Image(name=image_name, h_align="center", visible=False)
        self.status = Label(
            name=status_name,
            label=_("common.loading"),
            h_align="center",
        )
        self.children = (self.image, self.status)

    def _on_destroy(self, *_args) -> None:
        self._destroyed = True
        self._generation += 1

    def set_capture(self, capture: Callable[..., Any] | None) -> None:
        """Set the function that starts a capture with on_done/on_error callbacks."""
        self._capture = capture

    def _show_status(self, text: str) -> None:
        self.image.set_visible(False)
        self.status.set_label(text)
        self.status.show()

    def refresh(self) -> None:
        """Start a fresh capture for this popup."""
        if self._destroyed:
            return
        self._generation += 1
        generation = self._generation
        self._show_status(_("common.loading"))
        if self._capture is None:
            self._show_status(_("common.preview_error"))
            return
        try:
            self._capture(
                on_done=lambda image: self._on_capture_done(generation, image),
                on_error=lambda error: self._on_capture_error(generation, error),
            )
        except Exception as err:
            self._on_capture_error(generation, err)

    def _on_capture_done(self, generation: int, image) -> bool:
        if self._destroyed or generation != self._generation:
            return False
        pixbuf = pixbuf_from_preview(image)
        if pixbuf is None:
            self._show_status(_("common.preview_error"))
            return False
        self.image.set_from_pixbuf(pixbuf)
        self.status.set_visible(False)
        self.image.show()
        return False

    def _on_capture_error(self, generation: int, error: Exception) -> bool:
        if self._destroyed or generation != self._generation:
            return False
        logger.debug(f"[window_preview] Window preview failed: {error}")
        self._show_status(_("common.preview_error"))
        return False
