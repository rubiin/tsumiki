"""Tests for utils/widget_utils.py — widget utility functions."""

import unittest
from unittest import mock

import utils.widget_utils as wu


class GetBarGraphTest(unittest.TestCase):
    """Test the bar graph unicode string generator."""

    def test_zero(self):
        self.assertEqual(wu.get_bar_graph(0), "▁")

    def test_boundary_10(self):
        self.assertEqual(wu.get_bar_graph(10), "▁")

    def test_20(self):
        self.assertEqual(wu.get_bar_graph(20), "▂")

    def test_boundary_30(self):
        self.assertEqual(wu.get_bar_graph(30), "▂")

    def test_40(self):
        self.assertEqual(wu.get_bar_graph(40), "▃")

    def test_50(self):
        self.assertEqual(wu.get_bar_graph(50), "▄")

    def test_60(self):
        self.assertEqual(wu.get_bar_graph(60), "▅")

    def test_70(self):
        self.assertEqual(wu.get_bar_graph(70), "▆")

    def test_80(self):
        self.assertEqual(wu.get_bar_graph(80), "▇")

    def test_100(self):
        self.assertEqual(wu.get_bar_graph(100), "█")

    def test_string_input(self):
        self.assertEqual(wu.get_bar_graph("45"), "▄")

    def test_string_invalid_raises(self):
        with self.assertRaises(ValueError):
            wu.get_bar_graph("abc")


class GetBrightnessIconNameTest(unittest.TestCase):
    """Test brightness icon selection based on level thresholds."""

    def test_off(self):
        result = wu.get_brightness_icon_name(0)
        self.assertIn("icon_text", result)
        self.assertIn("icon", result)

    def test_negative(self):
        result = wu.get_brightness_icon_name(-5)
        self.assertIn("icon_text", result)

    def test_low(self):
        result = wu.get_brightness_icon_name(20)
        self.assertIn("icon_text", result)

    def test_boundary_low(self):
        result = wu.get_brightness_icon_name(32)
        self.assertIn("icon_text", result)

    def test_medium(self):
        result = wu.get_brightness_icon_name(50)
        self.assertIn("icon_text", result)

    def test_boundary_medium(self):
        result = wu.get_brightness_icon_name(66)
        self.assertIn("icon_text", result)

    def test_high(self):
        result = wu.get_brightness_icon_name(80)
        self.assertIn("icon_text", result)

    def test_all_keys_present(self):
        for level in [0, 10, 40, 70, 100]:
            result = wu.get_brightness_icon_name(level)
            self.assertIsInstance(result["icon_text"], str)
            self.assertIsInstance(result["icon"], str)
            self.assertTrue(len(result["icon_text"]) > 0)
            self.assertTrue(len(result["icon"]) > 0)


class GetLevelIconTest(unittest.TestCase):
    """Test picking an icon from a low-to-high list for a percentage."""

    ICONS = ("low", "mid", "high", "max")

    def test_empty_list_returns_none(self):
        self.assertIsNone(wu.get_level_icon(50, []))

    def test_zero_uses_first_icon(self):
        self.assertEqual(wu.get_level_icon(0, self.ICONS), "low")

    def test_negative_clamps_to_first(self):
        self.assertEqual(wu.get_level_icon(-10, self.ICONS), "low")

    def test_100_uses_last_icon(self):
        self.assertEqual(wu.get_level_icon(100, self.ICONS), "max")

    def test_above_100_clamps_to_last(self):
        self.assertEqual(wu.get_level_icon(150, self.ICONS), "max")

    def test_midrange_selects_proportional_icon(self):
        self.assertEqual(wu.get_level_icon(50, self.ICONS), "high")

    def test_single_icon_is_used_for_every_level(self):
        for level in (0, 50, 100):
            self.assertEqual(wu.get_level_icon(level, ["only"]), "only")


class GetAudioIconNameTest(unittest.TestCase):
    """Test audio icon selection based on volume and mute state."""

    def test_muted(self):
        result = wu.get_audio_icon_name(50, True)
        self.assertIn("icon_text", result)
        self.assertIn("icon", result)

    def test_zero_volume(self):
        result = wu.get_audio_icon_name(0, False)
        self.assertIn("icon_text", result)

    def test_low(self):
        result = wu.get_audio_icon_name(20, False)
        self.assertIn("icon_text", result)

    def test_medium(self):
        result = wu.get_audio_icon_name(50, False)
        self.assertIn("icon_text", result)

    def test_high(self):
        result = wu.get_audio_icon_name(80, False)
        self.assertIn("icon_text", result)

    def test_overamplified(self):
        result = wu.get_audio_icon_name(150, False)
        self.assertIn("icon_text", result)

    def test_all_keys_present(self):
        cases = [
            (0, False),
            (20, False),
            (50, False),
            (80, False),
            (120, False),
            (50, True),
        ]
        for vol, muted in cases:
            result = wu.get_audio_icon_name(vol, muted)
            self.assertIsInstance(result["icon_text"], str)
            self.assertIsInstance(result["icon"], str)
            self.assertTrue(len(result["icon_text"]) > 0)

    def test_custom_level_icons_follow_the_thresholds(self):
        icons = ["a", "b", "c", "d"]

        self.assertEqual("a", wu.get_audio_icon_name(20, False, icons)["icon_text"])
        self.assertEqual("b", wu.get_audio_icon_name(50, False, icons)["icon_text"])
        self.assertEqual("c", wu.get_audio_icon_name(80, False, icons)["icon_text"])
        self.assertEqual("d", wu.get_audio_icon_name(120, False, icons)["icon_text"])

    def test_custom_level_icons_clamp_to_the_last_entry(self):
        self.assertEqual("a", wu.get_audio_icon_name(80, False, ["a"])["icon_text"])

    def test_custom_muted_icon_wins(self):
        result = wu.get_audio_icon_name(0, True, ["a"], muted_icon="silent")
        self.assertEqual("silent", result["icon_text"])


class UptimeTest(unittest.TestCase):
    """Test the uptime formatter returns HH:MM format."""

    def test_returns_hhmm_format(self):
        result = wu.uptime()
        self.assertRegex(result, r"^\d{2}:\d{2}$")


class FabricatorLifecycleTest(unittest.TestCase):
    """Test util fabricator subscribe/unsubscribe lifecycle."""

    def setUp(self):
        wu._util_fabricator = None
        wu._util_polling_enabled = False
        wu._util_subscribers = 0
        wu._util_changed_handler_ids.clear()

    def tearDown(self):
        wu._util_fabricator = None
        wu._util_polling_enabled = False
        wu._util_subscribers = 0
        wu._util_changed_handler_ids.clear()

    def test_connect_increments_subscribers(self):
        mock_fab = mock.Mock()
        mock_fab.connect.return_value = 42
        wu._util_fabricator = mock_fab

        handler_id = wu.connect_util_fabricator_changed(mock.Mock())
        self.assertEqual(wu._util_subscribers, 1)
        self.assertEqual(handler_id, 42)
        self.assertIn(42, wu._util_changed_handler_ids)

    def test_disconnect_none_is_noop(self):
        wu.disconnect_util_fabricator_changed(None)
        self.assertEqual(wu._util_subscribers, 0)

    def test_disconnect_decrements_subscribers(self):
        mock_fab = mock.Mock()
        mock_fab.connect.return_value = 42
        wu._util_fabricator = mock_fab
        wu._util_subscribers = 1
        wu._util_changed_handler_ids.add(42)

        wu.disconnect_util_fabricator_changed(42)
        self.assertEqual(wu._util_subscribers, 0)
        self.assertEqual(len(wu._util_changed_handler_ids), 0)

    def test_disconnect_stops_fabricator_when_zero(self):
        mock_fab = mock.Mock()
        mock_fab.connect.return_value = 1
        wu._util_fabricator = mock_fab
        wu._util_subscribers = 1
        wu._util_changed_handler_ids.add(1)

        wu.disconnect_util_fabricator_changed(1)
        self.assertIsNone(wu._util_fabricator)
        self.assertFalse(wu._util_polling_enabled)

    def test_disconnect_unknown_id_does_not_decrement(self):
        wu._util_subscribers = 1
        wu.disconnect_util_fabricator_changed(999)
        self.assertEqual(wu._util_subscribers, 1)


class _FakeMainContext:
    def __init__(self, glib):
        self._glib = glib

    def default(self):
        return self

    def find_source_by_id(self, source_id):
        return self._glib.timers.get(source_id)


class _FakeGLib:
    """Arms timers the test fires by hand, so no main loop is needed."""

    def __init__(self):
        self.timers: dict[int, tuple[int, object, tuple]] = {}
        self.removed: list[int] = []
        self._next_id = 0
        self.MainContext = _FakeMainContext(self)

    def timeout_add(self, delay_ms, callback, *args):
        self._next_id += 1
        self.timers[self._next_id] = (delay_ms, callback, args)
        return self._next_id

    def source_remove(self, source_id):
        self.removed.append(source_id)
        self.timers.pop(source_id, None)

    def fire(self, source_id) -> object:
        _delay_ms, callback, args = self.timers.pop(source_id)
        return callback(*args)


class InvokeRepeaterAfterTest(unittest.TestCase):
    """The first call waits out the startup window; then it repeats."""

    def setUp(self):
        self.glib = _FakeGLib()
        patchers = (
            mock.patch.object(wu, "GLib", self.glib),
            mock.patch.object(wu, "remove_handler", self.glib.source_remove),
        )
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.calls: list = []

    def tick_forever(self, value=True) -> bool:
        self.calls.append(value)
        return True

    def fire_next(self):
        """Fire whichever source the helper armed and returned to the loop."""
        return self.glib.fire(next(iter(self.glib.timers)))

    def test_nothing_runs_before_the_delay_expires(self):
        wu.invoke_repeater_after(3000, 60000, self.tick_forever)

        self.assertEqual([], self.calls)
        self.assertEqual([3000], [delay for delay, *_ in self.glib.timers.values()])

    def test_the_delay_ticks_once_and_then_arms_the_repeat(self):
        wu.invoke_repeater_after(3000, 60000, self.tick_forever)
        self.fire_next()

        self.assertEqual([True], self.calls, "the first tick is the delay's")
        self.assertEqual([60000], [delay for delay, *_ in self.glib.timers.values()])

    def test_the_repeat_carries_the_arguments_on_every_tick(self):
        wu.invoke_repeater_after(100, 200, self.tick_forever, "tick")
        self.fire_next()
        self.fire_next()

        self.assertEqual(["tick", "tick"], self.calls)

    def test_a_false_first_tick_never_arms_the_repeat(self):
        wu.invoke_repeater_after(3000, 60000, lambda: False)
        self.fire_next()

        self.assertEqual({}, self.glib.timers)

    def test_cancelling_before_the_delay_expires(self):
        handle = wu.invoke_repeater_after(3000, 60000, self.tick_forever)
        handle.cancel()

        self.assertEqual({}, self.glib.timers)
        self.assertEqual([], self.calls)

    def test_cancelling_stops_an_armed_repeat(self):
        handle = wu.invoke_repeater_after(100, 200, self.tick_forever)
        self.fire_next()
        handle.cancel()

        self.assertEqual({}, self.glib.timers)
        self.assertEqual([True], self.calls)

    def test_cancelling_twice_touches_no_stale_source(self):
        handle = wu.invoke_repeater_after(3000, 60000, self.tick_forever)
        handle.cancel()
        handle.cancel()

        self.assertEqual(1, len(self.glib.removed))

    def test_cancelling_within_the_first_tick_stops_the_repeat(self):
        holder: list = []

        def tick_once() -> bool:
            holder[0].cancel()
            return self.tick_forever()

        holder.append(wu.invoke_repeater_after(100, 200, tick_once))
        self.fire_next()

        self.assertEqual([True], self.calls)
        self.assertEqual({}, self.glib.timers)

    def test_cancelling_after_the_callback_stopped_itself_is_a_noop(self):
        handle = wu.invoke_repeater_after(100, 200, lambda: False)
        self.fire_next()
        handle.cancel()

        self.assertEqual([], self.glib.removed)

    def test_a_negative_delay_is_rejected_before_arming(self):
        with self.assertRaises(ValueError):
            wu.invoke_repeater_after(-1, 1000, self.tick_forever)

        self.assertEqual({}, self.glib.timers)

    def test_a_non_positive_interval_is_rejected_before_arming(self):
        for interval_ms in (0, -1000):
            with self.assertRaises(ValueError):
                wu.invoke_repeater_after(0, interval_ms, self.tick_forever)

        self.assertEqual({}, self.glib.timers)


if __name__ == "__main__":
    unittest.main()
