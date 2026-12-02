from contextlib import suppress

from fabric.utils import Gdk, Gtk, logger
from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.eventbox import EventBox
from fabric.widgets.grid import Grid
from fabric.widgets.image import Image
from fabric.widgets.label import Label
from fabric.widgets.overlay import Overlay

from shared.popup import PopupWindow
from shared.widget_container import TeardownMixin
from utils.colors import Colors
from utils.functions import get_defaults
from utils.hyprland import HyprlandClient, hyprland_service
from utils.icon_resolver import IconResolver
from utils.widget_settings import BarConfig
from utils.widget_utils import create_surface_from_widget

SCALE = 0.14
TARGET = [Gtk.TargetEntry.new("text/plain", Gtk.TargetFlags.SAME_APP, 0)]
_OVERVIEW_DEFAULTS = get_defaults("modules.overview", {})


class HyprlandWindowButton(Button):
    """A button to show a window in the overview."""

    def __init__(
        self,
        window: Box,
        client: HyprlandClient,
        size,
        transform: int = 0,
    ):
        self.transform = transform % 4
        self.size = size if transform in [0, 2] else (size[1], size[0])
        self.client = client
        self.window: Box = window

        icon_size_main = int(min(self.size) * 0.5)

        self._icon_resolver = IconResolver()
        icon_pixbuf = self._icon_resolver.resolve_icon_pixbuf(
            client.get_app_id(), icon_size_main
        )

        super().__init__(
            name="overview-client-box",
            image=Image(pixbuf=icon_pixbuf),
            tooltip_text=client.get_title(),
            size=size,
            on_clicked=self.on_click,
            on_button_press_event=lambda _, event: (
                self.client.close() if event.button == 3 else None
            ),
            on_drag_data_get=lambda _s, _c, data, *_: data.set_text(
                client.get_address_str(), len(client.get_address_str())
            ),
            on_drag_begin=lambda _, context: Gtk.drag_set_icon_surface(
                context, create_surface_from_widget(self, (255, 255, 255, 0))
            ),
        )

        self.drag_source_set(
            start_button_mask=Gdk.ModifierType.BUTTON1_MASK,
            targets=TARGET,
            actions=Gdk.DragAction.COPY,
        )

        self.connect("key_press_event", self.on_key_press_event)

    def on_key_press_event(self, widget, event):
        if (event.get_state() & Gdk.ModifierType.SHIFT_MASK) and event.keyval in (
            Gdk.KEY_Return,
            Gdk.KEY_KP_Enter,
            Gdk.KEY_space,
        ):
            self.client.close()
            return True
        return False

    def update_image(self, image):
        # Compute overlay icon size dynamically.
        icon_size_overlay = int(min(self.size) * 0.5)
        icon_pixbuf = self._icon_resolver.resolve_icon_pixbuf(
            self.client.get_app_id(),
            icon_size_overlay,
        )

        self.set_image(
            Overlay(
                child=image,
                overlays=Image(
                    name="overview-icon",
                    pixbuf=icon_pixbuf,
                    h_align="center",
                    v_align="end",
                    tooltip_text=self.client.get_title(),
                ),
            )
        )

    def on_click(self, *_):
        self.client.activate()


class WorkspaceEventBox(EventBox):
    """A widget to show a workspace in the overview."""

    def __init__(
        self,
        workspace_id: int,
        fixed: Gtk.Fixed | None = None,
        hyprland_connection=None,
        scale: float = SCALE,
    ):
        self.fixed = fixed

        screen = Gdk.Screen.get_default()
        current_width = screen.get_width()
        current_height = screen.get_height()

        self._service = hyprland_service

        super().__init__(
            name="overview-workspace-bg",
            h_expand=True,
            v_expand=True,
            size=(int(current_width * scale), int(current_height * scale)),
            child=fixed
            if fixed
            else Label(
                name="overview-add-label",
                h_expand=True,
                v_expand=True,
                label=f"{workspace_id}",
            ),
            on_drag_data_received=lambda _w, _c, _x, _y, data, *_: (
                self._service.move_window_to_workspace(
                    data.get_data().decode(), workspace_id, silent=True
                )
            ),
        )
        self.drag_dest_set(
            Gtk.DestDefaults.ALL,
            TARGET,
            Gdk.DragAction.COPY,
        )
        if fixed:
            fixed.show_all()


class OverviewMenu(Box, TeardownMixin):
    """A widget to show the overview of all workspaces and windows."""

    _UPDATE_TIMER = "update"

    def __init__(self, scale: float = SCALE, **kwargs):
        # Initialize as a Box instead of a PopupWindow.
        super().__init__(name="overview-menu", orientation="v", spacing=8, **kwargs)
        self.scale = scale
        self.workspace_boxes: dict[int, Gtk.Fixed] = {}
        self.workspace_overlays: dict[int, WorkspaceEventBox] = {}
        self.clients: dict[str, HyprlandWindowButton] = {}
        self._client_meta: dict[str, tuple] = {}
        self._update_generation: int = 0
        self._destroyed: bool = False
        self._fetched_monitors: dict = {}

        self._service = hyprland_service

        self._register_handlers(
            self._service,
            {
                "event::openwindow": self._schedule_update,
                "event::closewindow": self._schedule_update,
                "event::movewindow": self._schedule_update,
            },
        )

        self.connect("destroy", self._on_destroy)
        self._init_grid()
        self._service.on_ready(lambda: self.update())

    def _init_grid(self):
        self.grid = Grid(
            row_spacing=7,
            column_spacing=7,
            column_homogeneous=True,
            row_homogeneous=True,
        )
        self.children = self.grid

        overlays = []
        for w_id in range(1, 11):
            fixed = Gtk.Fixed.new()
            self.workspace_boxes[w_id] = fixed

            overlay = WorkspaceEventBox(
                w_id,
                fixed,
                scale=self.scale,
            )
            self.workspace_overlays[w_id] = overlay
            overlays.append(overlay)

        self.grid.attach_flow(children=overlays, columns=5)

    def _on_destroy(self, *_):
        self._destroyed = True
        # Bumps the generation so an in-flight fetch is stale.
        self._update_generation += 1

    def _schedule_update(self, *_):
        self._schedule_timeout(self._UPDATE_TIMER, 200, self._run_scheduled_update)

    def _run_scheduled_update(self):
        self.update(signal_update=True)
        return False

    def _create_client_button(
        self, client: HyprlandClient, monitor_info: tuple
    ) -> HyprlandWindowButton:
        return HyprlandWindowButton(
            window=self,
            client=client,
            size=(
                client.raw_data["size"][0] * self.scale,
                client.raw_data["size"][1] * self.scale,
            ),
            transform=monitor_info[2],
        )

    def _build_client_target(self, client: dict, monitors: dict) -> tuple | None:
        workspace_id = client.get("workspace", {}).get("id", -1)
        if workspace_id <= 0:
            return None

        monitor_id = client.get("monitor")
        monitor_info = monitors.get(monitor_id)
        if monitor_info is None:
            return None

        address = client.get("address")
        if not address:
            return None

        x = abs(client["at"][0] - monitor_info[0]) * self.scale
        y = abs(client["at"][1] - monitor_info[1]) * self.scale

        meta = (
            workspace_id,
            x,
            y,
            client.get("title", ""),
            client.get("initialClass", ""),
            client.get("size", [0, 0])[0],
            client.get("size", [0, 0])[1],
            monitor_info[2],
        )
        return address, workspace_id, x, y, meta, monitor_info

    def _remove_client(self, address: str):
        button = self.clients.pop(address, None)
        self._client_meta.pop(address, None)
        if not button:
            return

        with suppress(Exception):
            parent = button.get_parent()
            if parent is not None:
                parent.remove(button)
        button.destroy()

    def _upsert_client(
        self,
        address: str,
        workspace_id: int,
        x: float,
        y: float,
        meta: tuple,
        client: HyprlandClient,
        monitor_info: tuple,
    ):
        existing = self.clients.get(address)
        if existing is not None and self._client_meta.get(address) == meta:
            return

        if existing is not None:
            self._remove_client(address)

        button = self._create_client_button(client, monitor_info)
        self.clients[address] = button
        self._client_meta[address] = meta
        self.workspace_boxes[workspace_id].put(button, x, y)

    def _fetch_monitors_async(self, callback):
        """Fetch monitors asynchronously and pass parsed result to callback."""
        self._service.get_monitors_async(
            lambda data: self._on_monitors_raw(data, callback),
        )

    def _on_monitors_raw(self, monitors_data, callback):
        if monitors_data is None:
            callback({})
            return
        try:
            monitors = {
                monitor["id"]: (
                    monitor["x"],
                    monitor["y"],
                    monitor["transform"],
                )
                for monitor in monitors_data
            }
            callback(monitors)
        except Exception as e:
            logger.exception(f"{Colors.ERROR}[Overview] Failed to parse monitors: {e}")
            callback({})

    def _fetch_clients_async(self, callback):
        """Fetch clients asynchronously and pass parsed result to callback."""
        self._service.get_clients_async(callback)

    def update(self, signal_update=False):
        """Update overview asynchronously — fetches monitors then chains clients."""
        if self._destroyed:
            return
        self._update_generation += 1
        gen = self._update_generation
        self._fetch_monitors_async(
            lambda monitors: self._on_monitors_fetched(monitors, gen)
        )

    def _on_monitors_fetched(self, monitors, gen):
        if gen != self._update_generation:
            return  # Stale update superseded by a newer one
        self._fetched_monitors = monitors
        self._fetch_clients_async(
            lambda clients: self._on_clients_fetched(clients, gen)
        )

    def _on_clients_fetched(self, raw_clients, gen):
        if gen != self._update_generation:
            return  # Stale update superseded by a newer one
        if not raw_clients:
            # A failed fetch delivers None; keep the buttons already on screen.
            logger.error(
                f"{Colors.ERROR}[Overview] Client fetch failed, keeping current state"
            )
            return
        monitors = self._fetched_monitors
        target_addresses = set()
        for raw_client in raw_clients:
            target = self._build_client_target(raw_client, monitors)
            if target is None:
                continue

            address, workspace_id, x, y, meta, monitor_info = target
            target_addresses.add(address)
            hyprland_client = HyprlandClient(raw_client)
            self._upsert_client(
                address, workspace_id, x, y, meta, hyprland_client, monitor_info
            )

        stale_addresses = [
            address for address in self.clients if address not in target_addresses
        ]
        for address in stale_addresses:
            self._remove_client(address)


class OverViewOverlay(PopupWindow):
    """A popup window for selecting wallpapers."""

    def __init__(self, config: BarConfig):
        self.config = config.get("modules", {}).get("overview", {})
        self.scale = min(
            1.0,
            max(
                0.02,
                float(self.config.get("scale", _OVERVIEW_DEFAULTS["scale"])),
            ),
        )
        super().__init__(
            name="overview",
            layer=self.config.get("layer", _OVERVIEW_DEFAULTS["layer"]),
            child=Box(
                orientation="v",
                children=[OverviewMenu(scale=self.scale)],
            ),
            transition_duration=self.config.get(
                "transition_duration", _OVERVIEW_DEFAULTS["transition_duration"]
            ),
            transition_type=self.config.get(
                "transition_type", _OVERVIEW_DEFAULTS["transition_type"]
            ),
            anchor=self.config.get("anchor", _OVERVIEW_DEFAULTS["anchor"]),
            enable_inhibitor=True,
            keyboard_mode="exclusive",
        )

    def toggle_popup(self, monitor: bool = False):
        super().toggle_popup(monitor)
