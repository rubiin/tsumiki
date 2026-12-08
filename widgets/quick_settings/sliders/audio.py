from utils.widget_utils import get_audio_icon_name
from widgets.quick_settings.sliders.audio_device import AudioDeviceSlider


class AudioSlider(AudioDeviceSlider):
    """A scale for audio settings (device or per-application streams)."""

    device_attr = "speaker"
    submenu_attr = "audio_submenu"
    chevron_default = False
    default_icon = "volume.high"
    pixel_size = 20
    overamplified = True

    def _icon_name(self, volume, muted):
        return get_audio_icon_name(volume, muted)["icon_text"]
