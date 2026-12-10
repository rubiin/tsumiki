
import contextlib

from fabric.utils import Gdk, GLib, Gtk, bulk_connect
from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.eventbox import EventBox
from fabric.widgets.label import Label
from fabric.widgets.scrolledwindow import ScrolledWindow

from services import todoist_service
from services.todoist import COUNT_MODES
from shared.mixins import PopoverMixin
from shared.widget_container import ButtonWidget, TeardownMixin
from utils.functions import get_defaults
from utils.i18n import _
from utils.icons import get_text_icon
from utils.widget_utils import create_surface_from_widget, nerd_font_icon

_TODOIST_DEFAULTS = get_defaults("widgets.todoist", {})
_ICON_CHECKLIST = get_text_icon("ui.checklist")

_FILTERS = (
    ("active", "Active"),
    ("all", "All"),
    ("done", "Done"),
)


def _toggle_class(widget, class_name: str, enabled: bool) -> None:
    if enabled:
        widget.add_style_class(class_name)
    else:
        widget.remove_style_class(class_name)


class TodoistRow(EventBox, TeardownMixin):
    """One todo card with controls and drag-and-drop targets."""

    def __init__(self, menu: "TodoistMenu", item: dict, depth: int):
        super().__init__(
            name="todoist-row",
            events=["enter-notify", "leave-notify"],
        )
        self.menu = menu
        self.item = item
        self._drop_zone: str | None = None

        self.set_size_request(-1, 36)

        self.card = Box(
            name="todoist-card",
            spacing=8,
            h_expand=True,
            margin_start=min(depth, 16) * 20,
        )

        self.handle = EventBox(name="todoist-handle")
        self.handle.set_size_request(20, 20)
        self.handle.set_valign(Gtk.Align.CENTER)
        self.handle.add(
            Label(
                name="todoist-handle-icon",
                label=get_text_icon("ui.drag"),
            )
        )

        completed = bool(item.get("completed"))
        self.toggle_btn = self._icon_button(
            "todoist-toggle",
            get_text_icon("ui.checked") if completed else get_text_icon("ui.unchecked"),
            "Toggle todo",
            lambda *_: self.menu.service.toggle(item["id"]),
        )
        _toggle_class(self.toggle_btn.get_child(), "completed", completed)

        self.text_label = Label(
            name="todoist-text",
            label=item.get("text", ""),
            h_expand=True,
            h_align="start",
            v_align="center",
        )
        self.text_label.set_line_wrap(True)
        self.text_label.set_line_wrap_mode(Gtk.WrapMode.WORD)
        if completed:
            self.text_label.add_style_class("completed")

        self.delete_btn = self._icon_button(
            "todoist-delete",
            get_text_icon("trash.full"),
            "Delete todo",
            lambda *_: self.menu.service.delete(item["id"]),
        )

        self.card.children = (
            self.handle,
            self.toggle_btn,
            self.text_label,
            self.delete_btn,
        )
        self.add(self.card)

        self.connect(
            "enter-notify-event", lambda *_: self.card.add_style_class("hovered")
        )
        self.connect(
            "leave-notify-event", lambda *_: self.card.remove_style_class("hovered")
        )
        self._setup_drag()

    @staticmethod
    def _icon_button(name: str, glyph: str, tooltip: str, callback) -> Button:
        button = Button(
            name=name,
            child=Label(label=glyph),
            v_align="center",
            on_clicked=callback,
        )
        button.set_tooltip_text(tooltip)
        return button

    # ── Drag and drop ───────────────────────────────────────────

    def _setup_drag(self):
        self.handle.drag_source_set(
            Gdk.ModifierType.BUTTON1_MASK,
            [Gtk.TargetEntry.new("UTF8_STRING", Gtk.TargetFlags.SAME_APP, 0)],
            Gdk.DragAction.MOVE,
        )
        bulk_connect(
            self.handle,
            {
                "drag-begin": self._on_drag_begin,
                "drag-data-get": self._on_drag_data_get,
                "drag-end": self._on_drag_end,
            },
        )

        self.drag_dest_set(
            Gtk.DestDefaults.ALL,
            [Gtk.TargetEntry.new("UTF8_STRING", Gtk.TargetFlags.SAME_APP, 0)],
            Gdk.DragAction.MOVE,
        )
        bulk_connect(
            self,
            {
                "drag-motion": self._on_drag_motion,
                "drag-leave": self._on_drag_leave,
                "drag-data-received": self._on_drag_data_received,
            },
        )

    def _on_drag_begin(self, _widget, drag_context):
        self.menu.drag_source_id = self.item["id"]
        self.card.add_style_class("dragging")
        with contextlib.suppress(Exception):
            surface = create_surface_from_widget(self.card)
            Gtk.drag_set_icon_surface(drag_context, surface)

    def _on_drag_data_get(self, _widget, _drag_context, data, _info, _time):
        self.menu.drag_source_id = self.item["id"]
        data.set_text(self.item["id"], -1)

    def _on_drag_end(self, *_):
        self.menu.drag_source_id = None
        self.card.remove_style_class("dragging")
        self.menu.clear_drop_zones()

    def accepts_drop(self, source_id: str | None) -> bool:
        if not source_id:
            return False
        # Block dropping onto itself or one of its own descendants.
        return not self.menu.service.is_descendant(self.item["id"], source_id)

    def set_drop_zone(self, zone: str | None):
        if zone == self._drop_zone:
            return
        self._drop_zone = zone
        for name in ("drop-before", "drop-after", "drop-child"):
            self.card.remove_style_class(name)
        if zone:
            self.card.add_style_class(f"drop-{zone}")

    def _on_drag_motion(self, _widget, drag_context, _x, y, time):
        source_id = self.menu.drag_source_id
        if not self.accepts_drop(source_id):
            self.set_drop_zone(None)
            Gdk.drag_status(drag_context, Gdk.DragAction(0), time)
            return True

        height = max(1, self.get_allocated_height())
        if y < height * 0.25:
            zone = "before"
        elif y > height * 0.75:
            zone = "after"
        else:
            zone = "child"
        self.set_drop_zone(zone)
        Gdk.drag_status(drag_context, Gdk.DragAction.MOVE, time)
        return True

    def _on_drag_leave(self, _widget, _drag_context, _time):
        self.set_drop_zone(None)

    def _on_drag_data_received(self, _widget, drag_context, _x, _y, data, _info, time):
        source_id = data.get_text() or self.menu.drag_source_id
        zone = self._drop_zone
        self.set_drop_zone(None)
        dropped = bool(source_id and zone and self.accepts_drop(source_id))
        if dropped:
            self.menu.service.move(source_id, self.item["id"], zone)
        Gtk.drag_finish(drag_context, dropped, False, time)


class TodoistMenu(Box, TeardownMixin):
    """Popover content for the Todoist widget."""

    def __init__(self, parent=None, service=None, **kwargs):
        super().__init__(
            name="todoist-menu",
            orientation="v",
            spacing=12,
            **kwargs,
        )
        self._parent = parent
        self.service = service or todoist_service
        self.filter = "active"
        self.drag_source_id: str | None = None
        self._rows: list[TodoistRow] = []
        self._refresh_pending = False
        self._destroyed = False

        self.set_size_request(380, -1)

        self._build_ui()
        self._register_handlers(self.service, {"changed": self._schedule_refresh})
        self.connect("destroy", self._on_destroy)
        self._refresh()

    # ── UI construction ─────────────────────────────────────────

    def _build_ui(self):
        self.title_label = Label(name="todoist-title", label="Todos", h_align="start")
        self.details_label = Label(
            name="todoist-details",
            label="Nothing here yet",
            h_align="start",
        )
        header = Box(
            name="todoist-header",
            orientation="v",
            spacing=2,
            children=[self.title_label, self.details_label],
        )

        self.chip_labels: dict[str, Label] = {}
        self.chip_buttons: dict[str, Button] = {}
        chip_children = []
        for key, label in _FILTERS:
            chip_text = Label(name="todoist-chip-label", label=f"{label} (0)")
            button = Button(
                name="todoist-chip",
                child=chip_text,
                h_expand=True,
                on_clicked=lambda _b, k=key: self._set_filter(k),
            )
            self.chip_labels[key] = chip_text
            self.chip_buttons[key] = button
            chip_children.append(button)
        chip_row = Box(
            name="todoist-filters",
            homogeneous=True,
            spacing=4,
            children=chip_children,
        )

        self.empty_label = Label(
            name="todoist-empty",
            label="No active todos",
            h_align="center",
            v_align="center",
        )
        self.rows_box = Box(
            name="todoist-rows",
            orientation="v",
            spacing=4,
            children=[self.empty_label],
        )
        self.scroll = ScrolledWindow(
            name="todoist-scroll",
            child=self.rows_box,
            min_content_size=(380, 48),
            max_content_size=(380, 320),
            h_scrollbar_policy="never",
            v_scrollbar_policy="automatic",
        )

        self.clear_btn = Button(
            name="todoist-clear",
            label="Clear completed",
            h_align="end",
            on_clicked=lambda *_: self.service.clear_completed(),
        )
        self.clear_row = Box(
            name="todoist-clear-row",
            h_align="end",
            visible=False,
            children=[self.clear_btn],
        )

        self.children = [header, chip_row, self.scroll, self.clear_row]

    # ── List state ──────────────────────────────────────────────

    def _set_filter(self, filter_key: str):
        self.filter = filter_key
        self._refresh()

    def _filter_empty_text(self) -> str:
        if self.filter == "active":
            return "No active todos"
        if self.filter == "done":
            return "No completed todos"
        return "No todos yet"

    def _schedule_refresh(self, *_):
        if self._destroyed or self._refresh_pending:
            return
        self._refresh_pending = True
        GLib.idle_add(self._refresh_idle)

    def _refresh_idle(self) -> bool:
        self._refresh_pending = False
        if not self._destroyed:
            self._refresh()
        return False

    def clear_drop_zones(self):
        for row in self._rows:
            row.set_drop_zone(None)

    def _refresh(self):
        active = self.service.active_count
        visible = self.service.visible_count
        done = self.service.done_count
        details = (
            "Nothing here yet"
            if visible == 0
            else f"{active} active \u2022 {done} done"
        )
        self.details_label.set_label(details)

        counts = {"active": active, "all": visible, "done": done}
        for key, label in _FILTERS:
            self.chip_labels[key].set_label(f"{label} ({counts[key]})")
            _toggle_class(self.chip_buttons[key], "active", key == self.filter)

        self.clear_row.set_visible(done > 0)

        for row in self._rows:
            row.destroy()
        self._rows = []
        for child in self.rows_box.get_children():
            self.rows_box.remove(child)

        items = self.service.filtered(self.filter)
        if not items:
            self.empty_label.set_label(self._filter_empty_text())
            self.rows_box.add(self.empty_label)
            self.empty_label.show_all()
            return

        for item in items:
            row = TodoistRow(self, item, self.service.depth_of(item["id"]))
            self._rows.append(row)
            self.rows_box.add(row)
        self.rows_box.show_all()

    # ── Lifecycle ───────────────────────────────────────────────

    def _on_destroy(self, *_):
        self._destroyed = True

    def close(self, *_):
        if self._parent is not None:
            self._parent.hide_popover()


class TodoistWidget(ButtonWidget, PopoverMixin):
    """Panel widget that opens the Todoist list."""

    def __init__(self, **kwargs):
        super().__init__(name="todoist", **kwargs)

        self.service = todoist_service
        self.label_format = self.config.get(
            "label_format", _TODOIST_DEFAULTS.get("label_format", _ICON_CHECKLIST)
        )
        self.count_mode = self.config.get(
            "count_mode", _TODOIST_DEFAULTS.get("count_mode", "active")
        )
        if self.count_mode not in COUNT_MODES:
            self.count_mode = "active"

        self.icon = nerd_font_icon(
            icon=self.label_format,
            props={"style_classes": ["panel-font-icon"]},
        )
        self.count_label = Label(style_classes="panel-text")
        self.container_box.children = (self.icon, self.count_label)

        self.set_tooltip_if_enabled(_("widget.todoist.tooltip"), default=True)
        self._register_handlers(self.service, {"changed": self._refresh_pill})
        self._refresh_pill()

        self.setup_popover(lambda: TodoistMenu(parent=self, service=self.service))

    def _refresh_pill(self, *_):
        active = self.service.active_count
        self.icon.set_label(
            _ICON_CHECKLIST if active > 0 else get_text_icon("ui.check_circle")
        )
        _toggle_class(self.icon, "active", active > 0)

        text = self.service.store.count_label(self.count_mode)
        self.count_label.set_label(text)
        self.count_label.set_visible(bool(text))

    def show_popover(self, *_):
        self.service.reload()
        super().show_popover()
