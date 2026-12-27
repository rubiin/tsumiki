import unittest
from unittest.mock import Mock, patch

from fabric.utils import Gdk

from modules.launcher import Launcher


class LauncherAccessibilityTest(unittest.TestCase):
    """Test launcher keyboard and accessible row behavior."""

    def test_ctrl_space_completes_query(self):
        launcher = Mock(spec=Launcher)
        launcher._plugin_mode = False
        launcher._autocomplete_query = Mock()
        entry = Mock()
        event = Mock(keyval=Gdk.KEY_space, state=Gdk.ModifierType.CONTROL_MASK)

        handled = Launcher.on_search_key_press(launcher, entry, event)

        self.assertTrue(handled)
        launcher._autocomplete_query.assert_called_once_with(1)

    def test_selection_updates_only_one_app_row_name(self):
        launcher = Launcher.__new__(Launcher)
        first = Mock()
        second = Mock()
        app = Mock(display_name="Firefox", generic_name="Browser")
        launcher._app_rows = [(first, app), (second, app)]
        launcher._app_selected = 0
        launcher.scrolled_window = Mock()

        with patch("modules.launcher.idle_add", return_value=None):
            launcher._move_app_selection(1)

        first.remove_style_class.assert_called_once_with("selected")
        second.add_style_class.assert_called_once_with("selected")
        first.set_name.assert_called_once_with("Firefox, Browser")
        second.set_name.assert_called_once_with("Firefox, Browser (selected)")


if __name__ == "__main__":
    unittest.main()
