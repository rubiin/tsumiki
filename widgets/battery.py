import colorsys

from fabric.utils import bulk_connect

from services import battery_service
from shared.widget_container import ButtonWidget, format_panel_label
from utils.functions import (
    format_seconds_to_hours_minutes,
    get_defaults,
    send_notification,
)
from utils.i18n import _
from utils.icons import get_text_icon
from utils.widget_utils import nerd_font_icon

_BATTERY_DEFAULTS = get_defaults("widgets.battery", {})


class BatteryWidget(ButtonWidget):
    """A widget to display the current battery status."""

    def __init__(
        self,
        **kwargs,
    ):
        # Initialize the Box with specific name and style
        super().__init__(
            name="battery",
            **kwargs,
        )

        self.full_battery_level = self.config.get(
            "full_battery_level", _BATTERY_DEFAULTS["full_battery_level"]
        )
        self.hide_percent_when_full = self.config.get(
            "hide_percent_when_full", _BATTERY_DEFAULTS["hide_percent_when_full"]
        )
        self.label_format = self.config.get(
            "label_format", _BATTERY_DEFAULTS["label_format"]
        )

        # Battery levels (empty -> full)
        self.battery_icons = [
            "󰂎",  # 0%
            "󰁺",  # 10%
            "󰁻",  # 20%
            "󰁼",  # 30%
            "󰁽",  # 40%
            "󰁾",  # 50%
            "󰁿",  # 60%
            "󰂀",  # 70%
            "󰂁",  # 80%
            "󰂂",  # 90%
            "󰁹",  # 100%
        ]

        # Charging battery levels (empty -> full)
        self.charging_icons = [
            "󰢜",  # 0%
            "󰢝",  # 10%
            "󰂆",  # 20%
            "󰂇",  # 30%
            "󰂈",  # 40%
            "󰢞",  # 50%
            "󰂉",  # 60%
            "󰢞",  # 70%
            "󰂊",  # 80%
            "󰂋",  # 90%
            "󰂅",  # 100%
        ]

        self.battery_icon = nerd_font_icon(
            icon=get_text_icon("battery.charging"),
            props={"style_classes": ["panel-font-icon", "battery-icon"]},
        )
        self.container_box.add(self.battery_icon)

        self.client = battery_service

        self._battery_color: str | None = None
        self._hover_color = "#FAFAFA"
        self._hovered = False
        self._last_state: dict | None = None

        # Simple notification tracking
        self.last_percentage = None
        self.last_charging_state = None
        self.low_battery_notified = False
        self.full_battery_notified = False
        self.charging_notified = False
        self.discharging_notified = False
        self.initialized = False

        self._register_handlers(
            self.client,
            {"changed": self._update_ui},
        )

        bulk_connect(
            self,
            {
                "enter-notify-event": self._on_hover_enter,
                "leave-notify-event": self._on_hover_leave,
            },
        )

        self._update_ui()

    def _update_ui(self, *_args):
        """Update the widget from the current battery properties."""
        is_present = self.client.get_property("IsPresent") == 1

        if not is_present:
            if self.config.get(
                "hide_when_missing", _BATTERY_DEFAULTS["hide_when_missing"]
            ):
                self.set_visible(False)
            self._last_state = None
            icon = get_text_icon("battery.low")
            self.set_tooltip_if_enabled(
                f"{icon} {_('widget.battery.no_battery')}",
                default=_BATTERY_DEFAULTS["tooltip"],
            )
            self.battery_icon.set_text("N/A")
            return True

        battery_percent = (
            round(self.client.get_property("Percentage")) if is_present else 0
        )

        battery_state = self.client.get_property("State")

        is_charging = battery_state == 1 if is_present else False

        temperature = self.client.get_property("Temperature") or 0

        # Design capacity is the battery-health figure UPower publishes here.
        capacity = self.client.get_property("Capacity") or 0

        time_remaining = (
            self.client.get_property("TimeToFull")
            if is_charging
            else self.client.get_property("TimeToEmpty")
        ) or 0

        formatted_time = format_seconds_to_hours_minutes(time_remaining)
        self._battery_color = self._get_color_for_percent(battery_percent, is_charging)
        self._last_state = {
            "percent": battery_percent,
            "charging": is_charging,
            "time_remaining": formatted_time,
            "capacity": round(capacity),
            "temperature": temperature,
            "state": self._state_name(battery_state, battery_percent, is_charging),
        }

        self._render_label()

        # Update the tooltip with the battery status details if enabled
        if (
            self.config.get("tooltip", _BATTERY_DEFAULTS["tooltip"])
            and self.tooltips_enabled
        ):
            status_text = (
                "󰂄 Status: Charging" if is_charging else "󱠴 Status: Discharging"
            )
            tool_tip_text = (
                f"󱐋 Capacity : {round(capacity)}%\n Temperature: {temperature}°C"
            )

            if battery_percent == self.full_battery_level:
                full_msg = f"󱠴 {_('widget.battery.full')}\n{tool_tip_text}"
                self.set_tooltip_if_enabled(full_msg)

            elif is_charging and battery_percent < self.full_battery_level:
                self.set_tooltip_if_enabled(
                    f"{status_text}\n󰄉 Full in : {formatted_time}\n{tool_tip_text}"
                )
            else:
                self.set_tooltip_if_enabled(
                    f"{status_text}\n󰄉 Empty in : {formatted_time}\n{tool_tip_text}"
                )

        # Check for notifications
        if self.initialized:
            self._check_notifications(battery_percent, is_charging)

        # Update tracking variables
        self.last_percentage = battery_percent
        self.last_charging_state = is_charging
        self.initialized = True

        return True

    def _state_name(self, state_code: int, percent: int, is_charging: bool) -> str:
        """Map the UPower state code to the word ``{state}`` renders."""
        if percent >= self.full_battery_level:
            return "full"
        if is_charging:
            return "charging"
        if state_code == 2:
            return "discharging"
        return "unknown"

    def _render_label(self):
        """Rebuild the label markup, using the hover color while hovered."""
        state = self._last_state
        if state is None:
            return

        battery_percent = state["percent"]
        color = self._hover_color if self._hovered else self._battery_color
        glyph = self._map_glyphs(battery_percent, state["charging"])

        label_format = self.label_format

        if battery_percent == self.full_battery_level:
            label_format = (
                label_format.replace("{percent}", "")
                if self.hide_percent_when_full
                else label_format
            )

        self.battery_icon.set_markup(
            format_panel_label(
                label_format,
                f'<span foreground="{color}">{glyph}</span>',
                time_remaining=state["time_remaining"],
                percent=(
                    f'<span foreground="{color}" size="8800">{battery_percent}%</span>'
                ),
                capacity=f"{state['capacity']}%",
                temperature=f"{state['temperature']}°C",
                state=state["state"],
            )
        )

    def _on_hover_enter(self, *_args):
        """Switch markup colors to hover-friendly color."""
        self._hovered = True
        self._render_label()

    def _on_hover_leave(self, *_args):
        """Restore battery-percentage markup colors."""
        self._hovered = False
        self._render_label()

    def _get_notification_message(self, event_type, percentage):
        """Battery notification body: config message if set, else i18n."""
        event_config = self.config.get(
            "notifications", _BATTERY_DEFAULTS["notifications"]
        ).get(event_type, {})
        if isinstance(event_config, dict):
            custom = event_config.get("message", "")
        else:
            custom = ""
        app_name = _("widget.battery.tooltip")

        fallbacks = {
            "low_battery": f"{app_name} {percentage}%",
            "full_battery": f"{app_name} {percentage}%",
            "charging": f"{app_name} {percentage}%",
            "unplugged": f"{app_name} {percentage}%",
        }

        body = custom or fallbacks.get(event_type, f"{percentage}%")
        body = body.replace("{percent}", str(percentage))

        return body

    def _check_notifications(self, percentage, is_charging):
        """Check battery state transitions and fire notifications."""
        notifications = self.config.get(
            "notifications", _BATTERY_DEFAULTS["notifications"]
        )
        last_state_available = self.last_charging_state is not None

        # Handle state transitions for charging, discharging, and full battery
        if last_state_available:
            is_full = percentage >= self.full_battery_level
            full_cfg = notifications.get("full_battery", {})
            unplugged_cfg = notifications.get("unplugged", {})
            charging_cfg = notifications.get("charging", {})

            # Transition from charging to not charging (disconnected or full)
            if not is_charging and self.last_charging_state:
                # Full battery event takes precedence
                if (
                    is_full
                    and full_cfg.get("enabled", False)
                    and not self.full_battery_notified
                ):
                    send_notification(
                        title=_("widget.battery.full"),
                        body=self._get_notification_message("full_battery", percentage),
                        urgency="normal",
                        icon="battery-full-charged-symbolic",
                        app_name=_("widget.battery.tooltip"),
                    )
                    self.full_battery_notified = True
                    self.charging_notified = False
                    self.discharging_notified = False
                # Charger unplugged event
                elif (
                    not is_full
                    and unplugged_cfg.get("enabled", False)
                    and not self.discharging_notified
                ):
                    send_notification(
                        title=_("widget.battery.unplugged"),
                        body=self._get_notification_message("unplugged", percentage),
                        urgency="normal",
                        icon="battery-full-discharging-symbolic",
                        app_name=_("widget.battery.tooltip"),
                    )
                    self.discharging_notified = True
                    self.charging_notified = False

            # Transition to charging (plugged in)
            elif (
                is_charging
                and not self.last_charging_state
                and charging_cfg.get("enabled", False)
                and not self.charging_notified
            ):
                send_notification(
                    title=_("widget.battery.charging"),
                    body=self._get_notification_message("charging", percentage),
                    urgency="normal",
                    icon="battery-charging-symbolic",
                    app_name=_("widget.battery.tooltip"),
                )
                self.charging_notified = True
                self.discharging_notified = False

        # Reset full battery flag when no longer full
        if percentage < self.full_battery_level:
            self.full_battery_notified = False

        # Low battery notification
        low_cfg = notifications.get("low_battery", {})
        if low_cfg.get("enabled", False):
            threshold = low_cfg.get("threshold", 10)
            if (
                percentage <= threshold
                and not is_charging
                and not self.low_battery_notified
                and (self.last_percentage is None or self.last_percentage > threshold)
            ):
                send_notification(
                    title=_("widget.battery.low"),
                    body=self._get_notification_message("low_battery", percentage),
                    urgency="critical",
                    icon="battery-caution-symbolic",
                    app_name=_("widget.battery.tooltip"),
                )
                self.low_battery_notified = True
            elif percentage > threshold or is_charging:
                self.low_battery_notified = False

    def _map_glyphs(self, percent, charging=False):
        idx = min(10, max(0, percent // 10))

        icons = self.charging_icons if charging else self.battery_icons

        return icons[idx]

    def _get_color_for_percent(self, percent: float, charging=False) -> str:
        """Return a pastel gradient color from red to green based on percent."""

        if charging:
            return "#31f491"  # pastel green for charging

        percent = max(0.0, min(percent, 100.0)) / 100.0

        # Pastel red (low %) to pastel green (high %)
        r1, g1, b1 = (252, 56, 56)
        r2, g2, b2 = (99, 252, 23)

        # Convert to HLS via colorsys for perceptually smooth interpolation
        h1, l1, s1 = colorsys.rgb_to_hls(r1 / 255, g1 / 255, b1 / 255)
        h2, l2, s2 = colorsys.rgb_to_hls(r2 / 255, g2 / 255, b2 / 255)

        # Interpolate hue via shortest arc on the colour wheel
        dh = h2 - h1
        if dh > 0.5:
            h1 += 1.0
        elif dh < -0.5:
            h2 += 1.0
        h = h1 + (h2 - h1) * percent
        h %= 1.0
        sat = s1 + (s2 - s1) * percent

        r, g, b = colorsys.hls_to_rgb(h, l1 + (l2 - l1) * percent, sat)

        return f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}"
