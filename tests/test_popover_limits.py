import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from shared import popover as popover_module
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


class PopoverLayerPositionTest(unittest.TestCase):
    """Layer windows with partial anchors must report monitor-relative coords."""

    def make_popover(self, *, left=False, right=False, top=False, bottom=False):
        point_to = Mock()
        point_to.get_allocation.return_value = SimpleNamespace(
            x=0, y=0, width=40, height=40
        )
        point_to.get_window.return_value = Mock()
        point_to.translate_coordinates.return_value = (120, 15)
        toplevel = Mock()
        toplevel.get_allocation.return_value = SimpleNamespace(width=500, height=80)
        toplevel.get_window.return_value.get_origin.return_value = (0, 0, 0)
        point_to.get_toplevel.return_value = toplevel

        def anchored(_widget, edge):
            anchors = {
                popover_module.GtkLayerShell.Edge.LEFT: left,
                popover_module.GtkLayerShell.Edge.RIGHT: right,
                popover_module.GtkLayerShell.Edge.TOP: top,
                popover_module.GtkLayerShell.Edge.BOTTOM: bottom,
            }
            return anchors.get(edge, False)

        monitor = Mock()
        monitor.get_geometry.return_value = SimpleNamespace(
            x=0, y=0, width=1920, height=1080
        )
        screen = Mock()
        screen.get_monitor_at_window.return_value = monitor
        display = Mock()
        display.get_default.return_value = screen

        with (
            patch("utils.config.tsumiki_config", {"general": {"popover": {}}}),
            patch.object(
                popover_module.GtkLayerShell, "is_layer_window", return_value=True
            ),
            patch.object(
                popover_module.GtkLayerShell, "get_anchor", side_effect=anchored
            ),
            patch.object(
                popover_module.Gdk.Display, "get_default", return_value=display
            ),
        ):
            popover = Popover(point_to=point_to)
            return popover._get_widget_monitor_coordinates()

    def test_bottom_center_dock_is_centered_horizontally(self):
        widget_x, widget_y, _, monitor = self.make_popover(bottom=True)

        self.assertEqual(1920, monitor.width)
        self.assertEqual((1920 - 500) / 2 + 120, widget_x)
        self.assertEqual(1080 - 80 + 15, widget_y)

    def test_left_center_dock_is_centered_vertically(self):
        widget_x, widget_y, _, monitor = self.make_popover(left=True)

        self.assertEqual(1080, monitor.height)
        self.assertEqual(120, widget_x)
        self.assertEqual((1080 - 80) / 2 + 15, widget_y)


if __name__ == "__main__":
    unittest.main()
