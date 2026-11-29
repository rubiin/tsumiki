import hashlib
import unittest
from types import SimpleNamespace
from unittest import mock

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")

from fabric.utils import Gdk, cairo  # noqa: E402

from shared.graph import Graph  # noqa: E402
from widgets.stats import NetworkUsagePopover  # noqa: E402

WIDTH, HEIGHT = 360, 144


def _make_popover(parent=None, download_series=None, upload_series=None):
    """A popover whose two graphs have stable, known series."""
    popover = NetworkUsagePopover(parent=parent)
    for graph, series in (
        (popover.download_graph, download_series),
        (popover.upload_graph, upload_series),
    ):
        if series is not None:
            graph._display_data = list(series)
            graph._pending = []
    return popover


def _curve_points(graph):
    """Vertex positions the graph paints, mirroring ``_on_draw``'s scaling."""
    series = graph._display_data
    if graph._dynamic:
        low, high = min(series), max(series)
        span = (high - low) * 0.1
        low, high = low - span, high + span
    else:
        low, high = graph._min_value, graph._max_value
    step = WIDTH / (len(series) - 1)
    return [
        (i * step, HEIGHT - ((value - low) / (high - low)) * HEIGHT)
        for i, value in enumerate(series)
    ]


def _render(graph, hover=None):
    """Draw *graph* into an image surface and return a pixel digest."""
    graph._hover = hover
    surface = cairo.ImageSurface(cairo.Format.ARGB32, WIDTH, HEIGHT)
    context = cairo.Context(surface)
    color = Gdk.RGBA()
    color.parse("#8080ff")
    style = mock.Mock()
    style.get_color.return_value = color

    with (
        mock.patch.object(Graph, "get_allocated_width", return_value=WIDTH),
        mock.patch.object(Graph, "get_allocated_height", return_value=HEIGHT),
        mock.patch.object(Graph, "get_style_context", return_value=style),
    ):
        graph._on_draw(graph, context)

    surface.flush()
    return hashlib.sha1(surface.get_data()).hexdigest()


class NetworkUsagePopoverTooltipTest(unittest.TestCase):
    """Each graph reads only its own series on hover."""

    def test_the_download_graph_shows_only_download(self):
        parent = SimpleNamespace(format_speed=lambda speed: f"{speed} B/s")
        popover = _make_popover(
            parent=parent,
            download_series=[0.0, 1024.0, 2048.0],
            upload_series=[0.0, 512.0, 256.0],
        )

        self.assertEqual(
            "Download 1024.0 B/s",
            popover._format_download(1024.0, 1),
        )

    def test_the_upload_graph_shows_only_upload(self):
        parent = SimpleNamespace(format_speed=lambda speed: f"{speed} B/s")
        popover = _make_popover(
            parent=parent,
            download_series=[0.0, 1024.0, 2048.0],
            upload_series=[0.0, 512.0, 256.0],
        )

        self.assertEqual(
            "Upload 512.0 B/s",
            popover._format_upload(512.0, 1),
        )

    def test_without_a_parent_the_raw_values_are_shown(self):
        popover = _make_popover(
            parent=None,
            download_series=[0.0, 2.0],
            upload_series=[0.0, 4.0],
        )

        self.assertEqual("2", popover._format_download(2.0, 1))
        self.assertEqual("4", popover._format_upload(4.0, 1))


class NetworkUsageHoverForwardingTest(unittest.TestCase):
    """Only the topmost overlay sees pointer motion, so it must share it."""

    def test_motion_on_the_top_overlay_reaches_the_graph_below(self):
        popover = _make_popover(
            download_series=[0.0] * 20,
            upload_series=[0.0] * 20,
        )

        motion = SimpleNamespace(x=12.0, y=7.0)
        with mock.patch.object(Graph, "queue_draw") as draw:
            popover._on_graph_motion(popover.download_graph, motion)

        self.assertEqual((12.0, 7.0), popover.download_graph._hover)
        self.assertEqual((12.0, 7.0), popover.upload_graph._hover)
        self.assertEqual(2, draw.call_count)

    def test_leaving_the_top_overlay_clears_both_graphs(self):
        popover = _make_popover(
            download_series=[0.0] * 20,
            upload_series=[0.0] * 20,
        )
        popover.download_graph._hover = (12.0, 7.0)
        popover.upload_graph._hover = (12.0, 7.0)

        with mock.patch.object(Graph, "queue_draw"):
            popover._on_graph_leave(popover.download_graph, None)

        self.assertIsNone(popover.download_graph._hover)
        self.assertIsNone(popover.upload_graph._hover)


class NetworkUsageHoverRenderTest(unittest.TestCase):
    """Hovering a graph's own curve paints that graph's readout."""

    def test_hovering_the_upload_curve_paints_its_readout(self):
        popover = _make_popover(
            download_series=[0.0] * 20,
            upload_series=[float(i * 5) for i in range(20)],
        )
        upload_points = _curve_points(popover.upload_graph)

        plain = _render(popover.upload_graph)
        hovered = _render(popover.upload_graph, hover=upload_points[9])

        self.assertNotEqual(plain, hovered)

    def test_hovering_the_download_curve_paints_its_readout(self):
        popover = _make_popover(
            download_series=[float(i * 5) for i in range(20)],
            upload_series=[0.0] * 20,
        )
        download_points = _curve_points(popover.download_graph)

        self.assertNotEqual(
            _render(popover.download_graph),
            _render(popover.download_graph, hover=download_points[5]),
        )

    def test_hovering_empty_space_paints_nothing(self):
        popover = _make_popover(
            download_series=[0.0] * 20,
            upload_series=[0.0] * 20,
        )

        self.assertEqual(
            _render(popover.upload_graph),
            _render(popover.upload_graph, hover=(180.0, 10.0)),
        )


if __name__ == "__main__":
    unittest.main()
