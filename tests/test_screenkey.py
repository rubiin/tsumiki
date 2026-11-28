import unittest

from services.screenkey import (
    DEFAULT_SETTINGS,
    ScreenkeyEngine,
    build_input_commands,
    discover_keyboards,
    display_key,
    key_char,
    mac_symbol,
    merge_settings,
    parse_input_line,
)


def engine(**overrides):
    settings = dict(DEFAULT_SETTINGS)
    settings.update(overrides)
    return ScreenkeyEngine(settings)


DEVICES = """\
I: Bus=0011 Vendor=0001 Product=0001 Version=ab41
N: Name="AT Translated Set 2 keyboard"
H: Handlers=sysrq kbd leds event3

I: Bus=0018 Vendor=06cb Product=cd7e Version=0100
N: Name="SYNA8004:00 06CB:CD7E Touchpad"
H: Handlers=mouse0 event8

I: Bus=0019 Vendor=0000 Product=0001 Version=0000
N: Name="Power Button"
H: Handlers=kbd event0
"""


class SettingsTest(unittest.TestCase):
    """Module config merging, including the ``styling`` sub-table."""

    def test_styling_subtable_is_flattened_over_defaults(self):
        merged = merge_settings(
            {"fade_timeout": 900, "position": "top_left"},
            {"font_size": 30},
        )
        self.assertEqual(merged["font_size"], 30)
        self.assertEqual(merged["position"], "top_left")
        self.assertEqual(merged["fade_timeout"], 900)
        self.assertEqual(merged["keycap_style"], DEFAULT_SETTINGS["keycap_style"])

    def test_unknown_keys_are_ignored(self):
        merged = merge_settings({"nope": 1, "styling": {"unknown": 2}})
        self.assertEqual(merged, DEFAULT_SETTINGS)


class ParseInputLineTest(unittest.TestCase):
    """Line parsing for libinput and evtest output."""

    def test_libinput_key_press(self):
        line = " event3  KEYBOARD_KEY  +0.001s KEY_LEFTCTRL (29) pressed"
        self.assertEqual(parse_input_line(line), ("key", "KEY_LEFTCTRL", 29, "pressed"))

    def test_libinput_key_release(self):
        line = " event3  KEYBOARD_KEY  +0.002s KEY_C (46) released"
        self.assertEqual(parse_input_line(line), ("key", "KEY_C", 46, "released"))

    def test_evtest_key(self):
        line = "Event: time 1.0, type 1 (EV_KEY), code 30 (KEY_A), value 1"
        self.assertEqual(parse_input_line(line), ("key", "KEY_A", 30, "pressed"))

    def test_evtest_mouse_click(self):
        line = "Event: time 1.0, type 1 (EV_KEY), code 273 (BTN_RIGHT), value 1"
        self.assertEqual(parse_input_line(line), ("mouse", "RMB Click", 273, "pressed"))

    def test_libinput_pointer_button(self):
        line = " event5  POINTER_BUTTON  +0.1s BTN_LEFT (272) pressed, seat pointer"
        self.assertEqual(parse_input_line(line), ("mouse", "LMB Click", 272, "pressed"))

    def test_unrelated_line_is_ignored(self):
        self.assertIsNone(parse_input_line(" event3  POINTER_MOTION +1.0s 2/0"))


class MappingTest(unittest.TestCase):
    """Kernel key names to display text."""

    def test_display_keys(self):
        self.assertEqual(display_key("KEY_F5"), "F5")
        self.assertEqual(display_key("KEY_ENTER"), "Enter")
        self.assertEqual(display_key("KEY_UNKNOWN"), "UNKNOWN")

    def test_shifted_characters(self):
        self.assertEqual(key_char("KEY_A"), "a")
        self.assertEqual(key_char("KEY_A", shift=True), "A")
        self.assertEqual(key_char("KEY_1", shift=True), "!")
        self.assertEqual(key_char("KEY_ENTER"), "")

    def test_mac_symbols(self):
        self.assertEqual(mac_symbol("Super"), "⌘")
        self.assertEqual(mac_symbol("hello"), "hello")


class DeviceDiscoveryTest(unittest.TestCase):
    """Keyboard discovery from /proc/bus/input/devices."""

    def test_only_real_keyboards_are_listed(self):
        devices = discover_keyboards(DEVICES)
        self.assertEqual(
            devices,
            [
                {
                    "label": "AT Translated Set 2 keyboard (event3)",
                    "value": "/dev/input/event3",
                }
            ],
        )

    def test_libinput_is_preferred_for_all_keyboards(self):
        command, mouse, note = build_input_commands("all", False, [], True, True)
        self.assertEqual(command, ["libinput", "debug-events", "--show-keycodes"])
        self.assertEqual(mouse, [])
        self.assertEqual(note, "")

    def test_evtest_fallback_when_libinput_cli_is_missing(self):
        devices = [{"label": "kbd", "value": "/dev/input/event3"}]
        command, _mouse, note = build_input_commands("all", False, devices, False, True)
        self.assertEqual(command, ["evtest", "/dev/input/event3"])
        self.assertIn("evtest", note)

    def test_no_command_without_tools(self):
        command, _mouse, note = build_input_commands("all", False, [], False, False)
        self.assertIsNone(command)
        self.assertIn("libinput-tools", note)

    def test_selected_device_uses_evtest_and_optional_mouse(self):
        command, mouse, note = build_input_commands(
            "/dev/input/event7", True, [], True, True
        )
        self.assertEqual(command, ["evtest", "/dev/input/event7"])
        self.assertEqual(mouse, [["libinput", "debug-events"]])
        self.assertEqual(note, "")


class EngineTest(unittest.TestCase):
    """Keystroke state and history rules."""

    def test_shortcut_is_rendered_as_combo(self):
        state = engine()
        state.handle_key("KEY_LEFTCTRL", "pressed")
        self.assertTrue(state.handle_key("KEY_C", "pressed"))
        self.assertEqual(state.history[0]["keys"], ["Ctrl", "C"])
        self.assertEqual(state.history[0]["text"], "Ctrl + C")

    def test_normal_typing_is_private_by_default(self):
        state = engine()
        self.assertFalse(state.handle_key("KEY_A", "pressed"))
        self.assertEqual(state.history, [])

    def test_typed_text_respects_char_limit(self):
        state = engine(show_normal_keys=True, char_limit=5)
        for name in ("KEY_A", "KEY_B", "KEY_C", "KEY_D", "KEY_E", "KEY_F"):
            state.handle_key(name, "pressed")
        self.assertEqual(state.history[0]["text"], "bcdef")

    def test_backspace_deletes_from_the_buffer(self):
        state = engine(show_normal_keys=True)
        state.handle_key("KEY_A", "pressed")
        state.handle_key("KEY_B", "pressed")
        state.handle_key("KEY_BACKSPACE", "pressed")
        self.assertEqual(state.history[0]["text"], "a")

    def test_shift_is_typing_not_a_shortcut(self):
        state = engine(show_normal_keys=True)
        state.handle_key("KEY_LEFTSHIFT", "pressed")
        state.handle_key("KEY_A", "pressed")
        self.assertFalse(state.history[0]["is_combo"])
        self.assertEqual(state.history[0]["text"], "A")

    def test_history_limit_keeps_combo_and_text_lines(self):
        state = engine(show_normal_keys=True, history_limit=2)
        state.handle_key("KEY_LEFTCTRL", "pressed")
        state.handle_key("KEY_C", "pressed")
        state.handle_key("KEY_LEFTCTRL", "released")
        state.handle_key("KEY_A", "pressed")
        state.handle_key("KEY_B", "pressed")
        self.assertEqual(len(state.history), 2)
        self.assertTrue(state.history[0]["is_combo"])
        self.assertEqual(state.history[1]["text"], "ab")

    def test_lock_keys_can_be_ignored(self):
        state = engine(show_normal_keys=True)
        self.assertFalse(state.handle_key("KEY_CAPSLOCK", "pressed"))
        allowed = engine(show_normal_keys=True, ignore_filter_keys=False)
        self.assertTrue(allowed.handle_key("KEY_CAPSLOCK", "pressed"))

    def test_held_modifiers_keep_the_card_visible(self):
        state = engine(show_modifier_status=True)
        state.handle_key("KEY_LEFTCTRL", "pressed")
        self.assertTrue(state.visible)
        state.handle_key("KEY_LEFTCTRL", "released")
        self.assertFalse(state.visible)

    def test_standalone_modifiers_replace_the_previous_entry(self):
        state = engine(show_only_modifiers=True)
        state.handle_key("KEY_LEFTCTRL", "pressed")
        state.handle_key("KEY_LEFTSHIFT", "pressed")
        self.assertEqual(len(state.history), 1)
        self.assertEqual(state.history[0]["keys"], ["Ctrl", "Shift"])

    def test_mouse_clicks_are_opt_in(self):
        state = engine()
        self.assertFalse(state.handle_mouse("LMB Click"))
        self.assertTrue(engine(show_mouse_clicks=True).handle_mouse("LMB Click"))

    def test_clear_keeps_modifiers_but_reset_drops_them(self):
        state = engine(show_modifier_status=True)
        state.handle_key("KEY_LEFTCTRL", "pressed")
        state.handle_key("KEY_C", "pressed")
        self.assertTrue(state.clear())
        self.assertTrue(state.modifiers["ctrl"])
        self.assertTrue(state.reset())
        self.assertFalse(any(state.modifiers.values()))


if __name__ == "__main__":
    unittest.main()
