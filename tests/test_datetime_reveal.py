"""Tests for the date_time panel label around the notification icon."""

import unittest
from unittest import mock

from shared.widget_container import ButtonWidget
from widgets.datetime_menu import DateTimeWidget


def build_widget(**config) -> dict[str, mock.Mock]:
    """Build a DateTimeWidget with GTK and services stubbed out."""
    with (
        mock.patch.object(ButtonWidget, "__init__", autospec=True) as base_init,
        mock.patch.object(DateTimeWidget, "connect"),
        mock.patch.object(DateTimeWidget, "setup_popover"),
        mock.patch("widgets.datetime_menu.bulk_connect"),
        mock.patch("widgets.datetime_menu.nerd_font_icon") as icon,
        mock.patch("widgets.datetime_menu.Label") as label,
        mock.patch("widgets.datetime_menu.ExtendedDateTime") as date_label,
        mock.patch("widgets.datetime_menu.notification_service") as service,
        mock.patch("widgets.datetime_menu.Revealer") as revealer,
    ):
        service.count = 0
        container = mock.Mock()
        base_init.side_effect = lambda self, **_kwargs: (
            setattr(self, "config", {"label_format": "{datetime}", **config}),
            setattr(self, "container_box", container),
        )
        widget = DateTimeWidget()

    return {
        "widget": widget,
        "container": container,
        "icon": icon,
        "label": label,
        "date_label": date_label,
        "revealer": revealer,
    }


class DateTimeNotificationIconTest(unittest.TestCase):
    """The notification icon moves into the label only when asked."""

    def test_default_format_leaves_the_icon_visible(self):
        parts = build_widget()

        parts["icon"].return_value.set_visible.assert_not_called()
        parts["date_label"].return_value.do_update_label.assert_called_once_with()

    def test_icon_in_format_hides_the_standalone_icon(self):
        parts = build_widget(label_format="{icon} {datetime}")

        parts["icon"].return_value.set_visible.assert_called_with(False)

    def test_no_notification_indicator_when_disabled(self):
        parts = build_widget(
            label_format="{icon} {datetime}",
            notification={"enabled": False},
        )

        parts["icon"].assert_not_called()

    def test_hover_reveal_wraps_only_the_date_label(self):
        parts = build_widget(hover_reveal=True, reveal_duration=250)

        parts["revealer"].assert_called_once_with(
            child=parts["date_label"].return_value,
            transition_duration=250,
            transition_type="slide_right",
        )
        parts["container"].add.assert_any_call(parts["icon"].return_value)
        parts["container"].add.assert_any_call(parts["revealer"].return_value)


if __name__ == "__main__":
    unittest.main()
