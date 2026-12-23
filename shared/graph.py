import math
from collections.abc import Callable, Iterable
from typing import Literal

from fabric.core.service import Property
from fabric.utils import Gdk, GLib, Gtk, bulk_connect, cairo, parse_color
from fabric.widgets.widget import Widget
from gi.repository import Pango, PangoCairo

from .widget_container import BaseWidget

_SCROLL_TICK = "scroll"
_SCROLL_INTERVAL_MS = 16
_SCROLL_STEP_MS = 1000
_HOVER_RADIUS = 12.0

# Chip plate and ink come from the active theme, so a theme switch repaints them.
_CHIP_FALLBACK = ((0.09, 0.09, 0.15, 1.0), (0.95, 0.95, 1.0, 1.0))


def _chip_colors() -> tuple[tuple[float, float, float, float], ...]:
    """Plate and ink colors for the hover chip."""
    from services.style import style_service

    theme = style_service.get_theme_color_map() or {}
    return (
        _resolved_color(theme.get("background-alt"), _CHIP_FALLBACK[0]),
        _resolved_color(theme.get("text-main"), _CHIP_FALLBACK[1]),
    )


def _resolved_color(
    spec: str | None, fallback: tuple[float, float, float, float]
) -> tuple[float, float, float, float]:
    if not spec:
        return fallback
    try:
        rgba = parse_color(spec)
    except ValueError:
        return fallback
    return (rgba.red, rgba.green, rgba.blue, rgba.alpha)


class Graph(Gtk.DrawingArea, BaseWidget):
    """A scrolling line graph drawn from a live data series.

    Each pushed value scrolls in from the right over one step; the line and
    its fill take their color from the widget's CSS color property.
    """

    @Property(list, "read-write")
    def data(self) -> list:  # type: ignore
        return self._data

    @data.setter
    def data(self, value: list) -> None:
        self._data = value

    def __init__(
        self,
        data: list[float] | None = None,
        min_value: float = 0.0,
        max_value: float = 100.0,
        line_width: float = 2.0,
        fill: bool = True,
        smooth: bool = True,
        dynamic: bool = False,
        size: tuple[int, int] = (200, 100),
        animate_duration: int = 300,
        name: str | None = None,
        visible: bool = True,
        all_visible: bool = False,
        style: str | None = None,
        style_classes: Iterable[str] | str | None = None,
        tooltip_text: str | None = None,
        tooltip_markup: str | None = None,
        value_formatter: Callable[[float, int], str] | None = None,
        paint_readout: bool = True,
        h_align: Literal["fill", "start", "end", "center", "baseline"]
        | Gtk.Align
        | None = None,
        v_align: Literal["fill", "start", "end", "center", "baseline"]
        | Gtk.Align
        | None = None,
        h_expand: bool = False,
        v_expand: bool = False,
        **kwargs,
    ):
        Gtk.DrawingArea.__init__(self)
        Widget.__init__(
            self,
            name=name,
            visible=visible,
            all_visible=all_visible,
            style=style,
            style_classes=style_classes,
            tooltip_text=tooltip_text,
            tooltip_markup=tooltip_markup,
            h_align=h_align,
            v_align=v_align,
            h_expand=h_expand,
            v_expand=v_expand,
            **kwargs,
        )

        self._data = data if data is not None else []
        self._display_data = list(self._data)
        self._min_value = min_value
        self._max_value = max_value
        self._line_width = line_width
        self._fill = fill
        self._smooth = smooth
        self._dynamic = dynamic
        self._scroll_start_time = None
        self._pending: list[float] = []
        self._value_formatter = value_formatter
        self._paint_readout = paint_readout
        self._hover: tuple[float, float] | None = None

        self.set_size_request(size[0], size[1])
        self.add_events(
            Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )

        bulk_connect(
            self,
            {
                "draw": self._on_draw,
                "motion-notify-event": self._on_motion,
                "leave-notify-event": self._on_leave,
            },
        )

    def push(self, value: float) -> None:
        """Queue *value* to scroll in from the right edge."""
        self._pending.append(value)
        self._data = self._display_data + self._pending
        if not self._has_timeout(_SCROLL_TICK):
            self._scroll_start_time = GLib.get_monotonic_time()
        self._schedule_repeater(_SCROLL_TICK, _SCROLL_INTERVAL_MS, self._tick)

    def _tick(self) -> bool:
        if not self._pending:
            self._scroll_start_time = None
            return False

        elapsed_ms = (GLib.get_monotonic_time() - self._scroll_start_time) / 1000
        if elapsed_ms >= _SCROLL_STEP_MS:
            next_val = self._pending.pop(0)
            self._display_data = [*self._display_data[1:], next_val]
            self._data = self._display_data + self._pending
            self._scroll_start_time = GLib.get_monotonic_time()
            self.queue_draw()
        return True

    def _render_series(self) -> tuple[list[float], float]:
        """The values on screen and how far the next one has scrolled in, 0..1."""
        if self._pending and self._scroll_start_time is not None and self._display_data:
            elapsed_ms = (GLib.get_monotonic_time() - self._scroll_start_time) / 1000
            t = min(elapsed_ms / _SCROLL_STEP_MS, 1.0)
            incoming = (
                self._display_data[-1] + (self._pending[0] - self._display_data[-1]) * t
            )
            return [*self._display_data, incoming], t
        return self._display_data, 0.0

    def _format_sample(self, value: float, index: int) -> str:
        if self._value_formatter is None:
            return f"{value:g}"
        return self._value_formatter(value, index)

    def _geometry(
        self, width: int, height: int
    ) -> tuple[list[float], list[tuple[float, float]]]:
        """The values on screen and the vertex each one is drawn at."""
        render_data, scroll_frac = self._render_series()
        if len(render_data) < 2 or len(self._display_data) < 2:
            return [], []

        if self._dynamic:
            min_val = min(render_data)
            max_val = max(render_data)
            value_range = max_val - min_val
            min_val -= value_range * 0.1
            max_val += value_range * 0.1
        else:
            min_val = self._min_value
            max_val = self._max_value

        if max_val - min_val == 0:
            max_val = min_val + 1

        x_step = width / (len(self._display_data) - 1)
        scroll_offset = x_step * scroll_frac

        points = [
            (
                i * x_step - scroll_offset,
                height - ((value - min_val) / (max_val - min_val)) * height,
            )
            for i, value in enumerate(render_data)
        ]
        return render_data, points

    def draw_readout(self, cr: cairo.Context) -> None:
        """Paint the hover readout alone, for a canvas drawn above this graph."""
        width = self.get_allocated_width()
        height = self.get_allocated_height()
        render_data, points = self._geometry(width, height)
        index, point = self._nearest_curve_point(points)
        if point is None:
            return

        self._draw_readout(
            cr,
            point,
            self._format_sample(render_data[index], index),
            self.get_style_context().get_color(Gtk.StateFlags.NORMAL),
            width,
            height,
        )

    def _on_motion(self, _widget, event) -> bool:
        if (event.x, event.y) != self._hover:
            self._hover = (event.x, event.y)
            self.queue_draw()
        return False

    def _on_leave(self, _widget, _event) -> bool:
        if self._hover is not None:
            self._hover = None
            self.queue_draw()
        return False

    def _nearest_curve_point(
        self, points: list[tuple[float, float]]
    ) -> tuple[int | None, tuple[float, float] | None]:
        """Nearest point on the drawn curve (vertex or segment) within the hit radius.

        Returning a point, not a vertex, is what lets the readout show on an
        inclined section of the line instead of only at the sample ticks.
        """
        if self._hover is None:
            return None, None
        px, py = self._hover
        best_dist = _HOVER_RADIUS
        best_index = None
        best_point = None
        n = len(points)

        for i, (x, y) in enumerate(points):
            d = math.hypot(x - px, y - py)
            if d <= best_dist:
                best_point, best_dist, best_index = (x, y), d, i

        for i in range(n - 1):
            x0, y0 = points[i]
            x1, y1 = points[i + 1]
            dx, dy = x1 - x0, y1 - y0
            seg_len2 = dx * dx + dy * dy
            if seg_len2 == 0:
                continue
            t = ((px - x0) * dx + (py - y0) * dy) / seg_len2
            t = max(0.0, min(1.0, t))
            qx, qy = x0 + dx * t, y0 + dy * t
            d = math.hypot(qx - px, qy - py)
            if d <= best_dist:
                best_point, best_dist, best_index = (qx, qy), d, i

        return best_index, best_point

    def _draw_readout(
        self,
        cr: cairo.Context,
        point: tuple[float, float],
        text: str,
        color,
        width: int,
        height: int,
    ) -> None:
        """Series-colored guide line and dot, theme-colored chip plate and text."""
        x, y = point
        cr.save()
        cr.set_source_rgba(color.red, color.green, color.blue, 0.35)
        cr.set_line_width(1)
        cr.move_to(x, 0)
        cr.line_to(x, height)
        cr.stroke()

        cr.set_source_rgba(color.red, color.green, color.blue, 1)
        cr.arc(x, y, 2.5, 0, math.tau)
        cr.fill()

        layout = PangoCairo.create_layout(cr)
        layout.set_text(text, -1)
        layout.set_font_description(Pango.FontDescription("Sans 9"))
        text_width, text_height = layout.get_pixel_size()
        pad = 4
        chip_width = text_width + pad * 2
        chip_height = text_height + pad * 2
        chip_x = min(max(x - chip_width / 2, 0), max(width - chip_width, 0))
        plate, ink = _chip_colors()
        cr.set_source_rgba(*plate)
        cr.rectangle(chip_x, 0, chip_width, chip_height)
        cr.fill()

        cr.move_to(chip_x + pad, pad)
        cr.set_source_rgba(*ink)
        PangoCairo.show_layout(cr, layout)
        cr.restore()

    def _on_draw(self, widget: Gtk.Widget, cr: cairo.Context) -> None:
        width = self.get_allocated_width()
        height = self.get_allocated_height()
        _, points = self._geometry(width, height)
        if not points:
            return
        color = self.get_style_context().get_color(Gtk.StateFlags.NORMAL)

        def draw_curve(
            context: cairo.Context, curve: list[tuple[float, float]]
        ) -> None:
            context.move_to(curve[0][0], curve[0][1])
            if self._smooth and len(curve) > 2:
                for i in range(len(curve) - 1):
                    x0, y0 = curve[i]
                    x1, y1 = curve[i + 1]
                    x_prev, y_prev = curve[i - 1] if i > 0 else (x0, y0)
                    x_next, y_next = curve[i + 2] if i < len(curve) - 2 else (x1, y1)
                    context.curve_to(
                        x0 + (x1 - x_prev) / 6,
                        y0 + (y1 - y_prev) / 6,
                        x1 - (x_next - x0) / 6,
                        y1 - (y_next - y0) / 6,
                        x1,
                        y1,
                    )
            else:
                for x, y in curve[1:]:
                    context.line_to(x, y)

        cr.rectangle(0, 0, width, height)
        cr.clip()
        cr.save()

        if self._fill:
            cr.move_to(0, height)
            cr.line_to(max(points[0][0], 0), points[0][1])
            draw_curve(cr, points)
            cr.line_to(points[-1][0], height)
            cr.line_to(0, height)
            cr.close_path()

            gradient = cairo.LinearGradient(0, height, 0, 0)
            gradient.add_color_stop_rgba(0, color.red, color.green, color.blue, 0.6)
            gradient.add_color_stop_rgba(1, color.red, color.green, color.blue, 0)
            cr.set_source(gradient)
            cr.fill()

        draw_curve(cr, points)
        cr.set_source_rgba(color.red, color.green, color.blue, color.alpha)
        cr.set_line_width(self._line_width)
        cr.set_line_cap(cairo.LineCap.ROUND)
        cr.set_line_join(cairo.LineJoin.ROUND)
        cr.stroke()
        cr.restore()

        if self._paint_readout:
            self.draw_readout(cr)
