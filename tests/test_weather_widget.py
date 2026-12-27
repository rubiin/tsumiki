"""Regression tests for the weather widget's panel label visibility."""

import unittest
from unittest import mock

from services import weather as weather_module
from shared.widget_container import ButtonWidget
from widgets.weather import WeatherMenu, WeatherWidget


def build_widget(**config) -> dict[str, mock.Mock]:
    """Build a WeatherWidget with GTK and services stubbed out."""
    with (
        mock.patch.object(ButtonWidget, "__init__", autospec=True) as base_init,
        mock.patch.object(WeatherWidget, "connect"),
        mock.patch.object(WeatherWidget, "setup_popover"),
        mock.patch.object(WeatherWidget, "_update_ui"),
        mock.patch.object(WeatherWidget, "_add_delayed_repeater"),
        mock.patch("widgets.weather.bulk_connect"),
        mock.patch("widgets.weather.nerd_font_icon") as icon,
        mock.patch("widgets.weather.Label") as label,
        mock.patch("widgets.weather.Revealer") as revealer,
    ):
        container = mock.Mock()
        base_init.side_effect = lambda self, **_kwargs: (
            setattr(
                self,
                "config",
                {"label_format": "{temperature}", **config},
            ),
            setattr(self, "container_box", container),
        )
        widget = WeatherWidget()

    return {
        "widget": widget,
        "container": container,
        "icon": icon,
        "label": label,
        "revealer": revealer,
    }


class WeatherForecastGridAlignmentTest(unittest.TestCase):
    """The hourly grid is centered within the weather menu."""

    def test_hourly_forecast_grid_is_center_aligned(self):
        with (
            mock.patch.object(WeatherMenu, "_add_delayed_repeater"),
            mock.patch("widgets.weather.weather_service"),
        ):
            menu = WeatherMenu(config={})

        self.addCleanup(menu.destroy)
        self.assertEqual("center", menu.forecast_box.get_halign().value_nick)

    def test_projected_entries_keep_weather_time_and_temperature_together(self):
        menu = WeatherMenu.__new__(WeatherMenu)
        menu.hourly_forecast = [
            {
                "time": "2024-01-01T13:00",
                "weatherCode": "113",
                "tempC": "20",
                "tempF": "68",
            },
            {
                "time": "2024-01-01T14:00",
                "weatherCode": "116",
                "tempC": "21",
                "tempF": "70",
            },
        ]
        menu.current_weather = {"time": "2024-01-01T12:45"}
        menu.config = {"temperature_unit": "celsius"}

        entries = weather_module.WeatherService.project_forecast_entries(
            menu.hourly_forecast,
            menu.current_weather["time"],
            temperature_unit="celsius",
        )

        self.assertEqual("13:00", entries[0]["time"])
        self.assertEqual("20°C", entries[0]["temperature"])


class WeatherLabelRevealTest(unittest.TestCase):
    """Without hover reveal the label is the widget's only panel child."""

    def test_label_is_added_directly_without_hover_reveal(self):
        parts = build_widget(hover_reveal=False)

        parts["revealer"].assert_not_called()
        parts["icon"].assert_not_called()
        parts["container"].add.assert_called_once_with(parts["label"].return_value)

    def test_hover_reveal_keeps_an_icon_label_outside_the_revealer(self):
        parts = build_widget(hover_reveal=True, reveal_duration=250)

        parts["icon"].assert_called_once()
        parts["revealer"].assert_called_once_with(
            child=parts["label"].return_value,
            transition_duration=250,
            transition_type="slide_right",
            child_revealed=False,
        )
        parts["container"].add.assert_any_call(parts["icon"].return_value)
        parts["container"].add.assert_any_call(parts["revealer"].return_value)

    def test_hover_label_keeps_the_text_size(self):
        parts = build_widget(hover_reveal=True)

        parts["label"].assert_called_once_with(style_classes=["panel-text"])

    def test_without_hover_the_glyph_shares_the_label(self):
        parts = build_widget(hover_reveal=False)

        parts["label"].assert_called_once_with(
            style_classes=["panel-text", "panel-format"]
        )


class WeatherIconVisibilityTest(unittest.TestCase):
    """The standalone icon stays unless the format asks for its own."""

    def _markup(self, parts: dict[str, mock.Mock], label_format: str) -> None:
        widget = parts["widget"]
        widget.config["label_format"] = label_format
        widget._label_text = "25°C"
        widget._text_icon = "☀"
        widget.update_weather_markup("#ffffff")

    def test_the_icon_stays_visible_for_a_text_format(self):
        parts = build_widget(hover_reveal=True)

        self._markup(parts, "{temperature}")

        parts["icon"].return_value.set_visible.assert_called_with(True)

    def test_the_icon_hides_when_the_format_places_it(self):
        parts = build_widget(hover_reveal=True)

        self._markup(parts, "{temperature} {icon}")

        parts["icon"].return_value.set_visible.assert_called_with(False)


if __name__ == "__main__":
    unittest.main()
