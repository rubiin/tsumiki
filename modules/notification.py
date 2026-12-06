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
_NOTIFICATION_DEFAULTS = helpers.get_defaults("modules.notification", {})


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
        self._swipe_dismiss_threshold = min(
            0.95,
            max(
                0.05,
                float(
                    self.config.get(
                        "swipe_dismiss_threshold",
                        _NOTIFICATION_DEFAULTS["swipe_dismiss_threshold"],
                    )
                ),
            ),
        )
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
        self._is_dragging = False
        self._swipe_offset = 0.0

        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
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
        self.add(self.notification_box)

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
                    helpers.format_relative_timestamp(self._notification.time)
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

        trailing.append(
            close_button(
                self.on_close_button_clicked,
                tooltip_text="Dismiss notification",
            )
        )

        return header(
            leading=[
                app_icon(notification, size=self._icon_size),
                summary_label(
                    helpers.parse_markup(
                        self._notification.summary
                        if self._notification.summary
                        else notification.app_name,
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
        if path.startswith("file://"):
            path = path[len("file://") :]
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
        self._time_remaining = self.get_timeout()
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

    def on_button_press(self, widget, event):
        """Handle button press - start drag tracking for swipe gestures."""
        if event.button == 1:
            self._drag_start_x = event.x
            self._drag_start_y = event.y
            self._is_dragging = False
            self._swipe_offset = 0.0
            return True
        else:
            self._notification.close("dismissed-by-user")
            self.stop_timeout()
            return True

    def _render_swipe_progress(self, dx: float, widget_width: int):
        """Update swipe offset state and apply visual translation + fade."""
        self._swipe_offset = dx / widget_width
        self.notification_box.set_margin_start(int(dx) if dx > 0 else 0)
        self.notification_box.set_margin_end(int(-dx) if dx < 0 else 0)
        opacity = max(0.3, 1.0 - abs(self._swipe_offset))
        self.notification_box.set_opacity(opacity)

    def _on_motion_notify(self, widget, event):
        """Handle mouse motion for swipe gesture."""
        if self._drag_start_x is None:
            return False

        dx = event.x - self._drag_start_x
        dy = event.y - self._drag_start_y

        if abs(dx) > 10 and abs(dx) > abs(dy):
            self._is_dragging = True
            self.pause_timeout()
            alloc = widget.get_allocation()
            if alloc.width > 0:
                self._render_swipe_progress(dx, alloc.width)

        return True

    def _on_button_release(self, widget, event):
        """Handle button release - complete swipe gesture if threshold met."""
        if self._drag_start_x is None:
            return False

        if self._is_dragging:
            if abs(self._swipe_offset) >= self._swipe_dismiss_threshold:
                self._notification.close("dismissed-by-user")
            else:
                self._reset_swipe_position()

        self._drag_start_x = None
        self._drag_start_y = None
        self._is_dragging = False
        self._swipe_offset = 0.0

        return True

    def _reset_swipe_position(self):
        """Reset the notification position after an incomplete swipe."""
        self.notification_box.set_margin_start(0)
        self.notification_box.set_margin_end(0)
        self.notification_box.set_opacity(1.0)
        self.resume_timeout()

    _DEFAULT_TIMEOUTS: ClassVar[dict[int, int]] = {0: 3000, 1: 8000, 2: 15000}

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
            elif urgency == 1:
                return timeout_config.get("normal", self._DEFAULT_TIMEOUTS[1])
            elif urgency == 2:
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
        self._last_tick_time = GLib.get_monotonic_time()
        self._schedule_repeater(_EXPIRY_TIMER, _EXPIRY_INTERVAL_MS, self._tick)

    def on_hover(self, *_):
        self.pause_timeout()
        set_cursor(self, "hand2")

        if self.config.get(
            "dismiss_on_hover", _NOTIFICATION_DEFAULTS["dismiss_on_hover"]
        ):
            self.close_notification()

    def on_unhover(self, *_):
        self.resume_timeout()
        set_cursor(self, "arrow")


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
