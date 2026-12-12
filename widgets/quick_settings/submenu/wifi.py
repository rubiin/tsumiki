import contextlib
from collections.abc import Callable

import gi
from fabric.utils import GObject, Gtk, bulk_connect, logger
from fabric.widgets.centerbox import CenterBox
from fabric.widgets.entry import Entry
from fabric.widgets.label import Label

from services.network import NetworkService, Wifi
from shared.buttons import QSChevronButton, ScanButton
from shared.list import (
    ListBox,
    SubmenuRowMixin,
    add_list_row,
    near_list_end,
    next_batch_size,
)
from shared.listboxrow import ListBoxRow
from shared.submenu import QuickSubMenu, scrolled_list_content
from utils.config import tsumiki_config
from utils.exceptions import NetworkManagerNotFoundError
from utils.i18n import _
from utils.icons import get_text_icon, network_icon_to_text_icons
from widgets.quick_settings.components import QuickSettingsIconLabelRow

try:
    gi.require_version("NM", "1.0")
    from gi.repository import NM
except ValueError:
    raise NetworkManagerNotFoundError()

# Fixed viewport: the popover sizes itself when it opens and does not relayout
# for content that grows later (scan results), which used to crop its top.
_LIST_VIEWPORT_HEIGHT = 200


class WifiAccessPointRow(ListBoxRow, SubmenuRowMixin):
    """A network row in the wifi submenu."""

    def __init__(self, content: Gtk.Widget, ap: NM.AccessPoint, is_active: bool):
        super().__init__(visible=True)
        self._ap = ap
        self._is_active = is_active
        self.setup_submenu_row(content)


class WifiSubMenu(QuickSubMenu):
    """A submenu to display the Wifi settings."""

    def __init__(self, **kwargs):
        self.client = NetworkService()
        self.wifi_device = None
        self._wifi_connected = None
        self._access_points = []
        quick_settings_config = tsumiki_config.get("widgets", {}).get(
            "quick_settings", {}
        )
        self._list_viewport_height = min(
            1000,
            max(
                80,
                int(
                    quick_settings_config.get("wifi_list_height", _LIST_VIEWPORT_HEIGHT)
                ),
            ),
        )

        self.available_networks_listbox = ListBox(
            visible=True,
            name="available-networks-listbox",
            selection_mode="none",
        )
        self.available_networks_listbox.connect("row-activated", self._on_row_activated)
        self.client.connect("device-ready", self.on_device_ready)

        self.scan_button = ScanButton(
            on_clicked=self.start_new_scan,
            sensitive=False,
        )

        self.child = scrolled_list_content(
            self.available_networks_listbox,
            min_height=self._list_viewport_height,
            max_height=self._list_viewport_height,
            v_expand=True,
        )

        super().__init__(
            title=_("widget.quick_settings.network.title"),
            title_icon=get_text_icon("wifi.generic"),
            scan_button=self.scan_button,
            child=self.child,
            **kwargs,
        )

        self._adjustment_handler = None
        if self.child:
            adjustment = self.child.get_vadjustment()
            self._adjustment_handler = adjustment.connect(
                "value-changed", self.on_scroll
            )

        self.connect("destroy", self._on_destroy)

    def _on_destroy(self, *_):
        # Rebuilt submenus leave the adjustment dangling — disconnect to avoid a crash.
        if self.child is not None and self._adjustment_handler is not None:
            with contextlib.suppress(Exception):
                self.child.get_vadjustment().disconnect(self._adjustment_handler)
            self._adjustment_handler = None

    def prepare_content(self):
        """Show cached networks and start a scan before expanding."""
        self.refresh_wifi_list()

        self.scan_button.set_sensitive(False)
        self.start_new_scan()
        self.scan_button.set_sensitive(True)

    def _is_active_ap(self, ap: NM.AccessPoint) -> bool:
        return bool(
            self.wifi_device
            and self.wifi_device.state == "activated"
            and self.wifi_device.is_active_ap(ap)
        )

    def _ordered_access_points(self):
        if not self.wifi_device:
            return []
        aps = list(self.wifi_device.access_points)
        return sorted(aps, key=lambda ap: not self._is_active_ap(ap))

    def _load_next_batch(self, aps):
        if self.loading or self.items_loaded >= self.max_items:
            return

        self.loading = True

        items_to_add = next_batch_size(
            self.items_loaded, self.max_items, self.batch_size
        )

        for i in range(self.items_loaded, self.items_loaded + items_to_add):
            notification_item = self.make_button_from_ap(aps[i])
            add_list_row(self.available_networks_listbox, notification_item)

        self.items_loaded += items_to_add
        self.loading = False

    def on_scroll(self, adjustment: Gtk.Adjustment):
        if self.wifi_device is None:
            return

        if near_list_end(adjustment):
            self._load_next_batch(self._access_points)

    def on_scan(self, _, value, *args):
        """Called when the scan is complete."""
        if value:
            logger.debug("[WifiService]Scan complete, updating available networks...")
            self.refresh_wifi_list()
            self.scan_button.set_sensitive(True)

    def refresh_wifi_list(self):
        # Always clear and rebuild the list
        self.items_loaded = 0
        self.batch_size = 7
        self.loading = False
        self._access_points = self._ordered_access_points()
        self.max_items = len(self._access_points)
        self.available_networks_listbox.remove_all()
        if self.wifi_device:
            self._load_next_batch(self._access_points)

    def start_new_scan(self, *_):
        if self.wifi_device is None:
            return
        self.wifi_device.scan()
        self.scan_button.play_animation()

    def on_device_ready(self, client: NetworkService):
        self.wifi_device = client.wifi_device
        if not self.wifi_device or self._wifi_connected == self.wifi_device:
            return

        bulk_connect(
            self.wifi_device,
            {
                "scanning": self.on_scan,
                "changed": lambda *_: self.refresh_wifi_list(),
            },
        )
        self._wifi_connected = self.wifi_device

    def build_wifi_options(self):
        self.refresh_wifi_list()

    def _prompt_for_password(self, ssid: str, on_submit) -> None:
        """Prompt for a wifi password without blocking the GTK main loop."""
        dialog = Gtk.Dialog(
            title=f"Connect to {ssid}",
            modal=True,
        )
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Connect", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)

        content = dialog.get_content_area()
        prompt_label = Label(label=f"Enter password for {ssid}")
        password_entry = Entry()
        password_entry.set_visibility(False)
        password_entry.set_activates_default(True)

        # GTK3 uses pack_start, GTK4 uses append.
        if hasattr(content, "append"):
            content.append(prompt_label)
            content.append(password_entry)
        else:
            content.pack_start(prompt_label, False, False, 4)
            content.pack_start(password_entry, False, False, 4)

        def on_response(dialog, response):
            password = password_entry.get_text().strip()
            dialog.destroy()
            if response != Gtk.ResponseType.OK:
                return
            if not password:
                logger.warning("[WifiService] Empty password, aborting connection")
                return
            on_submit(password)

        dialog.connect("response", on_response)
        dialog.show_all()

    def make_button_from_ap(self, ap: NM.AccessPoint) -> ListBoxRow:
        ssid = ap.get("ssid")
        icon_name = ap.get("icon-name")
        is_secured = ap.get("secured")
        security_label = ""

        ap_container = CenterBox(
            orientation="h",
            spacing=10,
            h_expand=True,
        )

        ap_row = QuickSettingsIconLabelRow(
            icon=network_icon_to_text_icons.get(
                icon_name,
                get_text_icon("wifi.generic"),
            ),
            label=ssid,
            icon_size=18,
            row_classes=["wifi-ap-main"],
        )

        ap_container.start_children = (ap_row,)

        # Compare the whole entry: BSSID/path, then SSID as a fallback.
        is_active = self._is_active_ap(ap)

        if is_secured:
            security_label = get_text_icon("wifi.secured")

        if is_secured and is_active:
            security_label = get_text_icon("wifi.connected_secured")
            ap_row.add_style_class("active")

        ap_container.end_children = Label(
            markup=f"<b>{security_label}</b>",
            style_classes="wifi-ap-status-label",
            v_align="center",
        )

        return WifiAccessPointRow(ap_container, ap, is_active)

    def _on_row_activated(self, _listbox: ListBox, row: ListBoxRow):
        ap = getattr(row, "_ap", None)
        if ap is None:
            return
        if getattr(row, "_is_active", False):
            self.on_disconnect_clicked(ap)
        else:
            self.on_connect_clicked(ap)

    def on_disconnect_clicked(self, ap: NM.AccessPoint):
        ssid = ap.get("ssid")
        if self.wifi_device:
            self.wifi_device.disconnect_network(ssid)

    def on_connect_clicked(self, ap: NM.AccessPoint):
        ssid = ap.get("ssid")
        if not self.wifi_device:
            return

        if ap.get("secured"):
            self._prompt_for_password(
                ssid,
                lambda pwd: self.wifi_device.connect_network(ssid, password=pwd),
            )
            return

        # Open network, attempt direct connection.
        self.wifi_device.connect_network(ssid)


class WifiToggle(QSChevronButton):
    """A widget to display a toggle button for Wifi."""

    def __init__(
        self,
        submenu_factory: Callable[[], QuickSubMenu] | None = None,
        **kwargs,
    ):
        super().__init__(
            action_icon=get_text_icon("wifi.generic"),
            action_title=_("widget.quick_settings.wifi.title"),
            action_label=_("common.off"),
            submenu_factory=submenu_factory,
            **kwargs,
        )
        self.client = NetworkService()
        self._bound_wifi = None
        self.client.connect("device-ready", self.update_action_button)

        self.connect("action-clicked", self.on_action)

    def update_action_button(self, client: NetworkService):
        wifi = client.wifi_device

        if wifi:
            if self._bound_wifi != wifi:
                bulk_connect(
                    wifi,
                    {
                        "notify::enabled": self.update_status,
                        "changed": self.update_status,
                    },
                )
                self._bound_wifi = wifi

                wifi.bind_property(
                    "icon-name",
                    self.action_icon,
                    "label",
                    GObject.BindingFlags.DEFAULT,
                    lambda _, x: network_icon_to_text_icons.get(
                        x,
                        get_text_icon("wifi.generic"),
                    ),
                )

            self.update_status(wifi)

        else:
            self.action_button.set_sensitive(False)
            self.action_label.set_label("Wi-Fi device not available.")

    def on_action(self, _):
        wifi: Wifi | None = self.client.wifi_device
        if wifi:
            wifi.toggle_wifi()

    def update_status(self, wifi: Wifi, *_):
        self.action_icon.set_label(
            network_icon_to_text_icons.get(
                wifi.get_property("icon-name"),
                get_text_icon("wifi.generic"),
            ),
        )
        self.set_active_style(wifi.enabled)
        self.action_label.set_label(self._status_label(wifi))

    @staticmethod
    def _status_label(wifi: Wifi) -> str:
        if not wifi.enabled:
            return _("common.disabled")
        if wifi.internet == "activated":
            return wifi.ssid or ""
        return _("widget.quick_settings.wifi.disconnected")
