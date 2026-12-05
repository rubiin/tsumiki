import unittest
from types import SimpleNamespace
from unittest.mock import patch

from widgets.quick_settings.submenu.wifi import WifiToggle


class WifiStatusLabelTest(unittest.TestCase):
    """The toggle status line reports the radio and connection state."""

    def _label(self, enabled, internet, ssid="Home"):
        wifi = SimpleNamespace(enabled=enabled, internet=internet, ssid=ssid)
        # Keep the test independent of the loaded language file.
        with patch(
            "widgets.quick_settings.submenu.wifi._",
            side_effect=lambda key, **_: key,
        ):
            return WifiToggle._status_label(wifi)

    def test_reports_disabled_when_the_radio_is_off(self):
        self.assertEqual(self._label(False, "disconnected"), "common.disabled")

    def test_shows_the_network_name_when_connected(self):
        self.assertEqual(self._label(True, "activated", ssid="Home"), "Home")

    def test_truncates_long_network_names(self):
        ssid = "A" * 30
        self.assertEqual(self._label(True, "activated", ssid=ssid), "A" * 20 + "…")

    def test_reports_disconnected_when_the_radio_is_on_without_a_connection(self):
        self.assertEqual(
            self._label(True, "disconnected"),
            "widget.quick_settings.wifi.disconnected",
        )


if __name__ == "__main__":
    unittest.main()
