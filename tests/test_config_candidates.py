"""Config plumbing for previously hard-coded UI values."""

import json
import tomllib
import unittest
from pathlib import Path

from modules.launcher import LauncherConfig, _score_app_match
from services.disks import DisksService
from utils.constants import DEFAULT_CONFIG
from widgets.github_tray.views.inbox import InboxView

_CANDIDATES = (
    ("modules", "wallpaper", "tile_width"),
    ("modules", "wallpaper", "tile_height"),
    ("modules", "wallpaper", "tile_radius"),
    ("modules", "wallpaper", "grid_columns"),
    ("modules", "overview", "scale"),
    ("modules", "cheatsheet", "column_spacing"),
    ("modules", "cheatsheet", "section_spacing"),
    ("modules", "cheatsheet", "key_spacing"),
    ("modules", "cheatsheet", "entry_spacing"),
    ("modules", "notification", "swipe_dismiss_threshold"),
    ("modules", "notification", "icon_size"),
    ("modules", "launcher", "fuzzy_match_threshold"),
    ("modules", "launcher", "min_grid_item_size"),
    ("modules", "launcher", "frequent_limit"),
    ("modules", "launcher", "pinned_limit"),
    ("widgets", "quick_settings", "wifi_list_height"),
    ("widgets", "github_tray", "notifications_per_page"),
    ("widgets", "usb_manager", "min_size_gb"),
    ("widgets", "usb_manager", "ignored_filesystems"),
    ("widgets", "usb_manager", "ignored_labels"),
)


def _dig(data: dict, path: tuple[str, ...]):
    for key in path:
        data = data[key]
    return data


class CandidateDefaultsTest(unittest.TestCase):
    """Schema, defaults, and both example configs agree."""

    def test_defaults_match_schema_and_config_examples(self):
        schema = json.loads(Path("tsumiki.schema.json").read_text(encoding="utf-8"))
        example = tomllib.loads(Path("example/config.toml").read_text(encoding="utf-8"))

        for section, name, key in _CANDIDATES:
            with self.subTest(key=f"{section}.{name}.{key}"):
                expected = schema["properties"][section]["properties"][name][
                    "properties"
                ][key]["default"]
                self.assertEqual(expected, _dig(DEFAULT_CONFIG, (section, name, key)))
                self.assertEqual(expected, _dig(example, (section, name, key)))


class DisksConfigTest(unittest.TestCase):
    """Removable-drive filters come from config."""

    def test_apply_config_sets_size_and_lowercases_filters(self):
        service = DisksService.__new__(DisksService)

        service.apply_config(
            {
                "min_size_gb": 4,
                "ignored_filesystems": ["NTFS", "ExFAT"],
                "ignored_labels": ["EFI", "Recovery"],
            }
        )

        self.assertEqual(4 * 1024**3, service._min_size_bytes)
        self.assertEqual({"ntfs", "exfat"}, service._ignored_fs_types)
        self.assertEqual({"efi", "recovery"}, service._ignored_labels)

    def test_zero_size_disables_the_size_filter(self):
        service = DisksService.__new__(DisksService)

        service.apply_config({"min_size_gb": 0})

        self.assertEqual(0, service._min_size_bytes)


class LauncherThresholdTest(unittest.TestCase):
    """The fuzzy threshold is a per-instance value."""

    def test_threshold_changes_whether_a_near_match_scores(self):
        fields = ("firefoy", "", "")

        self.assertGreater(_score_app_match("firefox", *fields, 0.6), 0)
        self.assertEqual(_score_app_match("firefox", *fields, 0.99), 0)


class LauncherLimitsTest(unittest.TestCase):
    """Grid tile size and section limits are read from config."""

    def test_limits_and_minimum_tile_size_are_configurable(self):
        config = LauncherConfig(
            {
                "modules": {
                    "launcher": {
                        "width": 300,
                        "grid_columns": 2,
                        "grid_spacing": 0,
                        "min_grid_item_size": 200,
                        "frequent_limit": 2,
                        "pinned_limit": 3,
                    }
                }
            }
        )

        self.assertEqual(200, config.MIN_GRID_ITEM_SIZE)
        self.assertEqual(200, config.grid_item_size)
        self.assertEqual(2, config.FREQUENT_LIMIT)
        self.assertEqual(3, config.PINNED_LIMIT)

    def test_defaults_and_negative_clamping(self):
        defaults = LauncherConfig({"modules": {"launcher": {}}})
        self.assertEqual(84, defaults.MIN_GRID_ITEM_SIZE)
        self.assertEqual(5, defaults.FREQUENT_LIMIT)
        self.assertEqual(6, defaults.PINNED_LIMIT)

        clamped = LauncherConfig(
            {
                "modules": {
                    "launcher": {
                        "min_grid_item_size": -1,
                        "frequent_limit": -1,
                        "pinned_limit": -1,
                    }
                }
            }
        )
        self.assertEqual(0, clamped.MIN_GRID_ITEM_SIZE)
        self.assertEqual(0, clamped.FREQUENT_LIMIT)
        self.assertEqual(0, clamped.PINNED_LIMIT)


class InboxPageSizeTest(unittest.TestCase):
    """The inbox page size is read from the tray widget config."""

    def test_configured_page_size_is_used_and_clamped(self):
        view = InboxView()
        view.tray_widget = type("Widget", (), {"config": {}})()

        self.assertEqual(8, view._inbox_page_size())

        view.tray_widget.config = {"notifications_per_page": 3}
        self.assertEqual(3, view._inbox_page_size())

        view.tray_widget.config = {"notifications_per_page": 0}
        self.assertEqual(1, view._inbox_page_size())

        view.tray_widget.config = {"notifications_per_page": 999}
        self.assertEqual(50, view._inbox_page_size())


if __name__ == "__main__":
    unittest.main()
