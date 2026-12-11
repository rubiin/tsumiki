from time import monotonic

from fabric.utils import Gdk, GLib, Gtk, bulk_connect
from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.entry import Entry
from fabric.widgets.eventbox import EventBox
from fabric.widgets.grid import Grid
from fabric.widgets.label import Label
from fabric.widgets.overlay import Overlay
from fabric.widgets.revealer import Revealer
from fabric.widgets.scale import Scale
from fabric.widgets.scrolledwindow import ScrolledWindow
from fabric.widgets.stack import Stack

from services import ambient_sounds_service
from services.ambient_sounds import sound_label
from shared.mixins import PopoverMixin
from shared.widget_container import ButtonWidget, TeardownMixin
from utils.functions import get_defaults, toggle_class

_DEFAULTS = get_defaults("widgets.ambient_sounds", {})
_VOLUME_OVERLAY_MS = 1200
_TILE_WIDTH = 104
_TILE_HEIGHT = 96
_GRID_ROWS = 6


def _scroll_sign(event) -> int:
    """Wheel direction: +1 up, -1 down. Discrete wheels only set ``direction``."""
    direction = event.direction
    if direction == Gdk.ScrollDirection.UP:
        return 1
    if direction == Gdk.ScrollDirection.DOWN:
        return -1
    with_ok, delta_x, delta_y = event.get_scroll_deltas()
    if with_ok and (delta_x or delta_y):
        return -1 if delta_y > 0 else 1
    if event.delta_y:
        return -1 if event.delta_y > 0 else 1
    return 0


def _format_clock(seconds: int) -> str:
    minutes, secs = divmod(max(0, seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


class VolumeArc(Gtk.DrawingArea):
    """A 270-degree ring showing one sound's volume."""

    def __init__(self, size: int = 44):
        super().__init__(visible=True)
        self.size = size
        self.progress = 0.0
        self.active = False
        self.set_size_request(size, size)
        self.connect("draw", self._on_draw)

    def set_state(self, progress: float, active: bool) -> None:
        progress = max(0.0, min(1.0, progress))
        if progress == self.progress and active == self.active:
            return
        self.progress = progress
        self.active = active
        self.queue_draw()

    def _on_draw(self, _area, cr):
        alloc = self.get_allocation()
        cx = alloc.width / 2
        cy = alloc.height / 2
        radius = (min(alloc.width, alloc.height) - 6) / 2
        if radius <= 0:
            return
        line_width = max(2.5, self.size * 0.075)
        start = 0.75 * 3.14159265
        span = 1.5 * 3.14159265
        # Active tiles are light, so their ring has to be dark and vice versa.
        base = 0.0 if self.active else 1.0

        cr.set_line_width(line_width)
        cr.set_line_cap(1)  # cairo.LINE_CAP_ROUND
        cr.set_source_rgba(base, base, base, 0.3 if self.active else 0.22)
        cr.arc(cx, cy, radius, start, start + span)
        cr.stroke()

        if self.progress > 0:
            cr.set_source_rgba(base, base, base, 0.85 if self.active else 0.75)
            cr.arc(cx, cy, radius, start, start + span * self.progress)
            cr.stroke()


class SoundTile(EventBox):
    """One sound in the mixer grid: click toggles, scroll changes volume."""

    def __init__(self, menu, sound: str, **kwargs):
        self.menu = menu
        self.sound = sound
        self.arc = VolumeArc(44)
        self.icon = Label(
            label=self.menu.icon_for(sound),
            style_classes="ambient-tile-icon",
            h_align="center",
            v_align="center",
        )
        self.title = Label(
            label=self.menu.label_for(sound),
            style_classes="ambient-tile-title",
            h_align="center",
            max_characters=14,
        )
        content = Box(
            orientation="v",
            spacing=2,
            h_align="center",
            v_align="center",
            children=[Overlay(child=self.arc, overlays=[self.icon]), self.title],
        )
        super().__init__(
            events=[
                "button-press",
                "scroll",
                "smooth-scroll",
                "enter-notify",
                "leave-notify",
            ],
            child=content,
            style_classes="ambient-tile",
            **kwargs,
        )
        self.set_size_request(_TILE_WIDTH, _TILE_HEIGHT)
        self.connect("button-press-event", self._on_press)
        self.connect("scroll-event", self._on_scroll)
        self.connect("enter-notify-event", self._on_hover, True)
        self.connect("leave-notify-event", self._on_hover, False)
        self.update()

    def _on_hover(self, _widget, entered: bool):
        toggle_class(self, "hover", entered)

    def _on_press(self, _widget, event):
        if event.button == 1:
            self.menu.service.toggle(self.sound)
            return True
        return False

    def _on_scroll(self, _widget, event):
        sign = _scroll_sign(event)
        if not sign:
            return False
        step = self.menu.service.volume_step
        self.menu.service.adjust_sound_volume(self.sound, sign * step)
        return True

    def update(self):
        service = self.menu.service
        playing = self.sound in service.playing
        selected = self.sound in service.active_sounds
        volume = service.sound_volume(self.sound)
        self.arc.set_state(volume / 100, selected)
        toggle_class(self, "active", selected)
        state = "Playing" if playing else ("Paused" if selected else "Off")
        tip = f"{self.menu.label_for(self.sound)} - {volume}% ({state})"
        self.set_tooltip_text(tip)


class AmbientSoundsMenu(Box, TeardownMixin):
    """Popover content: presets, sound grid and playback controls."""

    def __init__(self, parent=None, **kwargs):
        super().__init__(
            name="ambient-menu",
            orientation="v",
            spacing=10,
            **kwargs,
        )
        self._parent = parent
        self.service = ambient_sounds_service
        self._syncing = False
        self._renaming = False
        self._tiles: dict[str, SoundTile] = {}
        self._build_ui()
        self._connect()
        self.sync()

    # ── construction ───────────────────────────────────────────────────
    def _build_ui(self) -> None:
        self.set_size_request(464, -1)

        self.preset_label = Label(
            label="", style_classes="ambient-preset-name", h_align="start"
        )
        self.preset_chevron = Label(
            label="\U000f0140", style_classes="ambient-icon ambient-preset-chevron"
        )
        self.preset_button = Button(
            style_classes="ambient-preset-button",
            child=Box(
                orientation="h",
                spacing=6,
                children=[self.preset_label, self.preset_chevron],
                v_align="center",
            ),
            on_clicked=self._toggle_preset_list,
        )
        self.preset_button.set_hexpand(True)

        self.preset_list = Box(
            orientation="v", spacing=2, style_classes="ambient-preset-list"
        )
        self.preset_list.set_visible(False)

        self.add_button = self._icon_button(
            "\U000f0415", self._save_preset, "ambient-round-button"
        )
        self.edit_button = self._icon_button(
            "\U000f03eb",
            self._start_rename,
            "ambient-round-button",
        )
        self.add_button.set_tooltip_text("Save current mix as a preset")
        self.edit_button.set_tooltip_text("Rename preset")

        self.rename_entry = Entry(
            name="ambient-rename-entry", placeholder="Preset name", h_expand=True
        )

        self.rename_entry.connect("activate", lambda *_: self._finish_rename())

        self.confirm_button = self._icon_button(
            "\U000f012c", self._finish_rename, "ambient-round-button"
        )
        self.delete_button = self._icon_button(
            "\U000f0a7a",
            self._delete_preset,
            "ambient-round-button ambient-danger-button",
        )
        self.cancel_button = self._icon_button(
            "\U000f0156", self._cancel_rename, "ambient-round-button"
        )
        self.rename_row = Box(
            orientation="h",
            spacing=6,
            children=[
                self.rename_entry,
                self.confirm_button,
                self.delete_button,
                self.cancel_button,
            ],
        )

        normal_row = Box(
            orientation="h",
            spacing=6,
            children=[
                self.preset_button,
                self.add_button,
                self.edit_button,
            ],
        )
        self.header_stack = Stack()
        self.header_stack.show()
        self.header_stack.add_named(normal_row, "normal")
        self.header_stack.add_named(self.rename_row, "rename")
        self.header_stack.set_visible_child_name("normal")
        self.header_stack.set_hexpand(True)
        header = Box(orientation="h", spacing=6, children=[self.header_stack])

        self.grid = Grid(
            row_spacing=8,
            column_spacing=8,
            column_homogeneous=True,
        )
        for index, sound in enumerate(self.service.sounds):
            tile = SoundTile(self, sound["name"])
            self._tiles[sound["name"]] = tile
            self.grid.attach(tile, index % 4, index // 4, 1, 1)

        content_height = _GRID_ROWS * _TILE_HEIGHT + (_GRID_ROWS - 1) * 8
        self.grid_scroll = ScrolledWindow(
            name="ambient-grid-scroll",
            min_content_size=(0, content_height),
            max_content_size=(0, content_height),
            h_scrollbar_policy="never",
            v_scrollbar_policy="automatic",
            propagate_width=True,
            propagate_height=True,
            child=self.grid,
        )

        self.mute_button = self._icon_button(
            "\U000f057e", self._toggle_mute, "ambient-round-button"
        )
        self.mute_button.set_tooltip_text("Mute")
        self.volume_scale = Scale(
            value=self.service.master_volume,
            min_value=0,
            max_value=100,
            increments=(5, 10),
            draw_value=False,
            style_classes="ambient-master",
            h_expand=True,
        )
        self.volume_scale.connect("value-changed", self._on_volume_changed)

        self.timer_button = self._icon_button(
            "\U000f051b", self._toggle_timer_panel, "ambient-round-button"
        )
        self.timer_button.set_tooltip_text("Sleep timer")
        self.timer_badge = Label(
            label="",
            style_classes="ambient-timer-badge",
            h_align="end",
            v_align="start",
            visible=False,
        )
        self.timer_badge.set_no_show_all(True)
        timer_overlay = Overlay(child=self.timer_button, overlays=[self.timer_badge])

        self.play_button = self._icon_button(
            "\U000f040a", self._toggle_play, "ambient-round-button ambient-play-button"
        )
        self.play_button.set_tooltip_text("Play")

        bottom = Box(
            orientation="h",
            spacing=8,
            v_align="center",
            children=[
                self.mute_button,
                self.volume_scale,
                timer_overlay,
                self.play_button,
            ],
        )

        self.timer_revealer = Revealer(
            reveal_child=False,
            transition_type="slide-down",
            transition_duration=150,
            child=self._build_timer_panel(),
        )

        self.children = [
            header,
            self.preset_list,
            self.grid_scroll,
            bottom,
            self.timer_revealer,
        ]

    def _build_timer_panel(self) -> Box:
        self.timer_chips = Box(
            orientation="h", spacing=6, style_classes="ambient-chips"
        )
        for minutes in (15, 30, 45, 60, 90, 120):
            label = f"{minutes // 60}h" if minutes % 60 == 0 else f"{minutes}m"
            if minutes == 90:
                label = "1.5h"
            chip = self._small_button(
                label,
                lambda _b=None, m=minutes: self.service.start_timer(m),
                style_classes="ambient-chip",
            )
            chip.timer_minutes = minutes
            self.timer_chips.add(chip)

        self.when_done_chips = Box(
            orientation="h", spacing=6, style_classes="ambient-chips"
        )
        for value, label in (
            ("stopAll", "Stop"),
            ("mute", "Mute"),
            ("lock", "Lock"),
            ("suspend", "Suspend"),
            ("powerOff", "Power"),
        ):
            chip = self._small_button(
                label,
                lambda _b=None, v=value: self.service.toggle_when_done(v),
                style_classes="ambient-chip",
            )
            chip.when_done_value = value
            self.when_done_chips.add(chip)

        cancel = self._small_button(
            "Cancel timer", self._cancel_timer, style_classes="ambient-chip"
        )

        return Box(
            orientation="v",
            spacing=6,
            style_classes="ambient-timer-panel",
            children=[
                Label(
                    label="Sleep timer",
                    style_classes="ambient-section-title",
                    h_align="start",
                ),
                self.timer_chips,
                Box(orientation="h", spacing=6, children=[cancel]),
                Label(
                    label="When timer ends",
                    style_classes="ambient-section-title",
                    h_align="start",
                ),
                self.when_done_chips,
            ],
        )

    def _icon_button(self, icon, callback, style_classes="ambient-round-button"):
        return Button(
            style_classes=style_classes,
            child=Label(
                label=icon,
                style_classes="ambient-icon",
                h_align="center",
                v_align="center",
            ),
            on_clicked=callback,
        )

    def _small_button(self, label, callback, style_classes=None):
        return Button(
            label=label,
            style_classes=style_classes or "ambient-button",
            on_clicked=callback,
        )

    def _connect(self) -> None:
        for signal, callback in (
            ("changed", self._on_service_changed),
            ("timer_changed", self._on_timer_changed),
        ):
            self._register_handler(self.service, self.service.connect(signal, callback))

    # ── helpers used by tiles ──────────────────────────────────────────
    def label_for(self, sound: str) -> str:
        return sound_label(sound)

    def icon_for(self, sound: str) -> str:
        from services.ambient_sounds import sound_icon

        return sound_icon(sound)

    # ── state sync ─────────────────────────────────────────────────────
    def sync(self) -> None:
        self._sync_presets()
        self._sync_tiles()
        self._sync_controls()
        self._on_timer_changed()

    def _sync_presets(self) -> None:
        selected = self.service.selected_preset
        self.preset_label.set_text(selected or "Select preset…")
        toggle_class(self.edit_button, "dim", not selected)

    def _sync_tiles(self) -> None:
        for tile in self._tiles.values():
            tile.update()

    def _sync_controls(self) -> None:
        service = self.service
        self._syncing = True
        self.volume_scale.value = service.master_volume
        self._syncing = False
        mute_icon = "\U000f0581" if service.muted else "\U000f057e"
        self.mute_button.get_child().set_text(mute_icon)
        toggle_class(self.mute_button, "muted", service.muted)
        playing = bool(service.playing)
        self.play_button.get_child().set_text("\U000f03e4" if playing else "\U000f040a")
        self.play_button.set_tooltip_text("Pause" if playing else "Play")
        for chip in self.when_done_chips.get_children():
            value = getattr(chip, "when_done_value", None)
            if value:
                toggle_class(chip, "active", value in service.when_done_actions)

    def _on_service_changed(self, *_):
        self._sync_presets()
        self._sync_tiles()
        self._sync_controls()
        self._on_timer_changed()

    # ── preset actions ─────────────────────────────────────────────────
    def _toggle_preset_list(self, *_):
        if self.preset_list.get_visible():
            self.preset_list.set_visible(False)
            return
        for child in list(self.preset_list.get_children()):
            child.destroy()
        names = [preset["name"] for preset in self.service.presets]
        if not names:
            self.preset_list.add(
                Label(
                    label="No presets",
                    style_classes="ambient-preset-empty",
                    h_align="start",
                )
            )
        for name in names:
            button = Button(
                style_classes="ambient-preset-item",
                child=Label(label=name, h_align="start"),
                on_clicked=lambda _b=None, n=name: self._choose_preset(n),
            )
            button.set_alignment(0.0, 0.5)
            preset = self.service.store.find_preset(name)
            sounds = preset["sounds"] if preset else []
            detail = ", ".join(sound_label(sound) for sound in sounds)
            button.set_tooltip_text(detail or "No sounds in this preset")
            if name == self.service.selected_preset:
                button.add_style_class("active")
            self.preset_list.add(button)
        self.preset_list.show_all()

    def _choose_preset(self, name: str) -> None:
        self.preset_list.set_visible(False)
        self.service.apply_preset(name)

    def _save_preset(self, *_):
        self.service.save_preset("")

    def _start_rename(self, *_):
        if not self.service.selected_preset:
            return
        self.preset_list.set_visible(False)
        self._renaming = True
        self.header_stack.set_visible_child_name("rename")
        self.rename_entry.set_text(self.service.selected_preset)
        self.rename_entry.grab_focus()

    def _finish_rename(self, *_):
        if not self._renaming:
            return
        name = self.rename_entry.get_text().strip()
        selected = self.service.selected_preset
        if name and selected:
            self.service.rename_preset(selected, name)
        self._cancel_rename()

    def _delete_preset(self, *_):
        selected = self.service.selected_preset
        if selected:
            self.service.delete_preset(selected)
        self._cancel_rename()

    def _cancel_rename(self, *_):
        self._renaming = False
        self.header_stack.set_visible_child_name("normal")

    # ── transport and volume ───────────────────────────────────────────
    def _on_volume_changed(self, scale):
        if self._syncing:
            return
        self.service.set_master_volume(round(scale.get_value()))

    def _toggle_mute(self, *_):
        self.service.toggle_mute()

    def _toggle_play(self, *_):
        self.service.toggle_play_pause()

    # ── timer ──────────────────────────────────────────────────────────
    def _toggle_timer_panel(self, *_):
        self.preset_list.set_visible(False)
        self.timer_revealer.set_reveal_child(not self.timer_revealer.get_reveal_child())

    def _cancel_timer(self, *_):
        self.service.cancel_timer()

    def _on_timer_changed(self, *_):
        service = self.service
        running = service.timer_running
        toggle_class(self.timer_button, "active", running)
        if running:
            self.timer_badge.show()
        else:
            self.timer_badge.hide()
        if running:
            minutes = max(1, round(service.timer_remaining / 60))
            self.timer_badge.set_text(f"{minutes}m")
            self.timer_button.set_tooltip_text(
                f"Sleep timer - {_format_clock(service.timer_remaining)}"
            )
        else:
            self.timer_button.set_tooltip_text("Sleep timer")
        self._toggle_timer_active_chips()

    def _toggle_timer_active_chips(self) -> None:
        service = self.service
        for chip in self.timer_chips.get_children():
            minutes = getattr(chip, "timer_minutes", 0)
            active = service.timer_running and service.timer_total == minutes * 60
            toggle_class(chip, "active", active)


class AmbientSoundsWidget(ButtonWidget, PopoverMixin):
    """Panel button: icon state, volume overlay and quick actions."""

    def __init__(self, **kwargs):
        super().__init__(name="ambient_sounds", **kwargs)

        self.label_format = self.config.get("label_format", _DEFAULTS["label_format"])
        self.service = ambient_sounds_service
        self._overlay_until = 0.0
        self._overlay_id = None

        self.add_formatted_label(self.label_format)
        self.set_tooltip_if_enabled("Ambient Sounds", default=_DEFAULTS["tooltip"])

        self.add_events(
            [
                "button-press",
                "scroll",
                "smooth-scroll",
                "enter-notify",
                "leave-notify",
                "focus-change",
            ]
        )

        bulk_connect(
            self,
            {
                "button-press-event": self._on_press,
                "scroll-event": self._on_scroll,
                "destroy": self._on_destroy,
            },
        )

        self._register_handler(
            self.service, self.service.connect("changed", self._render)
        )

        self.setup_popover(
            lambda: AmbientSoundsMenu(parent=self), connect_clicked=False
        )
        self._render()

    # ── input ──────────────────────────────────────────────────────────
    def _on_press(self, _widget, event):
        if event.button == Gdk.BUTTON_SECONDARY:
            self.service.toggle_mute()
            return True
        if event.button == Gdk.BUTTON_MIDDLE:
            self.service.toggle_middle_click_preset()
            return True
        if event.button == Gdk.BUTTON_PRIMARY:
            self.toggle_popover()
            return True
        return False

    def _on_scroll(self, _widget, event):
        sign = _scroll_sign(event)
        if not sign:
            return False
        self.service.adjust_master_volume(sign * self.service.volume_step)
        self._show_volume_overlay()
        return True

    # ── rendering ──────────────────────────────────────────────────────
    def _format_fields(self) -> dict:
        service = self.service
        playing = list(service.playing)
        labels = [sound_label(name) for name in playing]
        return {
            "state": "muted" if service.muted else ("playing" if playing else "idle"),
            "volume": str(service.master_volume),
            "count": str(len(playing)),
            "sound": labels[0] if labels else "",
            "sounds": ", ".join(labels),
        }

    def _render(self, *_):
        service = self.service
        if monotonic() < self._overlay_until:
            self.panel_label.set_text(f"{service.master_volume}%")
        else:
            self.refresh_formatted_label(**self._format_fields())
        self.set_active_style(bool(service.playing))

    def _show_volume_overlay(self) -> None:
        self._overlay_until = monotonic() + _VOLUME_OVERLAY_MS / 1000
        self._render()
        if self._overlay_id is not None:
            GLib.source_remove(self._overlay_id)
        self._overlay_id = GLib.timeout_add(_VOLUME_OVERLAY_MS, self._hide_overlay)

    def _hide_overlay(self) -> bool:
        self._overlay_id = None
        self._overlay_until = 0.0
        self._render()
        return False

    def _on_destroy(self, *_):
        if self._overlay_id is not None:
            GLib.source_remove(self._overlay_id)
            self._overlay_id = None
