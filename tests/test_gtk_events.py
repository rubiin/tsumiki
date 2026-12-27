import unittest
from unittest.mock import Mock

from fabric.utils import Gdk

from shared.gtk_events import is_escape, is_key_activate, is_primary_press


class GtkEventsTest(unittest.TestCase):
    """Test shared GTK3 event predicates."""

    def test_key_activation_matches_enter_and_space(self):
        for keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space):
            self.assertTrue(is_key_activate(Mock(keyval=keyval)))

    def test_escape_matches_escape_only(self):
        self.assertTrue(is_escape(Mock(keyval=Gdk.KEY_Escape)))
        self.assertFalse(is_escape(Mock(keyval=Gdk.KEY_Return)))

    def test_primary_press_ignores_secondary_buttons(self):
        self.assertTrue(is_primary_press(Mock(button=Gdk.BUTTON_PRIMARY)))
        self.assertFalse(is_primary_press(Mock(button=Gdk.BUTTON_SECONDARY)))


if __name__ == "__main__":
    unittest.main()
