"""Floating keystroke visualizer, ported from the DMS screenkey plugin.

A full-screen, click-through layer-shell surface holds one card at the chosen
screen corner. The card renders shortcuts as keycaps, typed text, mouse clicks
and held modifiers; ``services.screenkey`` owns the input process and state.
"""

from fabric.utils import Gtk
from fabric.widgets.box import Box
from fabric.widgets.label import Label

from services.screenkey import mac_symbol, screenkey_service
from shared.widget_container import BaseWindow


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
        self.config = (config.get("modules") or {}).get("screenkey", {})
        self.styling = ((config.get("styling") or {}).get("modules") or {}).get(
            "screenkey", {}
        )
        self.service = screenkey_service
        self.service.configure(self.config, self.styling)
        self.settings = self.service.settings

        super().__init__(
            name="screenkey",
            title="tsumiki",
            layer="overlay",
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
        self.card = Box(
            name="screenkey-card",
            orientation="v",
            spacing=8,
            h_align="center",
            v_align="end",
            children=(self.history_box, self.divider, self.modifier_box),
        )
        self.card.set_visible(False)

        self.layer_box = Box(
            name="screenkey-layer",
            orientation="v",
            h_expand=True,
            v_expand=True,
            children=(self.card,),
        )
        self.add(self.layer_box)
        self.show_all()
        self.card.set_visible(False)

        self._apply_position()
        self.service.connect("updated", self._on_updated)
        self._on_updated()

    # ── appearance ────────────────────────────────────────────

    def _apply_position(self):
        position = str(self.settings.get("position", "bottom_center"))
        vertical = Gtk.Align.START if position.startswith("top") else Gtk.Align.END
        if position.endswith("left"):
            horizontal = Gtk.Align.START
        elif position.endswith("right"):
            horizontal = Gtk.Align.END
        else:
            horizontal = Gtk.Align.CENTER
        self.card.set_halign(horizontal)
        self.card.set_valign(vertical)

    # ── rendering ─────────────────────────────────────────────

    def _on_updated(self, *_):
        self._render_history()
        self._render_modifiers()
        self.card.set_visible(self.service.engine.visible)

    def _symbol(self, text):
        if not self.settings.get("mac_symbols", False):
            return text
        return mac_symbol(text)

    def _alignment(self):
        position = str(self.settings.get("position", "bottom_center"))
        if position.endswith("left"):
            return Gtk.Align.START
        if position.endswith("right"):
            return Gtk.Align.END
        return Gtk.Align.CENTER

    def _render_history(self):
        rows = [self._history_row(item) for item in self.service.engine.history]
        self.history_box.children = tuple(rows)
        self.history_box.set_halign(self._alignment())

    def _render_modifiers(self):
        engine = self.service.engine
        active = engine.active_modifiers()
        shown = bool(active) and bool(self.settings.get("show_modifier_status"))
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
                            label=str(self.settings.get("custom_separator", "+")),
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
