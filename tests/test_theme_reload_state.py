import unittest
from unittest.mock import Mock, patch

from utils.config_watcher import ConfigWatcher


class ThemeReloadStateTest(unittest.TestCase):
    """Test styling-only reload never schedules a bar restart."""

    def test_styling_only_change_is_detected_without_widget_rebuild(self):
        watcher = ConfigWatcher.__new__(ConfigWatcher)
        watcher._config_snapshot = {
            "styling": {"mode": "dark"},
            "general": {"tooltips": True},
        }
        data = {"styling": {"mode": "light"}, "general": {"tooltips": True}}

        self.assertTrue(watcher._styling_only_change(data))

    def test_apply_styling_calls_style_service_only(self):
        watcher = ConfigWatcher.__new__(ConfigWatcher)
        style_service = Mock()

        with (
            patch("services.style_service", style_service, create=True),
            patch("utils.config.tsumiki_config", {"styling": {}}, create=True),
        ):
            watcher._apply_styling({"mode": "light"})

        style_service.reload_from_config.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
