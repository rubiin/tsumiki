from time import monotonic

from services import recorder_service
from shared.widget_container import ButtonWidget
from utils.constants import ASSETS_DIR
from utils.i18n import _
from utils.icons import get_text_icon
from utils.widget_utils import nerd_font_icon


class RecorderWidget(ButtonWidget):
    """A widget to record the system"""

    def __init__(self, **kwargs):
        super().__init__(name="recorder", **kwargs)

        # Initial UI setup
        self.recording_idle_image = nerd_font_icon(
            icon=get_text_icon("recorder"),
            props={"style_classes": ["panel-font-icon"]},
        )
        self.container_box.add(self.recording_idle_image)

        self.set_tooltip_if_enabled(_("widget.recorder.stopped"))

        self.recorder_service = None

        self.connect("clicked", self.on_click)

        # Internal state
        self._recording_lottie = None
        self.initialized = False

    def lazy_init(self):
        """Initialize the recorder service if not already initialized."""
        if not self.initialized:
            self.recorder_service = recorder_service
            self._register_handlers(
                self.recorder_service,
                {"recording": self._update_ui},
            )
            self.initialized = True

    @property
    def recording_ongoing_lottie(self):
        from shared.lottie import LottieAnimation, LottieAnimationWidget

        if self._recording_lottie is None:
            self._recording_lottie = LottieAnimationWidget(
                LottieAnimation.from_file(
                    f"{ASSETS_DIR}/icons/recording.json",
                ),
                scale=0.30,
                h_align="center",
                v_align="center",
            )
        return self._recording_lottie

    def on_click(self, *_):
        """Start or stop recording the screen."""
        self.lazy_init()

        if not self.initialized:
            return  # Early exit if script not available

        if self.recorder_service.is_recording:
            self.recorder_service.screenrecord_stop()
        else:
            self.recorder_service.screenrecord_start(config=self.config)

    def _update_ui(self, _sender, is_recording: bool):
        self.container_box.set_opacity(0.0)
        current_children = self.container_box.get_children()

        if is_recording:
            if self.recording_idle_image in current_children:
                self.container_box.remove(self.recording_idle_image)
                self.container_box.add(self.recording_ongoing_lottie)

            self.recording_ongoing_lottie.play_loop()

            self.set_tooltip_if_enabled(_("widget.recorder.started"))
        else:
            if (
                self._recording_lottie
                and self.recording_ongoing_lottie in current_children
            ):
                self.container_box.remove(self.recording_ongoing_lottie)
                self.container_box.add(self.recording_idle_image)

                self.recording_ongoing_lottie.stop_play()

            self.set_tooltip_if_enabled(_("widget.recorder.stopped"))

        self._start_recorder_fade()

    _RECORDER_FADE_TIMER = "recorder-fade"

    def _start_recorder_fade(self):
        self._recorder_fade_started = monotonic()
        self._schedule_repeater(
            self._RECORDER_FADE_TIMER,
            16,
            self._advance_recorder_fade,
        )

    def _advance_recorder_fade(self) -> bool:
        elapsed_ms = (monotonic() - self._recorder_fade_started) * 1000
        progress = min(1.0, elapsed_ms / 160.0)
        self.container_box.set_opacity(progress)
        if progress < 1.0:
            return True
        self.container_box.set_opacity(1.0)
        return False
