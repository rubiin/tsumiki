import unittest
from unittest.mock import Mock

from shared.popover import Popover


class PopoverFocusTest(unittest.TestCase):
    """Test popover focus-out stays inside the shell."""

    def test_internal_focus_does_not_schedule_close(self):
        popover = Popover.__new__(Popover)
        popover._suppress_focus_out = False
        popover._shell = Mock()
        popover._content = Mock()
        popover._content_window = Mock()
        popover._content_window.get_focus.return_value = Mock()
        popover._close_delay = 120
        popover._schedule_timeout = Mock()
        popover._cancel_timeout = Mock()

        popover._shell.is_ancestor = Mock(return_value=True)

        handled = popover.on_popover_focus_out(Mock(), Mock())

        self.assertFalse(handled)
        popover._schedule_timeout.assert_not_called()

    def test_external_focus_rechecks_before_hide(self):
        popover = Popover.__new__(Popover)
        popover._suppress_focus_out = False
        popover._shell = Mock()
        popover._shell.is_ancestor = Mock(return_value=False)
        popover._content_window = Mock()
        popover._content_window.get_focus.return_value = Mock()
        popover._cancel_timeout = Mock()
        popover._close_delay = 120
        popover._schedule_timeout = Mock()

        popover.on_popover_focus_out(Mock(), Mock())

        popover.on_popover_focus_out(Mock(), Mock())
        popover._schedule_timeout.assert_called_with(
            "popover-focus-out",
            120,
            popover._hide_after_focus_out,
            replace=True,
        )


if __name__ == "__main__":
    unittest.main()
