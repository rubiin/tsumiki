from collections.abc import Iterable
from typing import Literal

from fabric.utils import Gtk
from fabric.widgets.widget import Widget


class ListBoxRow(Gtk.ListBoxRow, Widget):
    """A simple widget to create a list box with various properties."""

    def __init__(
        self,
        name: str | None = None,
        visible: bool = True,
        all_visible: bool = False,
        style: str | None = None,
        style_classes: Iterable[str] | str | None = None,
        tooltip_text: str | None = None,
        tooltip_markup: str | None = None,
        h_align: Literal["fill", "start", "end", "center", "baseline"]
        | Gtk.Align
        | None = None,
        v_align: Literal["fill", "start", "end", "center", "baseline"]
        | Gtk.Align
        | None = None,
        h_expand: bool = False,
        v_expand: bool = False,
        size: Iterable[int] | int | None = None,
        child: Gtk.Widget | None = None,
        selectable: bool = True,
        activatable: bool = True,
        **kwargs,
    ):
        gtk_kwargs = {"selectable": selectable, "activatable": activatable}
        if child is not None:
            gtk_kwargs["child"] = child
        Gtk.ListBoxRow.__init__(self, **gtk_kwargs)
        Widget.__init__(
            self,
            name,
            visible,
            all_visible,
            style,
            style_classes,
            tooltip_text,
            tooltip_markup,
            h_align,
            v_align,
            h_expand,
            v_expand,
            size,
            **kwargs,
        )
