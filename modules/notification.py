import math
import os
import re
from typing import ClassVar

from fabric.notifications import (
    Notification,
    NotificationAction,
    Notifications,
)
from fabric.utils import (
    Gdk,
    GdkPixbuf,
    GLib,
    Gtk,
    bulk_connect,
    logger,
)
from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.eventbox import EventBox
from fabric.widgets.grid import Grid
from fabric.widgets.label import Label
from fabric.widgets.revealer import Revealer

import utils.constants as constants
import utils.functions as helpers
from services import notification_service
from shared.buttons import HoverButton
from shared.circle_image import CircularImage
from shared.notification_card import (
    app_icon,
    close_button,
    header,
    summary_label,
    timestamp_label,
)
from shared.widget_container import BaseWindow, TeardownMixin
from utils.colors import Colors
from utils.icon_resolver import IconResolver
from utils.icons import get_text_icon
from utils.pixbuf import load_file_pixbuf
from utils.widget_settings import BarConfig
from utils.widget_utils import (
    nerd_font_icon,
    set_cursor,
)

BAR_COLOR = (1.0, 0.36, 0.36)  # RGB for the progress bar color

# The progress bar is a 2px sliver, so a 60 Hz vsync tick bought nothing visible.
_EXPIRY_TIMER = "expiry"
_EXPIRY_INTERVAL_MS = 80  # ~12.5 Hz
_SWIPE_ANIMATION_TIMER = "swipe-animation"
_SWIPE_ANIMATION_INTERVAL_MS = 16  # ~60 Hz
_SWIPE_SCROLL_TIMER = "swipe-scroll-end"
_SWIPE_SCROLL_END_DELAY_MS = 150
# Adw.SwipeTracker overshoot and release heuristic constants (touch/mouse drag).
_SWIPE_OVERSHOOT_DISTANCE_MULTIPLIER = 0.1
_SWIPE_VELOCITY_THRESHOLD = 0.3  # pixels per millisecond
_SWIPE_DECELERATION = 0.998
_SWIPE_VELOCITY_CURVE_THRESHOLD = 2.0
_SWIPE_DECELERATION_PARABOLA_MULTIPLIER = 0.35
# Matches SwayNC's Adw.SpringParams(damping_ratio=1, mass=0.5, stiffness=500).
_SWIPE_SPRING_MASS = 0.5
_SWIPE_SPRING_STIFFNESS = 500.0
_SWIPE_SPRING_SETTLE_EPSILON = 0.001
_SWIPE_SPRING_VELOCITY_EPSILON = 0.01
_SWIPE_SPRING_MAX_SECONDS = 1.0
_NOTIFICATION_DEFAULTS = helpers.get_defaults("modules.notification", {})


class _SwipeViewport(Gtk.Fixed):
    """Fixed-size viewport that translates its child without reflowing it."""

    def __init__(self, width: int):
        super().__init__()
        self._width = width
        self.show()

    def do_get_preferred_width(self):
        return self._width, self._width

    def do_get_preferred_height(self):
        return self.do_get_preferred_height_for_width(self._width)

    def do_get_preferred_height_for_width(self, width):
        children = self.get_children()
        if not children:
            return 0, 0
        return children[0].get_preferred_height_for_width(self._width)


class NotificationPopup(BaseWindow):
    """A widget to grab and display notifications."""

    def __init__(self, widget_config: BarConfig, **kwargs):
        self._server = notification_service
        self._active_notifications: dict[int, NotificationRevealer] = {}

        self.widget_config = widget_config

        self.config = widget_config.get("modules", {}).get("notification", {})

        self.ignored_apps = helpers.unique_list(
            self.config.get("ignored", _NOTIFICATION_DEFAULTS["ignored"])
        )
        self._ignored_patterns = self._compile_ignored_patterns()
        # Per-app notification timestamps (monotonic ms) for throttling.
        self._throttle_history: dict[str, list[int]] = {}

        self.persist = self.config.get("persist", _NOTIFICATION_DEFAULTS["persist"])

        if self.config.get("play_sound", _NOTIFICATION_DEFAULTS["play_sound"]):
            self.sound_file = f"{constants.ASSETS_DIR}/sounds/{self.config.get('sound_file', _NOTIFICATION_DEFAULTS['sound_file'])}.mp3"  # noqa: E501

        self.notifications = Box(
            v_expand=True,
            h_expand=True,
            style="margin: 1px 0 1px 1px;",
            orientation="v",
            spacing=5,
        )
        self._server.connect("notification-added", self.on_new_notification)

        super().__init__(
            anchor=self.config.get("anchor", _NOTIFICATION_DEFAULTS["anchor"]),
            layer=self.config.get("layer", _NOTIFICATION_DEFAULTS["layer"]),
            all_visible=True,
            visible=True,
            exclusive=False,
            title="tsumiki-notifications",
            child=self.notifications,
            **kwargs,
        )

    def _unregister_notification(
        self,
        notification_id: int,
        revealer: "NotificationRevealer",
    ):
        if self._active_notifications.get(notification_id) is revealer:
            self._active_notifications.pop(notification_id, None)

    def _compile_ignored_patterns(self) -> list[re.Pattern]:
        """Compile ``ignored`` entries as regexes, falling back to literals."""
        patterns = []
        for entry in self.ignored_apps:
            try:
                patterns.append(re.compile(entry, re.IGNORECASE))
            except re.error:
                logger.warning(
                    f"[Notification] Invalid regex in ignored: "
                    f"{entry!r}, "
                    "matching it literally"
                )
                patterns.append(re.compile(re.escape(entry), re.IGNORECASE))
        return patterns

    def _is_ignored(self, app_name: str) -> bool:
        """Match an app name against the ignore list, case-insensitively."""
        if not app_name:
            return False
        return any(pattern.search(app_name) for pattern in self._ignored_patterns)

    def _throttle_config(self) -> dict:
        """Return the notification throttle config block."""
        return self.config.get(
            "throttle", _NOTIFICATION_DEFAULTS.get("throttle", {})
        )

    def _is_throttled(self, app_name: str) -> bool:
        """Return True when an app exceeded its notification rate limit."""
        cfg = self._throttle_config()
        if not isinstance(cfg, dict) or not cfg.get("enabled", False):
            return False

        app_name = app_name or ""
        per_app = cfg.get("per_app", {})
        if not isinstance(per_app, dict):
            per_app = {}
        app_cfg = per_app.get(app_name, {})
        if not isinstance(app_cfg, dict):
            app_cfg = {}

        try:
            window_ms = int(app_cfg.get("window_ms", cfg.get("window_ms", 60000)))
            max_count = int(app_cfg.get("max_count", cfg.get("max_count", 20)))
        except (TypeError, ValueError):
            return False

        if window_ms <= 0 or max_count <= 0:
            return False

        now_ms = GLib.get_monotonic_time() // 1000
        cutoff = now_ms - window_ms
        timestamps = [
            ts for ts in self._throttle_history.get(app_name, []) if ts > cutoff
        ]

        if len(timestamps) >= max_count:
            self._throttle_history[app_name] = timestamps
            return True

        timestamps.append(now_ms)
        self._throttle_history[app_name] = timestamps
        return False

    def on_new_notification(self, fabric_notification: Notifications, id):
        notification = fabric_notification.get_notification_from_id(id)

        # SwayNC resolves the replacement target from either ``replaces_id`` or
        # a synchronous hint; both must land on the existing card and history.
        history_target = self._server.replacement_target_id(notification)
        target_id = history_target
        # With persistence off the service cannot resolve a history entry, but
        # the daemon still reuses the id, so the card is keyed by it.
        if target_id is None and id in self._active_notifications:
            target_id = id

        # SwayNC parity: a hidden replacement still drops the stale revealer and
        # keeps the control-centre entry current.
        if self._server.dont_disturb or self._is_ignored(notification.app_name):
            if target_id is not None:
                self._discard_active_notification(target_id)
            if history_target is not None:
                self._persist_notification(notification)
            return

        # Throttle noisy apps: suppress new popups, but keep replacements flowing.
        if target_id is None and self._is_throttled(notification.app_name):
            logger.debug(
                f"[Notification] Throttled notification from {notification.app_name}"
            )
            return

        old_box = None
        if target_id is not None:
            # The daemon reuses replaced ids, so only drop an entry that belongs
            # to a different (evicted) notification.
            if target_id != id:
                self._server.drop_registry_entry(target_id)
            old_box = self._active_notifications.pop(target_id, None)

        if old_box is not None:
            old_box.replace_notification(notification)
            # Re-register under the new id so cleanup targets the right key.
            if hasattr(old_box, "_destroy_handler_id"):
                old_box.disconnect(old_box._destroy_handler_id)
            old_box._destroy_handler_id = old_box.connect(
                "destroy",
                lambda *_: self._unregister_notification(id, old_box),
            )
            self._active_notifications[id] = old_box
        else:
            new_box = NotificationRevealer(self.config, notification)
            self.notifications.add(new_box)
            new_box.set_reveal_child(True)
            self._active_notifications[id] = new_box
            new_box._destroy_handler_id = new_box.connect(
                "destroy", lambda *_: self._unregister_notification(id, new_box)
            )

        logger.debug(
            f"[Notification] New notification from "
            f"{Colors.OKGREEN}{notification.app_name}"
        )

        self._persist_notification(notification)

        # A replacement refreshes an existing card; replaying the sound for
        # every progress tick would be noise (SwayNC only chimes on new ones).
        if target_id is None and self.config.get(
            "play_sound", _NOTIFICATION_DEFAULTS["play_sound"]
        ):
            helpers.play_sound(self.sound_file)

    def _discard_active_notification(self, notification_id: int):
        """Drop a live revealer without touching persisted history."""
        old_box = self._active_notifications.pop(notification_id, None)
        if old_box is not None:
            old_box.notification_box.stop_timeout()
            old_box.destroy()

    def _persist_notification(self, notification: Notification):
        """Store a notification in history when the persist rules allow it.

        Replacement notifications reach this too: the history entry must be
        refreshed even though the card was updated in place.
        """
        if not self.persist.get(
            "enabled", _NOTIFICATION_DEFAULTS["persist"]["enabled"]
        ):
            return
        if notification.urgency == 0 and not self.persist.get(
            "low", _NOTIFICATION_DEFAULTS["persist"]["low"]
        ):
            return
        if notification.urgency == 1 and not self.persist.get(
            "normal", _NOTIFICATION_DEFAULTS["persist"]["normal"]
        ):
            return
        if notification.urgency == 2 and not self.persist.get(
            "critical", _NOTIFICATION_DEFAULTS["persist"]["critical"]
        ):
            return

        self._server.cache_notification(
            self.widget_config,
            notification,
            self.persist.get(
                "max_count", _NOTIFICATION_DEFAULTS["persist"]["max_count"]
            ),
        )


class NotificationWidget(EventBox, TeardownMixin):
    """A widget to display a notification with swipe-to-dismiss support."""

    def __init__(
        self,
        config: dict,
        notification: Notification,
        **kwargs,
    ):
        super().__init__(
            size=(constants.NOTIFICATION_WIDTH, -1),
            name="notification-eventbox",
            **kwargs,
        )

        self.config = config
        self._notification = notification
        self._icon_size = min(
            64,
            max(
                8,
                int(self.config.get("icon_size", _NOTIFICATION_DEFAULTS["icon_size"])),
            ),
        )
        self._time_remaining = 0
        self._last_tick_time = 0

        self._drag_start_x: float | None = None
        self._drag_start_y: float | None = None
        self._drag_start_progress = 0.0
        self._is_dragging = False
        self._dismiss_button: int | None = None
        self._swipe_progress = 0.0
        self._swipe_width = float(constants.NOTIFICATION_WIDTH)
        self._swipe_direction = self._swipe_direction_for_anchor(
            self.config.get("anchor", _NOTIFICATION_DEFAULTS["anchor"])
        )
        self._swipe_dismissing = False
        self._drag_velocity = 0.0
        self._last_motion_x = 0.0
        self._last_motion_time = 0
        self._scroll_active = False
        self._scroll_velocity = 0.0
        self._scroll_last_time = 0
        self._animation_start = 0.0
        self._animation_target = 0.0
        self._animation_velocity = 0.0
        self._animation_start_time = 0

        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.TOUCH_MASK
            | Gdk.EventMask.SMOOTH_SCROLL_MASK
        )

        self.progress_timeout = Gtk.DrawingArea(
            visible=True,
            name="notification-progress-timeout",
        )
        self.progress_timeout.set_size_request(-1, 2)
        self.progress_timeout.connect("draw", self._draw_progress)

        self.notification_box = Box(
            name="notification",
            orientation="v",
        )
        self.notification_box.set_size_request(constants.NOTIFICATION_WIDTH, -1)

        if notification.urgency == 2:
            self.notification_box.add_style_class("critical")

        self._wire_events()

        # Strip inline <img src=...>; first source renders absent an image hint.
        body_text, body_image_src = helpers.extract_body_image(
            self._notification.body or ""
        )
        max_collapsed_lines = self.config.get(
            "max_lines", _NOTIFICATION_DEFAULTS["max_lines"]
        )
        max_expanded_lines = self.config.get(
            "max_expanded_lines", _NOTIFICATION_DEFAULTS["max_expanded_lines"]
        )
        is_long_content = (
            body_text.count("\n") + 1 > max_collapsed_lines or len(body_text) > 150
        )

        header = self._build_header(
            notification, is_long_content, max_collapsed_lines, max_expanded_lines
        )
        body = self._build_body(
            body_text,
            body_image_src,
            is_long_content,
            max_collapsed_lines,
        )
        self.actions_container_grid = self._build_actions(notification, body_text)

        self.notification_box.children = (
            self.progress_timeout,
            header,
            body,
            self.actions_container_grid,
        )
        self._swipe_viewport = _SwipeViewport(constants.NOTIFICATION_WIDTH)
        self._swipe_viewport.put(self.notification_box, 0, 0)
        self.add(self._swipe_viewport)

        # Stops the countdown on every close path; TeardownMixin owns the link.
        self._register_handlers(
            self._notification,
            {"closed": lambda *_: self.stop_timeout()},
        )

    def _wire_events(self):
        """Connect all input event handlers."""
        bulk_connect(
            self,
            {
                "button-press-event": self.on_button_press,
                "button-release-event": self._on_button_release,
                "motion-notify-event": self._on_motion_notify,
                "touch-event": self._on_touch_event,
                "scroll-event": self._on_scroll_event,
                "enter-notify-event": self.on_hover,
                "leave-notify-event": self.on_unhover,
            },
        )

    def _draw_progress(self, widget, cr):
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()

        elapsed = self.get_timeout() - self._time_remaining
        frac = (
            max(0.0, 1.0 - (elapsed / self.get_timeout()))
            if self.get_timeout()
            else 1.0
        )

        bar_width = width * frac
        x = (width - bar_width) / 2  # shrinks inward from both edges toward center

        r, g, b = BAR_COLOR
        cr.set_source_rgb(r, g, b)
        cr.rectangle(x, 0, bar_width, height)
        cr.fill()
        return False

    def _build_header(
        self,
        notification: Notification,
        is_long_content: bool,
        max_collapsed_lines: int,
        max_expanded_lines: int,
    ) -> Box:
        """Build notification header: icon, summary, optional expand, close."""
        trailing = []

        if self.config.get("show_timestamp", _NOTIFICATION_DEFAULTS["show_timestamp"]):
            trailing.append(
                timestamp_label(
                    helpers.format_notification_timestamp(
                        self._notification.time,
                        self.config.get(
                            "timestamp_format",
                            _NOTIFICATION_DEFAULTS.get("timestamp_format", "relative"),
                        ),
                    )
                )
            )

        self.expand_button = None
        if is_long_content:
            self._is_expanded = False
            self.expand_button = Button(
                style_classes="expand-button",
                child=nerd_font_icon(
                    icon=get_text_icon("chevron.down"),
                    props={"style_classes": ["panel-font-icon", "expand-icon"]},
                ),
                on_clicked=lambda *_: self._toggle_expand(
                    max_collapsed_lines, max_expanded_lines
                ),
            )
            trailing.append(self.expand_button)

        self.close_button = close_button(
            self.on_close_button_clicked,
            tooltip_text="Dismiss notification",
        )
        self.close_button.set_opacity(0.0)
        self.close_button.set_sensitive(False)
        trailing.append(self.close_button)

        return header(
            leading=[
                app_icon(notification, size=self._icon_size),
                summary_label(
                    helpers.parse_markup(
                        self._notification.summary or notification.app_name,
                    ),
                ),
            ],
            trailing=trailing,
        )

    def _build_body(
        self,
        body_text: str,
        body_image_src: str | None,
        is_long_content: bool,
        max_collapsed_lines: int,
    ) -> Box:
        """Build notification body: optional image and expandable text label."""
        body_container = Box(
            spacing=4,
            orientation="h",
            style_classes="notification-body",
            v_align="start",
            h_align="start",
        )

        image_pixbuf = IconResolver().get_notification_image_pixbuf(self._notification)
        if image_pixbuf is None and body_image_src:
            image_pixbuf = self._load_body_image_pixbuf(body_image_src)

        if image_pixbuf is not None:
            body_container.add(
                CircularImage(
                    pixbuf=image_pixbuf,
                    size=constants.NOTIFICATION_IMAGE_SIZE,
                ),
            )

        if is_long_content:
            self.body_label = Label(
                markup=helpers.parse_markup(body_text),
                v_align="start",
                h_align="start",
                style_classes="body",
                line_wrap="word-char",
                max_chars_width=38,
            )
            self.body_label.set_lines(max_collapsed_lines)
            self.body_label.set_ellipsize(3)  # PANGO_ELLIPSIZE_END
            body_container.add(self.body_label)
        else:
            body_container.add(
                Label(
                    markup=helpers.parse_markup(body_text),
                    v_align="start",
                    h_align="start",
                    style_classes="body",
                    line_wrap="word-char",
                    max_chars_width=38,
                ),
            )

        return body_container

    def _load_body_image_pixbuf(self, src: str) -> GdkPixbuf.Pixbuf | None:
        """Resolve an inline ``<img src=...>`` body image to a pixbuf or None."""
        path = helpers.expand_env(src)
        path = path.removeprefix("file://")
        if not path or not os.path.exists(path):
            return None
        size = constants.NOTIFICATION_IMAGE_SIZE
        # Only let GdkPixbuf shrink; the header gives real dimensions cheaply.
        info = GdkPixbuf.Pixbuf.get_file_info(path)
        if info.width >= size and info.height >= size:
            pixbuf = load_file_pixbuf(path, size, size)
        else:
            pixbuf = load_file_pixbuf(path)
        if pixbuf is None:
            logger.warning(f"[Notification] Failed to load body image: {src}")
        return pixbuf

    def _build_actions(self, notification: Notification, body_text: str) -> Grid:
        """Build the actions grid; prepend COPY for a 2FA code in the body."""
        max_actions = self.config.get(
            "max_actions", _NOTIFICATION_DEFAULTS["max_actions"]
        )
        actions = notification.actions[:max_actions]

        copy_code = None
        if self.config.get(
            "copy_code_action", _NOTIFICATION_DEFAULTS["copy_code_action"]
        ):
            copy_code = helpers.extract_one_time_code(body_text)

        copy_offset = 1 if copy_code else 0
        total_actions = len(actions) + copy_offset
        buttons: list[Button] = [
            ActionButton(action, i + copy_offset, total_actions)
            for i, action in enumerate(actions)
        ]
        if copy_code:
            buttons.insert(0, CopyCodeButton(copy_code, 0, total_actions, notification))

        grid = Grid(
            orientation="h",
            name="notification-action-box",
            h_expand=True,
            row_homogeneous=True,
            column_spacing=4,
        )
        grid.attach_flow(buttons, max_actions)
        return grid

    def _toggle_expand(self, collapsed_lines: int, expanded_lines: int):
        """Toggle between collapsed and expanded body text."""
        self._is_expanded = not self._is_expanded
        if self._is_expanded:
            self.body_label.set_lines(expanded_lines)
            self.expand_button.get_child().set_label(get_text_icon("chevron.up"))
        else:
            self.body_label.set_lines(collapsed_lines)
            self.expand_button.get_child().set_label(get_text_icon("chevron.down"))

    def on_close_button_clicked(self, *_):
        self._notification.close("dismissed-by-user")
        self.stop_timeout()

    def start_timeout(self):
        """Arm the expiry countdown, unless auto-dismiss is turned off.

        Guarded here rather than at the call sites so a notification swapped in
        while the flag is off cannot inherit a running countdown.
        """
        self.stop_timeout()
        if not self.config.get("auto_dismiss", _NOTIFICATION_DEFAULTS["auto_dismiss"]):
            return
        timeout = self.get_timeout()
        if timeout <= 0:
            return
        self._time_remaining = timeout
        self._last_tick_time = GLib.get_monotonic_time()
        self._schedule_repeater(_EXPIRY_TIMER, _EXPIRY_INTERVAL_MS, self._tick)

    def _tick(self) -> bool:
        """Advance the countdown; returns False once the notification expires."""
        now = GLib.get_monotonic_time()
        elapsed_ms = (now - self._last_tick_time) / 1000
        self._last_tick_time = now
        self._time_remaining = max(0, self._time_remaining - elapsed_ms)

        self.progress_timeout.queue_draw()

        if self._time_remaining <= 0:
            self.close_notification()
            return False

        return True

    def stop_timeout(self):
        self._cancel_timeout(_EXPIRY_TIMER)

    def close_notification(self):
        self._notification.close("expired")
        self.stop_timeout()
        return False

    @staticmethod
    def _swipe_direction_for_anchor(anchor: str) -> int:
        """Match SwayNC: cards anchored left swipe left, all others right."""
        return -1 if str(anchor).strip().lower().endswith("left") else 1

    def _adjust_for_overshoot(self, amount: float) -> float:
        """Match Adw.SwipeTracker's rubber-band overshoot curve."""
        distance = self._swipe_width * _SWIPE_OVERSHOOT_DISTANCE_MULTIPLIER
        if distance <= 0:
            return 0.0
        return (1.0 - 1.0 / (1.0 + amount * distance)) / distance

    def _progress_from_dx(self, dx: float) -> float:
        """Convert cursor travel to signed swipe progress along the allowed side."""
        directional = (dx * self._swipe_direction) / self._swipe_width
        if directional < 0.0:
            directional = -self._adjust_for_overshoot(-directional)
        elif directional > 1.0:
            directional = 1.0 + self._adjust_for_overshoot(directional - 1.0)
        return directional * self._swipe_direction

    def _set_swipe_progress(self, progress: float):
        """Translate and fade the card without changing its width/height."""
        self._swipe_progress = progress
        x = round(progress * self._swipe_width)
        self._swipe_viewport.move(self.notification_box, x, 0)
        self.notification_box.set_opacity(max(0.0, 1.0 - abs(progress)))

    @staticmethod
    def _closest_snap_point(points: list[float], pos: float) -> float:
        return min(points, key=lambda point: abs(point - pos))

    @staticmethod
    def _next_snap_point(points: list[float], pos: float) -> float:
        for point in points:
            if math.isclose(point, pos, rel_tol=0.0, abs_tol=1e-12) or point > pos:
                return point
        return points[-1]

    @staticmethod
    def _previous_snap_point(points: list[float], pos: float) -> float:
        for point in reversed(points):
            if math.isclose(point, pos, rel_tol=0.0, abs_tol=1e-12) or point < pos:
                return point
        return points[0]

    def _release_target(self, velocity_px_ms: float) -> float:
        """Match Adw.SwipeTracker's velocity/position snap heuristic."""
        points = sorted((0.0, float(self._swipe_direction)))
        lower, upper = points[0], points[-1]
        progress = self._swipe_progress
        if abs(velocity_px_ms) < _SWIPE_VELOCITY_THRESHOLD:
            target = self._closest_snap_point(points, progress)
            return min(upper, max(lower, target))

        decel = _SWIPE_DECELERATION
        slope = decel / (1.0 - decel) / 1000.0
        if abs(velocity_px_ms) > _SWIPE_VELOCITY_CURVE_THRESHOLD:
            c = slope / 2.0 / _SWIPE_DECELERATION_PARABOLA_MULTIPLIER
            x = abs(velocity_px_ms) - _SWIPE_VELOCITY_CURVE_THRESHOLD + c
            projected = (
                _SWIPE_DECELERATION_PARABOLA_MULTIPLIER * x * x
                - _SWIPE_DECELERATION_PARABOLA_MULTIPLIER * c * c
                + slope * _SWIPE_VELOCITY_CURVE_THRESHOLD
            )
        else:
            projected = abs(velocity_px_ms) * slope
        sign = 1.0 if velocity_px_ms > 0 else -1.0
        pos = min(upper, max(lower, projected * sign + progress))

        initial = self._closest_snap_point(points, self._drag_start_progress)
        prev = self._previous_snap_point(points, pos)
        nxt = self._next_snap_point(points, pos)
        if (prev if velocity_px_ms > 0 else nxt) == initial:
            return nxt if velocity_px_ms > 0 else prev
        return self._closest_snap_point(points, pos)

    def _begin_drag(self, x: float, y: float):
        if self._swipe_dismissing:
            return False
        self._cancel_timeout(_SWIPE_ANIMATION_TIMER)
        self._cancel_timeout(_SWIPE_SCROLL_TIMER)
        self._scroll_active = False
        self._drag_start_x = x - self._swipe_progress * self._swipe_width
        self._drag_start_y = y
        self._drag_start_progress = self._swipe_progress
        self._is_dragging = False
        self._drag_velocity = 0.0
        self._last_motion_x = x
        self._last_motion_time = GLib.get_monotonic_time()
        return True

    def on_button_press(self, widget, event):
        """Handle button press - start drag tracking for swipe gestures."""
        if event.button == 1:
            return self._begin_drag(event.x, event.y)
        self._dismiss_button = event.button
        return True

    def _update_drag(self, x: float, y: float, widget) -> bool:
        if self._drag_start_x is None:
            return False

        dx = x - self._drag_start_x
        dy = y - self._drag_start_y

        if not self._is_dragging:
            if abs(dx) <= 10 or abs(dx) <= abs(dy):
                return True
            if dx * self._swipe_direction <= 0:
                return True
            self._is_dragging = True
            self.pause_timeout()

        now = GLib.get_monotonic_time()
        dt = (now - self._last_motion_time) / 1_000_000
        if dt > 0:
            instant = (x - self._last_motion_x) / dt
            self._drag_velocity = 0.65 * instant + 0.35 * self._drag_velocity
        self._last_motion_x = x
        self._last_motion_time = now

        alloc = widget.get_allocation()
        if alloc.width > 0:
            self._swipe_width = float(alloc.width)
        self._set_swipe_progress(self._progress_from_dx(dx))
        return True

    def _on_motion_notify(self, widget, event):
        """Handle mouse motion for swipe gesture."""
        return self._update_drag(event.x, event.y, widget)

    def _end_drag(self):
        if self._drag_start_x is None:
            return False

        was_dragging = self._is_dragging
        self._drag_start_x = None
        self._drag_start_y = None
        self._is_dragging = False

        if not was_dragging:
            if self._swipe_progress != 0.0:
                self._start_swipe_animation(0.0)
            return True

        now = GLib.get_monotonic_time()
        if now - self._last_motion_time > 150_000:
            self._drag_velocity = 0.0
        velocity_px_ms = self._drag_velocity / 1000.0
        target = self._release_target(velocity_px_ms)
        self._start_swipe_animation(target, velocity_px_ms)
        self._drag_velocity = 0.0
        return True

    def _on_button_release(self, widget, event):
        """Handle button release - settle or dismiss the swipe gesture."""
        if self._dismiss_button is not None:
            button = self._dismiss_button
            self._dismiss_button = None
            if event.button == button:
                self._notification.close("dismissed-by-user")
                self.stop_timeout()
            return True
        return self._end_drag()

    def _on_touch_event(self, widget, event):
        """Handle touch swipe gestures (single-finger)."""
        etype = event.type
        if etype == Gdk.EventType.TOUCH_BEGIN:
            return self._begin_drag(event.x, event.y)
        if etype == Gdk.EventType.TOUCH_UPDATE:
            return self._update_drag(event.x, event.y, widget)
        if etype in (Gdk.EventType.TOUCH_END, Gdk.EventType.TOUCH_CANCEL):
            if etype == Gdk.EventType.TOUCH_CANCEL:
                self._drag_start_x = None
                self._drag_start_y = None
                self._is_dragging = False
                self._start_swipe_animation(0.0)
                return True
            return self._end_drag()
        return False

    def _on_scroll_event(self, widget, event):
        """Handle touchpad smooth-scroll swipes."""
        if self._drag_start_x is not None or self._swipe_dismissing:
            return False
        if event.direction != Gdk.ScrollDirection.SMOOTH:
            return False
        device = event.get_source_device()
        if device is not None:
            source = device.get_source()
            if source != Gdk.InputSource.TOUCHPAD:
                return False

        _ok, dx, dy = event.get_scroll_deltas()
        if abs(dx) <= abs(dy) or dx == 0:
            return False
        # Smooth scroll delta -> swipe progress (touchpad).
        delta = dx * (self._swipe_width / 320.0)

        now = GLib.get_monotonic_time()
        dt = (now - self._scroll_last_time) / 1_000_000 if self._scroll_last_time else 0
        if not self._scroll_active:
            if delta * self._swipe_direction <= 0 and self._swipe_progress == 0.0:
                return False
            self._scroll_active = True
            self.pause_timeout()
            self._cancel_timeout(_SWIPE_ANIMATION_TIMER)
            self._drag_start_progress = self._swipe_progress
        if dt > 0:
            instant = delta / dt
            self._scroll_velocity = 0.65 * instant + 0.35 * self._scroll_velocity
        self._scroll_last_time = now

        alloc = widget.get_allocation()
        if alloc.width > 0:
            self._swipe_width = float(alloc.width)
        new_progress = self._progress_from_dx(
            self._swipe_progress * self._swipe_width + delta
        )
        self._set_swipe_progress(new_progress)
        self._schedule_timeout(
            _SWIPE_SCROLL_TIMER,
            _SWIPE_SCROLL_END_DELAY_MS,
            self._finish_scroll_swipe,
        )
        return True

    def _finish_scroll_swipe(self) -> bool:
        if not self._scroll_active:
            return False
        self._scroll_active = False
        now = GLib.get_monotonic_time()
        if now - self._scroll_last_time > 200_000:
            self._scroll_velocity = 0.0
        velocity_px_ms = self._scroll_velocity / 1000.0
        target = self._release_target(velocity_px_ms)
        self._start_swipe_animation(target, velocity_px_ms)
        self._scroll_velocity = 0.0
        return False

    def _start_swipe_animation(self, target: float, initial_velocity: float = 0.0):
        """Start a critically damped spring toward a snap point."""
        self._cancel_timeout(_SWIPE_ANIMATION_TIMER)
        self._swipe_dismissing = abs(target) > 0
        self._animation_start = self._swipe_progress
        self._animation_target = target
        self._animation_velocity = initial_velocity
        self._animation_start_time = GLib.get_monotonic_time()
        self._schedule_repeater(
            _SWIPE_ANIMATION_TIMER,
            _SWIPE_ANIMATION_INTERVAL_MS,
            self._step_swipe_animation,
        )

    def _spring_state(self, elapsed: float) -> tuple[float, float]:
        """Return progress and velocity for the critically damped spring."""
        omega = math.sqrt(_SWIPE_SPRING_STIFFNESS / _SWIPE_SPRING_MASS)
        displacement = self._animation_start - self._animation_target
        b = self._animation_velocity + omega * displacement
        decay = math.exp(-omega * elapsed)
        progress = self._animation_target + (displacement + b * elapsed) * decay
        velocity = (b - omega * (displacement + b * elapsed)) * decay
        return progress, velocity

    def _step_swipe_animation(self) -> bool:
        elapsed = (GLib.get_monotonic_time() - self._animation_start_time) / 1_000_000
        raw_progress, velocity = self._spring_state(elapsed)
        low, high = sorted((self._animation_start, self._animation_target))
        self._set_swipe_progress(min(high, max(low, raw_progress)))

        settled = (
            abs(raw_progress - self._animation_target) <= _SWIPE_SPRING_SETTLE_EPSILON
            and abs(velocity) <= _SWIPE_SPRING_VELOCITY_EPSILON
        )
        if not settled and elapsed < _SWIPE_SPRING_MAX_SECONDS:
            return True

        self._set_swipe_progress(self._animation_target)
        if self._animation_target == 0.0:
            self._swipe_dismissing = False
            self.resume_timeout()
        else:
            self.stop_timeout()
            self._notification.close("dismissed-by-user")
        return False

    def _reset_swipe_position(self):
        """Reset the notification position after an incomplete swipe."""
        self._swipe_dismissing = False
        self._set_swipe_progress(0.0)
        self.resume_timeout()

    _DEFAULT_TIMEOUTS: ClassVar[dict[int, int]] = {0: 5000, 1: 10000, 2: 0}

    def get_timeout(self) -> int:
        if (
            self.config.get("respect_expire", _NOTIFICATION_DEFAULTS["respect_expire"])
            and self._notification.timeout != -1
        ):
            return self._notification.timeout

        timeout_config = self.config.get("timeout", _NOTIFICATION_DEFAULTS["timeout"])
        if isinstance(timeout_config, dict):
            urgency = self._notification.urgency
            if urgency == 0:
                return timeout_config.get("low", self._DEFAULT_TIMEOUTS[0])
            if urgency == 1:
                return timeout_config.get("normal", self._DEFAULT_TIMEOUTS[1])
            if urgency == 2:
                return timeout_config.get("critical", self._DEFAULT_TIMEOUTS[2])

        # Fallback when timeout config is missing or not a dict
        return self._DEFAULT_TIMEOUTS.get(
            self._notification.urgency, self._DEFAULT_TIMEOUTS[1]
        )

    def pause_timeout(self):
        self.stop_timeout()

    def resume_timeout(self):
        """Resume the countdown from where it left off after a pause."""
        if self._has_timeout(_EXPIRY_TIMER):
            return
        if self._time_remaining <= 0:
            return
        self._last_tick_time = GLib.get_monotonic_time()
        self._schedule_repeater(_EXPIRY_TIMER, _EXPIRY_INTERVAL_MS, self._tick)

    def on_hover(self, *_):
        self.pause_timeout()
        set_cursor(self, "hand2")
        if hasattr(self, "close_button"):
            self.close_button.set_opacity(1.0)
            self.close_button.set_sensitive(True)

        if self.config.get(
            "dismiss_on_hover", _NOTIFICATION_DEFAULTS["dismiss_on_hover"]
        ):
            self.close_notification()

    def on_unhover(self, *_):
        self.resume_timeout()
        set_cursor(self, "arrow")
        if hasattr(self, "close_button"):
            self.close_button.set_opacity(0.0)
            self.close_button.set_sensitive(False)


class NotificationRevealer(Revealer, TeardownMixin):
    """A widget to reveal a notification with open/close animations."""

    def __init__(self, config: dict, notification: Notification, **kwargs):
        self.notification_box = NotificationWidget(config, notification)
        self.timeout = self.notification_box.get_timeout()
        self._notification = notification
        self._is_closing = False
        self._closed_handler_id = None

        super().__init__(
            name="notification-revealer",
            child=self.notification_box,
            transition_duration=config.get(
                "transition_duration", _NOTIFICATION_DEFAULTS["transition_duration"]
            ),
            transition_type=config.get(
                "transition_type", _NOTIFICATION_DEFAULTS["transition_type"]
            ),
            **kwargs,
        )

        self.connect("notify::child-revealed", self.on_child_revealed)

        self._bind_closed_handler()

    def _bind_closed_handler(self):
        """Watch ``closed`` on the current notification, dropping any old link."""
        self._unbind_closed_handler()
        self._closed_handler_id = self._register_handler(
            self._notification,
            self._notification.connect("closed", self.on_resolved),
        )

    def _unbind_closed_handler(self):
        """Disconnect the ``closed`` handler from the current notification."""
        if self._closed_handler_id is None:
            return
        helpers.safe_disconnect(self._notification, self._closed_handler_id)
        self._unregister_handler(self._notification, self._closed_handler_id)
        self._closed_handler_id = None

    def replace_notification(self, notification: Notification):
        config = self.notification_box.config
        self.notification_box.stop_timeout()
        self.notification_box.destroy()

        self._unbind_closed_handler()
        self._notification = notification
        self.notification_box = NotificationWidget(
            config,
            notification,
        )
        self.timeout = self.notification_box.get_timeout()

        self.add(self.notification_box)

        self._bind_closed_handler()

        if not self.get_reveal_child():
            self._is_closing = False
            self.set_reveal_child(True)
        if self.timeout > 0:
            self.notification_box.start_timeout()

    def on_child_revealed(self, *_):
        if not self.get_child_revealed():
            self.destroy()
        else:
            if self.timeout > 0:
                self.notification_box.start_timeout()

    def on_resolved(self, notification, *_):
        if notification is not self._notification:
            return
        if self._is_closing:
            return
        self._is_closing = True
        # Swipe dismiss already animated the card out; removing it here avoids
        # playing the revealer's close transition a second time.
        if getattr(self.notification_box, "_swipe_dismissing", False):
            self.notification_box.stop_timeout()
            self.destroy()
            return
        # Trigger close animation - destroy happens in on_child_revealed
        self.set_reveal_child(False)


class NotificationActionButton(HoverButton):
    """Base for the notification card's action row."""

    def __init__(
        self,
        label: str,
        action_number: int,
        total_actions: int,
        on_clicked,
        **kwargs,
    ):
        super().__init__(
            label=label,
            h_expand=True,
            on_clicked=on_clicked,
            style_classes="notification-action",
            **kwargs,
        )

        if action_number == 0:
            self.add_style_class("start-action")
        elif action_number == total_actions - 1:
            self.add_style_class("end-action")
        else:
            self.add_style_class("middle-action")


class CopyCodeButton(NotificationActionButton):
    """Copies a one-time code from the body to the clipboard."""

    def __init__(
        self,
        code: str,
        action_number: int,
        total_actions: int,
        notification: Notification | None = None,
        **kwargs,
    ):
        super().__init__(
            f'Copy "{code}"',
            action_number,
            total_actions,
            on_clicked=self.on_click,
            **kwargs,
        )

        self.code = code
        self._notification = notification

    def on_click(self, *_):
        # Async so the GTK thread is not blocked while the tool starts.
        helpers.copy_to_clipboard(self.code, asynchronous=True)
        if self._notification:
            self._notification.close("dismissed-by-user")


class ActionButton(NotificationActionButton):
    """Invokes a notification action offered by the sending app."""

    def __init__(
        self,
        action: NotificationAction,
        action_number: int,
        total_actions: int,
        **kwargs,
    ):
        super().__init__(
            action.label,
            action_number,
            total_actions,
            on_clicked=self.on_click,
            **kwargs,
        )

        self.action = action

    def on_click(self, *_):
        self.action.invoke()
        self.action.parent.close("dismissed-by-user")
