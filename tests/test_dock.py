"""Tests for dock entry construction in ``modules/dock.py``.

A grouped app and a lone client build the same widget tree and the same drag
wiring, differing only in their drag id, indicator and bookkeeping. The GTK
classes are mocked so the wiring can be asserted without a display.
"""

import unittest
from unittest import mock

from modules import dock as dock_module
from modules.dock import AppBar
from shared import widget_container as container
from utils.functions import is_special_workspace
from utils.hyprland import hyprland_service


class FakeClient:
    """The subset of HyprlandClient the entry builders touch."""

    def __init__(self, address: str = "0x1234", app_id: str = "firefox"):
        self._address = address
        self._app_id = app_id

    def get_address_str(self):
        return self._address

    def get_app_id(self):
        return self._app_id

    def get_activated(self):
        return False

    def get_title(self):
        return "title"


def make_appbar(orientation: str = "horizontal") -> AppBar:
    """A bare AppBar with only the state the entry builders read."""
    bar = AppBar.__new__(AppBar)
    bar.config = {"tooltip": False}
    bar.orientation = orientation
    bar._button_base_classes = ["buttons-basic"]
    bar.icon_size = 30
    bar._is_dragging = False
    bar._app_groups = {}
    bar._running_app_boxes = {}
    bar._running_app_count = 0
    bar._icon_resolver = mock.Mock()
    bar._icon_resolver.resolve_icon_pixbuf.return_value = "pixbuf"
    bar._on_drag_begin = mock.Mock()
    bar._on_drag_end = mock.Mock()
    bar._on_drag_data_get = mock.Mock()
    bar._on_drag_data_received = mock.Mock()
    bar._activate_group = mock.Mock()
    bar._on_button_press = mock.Mock(return_value=False)
    bar._on_button_release = mock.Mock(return_value=False)
    bar.add = mock.Mock()
    return bar


class DockDragDropTest(unittest.TestCase):
    """Drag callback argument forwarding."""

    def capture_drag_signals(self):
        bar = make_appbar()
        button = mock.Mock(name="button")
        bar._bake_button = mock.Mock(return_value=button)
        image = mock.Mock(name="image")

        with (
            mock.patch.object(dock_module, "Box") as box_mock,
            mock.patch.object(dock_module, "bulk_connect") as bulk_connect,
        ):
            bar._bake_entry(
                image,
                mock.Mock(name="indicator"),
                "drag-id",
                mock.Mock(name="on_press"),
                mock.Mock(name="on_release"),
            )
            signals = bulk_connect.call_args.args[1]

        return bar, button, box_mock.return_value, image, signals

    def test_drag_begin_forwards_runtime_and_bound_args(self):
        bar, button, box, image, signals = self.capture_drag_signals()
        context = mock.Mock(name="context")

        signals["drag-begin"](button, context)

        call = bar._on_drag_begin.call_args
        self.assertEqual((button, context), call.args)
        self.assertEqual({"box": box, "client_image": image}, call.kwargs)

    def test_drag_data_get_forwards_runtime_and_bound_args(self):
        bar, button, _, _, signals = self.capture_drag_signals()
        context = mock.Mock(name="context")
        data = mock.Mock(name="data")
        info = mock.Mock(name="info")
        time = 123

        signals["drag-data-get"](button, context, data, info, time)

        call = bar._on_drag_data_get.call_args
        self.assertEqual((button, context, data, info, time), call.args)
        self.assertEqual({"address": "drag-id"}, call.kwargs)

    def test_drag_end_forwards_runtime_and_bound_args(self):
        bar, button, box, _, signals = self.capture_drag_signals()
        context = mock.Mock(name="context")

        signals["drag-end"](button, context)

        call = bar._on_drag_end.call_args
        self.assertEqual((button, context), call.args)
        self.assertEqual({"box": box}, call.kwargs)


class DockEntryTest(unittest.TestCase):
    """The entry wiring must match the previous per-signal connects exactly."""

    def setUp(self):
        for name in ("Box", "Image", "Button", "MultiDotIndicator"):
            patcher = mock.patch.object(dock_module, name)
            setattr(self, f"{name}_mock", patcher.start())
            self.addCleanup(patcher.stop)
        # A fresh mock per call, so each entry's wiring is compared separately.
        self.Button_mock.side_effect = lambda **kwargs: mock.Mock()
        connect = mock.patch.object(dock_module, "bulk_connect")
        self.bulk_connect = connect.start()
        self.addCleanup(connect.stop)

    def _drag_signals(self, button):
        """The signal name -> handler recorded in the bulk_connect call."""
        return self.bulk_connect.call_args.args[1]

    def test_press_and_release_are_wired_to_the_callers_handlers(self):
        bar = make_appbar()

        bar._create_app_group("firefox", [FakeClient()])

        signals = self.bulk_connect.call_args.args[1]
        # The group keeps its own release behaviour (activate the group).
        button = bar._app_groups["firefox"]["button"]
        signals["button-release-event"](button, mock.Mock(button=1))
        bar._activate_group.assert_called_once_with("firefox")

    def test_group_entry_drag_id_is_the_app_id(self):
        bar = make_appbar()

        bar._create_app_group("firefox", [FakeClient()])

        signals = self._drag_signals(None)
        self.assertEqual("firefox", signals["drag-data-get"].keywords["address"])

    def test_ungrouped_entry_drag_id_is_the_client_address(self):
        bar = make_appbar()

        bar._add_ungrouped_client(FakeClient(address="0xdead"))

        signals = self._drag_signals(None)
        self.assertEqual("0xdead", signals["drag-data-get"].keywords["address"])

    def test_both_entries_wire_the_same_drag_signals(self):
        bar = make_appbar()

        bar._create_app_group("firefox", [FakeClient()])
        bar._add_ungrouped_client(FakeClient(address="0xdead"))

        # Both entries go through one bulk_connect with the same signal set.
        self.assertEqual(2, self.bulk_connect.call_count)
        for call in self.bulk_connect.call_args_list:
            self.assertEqual(
                {
                    "button-press-event",
                    "button-release-event",
                    "drag-begin",
                    "drag-data-get",
                    "drag-end",
                },
                set(call.args[1]),
            )

    def test_vertical_layout_puts_the_indicator_first(self):
        bar = make_appbar(orientation="vertical")

        bar._create_app_group("firefox", [FakeClient()])

        _, kwargs = self.Box_mock.call_args
        self.assertEqual("horizontal", kwargs["orientation"])
        indicator = self.MultiDotIndicator_mock.return_value
        button = bar._app_groups["firefox"]["button"]
        self.assertEqual([indicator, button], kwargs["children"])

    def test_horizontal_layout_puts_the_indicator_last(self):
        bar = make_appbar(orientation="horizontal")

        bar._create_app_group("firefox", [FakeClient()])

        _, kwargs = self.Box_mock.call_args
        self.assertEqual("vertical", kwargs["orientation"])
        button = bar._app_groups["firefox"]["button"]
        self.assertEqual(
            [button, self.MultiDotIndicator_mock.return_value], kwargs["children"]
        )

    def test_grouped_and_ungrouped_entries_use_multi_dot_indicator(self):
        bar = make_appbar()

        bar._create_app_group("firefox", [FakeClient(), FakeClient()])
        bar._add_ungrouped_client(FakeClient(address="0xdead"))

        self.assertEqual(2, self.MultiDotIndicator_mock.call_count)

    def test_bookkeeping_stays_with_each_caller(self):
        bar = make_appbar()

        bar._create_app_group("firefox", [FakeClient()])
        bar._add_ungrouped_client(FakeClient(address="0xdead"))

        self.assertIn("indicator", bar._app_groups["firefox"])
        self.assertNotIn("indicator", bar._running_app_boxes["0xdead"])
        self.assertEqual(1, bar._running_app_count)

    def test_entries_are_added_to_the_dock(self):
        bar = make_appbar()

        bar._create_app_group("firefox", [FakeClient()])
        bar._add_ungrouped_client(FakeClient(address="0xdead"))

        self.assertEqual(2, bar.add.call_count)

    def test_a_client_without_an_address_is_skipped(self):
        bar = make_appbar()

        bar._add_ungrouped_client(FakeClient(address=""))

        self.assertEqual({}, bar._running_app_boxes)
        bar.add.assert_not_called()


class WorkspaceRevealTest(unittest.TestCase):
    """Intellihide follows the active workspace's window count."""

    def make_dock(self) -> dock_module.Dock:
        dock = dock_module.Dock.__new__(dock_module.Dock)
        dock.revealer = mock.Mock()
        return dock

    def test_an_empty_workspace_reveals_the_dock(self):
        dock = self.make_dock()

        dock._handle_workspace_response({"windows": 0})

        dock.revealer.set_reveal_child.assert_called_once_with(True)

    def test_a_occupied_workspace_hides_the_dock(self):
        dock = self.make_dock()

        dock._handle_workspace_response({"windows": 3})

        dock.revealer.set_reveal_child.assert_called_once_with(False)

    def test_a_failed_fetch_leaves_the_state_alone(self):
        # A malformed reply parses to {} and a dropped one to None.
        for bad in (None, {}):
            with self.subTest(data=bad):
                dock = self.make_dock()

                dock._handle_workspace_response(bad)

                dock.revealer.set_reveal_child.assert_not_called()


class BezelRowTest(unittest.TestCase):
    """Bezels flank the dock with corners that hug the attached screen edge."""

    def setUp(self):
        for name in ("Box", "Corner"):
            patcher = mock.patch.object(dock_module, name)
            setattr(self, f"{name}_mock", patcher.start())
            self.addCleanup(patcher.stop)
        self.Corner_mock.side_effect = lambda **kwargs: mock.Mock(name="corner")

    def build(self, is_vertical: bool = False, size: int = 20):
        dock_box = mock.Mock(name="dock-box")
        row = dock_module.build_bezel_row(dock_box, is_vertical=is_vertical, size=size)
        return dock_box, row

    def corners(self) -> list[dict]:
        return [call.kwargs for call in self.Corner_mock.call_args_list]

    def test_a_horizontal_dock_gets_bottom_corners_on_the_edge(self):
        self.build()

        corners = self.corners()
        self.assertEqual(
            ["bottom-right", "bottom-left"], [c["orientation"] for c in corners]
        )
        self.assertEqual(["end", "end"], [c["v_align"] for c in corners])
        self.assertEqual("h", self.Box_mock.call_args.kwargs["orientation"])

    def test_a_vertical_dock_gets_left_corners_on_the_edge(self):
        self.build(is_vertical=True)

        corners = self.corners()
        self.assertEqual(
            ["bottom-left", "top-left"], [c["orientation"] for c in corners]
        )
        self.assertEqual(["start", "start"], [c["h_align"] for c in corners])
        self.assertEqual("v", self.Box_mock.call_args.kwargs["orientation"])

    def test_the_dock_sits_between_the_two_corners(self):
        dock_box, _ = self.build()

        children = self.Box_mock.call_args.kwargs["children"]
        self.assertIs(dock_box, children[1])
        self.assertEqual(3, len(children))

    def test_the_configured_size_reaches_every_corner(self):
        self.build(size=32)

        self.assertEqual([32, 32], [c["size"] for c in self.corners()])

    def test_bezel_padding_leaves_no_gap_between_corners_and_the_dock(self):
        """The corners sit outside the padded wrapper, so its bezel axis is 0."""
        horizontal = dock_module.dock_padding(is_vertical=False, bezels=True)
        vertical = dock_module.dock_padding(is_vertical=True, bezels=True)

        self.assertEqual("padding: 20px 0 0 0;", horizontal)
        self.assertEqual("padding: 0 5px 0 0;", vertical)

    def test_padding_is_unchanged_without_bezels(self):
        self.assertEqual(
            "padding: 20px 50px 5px 50px;",
            dock_module.dock_padding(is_vertical=False, bezels=False),
        )
        self.assertEqual(
            "padding: 50px 5px 50px 20px;",
            dock_module.dock_padding(is_vertical=True, bezels=False),
        )


class SyncSchedulingTest(unittest.TestCase):
    """A pending debounce must win over an immediate sync request."""

    def make_dock(self) -> AppBar:
        dock = AppBar.__new__(AppBar)
        dock._repeaters = []
        dock._handlers = []
        dock._timeouts = {}
        dock._sync_clients = mock.Mock()
        return dock

    def test_an_event_arms_a_debounced_sync(self):
        dock = self.make_dock()

        with mock.patch.object(container.GLib, "timeout_add", return_value=7) as add:
            dock._schedule_sync_clients()

        add.assert_called_once()
        self.assertEqual(dock_module.DOCK_SYNC_DEBOUNCE_MS, add.call_args[0][0])
        dock._sync_clients.assert_not_called()

    def test_zero_delay_syncs_immediately(self):
        dock = self.make_dock()

        with mock.patch.object(container.GLib, "timeout_add") as add:
            dock._schedule_sync_clients(delay_ms=0)

        add.assert_not_called()
        dock._sync_clients.assert_called_once_with()

    def test_zero_delay_does_not_duplicate_a_pending_debounce(self):
        """_on_active_window_event asks for an immediate sync; the debounce
        already armed will deliver the same thing."""
        dock = self.make_dock()

        with mock.patch.object(container.GLib, "timeout_add", return_value=7):
            dock._schedule_sync_clients()
            dock._schedule_sync_clients(delay_ms=0)

        dock._sync_clients.assert_not_called()
        self.assertTrue(dock._has_timeout(AppBar._SYNC_TIMER))

    def test_the_debounce_fires_once_and_frees_the_key(self):
        dock = self.make_dock()

        with mock.patch.object(container.GLib, "timeout_add", return_value=7) as add:
            dock._schedule_sync_clients()
            dock._schedule_sync_clients()  # coalesces

        add.assert_called_once()
        add.call_args[0][1]()  # the main loop runs it

        dock._sync_clients.assert_called_once_with()
        self.assertFalse(dock._has_timeout(AppBar._SYNC_TIMER))


class SpecialWorkspaceFilterTest(unittest.TestCase):
    """``_process_clients`` honours ``hide_special_workspace_apps``."""

    def setUp(self):
        self.normal = {"address": "0x1000", "class": "firefox", "workspace": {"id": 2}}
        self.special = {"address": "0x2000", "class": "kitty", "workspace": {"id": -98}}
        # Hyprland >= 0.57 drops the numeric id for special workspaces.
        self.special_modern = {
            "address": "0x4000",
            "class": "org.kde.ktorrent",
            "workspace": {
                "address": "special:special",
                "type": "special",
                "name": "special:special",
            },
        }

    def make_bar(self, config: dict) -> AppBar:
        bar = AppBar.__new__(AppBar)
        bar.config = config
        bar._service = hyprland_service
        bar._group_apps = False
        bar._clients_by_address = {}
        bar._active_address = None
        bar._sync_in_progress = False
        bar._sync_ungrouped_clients = mock.Mock()
        bar._sync_grouped_clients = mock.Mock()
        return bar

    def addresses(self, bar: AppBar) -> set:
        return set(bar._clients_by_address)

    def test_special_workspace_apps_show_by_default(self):
        bar = self.make_bar({"ignored": []})

        bar._process_clients([self.normal, self.special], None)

        self.assertEqual({"0x1000", "0x2000"}, self.addresses(bar))

    def test_special_workspace_apps_are_hidden_when_enabled(self):
        bar = self.make_bar({"ignored": [], "hide_special_workspace_apps": True})

        bar._process_clients([self.normal, self.special], None)

        self.assertEqual({"0x1000"}, self.addresses(bar))

    def test_special_workspace_without_id_shows_by_default(self):
        """Regression: Hyprland 0.57 omits ``workspace.id`` for scratchpads."""
        bar = self.make_bar({"ignored": []})

        bar._process_clients([self.normal, self.special_modern], None)

        self.assertEqual({"0x1000", "0x4000"}, self.addresses(bar))

    def test_special_workspace_without_id_is_hidden_when_enabled(self):
        bar = self.make_bar({"ignored": [], "hide_special_workspace_apps": True})

        bar._process_clients([self.normal, self.special_modern], None)

        self.assertEqual({"0x1000"}, self.addresses(bar))

    def test_is_special_workspace_detects_each_format(self):
        cases = [
            ({"id": -98, "name": "special:scratch"}, True),
            ({"type": "special", "name": "special:special"}, True),
            ({"id": 2, "type": "normal", "name": "2"}, False),
            ({"id": 2, "name": "2"}, False),
        ]
        for workspace, expected in cases:
            with self.subTest(workspace=workspace):
                self.assertEqual(expected, is_special_workspace(workspace))

    def test_a_client_without_workspace_info_is_skipped(self):
        orphan = {"address": "0x3000", "class": "obs"}
        bar = self.make_bar({"ignored": []})

        bar._process_clients([self.normal, orphan], None)

        self.assertEqual({"0x1000"}, self.addresses(bar))


if __name__ == "__main__":
    unittest.main()
