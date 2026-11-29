"""Tests for the graph's hover readout.

The readout belongs to the drawn vertices, not to the whole area, so hovering
has to land on a node before anything is painted. The graph is exercised
without a window: drawing goes into an image surface, which is enough to prove
the readout reaches the canvas only where a node is.
"""

import hashlib
import math
import unittest
from types import SimpleNamespace
from unittest import mock

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")

from fabric.utils import Gdk, cairo  # noqa: E402

from shared.graph import Graph  # noqa: E402


def make_graph(data, pending=None, formatter=None):
    """A Graph without GTK construction, holding just the series state."""
    graph = Graph.__new__(Graph)
    graph._display_data = list(data)
    graph._pending = list(pending or [])
    graph._scroll_start_time = None
    graph._hover = None
    graph._value_formatter = formatter
    graph._min_value = 0.0
    graph._max_value = 100.0
    graph._line_width = 2.0
    graph._fill = True
    graph._smooth = False
    graph._dynamic = False
    return graph


def render(graph, hover=None):
    """Draw *graph* into an image surface and return the pixels."""
    graph._hover = hover
    surface = cairo.ImageSurface(cairo.Format.ARGB32, 200, 100)
    context = cairo.Context(surface)
    color = Gdk.RGBA()
    color.parse("#8080ff")
    style = mock.Mock()
    style.get_color.return_value = color

    with (
        mock.patch.object(Graph, "get_allocated_width", return_value=200),
        mock.patch.object(Graph, "get_allocated_height", return_value=100),
        mock.patch.object(Graph, "get_style_context", return_value=style),
    ):
        graph._on_draw(graph, context)

    surface.flush()
    return hashlib.sha1(surface.get_data()).hexdigest()


class FormatSampleTest(unittest.TestCase):
    """The readout is either the bare number or whatever the caller passes."""

    def test_values_render_compactly_without_a_formatter(self):
        graph = make_graph([0.0, 42.5])

        self.assertEqual("42.5", graph._format_sample(42.5, 1))

    def test_a_formatter_supplies_the_units_and_gets_the_index(self):
        graph = make_graph([], formatter=lambda value, index: f"{value:.0f}@{index}")

        self.assertEqual("12@3", graph._format_sample(12.4, 3))


class HoverStateTest(unittest.TestCase):
    """Motion tracks the pointer; leaving clears the readout."""

    def test_motion_records_the_pointer_and_repaints(self):
        graph = make_graph([0.0, 1.0])

        with mock.patch.object(Graph, "queue_draw") as draw:
            handled = graph._on_motion(graph, SimpleNamespace(x=42.0, y=8.0))

        self.assertFalse(handled)
        self.assertEqual((42.0, 8.0), graph._hover)
        draw.assert_called_once_with()

    def test_motion_without_movement_does_not_repaint(self):
        graph = make_graph([0.0, 1.0])
        graph._hover = (42.0, 8.0)

        with mock.patch.object(Graph, "queue_draw") as draw:
            graph._on_motion(graph, SimpleNamespace(x=42.0, y=8.0))

        draw.assert_not_called()

    def test_leaving_clears_the_hover(self):
        graph = make_graph([0.0, 1.0])
        graph._hover = (10.0, 10.0)

        with mock.patch.object(Graph, "queue_draw") as draw:
            handled = graph._on_leave(graph, None)

        self.assertFalse(handled)
        self.assertIsNone(graph._hover)
        draw.assert_called_once_with()


class CurveHitTest(unittest.TestCase):
    """The readout shows anywhere the pointer is close to the curve, inclines too."""

    def setUp(self):
        self.points = [(0.0, 0.0), (100.0, 100.0)]

    def test_a_pointer_on_the_segment_reads_its_nearest_point(self):
        graph = make_graph([0.0])
        graph._hover = (50.0, 55.0)

        index, point = graph._nearest_curve_point(self.points)
        self.assertIsNotNone(point)
        self.assertEqual(0, index)
        self.assertLessEqual(math.hypot(point[0] - 50.0, point[1] - 55.0), 12.0)

    def test_a_pointer_off_the_curve_reads_nothing(self):
        graph = make_graph([0.0])
        graph._hover = (50.0, 150.0)

        self.assertEqual((None, None), graph._nearest_curve_point(self.points))

    def test_empty_space_with_no_pointer_reads_nothing(self):
        graph = make_graph([0.0])

        self.assertEqual((None, None), graph._nearest_curve_point(self.points))


class HoverRenderTest(unittest.TestCase):
    """The readout is painted on nodes and nowhere else."""

    # Ten samples across 200x100 put node 4 at x=88.9; its value 4 of a 0..100
    # scale sits at y=96. Empty sky above the line is far from every node.
    ON_NODE = (88.9, 96.0)
    OFF_NODE = (100.0, 10.0)

    def series(self):
        return [float(i) for i in range(10)]

    def test_hovering_a_node_paints_the_readout(self):
        graph = make_graph(self.series())

        self.assertNotEqual(render(graph), render(graph, hover=self.ON_NODE))

    def test_hovering_empty_space_paints_nothing(self):
        graph = make_graph(self.series())

        self.assertEqual(render(graph), render(graph, hover=self.OFF_NODE))

    def test_a_formatter_changes_what_is_painted(self):
        plain = make_graph(self.series())
        labelled = make_graph(
            self.series(),
            formatter=lambda value, _index: f"{value:.1f} B/s",
        )

        self.assertNotEqual(
            render(plain, hover=self.ON_NODE), render(labelled, hover=self.ON_NODE)
        )


if __name__ == "__main__":
    unittest.main()
