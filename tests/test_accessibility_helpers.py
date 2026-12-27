import unittest
from unittest.mock import Mock

from shared.list import SubmenuRowMixin
from shared.widget_container import (
    set_widget_accessible_description,
    set_widget_accessible_name,
)


class AccessibilityHelperTest(unittest.TestCase):
    """Test shared GTK3 accessibility helpers."""

    def test_helpers_make_widgets_focusable_with_stable_names(self):
        widget = Mock()

        set_widget_accessible_name(widget, "Volume")

        widget.set_can_focus.assert_called_once_with(True)
        widget.set_name.assert_called_once_with("Volume")

    def test_description_falls_back_to_tooltip(self):
        widget = Mock()

        set_widget_accessible_description(widget, "Mute volume")

        widget.set_tooltip_text.assert_called_once_with("Mute volume")


class SubmenuRowMixinTest(unittest.TestCase):
    """Test submenu row active-state accessibility."""

    def test_active_state_updates_accessible_name_and_style(self):
        row = Mock(spec=SubmenuRowMixin)
        row.set_name = Mock()
        content = Mock()
        row._submenu_row_content = content

        SubmenuRowMixin.set_row_active(row, True, label="Wi-Fi")

        content.add_style_class.assert_called_once_with("active")
        row.set_name.assert_called_once_with("Wi-Fi (active)")


if __name__ == "__main__":
    unittest.main()
