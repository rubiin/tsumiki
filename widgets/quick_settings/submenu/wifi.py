import contextlib
from collections.abc import Callable

import gi
from fabric.utils import Gdk, GLib, GObject, Gtk, bulk_connect, logger
from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.centerbox import CenterBox
from fabric.widgets.checkbutton import CheckButton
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
from shared.popup import make_layout
from shared.submenu import QuickSubMenu, scrolled_list_content
from shared.widget_container import BaseWindow
from utils.config import tsumiki_config
from utils.exceptions import NetworkManagerNotFoundError
from utils.i18n import _
from utils.icons import get_text_icon, network_icon_to_text_icons
from widgets.quick_settings.components import QuickSettingsIconLabelRow

gi.require_version("Pango", "1.0")
from gi.repository import Pango  # noqa: E402

try:
    gi.require_version("NM", "1.0")
    from gi.repository import NM
except ValueError as err:
    raise NetworkManagerNotFoundError() from err

# Fixed viewport: the popover sizes itself when it opens and does not relayout
# for content that grows later (scan results), which used to crop its top.
_LIST_VIEWPORT_HEIGHT = 200


class WifiPasswordDialog(BaseWindow):
    """GNOME-style Wi-Fi password modal."""

    def __init__(self, ssid: str, on_submit: Callable[[str], None], **kwargs):
        self._on_submit = on_submit
        self._closed = False
        self._build(ssid)

        super().__init__(
            name="wifi-pw-window",
            title="tsumiki-wifi-password",
            layer="overlay",
            anchor="top bottom left right",
            keyboard_mode="exclusive",
            exclusivity="normal",
            visible=False,
            child=self.scrim,
            on_key_press_event=self._on_key_press,
            **kwargs,
        )

    def _build(self, ssid: str) -> None:
        icon = Gtk.DrawingArea(name="wifi-pw-icon")
        icon.set_size_request(46, 46)
        icon.connect("draw", self._draw_icon)

        title = Label(
            name="wifi-pw-title",
            label="Authentication required by Wi-Fi network",
            h_align="start",
        )
        body = Label(
            name="wifi-pw-body",
            label=(
                "Passwords or encryption keys are required to access the Wi-Fi\n"
                f"network “{ssid}”."
            ),
            h_align="start",
        )
        attrs = Pango.AttrList()
        attrs.insert(Pango.attr_line_height_new_absolute(21 * Pango.SCALE))
        body.set_attributes(attrs)

        header = Box(
            name="wifi-pw-header",
            orientation="h",
            spacing=34,
            h_align="start",
            children=(
                icon,
                Box(
                    name="wifi-pw-text",
                    orientation="v",
                    spacing=6,
                    h_align="start",
                    children=(title, body),
                ),
            ),
        )

        password_label = Label(
            name="wifi-pw-label",
            label="Password",
            h_align="start",
            v_align="center",
        )
        self.password_entry = Entry(
            name="wifi-pw-entry",
            password=True,
            h_expand=True,
            v_align="center",
            on_activate=lambda *_: self._submit(),
        )
        self.password_entry.connect("changed", self._on_password_changed)
        self.password_entry.set_icon_from_icon_name(
            Gtk.EntryIconPosition.SECONDARY, "system-users-symbolic"
        )
        password_row = Box(
            name="wifi-pw-row",
            orientation="h",
            spacing=8,
            h_align="fill",
            v_align="center",
            children=(password_label, self.password_entry),
        )

        self.show_check = CheckButton(
            name="wifi-pw-show",
            label="Show password",
            h_align="start",
        )
        self.show_check.connect("toggled", self._on_show_toggled)

        self.cancel_button = Button(
            name="wifi-pw-cancel",
            label="Cancel",
            on_clicked=lambda *_: self._cancel(),
        )
        self.connect_button = Button(
            name="wifi-pw-connect",
            label="Connect",
            on_clicked=lambda *_: self._submit(),
        )
        self.connect_button.set_sensitive(False)
        buttons = Box(
            name="wifi-pw-buttons",
            orientation="h",
            spacing=7,
            h_align="end",
            children=(self.cancel_button, self.connect_button),
        )

        self.card = Box(
            name="wifi-pw-card",
            orientation="v",
            spacing=0,
            h_align="center",
            v_align="center",
            children=(header, password_row, self.show_check, buttons),
        )
        self.scrim = make_layout(
            anchor="center",
            name="wifi-pw-window",
            popup=self.card,
            on_button_press_event=lambda *_: True,
        )
        self.scrim.set_name("wifi-pw-scrim")

    @staticmethod
    def _draw_icon(widget: Gtk.Widget, cr) -> bool:
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()
        cx, cy = width / 2, height / 2

        cr.set_source_rgb(0.431, 0.612, 0.439)
        cr.arc(cx, cy, 21, 0, 2 * 3.14159)
        cr.fill()
        cr.set_source_rgb(0.525, 0.718, 0.537)
        cr.arc(cx, cy, 17, 0, 2 * 3.14159)
        cr.fill()

        cr.set_source_rgb(0.945, 0.925, 0.945)
        cr.arc(cx, cy - 4.5, 4.4, 0, 2 * 3.14159)
        cr.fill()
        cr.move_to(cx - 2, cy - 2)
        cr.line_to(cx + 2, cy - 2)
        cr.line_to(cx + 3.2, cy + 8.5)
        cr.line_to(cx - 3.2, cy + 8.5)
        cr.close_path()
        cr.fill()
        return False

    def _on_password_changed(self, entry: Gtk.Entry) -> None:
        self.connect_button.set_sensitive(bool(entry.get_text().strip()))

    def _on_show_toggled(self, checkbox: Gtk.CheckButton) -> None:
        self.password_entry.set_visibility(checkbox.get_active())

    def _submit(self) -> None:
        if self._closed:
            return
        password = self.password_entry.get_text().strip()
        if not password:
            logger.warning("[WifiService] Empty password, aborting connection")
            return
        self._close()
        self._on_submit(password)

    def _cancel(self) -> None:
        self._close()

    def _close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.destroy()

    def _on_key_press(self, _widget, event: Gdk.EventKey) -> bool:
        if event.keyval == Gdk.KEY_Escape:
            self._cancel()
            return True
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._submit()
            return True
        return False

    def present(self) -> None:
        self.show_all()
        GLib.timeout_add(40, self._focus_entry)

    def _focus_entry(self) -> bool:
        self.password_entry.grab_focus()
        return False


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
        self._password_dialog = None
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
        dialog = WifiPasswordDialog(ssid, on_submit)
        self._password_dialog = dialog
        dialog.present()
        dialog.connect(
            "destroy",
            lambda *_: setattr(self, "_password_dialog", None),
        )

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
