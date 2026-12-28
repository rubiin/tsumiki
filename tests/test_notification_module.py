"""Regression tests for ``modules/notification.py`` widget lifecycle.

Runs without a display: the GTK widgets are built via ``__new__`` and the
handlers under test are stubbed, so only the signal bookkeeping executes.
"""

import os
import tempfile
import unittest
from unittest import mock

from fabric.notifications import Notification

from modules import notification as notification_module
from modules.notification import (
    NotificationPopup,
    NotificationRevealer,
    NotificationWidget,
)
from services.custom_notification import CustomNotifications
from shared.clippingbox import ClippingBox
from tests.helpers import make_notification, run_inline


class NotificationRevealerClosedHandlerTest(unittest.TestCase):
    """The ``closed`` handler must follow the current notification, not stack."""

    def _make_revealer(self, notification: Notification) -> NotificationRevealer:
        revealer = NotificationRevealer.__new__(NotificationRevealer)
        revealer._notification = notification
        revealer._closed_handler_id = None
        # Seeded so TeardownMixin does not call connect() on an uninitialised GObject.
        revealer._repeaters = []
        revealer._handlers = []
        revealer._timeouts = {}
        revealer.resolved = []
        revealer.on_resolved = lambda *args: revealer.resolved.append(args)
        return revealer

    def test_bind_then_unbind_detaches_handler(self):
        notification = make_notification()
        revealer = self._make_revealer(notification)

        revealer._bind_closed_handler()
        self.assertIsNotNone(revealer._closed_handler_id)

        notification.emit("closed", None)
        self.assertEqual(len(revealer.resolved), 1)

        revealer._unbind_closed_handler()
        self.assertIsNone(revealer._closed_handler_id)

        notification.emit("closed", None)
        self.assertEqual(len(revealer.resolved), 1, "handler still connected")

    def test_rebind_does_not_leave_previous_notification_connected(self):
        first = make_notification(1)
        second = make_notification(2)
        revealer = self._make_revealer(first)

        revealer._bind_closed_handler()

        revealer._unbind_closed_handler()
        revealer._notification = second
        revealer._bind_closed_handler()

        first.emit("closed", None)
        self.assertEqual(revealer.resolved, [], "old notification still wired up")

        second.emit("closed", None)
        self.assertEqual(len(revealer.resolved), 1)

    def test_unbind_without_handler_is_a_noop(self):
        revealer = self._make_revealer(make_notification())

        revealer._unbind_closed_handler()

        self.assertIsNone(revealer._closed_handler_id)

    def test_replace_notification_detaches_previous_handler(self):
        first = make_notification(1)
        second = make_notification(2)
        revealer = self._make_revealer(first)
        revealer.notification_box = mock.MagicMock()
        revealer._bind_closed_handler()

        with (
            mock.patch.object(notification_module, "NotificationWidget") as box_cls,
            mock.patch.object(NotificationRevealer, "add"),
            mock.patch.object(
                NotificationRevealer, "get_reveal_child", return_value=True
            ),
        ):
            # timeout 0 keeps replace_notification off the reveal/timer paths.
            box_cls.return_value.get_timeout.return_value = 0
            revealer.replace_notification(second)

        first.emit("closed", None)
        self.assertEqual(revealer.resolved, [], "old notification still wired up")

        second.emit("closed", None)
        self.assertEqual(len(revealer.resolved), 1)

    def _make_resolved_revealer(self, notification: Notification):
        revealer = NotificationRevealer.__new__(NotificationRevealer)
        revealer._notification = notification
        revealer._is_closing = False
        revealer.notification_box = mock.MagicMock()
        return revealer

    def test_swipe_dismiss_skips_revealer_close_transition(self):
        notification = make_notification()
        revealer = self._make_resolved_revealer(notification)
        revealer.notification_box._swipe_dismissing = True

        with (
            mock.patch.object(NotificationRevealer, "destroy") as destroy,
            mock.patch.object(NotificationRevealer, "set_reveal_child") as reveal,
        ):
            revealer.on_resolved(notification)

        revealer.notification_box.stop_timeout.assert_called_once()
        destroy.assert_called_once_with()
        reveal.assert_not_called()
        self.assertTrue(revealer._is_closing)

    def test_normal_close_uses_revealer_transition(self):
        notification = make_notification()
        revealer = self._make_resolved_revealer(notification)
        revealer.notification_box._swipe_dismissing = False

        with (
            mock.patch.object(NotificationRevealer, "destroy") as destroy,
            mock.patch.object(NotificationRevealer, "set_reveal_child") as reveal,
        ):
            revealer.on_resolved(notification)

        reveal.assert_called_once_with(False)
        destroy.assert_not_called()

    def test_destroy_detaches_handler(self):
        notification = make_notification()
        revealer = self._make_revealer(notification)
        revealer._bind_closed_handler()

        # The destroy signal, not a destroy() override: GTK destroys children
        # from C and never dispatches to a Python override.
        revealer._teardown()

        notification.emit("closed", None)
        self.assertEqual(revealer.resolved, [], "handler survived destroy")


class NotificationPopupReplacementTest(unittest.TestCase):
    """A replacement must update both the visible card and the persisted history.

    SwayNC resolves the replacement target in the daemon (``replaces_id`` or a
    synchronous hint) and replaces the notification in the control center in
    place. Tsumiki splits the popup and history, so both paths need to land on
    the same existing entry.
    """

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._cache_file = os.path.join(self._tmpdir.name, "notifications.json")

        patchers = [
            mock.patch(
                "services.custom_notification.NOTIFICATION_CACHE_FILE",
                self._cache_file,
            ),
            mock.patch("gi.repository.Gio.bus_own_name", return_value=1),
            mock.patch(
                "services.custom_notification.blocking_thread", side_effect=run_inline
            ),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self._tmpdir.cleanup)

        self.service = CustomNotifications()
        self.popup = self._make_popup(self.service)

    def _make_popup(self, service: CustomNotifications) -> NotificationPopup:
        popup = NotificationPopup.__new__(NotificationPopup)
        popup._server = service
        popup.widget_config = {}
        popup.config = {}
        popup.persist = {
            "enabled": True,
            "low": True,
            "normal": True,
            "critical": True,
            "max_count": 100,
        }
        popup.ignored_apps = []
        popup._ignored_patterns = []
        popup.notifications = mock.Mock()
        popup._active_notifications = {}
        return popup

    def _deliver(self, notification: Notification, boxes: list[mock.MagicMock]) -> None:
        """Feed a notification through the same signal path as fabric."""

        def make_revealer(*_args, **_kwargs):
            box = mock.MagicMock(name=f"revealer-{notification.id}")
            boxes.append(box)
            return box

        self.service._notifications[notification.id] = notification
        with mock.patch.object(
            notification_module, "NotificationRevealer", side_effect=make_revealer
        ):
            self.popup.on_new_notification(self.service, notification.id)

    def test_replaces_id_updates_card_and_history(self):
        old = make_notification(1, summary="old")
        # The daemon reuses the replaced id, matching SwayNC and the spec.
        replacement = make_notification(1, replaces_id=1, summary="new")

        boxes: list[mock.MagicMock] = []
        self._deliver(old, boxes)
        self._deliver(replacement, boxes)

        self.assertEqual(len(boxes), 1, "replacement created a second card")
        boxes[0].replace_notification.assert_called_once_with(replacement)
        self.assertIs(self.popup._active_notifications[1], boxes[0])

        self.assertEqual(len(self.service.all_notifications), 1)
        self.assertEqual(self.service.all_notifications[0]["summary"], "new")

    def test_repeated_replacements_reuse_card_and_history(self):
        first = make_notification(1, summary="0%")
        boxes: list[mock.MagicMock] = []
        self._deliver(first, boxes)

        for percent in (25, 50, 100):
            replacement = make_notification(1, replaces_id=1, summary=f"{percent}%")
            self._deliver(replacement, boxes)

        self.assertEqual(len(boxes), 1, "a later replacement stacked a new card")
        self.assertEqual(len(self.service.all_notifications), 1)
        self.assertEqual(self.service.all_notifications[0]["summary"], "100%")

    def test_synchronous_hint_updates_card_and_history(self):
        old = make_notification(1, sync_hint="synchronous", summary="30%")
        # Same id: the daemon resolves the hint before emitting the signal.
        replacement = make_notification(1, sync_hint="synchronous", summary="60%")

        boxes: list[mock.MagicMock] = []
        self._deliver(old, boxes)
        self._deliver(replacement, boxes)

        self.assertEqual(len(boxes), 1, "sync hint stacked a second card")
        boxes[0].replace_notification.assert_called_once_with(replacement)

        self.assertEqual(len(self.service.all_notifications), 1)
        self.assertEqual(self.service.all_notifications[0]["summary"], "60%")


class NotificationCardClippingTest(unittest.TestCase):
    """Notification card content stays inside its rounded surface."""

    def test_card_clips_child_drawing_to_its_rounded_surface(self):
        widget = NotificationWidget({}, make_notification())

        self.assertIsInstance(widget.notification_box, ClippingBox)


class NotificationSwipeTest(unittest.TestCase):
    """Swipe translation must not reflow the card and should follow SwayNC."""

    def _make_widget(self, anchor: str = "top-right") -> NotificationWidget:
        widget = NotificationWidget.__new__(NotificationWidget)
        widget.config = {"anchor": anchor}
        widget._notification = mock.MagicMock()
        widget._swipe_direction = NotificationWidget._swipe_direction_for_anchor(anchor)
        widget._swipe_width = 400.0
        widget._swipe_progress = 0.0
        widget._drag_start_progress = 0.0
        widget._drag_start_x = None
        widget._drag_start_y = None
        widget._is_dragging = False
        widget._swipe_dismissing = False
        widget._dismiss_button = None
        widget._drag_velocity = 0.0
        widget._last_motion_x = 0.0
        widget._last_motion_time = 0
        widget._scroll_active = False
        widget._scroll_velocity = 0.0
        widget._scroll_last_time = 0
        widget._swipe_viewport = mock.MagicMock()
        widget.notification_box = mock.MagicMock()
        widget.stop_timeout = mock.MagicMock()
        widget.pause_timeout = mock.MagicMock()
        widget.resume_timeout = mock.MagicMock()
        widget._cancel_timeout = mock.MagicMock()
        widget._schedule_timeout = mock.MagicMock()
        widget.get_allocation = mock.MagicMock(return_value=mock.MagicMock(width=400))
        return widget

    def test_swipe_direction_follows_anchor_side(self):
        self.assertEqual(NotificationWidget._swipe_direction_for_anchor("top-left"), -1)
        self.assertEqual(
            NotificationWidget._swipe_direction_for_anchor("bottom-left"), -1
        )
        self.assertEqual(NotificationWidget._swipe_direction_for_anchor("top-right"), 1)
        self.assertEqual(NotificationWidget._swipe_direction_for_anchor("center"), 1)

    def test_swipe_translation_moves_viewport_instead_of_margins(self):
        widget = self._make_widget()
        box = widget.notification_box

        widget._set_swipe_progress(0.25)

        widget._swipe_viewport.move.assert_called_once_with(box, 100, 0)
        box.set_opacity.assert_called_once_with(0.75)
        box.set_margin_start.assert_not_called()
        box.set_margin_end.assert_not_called()

    def test_swipe_progress_only_follows_anchor_direction(self):
        right = self._make_widget("top-right")
        self.assertEqual(right._progress_from_dx(100), 0.25)
        self.assertAlmostEqual(right._progress_from_dx(-100), -0.02272727)
        self.assertAlmostEqual(right._progress_from_dx(500), 1.02272727)
        # Long swipes saturate at the rubber-band asymptote instead of growing.
        self.assertAlmostEqual(right._progress_from_dx(40000), 1.02499, places=4)

        left = self._make_widget("top-left")
        self.assertEqual(left._progress_from_dx(-100), -0.25)
        self.assertAlmostEqual(left._progress_from_dx(100), 0.02272727)
        self.assertAlmostEqual(left._progress_from_dx(-500), -1.02272727)

    def test_release_target_uses_adw_heuristic(self):
        right = self._make_widget("top-right")
        right._swipe_progress = 0.2
        # Below the velocity threshold the closest snap point wins.
        self.assertEqual(right._release_target(0.0), 0.0)
        self.assertEqual(right._release_target(0.29), 0.0)
        right._swipe_progress = 0.6
        self.assertEqual(right._release_target(0.0), 1.0)
        # A fast flick toward the dismiss side projects past the midpoint.
        right._swipe_progress = 0.2
        self.assertEqual(right._release_target(1.0), 1.0)
        # Fast flick back cancels even past the midpoint.
        right._swipe_progress = 0.6
        self.assertEqual(right._release_target(-1.0), 0.0)

        left = self._make_widget("top-left")
        left._swipe_progress = -0.2
        self.assertEqual(left._release_target(-1.0), -1.0)
        left._swipe_progress = -0.6
        self.assertEqual(left._release_target(1.0), 0.0)

    def test_middle_and_right_click_dismiss_on_release(self):
        for button in (2, 3):
            widget = self._make_widget()
            event = mock.MagicMock(button=button, x=10.0, y=10.0)

            self.assertTrue(widget.on_button_press(widget, event))
            widget._notification.close.assert_not_called()

            self.assertTrue(widget._on_button_release(widget, event))
            widget._notification.close.assert_called_once_with("dismissed-by-user")
            widget.stop_timeout.assert_called_once()

    def test_middle_click_press_cancelled_by_other_release(self):
        widget = self._make_widget()
        press = mock.MagicMock(button=2, x=10.0, y=10.0)
        release = mock.MagicMock(button=3, x=10.0, y=10.0)

        widget.on_button_press(widget, press)
        widget._on_button_release(widget, release)

        widget._notification.close.assert_not_called()

    def test_touch_swipe_dismisses_on_release(self):
        widget = self._make_widget()
        begin = mock.MagicMock(
            type=notification_module.Gdk.EventType.TOUCH_BEGIN, x=10.0, y=10.0
        )
        update = mock.MagicMock(
            type=notification_module.Gdk.EventType.TOUCH_UPDATE, x=200.0, y=12.0
        )
        end = mock.MagicMock(
            type=notification_module.Gdk.EventType.TOUCH_END, x=200.0, y=12.0
        )
        alloc = mock.MagicMock()
        alloc.width = 400
        widget.get_allocation = mock.MagicMock(return_value=alloc)

        with (
            mock.patch.object(NotificationWidget, "pause_timeout"),
            mock.patch.object(
                NotificationWidget, "_start_swipe_animation"
            ) as start_anim,
        ):
            self.assertTrue(widget._on_touch_event(widget, begin))
            self.assertTrue(widget._on_touch_event(widget, update))
            self.assertTrue(widget._on_touch_event(widget, end))

        start_anim.assert_called_once()
        self.assertEqual(start_anim.call_args.args[0], 1.0)

    def test_touchpad_scroll_swipe_schedules_finish(self):
        widget = self._make_widget()
        widget.get_allocation = mock.MagicMock(return_value=mock.MagicMock(width=400))
        event = mock.MagicMock()
        event.direction = notification_module.Gdk.ScrollDirection.SMOOTH
        event.get_scroll_deltas.return_value = (True, 10.0, 0.0)
        device = mock.MagicMock()
        device.get_source.return_value = notification_module.Gdk.InputSource.TOUCHPAD
        event.get_source_device.return_value = device

        with mock.patch.object(
            notification_module.GLib, "get_monotonic_time", return_value=1_000_000
        ):
            handled = widget._on_scroll_event(widget, event)

        self.assertTrue(handled)
        self.assertTrue(widget._scroll_active)
        widget._schedule_timeout.assert_called_once()

    def test_swipe_spring_starts_with_release_velocity(self):
        widget = self._make_widget()
        widget._animation_start = 0.25
        widget._animation_target = 0.0
        widget._animation_velocity = -1.5

        progress, velocity = widget._spring_state(0.0)
        self.assertAlmostEqual(progress, 0.25)
        self.assertAlmostEqual(velocity, -1.5)

        later_progress, later_velocity = widget._spring_state(0.05)
        self.assertLess(later_progress, 0.25)
        self.assertLess(later_velocity, 0.0)

    def test_start_swipe_animation_stores_initial_velocity(self):
        widget = self._make_widget()
        with (
            mock.patch.object(NotificationWidget, "_cancel_timeout"),
            mock.patch.object(NotificationWidget, "_schedule_repeater") as schedule,
        ):
            widget._start_swipe_animation(1.0, 2.5)

        self.assertEqual(widget._animation_start, 0.0)
        self.assertEqual(widget._animation_target, 1.0)
        self.assertEqual(widget._animation_velocity, 2.5)
        self.assertTrue(widget._swipe_dismissing)
        schedule.assert_called_once()

    def test_spring_animation_clamps_and_finishes(self):
        widget = self._make_widget()
        widget._animation_start = 0.2
        widget._animation_target = 0.0
        widget._animation_velocity = 20.0
        widget._animation_start_time = 0
        widget._set_swipe_progress = mock.MagicMock()
        widget.resume_timeout = mock.MagicMock()

        with mock.patch.object(
            notification_module.GLib, "get_monotonic_time", return_value=0
        ):
            self.assertTrue(widget._step_swipe_animation())
        widget._set_swipe_progress.assert_called_with(0.2)

        with mock.patch.object(
            notification_module.GLib, "get_monotonic_time", return_value=1_000_000
        ):
            self.assertFalse(widget._step_swipe_animation())
        widget._set_swipe_progress.assert_called_with(0.0)
        widget.resume_timeout.assert_called_once()

    def test_viewport_keeps_width_and_height_when_child_moves(self):
        viewport = notification_module._SwipeViewport(400)
        child = notification_module.Gtk.Box(
            orientation=notification_module.Gtk.Orientation.VERTICAL
        )
        child.set_size_request(400, -1)
        label = notification_module.Gtk.Label(label="word " * 100)
        label.set_line_wrap(True)
        label.set_max_width_chars(38)
        child.add(label)
        viewport.put(child, 0, 0)

        width_before = viewport.get_preferred_width()
        height_before = viewport.get_preferred_height()
        viewport.move(child, 80, 0)

        self.assertEqual(viewport.get_preferred_width(), width_before)
        self.assertEqual(viewport.get_preferred_height(), height_before)


class NotificationThrottleTest(unittest.TestCase):
    """Per-app notification throttling suppresses noisy popup bursts."""

    def _make_popup(self, config: dict | None = None) -> NotificationPopup:
        popup = NotificationPopup.__new__(NotificationPopup)
        popup.config = config or {}
        popup._throttle_history = {}
        popup._server = mock.MagicMock()
        popup._server.dont_disturb = False
        popup._active_notifications = {}
        popup._ignored_patterns = []
        popup.persist = {
            "enabled": True,
            "low": True,
            "normal": True,
            "critical": True,
            "max_count": 200,
        }
        popup.notifications = mock.MagicMock()
        return popup

    def test_disabled_throttle_does_not_block(self):
        popup = self._make_popup({"throttle": {"enabled": False, "max_count": 1}})
        with mock.patch.object(
            notification_module.GLib, "get_monotonic_time", return_value=1_000_000
        ):
            self.assertFalse(popup._is_throttled("Discord"))
            self.assertFalse(popup._is_throttled("Discord"))

    def test_limits_notifications_per_app_within_window(self):
        popup = self._make_popup(
            {"throttle": {"enabled": True, "window_ms": 1000, "max_count": 2}}
        )
        with mock.patch.object(
            notification_module.GLib, "get_monotonic_time", return_value=1_000_000
        ):
            self.assertFalse(popup._is_throttled("Discord"))
            self.assertFalse(popup._is_throttled("Discord"))
            self.assertTrue(popup._is_throttled("Discord"))

    def test_throttle_is_scoped_per_app(self):
        popup = self._make_popup(
            {"throttle": {"enabled": True, "window_ms": 1000, "max_count": 1}}
        )
        with mock.patch.object(
            notification_module.GLib, "get_monotonic_time", return_value=1_000_000
        ):
            self.assertFalse(popup._is_throttled("Discord"))
            self.assertTrue(popup._is_throttled("Discord"))
            self.assertFalse(popup._is_throttled("Slack"))

    def test_window_expiry_allows_new_notification(self):
        popup = self._make_popup(
            {"throttle": {"enabled": True, "window_ms": 1000, "max_count": 1}}
        )
        with mock.patch.object(
            notification_module.GLib, "get_monotonic_time", return_value=1_000_000
        ):
            self.assertFalse(popup._is_throttled("Discord"))
            self.assertTrue(popup._is_throttled("Discord"))
        with mock.patch.object(
            notification_module.GLib, "get_monotonic_time", return_value=2_500_000
        ):
            self.assertFalse(popup._is_throttled("Discord"))

    def test_per_app_override_applies(self):
        popup = self._make_popup(
            {
                "throttle": {
                    "enabled": True,
                    "window_ms": 1000,
                    "max_count": 5,
                    "per_app": {"Discord": {"window_ms": 1000, "max_count": 1}},
                }
            }
        )
        with mock.patch.object(
            notification_module.GLib, "get_monotonic_time", return_value=1_000_000
        ):
            self.assertFalse(popup._is_throttled("Discord"))
            self.assertTrue(popup._is_throttled("Discord"))
            self.assertFalse(popup._is_throttled("Slack"))

    def test_on_new_notification_drops_throttled_popup(self):
        popup = self._make_popup(
            {"throttle": {"enabled": True, "window_ms": 1000, "max_count": 1}}
        )
        popup._persist_notification = mock.MagicMock()
        popup._server.replacement_target_id.return_value = None

        notifications = {
            1: make_notification(1, app_name="SpamApp"),
            2: make_notification(2, app_name="SpamApp"),
        }
        fabric_notification = mock.MagicMock()
        fabric_notification.get_notification_from_id.side_effect = notifications.get

        with (
            mock.patch.object(
                notification_module.GLib, "get_monotonic_time", return_value=1_000_000
            ),
            mock.patch.object(notification_module, "NotificationRevealer") as rev_cls,
            mock.patch.object(notification_module.helpers, "play_sound"),
        ):
            popup.on_new_notification(fabric_notification, 1)
            popup.on_new_notification(fabric_notification, 2)

        self.assertEqual(rev_cls.call_count, 1)
        popup._persist_notification.assert_called_once()

    def test_replacement_is_not_throttled(self):
        popup = self._make_popup(
            {"throttle": {"enabled": True, "window_ms": 1000, "max_count": 1}}
        )
        popup._persist_notification = mock.MagicMock()

        # Fill the throttle budget with a normal notification.
        popup._server.replacement_target_id.return_value = None
        first = make_notification(1, app_name="SpamApp")
        fabric_notification = mock.MagicMock()
        fabric_notification.get_notification_from_id.return_value = first
        with (
            mock.patch.object(
                notification_module.GLib, "get_monotonic_time", return_value=1_000_000
            ),
            mock.patch.object(notification_module, "NotificationRevealer") as rev_cls,
            mock.patch.object(notification_module.helpers, "play_sound"),
        ):
            popup.on_new_notification(fabric_notification, 1)
        self.assertEqual(rev_cls.call_count, 1)

        # A replacement for an active card must still go through.
        existing = mock.MagicMock()
        existing._destroy_handler_id = 1
        popup._active_notifications[10] = existing
        popup._server.replacement_target_id.return_value = 10
        replacement = make_notification(11, app_name="SpamApp")
        fabric_notification.get_notification_from_id.return_value = replacement

        with mock.patch.object(
            notification_module.GLib, "get_monotonic_time", return_value=1_000_000
        ):
            popup.on_new_notification(fabric_notification, 11)

        existing.replace_notification.assert_called_once_with(replacement)


class NotificationTimestampFormatTest(unittest.TestCase):
    """Notification timestamps support relative and absolute formats."""

    def test_relative_format_uses_existing_relative_helper(self):
        with mock.patch.object(
            notification_module.helpers,
            "format_relative_timestamp",
            return_value="5m ago",
        ) as rel:
            value = notification_module.helpers.format_notification_timestamp(
                123.0, "relative"
            )
        rel.assert_called_once_with(123.0)
        self.assertEqual(value, "5m ago")

    def test_absolute_format_uses_strftime(self):
        # 2026-01-02 03:04:05 local time; format is deterministic for the given epoch.
        ts = 1767315845.0
        expected = notification_module.helpers.datetime.fromtimestamp(ts).strftime(
            "%Y-%m-%d %H:%M"
        )
        value = notification_module.helpers.format_notification_timestamp(
            ts, "%Y-%m-%d %H:%M"
        )
        self.assertEqual(value, expected)


if __name__ == "__main__":
    unittest.main()
