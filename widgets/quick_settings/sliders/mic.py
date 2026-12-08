from utils.icons import get_text_icon

from .audio_device import AudioDeviceSlider


class MicrophoneSlider(AudioDeviceSlider):
    """A widget to display a scale for microphone settings."""

    device_attr = "microphone"
    submenu_attr = "mic_submenu"
    chevron_default = True
    default_icon = "microphone.medium"
    pixel_size = 16
    overamplified = False

    def _icon_name(self, volume, muted):
        state = "muted" if muted else "high"
        return get_text_icon(f"microphone.{state}")
