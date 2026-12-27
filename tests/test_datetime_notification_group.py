"""Regression tests for closing notifications inside a date-menu group."""

import unittest
from unittest import mock

from tests.helpers import make_notification
from widgets import datetime_menu
from widgets.datetime_menu import DateNotificationMenu


class GroupDeckCloseTest(unittest.TestCase):
    """Dismissing a card closes that entry; only the header clears the group."""

    def _make_menu(self, expand_state=None) -> DateNotificationMenu:
        menu = DateNotificationMenu.__new__(DateNotificationMenu)
        menu._app_expand_state = dict(expand_state or {})
        menu.notification_icon_size = 20
        menu._notification_id = lambda n: n.id
        return menu

    def _bake(self, notifications, expand_state=None):
        self.close_buttons = []
        self.revealers = []

        def fake_close_button(on_clicked, **kwargs):
            button = mock.Mock()
            button.on_clicked = on_clicked
            button.kwargs = kwargs
            self.close_buttons.append(button)
            return button

        def fake_revealer(*_args, **_kwargs):
            revealer = mock.Mock()
            self.revealers.append(revealer)
            return revealer

        with (
            mock.patch.object(datetime_menu, "DateMenuNotification") as card_cls,
            mock.patch.object(datetime_menu, "EventBox"),
            mock.patch.object(datetime_menu, "Box"),
            mock.patch.object(
                datetime_menu, "Revealer", side_effect=fake_revealer
            ) as revealer_cls,
            mock.patch.object(datetime_menu, "ListBoxRow"),
            mock.patch.object(datetime_menu, "Button"),
            mock.patch.object(datetime_menu, "Label"),
            mock.patch.object(datetime_menu, "header"),
            mock.patch.object(datetime_menu, "nerd_font_icon"),
            mock.patch.object(datetime_menu, "get_text_icon"),
            mock.patch.object(
                datetime_menu, "close_button", side_effect=fake_close_button
            ),
        ):
            self.menu = self._make_menu(expand_state)
            self.menu._bake_group_deck("test-app", notifications)
            self.card_cls = card_cls
            self.revealer_cls = revealer_cls

    def test_top_card_is_not_wired_to_clear_the_group(self):
        notifications = [
            make_notification(3, summary="newest"),
            make_notification(2, summary="middle"),
            make_notification(1, summary="oldest"),
        ]

        self._bake(notifications)

        self.assertEqual(3, self.card_cls.call_count)
        for call in self.card_cls.call_args_list:
            self.assertNotIn("on_close", call.kwargs)

    def test_group_header_clear_button_still_removes_every_entry(self):
        notifications = [
            make_notification(3),
            make_notification(2),
            make_notification(1),
        ]

        self._bake(notifications)

        clear_all = next(
            button
            for button in self.close_buttons
            if button.kwargs.get("name") == "notification-group-close-all-button"
        )
        with mock.patch.object(datetime_menu, "notification_service") as service:
            clear_all.on_clicked()

        removed_ids = [
            call.args[0] for call in service.remove_notification.call_args_list
        ]
        self.assertEqual({1, 2, 3}, set(removed_ids))
        self.assertTrue(clear_all.kwargs["tooltip_text"])

    def test_expanded_group_stays_expanded_after_rebuild(self):
        notifications = [make_notification(2), make_notification(1)]

        self._bake(notifications, expand_state={"test-app": True})

        group_revealer = next(
            call
            for call in self.revealer_cls.call_args_list
            if call.kwargs.get("transition_type") == "slide_down"
        )
        self.assertIs(True, group_revealer.kwargs["child_revealed"])
        self.assertNotIn("reveal_child", group_revealer.kwargs)

    def _dismiss_top_card(self):
        top_call = next(
            call
            for call in self.card_cls.call_args_list
            if call.kwargs.get("style_classes") == "notification-group-top"
        )
        top_revealer = self.revealers[0]
        top_revealer.get_child_revealed.return_value = False
        handler = next(
            call.args[1]
            for call in top_revealer.connect.call_args_list
            if call.args[0] == "notify::child-revealed"
        )
        with mock.patch.object(datetime_menu, "notification_service") as service:
            top_call.kwargs["on_dismiss"]()
            top_revealer.set_reveal_child.assert_called_once_with(False)
            service.remove_notification.assert_not_called()
            handler()
        return service.remove_notification.call_args_list

    def test_unexpanded_top_card_close_clears_whole_group(self):
        notifications = [
            make_notification(3),
            make_notification(2),
            make_notification(1),
        ]

        self._bake(notifications)

        removed_ids = [call.args[0] for call in self._dismiss_top_card()]
        self.assertEqual({1, 2, 3}, set(removed_ids))

    def test_expanded_top_card_close_removes_only_itself(self):
        notifications = [
            make_notification(3),
            make_notification(2),
            make_notification(1),
        ]

        self._bake(notifications, expand_state={"test-app": True})

        removed_ids = [call.args[0] for call in self._dismiss_top_card()]
        self.assertEqual([3], removed_ids)


class DateMenuReplacementTest(unittest.TestCase):
    """The date menu resolves replacements like history without moving entries."""

    def test_replacement_updates_target_in_place_by_resolved_id(self):
        menu = DateNotificationMenu.__new__(DateNotificationMenu)
        menu.notification_service = mock.Mock()
        menu.all_notifications = [
            make_notification(7, summary="old"),
            make_notification(8, summary="other"),
        ]
        menu._notifications_loaded = True
        menu._last_synced_count = 2
        menu._syncing_notification_count = False
        menu._reload_grouped_list = mock.Mock()
        menu._notification_id = lambda notification: notification.id

        replacement = make_notification(99, sync_hint="progress", summary="new")
        fabric = mock.Mock()
        fabric.get_notification_from_id.return_value = replacement

        service = mock.Mock(dont_disturb=False)
        service.replacement_target_id.return_value = 7
        replacement_target = make_notification(7, sync_hint="progress", summary="new")
        service._deserialize_notification.return_value = replacement_target
        with mock.patch.object(datetime_menu, "notification_service", service):
            menu.on_new_notification(fabric, 99)

        self.assertEqual([7, 8], [n.id for n in menu.all_notifications])
        self.assertEqual("new", menu.all_notifications[0].summary)


class DismissibleCardAnimationTest(unittest.TestCase):
    """A single card collapses before its history entry is removed."""

    def test_close_collapses_card_before_removing_it(self):
        menu = DateNotificationMenu.__new__(DateNotificationMenu)
        menu.notification_icon_size = 20
        menu._notification_id = lambda n: n.id
        notification = make_notification(7)

        with (
            mock.patch.object(datetime_menu, "Revealer") as revealer_cls,
            mock.patch.object(datetime_menu, "EventBox"),
            mock.patch.object(datetime_menu, "DateMenuNotification") as card_cls,
            mock.patch.object(datetime_menu, "notification_service") as service,
        ):
            revealer = revealer_cls.return_value
            revealer.get_child_revealed.return_value = False

            menu._build_dismissible_card(notification)

            revealer_cls.assert_called_once_with(
                child_revealed=True,
                transition_type="slide_up",
                transition_duration=200,
            )
            dismiss = card_cls.call_args.kwargs["on_dismiss"]
            handler = revealer.connect.call_args.args[1]

            dismiss()
            revealer.set_reveal_child.assert_called_once_with(False)
            service.remove_notification.assert_not_called()

            handler()
            service.remove_notification.assert_called_once_with(7)

            # Repeated notifications for the same hidden revealer must not
            # queue a second removal.
            handler()
            service.remove_notification.assert_called_once_with(7)


if __name__ == "__main__":
    unittest.main()
