import unittest
from unittest import mock

from tests.helpers import bare_quotes

try:
    import gi

    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf

    from shared import media as media_module
    from shared.media import (
        _LIGHT_ART_LUMINANCE_THRESHOLD,
        _SEEKBAR_TIMER,
        PlayerBox,
        PlayerBoxStack,
        _average_luminance,
        css_image_url,
    )
    from utils.change_cache import ChangeCache

    HAS_GDKPIXBUF = True
except (ImportError, ValueError):
    HAS_GDKPIXBUF = False


@unittest.skipUnless(HAS_GDKPIXBUF, "GdkPixbuf bindings unavailable")
class AverageLuminanceTest(unittest.TestCase):
    """Artwork luminance classification for text contrast."""

    def _solid_pixbuf(self, rgba: int) -> GdkPixbuf.Pixbuf:
        pixbuf = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 4, 4)
        pixbuf.fill(rgba)
        return pixbuf

    def test_white_image_is_max_luminance(self):
        lum = _average_luminance(self._solid_pixbuf(0xFFFFFFFF))
        self.assertAlmostEqual(lum, 1.0, places=2)
        self.assertGreater(lum, _LIGHT_ART_LUMINANCE_THRESHOLD)

    def test_black_image_is_zero_luminance(self):
        lum = _average_luminance(self._solid_pixbuf(0x00000000))
        self.assertAlmostEqual(lum, 0.0, places=2)
        self.assertLess(lum, _LIGHT_ART_LUMINANCE_THRESHOLD)

    def test_luminance_is_normalized(self):
        lum = _average_luminance(self._solid_pixbuf(0xFFFFFFFF))
        self.assertTrue(0.0 <= lum <= 1.0)

    def test_grayscale_channels_weighted(self):
        # Green channel dominates perceptual luminance (weight 0.7152).
        green = _average_luminance(self._solid_pixbuf(0x00FF00FF))
        blue = _average_luminance(self._solid_pixbuf(0x0000FFFF))
        self.assertGreater(green, blue)

    def test_alpha_only_pixbuf_returns_none(self):
        # Fewer than 3 channels cannot be classified.
        pixbuf = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 4, 4)
        pixbuf.fill(0xFFFFFFFF)

        # Simulate a 1-channel buffer by asserting None from a stub.
        class _Stub:
            def get_n_channels(self):
                return 1

        self.assertIsNone(_average_luminance(_Stub()))


@unittest.skipUnless(HAS_GDKPIXBUF, "GdkPixbuf bindings unavailable")
class _FakePlayerStack:
    """Minimal stand-in for the GTK Stack used by PlayerBoxStack."""

    def __init__(self):
        self._children = []
        self.removed = []
        self.visible_child = None

    @property
    def children(self):
        return list(self._children)

    @children.setter
    def children(self, value):
        self._children = list(value)

    def get_children(self):
        return list(self._children)

    def discard(self, box):
        if box in self._children:
            self._children.remove(box)

    def remove(self, box):
        self.discard(box)
        self.removed.append(box)

    def set_visible_child(self, box):
        self.visible_child = box


@unittest.skipUnless(HAS_GDKPIXBUF, "GdkPixbuf bindings unavailable")
class PlayerBoxStackLostPlayerTest(unittest.TestCase):
    """on_lost_player removes the vanished card, falls back, hides when empty."""

    def _make_stack(self, player_names, current=0, section=None):
        """Build a PlayerBoxStack without touching GTK widget init."""
        stack = PlayerBoxStack.__new__(PlayerBoxStack)
        stack.config = {"ignore": []}
        stack.current_stack_pos = current
        stack._section = section
        stack.set_visible = mock.Mock()

        player_stack = _FakePlayerStack()
        for name in player_names:
            box = mock.Mock()
            box.player_name = name
            box.player.playback_status = "playing"
            # GTK's destroy() drops the widget from its parent.
            box.destroy.side_effect = lambda box=box: player_stack.discard(box)
            player_stack.children = [*player_stack.children, box]
        stack.player_stack = player_stack
        return stack

    def _box(self, stack, name):
        for box in stack.player_stack.get_children():
            if box.player_name == name:
                return box
        raise AssertionError(f"box {name!r} not found")

    def test_lost_player_card_is_removed(self):
        stack = self._make_stack(["vlc", "mpd"])
        vlc = self._box(stack, "vlc")

        stack.on_lost_player(mock.Mock(), "vlc")

        vlc.destroy.assert_called_once()
        self.assertIn(vlc, stack.player_stack.removed)

    def test_falls_back_to_remaining_player(self):
        stack = self._make_stack(["vlc", "mpd"], current=0)
        mpd = self._box(stack, "mpd")

        stack.on_lost_player(mock.Mock(), "vlc")

        stack.set_visible.assert_called_once_with(True)
        self.assertIs(stack.player_stack.visible_child, mpd)
        self.assertEqual(stack.current_stack_pos, 0)

    def test_position_clamped_when_visible_player_vanished(self):
        stack = self._make_stack(["vlc", "mpd"], current=1)
        vlc = self._box(stack, "vlc")

        stack.on_lost_player(mock.Mock(), "mpd")

        self.assertEqual(stack.current_stack_pos, 0)
        self.assertIs(stack.player_stack.visible_child, vlc)

    def test_last_player_hides_stack_and_section(self):
        section = mock.Mock()
        stack = self._make_stack(["vlc"], section=section)

        stack.on_lost_player(mock.Mock(), "vlc")

        stack.set_visible.assert_called_once_with(False)
        section.set_visible.assert_called_once_with(False)
        self.assertIsNone(stack.player_stack.visible_child)

    def test_vanished_after_exit_destroy_is_a_safe_noop_for_the_card(self):
        # The card may already be gone before player-vanished is emitted.
        stack = self._make_stack(["vlc", "mpd"], current=0)
        vlc = self._box(stack, "vlc")
        mpd = self._box(stack, "mpd")
        vlc.destroy()  # simulate the exit-path cleanup

        stack.on_lost_player(mock.Mock(), "vlc")

        mpd.destroy.assert_not_called()
        self.assertIs(stack.player_stack.visible_child, mpd)

    def test_last_player_vanishing_then_a_new_player_shows_the_section_again(self):
        section = mock.Mock()
        stack = self._make_stack(["vlc"], section=section)

        stack.on_lost_player(mock.Mock(), "vlc")
        section.set_visible.assert_called_once_with(False)
        stack.set_visible.assert_called_once_with(False)

        raw_player = mock.Mock()
        raw_player.props.player_name = "mpd"
        raw_player.get_property.return_value = "mpd"
        new_box = mock.Mock()
        new_box.player_name = "mpd"
        new_box.player.playback_status = "playing"

        with mock.patch.object(media_module, "PlayerBox", return_value=new_box):
            stack.on_new_player(mock.Mock(), raw_player)

        section.set_visible.assert_called_with(True)
        stack.set_visible.assert_called_with(True)

    def test_new_player_shows_stack_and_section_again(self):
        section = mock.Mock()
        stack = self._make_stack([], section=section)
        raw_player = mock.Mock()
        raw_player.props.player_name = "mpd"
        raw_player.get_property.return_value = "mpd"
        new_box = mock.Mock()
        new_box.player_name = "mpd"
        new_box.player.playback_status = "playing"

        with mock.patch.object(media_module, "PlayerBox", return_value=new_box):
            stack.on_new_player(mock.Mock(), raw_player)

        stack.set_visible.assert_called_with(True)
        section.set_visible.assert_called_with(True)
        self.assertIs(stack.player_stack.visible_child, new_box)


@unittest.skipUnless(HAS_GDKPIXBUF, "GdkPixbuf bindings unavailable")
class PlayerBoxStackHideWhenStoppedTest(unittest.TestCase):
    """``hide_when_stopped`` mirrors the bar widget's hide_when_no_player."""

    def _make_stack(self, players, current=0, section=None):
        """players: list of (name, playback_status)."""
        stack = PlayerBoxStack.__new__(PlayerBoxStack)
        stack.config = {"ignore": [], "hide_when_stopped": True}
        stack.current_stack_pos = current
        stack._section = section
        stack.set_visible = mock.Mock()

        player_stack = _FakePlayerStack()
        for name, status in players:
            box = mock.Mock()
            box.player_name = name
            box.player.playback_status = status
            box.destroy.side_effect = lambda box=box: player_stack.discard(box)
            player_stack.children = [*player_stack.children, box]
        stack.player_stack = player_stack
        return stack

    def test_a_stopped_player_hides_the_section(self):
        section = mock.Mock()
        stack = self._make_stack([("vlc", "stopped")], section=section)

        stack._refresh_media_state()

        stack.set_visible.assert_called_once_with(False)
        section.set_visible.assert_called_once_with(False)

    def test_a_paused_player_stays_visible(self):
        stack = self._make_stack([("vlc", "paused")])

        stack._refresh_media_state()

        stack.set_visible.assert_called_once_with(True)

    def test_a_playing_player_beats_a_stopped_one(self):
        stack = self._make_stack([("vlc", "stopped"), ("mpd", "playing")])

        stack._refresh_media_state()

        stack.set_visible.assert_called_once_with(True)
        self.assertIs(stack.player_stack.visible_child.player_name, "mpd")

    def test_explicit_off_keeps_stopped_players_visible(self):
        stack = self._make_stack([("vlc", "stopped")])
        stack.config = {"ignore": [], "hide_when_stopped": False}

        stack._refresh_media_state()

        stack.set_visible.assert_called_once_with(True)

    def test_pausing_hides_then_playing_shows_again(self):
        section = mock.Mock()
        stack = self._make_stack([("vlc", "playing")], section=section)
        stack._refresh_media_state()

        box = stack.player_stack.get_children()[0]
        box.player.playback_status = "stopped"
        stack._refresh_media_state()
        stack.set_visible.assert_called_with(False)

        box.player.playback_status = "playing"
        stack._refresh_media_state()
        stack.set_visible.assert_called_with(True)


@unittest.skipUnless(HAS_GDKPIXBUF, "GdkPixbuf bindings unavailable")
class PlayerBoxSeekbarTickTest(unittest.TestCase):
    """The 1 Hz seekbar tick must only run while playback advances."""

    _POSITION = 1_000_000
    _LENGTH = 10_000_000

    def _make_player(self, status="playing"):
        player = mock.Mock()
        player.playback_status = status
        player.position = self._POSITION
        player.length = self._LENGTH
        # on_playback_change reads the status through the GObject property.
        player.get_property.side_effect = lambda name: (
            status if name == "playback-status" else None
        )
        return player

    def _make_box(self, player):
        """Build a PlayerBox without touching GTK widget init."""
        box = PlayerBox.__new__(PlayerBox)
        box.player = player
        box.exit = False
        box._repeaters = []
        box._handlers = []
        box._timeouts = {}
        box.time_label = mock.Mock()
        box.progress_bar = mock.Mock()
        box.progress_bar.get_dragging.return_value = False
        box.play_pause_icon = mock.Mock()
        return box

    def test_paused_player_stops_the_tick_without_redrawing(self):
        box = self._make_box(self._make_player(status="paused"))

        self.assertFalse(box._move_seekbar())

        box.time_label.set_label.assert_not_called()
        box.progress_bar.set_value.assert_not_called()

    def test_stopped_player_stops_the_tick_without_redrawing(self):
        box = self._make_box(self._make_player(status="stopped"))

        self.assertFalse(box._move_seekbar())

        box.time_label.set_label.assert_not_called()

    def test_playing_player_keeps_ticking_and_redraws(self):
        box = self._make_box(self._make_player(status="playing"))

        self.assertTrue(box._move_seekbar())

        box.time_label.set_label.assert_called_once()
        box.progress_bar.set_value.assert_called_once_with(0.1)

    def test_dragging_player_is_not_redrawn(self):
        box = self._make_box(self._make_player(status="playing"))
        box.progress_bar.get_dragging.return_value = True

        self.assertTrue(box._move_seekbar())

        box.time_label.set_label.assert_not_called()

    def test_missing_player_stops_the_tick(self):
        box = self._make_box(None)

        self.assertFalse(box._move_seekbar())

    def test_pause_stops_the_running_tick(self):
        box = self._make_box(self._make_player(status="paused"))
        box._timeouts[_SEEKBAR_TIMER] = 5

        with mock.patch("shared.widget_container.remove_handler") as remove_handler:
            box.on_playback_change(box.player, None)

        remove_handler.assert_called_once_with(5)
        self.assertNotIn(_SEEKBAR_TIMER, box._timeouts)

    def test_resume_restarts_the_tick(self):
        box = self._make_box(self._make_player(status="playing"))

        with (
            mock.patch("shared.widget_container.GLib") as glib,
            mock.patch("shared.widget_container.remove_handler"),
        ):
            glib.timeout_add.return_value = 4321
            box.on_playback_change(box.player, None)

        self.assertEqual(box._timeouts[_SEEKBAR_TIMER], 4321)

    def test_starting_the_tick_is_idempotent(self):
        box = self._make_box(self._make_player(status="playing"))

        with (
            mock.patch("shared.widget_container.GLib") as glib,
            mock.patch("shared.widget_container.remove_handler"),
        ):
            glib.timeout_add.return_value = 4321
            box._start_seekbar_timer()
            box._start_seekbar_timer()

        glib.timeout_add.assert_called_once()

    def test_tick_is_not_restarted_after_exit(self):
        box = self._make_box(self._make_player(status="playing"))
        box.exit = True

        with (
            mock.patch("shared.widget_container.GLib") as glib,
            mock.patch("shared.widget_container.remove_handler"),
        ):
            box._start_seekbar_timer()

        glib.timeout_add.assert_not_called()
        self.assertEqual({}, box._timeouts)


@unittest.skipUnless(HAS_GDKPIXBUF, "GdkPixbuf bindings unavailable")
class CssImageUrlTest(unittest.TestCase):
    """A quote in an artwork path silently drops the whole CSS declaration."""

    def test_a_quote_in_the_path_is_escaped(self):
        self.assertEqual(
            "/music/Bob\\'s cover.jpg", css_image_url("/music/Bob's cover.jpg")
        )

    def test_backslashes_are_escaped_before_quotes(self):
        self.assertEqual("C:\\\\art\\\\x.jpg", css_image_url("C:\\art\\x.jpg"))

    def test_a_plain_path_is_untouched(self):
        self.assertEqual("/music/cover.png", css_image_url("/music/cover.png"))


@unittest.skipUnless(HAS_GDKPIXBUF, "GdkPixbuf bindings unavailable")
class PlayerBoxArtworkTest(unittest.TestCase):
    """Artwork changes must not reparse the same CSS over and over."""

    def _make_box(self, light_art=False):
        box = PlayerBox.__new__(PlayerBox)
        box.exit = False
        box.fallback_cover_path = "/fallback.png"
        box._last_temp_art_path = None
        box._art_cache = ChangeCache()
        box.set_style = mock.Mock()
        box.add_style_class = mock.Mock()
        box.remove_style_class = mock.Mock()
        box._classify_art = mock.Mock(return_value=light_art)
        return box

    def _update(self, box, path):
        with mock.patch("shared.media.os.path.isfile", return_value=True):
            box._update_art(path)

    def test_a_quoted_artwork_path_stays_valid_css(self):
        box = self._make_box()

        self._update(box, "/music/Bob's cover.jpg")

        style = box.set_style.call_args[0][0]
        self.assertIn("/music/Bob\\'s cover.jpg", style)
        # Only the two url() delimiters may be unescaped quotes.
        self.assertEqual(2, bare_quotes(style))

    def test_a_backslashed_artwork_path_stays_valid_css(self):
        box = self._make_box()

        self._update(box, "C:\\music\\cover.png")

        style = box.set_style.call_args[0][0]
        self.assertIn("C:\\\\music\\\\cover.png", style)
        self.assertEqual(2, bare_quotes(style))

    def test_an_unchanged_cover_is_not_reapplied(self):
        box = self._make_box()

        for _ in range(5):
            self._update(box, "/music/cover.png")

        box.set_style.assert_called_once()

    def test_a_new_cover_is_applied(self):
        box = self._make_box()

        self._update(box, "/music/a.png")
        self._update(box, "/music/b.png")

        self.assertEqual(2, box.set_style.call_count)

    def test_a_missing_file_falls_back_to_the_cover(self):
        box = self._make_box()

        with mock.patch("shared.media.os.path.isfile", return_value=False):
            box._update_art("/music/gone.png")

        self.assertIn("/fallback.png", box.set_style.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
