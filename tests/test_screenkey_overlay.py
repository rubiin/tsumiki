import unittest
from unittest.mock import Mock, patch

from fabric.utils import Gtk

from modules.screenkey import ScreenkeyOverlay
from services.screenkey import ScreenkeyEngine
from shared.widget_container import BaseWindow


class ScreenkeyAnchorTest(unittest.TestCase):
    """The configured anchor positions the card within the full-screen layer."""

    def test_card_alignment_for_each_anchor(self):
        start, center, end = Gtk.Align.START, Gtk.Align.CENTER, Gtk.Align.END
        anchors = {
            "top-left": (start, start),
            "top": (center, start),
            "top-center": (center, start),
            "top-right": (end, start),
            "center-left": (start, center),
            "center": (center, center),
            "center-right": (end, center),
            "bottom-left": (start, end),
            "bottom-center": (center, end),
            "bottom-right": (end, end),
        }
        with (
            patch.object(BaseWindow, "__init__", return_value=None),
            patch.object(ScreenkeyOverlay, "add"),
            patch.object(ScreenkeyOverlay, "show_all"),
            patch.object(ScreenkeyOverlay, "_on_updated"),
            patch("modules.screenkey.ensure_directory"),
            patch("modules.screenkey.screenkey_service", Mock()),
        ):
            for anchor, expected in anchors.items():
                with self.subTest(anchor=anchor):
                    overlay = ScreenkeyOverlay(
                        {"modules": {"screenkey": {"anchor": anchor}}}
                    )
                    self.assertEqual(
                        (overlay.card.get_halign(), overlay.card.get_valign()), expected
                    )
                    self.assertTrue(overlay.card.get_vexpand())
                    self.assertEqual(
                        (overlay.revealer.get_halign(), overlay.revealer.get_valign()),
                        expected,
                    )
                    self.assertTrue(overlay.revealer.get_vexpand())


class ScreenkeyMotionTest(unittest.TestCase):
    """The overlay responds to events without replaying old history."""

    def setUp(self):
        engine = ScreenkeyEngine({"show_shortcuts": True, "history_limit": 2})
        service = Mock(engine=engine)
        with (
            patch.object(BaseWindow, "__init__", return_value=None),
            patch.object(ScreenkeyOverlay, "add"),
            patch.object(ScreenkeyOverlay, "show_all"),
            patch("modules.screenkey.ensure_directory"),
            patch("modules.screenkey.screenkey_service", service),
        ):
            self.overlay = ScreenkeyOverlay({"modules": {"screenkey": {}}})
        self.engine = engine

    def test_reveals_on_input_and_preserves_content_during_fade_out(self):
        self.assertFalse(self.overlay.revealer.get_reveal_child())
        self.engine.handle_key("KEY_LEFTCTRL", "pressed")
        self.engine.handle_key("KEY_C", "pressed")
        self.overlay._on_updated()
        self.assertTrue(self.overlay.revealer.get_reveal_child())
        row = self.overlay.history_box.get_children()[-1]
        self.engine.clear()
        self.overlay._on_updated()
        self.assertFalse(self.overlay.revealer.get_reveal_child())
        self.assertIs(self.overlay.history_box.get_children()[-1], row)

    def test_repeated_shortcut_is_highlighted_but_modifier_update_is_not(self):
        self.engine.handle_key("KEY_LEFTCTRL", "pressed")
        self.engine.handle_key("KEY_C", "pressed")
        self.overlay._on_updated()
        first = self.overlay.history_box.get_children()[-1]
        self.assertIn("screenkey-event-new", first.get_style_context().list_classes())
        self.engine.handle_key("KEY_LEFTCTRL", "released")
        self.overlay._on_updated()
        self.assertIs(self.overlay.history_box.get_children()[-1], first)
        self.engine.handle_key("KEY_LEFTCTRL", "pressed")
        self.engine.handle_key("KEY_C", "pressed")
        self.overlay._on_updated()
        rows = self.overlay.history_box.get_children()
        second = rows[-1]
        self.assertIsNot(first, second)
        self.assertIn("screenkey-event-new", second.get_style_context().list_classes())
        self.assertNotIn(
            "screenkey-event-new", rows[0].get_style_context().list_classes()
        )

    def test_mouse_clicks_receive_a_new_event_highlight(self):
        self.engine.settings["show_mouse_clicks"] = True
        self.engine.handle_mouse("LMB Click")
        self.overlay._on_updated()
        row = self.overlay.history_box.get_children()[-1]
        self.assertIn("screenkey-event-new", row.get_style_context().list_classes())

    def test_modifier_only_reveal_does_not_restore_stale_history(self):
        self.engine.handle_key("KEY_LEFTCTRL", "pressed")
        self.engine.handle_key("KEY_C", "pressed")
        self.overlay._on_updated()
        self.engine.reset()
        self.overlay._on_updated()
        self.engine.settings["show_modifier_status"] = True
        self.engine.handle_key("KEY_LEFTCTRL", "pressed")
        self.overlay._on_updated()
        self.assertEqual(self.overlay.history_box.get_children(), [])


if __name__ == "__main__":
    unittest.main()
