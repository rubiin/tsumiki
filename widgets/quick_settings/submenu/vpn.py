from collections.abc import Callable

from fabric.utils import Gtk
from fabric.widgets.centerbox import CenterBox
from fabric.widgets.label import Label

from services.network import NetworkService, Vpn
from shared.buttons import QSChevronButton
from shared.list import ListBox, SubmenuRowMixin, add_list_row
from shared.submenu import QuickSubMenu, scrolled_list_content
from utils.i18n import _
from utils.icons import get_text_icon
from widgets.quick_settings.components import QuickSettingsIconLabelRow


class VpnConnectionRow(Gtk.ListBoxRow, SubmenuRowMixin):
    """A single VPN profile row in the submenu."""

    def __init__(self, entry: dict):
        self.entry = entry
        active = entry["state"] in ("activated", "activating")

        content = CenterBox(orientation="h", spacing=10, h_expand=True)
        content.start_children = (
            QuickSettingsIconLabelRow(
                icon=get_text_icon("vpn"),
                label=entry["name"],
                icon_size=18,
                row_classes=["vpn-connection-main"],
            ),
        )
        if active:
            content.end_children = Label(
                markup=f"<b>{get_text_icon('ui.tick')}</b>",
                style_classes="vpn-status-label",
                v_align="center",
            )

        super().__init__(visible=True)
        self.setup_submenu_row(content)
        self.set_row_active(active)


class VpnSubMenu(QuickSubMenu):
    """A submenu listing NetworkManager VPN and WireGuard profiles."""

    def __init__(self, **kwargs):
        self.client = NetworkService()
        self._vpn: Vpn | None = None

        self.connections_listbox = ListBox(
            name="vpn-connections-listbox",
            visible=True,
            selection_mode="none",
        )
        self.connections_listbox.connect("row-activated", self._on_row_activated)

        super().__init__(
            title=_("widget.quick_settings.vpn.title"),
            title_icon=get_text_icon("vpn"),
            scan_button=None,
            child=scrolled_list_content(
                self.connections_listbox, min_height=120, max_height=260
            ),
            **kwargs,
        )

        self._register_handler(
            self.client, self.client.connect("device-ready", self._on_device_ready)
        )
        self._on_device_ready(self.client)

    def _on_device_ready(self, client: NetworkService):
        if client.vpn is None or client.vpn is self._vpn:
            return
        self._vpn = client.vpn
        self._register_handlers(self._vpn, {"changed": self._refresh})
        self._refresh()

    def prepare_content(self):
        """Rebuild the rows before expanding so the reveal fits the content."""
        self._refresh()

    def _refresh(self, *_):
        self.connections_listbox.remove_all()
        if self._vpn is None:
            return

        entries = self._vpn.connections
        if not entries:
            empty = Gtk.ListBoxRow(visible=True)
            empty.add(
                Label(
                    label=_("widget.quick_settings.vpn.empty"),
                    style_classes="submenu-item-label",
                )
            )
            self.connections_listbox.add(empty)
            return

        for entry in entries:
            add_list_row(self.connections_listbox, VpnConnectionRow(entry))

    def _on_row_activated(self, _listbox: ListBox, row: Gtk.ListBoxRow):
        if self._vpn is None or not isinstance(row, VpnConnectionRow):
            return

        entry = row.entry
        if entry["state"] in ("activated", "activating"):
            self._vpn.deactivate(entry["uuid"])
        else:
            self._vpn.activate(entry["uuid"])


class VpnToggle(QSChevronButton):
    """A quick settings tile that toggles the active VPN connection."""

    def __init__(
        self,
        submenu_factory: Callable[[], QuickSubMenu] | None = None,
        **kwargs,
    ):
        super().__init__(
            action_icon=get_text_icon("vpn"),
            action_title=_("widget.quick_settings.vpn.title"),
            action_label=_("common.off"),
            submenu_factory=submenu_factory,
            **kwargs,
        )
        self.client = NetworkService()
        self._vpn: Vpn | None = None

        self.connect("action-clicked", self._on_action)
        self._register_handler(
            self.client, self.client.connect("device-ready", self._on_device_ready)
        )
        self._on_device_ready(self.client)

    def _on_device_ready(self, client: NetworkService):
        if client.vpn is None or client.vpn is self._vpn:
            return
        self._vpn = client.vpn
        self._register_handlers(self._vpn, {"changed": self._update_status})
        self._update_status()

    def _on_action(self, *_):
        if self._vpn is not None:
            self._vpn.toggle()

    def _update_status(self, *_):
        if self._vpn is None:
            self.action_button.set_sensitive(False)
            self.set_action_label(_("common.disabled"))
            return

        active = self._vpn.active
        self.set_active_style(active)
        self.set_action_label(
            self._vpn.active_name or (_("common.on") if active else _("common.off"))
        )
