from fabric.utils import cooldown

from services import audio_service
from shared.buttons import HoverButton
from shared.setting_scale import SettingSlider
from utils.icons import get_text_icon
from utils.widget_utils import nerd_font_icon


class AudioDeviceSlider(SettingSlider):
    """Base slider for an audio device or stream."""

    device_attr = ""
    submenu_attr = ""
    chevron_default = False
    default_icon = "volume.high"
    pixel_size = 20
    overamplified = False

    def __init__(self, audio_stream=None, show_chevron=None):
        self.client = audio_service
        self.audio_stream = audio_stream
        self._stream_handler = None
        self._destroyed = False
        if show_chevron is None:
            show_chevron = self.chevron_default

        super().__init__(
            icon_name=get_text_icon(self.default_icon),
            start_value=0,
            pixel_size=self.pixel_size,
        )

        if show_chevron:
            self.chevron_icon = nerd_font_icon(
                icon=get_text_icon("chevron.right"),
                props={"style_classes": ["chevron-icon"]},
            )
            self.chevron_btn = HoverButton(
                style_classes="audio-chevron-button",
                child=self.chevron_icon,
                on_clicked=self.on_button_click,
            )
            self.scale.center_box.end_children = (self.chevron_btn,)

        if not audio_stream:
            self.client.connect("changed", self.init_device_audio)
            if self._default_stream():
                self.init_device_audio()
        else:
            self.update_state()
            self._stream_handler = self.audio_stream.connect(
                "changed", self.update_state
            )

        self.scale.connect("change-value", self.on_scale_move)
        self.icon_button.connect("clicked", self.on_mute_click)
        self.connect("destroy", self._on_destroy)

    def _default_stream(self):
        return getattr(self.client, self.device_attr)

    def init_device_audio(self, *_):
        stream = self._default_stream()
        if not stream:
            return
        self.audio_stream = stream
        self.update_state()
        self.client.disconnect_by_func(self.init_device_audio)
        self.client.connect(f"{self.device_attr}-changed", self.update_state)

    def _on_destroy(self, *_):
        self._destroyed = True
        if self._stream_handler is not None and self.audio_stream is not None:
            self.audio_stream.disconnect(self._stream_handler)
            self._stream_handler = None

    def update_state(self, *_):
        if not self.audio_stream or self._destroyed:
            return

        volume = round(self.audio_stream.volume)
        is_muted = self.audio_stream.muted
        self.scale.set_sensitive(not is_muted)
        self.toggle_css_class("muted", is_muted)

        if volume == round(self.scale.get_value()):
            return

        if self.overamplified:
            self.toggle_css_class("overamplified", volume > 100)

        self.scale.set_value(volume)
        self.set_scale_tooltip(f"{volume}%")
        self.set_value_label(volume)
        self.update_icon(volume)

    def update_icon(self, volume=0):
        if not self.audio_stream:
            return
        self.icon.set_label(self._icon_name(volume, self.audio_stream.muted))

    def _icon_name(self, volume, muted):
        raise NotImplementedError

    @cooldown(0.1)
    def on_scale_move(self, _, __, moved_pos: float):
        if self.audio_stream:
            self.audio_stream.volume = moved_pos

    def on_button_click(self, *_):
        parent = self.get_parent()
        while parent and not hasattr(parent, self.submenu_attr):
            parent = parent.get_parent()
        submenu = getattr(parent, self.submenu_attr, None) if parent else None
        if submenu:
            is_visible = submenu.toggle_reveal()
            self.chevron_icon.set_label(
                get_text_icon("chevron.down")
                if is_visible
                else get_text_icon("chevron.right")
            )

    def on_mute_click(self, *_):
        if self.audio_stream:
            self.audio_stream.muted = not self.audio_stream.muted
