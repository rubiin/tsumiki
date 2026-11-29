import contextlib
import importlib
import os
import threading
import weakref
from datetime import datetime
from numbers import Number
from time import sleep
from typing import Callable, Literal

import psutil
from fabric.utils import Gdk, GdkPixbuf, GLib, bulk_connect, cairo
from fabric.widgets.label import Label
from fabric.widgets.scale import ScaleMark
from fabric.widgets.widget import Widget

from .config import tsumiki_config
from .constants import NOTIFICATION_IMAGE_SIZE
from .icon_resolver import IconResolver
from .icons import get_symbolic_icon, get_text_icon
from .pixbuf import load_file_pixbuf

storage_config = tsumiki_config.get("widgets", {}).get("storage", {})

UTIL_FAST_POLL_SECONDS = 1
UTIL_SLOW_POLL_TICKS = 5
# Widgets arm refresh repeaters while the bar builds; keep those first ticks out.
STARTUP_DELAY_MS = 5000

# Lazy-loaded stats fabricator - only created when first stat widget is used
_util_fabricator = None
_util_polling_enabled = False
_util_subscribers = 0
_util_changed_handler_ids: set[int] = set()
_fabricator_lock = threading.Lock()
_poll_generation = 0


def uptime() -> str:
    boot_time = psutil.boot_time()
    now = datetime.now()

    diff = now.timestamp() - boot_time

    hours, remainder = divmod(diff, 3600)
    minutes, _ = divmod(remainder, 60)

    return f"{int(hours):02}:{int(minutes):02}"


def stats_poll(*_):
    cpu_freq = None
    temperature = {}
    disk = psutil.disk_usage(storage_config.get("path", "/"))
    ticks = 0
    gen = _poll_generation

    while _util_polling_enabled and gen == _poll_generation:
        if ticks % UTIL_SLOW_POLL_TICKS == 0:
            cpu_freq = psutil.cpu_freq()
            temperature = psutil.sensors_temperatures()
            disk = psutil.disk_usage(storage_config.get("path", "/"))

        virtual_memory = psutil.virtual_memory()
        yield {
            "cpu_usage": round(psutil.cpu_percent(), 1),
            "cpu_freq": cpu_freq,
            "temperature": temperature,
            "ram_usage": round(virtual_memory.percent, 1),
            "memory": virtual_memory,
            "disk": disk,
        }
        ticks += 1
        sleep(UTIL_FAST_POLL_SECONDS)


def _stop_util_fabricator() -> None:
    global _util_fabricator, _util_polling_enabled, _util_subscribers, _poll_generation

    with _fabricator_lock:
        _util_polling_enabled = False
        _poll_generation += 1

        if _util_fabricator is not None:
            destroy = getattr(_util_fabricator, "destroy", None)
            if callable(destroy):
                destroy()

        _util_fabricator = None
        _util_subscribers = 0
        _util_changed_handler_ids.clear()


def get_util_fabricator():
    """Get the stats fabricator, creating it on first access (thread-safe)."""
    global _util_fabricator, _util_polling_enabled
    with _fabricator_lock:
        if _util_fabricator is None:
            from fabric import Fabricator

            _util_polling_enabled = True
            _util_fabricator = Fabricator(poll_from=stats_poll, stream=True)
    return _util_fabricator


def connect_util_fabricator_changed(callback) -> int:
    """Connect to util fabricator changed signal with lifecycle tracking."""
    global _util_subscribers

    handler_id = get_util_fabricator().connect("changed", callback)
    _util_changed_handler_ids.add(handler_id)
    _util_subscribers += 1
    return handler_id


def disconnect_util_fabricator_changed(handler_id: int | None) -> None:
    """Disconnect a changed signal handler and stop poller when unused."""
    global _util_subscribers

    if handler_id is None:
        return

    fabricator = _util_fabricator
    if fabricator is not None:
        with contextlib.suppress(KeyError, AttributeError, TypeError):
            fabricator.disconnect(handler_id)

    if handler_id in _util_changed_handler_ids:
        _util_changed_handler_ids.discard(handler_id)
        _util_subscribers = max(0, _util_subscribers - 1)

    if _util_subscribers == 0:
        _stop_util_fabricator()


# Backward compatibility - lazy proxy for util_fabricator
class _LazyFabricator:
    """Proxy that creates the fabricator on first use."""

    def __getattr__(self, name):
        return getattr(get_util_fabricator(), name)

    def __setattr__(self, name, value):
        setattr(get_util_fabricator(), name, value)


util_fabricator = _LazyFabricator()


# One cursor per (display, name): hover events are hot and building a
# Gdk.Cursor per call is pure waste.
_cursors: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def named_cursor(display, cursor_name: str):
    """A cached ``Gdk.Cursor`` for *cursor_name*, or ``None`` without a display."""
    if display is None:
        return None
    cache = _cursors.setdefault(display, {})
    if cursor_name not in cache:
        cache[cursor_name] = Gdk.Cursor.new_from_name(display, cursor_name)
    return cache[cursor_name]


def set_cursor(widget, cursor_name: str) -> None:
    """Point *widget* at a named cursor; a no-op before it is realised.

    The window check comes first so an unrealised widget costs no cursor.
    """
    window = widget.get_window()
    if window is not None:
        window.set_cursor(named_cursor(widget.get_display(), cursor_name))


def setup_cursor_hover(
    widget, cursor_name: Literal["pointer", "crosshair", "grab"] = "pointer"
):
    bulk_connect(
        widget,
        {
            "enter-notify-event": lambda *_: set_cursor(widget, cursor_name),
            "leave-notify-event": lambda *_: set_cursor(widget, cursor_name),
        },
    )


## TODO: move to icon resolver
def get_notification_image_pixbuf(
    notification, size: int = NOTIFICATION_IMAGE_SIZE
) -> GdkPixbuf.Pixbuf | None:
    """Resolve a notification's image to a pixbuf, or ``None`` when unavailable.

    The ``image-path`` hint may be a file path or a themed icon name; Fabric's
    ``image_pixbuf`` only handles the former and raises on the latter.
    """
    if notification is None:
        return None

    # Prefer raw pixmap data when the sender provided it
    if getattr(notification, "image_pixmap", None):
        try:
            return IconResolver().scale_pixbuf_to_size(notification.image_pixmap, size)
        except Exception:
            return None

    image_file = getattr(notification, "image_file", None)
    if not image_file:
        return None

    if image_file.startswith("file://"):
        image_file = image_file[7:]

    if os.path.isfile(image_file):
        pixbuf = load_file_pixbuf(image_file)
        if pixbuf is None:
            return None
        return IconResolver().scale_pixbuf_to_size(pixbuf, size)

    # Not a file path - try resolving it as a themed icon name
    return IconResolver().get_text_icon_theme_icon(image_file, size - 5)


def resolve_notification_icon(
    notification,
    size: int = 25,
    default_icon: str = get_symbolic_icon("fallback.notification"),
):
    """Resolve a notification's app icon, falling back to the app id."""
    if notification is None:
        return None

    return IconResolver().resolve_icon(
        None,
        getattr(notification, "app_icon", None) or "",
        # Prefer a real app id: the cache is keyed on it, and a display name is
        # a different key space, so the same app ends up stored twice.
        getattr(notification, "app_id", None)
        or getattr(notification, "app_name", None)
        or "",
        size,
        default_icon=default_icon,
    )


def lazy_load_widget(widget_name: str, widgets_list):
    if widget_name in widgets_list:
        class_path = widgets_list[widget_name]
        module_name, class_name = class_path.rsplit(".", 1)
        module = importlib.import_module(module_name)
        widget_class = getattr(module, class_name)

        return widget_class
    else:
        raise KeyError(f"Widget {widget_name} not found in the dictionary.")


class DelayedRepeater:
    """Handle for :func:`invoke_repeater_after`.

    The wait and the repeat are separate GLib sources, so no single id names
    both; this keeps whichever one is live and stops the repeat from either
    state.
    """

    def __init__(self) -> None:
        self._delay_id = 0
        self._repeat_id = 0
        self._cancelled = False

    def cancel(self) -> None:
        """Stop the pending wait or the running repeat; safe to call twice."""
        self._cancelled = True
        context = GLib.MainContext.default()
        for source_id in (self._repeat_id, self._delay_id):
            if source_id and context.find_source_by_id(source_id) is not None:
                GLib.source_remove(source_id)
        self._delay_id = self._repeat_id = 0


def invoke_repeater_after(
    delay_ms: int,
    interval_ms: int,
    callback: Callable[..., bool],
    *args,
) -> DelayedRepeater:
    """Call *callback* once after *delay_ms*, then every *interval_ms*.

    Widgets arm their refresh repeaters while the bar is still building, so
    the first call lands inside the startup burst; this parks it past that.
    Returning ``False`` from *callback* ends the repeat, as with GLib itself.
    """
    if delay_ms < 0:
        raise ValueError(f"delay_ms must be >= 0, got {delay_ms}")
    if interval_ms <= 0:
        raise ValueError(f"interval_ms must be > 0, got {interval_ms}")

    handle = DelayedRepeater()

    def repeat() -> bool:
        if callback(*args):
            return True
        handle._repeat_id = 0
        return False

    def start() -> bool:
        handle._delay_id = 0
        if callback(*args) and not handle._cancelled:
            handle._repeat_id = GLib.timeout_add(interval_ms, repeat)
        return False

    handle._delay_id = GLib.timeout_add(delay_ms, start)
    return handle


def nerd_font_icon(icon: str, props=None, name="nerd-icon") -> Label:
    label_props = {
        "markup": str(icon),
        "name": name,
        "h_align": "center",
        "v_align": "center",
    }

    if props:
        label_props.update(props)

    return Label(**label_props)


def create_surface_from_widget(
    widget: Widget, color=(0, 0, 0, 0)
) -> cairo.ImageSurface:
    alloc = widget.get_allocation()
    surface = cairo.ImageSurface(cairo.Format.ARGB32, alloc.width, alloc.height)
    cr = cairo.Context(surface)
    cr.set_source_rgba(*color)
    cr.rectangle(0, 0, alloc.width, alloc.height)
    cr.fill()
    widget.draw(cr)
    return surface


def get_bar_graph(usage: Number | str) -> str:
    if isinstance(usage, str):
        usage = int(usage)

    if usage <= 10:
        return "▁"
    if usage <= 30:
        return "▂"
    if usage <= 40:
        return "▃"
    if usage <= 50:
        return "▄"
    if usage <= 60:
        return "▅"
    if usage <= 70:
        return "▆"
    if usage <= 80:
        return "▇"
    return "█"


def get_level_icon(level: Number, icons: list[str]) -> str | None:
    """Pick an icon from a low-to-high list for a 0-100 level."""
    if not icons:
        return None

    clamped = max(0.0, min(100.0, float(level)))
    index = min(len(icons) - 1, int(clamped / 100 * len(icons)))
    return icons[index]


def get_brightness_icon_name(level: int) -> dict[Literal["icon_text", "icon"], str]:
    if level <= 0:
        return {
            "icon_text": get_text_icon("brightness.off", "󰃞"),
            "icon": get_symbolic_icon("brightness.off"),
        }

    if level <= 32:
        return {
            "icon_text": get_text_icon("brightness.low", "󰃝"),
            "icon": get_symbolic_icon("brightness.low"),
        }
    if level <= 66:
        return {
            "icon_text": get_text_icon("brightness.medium", "󰃟"),
            "icon": get_symbolic_icon("brightness.medium"),
        }
    return {
        "icon_text": get_text_icon("brightness.high", "󰃠"),
        "icon": get_symbolic_icon("brightness.high"),
    }


def create_scale(
    name,
    marks=None,
    value=0,
    min_value: float = 0,
    max_value: float = 100,
    increments=(1, 1),
    curve=(0.34, 1.56, 0.64, 1.0),
    orientation="h",
    h_expand=True,
    h_align="center",
    style_classes="",
    duration=0.8,
    **kwargs,
):
    if marks is None:
        marks = (ScaleMark(value=i) for i in range(1, 100, 10))

    from shared.animated.scale import AnimatedScale

    return AnimatedScale(
        name=name,
        marks=marks,
        value=value,
        min_value=min_value,
        max_value=max_value,
        increments=increments,
        orientation=orientation,
        curve=curve,
        h_expand=h_expand,
        h_align=h_align,
        duration=duration,
        style_classes=style_classes,
        **kwargs,
    )


def get_audio_icon_name(
    volume: int,
    is_muted: bool,
    level_icons: list[str] | None = None,
    muted_icon: str | None = None,
) -> dict[Literal["icon_text", "icon"], str]:
    icons = level_icons or []

    def pick(index: int, fallback_level: str) -> str:
        if icons:
            return icons[min(index, len(icons) - 1)]
        return get_text_icon(f"volume.{fallback_level}")

    if is_muted or volume == 0:
        level = "muted"
        icon_text = muted_icon or get_text_icon("volume.muted")
    elif volume <= 32:
        level = "low"
        icon_text = pick(0, "low")
    elif volume <= 66:
        level = "medium"
        icon_text = pick(1, "medium")
    elif volume <= 100:
        level = "high"
        icon_text = pick(2, "high")
    else:
        level = "overamplified"
        icon_text = pick(3, "overamplified")

    return {
        "icon_text": icon_text,
        "icon": get_symbolic_icon(f"audio.volume.{level}"),
    }


def create_progress(
    value=0,
    start_angle=150,
    end_angle=390,
    child=None,
    size=(22, 20),
    line_width=2,
    name="circular-progress",
    **kwargs,
):
    from shared.animated.circularprogress import AnimatedCircularProgressBar

    return AnimatedCircularProgressBar(
        name=name,
        style_classes="stat-circle",
        line_style="round",
        line_width=line_width,
        start_angle=start_angle,
        end_angle=end_angle,
        child=child,
        size=size,
        value=value,
        **kwargs,
    )
