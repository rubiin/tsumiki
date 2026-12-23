"""Comprehensive unit coverage for ``modules.dock``."""

import unittest
from types import SimpleNamespace
from unittest import mock

from modules import dock as dock_module
from modules.dock import AppBar, MultiDotIndicator


class FakeClient:
    """In-memory Hyprland client."""

    def __init__(
        self,
        address="0x1234",
        app_id="firefox",
        title="Firefox",
        activated=False,
        fullscreen=False,
    ):
        self.address = address
        self.app_id = app_id
        self.title = title
        self.activated = activated
        self._fullscreen = fullscreen
        self.activated_calls = []
        self.activate = mock.Mock(name="activate")
        self.close = mock.Mock(name="close")
        self.fullscreen_call = mock.Mock(name="fullscreen")
        self.unfullscreen_call = mock.Mock(name="unfullscreen")

    def get_address_str(self):
        return self.address

    def get_app_id(self):
        return self.app_id

    def get_title(self):
        return self.title

    def get_activated(self):
        return self.activated

    def set_activated(self, value):
        self.activated = value
        self.activated_calls.append(value)

    def get_fullscreen(self):
        return self._fullscreen

    def fullscreen(self):
        self.fullscreen_call()

    def unfullscreen(self):
        self.unfullscreen_call()


def bare_bar(orientation="horizontal", group_apps=False):
    bar = AppBar.__new__(AppBar)
    bar.config = {"ignored": [], "tooltip": False}
    bar.orientation = orientation
    bar.icon_size = 30
    bar._button_base_classes = ["buttons-basic", "buttons-transition", "dock-button"]
    bar._is_dragging = False
    bar._dragging_box = None
    bar._app_groups = {}
    bar._clients_by_address = {}
    bar._running_app_boxes = {}
    bar._active_address = None
    bar._running_app_count = 0
    bar._sync_in_progress = False
    bar._group_apps = group_apps
    bar._app_util = mock.Mock(name="app_util")
    bar._icon_resolver = mock.Mock(name="icon_resolver")
    bar._icon_resolver.resolve_icon_pixbuf.return_value = "pixbuf"
    bar.pinned_apps = []
    bar._pinned_app_buttons = {}
    bar.pinned_apps_container = mock.Mock(name="pinned_apps_container")
    bar.menu = mock.Mock(name="menu")
    bar.truncation_size = 20
    bar.add = mock.Mock(name="add")
    bar.remove = mock.Mock(name="remove")
    bar.reorder_child = mock.Mock(name="reorder_child")
    bar.get_children = mock.Mock(name="get_children", return_value=[])
    return bar


class MultiDotIndicatorTest(unittest.TestCase):
    """Dot sizing, clamping, and Cairo rendering."""

    def make_indicator(self, orientation="vertical", count=1, size=5, spacing=3):
        indicator = MultiDotIndicator.__new__(MultiDotIndicator)
        indicator._orientation = orientation
        indicator._count = count
        indicator._size = size
        indicator._spacing = spacing
        return indicator

    def test_constructor_initializes_state_and_registers_drawing(self):
        with (
            mock.patch.object(
                dock_module.Gtk.DrawingArea, "__init__", return_value=None
            ),
            mock.patch.object(MultiDotIndicator, "_update_size") as update_size,
            mock.patch.object(MultiDotIndicator, "connect") as connect,
        ):
            indicator = MultiDotIndicator(
                count=3, size=6, spacing=4, orientation="horizontal"
            )

        self.assertEqual(3, indicator._count)
        self.assertEqual(6, indicator._size)
        self.assertEqual(4, indicator._spacing)
        self.assertEqual("horizontal", indicator._orientation)
        update_size.assert_called_once_with()
        connect.assert_called_once_with("draw", indicator.on_draw)

    def test_vertical_size_request_stacks_dots_vertically(self):
        indicator = self.make_indicator("vertical", count=3, size=5, spacing=3)
        with mock.patch.object(indicator, "set_size_request") as set_size:
            indicator._update_size()

        set_size.assert_called_once_with(5, 21)

    def test_horizontal_size_request_places_dots_side_by_side(self):
        indicator = self.make_indicator("horizontal", count=3, size=5, spacing=3)
        with mock.patch.object(indicator, "set_size_request") as set_size:
            indicator._update_size()

        set_size.assert_called_once_with(21, 5)

    def test_set_count_clamps_to_one_through_five_and_redraws(self):
        for value, expected in [
            (-1, 1),
            (0, 1),
            (1, 1),
            (3, 3),
            (5, 5),
            (6, 5),
            (99, 5),
        ]:
            with self.subTest(value=value):
                indicator = self.make_indicator(count=1)
                with (
                    mock.patch.object(indicator, "_update_size") as update_size,
                    mock.patch.object(indicator, "queue_draw") as queue_draw,
                ):
                    indicator.set_count(value)

                self.assertEqual(expected, indicator._count)
                update_size.assert_called_once_with()
                queue_draw.assert_called_once_with()

    def test_vertical_draw_renders_centered_vertical_dots(self):
        indicator = self.make_indicator("vertical", count=3, size=5, spacing=3)
        area = object()
        cr = mock.Mock(name="cairo")
        allocation = SimpleNamespace(width=100, height=100)

        with mock.patch.object(indicator, "get_allocation", return_value=allocation):
            indicator.on_draw(area, cr)

        cr.set_source_rgb.assert_called_once_with(1.0, 1.0, 1.0)
        self.assertEqual(3, cr.arc.call_count)
        self.assertEqual(3, cr.fill.call_count)
        radius = 1.5
        for i, call in enumerate(cr.arc.call_args_list):
            self.assertEqual(50, call.args[0])
            self.assertEqual(radius + 1 + i * 8, call.args[1])
            self.assertEqual(radius, call.args[2])
            self.assertEqual(0, call.args[3])
            self.assertAlmostEqual(2 * 3.14, call.args[4])

    def test_horizontal_draw_renders_centered_horizontal_dots(self):
        indicator = self.make_indicator("horizontal", count=3, size=5, spacing=3)
        area = object()
        cr = mock.Mock(name="cairo")
        allocation = SimpleNamespace(width=100, height=100)

        with mock.patch.object(indicator, "get_allocation", return_value=allocation):
            indicator.on_draw(area, cr)

        self.assertEqual(3, cr.arc.call_count)
        radius = 1.5
        for i, call in enumerate(cr.arc.call_args_list):
            self.assertEqual(radius + 1 + i * 8, call.args[0])
            self.assertEqual(50, call.args[1])


class DockDragDropComprehensiveTest(unittest.TestCase):
    """Drag icons, payloads, state, reordering, and routing."""

    def test_drag_begin_sets_state_and_app_icon_from_correct_context(self):
        bar = bare_bar()
        image = mock.Mock(name="image")
        pixbuf = object()
        image.get_pixbuf.return_value = pixbuf
        context = SimpleNamespace(name="drag-context")  # no get_pixbuf
        box = object()
        widget = object()

        with (
            mock.patch.object(dock_module.Gtk, "drag_set_icon_pixbuf") as set_pixbuf,
            mock.patch.object(dock_module.Gtk, "drag_set_icon_name") as set_name,
        ):
            bar._on_drag_begin(widget, context, box, image)

        self.assertTrue(bar._is_dragging)
        self.assertIs(box, bar._dragging_box)
        image.get_pixbuf.assert_called_once_with()
        set_pixbuf.assert_called_once_with(context, pixbuf, 0, 0)
        set_name.assert_not_called()

    def test_drag_begin_falls_back_to_generic_icon_without_pixbuf(self):
        bar = bare_bar()
        image = mock.Mock(name="image")
        image.get_pixbuf.return_value = None
        context = object()

        with (
            mock.patch.object(dock_module.Gtk, "drag_set_icon_pixbuf") as set_pixbuf,
            mock.patch.object(dock_module.Gtk, "drag_set_icon_name") as set_name,
        ):
            bar._on_drag_begin(object(), context, object(), image)

        set_pixbuf.assert_not_called()
        set_name.assert_called_once_with(context, "application-x-executable", 0, 0)

    def test_reported_traceback_cannot_receive_drag_context_as_image(self):
        bar = bare_bar()
        button = mock.Mock(name="button")
        bar._bake_button = mock.Mock(return_value=button)
        image = mock.Mock(name="image")
        pixbuf = object()
        image.get_pixbuf.return_value = pixbuf
        context = SimpleNamespace(name="GdkWaylandDragContext")  # no get_pixbuf

        with (
            mock.patch.object(dock_module, "Box"),
            mock.patch.object(dock_module, "bulk_connect") as connect,
            mock.patch.object(dock_module.Gtk, "drag_set_icon_pixbuf") as set_pixbuf,
        ):
            bar._bake_entry(image, mock.Mock(), "drag-id", mock.Mock(), mock.Mock())
            handler = connect.call_args.args[1]["drag-begin"]
            handler(button, context)

        image.get_pixbuf.assert_called_once_with()
        set_pixbuf.assert_called_once_with(context, pixbuf, 0, 0)

    def test_drag_end_clears_drag_state(self):
        bar = bare_bar()
        bar._is_dragging = True
        bar._dragging_box = object()

        bar._on_drag_end(object(), object(), object())

        self.assertFalse(bar._is_dragging)
        self.assertIsNone(bar._dragging_box)

    def test_drag_data_get_sends_address_bytes_to_drag_target(self):
        bar = bare_bar()
        data = mock.Mock(name="data")
        target = object()
        data.get_target.return_value = target

        bar._on_drag_data_get(object(), object(), data, 0, 123, address="0xdead")

        data.set.assert_called_once_with(target, 8, b"0xdead")

    def test_drag_data_get_logs_failure_without_raising(self):
        bar = bare_bar()
        data = mock.Mock(name="data")
        data.get_target.side_effect = RuntimeError("boom")

        with mock.patch.object(dock_module.logger, "exception") as log_exception:
            bar._on_drag_data_get(object(), object(), data, 0, 123, "0xdead")

        log_exception.assert_called_once()
        data.set.assert_not_called()

    def test_drag_data_received_reorders_dragged_box_to_target_position(self):
        bar = bare_bar()
        source = object()
        target = object()
        other = object()
        bar._dragging_box = source
        bar.get_children.return_value = [target, other, source]

        bar._on_drag_data_received(target, object(), 1, 2, object(), 0, 123)

        bar.reorder_child.assert_called_once_with(source, 0)

    def test_drag_data_received_ignores_missing_or_same_source(self):
        bar = bare_bar()
        widget = object()
        for source in (None, widget):
            with self.subTest(source=source):
                bar._dragging_box = source
                bar.reorder_child.reset_mock()

                bar._on_drag_data_received(widget, object(), 0, 0, object(), 0, 0)

                bar.reorder_child.assert_not_called()

    def test_get_child_position_returns_index_or_minus_one(self):
        bar = bare_bar()
        first, second = object(), object()
        bar.get_children.return_value = [first, second]

        self.assertEqual(0, bar._get_child_position(first))
        self.assertEqual(1, bar._get_child_position(second))
        self.assertEqual(-1, bar._get_child_position(object()))

    def test_bake_entry_wires_dnd_and_builds_horizontal_entry(self):
        bar = bare_bar(orientation="horizontal")
        button = mock.Mock(name="button")
        bar._bake_button = mock.Mock(return_value=button)
        image = mock.Mock(name="image")
        indicator = mock.Mock(name="indicator")
        on_press = mock.Mock(name="on_press")
        on_release = mock.Mock(name="on_release")

        with (
            mock.patch.object(dock_module, "Box") as box_mock,
            mock.patch.object(dock_module, "bulk_connect") as connect,
        ):
            box, returned_button = bar._bake_entry(
                image, indicator, "drag-id", on_press, on_release
            )

        self.assertIs(box_mock.return_value, box)
        self.assertIs(button, returned_button)
        bar._bake_button.assert_called_once_with(image=image)
        box_kwargs = box_mock.call_args.kwargs
        self.assertEqual("vertical", box_kwargs["orientation"])
        self.assertEqual(4, box_kwargs["spacing"])
        self.assertEqual("center", box_kwargs["v_align"])
        self.assertEqual([button, indicator], box_kwargs["children"])
        signals = connect.call_args.args[1]
        self.assertEqual(
            {
                "button-press-event",
                "button-release-event",
                "drag-begin",
                "drag-data-get",
                "drag-end",
            },
            set(signals),
        )
        self.assertIs(on_press, signals["button-press-event"])
        self.assertIs(on_release, signals["button-release-event"])
        self.assertEqual(box_mock.return_value, signals["drag-begin"].keywords["box"])
        self.assertEqual(image, signals["drag-begin"].keywords["client_image"])
        self.assertEqual("drag-id", signals["drag-data-get"].keywords["address"])
        self.assertEqual(box_mock.return_value, signals["drag-end"].keywords["box"])
        button.drag_source_set.assert_called_once_with(
            start_button_mask=dock_module.Gdk.ModifierType.BUTTON1_MASK,
            targets=dock_module.DOCK_DND_TARGET,
            actions=dock_module.Gdk.DragAction.MOVE,
        )
        box_mock.return_value.drag_dest_set.assert_called_once_with(
            dock_module.Gtk.DestDefaults.ALL,
            dock_module.DOCK_DND_TARGET,
            dock_module.Gdk.DragAction.MOVE,
        )
        box_mock.return_value.connect.assert_called_once_with(
            "drag-data-received", bar._on_drag_data_received
        )

    def test_bake_entry_builds_vertical_entry(self):
        bar = bare_bar(orientation="vertical")
        button = mock.Mock(name="button")
        bar._bake_button = mock.Mock(return_value=button)
        indicator = mock.Mock(name="indicator")

        with (
            mock.patch.object(dock_module, "Box") as box_mock,
            mock.patch.object(dock_module, "bulk_connect"),
        ):
            bar._bake_entry(mock.Mock(), indicator, "id", mock.Mock(), mock.Mock())

        kwargs = box_mock.call_args.kwargs
        self.assertEqual("horizontal", kwargs["orientation"])
        self.assertEqual(0, kwargs["spacing"])
        self.assertEqual("center", kwargs["h_align"])
        self.assertEqual([indicator, button], kwargs["children"])


class DockSyncComprehensiveTest(unittest.TestCase):
    """Hyprland event sync, active state, and failure paths."""

    def test_hyprland_ready_and_event_request_sync_with_expected_delay(self):
        bar = bare_bar()
        bar._schedule_sync_clients = mock.Mock(name="schedule")

        bar._on_hyprland_ready("event", "payload")
        bar._schedule_sync_clients.assert_called_once_with(delay_ms=0)

        bar._schedule_sync_clients.reset_mock()
        bar._on_hyprland_event("event", "payload")
        bar._schedule_sync_clients.assert_called_once_with()

    def test_extract_active_address_from_event_variants(self):
        bar = bare_bar()
        cases = [
            (None, None),
            (SimpleNamespace(data=None), None),
            (SimpleNamespace(data=""), None),
            (SimpleNamespace(data=123), None),
            (SimpleNamespace(data="0x1234"), "0x1234"),
            (SimpleNamespace(data="1234"), "0x1234"),
            (SimpleNamespace(data="0x1234,0x5678"), "0x5678"),
            (SimpleNamespace(data="0x1234, 0x5678 "), "0x5678"),
            (SimpleNamespace(data="0x1234,"), "0x1234"),
            (SimpleNamespace(data=[None, "0x1234", None]), "0x1234"),
            (SimpleNamespace(data=["0x1234", "0x5678"]), "0x5678"),
            (SimpleNamespace(data=("0x1234", None, "0x5678")), "0x5678"),
            (SimpleNamespace(data=[]), None),
        ]
        for event, expected in cases:
            with self.subTest(event=event):
                self.assertEqual(
                    expected, bar._extract_active_address_from_event(event)
                )

    def test_set_active_state_toggles_only_active_class(self):
        bar = bare_bar()
        button = mock.Mock(name="button")

        bar._set_active_state(button, True)
        button.set_style_classes.assert_called_once_with(
            ["buttons-basic", "buttons-transition", "dock-button", "active"]
        )

        button.reset_mock()
        bar._set_active_state(button, False)
        button.set_style_classes.assert_called_once_with(
            ["buttons-basic", "buttons-transition", "dock-button"]
        )

    def test_apply_active_state_ungrouped_updates_clients_and_buttons(self):
        bar = bare_bar(group_apps=False)
        active = FakeClient(address="0x1", activated=True)
        inactive = FakeClient(address="0x2", activated=False)
        active_button = mock.Mock(name="active_button")
        inactive_button = mock.Mock(name="inactive_button")
        bar._clients_by_address = {"0x1": active, "0x2": inactive}
        bar._running_app_boxes = {
            "0x1": {"client": active, "button": active_button},
            "0x2": {"client": inactive, "button": inactive_button},
        }
        bar._apply_active_state("0x1")

        active_button.set_style_classes.assert_called_once_with(
            [*bar._button_base_classes, "active"]
        )
        inactive_button.set_style_classes.assert_called_once_with(
            bar._button_base_classes
        )
        self.assertEqual("0x1", bar._active_address)

    def test_apply_active_state_ungrouped_uses_updated_activation(self):
        bar = bare_bar(group_apps=False)
        first = FakeClient(address="0x1")
        second = FakeClient(address="0x2", activated=True)
        first_button = mock.Mock(name="first_button")
        second_button = mock.Mock(name="second_button")
        bar._clients_by_address = {"0x1": first, "0x2": second}
        bar._running_app_boxes = {
            "0x1": {"client": first, "button": first_button},
            "0x2": {"client": second, "button": second_button},
        }

        bar._apply_active_state("0x1")

        first_button.set_style_classes.assert_called_once_with(
            [*bar._button_base_classes, "active"]
        )
        second_button.set_style_classes.assert_called_once_with(
            bar._button_base_classes
        )

    def test_apply_active_state_grouped_updates_groups_and_tooltips(self):
        bar = bare_bar(group_apps=True)
        first = FakeClient(address="0x1", title="First")
        second = FakeClient(address="0x2", title="Second")
        third = FakeClient(address="0x3", title="Third")
        first_button = mock.Mock(name="first_button")
        second_button = mock.Mock(name="second_button")
        bar._clients_by_address = {"0x1": first, "0x2": second, "0x3": third}
        bar._app_groups = {
            "firefox": {"button": first_button, "clients": [first, second]},
            "kitty": {"button": second_button, "clients": [third]},
        }

        with mock.patch.object(dock_module, "tooltips_enabled", return_value=True):
            bar._apply_active_state("0x2")

        first_button.set_style_classes.assert_called_once_with(
            [*bar._button_base_classes, "active"]
        )
        first_button.set_tooltip_text.assert_called_once_with("Second")
        second_button.set_style_classes.assert_called_once_with(
            bar._button_base_classes
        )
        second_button.set_tooltip_text.assert_called_once_with("Third")

    def test_apply_active_state_grouped_uses_first_client_without_active(self):
        bar = bare_bar(group_apps=True)
        client = FakeClient(address="0x1", title="First")
        button = mock.Mock(name="button")
        bar._app_groups = {"firefox": {"button": button, "clients": [client]}}

        with mock.patch.object(dock_module, "tooltips_enabled", return_value=True):
            bar._apply_active_state("0xother")

        button.set_tooltip_text.assert_called_once_with("First")

    def test_apply_active_state_grouped_skips_tooltip_when_disabled_or_empty(self):
        bar = bare_bar(group_apps=True)
        client = FakeClient(address="0x1")
        button = mock.Mock(name="button")
        bar._app_groups = {
            "firefox": {"button": button, "clients": [client]},
            "empty": {"button": mock.Mock(), "clients": []},
        }

        with mock.patch.object(dock_module, "tooltips_enabled", return_value=False):
            bar._apply_active_state("0x1")

        button.set_tooltip_text.assert_not_called()

    def test_on_active_window_event_requests_sync_without_clients(self):
        bar = bare_bar()
        bar._schedule_sync_clients = mock.Mock(name="schedule")

        bar._on_active_window_event(object(), SimpleNamespace(data="0x1"))

        bar._schedule_sync_clients.assert_called_once_with(delay_ms=0)

    def test_on_active_window_event_applies_normalized_event_address(self):
        bar = bare_bar()
        bar._clients_by_address = {"0x1": FakeClient(address="0x1")}
        bar._active_address = "0xold"
        bar._apply_active_state = mock.Mock(name="apply")

        bar._on_active_window_event(object(), SimpleNamespace(data="1,0x1"))

        bar._apply_active_state.assert_called_once_with("0x1")

    def test_on_active_window_event_ignores_event_without_address_data_arg(self):
        bar = bare_bar()
        bar._clients_by_address = {"0x1": FakeClient(address="0x1")}
        bar._get_active_address = mock.Mock(name="get_active_address")

        bar._on_active_window_event(object())

        bar._get_active_address.assert_called_once()

    def test_on_active_window_event_fetches_address_when_event_has_no_address(self):
        bar = bare_bar()
        bar._clients_by_address = {"0x1": FakeClient(address="0x1")}
        bar._active_address = "0xold"
        bar._get_active_address = mock.Mock(name="get_active_address")
        bar._on_active_address_fetched = mock.Mock(name="on_fetched")

        bar._on_active_window_event(object(), SimpleNamespace(data=""))

        callback = bar._get_active_address.call_args.args[0]
        callback("0x1")
        bar._on_active_address_fetched.assert_called_once_with("0x1")

    def test_on_active_window_event_skips_unchanged_address(self):
        bar = bare_bar()
        bar._clients_by_address = {"0x1": FakeClient(address="0x1")}
        bar._active_address = "0x1"
        bar._apply_active_state = mock.Mock(name="apply")

        bar._on_active_window_event(object(), SimpleNamespace(data="0x1"))

        bar._apply_active_state.assert_not_called()

    def test_on_active_address_fetched_applies_only_changes(self):
        bar = bare_bar()
        bar._apply_active_state = mock.Mock(name="apply")
        bar._active_address = "0x1"

        bar._on_active_address_fetched("0x1")
        bar._apply_active_state.assert_not_called()

        bar._on_active_address_fetched("0x2")
        bar._apply_active_state.assert_called_once_with("0x2")

    def test_schedule_sync_clients_respects_pending_debounce(self):
        bar = bare_bar()
        bar._has_timeout = mock.Mock(return_value=True)
        bar._schedule_timeout = mock.Mock(name="schedule_timeout")
        bar._sync_clients = mock.Mock(name="sync")

        bar._schedule_sync_clients(delay_ms=0)
        bar._schedule_sync_clients(delay_ms=100)

        bar._sync_clients.assert_not_called()
        bar._schedule_timeout.assert_not_called()

    def test_schedule_sync_clients_immediate_zero_and_positive_delay(self):
        bar = bare_bar()
        bar._has_timeout = mock.Mock(return_value=False)
        bar._schedule_timeout = mock.Mock(name="schedule_timeout")
        bar._sync_clients = mock.Mock(name="sync")

        bar._schedule_sync_clients(delay_ms=0)
        bar._sync_clients.assert_called_once_with()

        bar._schedule_sync_clients(delay_ms=25)
        bar._schedule_timeout.assert_called_once_with(
            bar._SYNC_TIMER, 25, bar._run_scheduled_sync
        )

    def test_schedule_sync_clients_default_delay(self):
        bar = bare_bar()
        bar._has_timeout = mock.Mock(return_value=False)
        bar._schedule_timeout = mock.Mock(name="schedule_timeout")

        bar._schedule_sync_clients()

        bar._schedule_timeout.assert_called_once_with(
            bar._SYNC_TIMER,
            dock_module.DOCK_SYNC_DEBOUNCE_MS,
            bar._run_scheduled_sync,
        )

    def test_run_scheduled_sync_runs_once_and_returns_false(self):
        bar = bare_bar()
        bar._sync_clients = mock.Mock(name="sync")

        self.assertFalse(bar._run_scheduled_sync())
        bar._sync_clients.assert_called_once_with()

    def test_get_active_address_uses_service_and_handles_errors(self):
        bar = bare_bar()
        bar._service = mock.Mock(name="service")
        callback = mock.Mock(name="callback")

        bar._get_active_address(callback)
        bar._service.get_active_window_address_async.assert_called_once_with(callback)

        bar._service.get_active_window_address_async.side_effect = RuntimeError("boom")
        callback.reset_mock()
        with mock.patch.object(dock_module.logger, "warning") as log_warning:
            bar._get_active_address(callback)

        log_warning.assert_called_once()
        callback.assert_called_once_with(None)

    def test_sync_clients_starts_fetch_or_schedules_if_in_progress(self):
        bar = bare_bar()
        bar._fetch_clients_async = mock.Mock(name="fetch")
        bar._schedule_sync_clients = mock.Mock(name="schedule")

        bar._sync_in_progress = True
        bar._sync_clients()
        bar._schedule_sync_clients.assert_called_once_with()
        bar._fetch_clients_async.assert_not_called()

        bar._sync_in_progress = False
        bar._sync_clients()
        self.assertTrue(bar._sync_in_progress)
        bar._fetch_clients_async.assert_called_once_with()

    def test_fetch_clients_async_requests_clients_and_handles_errors(self):
        bar = bare_bar()
        bar._service = mock.Mock(name="service")

        bar._fetch_clients_async()
        bar._service.get_clients_async.assert_called_once_with(
            bar._on_raw_clients_reply
        )

        bar._service.get_clients_async.side_effect = RuntimeError("boom")
        bar._sync_in_progress = True
        with mock.patch.object(dock_module.logger, "exception") as log_exception:
            bar._fetch_clients_async()

        self.assertFalse(bar._sync_in_progress)
        log_exception.assert_called_once()

    def test_on_raw_clients_reply_handles_none_uses_active_or_fetches_address(self):
        bar = bare_bar()
        bar._process_clients = mock.Mock(name="process")

        bar._sync_in_progress = True
        bar._on_raw_clients_reply(None)
        self.assertFalse(bar._sync_in_progress)
        bar._process_clients.assert_not_called()

        raw = [{"address": "0x1"}]
        bar._sync_in_progress = True
        bar._active_address = None
        bar._get_active_address = mock.Mock(name="get_active_address")
        bar._on_raw_clients_reply(raw)
        callback = bar._get_active_address.call_args.args[0]
        callback("0x1")
        bar._process_clients.assert_called_once_with(raw, "0x1")

    def test_on_raw_clients_reply_uses_known_active_address(self):
        bar = bare_bar()
        bar._process_clients = mock.Mock(name="process")
        bar._active_address = "0x1"
        raw = [{"address": "0x1"}]

        bar._on_raw_clients_reply(raw)

        bar._process_clients.assert_called_once_with(raw, "0x1")

    def test_on_raw_clients_reply_logs_malformed_reply(self):
        bar = bare_bar()
        bar._sync_in_progress = True

        with mock.patch.object(dock_module.logger, "error") as log_error:
            bar._on_raw_clients_reply(None)

        log_error.assert_called_once()

    def test_process_clients_filters_indexes_and_routes_grouped_and_ungrouped(self):
        for group_apps in (False, True):
            with self.subTest(group_apps=group_apps):
                bar = bare_bar(group_apps=group_apps)
                bar._service = mock.Mock(name="service")
                bar._service.get_wm_clients.return_value = [FakeClient(address="0x1")]
                bar._service.index_clients.return_value = {
                    "0x1": bar._service.get_wm_clients.return_value[0]
                }
                bar._sync_grouped_clients = mock.Mock(name="sync_grouped")
                bar._sync_ungrouped_clients = mock.Mock(name="sync_ungrouped")
                bar.config = {"ignored": ["kitty"], "hide_special_workspace_apps": True}
                bar._sync_in_progress = True
                raw = [{"address": "0x1"}]

                bar._process_clients(raw, "0x1")

                bar._service.get_wm_clients.assert_called_once_with(
                    raw,
                    "0x1",
                    ignored=["kitty"],
                    hide_special=True,
                )
                bar._service.index_clients.assert_called_once_with(
                    bar._service.get_wm_clients.return_value
                )
                selected = (
                    bar._sync_grouped_clients
                    if group_apps
                    else bar._sync_ungrouped_clients
                )
                selected.assert_called_once_with(
                    bar._service.get_wm_clients.return_value
                )
                other = (
                    bar._sync_ungrouped_clients
                    if group_apps
                    else bar._sync_grouped_clients
                )
                other.assert_not_called()
                self.assertFalse(bar._sync_in_progress)
                self.assertEqual("0x1", bar._active_address)

    def test_process_clients_resets_in_progress_on_failure(self):
        bar = bare_bar()
        bar._service = mock.Mock(name="service")
        bar._service.get_wm_clients.side_effect = RuntimeError("boom")
        bar._sync_in_progress = True

        with self.assertRaisesRegex(RuntimeError, "boom"):
            bar._process_clients([], None)

        self.assertFalse(bar._sync_in_progress)


class DockMenuComprehensiveTest(unittest.TestCase):
    """Context-menu construction and callbacks."""

    def test_make_item_activates_callback(self):
        bar = bare_bar()
        callback = mock.Mock(name="callback")
        item = mock.Mock(name="menu_item")

        with mock.patch.object(
            dock_module.Gtk, "MenuItem", return_value=item
        ) as menu_item:
            result = bar._make_item("Close", callback)

        self.assertIs(item, result)
        menu_item.assert_called_once_with(label="Close")
        item.connect.assert_called_once()
        self.assertEqual("activate", item.connect.call_args.args[0])
        item.connect.call_args.args[1]("extra", "args")
        callback.assert_called_once_with()

    def test_init_menu_creates_menu_or_removes_and_destroys_children(self):
        bar = bare_bar()
        bar.menu = None
        created = mock.Mock(name="created_menu")

        with mock.patch.object(dock_module.Gtk, "Menu", return_value=created):
            bar._init_menu()

        self.assertIs(created, bar.menu)

        first, second = mock.Mock(name="first"), mock.Mock(name="second")
        bar.menu.get_children.return_value = [first, second]
        bar._init_menu()

        bar.menu.remove.assert_any_call(first)
        bar.menu.remove.assert_any_call(second)
        first.destroy.assert_called_once_with()
        second.destroy.assert_called_once_with()
        bar.menu.get_children.return_value = []
        bar._init_menu()
        self.assertEqual(2, bar.menu.remove.call_count)

    def test_build_client_submenu_items_labels_and_callbacks(self):
        for fullscreen, label in [
            (False, "Toggle Full Screen"),
            (True, "Exit Full Screen"),
        ]:
            with self.subTest(fullscreen=fullscreen):
                bar = bare_bar()
                client = FakeClient(fullscreen=fullscreen)
                bar._toggle_floating = mock.Mock(name="toggle_floating")
                bar._toggle_fullscreen = mock.Mock(name="toggle_fullscreen")
                bar._close_running_app = mock.Mock(name="close_running_app")
                bar._move_to_workspace = mock.Mock(name="move_to_workspace")
                made = []

                def make_item(item_label, callback, made=made):
                    made.append((item_label, callback))
                    return len(made) - 1

                bar._make_item = make_item
                separator = object()
                menu = mock.Mock(name="submenu")

                with (
                    mock.patch.object(dock_module.Gtk, "Menu", return_value=menu),
                    mock.patch.object(
                        dock_module.Gtk, "SeparatorMenuItem", return_value=separator
                    ),
                ):
                    result = bar._build_client_submenu(client)

                self.assertIs(menu, result)
                labels = [item_label for item_label, _ in made]
                self.assertEqual(
                    [
                        "Activate",
                        "Toggle Floating",
                        label,
                        "Close",
                        *[f"Move to Workspace {i}" for i in range(1, 9)],
                    ],
                    labels,
                )
                menu.add.assert_any_call(separator)
                self.assertEqual(13, menu.add.call_count)

                made[0][1]()
                client.activate.assert_called_once_with()
                made[1][1]()
                bar._toggle_floating.assert_called_once_with(client)
                made[2][1]()
                bar._toggle_fullscreen.assert_called_once_with(client)
                made[3][1]()
                bar._close_running_app.assert_called_once_with(client)
                for i, (_, callback) in enumerate(made[4:], start=1):
                    callback()
                    bar._move_to_workspace.assert_called_with(client, i)
                self.assertEqual(8, bar._move_to_workspace.call_count)

    def test_build_common_menu_items_pinned_unpinned_and_close_all(self):
        for pinned, pin_label, pin_action in [
            (False, "Pin", "_pin_running_app"),
            (True, "Unpin", "_unpin_app"),
        ]:
            with self.subTest(pinned=pinned):
                bar = bare_bar()
                first, second = FakeClient(address="0x1"), FakeClient(address="0x2")
                bar._check_if_pinned = mock.Mock(return_value=pinned)
                bar._close_running_app = mock.Mock(name="close")
                bar._open_new_window = mock.Mock(name="new_window")
                setattr(bar, pin_action, mock.Mock(name=pin_action))
                made = []
                bar._make_item = lambda label, callback, made=made: (
                    made.append((label, callback)) or made[-1]
                )

                items = bar._build_common_menu_items(first, [first, second])

                self.assertEqual(3, len(items))
                self.assertEqual(
                    ["Close All", pin_label, "New Window"], [label for label, _ in made]
                )
                made[0][1]()
                bar._close_running_app.assert_any_call(first)
                bar._close_running_app.assert_any_call(second)
                self.assertEqual(2, bar._close_running_app.call_count)
                bar._check_if_pinned.assert_called_once_with(first)
                made[1][1]()
                getattr(bar, pin_action).assert_called_once_with(first)
                made[2][1]()
                bar._open_new_window.assert_called_once_with(first)

    def test_build_common_menu_items_defaults_and_empty_clients(self):
        bar = bare_bar()
        client = FakeClient()
        bar._check_if_pinned = mock.Mock(return_value=False)
        bar._make_item = lambda label, callback: (label, callback)
        bar._close_running_app = mock.Mock(name="close")

        items = bar._build_common_menu_items(client)
        items[0][1]()
        bar._close_running_app.assert_called_once_with(client)

        bar._close_running_app.reset_mock()
        items = bar._build_common_menu_items(client, [])
        items[0][1]()
        bar._close_running_app.assert_called_once_with(client)

    def test_render_context_menu_instances_common_items_and_separator(self):
        bar = bare_bar()
        bar._init_menu = mock.Mock(name="init_menu")
        bar._build_client_submenu = mock.Mock(
            side_effect=lambda client: f"submenu-{client.app_id}"
        )
        menu = bar.menu
        instance_item = mock.Mock(name="instance_item")
        second_item = mock.Mock(name="second_item")
        common_one, common_two = (
            mock.Mock(name="common_one"),
            mock.Mock(name="common_two"),
        )
        separator = object()
        first, second = FakeClient(app_id="firefox"), FakeClient(app_id="kitty")

        with mock.patch.object(dock_module, "Gtk") as gtk_mock:
            menu_item = gtk_mock.MenuItem
            menu_item.side_effect = [instance_item, second_item]
            gtk_mock.SeparatorMenuItem.return_value = separator
            bar._render_context_menu(
                {
                    "instances": [
                        {"label": "Firefox", "client": first},
                        {"label": "Kitty", "client": second},
                    ],
                    "common_items": [common_one, common_two],
                }
            )

        bar._init_menu.assert_called_once_with()
        self.assertEqual(
            [mock.call(label="Firefox"), mock.call(label="Kitty")],
            menu_item.call_args_list,
        )
        instance_item.set_submenu.assert_called_once_with("submenu-firefox")
        second_item.set_submenu.assert_called_once_with("submenu-kitty")
        menu.add.assert_any_call(instance_item)
        menu.add.assert_any_call(second_item)
        menu.add.assert_any_call(separator)
        menu.add.assert_any_call(common_one)
        menu.add.assert_any_call(common_two)
        menu.show_all.assert_called_once_with()

    def test_render_context_menu_empty_spec_adds_nothing_but_shows_menu(self):
        bar = bare_bar()
        bar._init_menu = mock.Mock(name="init_menu")

        bar._render_context_menu({})

        bar.menu.show_all.assert_called_once_with()
        bar.menu.add.assert_not_called()

    def test_show_context_menu_builds_instances_truncated_titles_and_common_items(self):
        bar = bare_bar()
        bar.truncation_size = 8
        first = FakeClient(app_id="firefox", title="")
        second = FakeClient(app_id="kitty", title="A much longer title")
        bar._render_context_menu = mock.Mock(name="render")
        bar._build_common_menu_items = mock.Mock(return_value=["common"], name="common")
        bar._check_if_pinned = mock.Mock(return_value=False)

        bar._show_context_menu([first, second])

        spec = bar._render_context_menu.call_args.args[0]
        self.assertEqual(
            [
                {"label": "firefox", "client": first},
                {"label": "A muc...", "client": second},
            ],
            spec["instances"],
        )
        self.assertEqual(["common"], spec["common_items"])
        bar._build_common_menu_items.assert_called_once_with(first, [first, second])

    def test_show_context_menu_uses_app_id_when_title_empty(self):
        bar = bare_bar()
        client = FakeClient(app_id="firefox", title="")
        bar._render_context_menu = mock.Mock(name="render")
        bar._build_common_menu_items = mock.Mock(return_value=[], name="common")

        bar._show_context_menu([client])

        instance = bar._render_context_menu.call_args.args[0]["instances"][0]
        self.assertEqual("firefox", instance["label"])

    def test_show_context_menu_truncates_titles_to_configured_size(self):
        bar = bare_bar()
        bar.truncation_size = 5
        client = FakeClient(title="Firefox")
        bar._render_context_menu = mock.Mock(name="render")
        bar._build_common_menu_items = mock.Mock(return_value=[], name="common")

        bar._show_context_menu([client])

        instance = bar._render_context_menu.call_args.args[0]["instances"][0]
        self.assertEqual("Fi...", instance["label"])


class DockPresentationComprehensiveTest(unittest.TestCase):
    """Pinned apps, app actions, grouped/ungrouped sync, and rendering."""

    def test_populate_pinned_apps_clears_old_children_and_adds_new_apps(self):
        bar = bare_bar()
        old_child = mock.Mock(name="old_child")
        bar.pinned_apps_container.get_children.return_value = [old_child]
        old_pinned = mock.Mock(name="old_pinned")
        bar._pinned_app_buttons["old"] = old_pinned
        bar._add_pinned_app_button = mock.Mock(name="add_pinned")

        bar._populate_pinned_apps(["firefox", "kitty"])

        bar.pinned_apps_container.remove.assert_called_once_with(old_child)
        old_child.destroy.assert_called_once_with()
        self.assertEqual(
            {}, {k: v for k, v in bar._pinned_app_buttons.items() if k == "old"}
        )
        self.assertEqual(
            [mock.call("firefox"), mock.call("kitty")],
            bar._add_pinned_app_button.call_args_list,
        )

    def test_add_pinned_app_button_success_duplicate_and_missing_app(self):
        bar = bare_bar()
        button = mock.Mock(name="button")
        bar._bake_button = mock.Mock(return_value=button)
        app = mock.Mock(name="app", display_name="Firefox", icon_name="firefox")
        bar._app_util.find_app.return_value = app
        pixbuf = object()
        bar._icon_resolver.get_text_icon_pixbuf_by_name.return_value = pixbuf

        with mock.patch.object(dock_module, "Image") as image_mock:
            self.assertTrue(bar._add_pinned_app_button("firefox"))
            self.assertFalse(bar._add_pinned_app_button("firefox"))

        self.assertIs(button, bar._pinned_app_buttons["firefox"])
        bar.pinned_apps_container.add.assert_called_once_with(button)
        bar._app_util.find_app.assert_called_once_with("firefox")
        bar._icon_resolver.get_text_icon_pixbuf_by_name.assert_called_once_with(
            "firefox", 30
        )
        image_mock.assert_called_once_with(pixbuf=pixbuf, size=30)
        kwargs = bar._bake_button.call_args.kwargs
        self.assertEqual("pinned_app", kwargs["name"])
        self.assertEqual("Firefox", kwargs["tooltip_markup"])
        self.assertIs(image_mock.return_value, kwargs["image"])
        kwargs["on_clicked"](object(), object())
        app.launch.assert_called_once_with()

        missing = bare_bar()
        missing._app_util.find_app.return_value = None
        self.assertFalse(missing._add_pinned_app_button("missing"))
        self.assertEqual({}, missing._pinned_app_buttons)
        missing.pinned_apps_container.add.assert_not_called()

    def test_remove_pinned_app_button_removes_destroys_and_reports(self):
        bar = bare_bar()
        button = mock.Mock(name="button")
        bar._pinned_app_buttons["firefox"] = button

        self.assertTrue(bar._remove_pinned_app_button("firefox"))
        bar.pinned_apps_container.remove.assert_called_once_with(button)
        button.destroy.assert_called_once_with()
        self.assertNotIn("firefox", bar._pinned_app_buttons)
        self.assertFalse(bar._remove_pinned_app_button("firefox"))

    def test_check_if_pinned_uses_app_id_and_current_pinned_list(self):
        bar = bare_bar()
        bar.pinned_apps = ["firefox"]
        self.assertTrue(bar._check_if_pinned(FakeClient(app_id="firefox")))
        self.assertFalse(bar._check_if_pinned(FakeClient(app_id="kitty")))

    def test_open_new_window_launches_matching_app_or_warns(self):
        bar = bare_bar()
        client = FakeClient(app_id="firefox")
        app = mock.Mock(name="app")
        bar._app_util.find_app.return_value = app

        bar._open_new_window(client)
        app.launch.assert_called_once_with()

        bar._app_util.find_app.return_value = None
        with mock.patch.object(dock_module.logger, "warning") as log_warning:
            bar._open_new_window(client)
        log_warning.assert_called_once()

    def test_toggle_floating_requires_address(self):
        bar = bare_bar()
        client = FakeClient(address="0x1")

        with mock.patch.object(dock_module, "hyprland_service") as service:
            bar._toggle_floating(client)
            service.toggle_floating.assert_called_once_with("0x1")

            client.address = ""
            bar._toggle_floating(client)
            service.toggle_floating.assert_called_once_with("0x1")

    def test_toggle_fullscreen_dispatches_and_swallows_errors(self):
        bar = bare_bar()
        client = FakeClient(fullscreen=False)

        bar._toggle_fullscreen(client)
        client.fullscreen_call.assert_called_once_with()
        client.unfullscreen_call.assert_not_called()

        client.fullscreen_call.reset_mock()
        client._fullscreen = True
        bar._toggle_fullscreen(client)
        client.unfullscreen_call.assert_called_once_with()
        client.fullscreen_call.assert_not_called()

        client.get_fullscreen = mock.Mock(side_effect=RuntimeError("boom"))
        with mock.patch.object(dock_module.logger, "exception") as log_exception:
            bar._toggle_fullscreen(client)
        log_exception.assert_called_once()

    def test_move_to_workspace_requires_address_and_forwards_workspace(self):
        bar = bare_bar()
        client = FakeClient(address="0x1")

        with mock.patch.object(dock_module, "hyprland_service") as service:
            bar._move_to_workspace(client, 4)
            service.move_window_to_workspace.assert_called_once_with("0x1", 4)

            client.address = ""
            bar._move_to_workspace(client, 5)
            service.move_window_to_workspace.assert_called_once_with("0x1", 4)

    def test_close_running_app_graceful_close_short_circuits_fallback(self):
        bar = bare_bar()
        client = FakeClient(app_id="firefox")

        with mock.patch.object(dock_module, "hyprland_service") as service:
            bar._close_running_app(client)

        client.close.assert_called_once_with()
        service.close_windows_by_class.assert_not_called()

    def test_close_running_app_falls_back_to_app_class_and_swallows_errors(self):
        bar = bare_bar()
        client = FakeClient(app_id="firefox")
        client.close.side_effect = RuntimeError("graceful failed")

        with (
            mock.patch.object(dock_module, "hyprland_service") as service,
            mock.patch.object(dock_module.logger, "debug"),
            mock.patch.object(dock_module.logger, "exception") as log_exception,
        ):
            bar._close_running_app(client)
            service.close_windows_by_class.assert_called_once_with("firefox")

            service.close_windows_by_class.side_effect = RuntimeError("fallback failed")
            bar._close_running_app(client)

        self.assertEqual(2, client.close.call_count)
        log_exception.assert_called_once()

    def test_close_running_app_handles_missing_and_failing_app_id(self):
        bar = bare_bar()
        client = FakeClient(app_id="")
        client.close.side_effect = RuntimeError("nope")

        with (
            mock.patch.object(dock_module, "hyprland_service") as service,
            mock.patch.object(dock_module.logger, "debug"),
            mock.patch.object(dock_module.logger, "exception"),
        ):
            bar._close_running_app(client)
        service.close_windows_by_class.assert_not_called()

        client.get_app_id = mock.Mock(side_effect=RuntimeError("no id"))
        with (
            mock.patch.object(dock_module, "hyprland_service") as service,
            mock.patch.object(dock_module.logger, "debug"),
            mock.patch.object(dock_module.logger, "exception") as log_exception,
        ):
            bar._close_running_app(client)
        service.close_windows_by_class.assert_not_called()
        log_exception.assert_called_once()

    def test_save_pinned_apps_writes_current_list(self):
        bar = bare_bar()
        bar.pinned_apps = ["firefox", "kitty"]

        with mock.patch.object(dock_module, "write_json_file") as write_json:
            bar._save_pinned_apps()

        write_json.assert_called_once_with(
            dock_module.PINNED_APPS_FILE, ["firefox", "kitty"]
        )

    def test_pin_running_app_adds_button_and_saves_only_when_new(self):
        bar = bare_bar()
        client = FakeClient(app_id="firefox")
        bar._add_pinned_app_button = mock.Mock(name="add_pinned")
        bar._save_pinned_apps = mock.Mock(name="save")

        bar._pin_running_app(client)
        self.assertEqual(["firefox"], bar.pinned_apps)
        bar._add_pinned_app_button.assert_called_once_with("firefox")
        bar._save_pinned_apps.assert_called_once_with()

        bar._pin_running_app(client)
        self.assertEqual(["firefox"], bar.pinned_apps)
        self.assertEqual(1, bar._save_pinned_apps.call_count)

    def test_unpin_app_removes_button_and_saves_only_when_pinned(self):
        bar = bare_bar()
        client = FakeClient(app_id="firefox")
        bar.pinned_apps = ["firefox"]
        bar._remove_pinned_app_button = mock.Mock(name="remove_pinned")
        bar._save_pinned_apps = mock.Mock(name="save")

        bar._unpin_app(client)
        self.assertEqual([], bar.pinned_apps)
        bar._remove_pinned_app_button.assert_called_once_with("firefox")
        bar._save_pinned_apps.assert_called_once_with()

        bar._unpin_app(client)
        self.assertEqual(1, bar._save_pinned_apps.call_count)

    def test_get_app_id_safe_returns_none_for_missing_or_failed_ids(self):
        bar = bare_bar()
        self.assertIsNone(bar._get_app_id_safe(FakeClient(app_id="")))
        client = FakeClient(app_id="firefox")
        self.assertEqual("firefox", bar._get_app_id_safe(client))

        client.get_app_id = mock.Mock(side_effect=RuntimeError("boom"))
        with mock.patch.object(dock_module.logger, "debug"):
            self.assertIsNone(bar._get_app_id_safe(client))

    def test_activate_group_handles_empty_single_and_cycles_multiple_clients(self):
        bar = bare_bar()
        self.assertIsNone(bar._activate_group("missing"))

        only = FakeClient(address="0x1")
        bar._app_groups["firefox"] = {"clients": [only]}
        bar._activate_group("firefox")
        only.activate.assert_called_once_with()

        bar._app_groups["firefox"] = {"clients": []}
        bar._activate_group("firefox")

        clients = [FakeClient(address=f"0x{i}") for i in range(1, 5)]
        bar._app_groups["firefox"] = {"clients": clients}
        bar._activate_group("firefox")
        clients[0].activate.assert_called_once_with()

        for client in clients:
            client.activate.reset_mock()
        clients[1].activated = True
        bar._activate_group("firefox")
        clients[2].activate.assert_called_once_with()

        for client in clients:
            client.activated = False
            client.activate.reset_mock()
        clients[-1].activated = True
        bar._activate_group("firefox")
        clients[0].activate.assert_called_once_with()

    def test_create_app_group_initializes_renders_and_wires_callbacks(self):
        bar = bare_bar(orientation="horizontal")
        first, second = FakeClient(address="0x1"), FakeClient(address="0x2")
        box, button = mock.Mock(name="box"), mock.Mock(name="button")
        bar._bake_entry = mock.Mock(return_value=(box, button), name="bake_entry")
        bar._refresh_group_visuals = mock.Mock(name="refresh")
        bar._show_context_menu = mock.Mock(name="show_context_menu")
        bar._activate_group = mock.Mock(name="activate_group")

        with (
            mock.patch.object(dock_module, "Image") as image_mock,
            mock.patch.object(dock_module, "MultiDotIndicator") as indicator_mock,
        ):
            bar._create_app_group("firefox", [first, second])

        image_mock.assert_called_once_with(size=30)
        indicator_mock.assert_called_once_with(
            count=2, size=5, spacing=3, orientation="horizontal"
        )
        image, indicator, drag_id, on_press, on_release = bar._bake_entry.call_args.args
        self.assertIs(image_mock.return_value, image)
        self.assertIs(indicator_mock.return_value, indicator)
        self.assertEqual("firefox", drag_id)
        bar._bake_entry.assert_called_once()

        press_event = mock.Mock(name="press_event", button=3)
        self.assertFalse(on_press(object(), SimpleNamespace(button=1)))
        bar._show_context_menu.assert_not_called()
        self.assertTrue(on_press(object(), press_event))
        bar._show_context_menu.assert_called_once_with([first, second])
        bar.menu.popup_at_pointer.assert_called_once_with(press_event)

        self.assertTrue(on_release(object(), SimpleNamespace(button=1)))
        bar._activate_group.assert_called_once_with("firefox")
        self.assertFalse(on_release(object(), SimpleNamespace(button=3)))
        bar._is_dragging = True
        self.assertFalse(on_release(object(), SimpleNamespace(button=1)))

        group = bar._app_groups["firefox"]
        self.assertIs(box, group["box"])
        self.assertIs(button, group["button"])
        self.assertIs(indicator, group["indicator"])
        self.assertIs(image, group["image"])
        self.assertEqual([first, second], group["clients"])
        bar._refresh_group_visuals.assert_called_with("firefox")
        bar.add.assert_called_once_with(box)

    def test_create_app_group_vertical_indicator_orientation_and_empty_count(self):
        bar = bare_bar(orientation="vertical")
        bar._bake_entry = mock.Mock(return_value=(object(), object()))
        bar._refresh_group_visuals = mock.Mock()

        with (
            mock.patch.object(dock_module, "Image"),
            mock.patch.object(dock_module, "MultiDotIndicator") as indicator_mock,
        ):
            bar._create_app_group("firefox", [])

        self.assertEqual(1, indicator_mock.call_args.kwargs["count"])
        self.assertEqual("vertical", indicator_mock.call_args.kwargs["orientation"])

    def test_on_button_press_shows_context_for_existing_client_right_click(self):
        bar = bare_bar()
        client = FakeClient(address="0x1")
        bar._clients_by_address = {"0x1": client}
        bar._show_context_menu = mock.Mock(name="show_context_menu")
        event = SimpleNamespace(button=3)

        self.assertTrue(bar._on_button_press(object(), event, "0x1"))
        bar._show_context_menu.assert_called_once_with([client])
        bar.menu.popup_at_pointer.assert_called_once_with(event)

        self.assertFalse(
            bar._on_button_press(object(), SimpleNamespace(button=1), "0x1")
        )
        self.assertFalse(bar._on_button_press(object(), event, "0xother"))
        self.assertFalse(
            bar._on_button_press(object(), SimpleNamespace(button=3), "0xother")
        )

    def test_on_button_release_activates_left_click_when_not_dragging(self):
        bar = bare_bar()
        client = FakeClient(address="0x1")
        bar._clients_by_address = {"0x1": client}

        self.assertTrue(
            bar._on_button_release(object(), SimpleNamespace(button=1), "0x1")
        )
        client.activate.assert_called_once_with()

        client.activate.reset_mock()
        bar._is_dragging = True
        self.assertFalse(
            bar._on_button_release(object(), SimpleNamespace(button=1), "0x1")
        )
        self.assertFalse(
            bar._on_button_release(object(), SimpleNamespace(button=3), "0x1")
        )
        self.assertFalse(
            bar._on_button_release(object(), SimpleNamespace(button=1), "0xother")
        )
        client.activate.assert_not_called()

    def test_refresh_group_visuals_handles_missing_and_empty_groups(self):
        bar = bare_bar()
        bar._refresh_group_visuals("missing")
        bar._app_groups["firefox"] = {"clients": []}

        bar._refresh_group_visuals("firefox")

        self.assertEqual({"clients": []}, bar._app_groups["firefox"])

    def test_refresh_group_visuals_loads_icon_updates_indicator_title_and_active(self):
        bar = bare_bar()
        first = FakeClient(address="0x1", title="First", activated=False)
        second = FakeClient(address="0x2", title="Second", activated=True)
        button = mock.Mock(name="button")
        image = mock.Mock(name="image")
        indicator = mock.Mock(name="indicator")
        bar._app_groups["firefox"] = {
            "button": button,
            "image": image,
            "indicator": indicator,
            "clients": [first, second],
        }
        bar._icon_resolver.resolve_icon_pixbuf.return_value = "pixbuf"

        with mock.patch.object(dock_module, "tooltips_enabled", return_value=True):
            bar._refresh_group_visuals("firefox")

        indicator.set_count.assert_called_once_with(2)
        image.set_from_pixbuf.assert_called_once_with("pixbuf")
        bar._icon_resolver.resolve_icon_pixbuf.assert_called_once_with("firefox", 30)
        self.assertTrue(bar._app_groups["firefox"]["_icon_loaded"])
        button.set_tooltip_text.assert_called_once_with("Second")
        button.set_style_classes.assert_called_once_with(
            [*bar._button_base_classes, "active"]
        )

        indicator.set_count.reset_mock()
        image.set_from_pixbuf.reset_mock()
        button.set_tooltip_text.reset_mock()
        button.set_style_classes.reset_mock()
        bar._refresh_group_visuals("firefox")
        image.set_from_pixbuf.assert_not_called()
        button.set_tooltip_text.assert_not_called()
        button.set_style_classes.assert_called_once_with(
            [*bar._button_base_classes, "active"]
        )

    def test_refresh_group_visuals_uses_first_client_and_disabled_tooltips(self):
        bar = bare_bar()
        client = FakeClient(address="0x1", title="First")
        button = mock.Mock(name="button")
        bar._app_groups["firefox"] = {
            "button": button,
            "image": mock.Mock(),
            "indicator": mock.Mock(),
            "clients": [client],
            "_icon_loaded": True,
            "_tooltip": "First",
        }

        with mock.patch.object(dock_module, "tooltips_enabled", return_value=False):
            bar._refresh_group_visuals("firefox")

        button.set_tooltip_text.assert_called_once_with(None)
        self.assertIsNone(bar._app_groups["firefox"]["_tooltip"])

    def test_refresh_group_visuals_avoids_unchanged_tooltip(self):
        bar = bare_bar()
        client = FakeClient(title="First")
        button = mock.Mock(name="button")
        bar._app_groups["firefox"] = {
            "button": button,
            "image": mock.Mock(),
            "indicator": mock.Mock(),
            "clients": [client],
            "_icon_loaded": True,
            "_tooltip": "First",
        }

        with mock.patch.object(dock_module, "tooltips_enabled", return_value=True):
            bar._refresh_group_visuals("firefox")

        button.set_tooltip_text.assert_not_called()

    def test_sync_grouped_clients_adds_updates_removes_and_clears_ungrouped(self):
        bar = bare_bar(group_apps=True)
        old_box = mock.Mock(name="old_box")
        bar._app_groups["old"] = {"box": old_box, "clients": []}
        stale_box = mock.Mock(name="stale_box")
        bar._app_groups["stale"] = {"box": stale_box, "clients": []}
        bar._app_groups["firefox"] = {"box": mock.Mock(), "clients": []}
        ungrouped_box = mock.Mock(name="ungrouped_box")
        bar._running_app_boxes["0x1"] = {"box": ungrouped_box}
        bar._running_app_count = 1
        created_box = mock.Mock(name="created_box")
        created = []

        def create(app_id, clients):
            created.append((app_id, clients))
            bar._app_groups[app_id] = {"box": created_box, "clients": clients}

        bar._create_app_group = create
        bar._refresh_group_visuals = mock.Mock(name="refresh")
        kitty_client = FakeClient(app_id="kitty")
        firefox_client = FakeClient(app_id="firefox")

        bar._sync_grouped_clients([firefox_client, kitty_client])

        bar.remove.assert_any_call(old_box)
        old_box.destroy.assert_called_once_with()
        bar.remove.assert_any_call(stale_box)
        stale_box.destroy.assert_called_once_with()
        self.assertNotIn("old", bar._app_groups)
        self.assertNotIn("stale", bar._app_groups)
        self.assertIn("firefox", bar._app_groups)
        self.assertIn("kitty", bar._app_groups)
        self.assertNotIn("0x1", bar._running_app_boxes)
        ungrouped_box.destroy.assert_called_once_with()
        self.assertEqual(0, bar._running_app_count)
        self.assertEqual([firefox_client], bar._app_groups["firefox"]["clients"])
        bar._refresh_group_visuals.assert_any_call("firefox")
        self.assertIn(("kitty", [kitty_client]), created)

    def test_add_ungrouped_client_creates_entry_loads_icon_and_wires_callbacks(self):
        bar = bare_bar(orientation="horizontal")
        client = FakeClient(address="0xdead", app_id="firefox", title="Firefox")
        box, button = mock.Mock(name="box"), mock.Mock(name="button")
        bar._bake_entry = mock.Mock(return_value=(box, button), name="bake_entry")
        bar._on_button_press = mock.Mock(name="on_button_press")
        bar._on_button_release = mock.Mock(name="on_button_release")
        bar._icon_resolver.resolve_icon_pixbuf.return_value = "pixbuf"

        with (
            mock.patch.object(dock_module, "Image") as image_mock,
            mock.patch.object(dock_module, "MultiDotIndicator") as indicator_mock,
        ):
            bar._add_ungrouped_client(client)

        image_mock.return_value.set_from_pixbuf.assert_called_once_with("pixbuf")
        bar._icon_resolver.resolve_icon_pixbuf.assert_called_once_with("firefox", 30)
        image, indicator, address, on_press, on_release = bar._bake_entry.call_args.args
        self.assertIs(image_mock.return_value, image)
        self.assertIs(indicator_mock.return_value, indicator)
        self.assertEqual("0xdead", address)

        widget = object()
        press_event = SimpleNamespace(button=1)
        release_event = SimpleNamespace(button=1)
        on_press(widget, press_event)
        on_release(widget, release_event)
        bar._on_button_press.assert_called_once_with(widget, press_event, "0xdead")
        bar._on_button_release.assert_called_once_with(widget, release_event, "0xdead")

        entry = bar._running_app_boxes["0xdead"]
        self.assertEqual(
            {
                "box": box,
                "button": button,
                "image": image,
                "client": client,
                "_app_id": "firefox",
                "_tooltip": None,
            },
            entry,
        )
        self.assertEqual(1, bar._running_app_count)
        bar.add.assert_called_once_with(box)

    def test_add_ungrouped_client_skips_missing_address(self):
        bar = bare_bar()
        bar._bake_entry = mock.Mock(name="bake_entry")

        with mock.patch.object(dock_module, "Image"):
            bar._add_ungrouped_client(FakeClient(address=""))

        bar._bake_entry.assert_not_called()
        self.assertEqual({}, bar._running_app_boxes)
        self.assertEqual(0, bar._running_app_count)
        bar.add.assert_not_called()

    def test_clear_grouped_clients_removes_destroys_and_empties(self):
        bar = bare_bar()
        first_box, second_box = mock.Mock(name="first"), mock.Mock(name="second")
        bar._app_groups = {"firefox": {"box": first_box}, "kitty": {"box": second_box}}

        bar._clear_grouped_clients()

        self.assertEqual({}, bar._app_groups)
        bar.remove.assert_any_call(first_box)
        bar.remove.assert_any_call(second_box)
        first_box.destroy.assert_called_once_with()
        second_box.destroy.assert_called_once_with()

    def test_sync_ungrouped_clients_adds_updates_removes_and_clears_groups(self):
        bar = bare_bar(group_apps=True)
        grouped_box = mock.Mock(name="grouped_box")
        bar._app_groups["firefox"] = {"box": grouped_box}
        stale_box = mock.Mock(name="stale_box")
        bar._running_app_boxes["0xold"] = {
            "box": stale_box,
            "client": FakeClient(address="0xold"),
        }
        bar._running_app_count = 1
        existing_client = FakeClient(
            address="0x1", app_id="firefox", title="Old", activated=False
        )
        existing_box, existing_button, existing_image = (
            mock.Mock(),
            mock.Mock(),
            mock.Mock(),
        )
        bar._running_app_boxes["0x1"] = {
            "box": existing_box,
            "button": existing_button,
            "image": existing_image,
            "client": existing_client,
            "_app_id": "firefox",
            "_tooltip": "Old",
        }
        bar._running_app_count = 2
        new_client = FakeClient(
            address="0x2", app_id="kitty", title="Kitty", activated=True
        )
        updated_client = FakeClient(
            address="0x1", app_id="kitty", title="New", activated=True
        )
        bar._icon_resolver.resolve_icon_pixbuf.return_value = None
        bar._bake_entry = mock.Mock(
            return_value=(mock.Mock(name="new_box"), mock.Mock(name="new_button")),
            name="bake_entry",
        )

        with mock.patch.object(dock_module, "tooltips_enabled", return_value=True):
            bar._sync_ungrouped_clients([updated_client, new_client])

        self.assertEqual({}, bar._app_groups)
        grouped_box.destroy.assert_called_once_with()
        self.assertNotIn("0xold", bar._running_app_boxes)
        stale_box.destroy.assert_called_once_with()
        self.assertIn("0x1", bar._running_app_boxes)
        self.assertIn("0x2", bar._running_app_boxes)
        self.assertIs(updated_client, bar._running_app_boxes["0x1"]["client"])
        self.assertEqual("kitty", bar._running_app_boxes["0x1"]["_app_id"])
        existing_image.set_from_pixbuf.assert_called_once_with(None)
        self.assertEqual("New", bar._running_app_boxes["0x1"]["_tooltip"])
        existing_button.set_tooltip_text.assert_called_once_with("New")
        self.assertEqual(2, bar._running_app_count)

    def test_sync_ungrouped_clients_skips_blank_addresses_and_disables_tooltips(self):
        bar = bare_bar()
        existing_client = FakeClient(address="0x1", title="Old", activated=True)
        button = mock.Mock(name="button")
        bar._running_app_boxes["0x1"] = {
            "box": mock.Mock(),
            "button": button,
            "image": mock.Mock(),
            "client": existing_client,
            "_app_id": "firefox",
            "_tooltip": "Old",
        }
        bar._running_app_count = 1
        blank = FakeClient(address="", app_id="kitty")
        updated = FakeClient(
            address="0x1", app_id="firefox", title="New", activated=False
        )

        with mock.patch.object(dock_module, "tooltips_enabled", return_value=False):
            bar._sync_ungrouped_clients([blank, updated])

        self.assertEqual(1, bar._running_app_count)
        self.assertNotIn("", bar._running_app_boxes)
        self.assertEqual(None, bar._running_app_boxes["0x1"]["_tooltip"])
        button.set_tooltip_text.assert_called_once_with(None)


class DockPresentationHelpersTest(unittest.TestCase):
    """Small rendering helpers."""

    def test_dock_padding_all_orientation_and_bezel_cases(self):
        cases = [
            (False, False, "padding: 20px 50px 5px 50px;"),
            (False, True, "padding: 20px 0 0 0;"),
            (True, False, "padding: 50px 5px 50px 20px;"),
            (True, True, "padding: 0 5px 0 0;"),
        ]
        for is_vertical, bezels, expected in cases:
            with self.subTest(is_vertical=is_vertical, bezels=bezels):
                self.assertEqual(
                    expected,
                    dock_module.dock_padding(is_vertical=is_vertical, bezels=bezels),
                )

    def test_bezel_corner_passes_orientation_size_and_alignment(self):
        with mock.patch.object(dock_module, "Corner") as corner:
            result = dock_module._bezel_corner("bottom-left", 12, {"v_align": "end"})

        self.assertIs(corner.return_value, result)
        corner.assert_called_once_with(
            name="dock-bezel", orientation="bottom-left", size=12, v_align="end"
        )

    def test_build_bezel_row_variants(self):
        for is_vertical in (False, True):
            with self.subTest(is_vertical=is_vertical):
                dock_box = mock.Mock(name="dock_box")
                with (
                    mock.patch.object(dock_module, "Box") as box_mock,
                    mock.patch.object(
                        dock_module, "Corner", side_effect=lambda **kw: kw
                    ),
                ):
                    result = dock_module.build_bezel_row(
                        dock_box, is_vertical=is_vertical, size=12
                    )

                self.assertIs(box_mock.return_value, result)
                kwargs = box_mock.call_args.kwargs
                self.assertEqual("dock-bezels", kwargs["name"])
                self.assertEqual(0, kwargs["spacing"])
                self.assertEqual("v" if is_vertical else "h", kwargs["orientation"])
                children = kwargs["children"]
                self.assertEqual(3, len(children))
                self.assertIs(dock_box, children[1])
                self.assertEqual(12, children[0]["size"])
                self.assertEqual(12, children[2]["size"])


class AppBarComprehensiveTest(unittest.TestCase):
    """AppBar construction, lazy services, launcher, and button factory."""

    def test_constructor_horizontal_defaults_and_handlers(self):
        config = {
            "icon_size": 32,
            "group_apps": False,
            "show_launcher": False,
        }
        parent = SimpleNamespace(config=config)
        service = mock.Mock(name="service")
        service.connection.ready = True

        with (
            mock.patch.object(
                dock_module.BoxWidget, "__init__", return_value=None
            ) as super_init,
            mock.patch.object(AppBar, "add") as add,
            mock.patch.object(dock_module, "Box") as box_mock,
            mock.patch.object(dock_module, "Button"),
            mock.patch.object(dock_module, "Image"),
            mock.patch.object(
                dock_module, "read_json_file", return_value=["firefox"]
            ) as read_json,
            mock.patch.object(dock_module, "IconResolver"),
            mock.patch.object(dock_module, "hyprland_service", service),
            mock.patch.object(AppBar, "_register_handlers") as register_handlers,
            mock.patch.object(AppBar, "_populate_pinned_apps") as populate_pinned,
            mock.patch.object(AppBar, "_sync_clients") as sync_clients,
        ):
            appbar = AppBar(parent)

        self.assertIs(parent, appbar._parent)
        self.assertFalse(appbar._is_dragging)
        self.assertIsNone(appbar._dragging_box)
        self.assertIsNone(appbar._app_util)
        self.assertIs(config, appbar.config)
        self.assertIsNone(appbar.menu)
        self.assertIsNone(appbar.launcher)
        self.assertEqual(32, appbar.icon_size)
        self.assertEqual("horizontal", appbar.orientation)
        self.assertFalse(appbar._group_apps)
        self.assertFalse(appbar.show_launcher)
        self.assertEqual("first", appbar.launcher_position)
        self.assertEqual(20, appbar.truncation_size)
        self.assertEqual({}, appbar._app_groups)
        self.assertEqual({}, appbar._clients_by_address)
        self.assertEqual({}, appbar._running_app_boxes)
        self.assertIsNone(appbar._active_address)
        self.assertEqual(0, appbar._running_app_count)
        self.assertFalse(appbar._sync_in_progress)
        self.assertEqual(["firefox"], appbar.pinned_apps)
        self.assertEqual({}, appbar._pinned_app_buttons)
        self.assertEqual(
            ["buttons-basic", "buttons-transition", "dock-button"],
            appbar._button_base_classes,
        )
        self.assertIs(service, appbar._service)
        self.assertIs(service.connection, appbar._hyprland_connection)
        read_json.assert_called_once_with(dock_module.PINNED_APPS_FILE)
        populate_pinned.assert_called_once_with(["firefox"])
        sync_clients.assert_called_once_with()

        super_kwargs = super_init.call_args.kwargs
        self.assertEqual(10, super_kwargs["spacing"])
        self.assertEqual("horizontal", super_kwargs["orientation"])
        self.assertEqual("dock-bar", super_kwargs["name"])
        self.assertEqual(
            [
                "window-basic",
                "sleek-border",
                "dock-horizontal",
            ],
            super_kwargs["style_classes"],
        )
        self.assertGreaterEqual(add.call_count, 1)
        pinned_container = box_mock.return_value
        add.assert_any_call(pinned_container)

        handlers = register_handlers.call_args_list[0].args[1]
        self.assertIs(service.connection, register_handlers.call_args_list[0].args[0])
        self.assertEqual(
            {
                "event::openwindow": appbar._on_hyprland_event,
                "event::closewindow": appbar._on_hyprland_event,
                "event::movewindow": appbar._on_hyprland_event,
                "event::activewindow": appbar._on_active_window_event,
                "event::activewindowv2": appbar._on_active_window_event,
                "event::windowtitle": appbar._on_hyprland_event,
            },
            handlers,
        )

    def test_constructor_vertical_show_launcher_and_bezels(self):
        parent = SimpleNamespace(
            config={
                "orientation": "vertical",
                "show_launcher": True,
                "bezels": True,
                "icon_size": 24,
            }
        )
        service = mock.Mock(name="service")
        service.connection.ready = False

        with (
            mock.patch.object(
                dock_module.BoxWidget, "__init__", return_value=None
            ) as super_init,
            mock.patch.object(AppBar, "add") as add,
            mock.patch.object(dock_module, "Box"),
            mock.patch.object(dock_module, "Button") as button_mock,
            mock.patch.object(dock_module, "Image") as image_mock,
            mock.patch.object(dock_module, "read_json_file", return_value=None),
            mock.patch.object(dock_module, "IconResolver"),
            mock.patch.object(dock_module, "hyprland_service", service),
            mock.patch.object(
                dock_module, "get_symbolic_icon", return_value="app-grid"
            ),
            mock.patch.object(AppBar, "_register_handlers") as register_handlers,
            mock.patch.object(AppBar, "_populate_pinned_apps") as populate_pinned,
            mock.patch.object(AppBar, "_sync_clients") as sync_clients,
        ):
            appbar = AppBar(parent)

        self.assertEqual("vertical", appbar.orientation)
        self.assertEqual(24, appbar.icon_size)
        kwargs = super_init.call_args.kwargs
        self.assertEqual("vertical", kwargs["orientation"])
        self.assertIn("dock-vertical", kwargs["style_classes"])
        self.assertIn("dock-bezels", kwargs["style_classes"])
        self.assertEqual("vertical", kwargs["orientation"])

        launcher_button = button_mock.return_value
        launcher_image = image_mock.return_value
        launcher_kwargs = button_mock.call_args.kwargs
        self.assertEqual("margin-bottom: 8px;", launcher_kwargs["style"])
        self.assertEqual(launcher_kwargs["image"], launcher_image)
        self.assertEqual(
            appbar.on_launcher_clicked, launcher_kwargs["on_button_press_event"]
        )
        launcher_image_call = image_mock.call_args.kwargs
        self.assertEqual("app-grid", launcher_image_call["icon_name"])
        self.assertEqual(24, launcher_image_call["icon_size"])
        add.assert_any_call(launcher_button)
        populate_pinned.assert_called_once_with([])

        self.assertIn(
            {"event::ready": appbar._on_hyprland_ready},
            [call.args[1] for call in register_handlers.call_args_list[1:]]
            if len(register_handlers.call_args_list) > 1
            else [],
        )
        second = register_handlers.call_args_list[1]
        self.assertEqual({"event::ready": appbar._on_hyprland_ready}, second.args[1])
        sync_clients.assert_not_called()

    def test_constructor_horizontal_launcher_style_and_disabled_launcher(self):
        parent = SimpleNamespace(config={"show_launcher": True})
        service = mock.Mock(name="service")
        service.connection.ready = True

        with (
            mock.patch.object(dock_module.BoxWidget, "__init__", return_value=None),
            mock.patch.object(AppBar, "add"),
            mock.patch.object(dock_module, "Box"),
            mock.patch.object(dock_module, "Button") as button_mock,
            mock.patch.object(dock_module, "Image"),
            mock.patch.object(dock_module, "read_json_file", return_value=[]),
            mock.patch.object(dock_module, "IconResolver"),
            mock.patch.object(dock_module, "hyprland_service", service),
            mock.patch.object(
                dock_module, "get_symbolic_icon", return_value="app-grid"
            ),
            mock.patch.object(AppBar, "_register_handlers"),
            mock.patch.object(AppBar, "_populate_pinned_apps"),
            mock.patch.object(AppBar, "_sync_clients"),
        ):
            AppBar(parent)

        self.assertEqual("margin-right: 8px;", button_mock.call_args.kwargs["style"])

    def test_constructor_show_launcher_false_does_not_create_launcher(self):
        parent = SimpleNamespace(config={"show_launcher": False})
        service = mock.Mock(name="service")
        service.connection.ready = True

        with (
            mock.patch.object(dock_module.BoxWidget, "__init__", return_value=None),
            mock.patch.object(AppBar, "add"),
            mock.patch.object(dock_module, "Box"),
            mock.patch.object(dock_module, "Button") as button_mock,
            mock.patch.object(dock_module, "Image"),
            mock.patch.object(dock_module, "read_json_file", return_value=[]),
            mock.patch.object(dock_module, "IconResolver"),
            mock.patch.object(dock_module, "hyprland_service", service),
            mock.patch.object(AppBar, "_register_handlers"),
            mock.patch.object(AppBar, "_populate_pinned_apps"),
            mock.patch.object(AppBar, "_sync_clients"),
        ):
            AppBar(parent)

        button_mock.assert_not_called()

    def test_app_util_lazy_loads_once(self):
        bar = bare_bar()
        bar._app_util = None
        created = mock.Mock(name="app_util")

        with mock.patch.object(
            dock_module, "AppUtils", return_value=created
        ) as app_utils:
            self.assertIs(created, bar.app_util)
            self.assertIs(created, bar.app_util)

        app_utils.assert_called_once_with()

    def test_on_launcher_clicked_reuses_launcher_and_toggles(self):
        bar = bare_bar()
        launcher = mock.Mock(name="launcher")
        bar.launcher = launcher

        bar.on_launcher_clicked(object(), object())
        launcher.toggle.assert_called_once_with()

    def test_on_launcher_clicked_creates_launcher_when_missing(self):
        bar = bare_bar()
        bar.launcher = None

        with mock.patch("modules.launcher.Launcher") as launcher_cls:
            bar.on_launcher_clicked()

        launcher_cls.assert_called_once_with(dock_module.tsumiki_config)
        launcher_cls.return_value.toggle.assert_called_once_with()
        self.assertIs(launcher_cls.return_value, bar.launcher)

    def test_bake_button_adds_dock_styles_and_forwards_kwargs(self):
        bar = bare_bar()
        kwargs = {"name": "pinned_app", "image": object()}

        with mock.patch.object(dock_module, "Button") as button:
            result = bar._bake_button(**kwargs)

        self.assertIs(button.return_value, result)
        button.assert_called_once_with(
            style_classes=["buttons-basic", "buttons-transition", "dock-button"],
            **kwargs,
        )


class DockComprehensiveTest(unittest.TestCase):
    """Top-level Dock construction, visibility, and workspace checks."""

    def construct_dock(self, dock_config=None, orientation="horizontal"):
        config = {"modules": {"dock": dock_config or {}}}
        with (
            mock.patch.object(
                dock_module.BaseWindow, "__init__", return_value=None
            ) as super_init,
            mock.patch.object(dock_module, "AppBar") as app_bar,
            mock.patch.object(dock_module, "Box") as box_mock,
            mock.patch.object(dock_module, "Revealer") as revealer,
            mock.patch.object(dock_module, "CenterBox") as centerbox,
            mock.patch.object(dock_module, "EventBox") as eventbox,
            mock.patch.object(dock_module, "build_bezel_row") as build_bezel,
            mock.patch.object(dock_module, "hyprland_service") as service,
            mock.patch.object(
                dock_module.Dock, "_register_handlers"
            ) as register_handlers,
            mock.patch.object(
                dock_module.Dock, "_check_for_windows"
            ) as check_for_windows,
        ):
            dock = dock_module.Dock(config)
            captures = {
                "super_init": super_init,
                "app_bar": app_bar,
                "box": box_mock,
                "revealer": revealer,
                "centerbox": centerbox,
                "eventbox": eventbox,
                "build_bezel_row": build_bezel,
                "service": service,
                "register_handlers": register_handlers,
                "check_for_windows": check_for_windows,
            }
        return dock, captures

    def test_horizontal_always_show_defaults(self):
        dock, captures = self.construct_dock()

        revealer = captures["revealer"].return_value
        appbar = captures["app_bar"].return_value
        captures["app_bar"].assert_called_once_with(dock)
        self.assertIs(appbar, dock._app_bar)
        self.assertFalse(dock.bezels)
        self.assertEqual({}, dock.config)

        inner_box = captures["box"].return_value
        inner_box_kwargs = captures["box"].call_args_list[0].kwargs
        self.assertEqual([appbar], inner_box_kwargs["children"])
        self.assertEqual("padding: 20px 50px 5px 50px;", inner_box_kwargs["style"])
        captures["build_bezel_row"].assert_not_called()

        revealer_kwargs = captures["revealer"].call_args.kwargs
        self.assertEqual(inner_box, revealer_kwargs["child"])
        self.assertEqual(500, revealer_kwargs["transition_duration"])
        self.assertEqual("slide-up", revealer_kwargs["transition_type"])
        revealer.set_reveal_child.assert_called_once_with(True)
        captures["centerbox"].assert_not_called()
        captures["eventbox"].assert_not_called()

        super_kwargs = captures["super_init"].call_args.kwargs
        self.assertEqual("top", super_kwargs["layer"])
        self.assertEqual("bottom-center", super_kwargs["anchor"])
        self.assertEqual(revealer, super_kwargs["child"])
        self.assertEqual("dock", super_kwargs["name"])
        self.assertEqual("dock", super_kwargs["title"])
        captures["register_handlers"].assert_not_called()
        captures["check_for_windows"].assert_not_called()

    def test_vertical_bezels_and_explicit_always_show(self):
        config = {
            "orientation": "vertical",
            "bezels": True,
            "bezel_size": 12,
            "layer": "overlay",
            "anchor": "center-left",
            "behavior": "always_show",
            "show_when_no_windows": True,
        }
        dock, captures = self.construct_dock(config)

        self.assertTrue(dock.bezels)
        inner_box = captures["box"].return_value
        build_kwargs = captures["build_bezel_row"].call_args.kwargs
        self.assertIs(inner_box, captures["build_bezel_row"].call_args.args[0])
        self.assertEqual(True, build_kwargs["is_vertical"])
        self.assertEqual(12, build_kwargs["size"])
        self.assertEqual(
            "padding: 0 5px 0 0;", captures["box"].call_args_list[0].kwargs["style"]
        )
        revealer_kwargs = captures["revealer"].call_args.kwargs
        self.assertEqual("slide-right", revealer_kwargs["transition_type"])
        self.assertIs(
            captures["build_bezel_row"].return_value,
            revealer_kwargs["child"],
        )
        super_kwargs = captures["super_init"].call_args.kwargs
        self.assertEqual("overlay", super_kwargs["layer"])
        self.assertEqual("center-left", super_kwargs["anchor"])
        captures[
            "register_handlers"
        ].assert_not_called()  # always_show, not intellihide

    def test_intellihide_vertical_event_wiring_and_leave_behavior(self):
        config = {
            "orientation": "vertical",
            "behavior": "intellihide",
            "show_when_no_windows": True,
        }
        dock, captures = self.construct_dock(config)

        revealer = captures["revealer"].return_value
        centerbox = captures["centerbox"].return_value
        eventbox = captures["eventbox"].return_value
        event_kwargs = captures["eventbox"].call_args.kwargs
        center_kwargs = captures["centerbox"].call_args.kwargs

        revealer.set_reveal_child.assert_not_called()
        self.assertEqual(["enter-notify", "leave-notify"], event_kwargs["events"])
        self.assertIs(centerbox, event_kwargs["child"])
        self.assertEqual(eventbox, captures["super_init"].call_args.kwargs["child"])
        self.assertEqual("vertical", center_kwargs["orientation"])
        self.assertEqual(
            "slide-right", captures["revealer"].call_args.kwargs["transition_type"]
        )
        self.assertEqual(
            "center-left", captures["super_init"].call_args.kwargs["anchor"]
        )
        self.assertEqual(captures["service"].connection, dock._hyprland_connection)
        check_for_windows = captures["check_for_windows"]
        handlers = captures["register_handlers"].call_args.args[1]
        self.assertIs(
            captures["service"].connection,
            captures["register_handlers"].call_args.args[0],
        )
        self.assertEqual(
            {
                "event::workspace": check_for_windows,
                "event::closewindow": check_for_windows,
                "event::openwindow": check_for_windows,
                "event::movewindow": check_for_windows,
            },
            handlers,
        )
        check_for_windows.assert_called_once_with()

        event_kwargs["on_enter_notify_event"]("widget", "event")
        revealer.set_reveal_child.assert_called_once_with(True)

        appbar = captures["app_bar"].return_value
        appbar._is_dragging = False
        event_kwargs["on_leave_notify_event"]("widget", "event")
        revealer.set_reveal_child.assert_called_with(False)

    def test_intellihide_centerbox_horizontal_and_default_behavior_mismatch(self):
        _dock, captures = self.construct_dock(
            {"behavior": "intellihide", "orientation": "horizontal"}
        )
        center_kwargs = captures["centerbox"].call_args.kwargs
        self.assertEqual("horizontal", center_kwargs["orientation"])
        self.assertIsNotNone(center_kwargs["start_children"])
        self.assertIsNotNone(center_kwargs["center_children"])

        _no_windows_dock, no_windows_captures = self.construct_dock(
            {"show_when_no_windows": True}
        )
        no_windows_captures["register_handlers"].assert_not_called()

    def test_on_leave_notify_respects_dragging(self):
        for dragging, expected_calls in [(False, [mock.call(False)]), (True, [])]:
            with self.subTest(dragging=dragging):
                dock = dock_module.Dock.__new__(dock_module.Dock)
                dock.revealer = mock.Mock(name="revealer")
                dock._app_bar = SimpleNamespace(_is_dragging=dragging)

                dock._on_leave_notify()

                self.assertEqual(
                    expected_calls, dock.revealer.set_reveal_child.call_args_list
                )

    def test_check_for_windows_requests_active_workspace_and_handles_errors(self):
        dock = dock_module.Dock.__new__(dock_module.Dock)
        dock._handle_workspace_response = mock.Mock(name="handle")

        with mock.patch.object(dock_module, "hyprland_service") as service:
            dock._check_for_windows(object(), object())
            service.get_active_workspace_async.assert_called_once_with(
                dock._handle_workspace_response
            )

            service.get_active_workspace_async.side_effect = RuntimeError("boom")
            with mock.patch.object(dock_module.logger, "exception") as log_exception:
                dock._check_for_windows()
            log_exception.assert_called_once()

    def test_handle_workspace_response_all_cases(self):
        for data, expected in [
            ({"windows": 0}, True),
            ({"windows": 1}, False),
            ({"windows": 3}, False),
            ({"windows": 100}, False),
            ({"windows": 0, "extra": 1}, True),
            ({"other": 1}, True),
            (None, None),
            ({}, None),
            ([], None),
            (False, None),
        ]:
            with self.subTest(data=data):
                dock = dock_module.Dock.__new__(dock_module.Dock)
                dock.revealer = mock.Mock(name="revealer")

                dock._handle_workspace_response(data, "extra", "args")

                if expected is None:
                    dock.revealer.set_reveal_child.assert_not_called()
                else:
                    dock.revealer.set_reveal_child.assert_called_once_with(expected)
