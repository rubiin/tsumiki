from fabric.bluetooth import BluetoothClient

from shared.widget_container import ButtonWidget
from utils.functions import get_defaults
from utils.i18n import _

_BLUETOOTH_DEFAULTS = get_defaults("widgets.bluetooth", {})


class BlueToothWidget(ButtonWidget):
    """A widget to display the Bluetooth status."""

    def __init__(self, **kwargs):
        super().__init__(name="bluetooth", **kwargs)

        self._resolve_icons()

        self.label_format = self.config.get(
            "label_format", _BLUETOOTH_DEFAULTS["label_format"]
        )
        self.add_formatted_label(self.label_format, self.icons["enabled"], state="on")

        self.bluetooth_client = BluetoothClient()
        self._register_handlers(
            self.bluetooth_client,
            {"changed": self.update_bluetooth_status},
        )

        self.update_bluetooth_status()

    def _resolve_icons(self):
        """Resolve the on/off glyphs, preferring configured overrides."""
        self.icons = {
            "enabled": self.config.get(
                "enabled_icon", _BLUETOOTH_DEFAULTS["enabled_icon"]
            ),
            "disabled": self.config.get(
                "disabled_icon", _BLUETOOTH_DEFAULTS["disabled_icon"]
            ),
        }

    def update_bluetooth_status(self, *_args):
        bt_status = "on" if self.bluetooth_client.enabled else "off"

        self.refresh_formatted_label(
            self.icons["enabled"] if bt_status == "on" else self.icons["disabled"],
            state=bt_status,
        )

        self.set_tooltip_if_enabled(_("widget.bluetooth.tooltip"))
