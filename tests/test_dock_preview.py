"""Tests for dock item window previews."""

import unittest
from unittest import mock

from fabric.utils import Gdk

from modules import dock as dock_module
from modules.dock import AppBar


class FakeClient:
    """Minimal Hyprland client for preview resolution."""

    def __init__(self, address, app_id="firefox", activated=False, title=""):
        self._address = address
        self._app_id = app_id
        self._activated = activated
        self._title = title

    def get_address_str(self):
        return self._address

    def get_app_id(self):
        return self._app_id

    def get_activated(self):
        return self._activated

    def get_title(self):
        return self._title


def make_bar(**overrides):
    """A bare AppBar with only preview-related state."""
    bar = AppBar.__new__(AppBar)
    bar.config = {"preview_apps": True, "preview_size": [240, 160]}
    bar._is_dragging = False
    bar._clients_by_address = {}
    bar._app_groups = {}
    bar._preview_popover = None
    bar._preview_content = None
    bar._preview_hide_timeout = None
    bar._preview_destroy_connected = True
    for key, value in overrides.items():
        setattr(bar, key, value)
    return bar


class DockPreviewWiringTest(unittest.TestCase):
    """Hover wiring, resolution, and hide scheduling."""

    def test_group_hover_shows_all_windows_in_same_popup(self):
        first = FakeClient("0x1", title="One")
        second = FakeClient("0x2", activated=True, title="Two")
        bar = make_bar()
        bar._app_groups["firefox"] = {"clients": [first, second]}
        bar._show_preview = mock.Mock()
        button = object()

        self.assertFalse(bar._on_preview_enter(button, app_id="firefox"))

        targets = bar._show_preview.call_args.args[1]
        self.assertEqual(["0x1", "0x2"], [t["address"] for t in targets])
        self.assertEqual(["One", "Two"], [t["title"] for t in targets])
        self.assertTrue(all(callable(t["on_activate"]) for t in targets))

    def test_ungrouped_address_is_resolved_from_client_map(self):
        client = FakeClient("0xdead", title="Dead")
        bar = make_bar()
        bar._clients_by_address["0xdead"] = client
        bar._show_preview = mock.Mock()
        button = object()

        bar._on_preview_enter(button, address="0xdead")

        targets = bar._show_preview.call_args.args[1]
        self.assertEqual(["0xdead"], [t["address"] for t in targets])

    def test_pinned_app_falls_back_to_running_clients_without_groups(self):
        client = FakeClient("0xbeef", app_id="firefox")
        bar = make_bar()
        bar._clients_by_address["0xbeef"] = client

        targets = bar._preview_targets(app_id="firefox")

        self.assertEqual(["0xbeef"], [t["address"] for t in targets])

    def test_missing_window_does_not_show_a_preview(self):
        bar = make_bar()
        bar._show_preview = mock.Mock()

        self.assertEqual([], bar._preview_targets(address="0xmissing"))
        self.assertFalse(bar._on_preview_enter(object(), app_id="missing"))
        bar._show_preview.assert_not_called()

    def test_wiring_skips_when_previews_are_disabled(self):
        bar = make_bar(config={"preview_apps": False})
        button = mock.Mock()

        bar._wire_preview(button, address="0x1")

        button.add_events.assert_not_called()
        button.connect.assert_not_called()

    def test_wiring_connects_enter_and_leave_with_target(self):
        bar = make_bar()
        bar._clients_by_address["0x1"] = FakeClient("0x1")
        button = mock.Mock()

        bar._wire_preview(button, address="0x1")

        button.add_events.assert_called_once_with(
            Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )
        signals = {
            call.args[0]: call.args[1] for call in button.connect.call_args_list
        }
        self.assertIn("enter-notify-event", signals)
        self.assertIn("leave-notify-event", signals)
        bar._show_preview = mock.Mock()
        signals["enter-notify-event"](button, None)
        targets = bar._show_preview.call_args.args[1]
        self.assertEqual(["0x1"], [t["address"] for t in targets])

    def test_leave_schedules_hide_and_enter_cancels_it(self):
        bar = make_bar()
        bar._show_preview = mock.Mock()
        with mock.patch.object(
            dock_module.GLib, "timeout_add", return_value=77
        ) as timeout_add:
            self.assertFalse(bar._on_preview_leave())

        timeout_add.assert_called_once_with(100, bar._hide_preview_timeout)
        self.assertEqual(77, bar._preview_hide_timeout)
        with mock.patch.object(dock_module.GLib, "source_remove") as source_remove:
            bar._on_preview_enter(object(), app_id="")
        source_remove.assert_called_once_with(77)
        self.assertIsNone(bar._preview_hide_timeout)

    def test_hide_preview_hides_shared_popover(self):
        popover = mock.Mock()
        bar = make_bar(_preview_popover=popover)

        bar._hide_preview(immediate=True)

        popover.hide_popover.assert_called_once_with()

    def test_activate_preview_target_hides_and_activates_client(self):
        client = mock.Mock()
        client.get_address_str.return_value = "0x1"
        bar = make_bar(_clients_by_address={"0x1": client})
        bar._hide_preview = mock.Mock()

        bar._activate_preview_target("0x1")

        bar._hide_preview.assert_called_once_with(immediate=True)
        client.activate.assert_called_once_with()


class DockPreviewPopupTest(unittest.TestCase):
    """The shared popover is created lazily and updated for each target."""

    def test_show_preview_creates_popover_without_overlay_and_refreshes(self):
        bar = make_bar()
        button = object()
        targets = [{"address": "0xabc", "title": "A"}]
        with (
            mock.patch("shared.popover.Popover") as popover_cls,
            mock.patch(
                "shared.window_preview.WindowPreviewPopover"
            ) as content_cls,
            mock.patch.object(dock_module, "window_capture_service") as service,
        ):
            bar._show_preview(button, targets)

        popover = popover_cls.return_value
        content = content_cls.return_value
        popover_cls.assert_called_once()
        self.assertIs(button, popover_cls.call_args.kwargs["point_to"])
        self.assertFalse(popover_cls.call_args.kwargs["use_overlay"])
        self.assertFalse(popover_cls.call_args.kwargs["bezel"])
        self.assertIs(content, popover_cls.call_args.kwargs["content_factory"]())
        content_cls.assert_called_once_with(
            name="dock-preview",
            image_name="dock-preview-image",
            status_name="dock-preview-status",
        )
        popover.set_pointing_to.assert_called_once_with(button)
        content.set_targets.assert_called_once_with(
            targets,
            capture_window=service.capture_window,
            max_size=(240, 160),
        )
        popover.open.assert_called_once_with()
        content.refresh.assert_called_once_with()
        self.assertIs(popover, bar._preview_popover)
        self.assertIs(content, bar._preview_content)

    def test_second_hover_reuses_the_same_popover_and_updates_targets(self):
        bar = make_bar()
        first_button = object()
        second_button = object()
        with (
            mock.patch("shared.popover.Popover") as popover_cls,
            mock.patch("shared.window_preview.WindowPreviewPopover"),
            mock.patch.object(dock_module, "window_capture_service"),
        ):
            bar._show_preview(first_button, [{"address": "0x1"}])
            bar._show_preview(second_button, [{"address": "0x2"}])

        popover = popover_cls.return_value
        content = bar._preview_content
        popover_cls.assert_called_once()
        self.assertEqual(
            [mock.call(first_button), mock.call(second_button)],
            popover.set_pointing_to.call_args_list,
        )
        self.assertEqual(2, content.set_targets.call_count)
        self.assertEqual(
            [{"address": "0x2"}],
            content.set_targets.call_args.args[0],
        )
        popover.open.assert_called()


if __name__ == "__main__":
    unittest.main()
