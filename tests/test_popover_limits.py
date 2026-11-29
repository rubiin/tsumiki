import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from shared.popover import Popover, PopoverManager
from tests.helpers import make_tsumiki_config
from utils.config import TsumikiConfig
from utils.constants import DEFAULT_CONFIG


class PopoverLimitsTest(unittest.TestCase):
    """The configured fallback gap and pool capacity control popovers."""

    def test_defaults_and_partial_overrides_are_merged(self):
        TsumikiConfig.reset_instance()
        self.addCleanup(TsumikiConfig.reset_instance)
        config = make_tsumiki_config(
            parsed_data={"general": {"popover": {"bar_gap": 15}}}
        ).config
        self.assertEqual(config["general"]["popover"]["bar_gap"], 15)
        self.assertEqual(config["general"]["popover"]["window_pool_size"], 4)
        self.assertEqual(DEFAULT_CONFIG["general"]["popover"]["bar_gap"], -70)

    def test_configured_gap_controls_fallback_position(self):
        options = {**DEFAULT_CONFIG["general"]["popover"], "bar_gap": -30}
        with patch("utils.config.tsumiki_config", {"general": {"popover": options}}):
            popover = Popover(point_to=None)
        popover._shell = Mock()
        popover._shell.get_preferred_size.return_value = (
            None,
            SimpleNamespace(width=200, height=100),
        )
        popover._bar_edges = Mock(return_value=None)
        popover._set_attachment = Mock()
        widget = SimpleNamespace(width=40, height=20)
        monitor = SimpleNamespace(width=1000, height=1000)
        for widget_y, expected in [(100, 90), (900, 106)]:
            with self.subTest(widget_y=widget_y):
                popover._get_widget_monitor_coordinates = Mock(
                    return_value=(400, widget_y, widget, monitor)
                )
                margins, upwards = popover._calculate_margins()
                self.assertEqual(margins[2 if upwards else 0], expected)
        popover._get_widget_monitor_coordinates = Mock(
            return_value=(400, 100, widget, monitor)
        )
        popover._bar_edges.return_value = (30, 70)
        margins, _ = popover._calculate_margins()
        self.assertEqual(margins[0], 70)

    def test_pool_retains_at_most_the_configured_number(self):
        for limit in (0, 1, 4):
            with self.subTest(limit=limit):
                manager = SimpleNamespace(available_windows=[])
                config = {"general": {"popover": {"window_pool_size": limit}}}
                windows = [Mock() for _ in range(limit + 1)]
                with patch("utils.config.tsumiki_config", config):
                    for window in windows:
                        window.get_children.return_value = []
                        PopoverManager.return_popover_window(manager, window)
                self.assertEqual(len(manager.available_windows), limit)
                windows[-1].destroy.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
