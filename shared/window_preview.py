"""Shared popup content for window capture previews."""

from collections.abc import Callable
from io import BytesIO
from typing import Any

from fabric.utils import GdkPixbuf, logger
from fabric.widgets.box import Box
from fabric.widgets.button import Button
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
    """Popup content that shows loading state and window preview(s)."""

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
        self._targets: list[dict[str, Any]] = []
        self._capture_window: Callable[..., Any] | None = None
        self._max_size = (200, 130)
        self._image_name = image_name
        self._status_name = status_name
        self.connect("destroy", self._on_destroy)

        self.items_box = Box(
            name=f"{name}-items",
            orientation="h",
            spacing=8,
            h_align="center",
            visible=False,
        )
        self.status = Label(
            name=status_name,
            label=_("common.loading"),
            h_align="center",
        )
        self.children = (self.items_box, self.status)

    def _on_destroy(self, *_args) -> None:
        self._destroyed = True
        self._generation += 1

    def set_targets(
        self,
        targets: list[dict[str, Any]],
        *,
        capture_window: Callable[..., Any] | None,
        max_size: tuple[int, int] = (200, 130),
    ) -> None:
        """Set windows to preview.

        Each target needs address and optional title/on_activate.
        """
        self._targets = [dict(target) for target in targets]
        self._capture_window = capture_window
        self._max_size = max_size

    def _show_status(self, text: str) -> None:
        self.items_box.set_visible(False)
        self.status.set_label(text)
        self.status.show()

    def _clear_items(self) -> None:
        for child in list(self.items_box.get_children()):
            self.items_box.remove(child)
            child.destroy()

    def refresh(self) -> None:
        """Start fresh captures for current targets."""
        if self._destroyed:
            return
        self._generation += 1
        generation = self._generation
        self._clear_items()
        if not self._targets:
            self._show_status(_("common.preview_error"))
            return
        if self._capture_window is None:
            self._show_status(_("common.preview_error"))
            return

        self.status.set_visible(False)
        self.items_box.set_visible(True)
        for target in self._targets:
            self._add_target_card(generation, target)

    def _add_target_card(self, generation: int, target: dict[str, Any]) -> None:
        image = Image(name=self._image_name, h_align="center", visible=False)
        card_status = Label(
            name=self._status_name,
            label=_("common.loading"),
            h_align="center",
        )
        title_text = str(target.get("title") or "").strip()
        children: list[Any] = [image, card_status]
        if title_text:
            children.append(
                Label(
                    name=f"{self.get_name()}-title",
                    label=title_text,
                    h_align="center",
                    ellipsization="end",
                    max_chars_width=24,
                )
            )
        card = Box(
            name=f"{self.get_name()}-item",
            orientation="v",
            spacing=4,
            h_align="center",
            children=children,
        )

        on_activate = target.get("on_activate")
        if callable(on_activate):
            button = Button(
                name=f"{self.get_name()}-item-button",
                child=card,
                on_clicked=lambda *_args, cb=on_activate: cb(),
            )
            self.items_box.add(button)
        else:
            self.items_box.add(card)

        address = str(target.get("address") or "")
        try:
            self._capture_window(
                address=address,
                max_size=self._max_size,
                on_done=lambda img, gen=generation, im=image, st=card_status: (
                    self._on_capture_done(gen, im, st, img)
                ),
                on_error=lambda err, gen=generation, st=card_status: (
                    self._on_capture_error(gen, st, err)
                ),
            )
        except Exception as err:
            self._on_capture_error(generation, card_status, err)

    def _on_capture_done(
        self, generation: int, image: Image, status: Label, img
    ) -> bool:
        if self._destroyed or generation != self._generation:
            return False
        pixbuf = pixbuf_from_preview(img)
        if pixbuf is None:
            status.set_label(_("common.preview_error"))
            status.show()
            return False
        image.set_from_pixbuf(pixbuf)
        status.set_visible(False)
        image.show()
        return False

    def _on_capture_error(
        self, generation: int, status: Label, error: Exception
    ) -> bool:
        if self._destroyed or generation != self._generation:
            return False
        logger.debug(f"[window_preview] Window preview failed: {error}")
        status.set_label(_("common.preview_error"))
        status.show()
        return False
