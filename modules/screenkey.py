"""Floating keystroke visualizer, ported from the DMS screenkey plugin.

A full-screen, click-through layer-shell surface holds one card at the chosen
screen corner. The card renders shortcuts as keycaps, typed text, mouse clicks
and held modifiers; ``services.screenkey`` owns the input process and state.
"""

import os

from fabric.utils import Gtk
from fabric.widgets.box import Box
from fabric.widgets.label import Label
from fabric.widgets.revealer import Revealer

from services import screenkey_service
from services.screenkey import mac_symbol
from shared.widget_container import BaseWindow
from utils.constants import SCREENKEY_STATE_FILE
from utils.functions import ensure_directory


def _rounded_rect(ctx, x, y, width, height, radius):
    ctx.new_sub_path()
    ctx.arc(x + width - radius, y + radius, radius, -1.5708, 0)
    ctx.arc(x + width - radius, y + height - radius, radius, 0, 1.5708)
    ctx.arc(x + radius, y + height - radius, radius, 1.5708, 3.1416)
    ctx.arc(x + radius, y + radius, radius, 3.1416, 4.7124)
    ctx.close_path()


class MouseIndicator(Gtk.DrawingArea):
    """Small vector mouse with the pressed button filled in."""

    def __init__(self, button, **kwargs):
        super().__init__(**kwargs)
        self.button = button
        self.set_size_request(14, 22)
        self.get_style_context().add_class("screenkey-mouse-fill")
        self.connect("draw", self._draw)
        self.show()

    def _color(self):
        return self.get_style_context().get_color(Gtk.StateFlags.NORMAL)

    def _draw(self, _widget, ctx):
        outline = self._color()
        ctx.set_line_width(1.5)
        ctx.set_source_rgba(outline.red, outline.green, outline.blue, 0.7)
        _rounded_rect(ctx, 0.75, 0.75, 12.5, 20.5, 6.0)
        ctx.stroke()

        fill = outline
        left = self.button == 272
        right = self.button == 273
        middle = self.button == 274

        ctx.set_source_rgba(fill.red, fill.green, fill.blue, 1.0 if left else 0.0)
        _rounded_rect(ctx, 1.5, 1.5, 5.5, 9.5, 3.0)
        ctx.fill()
        ctx.set_source_rgba(fill.red, fill.green, fill.blue, 1.0 if right else 0.0)
        _rounded_rect(ctx, 7.0, 1.5, 5.5, 9.5, 3.0)
        ctx.fill()
        ctx.set_source_rgba(fill.red, fill.green, fill.blue, 1.0 if middle else 0.0)
        _rounded_rect(ctx, 6.0, 3.0, 2.0, 5.0, 1.0)
        ctx.fill()
        return False


class ScreenkeyOverlay(BaseWindow):
    """Keystroke visualizer card on a click-through full-screen surface."""

    def __init__(self, config, **kwargs):
        self.config = (config.get("modules", {})).get("screenkey", {})
        self.service = screenkey_service
        ensure_directory(os.path.dirname(SCREENKEY_STATE_FILE), sync=True)
        self.service.configure(self.config)

        super().__init__(
            name="screenkey",
            title="tsumiki",
            layer=self.config.get("layer", "overlay"),
            anchor="left top right bottom",
            margin="0px 0px 0px 0px",
            exclusivity="none",
            keyboard_mode="none",
            pass_through=True,
            visible=False,
            all_visible=False,
            **kwargs,
        )

        self.history_box = Box(
            name="screenkey-history", orientation="v", spacing=6, h_align="center"
        )
        self.divider = Box(name="screenkey-divider")
        self.modifier_box = Box(
            name="screenkey-modifiers", orientation="h", spacing=6, h_align="center"
        )
        anchor = str(self.config.get("anchor", "bottom-center"))
        vertical_alignment = (
            Gtk.Align.START
            if anchor.startswith("top")
            else Gtk.Align.END
            if anchor.startswith("bottom")
            else Gtk.Align.CENTER
        )
        self.card = Box(
            name="screenkey-card",
            orientation="v",
            spacing=8,
            h_align=self._alignment(),
            v_align=vertical_alignment,
            v_expand=True,
            children=(self.history_box, self.divider, self.modifier_box),
        )
        self.revealer = Revealer(
            child=self.card,
            transition_type="slide-up",
            transition_duration=180,
            h_align=self._alignment(),
            v_align=vertical_alignment,
            v_expand=True,
        )
        self._rendered_history = None
        self.layer_box = Box(
            name="screenkey-layer",
            orientation="v",
            h_expand=True,
            v_expand=True,
            children=(self.revealer,),
        )
        self.add(self.layer_box)
        self.show_all()

        self.service.connect("updated", self._on_updated)
        self._on_updated()

    # ── rendering ─────────────────────────────────────────────

    def _on_updated(self, *_):
        engine = self.service.engine
        if engine.visible:
            self._render_history()
            self._render_modifiers()
        else:
            self._rendered_history = None
        self.revealer.set_reveal_child(engine.visible)

    def _symbol(self, text):
        if not self.config.get("mac_symbols", False):
            return text
        return mac_symbol(text)

    def _alignment(self):
        anchor = str(self.config.get("anchor", "bottom-center"))
        if anchor.endswith("left"):
            return Gtk.Align.START
        if anchor.endswith("right"):
            return Gtk.Align.END
        return Gtk.Align.CENTER

    def _render_history(self):
        history = self.service.engine.history
        if (
            self._rendered_history is not None
            and len(history) == len(self._rendered_history)
            and all(
                item is previous
                for item, previous in zip(history, self._rendered_history)
            )
        ):
            return
        newest = history[-1] if history else None
        previous_newest = self._rendered_history[-1] if self._rendered_history else None
        rows = [self._history_row(item) for item in history]
        if (
            newest is not None
            and newest is not previous_newest
            and (newest["is_combo"] or newest["mouse"])
        ):
            rows[-1].add_style_class("screenkey-event-new")
        self.history_box.children = tuple(rows)
        self.history_box.set_halign(self._alignment())
        self._rendered_history = tuple(history)

    def _render_modifiers(self):
        engine = self.service.engine
        active = engine.active_modifiers()
        shown = bool(active) and bool(self.config.get("show_modifier_status"))
        pills = [self._modifier_pill(label) for label in active] if shown else []
        self.modifier_box.children = tuple(pills)
        self.modifier_box.set_visible(shown)
        self.modifier_box.set_halign(self._alignment())
        self.divider.set_visible(shown and bool(engine.history))

    def _history_row(self, item):
        if item["mouse"]:
            button = {"LMB Click": 272, "RMB Click": 273, "MMB Click": 274}.get(
                item["text"], 272
            )
            letter = {"LMB Click": "L", "RMB Click": "R", "MMB Click": "M"}.get(
                item["text"], "L"
            )
            row = Box(
                name="screenkey-row",
                orientation="h",
                spacing=6,
                children=(
                    MouseIndicator(button),
                    Label(
                        name="screenkey-mouse-label",
                        style_classes="screenkey-keycap-label",
                        label=letter,
                    ),
                ),
            )
        elif item["is_combo"]:
            children = []
            keys = item["keys"] or item["text"].split(" + ")
            for index, key in enumerate(keys):
                children.append(self._keycap(self._symbol(key)))
                if index < len(keys) - 1:
                    children.append(
                        Label(
                            name="screenkey-separator",
                            label=str(self.config.get("custom_separator", "+")),
                        )
                    )
            row = Box(
                name="screenkey-row",
                orientation="h",
                spacing=4,
                children=tuple(children),
            )
        else:
            row = Box(
                name="screenkey-row",
                orientation="h",
                children=(
                    Label(
                        name="screenkey-text",
                        style_classes="screenkey-text",
                        label=self._symbol(item["text"]),
                    ),
                ),
            )
        row.set_halign(self._alignment())
        return row

    def _keycap(self, text):
        return Box(
            name="screenkey-keycap",
            style_classes="screenkey-keycap",
            h_align="center",
            v_align="center",
            children=(
                Label(
                    name="screenkey-keycap-label",
                    style_classes="screenkey-keycap-label",
                    label=text,
                ),
            ),
        )

    def _modifier_pill(self, label):
        return Box(
            name="screenkey-modifier-pill",
            style_classes="screenkey-modifier-pill",
            h_align="center",
            v_align="center",
            children=(
                Label(
                    name="screenkey-modifier-label",
                    style_classes="screenkey-modifier-label",
                    label=self._symbol(label),
                ),
            ),
        )

    # ── lifecycle ─────────────────────────────────────────────

    def toggle(self, *_):
        """IPC entry point: show/hide the visualizer."""
        self.service.toggle()
