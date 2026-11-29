import unittest
from unittest.mock import Mock, patch

from fabric.utils import Gtk

from modules.screenkey import ScreenkeyOverlay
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


if __name__ == "__main__":
    unittest.main()
