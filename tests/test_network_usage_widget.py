import hashlib
import unittest
from contextlib import contextmanager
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


@contextmanager
def _unrealized(color_hex="#8080ff"):
    """Allocation and style stand-ins for a graph that has no window."""
    color = Gdk.RGBA()
    color.parse(color_hex)
    style = mock.Mock()
    style.get_color.return_value = color

    with (
        mock.patch.object(Graph, "get_allocated_width", return_value=WIDTH),
        mock.patch.object(Graph, "get_allocated_height", return_value=HEIGHT),
        mock.patch.object(Graph, "get_style_context", return_value=style),
    ):
        yield


def _draw(graph, cr, color_hex="#8080ff"):
    """Paint one graph's series and chip onto an already-open context."""
    with _unrealized(color_hex):
        graph._on_draw(graph, cr)


def _digest(surface):
    return hashlib.sha1(surface.get_data()).hexdigest()


def _render(graph, hover=None):
    """Draw *graph* into an image surface and return a pixel digest."""
    graph._hover = hover
    surface = cairo.ImageSurface(cairo.Format.ARGB32, WIDTH, HEIGHT)
    _draw(graph, cairo.Context(surface))
    surface.flush()
    return _digest(surface)


def _render_chart(popover):
    """Paint the chart the way the widget tree does, lower series first."""
    surface = cairo.ImageSurface(cairo.Format.ARGB32, WIDTH, HEIGHT)
    cr = cairo.Context(surface)
    _draw(popover.upload_graph, cr, "#bb9af7")
    _draw(popover.download_graph, cr, "#7aa2f7")
    with _unrealized("#bb9af7"):
        popover._on_chart_draw(popover.download_graph, cr)
    surface.flush()
    return surface


def _pixel(surface, x, y):
    """ARGB32 surfaces store premultiplied BGRA here, so swap the red and blue."""
    offset = y * surface.get_stride() + x * 4
    blue, green, red, _alpha = surface.get_data()[offset : offset + 4]
    return (red, green, blue)


def _column(surface, x, height):
    """Vertical slice of *surface*, starting at the top edge."""
    return tuple(_pixel(surface, x, y) for y in range(height))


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
        calm = _digest(_render_chart(popover))
        popover.upload_graph._hover = _curve_points(popover.upload_graph)[9]

        self.assertNotEqual(calm, _digest(_render_chart(popover)))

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
        calm = _digest(_render_chart(popover))
        popover.upload_graph._hover = (180.0, 10.0)
        popover.download_graph._hover = (180.0, 10.0)

        self.assertEqual(calm, _digest(_render_chart(popover)))


class NetworkUsageChipOcclusionTest(unittest.TestCase):
    """The upload chip has to survive the series painted on top of it."""

    def chart(self, download_series):
        parent = SimpleNamespace(format_speed=lambda speed: f"{speed:.0f} B/s")
        popover = _make_popover(
            parent=parent,
            download_series=download_series,
            upload_series=[float(100 + i) for i in range(20)],
        )
        # Hovering vertex 5 of the upload curve parks its chip at the top, where
        # a download peak lands in the same columns.
        popover.upload_graph._hover = _curve_points(popover.upload_graph)[5]
        return popover

    def test_the_chip_keeps_one_color_whatever_crosses_it(self):
        peaky = [
            10.0,
            20.0,
            40.0,
            70.0,
            95.0,
            100.0,
            95.0,
            60.0,
            30.0,
            20.0,
            25.0,
            40.0,
            65.0,
            90.0,
            100.0,
            80.0,
            40.0,
            20.0,
            12.0,
            8.0,
        ]
        calm = self.chart([0.0] * 20)
        busy = self.chart(peaky)
        x = round(calm.upload_graph._hover[0])
        band = 15  # inside the chip face, clear of its bottom edge

        self.assertEqual(
            _column(_render_chart(calm), x, band),
            _column(_render_chart(busy), x, band),
        )


class NetworkUsagePointerSyncTest(unittest.TestCase):
    """One pointer position, whichever of the overlaid graphs receives it."""

    def test_alternating_motion_keeps_both_graphs_on_the_same_sample(self):
        popover = _make_popover(
            download_series=[float(i) for i in range(20)],
            upload_series=[float(i * 2) for i in range(20)],
        )
        receivers = [popover.download_graph, popover.upload_graph]

        with mock.patch.object(Graph, "queue_draw"):
            for cycle in range(3):
                x, y = 20.0 * cycle, 5.0 * cycle
                popover._on_graph_motion(
                    receivers[cycle % 2], SimpleNamespace(x=x, y=y)
                )

                self.assertEqual((x, y), popover.download_graph._hover)
                self.assertEqual((x, y), popover.upload_graph._hover)

            popover._on_graph_leave(popover.upload_graph, None)

        self.assertIsNone(popover.download_graph._hover)
        self.assertIsNone(popover.upload_graph._hover)


if __name__ == "__main__":
    unittest.main()
