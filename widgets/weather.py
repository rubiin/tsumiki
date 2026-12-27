from datetime import datetime
from time import monotonic

from fabric.utils import (
    GLib,
    Gtk,
    bulk_connect,
    cooldown,
    logger,
    time,
)
from fabric.widgets.box import Box
from fabric.widgets.grid import Grid
from fabric.widgets.label import Label
from fabric.widgets.revealer import Revealer
from fabric.widgets.svg import Svg

from services import weather_service
from shared.buttons import ScanButton
from shared.click_action import button_slot, dispatch_dropdown
from shared.mixins import PopoverMixin
from shared.widget_container import (
    BoxWidget,
    ButtonWidget,
    format_panel_label,
    template_uses_field,
)
from utils.constants import ASSETS_DIR
from utils.functions import (
    check_if_day,
    convert_to_12hr_format,
    format_time,
    get_defaults,
)
from utils.i18n import _
from utils.weather_icons import WEATHER_ICONS
from utils.widget_utils import nerd_font_icon

_WEATHER_DEFAULTS = get_defaults("widgets.weather", {})


class BaseWeatherWidget:
    """Base class for weather widgets."""

    def get_description(self):
        if not getattr(self, "current_weather", None):
            return ""
        return self.current_weather["weatherDesc"][0]["value"]

    def get_humidity(self):
        if not getattr(self, "current_weather", None):
            return ""
        return self.current_weather["humidity"] + "%"

    def sunrise_sunset_time(self) -> str:
        return f" {self.sunrise_time}  {self.sunset_time}"

    def update_app_data(self, data):
        """Update the weather data."""
        self.data = data

        # Get the current weather
        self.current_weather = self.data["current"]

        # Get the hourly forecast
        self.hourly_forecast = self.data["hourly"]
        self.daily_forecast = self.data.get("daily", [])

        self.sunrise_time = self.data["astronomy"]["sunrise"]
        self.sunset_time = self.data["astronomy"]["sunset"]

        return True

    def get_wind_speed(self):
        if not getattr(self, "current_weather", None):
            return ""
        if (
            self.config.get("wind_speed_unit", _WEATHER_DEFAULTS["wind_speed_unit"])
            == "kmh"
        ):
            return self.current_weather["windspeedKmph"] + " Km/h"

        return self.current_weather["windspeedMiles"] + " Mph"

    def get_temperature(self):
        """Get the current temperature in the specified unit."""
        if not getattr(self, "current_weather", None):
            return ""

        if (
            self.config.get("temperature_unit", _WEATHER_DEFAULTS["temperature_unit"])
            == "celsius"
        ):
            return self.current_weather["temp_C"] + "°C"

        return self.current_weather["temp_F"] + "°F"

    def get_temperature_hour(self, index):
        """Get the temperature for a specific hour in the specified unit."""

        if (
            self.config.get("temperature_unit", _WEATHER_DEFAULTS["temperature_unit"])
            == "celsius"
        ):
            return self.hourly_forecast[index]["tempC"] + "°C"

        return self.hourly_forecast[index]["tempF"] + "°F"

    def get_daily_temp(self, day: dict) -> str:
        unit = self.config.get(
            "temperature_unit", _WEATHER_DEFAULTS["temperature_unit"]
        )
        if unit == "celsius":
            return f"{day.get('maxC', '')}°/{day.get('minC', '')}°"
        return f"{day.get('maxF', '')}°/{day.get('minF', '')}°"

    def get_label_text(self) -> str:
        """Render ``label_format`` against the current conditions."""
        template = self.config.get("label_format", _WEATHER_DEFAULTS["label_format"])
        glyph = getattr(self, "_text_icon", "")
        # A revealed label sits next to the standalone icon, so it carries the
        # glyph only when the format asks for it; otherwise it would duplicate.
        if getattr(self, "_hover_reveal", False) and not template_uses_field(
            template, "icon"
        ):
            glyph = ""
        return format_panel_label(
            template,
            glyph,
            location=self.data["location"],
            temperature=self.get_temperature(),
            condition=self.get_description(),
            humidity=self.get_humidity(),
            wind_speed=self.get_wind_speed(),
            sunrise=self.sunrise_time,
            sunset=self.sunset_time,
        )


class WeatherMenu(BoxWidget, BaseWeatherWidget):
    """A menu to display the weather information."""

    def __init__(
        self,
        config: dict,
        **kwargs,
    ):
        super().__init__(
            name="weather-menu",
            orientation="v",
            h_expand=True,
            spacing=5,
            **kwargs,
        )

        self.config = config

        self.next_values = None

        self.update_time = datetime.now()

        self.weather_icons_dir = f"{ASSETS_DIR}/icons/svg/weather"

        self.current_weather_image = Svg(
            svg_file=f"{self.weather_icons_dir}/clear-day.svg",
            v_align="start",
            h_align="start",
            size=100,
        )

        self.scan_button = ScanButton(
            h_align="end",
            v_align="start",
            size=16,
            on_clicked=self._refresh_weather,
        )

        self.title_box = Grid(
            name="weather-header-grid",
            column_spacing=20,
            h_expand=True,
        )

        self.location = Label(
            style_classes="header-label",
            h_align="start",
            label="",
        )

        self.weather_description = Label(
            style_classes="header-label",
            h_align="start",
            label="",
        )

        self.humidity = Label(
            style_classes="header-label",
            h_align="start",
            label="",
        )

        self.wind_speed = Label(
            style_classes="header-label",
            h_align="start",
            label="",
        )

        self.temperature = Label(
            style_classes="header-label",
            h_align="start",
            label="",
        )

        self.sunset_sunrise = Label(
            style_classes="header-label",
            h_align="start",
            name="sunrise-sunset",
            label="",
        )

        self.title_box.attach(
            self.current_weather_image,
            0,
            0,
            2,
            3,
        )

        self.title_box.attach(
            self.location,
            2,
            0,
            1,
            1,
        )

        self.title_box.attach(
            self.weather_description,
            2,
            1,
            1,
            1,
        )

        self.title_box.attach(
            self.sunset_sunrise,
            2,
            2,
            1,
            1,
        )

        self.title_box.attach(
            self.temperature,
            3,
            0,
            1,
            1,
        )

        self.title_box.attach(
            self.humidity,
            3,
            1,
            1,
            1,
        )

        self.title_box.attach(
            self.wind_speed,
            3,
            2,
            1,
            1,
        )

        # Create a grid to display the hourly forecast
        self.forecast_box = Grid(
            column_spacing=20,
            name="weather-grid",
        )

        self.daily_box = Box(orientation="v", spacing=4, name="weather-daily-grid")

        self.children = (
            Box(children=(self.title_box, self.scan_button)),
            self.forecast_box,
            Gtk.Expander(
                name="weather-expander",
                visible=True,
                label="This week",
                child=self.daily_box,
                expanded=self.config.get("expanded", _WEATHER_DEFAULTS["expanded"]),
            ),
        )

        weather_service.set_provider(
            self.config.get("provider", _WEATHER_DEFAULTS["provider"])
        )
        weather_service.get_weather_async(
            location=self.config.get("location", _WEATHER_DEFAULTS["location"]),
            ttl=self.config.get("interval", _WEATHER_DEFAULTS["interval"]),
            callback=self.update_data,
        )

        self._add_delayed_repeater(60000, self.update_widget)

    def _refresh_weather(self, *_):
        self.scan_button.play_animation()
        weather_service.set_provider(
            self.config.get("provider", _WEATHER_DEFAULTS["provider"])
        )
        weather_service.get_weather_async(
            location=self.config.get("location", _WEATHER_DEFAULTS["location"]),
            ttl=self.config.get("interval", _WEATHER_DEFAULTS["interval"]),
            refresh=True,
            callback=self.update_data,
        )

    def update_data(self, data):
        self.scan_button.stop_animation()
        if data is None:
            return
        self.update_app_data(data)

        self.update_widget(forced=True)

    _WEATHER_FADE_TIMER = "weather-fade"

    def _start_weather_fade(self):
        self._weather_fade_started = monotonic()
        self._schedule_repeater(
            self._WEATHER_FADE_TIMER,
            16,
            self._advance_weather_fade,
        )

    def _advance_weather_fade(self) -> bool:
        elapsed_ms = (monotonic() - self._weather_fade_started) * 1000
        progress = min(1.0, elapsed_ms / 200.0)
        self.title_box.set_opacity(progress)
        if progress < 1.0:
            return True
        self.title_box.set_opacity(1.0)
        return False

    def update_widget(self, *args, **kwargs):
        forced = kwargs.get("forced", False)

        if (
            getattr(self, "data", None) is None
            or getattr(self, "hourly_forecast", None) is None
        ):
            return None

        # Check if the update time is more than 4 minute ago
        if (datetime.now() - self.update_time).total_seconds() < 60 and not forced:
            return None

        logger.debug("[Weather] Updating weather widget")

        self.update_time = datetime.now()

        current_time = int(time.strftime("%H00"))

        if forced:
            self.title_box.set_opacity(0.0)
            self.current_weather_image.set_from_file(
                self.get_weather_asset(self.current_weather["weatherCode"]),
            )

            self.location.set_label(self.data["location"])
            self.weather_description.set_label(self.get_description())
            self.sunset_sunrise.set_label(self.sunrise_sunset_time())
            self.humidity.set_label(f"󰖎 {self.get_humidity()}")
            self.temperature.set_label(f"  {self.get_temperature()}")
            self.wind_speed.set_label(f" {self.get_wind_speed()}")
            self._start_weather_fade()

        self.next_values = self.hourly_forecast[:4]

        if current_time > 1200:
            self.next_values = self.hourly_forecast[4:8]

            # clear the forecast box
            for child in self.forecast_box.get_children():
                self.forecast_box.remove(child)
                child.destroy()

        # show next 4 hours forecast, run this once on boot and after 1200

        if forced or current_time > 1200:
            time_format = self.config.get(
                "time_format", _WEATHER_DEFAULTS["time_format"]
            )
            for col, value in enumerate(self.next_values):
                hour = Label(
                    style_classes="weather-forecast-time",
                    label=format_time(value["time"], time_format),
                    h_align="center",
                )
                icon = Svg(
                    svg_file=self.get_weather_asset(
                        value["weatherCode"],
                        convert_to_12hr_format(value["time"]),
                    ),
                    size=65,
                    h_align="center",
                    h_expand=True,
                    style_classes="weather-forecast-icon",
                )

                temp = Label(
                    style_classes="weather-forecast-temp",
                    label=self.get_temperature_hour(col),
                    h_align="center",
                )

                forecast_col = Box(
                    orientation="v",
                    spacing=5,
                    h_align="center",
                    children=[hour, icon, temp],
                )
                self.forecast_box.attach(forecast_col, col, 0, 1, 1)

            self._update_daily_forecast()
        return True

    def _update_daily_forecast(self):
        for child in self.daily_box.get_children():
            self.daily_box.remove(child)
            child.destroy()

        days = (getattr(self, "daily_forecast", []) or [])[1:7]
        self.daily_box.set_visible(bool(days))
        for day in days:
            date = day.get("date", "")
            try:
                name = datetime.strptime(date, "%Y-%m-%d").strftime("%a")
            except ValueError:
                name = date
            self.daily_box.add(
                Box(
                    orientation="h",
                    spacing=12,
                    h_align="fill",
                    children=[
                        Label(
                            style_classes="weather-forecast-time",
                            label=name,
                            h_align="start",
                            h_expand=True,
                        ),
                        Box(
                            h_expand=True,
                            h_align="center",
                            children=(
                                Svg(
                                    svg_file=self.get_weather_asset(
                                        day.get("weatherCode", "113"), "12:00 PM"
                                    ),
                                    size=52,
                                    h_align="center",
                                    style_classes="weather-forecast-icon",
                                ),
                            ),
                        ),
                        Label(
                            style_classes="weather-forecast-temp",
                            label=self.get_daily_temp(day),
                            h_align="end",
                            h_expand=True,
                        ),
                    ],
                )
            )

    def get_weather_asset(self, code: int, time_str: str | None = None) -> str:
        is_day = check_if_day(
            current_time=time_str,
            sunrise_time=self.sunrise_time,
            sunset_time=self.sunset_time,
        )
        image_name = "image" if is_day else "image-night"
        return f"{self.weather_icons_dir}/{WEATHER_ICONS[str(code)][image_name]}.svg"


class WeatherWidget(ButtonWidget, BaseWeatherWidget, PopoverMixin):
    """A widget to display the current weather."""

    def __init__(
        self,
        **kwargs,
    ):
        # Initialize the Box with specific name and style
        super().__init__(
            name="weather",
            **kwargs,
        )

        self._destroyed = False
        self.connect("destroy", self._on_destroy)
        self.connect("button-press-event", self.on_button_press)

        self.setup_popover(
            lambda: WeatherMenu(config=self.config),
            connect_clicked=False,
            on_close_callback=lambda *_: self.remove_style_class("active"),
        )

        self.update_time = datetime.now()

        self._hover_reveal = self.config.get(
            "hover_reveal", _WEATHER_DEFAULTS["hover_reveal"]
        )
        self._weather_color = None
        self._hover_color = "#FAFAFA"
        self._hovered = False

        # A revealed label shows only text, so it keeps the normal panel size;
        # the glyph lives in the standalone icon beside it.
        self.weather_label = Label(
            style_classes=["panel-text"]
            if self._hover_reveal
            else ["panel-text", "panel-format"]
        )

        if self._hover_reveal:
            self.weather_icon = nerd_font_icon(
                icon="󱣶",
                props={"style_classes": ["panel-font-icon", "weather-icon"]},
            )
            self.container_box.add(self.weather_icon)
            self.revealer = Revealer(
                child=self.weather_label,
                transition_duration=self.config.get(
                    "reveal_duration", _WEATHER_DEFAULTS["reveal_duration"]
                ),
                transition_type="slide_right",
                child_revealed=False,
            )
            self.container_box.add(self.revealer)
        else:
            self.weather_label.set_label(_("common.loading"))
            self.container_box.add(self.weather_label)

        bulk_connect(
            self,
            {
                "enter-notify-event": self._on_hover_enter,
                "leave-notify-event": self._on_hover_leave,
            },
        )

        GLib.idle_add(
            lambda: False
            if getattr(self, "_destroyed", False)
            else (self._update_ui(forced=True), False)[1]
        )
        self._add_delayed_repeater(60000, self._update_ui)

    def _on_destroy(self, *_):
        self._destroyed = True

    def update_data(self, data):
        self.update_time = datetime.now()

        if data is None:
            self.weather_label.set_label("")
            self.set_tooltip_if_enabled(_("widget.weather.error"))
            return None

        # Fade out before swapping icon/label, then fade back in.
        self.weather_label.set_opacity(0.0)

        # Get the current weather
        self.update_app_data(data)

        code = self.current_weather.get("weatherCode")
        if code is None:
            return None
        weather_icon = WEATHER_ICONS[str(code)]

        text_icon = (
            weather_icon["icon"]
            if check_if_day(
                sunrise_time=self.sunrise_time, sunset_time=self.sunset_time
            )
            else weather_icon["icon-night"]
        )

        self._weather_color = weather_icon["color"]
        self._text_icon = text_icon
        self._label_text = self.get_label_text()

        self.update_weather_markup(self._weather_color)

        # Update the tooltip with the city and weather condition if enabled
        tool_tip = f"{self.get_temperature()} {self.get_description()}"
        tool_tip += f"\n\n{weather_icon['quote']}"

        self.set_tooltip_if_enabled(tool_tip)

        self._start_panel_weather_fade()

        return False

    _PANEL_WEATHER_FADE_TIMER = "panel-weather-fade"

    def _start_panel_weather_fade(self):
        self._panel_weather_fade_started = monotonic()
        self._schedule_repeater(
            self._PANEL_WEATHER_FADE_TIMER,
            16,
            self._advance_panel_weather_fade,
        )

    def _advance_panel_weather_fade(self) -> bool:
        elapsed_ms = (monotonic() - self._panel_weather_fade_started) * 1000
        progress = min(1.0, elapsed_ms / 200.0)
        self.weather_label.set_opacity(progress)
        if progress < 1.0:
            return True
        self.weather_label.set_opacity(1.0)
        return False

    def _on_hover_enter(self, *_args):
        """Switch markup colors to hover-friendly color."""
        self._hovered = True
        if self._weather_color is None:
            return
        self.update_weather_markup(self._hover_color)

    def _on_hover_leave(self, *_args):
        """Restore weather-specific markup colors."""
        self._hovered = False
        if self._weather_color is None:
            return
        self.update_weather_markup(self._weather_color)

    def update_weather_markup(self, color):
        self.weather_label.set_markup(
            f'<span foreground="{color}">{self._label_text}</span>'
        )
        if self._hover_reveal:
            self.weather_icon.set_markup(
                f'<span foreground="{color}">{self._text_icon}</span>'
            )
            self.weather_icon.set_visible(
                not template_uses_field(
                    self.config.get("label_format", _WEATHER_DEFAULTS["label_format"]),
                    "icon",
                )
            )

    def on_button_press(self, _, event):
        slot = button_slot(event)
        if slot and dispatch_dropdown(self, slot):
            return True
        return self._on_legacy_button_press(slot)

    @cooldown(1)
    def _on_legacy_button_press(self, slot):
        if slot == "left_click":
            self.show_popover()
        else:
            self._update_ui(forced=True)
        return False

    def _update_ui(self, *args, **kwargs):
        forced = kwargs.get("forced", False)

        # Check if the update time is more than 5 minutes ago, update the icon
        if (
            getattr(self, "current_weather", None) is not None
            and (datetime.now() - self.update_time).total_seconds() > 300
        ):
            weather_icon = WEATHER_ICONS[self.current_weather["weatherCode"]]
            self._weather_color = weather_icon["color"]
            self._text_icon = (
                weather_icon["icon"]
                if check_if_day(
                    sunrise_time=self.sunrise_time,
                    sunset_time=self.sunset_time,
                )
                else weather_icon["icon-night"]
            )

            self._label_text = self.get_label_text()

            color = self._hover_color if self._hovered else self._weather_color
            self.update_weather_markup(color)

        if (datetime.now() - self.update_time).total_seconds() < self.config.get(
            "interval", _WEATHER_DEFAULTS["interval"]
        ) and not forced:
            # Check if the update time is more than interval seconds ago
            return True  # Keep the repeater alive

        weather_service.set_provider(
            self.config.get("provider", _WEATHER_DEFAULTS["provider"])
        )
        weather_service.get_weather_async(
            location=self.config.get("location", _WEATHER_DEFAULTS["location"]),
            ttl=self.config.get("interval", _WEATHER_DEFAULTS["interval"]),
            callback=self.update_data,
        )
        return None
