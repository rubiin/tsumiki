"""The secure Wi-Fi row must open the custom password dialog and pass its result on."""

import unittest
from types import SimpleNamespace
from unittest import mock

from widgets.quick_settings.submenu.wifi import WifiSubMenu


class WifiPasswordPromptTest(unittest.TestCase):
    """Guard the custom Wi-Fi password prompt wiring."""

    def test_prompt_uses_custom_dialog_and_keeps_it_alive(self):
        submenu = SimpleNamespace(_password_dialog=None)
        submitted = []
        with mock.patch(
            "widgets.quick_settings.submenu.wifi.WifiPasswordDialog"
        ) as dialog_cls:
            dialog = dialog_cls.return_value
            WifiSubMenu._prompt_for_password(submenu, "Home", submitted.append)

        dialog_cls.assert_called_once()
        self.assertEqual(dialog_cls.call_args.args[0], "Home")
        dialog_cls.call_args.args[1]("secret")
        self.assertEqual(submitted, ["secret"])
        dialog.present.assert_called_once_with()
        dialog.connect.assert_called_once()
        self.assertIs(submenu._password_dialog, dialog)


if __name__ == "__main__":
    unittest.main()
