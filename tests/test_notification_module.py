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
from modules.notification import NotificationPopup, NotificationRevealer
from services.custom_notification import CustomNotifications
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

    def _deliver(
        self, notification: Notification, boxes: list[mock.MagicMock]
    ) -> None:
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


if __name__ == "__main__":
    unittest.main()
