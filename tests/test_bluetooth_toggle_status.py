import unittest
from types import SimpleNamespace
from unittest.mock import patch

from widgets.quick_settings.submenu.bluetooth import BluetoothToggle, _truncate_name


class BluetoothStatusLabelTest(unittest.TestCase):
    """The toggle status line reports the radio and connection state."""

    def _label(self, enabled, devices=()):
        client = SimpleNamespace(enabled=enabled, connected_devices=list(devices))
        # Keep the test independent of the loaded language file.
        with patch(
            "widgets.quick_settings.submenu.bluetooth._",
            side_effect=lambda key, **_: key,
        ):
            return BluetoothToggle._status_label(client)

    def test_reports_disabled_when_the_radio_is_off(self):
        self.assertEqual(self._label(False), "common.disabled")

    def test_reports_disconnected_when_the_radio_is_on_without_a_device(self):
        self.assertEqual(
            self._label(True),
            "widget.quick_settings.bluetooth.disconnected",
        )

    def test_includes_battery_percentage(self):
        device = SimpleNamespace(name="WH-1000XM4", battery_percentage=40.4)
        self.assertEqual(self._label(True, [device]), "WH-1000XM4 · 40%")

    def test_omits_unavailable_battery(self):
        device = SimpleNamespace(name="Keyboard", battery_percentage=0)
        self.assertEqual(self._label(True, [device]), "Keyboard")

    def test_truncates_long_device_names(self):
        device = SimpleNamespace(name="A" * 30, battery_percentage=None)
        self.assertEqual(self._label(True, [device]), "A" * 20 + "…")

    def test_truncates_long_names_for_submenu_rows(self):
        self.assertEqual(_truncate_name("A" * 30), "A" * 20 + "…")
        self.assertEqual(_truncate_name("Keyboard"), "Keyboard")


if __name__ == "__main__":
    unittest.main()
