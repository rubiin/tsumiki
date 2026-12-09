"""Regression: the audio chevron belongs to the slider row, not the scale.

``AudioDeviceSlider`` used to assign ``end_children`` on the ``AnimatedScale``,
which has no ``center_box`` attribute, so every quick settings volume slider
without a chevron crashed on construction.
"""

import unittest
from unittest import mock

from shared.setting_scale import SettingSlider
from widgets.quick_settings.sliders.audio_device import AudioDeviceSlider


def _stub_slider_init(self, **_kwargs):
    self.center_box = mock.Mock()
    self.scale = mock.Mock()
    self.icon_button = mock.Mock()
    self.connect = mock.Mock()


class AudioDeviceChevronTest(unittest.TestCase):
    """The optional chevron is attached to the slider's center box."""

    def _build(self, show_chevron: bool):
        with (
            mock.patch.object(SettingSlider, "__init__", _stub_slider_init),
            mock.patch.object(AudioDeviceSlider, "update_state"),
            mock.patch(
                "widgets.quick_settings.sliders.audio_device.HoverButton"
            ) as hover_button,
            mock.patch("widgets.quick_settings.sliders.audio_device.nerd_font_icon"),
        ):
            slider = AudioDeviceSlider(
                audio_stream=mock.Mock(volume=50, muted=False),
                show_chevron=show_chevron,
            )
        return slider, hover_button

    def test_chevron_is_added_to_the_slider_row(self):
        slider, hover_button = self._build(show_chevron=True)

        self.assertEqual((hover_button.return_value,), slider.center_box.end_children)
        self.assertIs(slider.chevron_btn, hover_button.return_value)

    def test_chevron_is_skipped_when_not_requested(self):
        slider, _ = self._build(show_chevron=False)

        self.assertFalse(hasattr(slider, "chevron_btn"))
