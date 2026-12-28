import contextlib
from collections.abc import Callable, Iterable
from string import Formatter
from typing import TYPE_CHECKING

from fabric.utils import GLib, Gtk, bulk_connect, remove_handler
from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.eventbox import EventBox
from fabric.widgets.label import Label
from fabric.widgets.revealer import Revealer
from fabric.widgets.wayland import WaylandWindow as Window
from fabric.widgets.widget import Widget
from loguru import logger

from services import style_service
from utils.functions import safe_disconnect
from utils.functions import source_is_alive as _source_is_alive
from utils.icons import get_text_icon
from utils.widget_colors import (
    build_widget_colors_css,
    get_widget_instance_selector,
    resolve_color_value,
    resolve_widget_instance_colors,
)

if TYPE_CHECKING:
    from utils.widget_utils import DelayedRepeater


def template_uses_field(template: str, field: str) -> bool:
    """Whether *template* contains *field* as a format placeholder."""
    try:
        return any(name == field for _, name, _, _ in Formatter().parse(template))
    except ValueError:
        return False


def format_panel_label(template: str, glyph: str = "", **fields: str) -> str:
    """Render a ``label_format`` template into one panel label's markup.

    *glyph* is the widget's live icon. It fills ``{icon}`` where the template
    places it and otherwise leads the label. Whitespace left behind by a field
    that rendered empty does not become a gap.
    """
    fields.setdefault("icon", glyph)
    try:
        markup = template.format(**fields)
    except (IndexError, KeyError):
        # An unknown field must not take the bar down with it.
        return " ".join(f"{glyph} {template}".split())
    if template_uses_field(template, "icon"):
        return " ".join(markup.split())
    return " ".join(f"{glyph} {markup}".split())


def set_widget_accessible_name(widget, name: str) -> None:
    """Make an interactive GTK3 widget keyboard-focusable with a stable name."""
    widget.set_can_focus(True)
    widget.set_name(name)


def set_widget_accessible_description(widget, description: str) -> None:
    """Expose meaningful text without requiring a native AT API wrapper."""
    widget.set_tooltip_text(description)


class TeardownMixin:
    """Track GLib timers and signal handlers so ``destroy`` can remove them.

    Cleanup hangs off the ``destroy`` *signal*, not a ``destroy()`` override:
    GTK destroys children from C, which never dispatches to a Python override.
    """

    def _ensure_teardown_hooked(self) -> None:
        """Connect ``_teardown`` to ``destroy`` once, on first tracked resource."""
        if hasattr(self, "_repeaters"):
            return
        self._repeaters = []
        self._handlers = []
        self._delayed_repeaters: list[DelayedRepeater] = []
        self._timeouts = {}
        self._ticks = {}
        self.connect("destroy", self._teardown)

    def _register_repeater(self, repeater_id: int) -> int:
        """Track *repeater_id* until it is removed or ends on its own.

        Sources that already fired are pruned here: a widget that re-arms on
        every keystroke would otherwise accumulate a dead id per keystroke.
        """
        self._ensure_teardown_hooked()
        self._repeaters = [r for r in self._repeaters if _source_is_alive(r)]
        self._repeaters.append(repeater_id)
        return repeater_id

    def _add_repeater(self, interval_ms: int, callback: Callable[..., bool], *args):
        """Arm a tracked repeater that untracks itself when it returns ``False``.

        Only a source this mixin created can be dropped on its own, which is why
        one-shot timers should be armed here rather than by handing in an id.
        """

        def fire() -> bool:
            if callback(*args):
                return True
            self._unregister_repeater(repeater_id)
            return False

        repeater_id = GLib.timeout_add(interval_ms, fire)
        return self._register_repeater(repeater_id)

    def _add_delayed_repeater(
        self,
        interval_ms: int,
        callback: Callable[..., bool],
        *args,
        delay_ms: int | None = None,
    ) -> "DelayedRepeater":
        """Arm a tracked repeater whose first tick waits out *delay_ms*.

        Imported here because every widget imports this module, and pulling in
        ``utils.config`` at import time would parse ``config.toml``.
        """
        from utils.widget_utils import STARTUP_DELAY_MS, invoke_repeater_after

        self._ensure_teardown_hooked()
        if delay_ms is None:
            delay_ms = STARTUP_DELAY_MS
        handle = invoke_repeater_after(delay_ms, interval_ms, callback, *args)
        self._delayed_repeaters.append(handle)
        return handle

    def _unregister_repeater(self, repeater_id: int) -> None:
        """Remove a repeater id from the tracked list after manual removal."""
        self._ensure_teardown_hooked()
        with contextlib.suppress(ValueError):
            self._repeaters.remove(repeater_id)

    def _register_handler(self, source, handler_id) -> int:
        self._ensure_teardown_hooked()
        self._handlers.append((source, handler_id))
        return handler_id

    def _unregister_handler(self, source, handler_id) -> None:
        """Forget a tracked handler after it has been disconnected by hand."""
        self._ensure_teardown_hooked()
        with contextlib.suppress(ValueError):
            self._handlers.remove((source, handler_id))

    def _register_handlers(self, source, signal_map: dict[str, Callable]) -> list[int]:
        """Tracked counterpart of ``bulk_connect``, so ids reach ``_teardown``."""
        return [
            self._register_handler(source, source.connect(signal, callback))
            for signal, callback in signal_map.items()
        ]

    def _has_timeout(self, key: str) -> bool:
        """True while a timer armed under *key* has not fired yet."""
        self._ensure_teardown_hooked()
        return key in self._timeouts

    def _has_tick(self, key: str) -> bool:
        """True while a frame-clock tick armed under *key* is still pending."""
        self._ensure_teardown_hooked()
        return key in self._ticks

    def _schedule_repeater(
        self,
        key: str,
        interval_ms: int,
        callback: Callable[[], bool],
    ) -> bool:
        """Arm a repeating timer under *key*; return whether it was armed.

        Keyed like :meth:`_schedule_timeout` but keeps firing until *callback*
        returns ``False``, at which point the key is freed.
        """
        self._ensure_teardown_hooked()
        if key in self._timeouts:
            return False

        def fire() -> bool:
            if callback():
                return True
            # Free the key before returning so a re-arm is not clobbered.
            self._timeouts.pop(key, None)
            return False

        self._timeouts[key] = GLib.timeout_add(interval_ms, fire)
        return True

    def _schedule_tick(self, widget, key: str, callback: Callable[..., bool]) -> bool:
        """Arm a frame-clock tick on *widget* under *key*.

        A tick self-throttles to the display's refresh rate and is only serviced
        while the widget is actually being drawn, unlike a fixed ``timeout_add``.
        """
        self._ensure_teardown_hooked()
        if key in self._ticks:
            return False
        self._ticks[key] = (widget, widget.add_tick_callback(callback))
        return True

    def _cancel_tick(self, key: str) -> None:
        """Cancel a tick armed by :meth:`_schedule_tick`, if one is pending."""
        self._ensure_teardown_hooked()
        entry = self._ticks.pop(key, None)
        if entry is not None:
            widget, tick_id = entry
            widget.remove_tick_callback(tick_id)

    def _schedule_timeout(
        self,
        key: str,
        delay_ms: int,
        callback: Callable[[], bool],
        *,
        replace: bool = False,
    ) -> bool:
        """Arm a one-shot timer under *key*; return whether it was armed.

        A pending timer for the same key survives unless ``replace=True``.
        """
        self._ensure_teardown_hooked()
        if key in self._timeouts and not replace:
            return False
        self._cancel_timeout(key)

        def fire() -> bool:
            # Drop the key before running so a re-arming callback is not clobbered.
            self._timeouts.pop(key, None)
            return callback()

        self._timeouts[key] = GLib.timeout_add(delay_ms, fire)
        return True

    def _cancel_timeout(self, key: str) -> None:
        """Cancel a timer armed by :meth:`_schedule_timeout`, if one is pending."""
        timeouts = getattr(self, "_timeouts", None)
        if timeouts and key in timeouts:
            remove_handler(timeouts.pop(key))

    def _teardown(self, *_):
        # ``destroy`` can be emitted before anything was tracked, so nothing
        # here may assume the stores exist.
        for handle in getattr(self, "_delayed_repeaters", ()):
            handle.cancel()
        for repeater_id in list(getattr(self, "_repeaters", ())):
            if repeater_id and _source_is_alive(repeater_id):
                remove_handler(repeater_id)
        for timeout_id in getattr(self, "_timeouts", {}).values():
            if timeout_id:
                remove_handler(timeout_id)
        for widget, tick_id in getattr(self, "_ticks", {}).values():
            widget.remove_tick_callback(tick_id)
        for source, handler_id in getattr(self, "_handlers", ()):
            safe_disconnect(source, handler_id)
        self._repeaters = []
        self._handlers = []
        self._delayed_repeaters = []
        self._timeouts = {}
        self._ticks = {}

    def toggle(self):
        """Toggle the visibility of this widget/window."""
        if self.is_visible():
            self.hide()
        else:
            self.show()


def tooltips_enabled() -> bool:
    """Read ``general.tooltips`` — the global kill switch for every tooltip.

    For hosts that are not a :class:`BaseWidget` and cache no copy of the flag.
    """
    # Deferred: importing utils.config parses config.toml and validates it.
    from utils.config import tsumiki_config

    return tsumiki_config.get("general", {}).get("tooltips", True)


class BaseWidget(Widget, TeardownMixin):
    """A base widget class that can be extended for custom widgets."""

    @staticmethod
    def _merge_style_classes(
        defaults: list[str],
        style_classes: str | Iterable[str] | None,
    ) -> list[str]:
        merged = list(defaults)
        if style_classes is None:
            return merged

        if isinstance(style_classes, str):
            merged.append(style_classes)
        else:
            merged.extend(style_classes)
        return merged

    def _init_widget_settings(self, widget_name: str) -> None:
        # Deferred: importing utils.config parses config.toml and validates it.
        from utils.config import tsumiki_config

        self.config: dict = tsumiki_config.get("widgets", {}).get(widget_name, {})
        self.general_config: dict = tsumiki_config.get("general", {})
        self.tooltips_enabled = self.general_config.get("tooltips", True)

    def _connect_hover_reveal(self) -> None:
        if not self.config.get("hover_reveal", True):
            return

        bulk_connect(
            self,
            {
                "enter-notify-event": self._toggle_revealer,
                "leave-notify-event": self._toggle_revealer,
            },
        )

    def toggle_css_class(self, class_name: str | Iterable[str], condition: bool):
        if condition:
            self.add_style_class(class_name)
        else:
            self.remove_style_class(class_name)

    def _toggle_revealer(self, *_):
        if hasattr(self, "revealer"):
            self.revealer.set_reveal_child(not self.revealer.get_reveal_child())

    def set_active_style(self, action: bool, *_) -> None:
        """Toggle the ``active`` class without dropping the widget's other classes."""
        self.toggle_css_class("active", bool(action))

    def _sync_hover_cursor(self, *_):
        """Point at a hand while prelit, and back to the default after.

        Goes through the guarded helper: the bare widget setter rebuilds a
        Gdk.Cursor per call and raises before the widget has a window.
        """
        from utils.widget_utils import set_cursor

        hovered = bool(self.get_state_flags() & Gtk.StateFlags.PRELIGHT)
        set_cursor(self, "pointer" if hovered else "default")

    def set_tooltip_if_enabled(self, text: str, default: bool = False) -> None:
        """Set tooltip text only when tooltips are enabled.

        *default* is the fallback when ``widgets.<name>.tooltip`` is absent.
        """
        if self.config.get("tooltip", default) and self.tooltips_enabled:
            self.set_tooltip_text(text)

    # ── Runtime per-instance color overrides ───────────────────

    def _setup_instance_color_overrides(
        self, widget_type: str | None = None, instance_id: str | None = None
    ) -> None:
        """Resolve and apply per-instance color overrides for this widget."""
        if widget_type is None:
            widget_type = getattr(self, "widget_type", None) or getattr(
                self, "name", None
            )
        if instance_id is None:
            instance_id = getattr(self, "widget_instance_id", None)
        if not widget_type:
            return

        if getattr(self, "_widget_colors_initialized", False):
            self._widget_color_type = widget_type
            self._widget_color_instance_id = instance_id
            self._refresh_instance_color_overrides()
            return

        self._widget_colors_initialized = True
        self._widget_color_type = widget_type
        self._widget_color_instance_id = instance_id
        self._widget_color_provider = None
        self._widget_color_handlers = []

        self._refresh_instance_color_overrides()

        try:
            for signal_name in ("theme_changed", "css_recompiled"):
                try:
                    handler_id = self._register_handler(
                        style_service,
                        style_service.connect(
                            signal_name,
                            lambda *_args, **_kwargs: (
                                self._refresh_instance_color_overrides()
                            ),
                        ),
                    )
                    self._widget_color_handlers.append((style_service, handler_id))
                except Exception as exc:
                    logger.warning(
                        f"[WidgetColors] Failed to connect "
                        f"{signal_name} for "
                        f"{widget_type}/{instance_id}: {exc}"
                    )
        except Exception as exc:
            logger.warning(
                f"[WidgetColors] Failed to set up theme listeners for "
                f"{widget_type}/{instance_id}: {exc}"
            )

        with contextlib.suppress(Exception):
            self.connect("destroy", self._cleanup_instance_color_overrides)

    def _refresh_instance_color_overrides(self, *_args) -> None:
        widget_type = getattr(self, "_widget_color_type", None) or getattr(
            self, "widget_type", None
        )
        instance_id = getattr(self, "_widget_color_instance_id", None)
        if not widget_type:
            return
        try:
            from services.style import style_service
            from utils.config import tsumiki_config

            styling = tsumiki_config.get("styling", {})
            if styling.get("bar", {}).get("monochrome", False):
                self._remove_instance_color_provider()
                return
            merged = resolve_widget_instance_colors(
                widget_type, instance_id, styling, warn=True
            )
            if not merged:
                self._remove_instance_color_provider()
                return

            theme_map = {}
            try:
                theme_map = style_service.get_theme_color_map() or {}
            except Exception as exc:
                logger.warning(
                    f"[WidgetColors] Failed to read theme map for "
                    f"{widget_type}/{instance_id}: {exc}"
                )
                theme_map = {}

            resolved = self._resolve_instance_colors_for_css(
                merged,
                theme_map,
                widget_type=widget_type,
                instance_id=instance_id,
            )
            if not resolved:
                self._remove_instance_color_provider()
                return

            selector = get_widget_instance_selector(
                widget_type,
                instance_id,
                widget_name=getattr(self, "name", None),
            )
            if not selector:
                return
            css = build_widget_colors_css(selector, resolved, theme_map=theme_map)
            if not css.strip():
                self._remove_instance_color_provider()
                return
            self._apply_instance_color_css(css)
        except Exception as exc:
            logger.warning(
                f"[WidgetColors] Failed to apply instance colors for "
                f"{widget_type}/{instance_id}: {exc}"
            )

    def _resolve_instance_colors_for_css(
        self,
        colors: dict,
        theme_map: dict[str, str],
        *,
        widget_type: str | None = None,
        instance_id: str | None = None,
    ) -> dict:
        """Resolve tokens to concrete values for runtime CSS providers."""
        result: dict = {}
        if not isinstance(colors, dict):
            return result
        base_ctx = {"widget_type": widget_type, "instance_id": instance_id}
        for field in ("background", "foreground"):
            if field in colors:
                resolved = resolve_color_value(
                    colors.get(field),
                    theme_map,
                    warn_context={**base_ctx, "field": field},
                )
                if resolved is not None:
                    result[field] = resolved
        for state in ("hover", "active"):
            state_val = colors.get(state)
            if not isinstance(state_val, dict):
                continue
            resolved_state = {}
            for field in ("background", "foreground"):
                if field in state_val:
                    resolved = resolve_color_value(
                        state_val.get(field),
                        theme_map,
                        warn_context={**base_ctx, "state": state, "field": field},
                    )
                    if resolved is not None:
                        resolved_state[field] = resolved
            if resolved_state:
                result[state] = resolved_state
        return result

    def _apply_instance_color_css(self, css: str) -> None:
        try:
            context = self.get_style_context()
        except Exception as exc:
            logger.warning(f"[WidgetColors] Failed to get style context: {exc}")
            return

        try:
            if getattr(self, "_widget_color_provider", None) is None:
                self._widget_color_provider = Gtk.CssProvider()
                # Higher than app stylesheet so per-instance overrides win.
                priority = getattr(Gtk, "STYLE_PROVIDER_PRIORITY_USER", 800)
                context.add_provider(self._widget_color_provider, priority)
            self._widget_color_provider.load_from_data(css.encode("utf-8"))
        except Exception as exc:
            logger.warning(f"[WidgetColors] Failed to load instance CSS: {exc}")

    def _remove_instance_color_provider(self) -> None:
        provider = getattr(self, "_widget_color_provider", None)
        if provider is None:
            return
        try:
            context = self.get_style_context()
            context.remove_provider(provider)
        except Exception:
            pass
        self._widget_color_provider = None

    def _cleanup_instance_color_overrides(self, *_args) -> None:
        self._remove_instance_color_provider()
        for source, handler_id in list(getattr(self, "_widget_color_handlers", [])):
            with contextlib.suppress(Exception):
                safe_disconnect(source, handler_id)
            if hasattr(self, "_handlers"):
                with contextlib.suppress(ValueError):
                    self._handlers.remove((source, handler_id))
        self._widget_color_handlers = []


class BaseWindow(Window, TeardownMixin):
    """A base window class that can be extended for custom windows."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)


class BoxWidget(Box, BaseWidget):
    """A container for box widgets."""

    def __init__(self, spacing=None, style_classes=None, **kwargs):
        super().__init__(
            spacing=4 if spacing is None else spacing,
            style_classes=self._merge_style_classes(["panel-box"], style_classes),
            **kwargs,
        )

        self._init_widget_settings(kwargs.get("name", "box"))


class EventBoxWidget(EventBox, BaseWidget):
    """A container for box widgets."""

    def __init__(self, **kwargs):
        super().__init__(
            style_classes="panel-eventbox",
            **kwargs,
        )

        self._init_widget_settings(kwargs.get("name", "eventbox"))
        self.container_box = Box(name="widget-container", style_classes="panel-box")
        self.add(
            self.container_box,
        )
        self._connect_hover_reveal()
        from utils.widget_utils import setup_cursor_hover

        setup_cursor_hover(self)


class ButtonWidget(Button, BaseWidget):
    """A container for button widgets. Only used for new widgets that are used on bar"""

    def __init__(self, **kwargs):
        super().__init__(
            style_classes="panel-button",
            **kwargs,
        )

        widget_name = kwargs.get("name", "button")
        self._init_widget_settings(widget_name)

        self.container_box = Box(style_classes="widget-container")
        self.add(self.container_box)
        self._connect_hover_reveal()

        self.connect("state-flags-changed", self._sync_hover_cursor)

        self._setup_instance_color_overrides(
            widget_type=getattr(self, "widget_type", widget_name),
            instance_id=getattr(self, "widget_instance_id", None),
        )

    def add_panel_content(
        self,
        icon: str | Widget | None,
        label: str | Widget | None = None,
        *,
        show_label: bool = True,
    ) -> None:
        """Fill the container box with the panel icon and an optional label.

        Either argument may be an already-built widget that updates its own text.
        A *None* icon leaves the label as the only panel content.
        """
        # Deferred: this module must import without the user's config.
        from utils.widget_utils import nerd_font_icon

        if icon is None:
            self.container_box.children = ()
        elif isinstance(icon, Widget):
            self.container_box.children = (icon,)
        else:
            self.container_box.children = (
                nerd_font_icon(icon=icon, props={"style_classes": ["panel-font-icon"]}),
            )

        if show_label and label is not None:
            self.container_box.add(
                label
                if isinstance(label, Widget)
                else Label(label=label, style_classes="panel-text")
            )

    def add_formatted_label(
        self,
        template: str,
        glyph: str = "",
        *,
        hover_reveal: bool = False,
        reveal_duration: int = 500,
        **fields: str,
    ) -> Label:
        """Add the single panel label that ``label_format`` drives.

        *glyph* is a live icon (bluetooth state, battery level) that leads the
        label; a fixed icon belongs in ``label_format`` itself. The
        ``panel-format`` class is what per-widget icon sizing keys off now.
        ``hover_reveal`` parks the label behind a revealer, which the widget's
        hover handlers (``_connect_hover_reveal``) open and close.
        """
        self.panel_label = Label(style_classes=["panel-text", "panel-format"])
        if hover_reveal:
            self.revealer = Revealer(
                child=self.panel_label,
                transition_duration=reveal_duration,
                transition_type="slide_right",
            )
            self.container_box.add(self.revealer)
        else:
            self.container_box.add(self.panel_label)
        self.refresh_formatted_label(glyph, **fields)
        return self.panel_label

    def refresh_formatted_label(self, glyph: str = "", **fields: str) -> None:
        """Re-render the panel label after the widget's state changed."""
        template = getattr(self, "label_format", "")
        self.panel_label.set_markup(format_panel_label(template, glyph, **fields))


class WidgetGroup(BoxWidget):
    """A group of widgets that can be managed and styled together."""

    def __init__(
        self,
        children=None,
        spacing=4,
        style_classes=None,
        hover_reveal=False,
        reveal_duration=500,
        revealer_icon=None,
        **kwargs,
    ):
        css_classes = self._merge_style_classes(["panel-module-group"], style_classes)

        self._hover_reveal = hover_reveal

        super().__init__(
            name="widget-group",
            spacing=spacing,
            style_classes=css_classes,
            orientation="h",
            **kwargs,
        )

        if hover_reveal:
            self._setup_hover_reveal(
                children, reveal_duration, revealer_icon or get_text_icon("ui.mouse")
            )
        elif children:
            for child in children:
                self.add(child)

    def _setup_hover_reveal(self, children, reveal_duration, icon_char):
        """Wrap children in a revealer and add a reveal icon."""
        self.revealer_icon = Label(
            name="widget-group-revealer-icon",
            label=icon_char,
            style_classes="panel-font-icon",
        )
        self.add(self.revealer_icon)

        children_box = Box(
            orientation="h",
            spacing=self._spacing,
            style_classes="panel-module-group-inner",
        )
        if children:
            for child in children:
                children_box.add(child)

        self.revealer = Revealer(
            child=children_box,
            transition_duration=reveal_duration,
            transition_type="slide_right",
            reveal_child=False,
        )
        self.add(self.revealer)

        bulk_connect(
            self,
            {
                "enter-notify-event": self._on_hover_enter_reveal,
                "leave-notify-event": self._on_hover_leave_reveal,
            },
        )

    def _on_hover_enter_reveal(self, *_):
        if not self._hover_reveal:
            return
        self.revealer.set_reveal_child(True)

    def _on_hover_leave_reveal(self, *_):
        if not self._hover_reveal:
            return
        self.revealer.set_reveal_child(False)

    @classmethod
    def from_config(cls, config, widgets_list, main_config=None):
        from utils.widget_factory import WidgetResolver

        resolver = WidgetResolver(widgets_list)
        context = {"config": main_config} if main_config else {}

        widgets = resolver.batch_resolve(config.get("widgets", []), context)

        return cls(
            children=widgets,
            spacing=config.get("spacing", 4),
            style_classes=config.get("style_classes", []),
            hover_reveal=config.get("hover_reveal", False),
            reveal_duration=config.get("reveal_duration", 500),
            revealer_icon=config.get("revealer_icon", None),
        )
