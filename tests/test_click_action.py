"""Tests for the ``dropdown:<name>`` click-action parser, registry and dispatch."""

import unittest
from types import SimpleNamespace
from unittest import mock

from fabric.utils import Gdk

from shared.click_action import (
    BUTTON_SLOTS,
    CLICK_SLOTS,
    DROPDOWN_PREFIX,
    PopoverEntry,
    button_slot,
    dispatch_dropdown,
    dispatch_dropdown_action,
    dropdown_target,
    register_popover,
    resolve_popover,
    scroll_slot,
    unregister_popover,
)
from shared.mixins import PopoverMixin

_UNSET = object()


class FakeWidget:
    """Popover owner/trigger double carrying config and a toggle spy."""

    def __init__(self, toplevel=_UNSET, config=None):
        self.config = {} if config is None else config
        self._toplevel_value = self if toplevel is _UNSET else toplevel
        self.toggle_popover = mock.Mock()

    def get_toplevel(self):
        return self._toplevel_value


class _RaisingToplevelWidget(FakeWidget):
    def get_toplevel(self):
        raise RuntimeError("no display")


class _NoneToplevelWidget(FakeWidget):
    def get_toplevel(self):
        return None


class ClickActionTestBase(unittest.TestCase):
    """Isolate the registry and capture click-action warnings per test."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch("shared.click_action.logger")
        self.logger = patcher.start()
        self.addCleanup(patcher.stop)
        self._registered = []
        self.addCleanup(self._clear_registry)

    def _clear_registry(self):
        for owner, name in list(self._registered):
            unregister_popover(owner, name)
        self._registered.clear()

    def _register(self, owner, name):
        register_popover(owner, name)
        self._registered.append((owner, name))


class GrammarTest(ClickActionTestBase):
    """The value grammar is exactly ``""`` or ``dropdown:<name>``."""

    def test_constants(self):
        self.assertEqual("dropdown:", DROPDOWN_PREFIX)
        self.assertEqual(
            ("left_click", "right_click", "middle_click", "scroll_up", "scroll_down"),
            CLICK_SLOTS,
        )
        self.assertEqual(
            {1: "left_click", 2: "middle_click", 3: "right_click"}, BUTTON_SLOTS
        )

    def test_empty_is_noop(self):
        trigger = FakeWidget()
        self.assertIs(False, dispatch_dropdown_action(trigger, ""))
        self.assertIs(False, dispatch_dropdown_action(trigger, None))
        trigger.toggle_popover.assert_not_called()
        self.logger.warning.assert_not_called()

    def test_dropdown_target_accepts_valid_names(self):
        cases = {
            "dropdown:weather": "weather",
            "dropdown:x-y": "x-y",
            "dropdown:x_y": "x_y",
            "dropdown:2024": "2024",
            "dropdown:a": "a",
            "dropdown:Weather": "Weather",
            "dropdown:-": "-",
            "dropdown:_": "_",
        }
        for action, expected in cases.items():
            with self.subTest(action=action):
                self.assertEqual(expected, dropdown_target(action))

    def test_dropdown_target_rejects_invalid_values(self):
        bad_values = [
            "",
            None,
            123,
            b"dropdown:x",
            ["dropdown:x"],
            "dropdown",
            "dropdown:",
            "dropdown:a b",
            "dropdown:a\nb",
            "dropdown:x ",
            "dropdown:x\n",
            " dropdown:x",
            "Dropdown:x",
            "x",
            "shell",
            "shell:date",
            "focus",
            "exec",
            "none",
            "dropdown:x,y",
            "dropdown:x:y",
        ]
        for bad in bad_values:
            with self.subTest(action=repr(bad)):
                self.assertIsNone(dropdown_target(bad))
        self.logger.warning.assert_not_called()


class DispatchActionTest(ClickActionTestBase):
    """Invalid non-empty values block legacy: they return True and warn."""

    def test_valid_dropdown_toggles_the_registered_owner(self):
        bar = object()
        trigger = FakeWidget(toplevel=bar, config={"left_click": "dropdown:other"})
        other = FakeWidget(toplevel=bar)
        self._register(other, "other")

        self.assertIs(True, dispatch_dropdown_action(trigger, "dropdown:other"))

        other.toggle_popover.assert_called_once_with()
        trigger.toggle_popover.assert_not_called()

    def test_valid_dropdown_to_self_toggles_once(self):
        bar = object()
        owner = FakeWidget(toplevel=bar)
        self._register(owner, "weather")

        self.assertIs(True, dispatch_dropdown_action(owner, "dropdown:weather"))

        owner.toggle_popover.assert_called_once_with()

    def test_unknown_dropdown_warns_and_does_not_toggle(self):
        bar = object()
        trigger = FakeWidget(toplevel=bar)
        other = FakeWidget(toplevel=bar)
        self._register(other, "other")

        self.assertIs(True, dispatch_dropdown_action(trigger, "dropdown:nope"))

        other.toggle_popover.assert_not_called()
        trigger.toggle_popover.assert_not_called()
        self.logger.warning.assert_called_once()
        self.assertIn("nope", self.logger.warning.call_args[0][0])

    def test_cross_toplevel_dropdown_warns_and_does_not_toggle(self):
        trigger = FakeWidget(toplevel=object())
        other = FakeWidget(toplevel=object())
        self._register(other, "other")

        self.assertIs(True, dispatch_dropdown_action(trigger, "dropdown:other"))

        other.toggle_popover.assert_not_called()
        self.logger.warning.assert_called_once()

    def test_invalid_nonempty_actions_warn_and_block(self):
        bar = object()
        trigger = FakeWidget(toplevel=bar)
        other = FakeWidget(toplevel=bar)
        self._register(other, "other")
        bad_values = [
            "shell",
            "dropdown",
            "dropdown:",
            "dropdown:a b",
            "dropdown:a\nb",
            "dropdown:x ",
            "Dropdown:x",
            "dropdown:x,y",
            123,
            b"dropdown:other",
        ]
        for bad in bad_values:
            with self.subTest(action=repr(bad)):
                self.logger.reset_mock()
                self.assertIs(True, dispatch_dropdown_action(trigger, bad))
                other.toggle_popover.assert_not_called()
                self.logger.warning.assert_called_once()

    def test_owner_without_callable_toggle_warns(self):
        bar = object()
        trigger = FakeWidget(toplevel=bar)
        other = FakeWidget(toplevel=bar)
        other.toggle_popover = None
        self._register(other, "other")

        self.assertIs(True, dispatch_dropdown_action(trigger, "dropdown:other"))

        self.logger.warning.assert_called_once()


class DispatchDropdownTest(ClickActionTestBase):
    """``dispatch_dropdown`` reads ``trigger.config[slot]`` at event time."""

    def test_reads_config_at_event_time(self):
        bar = object()
        trigger = FakeWidget(toplevel=bar, config={"left_click": ""})
        other = FakeWidget(toplevel=bar)
        self._register(other, "other")

        self.assertIs(False, dispatch_dropdown(trigger, "left_click"))
        other.toggle_popover.assert_not_called()

        trigger.config["left_click"] = "dropdown:other"
        self.assertIs(True, dispatch_dropdown(trigger, "left_click"))
        other.toggle_popover.assert_called_once_with()

        trigger.config["left_click"] = ""
        self.assertIs(False, dispatch_dropdown(trigger, "left_click"))
        other.toggle_popover.assert_called_once_with()

    def test_missing_slot_config_and_value_default_to_empty(self):
        trigger = FakeWidget(config={})
        self.assertIs(False, dispatch_dropdown(trigger, "left_click"))

        trigger.config = {"left_click": None}
        self.assertIs(False, dispatch_dropdown(trigger, "left_click"))

        trigger.config = None
        self.assertIs(False, dispatch_dropdown(trigger, "left_click"))

        del trigger.config
        self.assertIs(False, dispatch_dropdown(trigger, "left_click"))

        trigger.config = "not-a-dict"
        self.assertIs(False, dispatch_dropdown(trigger, "left_click"))

    def test_invalid_slot_returns_false_and_warns(self):
        bar = object()
        trigger = FakeWidget(toplevel=bar, config={"left_click": "dropdown:other"})
        other = FakeWidget(toplevel=bar)
        self._register(other, "other")

        for slot in ["bogus", "left-click", "", None, 1]:
            with self.subTest(slot=repr(slot)):
                self.logger.reset_mock()
                self.assertIs(False, dispatch_dropdown(trigger, slot))
                self.logger.warning.assert_called_once()
        other.toggle_popover.assert_not_called()

    def test_every_click_slot_dispatches(self):
        bar = object()
        other = FakeWidget(toplevel=bar)
        self._register(other, "other")
        for slot in CLICK_SLOTS:
            with self.subTest(slot=slot):
                trigger = FakeWidget(
                    toplevel=bar, config={slot: "dropdown:other"}
                )
                self.assertIs(True, dispatch_dropdown(trigger, slot))
        self.assertEqual(len(CLICK_SLOTS), other.toggle_popover.call_count)

    def test_scroll_slots_preserve_empty_fallthrough(self):
        bar = object()
        trigger = FakeWidget(
            toplevel=bar, config={"scroll_up": "", "scroll_down": "dropdown:other"}
        )
        other = FakeWidget(toplevel=bar)
        self._register(other, "other")

        self.assertIs(False, dispatch_dropdown(trigger, "scroll_up"))
        self.assertIs(True, dispatch_dropdown(trigger, "scroll_down"))
        other.toggle_popover.assert_called_once_with()


class RegistryTest(ClickActionTestBase):
    """Entries are ``(name, owner)`` scoped by the owner's current toplevel."""

    def test_register_and_resolve_same_toplevel(self):
        bar = object()
        owner = FakeWidget(toplevel=bar)
        trigger = FakeWidget(toplevel=bar)
        self._register(owner, "weather")

        entry = resolve_popover("weather", trigger)

        self.assertIsInstance(entry, PopoverEntry)
        self.assertEqual("weather", entry.name)
        self.assertIs(owner, entry.owner)

    def test_resolve_unknown_and_cross_toplevel_return_none(self):
        owner = FakeWidget(toplevel=object())
        trigger = FakeWidget(toplevel=object())
        self._register(owner, "weather")

        self.assertIsNone(resolve_popover("weather", trigger))
        self.assertIsNone(resolve_popover("nope", FakeWidget(toplevel=object())))

    def test_registration_before_attach_resolves_by_current_toplevel(self):
        owner = FakeWidget()
        trigger = FakeWidget()
        self._register(owner, "weather")
        bar = object()
        owner._toplevel_value = bar
        trigger._toplevel_value = bar

        self.assertIs(owner, resolve_popover("weather", trigger).owner)

        owner._toplevel_value = object()
        self.assertIsNone(resolve_popover("weather", trigger))

    def test_duplicate_registration_first_wins_and_warns(self):
        bar = object()
        first = FakeWidget(toplevel=bar)
        second = FakeWidget(toplevel=bar)
        trigger = FakeWidget(toplevel=bar)
        self._register(first, "weather")

        self.logger.reset_mock()
        self._register(second, "weather")
        self.logger.warning.assert_called_once()

        self.logger.reset_mock()
        entry = resolve_popover("weather", trigger)
        self.assertIs(first, entry.owner)
        self.logger.warning.assert_called_once()

    def test_unregister_only_removes_matching_owner(self):
        bar = object()
        owner = FakeWidget(toplevel=bar)
        other = FakeWidget(toplevel=bar)
        trigger = FakeWidget(toplevel=bar)
        self._register(owner, "weather")

        unregister_popover(other, "weather")
        unregister_popover(owner, "other")
        self.assertIs(owner, resolve_popover("weather", trigger).owner)

        unregister_popover(owner, "weather")
        self.assertIsNone(resolve_popover("weather", trigger))

    def test_unregister_second_duplicate_keeps_first(self):
        bar = object()
        first = FakeWidget(toplevel=bar)
        second = FakeWidget(toplevel=bar)
        trigger = FakeWidget(toplevel=bar)
        self._register(first, "weather")
        self._register(second, "weather")

        unregister_popover(second, "weather")

        self.assertIs(first, resolve_popover("weather", trigger).owner)

    def test_registry_does_not_connect_signals(self):
        owner = FakeWidget(toplevel=object())
        owner.connect = mock.Mock()
        register_popover(owner, "weather")
        self._registered.append((owner, "weather"))

        owner.connect.assert_not_called()

    def test_toplevel_fallbacks_resolve_to_self(self):
        raising = _RaisingToplevelWidget()
        self._register(raising, "weather")
        self.assertIs(raising, resolve_popover("weather", raising).owner)

        none_top = _NoneToplevelWidget()
        self._register(none_top, "other")
        self.assertIs(none_top, resolve_popover("other", none_top).owner)

        bare = SimpleNamespace(toggle_popover=mock.Mock())
        self._register(bare, "bare")
        self.assertIs(bare, resolve_popover("bare", bare).owner)


class EventSlotTest(ClickActionTestBase):
    """Button and scroll GDK events map onto the five click slots."""

    def test_button_slot(self):
        cases = {1: "left_click", 2: "middle_click", 3: "right_click"}
        for button, expected in cases.items():
            with self.subTest(button=button):
                self.assertEqual(
                    expected, button_slot(SimpleNamespace(button=button))
                )
        for button in [0, 4, 5, None, "1"]:
            with self.subTest(button=repr(button)):
                self.assertIsNone(button_slot(SimpleNamespace(button=button)))
        self.assertIsNone(button_slot(SimpleNamespace()))
        self.assertIsNone(button_slot(None))

    def test_scroll_slot_discrete(self):
        cases = {
            Gdk.ScrollDirection.UP: "scroll_up",
            Gdk.ScrollDirection.DOWN: "scroll_down",
            Gdk.ScrollDirection.LEFT: None,
            Gdk.ScrollDirection.RIGHT: None,
        }
        for direction, expected in cases.items():
            with self.subTest(direction=direction):
                self.assertEqual(
                    expected, scroll_slot(SimpleNamespace(direction=direction))
                )

    def test_scroll_slot_smooth(self):
        def smooth(dx, dy):
            return SimpleNamespace(
                direction=Gdk.ScrollDirection.SMOOTH,
                get_scroll_deltas=lambda: (True, dx, dy),
            )

        cases = [
            (smooth(0.0, -1.0), "scroll_up"),
            (smooth(0.0, 1.0), "scroll_down"),
            (smooth(0.0, 0.0), None),
            (smooth(3.0, 0.0), None),
            (smooth(-3.0, -0.5), "scroll_up"),
        ]
        for event, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(expected, scroll_slot(event))

    def test_scroll_slot_smooth_failures_are_noop(self):
        self.assertIsNone(
            scroll_slot(SimpleNamespace(direction=Gdk.ScrollDirection.SMOOTH))
        )
        malformed = SimpleNamespace(
            direction=Gdk.ScrollDirection.SMOOTH,
            get_scroll_deltas=lambda: (True, 0.0),
        )
        self.assertIsNone(scroll_slot(malformed))
        self.assertIsNone(scroll_slot(SimpleNamespace()))
        self.assertIsNone(scroll_slot(None))


class FakePopoverOwner(PopoverMixin):
    """``PopoverMixin`` double recording connections instead of using GTK."""

    def __init__(self, config=None, name="weather", gtk_name=None, toplevel=_UNSET):
        self.config = {} if config is None else config
        self._popup = None
        self._popover_name = None
        self.connected = {}
        self.event_masks = []
        self.added_style_classes = []
        self.removed_style_classes = []
        if name is not None:
            self.name = name
        self._gtk_name = gtk_name
        self._toplevel_value = self if toplevel is _UNSET else toplevel

    def connect(self, signal, handler, *_args):
        self.connected.setdefault(signal, []).append(handler)
        return len(self.connected[signal])

    def add_events(self, mask):
        self.event_masks.append(mask)

    def get_name(self):
        return self._gtk_name

    def get_toplevel(self):
        return self._toplevel_value

    def add_style_class(self, style_class):
        self.added_style_classes.append(style_class)

    def remove_style_class(self, style_class):
        self.removed_style_classes.append(style_class)


class PopoverMixinTest(ClickActionTestBase):
    """``setup_popover`` wiring, registration and base event handlers."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch("shared.mixins.logger")
        self.mixin_logger = patcher.start()
        self.addCleanup(patcher.stop)

    def _setup(self, trigger, factory=None, **kwargs):
        trigger.setup_popover(factory or mock.Mock(return_value=mock.Mock()), **kwargs)
        self._registered.append((trigger, trigger._popover_name))
        return trigger

    def _press(self, trigger, button):
        return trigger._on_popover_button_press(trigger, SimpleNamespace(button=button))

    def _scroll(self, trigger, direction, deltas=None):
        event = SimpleNamespace(direction=direction)
        if deltas is not None:
            event.get_scroll_deltas = lambda: (True, deltas[0], deltas[1])
        return trigger._on_popover_scroll(trigger, event)

    def _trigger(self, config=None, **kwargs):
        setup_kwargs = {
            key: kwargs.pop(key)
            for key in ("connect_clicked", "on_close_callback", "popover_name")
            if key in kwargs
        }
        if config is not None:
            kwargs.setdefault("config", config)
        return self._setup(FakePopoverOwner(**kwargs), **setup_kwargs)

    # -- wiring ----------------------------------------------------------

    def test_connect_clicked_true_wires_press_and_scroll_without_clicked(self):
        trigger = self._trigger(connect_clicked=True)

        self.assertEqual(
            [trigger._on_popover_button_press],
            trigger.connected.get("button-press-event"),
        )
        self.assertEqual(
            [trigger._on_popover_scroll], trigger.connected.get("scroll-event")
        )
        self.assertNotIn("clicked", trigger.connected)
        self.assertIn("destroy", trigger.connected)

    def test_connect_clicked_false_skips_press_but_keeps_scroll(self):
        trigger = self._trigger(connect_clicked=False)

        self.assertNotIn("button-press-event", trigger.connected)
        self.assertEqual(
            [trigger._on_popover_scroll], trigger.connected.get("scroll-event")
        )
        self.assertNotIn("clicked", trigger.connected)
        self.assertIn("destroy", trigger.connected)
        # Conflicted widgets are still registered for dropdown targets.
        self.assertIs(trigger, resolve_popover("weather", trigger).owner)

    def test_event_masks_are_added(self):
        trigger = self._trigger()

        self.assertEqual(
            [
                Gdk.EventMask.BUTTON_PRESS_MASK,
                Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK,
            ],
            trigger.event_masks,
        )

    def test_setup_without_add_events_still_wires(self):
        trigger = FakePopoverOwner()
        trigger.add_events = None

        self._setup(trigger, connect_clicked=True)

        self.assertIn("button-press-event", trigger.connected)
        self.assertIn("scroll-event", trigger.connected)

    def test_repeated_setup_does_not_duplicate_wiring(self):
        trigger = FakePopoverOwner()
        first_factory = mock.Mock(return_value=mock.Mock())
        second_factory = mock.Mock(return_value=mock.Mock())
        self._setup(trigger, first_factory, popover_name="one")

        self._setup(trigger, second_factory, popover_name="two")

        self.assertIs(second_factory, trigger._popover_content_factory)
        self.assertEqual(1, len(trigger.connected["button-press-event"]))
        self.assertEqual(1, len(trigger.connected["scroll-event"]))
        self.assertEqual(1, len(trigger.connected["destroy"]))
        self.assertNotIn("clicked", trigger.connected)
        self.assertEqual(2, len(trigger.event_masks))
        self.assertEqual("two", trigger._popover_name)
        self.assertIs(trigger, resolve_popover("two", trigger).owner)
        self.assertIsNone(resolve_popover("one", trigger))

    def test_setup_stores_factory_and_on_close_callback(self):
        factory = mock.Mock(return_value=mock.Mock())
        callback = mock.Mock()
        trigger = self._setup(FakePopoverOwner(), factory, on_close_callback=callback)

        self.assertIs(factory, trigger._popover_content_factory)
        self.assertIs(callback, trigger._popover_on_close)

    # -- button press dispatch -------------------------------------------

    def test_left_click_empty_shows_popover_and_returns_true(self):
        for config in ({}, {"left_click": ""}, {"left_click": None}):
            with self.subTest(config=config):
                trigger = self._trigger(config)
                trigger.show_popover = mock.Mock()

                self.assertIs(True, self._press(trigger, 1))

                trigger.show_popover.assert_called_once_with()

    def test_left_click_dropdown_toggles_other_without_showing(self):
        bar = object()
        trigger = self._trigger({"left_click": "dropdown:other"}, toplevel=bar)
        trigger.show_popover = mock.Mock()
        other = FakeWidget(toplevel=bar)
        self._register(other, "other")

        self.assertIs(True, self._press(trigger, 1))

        other.toggle_popover.assert_called_once_with()
        trigger.show_popover.assert_not_called()

    def test_left_click_dropdown_to_self_toggles_once(self):
        trigger = self._trigger({"left_click": "dropdown:weather"})
        trigger.show_popover = mock.Mock()
        trigger.toggle_popover = mock.Mock()

        self.assertIs(True, self._press(trigger, 1))

        trigger.toggle_popover.assert_called_once_with()
        trigger.show_popover.assert_not_called()

    def test_left_click_is_read_at_event_time(self):
        bar = object()
        trigger = self._trigger({"left_click": ""}, toplevel=bar)
        trigger.show_popover = mock.Mock()
        other = FakeWidget(toplevel=bar)
        self._register(other, "other")

        self.assertIs(True, self._press(trigger, 1))
        trigger.show_popover.assert_called_once_with()

        trigger.config["left_click"] = "dropdown:other"
        self.assertIs(True, self._press(trigger, 1))
        other.toggle_popover.assert_called_once_with()
        trigger.show_popover.assert_called_once_with()

    def test_right_and_middle_click_empty_are_noop(self):
        trigger = self._trigger({"right_click": "", "middle_click": ""})
        trigger.show_popover = mock.Mock()

        self.assertIs(False, self._press(trigger, 3))
        self.assertIs(False, self._press(trigger, 2))
        trigger.show_popover.assert_not_called()

    def test_right_and_middle_click_dropdown_dispatch(self):
        bar = object()
        trigger = self._trigger(
            {"right_click": "dropdown:other", "middle_click": "dropdown:other"},
            toplevel=bar,
        )
        trigger.show_popover = mock.Mock()
        other = FakeWidget(toplevel=bar)
        self._register(other, "other")

        self.assertIs(True, self._press(trigger, 3))
        self.assertIs(True, self._press(trigger, 2))

        self.assertEqual(2, other.toggle_popover.call_count)
        trigger.show_popover.assert_not_called()

    def test_unmapped_button_returns_false(self):
        trigger = self._trigger({"left_click": ""})
        trigger.show_popover = mock.Mock()

        self.assertIs(False, self._press(trigger, 4))
        trigger.show_popover.assert_not_called()

    def test_unknown_and_invalid_left_click_block_legacy(self):
        for action in ("dropdown:nope", "shell:date", "dropdown:a b", 123):
            with self.subTest(action=repr(action)):
                self.logger.reset_mock()
                trigger = self._trigger({"left_click": action})
                trigger.show_popover = mock.Mock()

                self.assertIs(True, self._press(trigger, 1))

                trigger.show_popover.assert_not_called()
                self.logger.warning.assert_called_once()

    def test_missing_and_non_dict_config_default_to_empty(self):
        trigger = self._trigger({"left_click": ""})
        trigger.show_popover = mock.Mock()

        for config in (None, "not-a-dict"):
            with self.subTest(config=repr(config)):
                trigger.show_popover.reset_mock()
                trigger.config = config
                self.assertIs(True, self._press(trigger, 1))
                trigger.show_popover.assert_called_once_with()

        trigger.show_popover.reset_mock()
        del trigger.config
        self.assertIs(True, self._press(trigger, 1))
        trigger.show_popover.assert_called_once_with()

    def test_repeated_press_dispatches_each_time(self):
        trigger = self._trigger({"left_click": ""})
        trigger.show_popover = mock.Mock()

        self.assertIs(True, self._press(trigger, 1))
        self.assertIs(True, self._press(trigger, 1))

        self.assertEqual(2, trigger.show_popover.call_count)

    # -- scroll dispatch --------------------------------------------------

    def test_scroll_empty_returns_false_and_dropdown_returns_true(self):
        bar = object()
        trigger = self._trigger(
            {"scroll_up": "", "scroll_down": "dropdown:other"}, toplevel=bar
        )
        other = FakeWidget(toplevel=bar)
        self._register(other, "other")

        self.assertIs(False, self._scroll(trigger, Gdk.ScrollDirection.UP))
        self.assertIs(True, self._scroll(trigger, Gdk.ScrollDirection.DOWN))

        other.toggle_popover.assert_called_once_with()

    def test_scroll_up_dropdown_and_smooth_dispatch(self):
        bar = object()
        trigger = self._trigger({"scroll_up": "dropdown:other"}, toplevel=bar)
        other = FakeWidget(toplevel=bar)
        self._register(other, "other")

        self.assertIs(True, self._scroll(trigger, Gdk.ScrollDirection.UP))
        self.assertIs(
            True, self._scroll(trigger, Gdk.ScrollDirection.SMOOTH, (0.0, -1.0))
        )
        self.assertIs(
            False, self._scroll(trigger, Gdk.ScrollDirection.SMOOTH, (1.0, 0.0))
        )

        self.assertEqual(2, other.toggle_popover.call_count)

    def test_horizontal_scroll_is_noop(self):
        trigger = self._trigger({"scroll_up": "dropdown:weather"})
        trigger.toggle_popover = mock.Mock()

        self.assertIs(False, self._scroll(trigger, Gdk.ScrollDirection.LEFT))
        self.assertIs(False, self._scroll(trigger, Gdk.ScrollDirection.RIGHT))
        trigger.toggle_popover.assert_not_called()

    def test_repeated_scroll_dispatches_each_time(self):
        bar = object()
        trigger = self._trigger({"scroll_down": "dropdown:other"}, toplevel=bar)
        other = FakeWidget(toplevel=bar)
        self._register(other, "other")

        self.assertIs(True, self._scroll(trigger, Gdk.ScrollDirection.DOWN))
        self.assertIs(True, self._scroll(trigger, Gdk.ScrollDirection.DOWN))

        self.assertEqual(2, other.toggle_popover.call_count)

    # -- popover name resolution ------------------------------------------

    def test_widget_name_attribute_is_the_default_registration(self):
        trigger = self._trigger()

        self.assertEqual("weather", trigger._popover_name)
        self.assertIs(trigger, resolve_popover("weather", trigger).owner)

    def test_gtk_name_is_used_when_no_name_attribute(self):
        trigger = self._setup(FakePopoverOwner(name=None, gtk_name="network_usage"))

        self.assertEqual("network_usage", trigger._popover_name)
        self.assertIs(trigger, resolve_popover("network_usage", trigger).owner)

    def test_name_attribute_wins_over_gtk_name(self):
        trigger = self._setup(
            FakePopoverOwner(name="weather", gtk_name="network_usage")
        )

        self.assertEqual("weather", trigger._popover_name)

    def test_no_widget_name_falls_back_to_popover(self):
        trigger = self._setup(FakePopoverOwner(name=None, gtk_name=None))

        self.assertEqual("popover", trigger._popover_name)

    def test_invalid_widget_name_falls_back_to_popover(self):
        trigger = self._setup(FakePopoverOwner(name="bad name"))

        self.assertEqual("popover", trigger._popover_name)

    def test_explicit_popover_name_overrides_widget_and_config(self):
        trigger = self._setup(
            FakePopoverOwner(config={"popover_name": "cfg"}),
            popover_name="custom",
        )

        self.assertEqual("custom", trigger._popover_name)
        self.assertIs(trigger, resolve_popover("custom", trigger).owner)
        self.assertIsNone(resolve_popover("weather", trigger))

    def test_config_popover_name_used_without_explicit(self):
        trigger = self._setup(FakePopoverOwner(config={"popover_name": "cfg"}))

        self.assertEqual("cfg", trigger._popover_name)

    def test_empty_explicit_falls_back_to_widget_name_not_config(self):
        trigger = self._setup(
            FakePopoverOwner(config={"popover_name": "cfg"}),
            popover_name="",
        )

        self.assertEqual("weather", trigger._popover_name)

    def test_empty_config_popover_name_falls_back_to_widget_name(self):
        trigger = self._setup(FakePopoverOwner(config={"popover_name": ""}))

        self.assertEqual("weather", trigger._popover_name)

    def test_invalid_popover_name_warns_and_falls_back(self):
        cases = [
            ({"popover_name": "cfg"}, "bad name"),
            ({"popover_name": "bad name"}, None),
            ({}, "bad name"),
            ({}, " weather"),
            ({}, 123),
        ]
        for config, explicit in cases:
            with self.subTest(config=config, explicit=repr(explicit)):
                self.mixin_logger.reset_mock()
                trigger = self._setup(
                    FakePopoverOwner(config=config), popover_name=explicit
                )

                self.assertEqual("weather", trigger._popover_name)
                self.assertIs(trigger, resolve_popover("weather", trigger).owner)
                self.mixin_logger.warning.assert_called_once()

    def test_popover_name_is_case_sensitive_without_normalization(self):
        trigger = self._setup(FakePopoverOwner(), popover_name="Weather")

        self.assertEqual("Weather", trigger._popover_name)
        self.assertIs(trigger, resolve_popover("Weather", trigger).owner)
        self.assertIsNone(resolve_popover("weather", trigger))

    def test_non_dict_config_still_registers_widget_name(self):
        trigger = FakePopoverOwner(config="not-a-dict")
        self._setup(trigger)

        self.assertEqual("weather", trigger._popover_name)

    def test_registration_before_attach_resolves_by_current_toplevel(self):
        bar = object()
        owner = self._setup(FakePopoverOwner())
        owner.toggle_popover = mock.Mock()
        other_trigger = FakeWidget(
            toplevel=bar, config={"left_click": "dropdown:weather"}
        )

        self.assertIs(True, dispatch_dropdown(other_trigger, "left_click"))
        owner.toggle_popover.assert_not_called()

        owner._toplevel_value = bar
        self.assertIs(True, dispatch_dropdown(other_trigger, "left_click"))
        owner.toggle_popover.assert_called_once_with()

    def test_destroy_unregisters_only_own_popover(self):
        trigger = self._trigger()
        other = self._setup(FakePopoverOwner(name="other"))

        for handler in trigger.connected["destroy"]:
            handler(trigger)

        self.assertIsNone(resolve_popover("weather", trigger))
        self.assertIs(other, resolve_popover("other", other).owner)

    # -- lazy creation, opened/closed hooks, hide/toggle -------------------

    def _shown(self, trigger):
        content = mock.Mock(name="content")
        factory = mock.Mock(return_value=content)
        trigger.setup_popover(factory)
        self._registered.append((trigger, trigger._popover_name))
        with mock.patch("shared.popover.Popover") as popover_class:
            popup = popover_class.return_value
            trigger.show_popover()
        return factory, content, popup, popover_class

    def test_factory_is_lazy_and_called_once(self):
        trigger = FakePopoverOwner()
        factory, content, popup, popover_class = self._shown(trigger)

        factory.assert_called_once_with()
        popover_class.assert_called_once_with(point_to=trigger)
        popup.set_content.assert_called_once_with(content)
        popup.open.assert_called_once_with()
        self.assertIn("active", trigger.added_style_classes)
        self.assertIs(popup, trigger.popup)

        trigger.show_popover()

        factory.assert_called_once_with()
        self.assertEqual(2, popup.open.call_count)

    def test_popover_opened_hook_connected_before_open(self):
        trigger = FakePopoverOwner()
        opened = mock.Mock()
        trigger._on_popover_opened = opened
        _factory, _content, popup, _cls = self._shown(trigger)

        connect_calls = [call.args[0] for call in popup.connect.call_args_list]
        self.assertIn("popover-opened", connect_calls)
        opened_call = popup.connect.call_args_list[
            connect_calls.index("popover-opened")
        ]
        self.assertIs(opened, opened_call.args[1])
        names = [call[0] for call in popup.mock_calls]
        self.assertLess(names.index("connect"), names.index("open"))

    def test_without_popover_opened_hook_nothing_connected(self):
        trigger = FakePopoverOwner()
        _factory, _content, popup, _cls = self._shown(trigger)

        connect_calls = [call.args[0] for call in popup.connect.call_args_list]
        self.assertNotIn("popover-opened", connect_calls)

    def test_closed_without_callback_removes_active(self):
        trigger = FakePopoverOwner()
        _factory, _content, popup, _cls = self._shown(trigger)

        closed = [
            call
            for call in popup.connect.call_args_list
            if call.args[0] == "popover-closed"
        ]
        self.assertEqual(1, len(closed))
        closed[0].args[1](popup)

        self.assertIn("active", trigger.removed_style_classes)

    def test_closed_with_callback_preserves_callback_without_auto_remove(self):
        trigger = FakePopoverOwner()
        callback = mock.Mock()
        trigger.setup_popover(
            mock.Mock(return_value=mock.Mock()), on_close_callback=callback
        )
        self._registered.append((trigger, trigger._popover_name))
        with mock.patch("shared.popover.Popover") as popover_class:
            popup = popover_class.return_value
            trigger.show_popover()

        closed = [
            call
            for call in popup.connect.call_args_list
            if call.args[0] == "popover-closed"
        ]
        self.assertEqual(1, len(closed))
        self.assertIs(callback, closed[0].args[1])
        closed[0].args[1](popup)

        callback.assert_called_once_with(popup)
        self.assertNotIn("active", trigger.removed_style_classes)

    def test_hide_popover_hides_popup_and_removes_active(self):
        trigger = self._trigger()
        trigger._popup = mock.Mock()

        trigger.hide_popover()

        trigger._popup.hide.assert_called_once_with()
        self.assertIn("active", trigger.removed_style_classes)

    def test_hide_popover_without_popup_is_noop(self):
        trigger = self._trigger()

        trigger.hide_popover()

        self.assertEqual([], trigger.removed_style_classes)

    def test_toggle_popover_shows_when_hidden(self):
        trigger = self._trigger()
        trigger.show_popover = mock.Mock()

        trigger.toggle_popover()

        trigger.show_popover.assert_called_once_with()

    def test_toggle_popover_hides_when_visible(self):
        trigger = self._trigger()
        trigger._popup = mock.Mock()
        trigger._popup.get_visible.return_value = True

        trigger.toggle_popover()

        trigger._popup.hide.assert_called_once_with()

    def test_toggle_popover_shows_when_popup_not_visible(self):
        trigger = self._trigger()
        trigger._popup = mock.Mock()
        trigger._popup.get_visible.return_value = False
        trigger.show_popover = mock.Mock()

        trigger.toggle_popover()

        trigger.show_popover.assert_called_once_with()

    def test_popup_property_getter_and_setter(self):
        trigger = FakePopoverOwner()
        value = mock.Mock()

        trigger.popup = value

        self.assertIs(value, trigger._popup)
        self.assertIs(value, trigger.popup)


if __name__ == "__main__":
    unittest.main()
