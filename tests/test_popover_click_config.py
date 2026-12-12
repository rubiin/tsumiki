import unittest

from shared.click_action import popover_click_defaults
from utils.constants import DEFAULT_CONFIG

POPOVER_WIDGETS = [
    "weather",
    "date_time",
    "ip_monitor",
    "ai_usage",
    "github_tray",
    "system_tray",
    "dns_switcher",
    "pomodoro",
    "network_usage",
    "usb_manager",
    "quick_settings",
    "clipboard",
    "kanban",
    "cloudflare_warp",
    "mpris",
    "emoji_picker",
]

CLICK_KEYS = ("left_click", "right_click", "middle_click")


class PopoverClickConfigTest(unittest.TestCase):
    """Default click-action config stays consistent across popover widgets."""

    def test_defaults_helper_uses_dropdown_left_click(self):
        self.assertEqual(
            popover_click_defaults("weather"),
            {
                "left_click": "dropdown:weather",
                "right_click": "",
                "middle_click": "",
            },
        )

    def test_all_popover_widgets_have_click_defaults(self):
        widgets = DEFAULT_CONFIG["widgets"]
        for name in POPOVER_WIDGETS:
            with self.subTest(widget=name):
                cfg = widgets[name]
                self.assertEqual(cfg["left_click"], f"dropdown:{name}")
                self.assertEqual(cfg["right_click"], "")
                self.assertEqual(cfg["middle_click"], "")
                for key in CLICK_KEYS:
                    self.assertIsInstance(cfg[key], str)

    def test_no_scroll_or_popover_name_keys_added(self):
        widgets = DEFAULT_CONFIG["widgets"]
        for name in POPOVER_WIDGETS:
            with self.subTest(widget=name):
                cfg = widgets[name]
                self.assertNotIn("scroll_up", cfg)
                self.assertNotIn("scroll_down", cfg)
                self.assertNotIn("popover_name", cfg)
