"""Tests for the python-wayland window capture service helpers."""

import unittest
from unittest import mock

from PIL import Image

from services.window_capture import (
    WindowCaptureService,
    WindowInfo,
    build_preview_image,
    pick_window,
    window_handle,
    wl_format_to_pillow,
)


class WindowHandleTest(unittest.TestCase):
    """Hyprland addresses become the protocol's 32-bit window handles."""

    def test_full_hyprland_address_is_masked_to_32_bits(self):
        self.assertEqual(window_handle("0x5584f080e9a0"), 0xF080E9A0)

    def test_bare_hex_address_is_accepted(self):
        self.assertEqual(window_handle("d161e7b0"), 0xD161E7B0)

    def test_non_hex_and_empty_addresses_are_rejected(self):
        for value in ("", "0x", "not-a-window", "0x0", 0, None, True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                window_handle(value)


class WlFormatTest(unittest.TestCase):
    """wl_shm pixel formats map to Pillow raw modes."""

    def test_argb_and_xrgb_map_to_bgra(self):
        self.assertEqual(wl_format_to_pillow(0), ("RGBA", "BGRA"))
        self.assertEqual(wl_format_to_pillow(1), ("RGBA", "BGRA"))

    def test_abgr_and_xbgr_map_to_rgba(self):
        self.assertEqual(wl_format_to_pillow(0x34324241), ("RGBA", "RGBA"))
        self.assertEqual(wl_format_to_pillow(0x34324258), ("RGBA", "RGBA"))

    def test_unknown_format_is_rejected(self):
        with self.assertRaises(ValueError):
            wl_format_to_pillow(0xDEADBEEF)


class BuildPreviewImageTest(unittest.TestCase):
    """Raw shm pixels become a scaled, upright RGB preview."""

    @staticmethod
    def _bgra_pixels(rows: int, columns: int) -> bytes:
        # Red, green and blue rows in BGRA order.
        row = bytes([0, 0, 255, 255])
        return row * rows * columns

    def test_pixels_are_converted_to_rgb(self):
        image = build_preview_image(
            self._bgra_pixels(1, 1), 1, 1, 4, 0
        )
        self.assertEqual(image.mode, "RGB")
        self.assertEqual(image.getpixel((0, 0)), (255, 0, 0))

    def test_y_invert_flag_flips_rows(self):
        top = bytes([0, 0, 255, 255])  # red
        bottom = bytes([255, 0, 0, 255])  # blue
        image = build_preview_image(top + bottom, 1, 2, 4, 0, flags=1)
        self.assertEqual(image.getpixel((0, 0)), (0, 0, 255))
        self.assertEqual(image.getpixel((0, 1)), (255, 0, 0))

    def test_image_is_scaled_to_fit_max_size(self):
        image = build_preview_image(
            self._bgra_pixels(4, 4), 4, 4, 16, 0, max_size=(2, 2)
        )
        self.assertEqual(image.size, (2, 2))

    def test_small_image_is_not_upscaled(self):
        image = build_preview_image(
            self._bgra_pixels(2, 2), 2, 2, 8, 0, max_size=(480, 300)
        )
        self.assertEqual(image.size, (2, 2))


class PickWindowTest(unittest.TestCase):
    """Window selection follows address, app_id, title, then substring."""

    def setUp(self):
        self.windows = [
            WindowInfo("0x1", "Downloads - Dolphin", "org.kde.dolphin"),
            WindowInfo("0x2", "Media - VLC", "vlc"),
        ]

    def test_explicit_address_wins(self):
        chosen = pick_window(self.windows, address="0x2", app_id="org.kde.dolphin")
        self.assertEqual(chosen, WindowInfo("0x2"))

    def test_app_id_matches_before_title_and_substring(self):
        chosen = pick_window(
            self.windows, app_id="vlc", title="Downloads - Dolphin"
        )
        self.assertEqual(chosen.address, "0x2")

    def test_title_and_substring_fallbacks(self):
        self.assertEqual(
            pick_window(self.windows, title="Downloads - Dolphin").address, "0x1"
        )
        self.assertEqual(pick_window(self.windows, match="media").address, "0x2")

    def test_no_match_returns_none(self):
        self.assertIsNone(pick_window(self.windows, match="firefox"))


class AsyncCaptureTest(unittest.TestCase):
    """Callbacks run on idle and carry the image or error."""

    def setUp(self):
        WindowCaptureService.reset_instance()
        self.service = WindowCaptureService()

    def test_success_invokes_done_on_idle(self):
        image = Image.new("RGB", (1, 1))
        done = mock.Mock()
        error = mock.Mock()
        sync = mock.Mock(return_value=image)
        with (
            mock.patch.object(self.service, "capture_window_sync", sync),
            mock.patch("services.window_capture.blocking_thread") as thread,
            mock.patch(
                "services.window_capture.GLib.idle_add",
                side_effect=lambda cb, *args: cb(*args),
            ),
        ):
            self.service.capture_active_window(
                on_done=done, on_error=error, max_size=(10, 10)
            )
            thread.call_args.args[0]()

        done.assert_called_once_with(image)
        error.assert_not_called()
        sync.assert_called_once_with(
            address="",
            app_id="",
            title="",
            match="",
            output_path=None,
            include_cursor=False,
            max_size=(10, 10),
        )

    def test_failure_invokes_error_on_idle(self):
        done = mock.Mock()
        error = mock.Mock()
        failure = RuntimeError("No active window")
        with (
            mock.patch.object(
                self.service, "capture_window_sync", side_effect=failure
            ),
            mock.patch("services.window_capture.blocking_thread") as thread,
            mock.patch(
                "services.window_capture.GLib.idle_add",
                side_effect=lambda cb, *args: cb(*args),
            ),
        ):
            self.service.capture_window(on_done=done, on_error=error)
            thread.call_args.args[0]()

        error.assert_called_once_with(failure)
        done.assert_not_called()


if __name__ == "__main__":
    unittest.main()
