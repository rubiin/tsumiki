from time import monotonic

from fabric.utils import GLib, remove_handler
from fabric.widgets.label import Label

from shared.widget_container import ButtonWidget
from utils.functions import get_defaults
from utils.widget_utils import nerd_font_icon

_STOPWATCH_DEFAULTS = get_defaults("widgets.stopwatch", {})


class StopWatchWidget(ButtonWidget):
    """Widget to display a stopwatch."""

    def __init__(
        self,
        **kwargs,
    ):
        super().__init__(name="stopwatch", **kwargs)

        self.start_time = 0
        self.elapsed_time = 0
        self.running = False
        self._destroyed = False

        self.icon = nerd_font_icon(
            icon=self.config.get("stopped_icon", _STOPWATCH_DEFAULTS["stopped_icon"]),
            props={"style_classes": ["panel-font-icon"]},
        )

        self.time_label = Label(label="00:00", style_classes="panel-text")
        self.container_box.children = (self.icon, self.time_label)

        self.timeout_id = None
        self.connect("clicked", self.on_click)
        self.connect("unmap", self._on_unmap)
        self.connect("destroy", self._on_destroy)

    def _start_timer(self):
        if self.timeout_id is not None:
            return
        self.timeout_id = self._register_repeater(
            GLib.timeout_add(1000, self.update_time)
        )

    def _stop_timer(self):
        if self.timeout_id is None:
            return
        remove_handler(self.timeout_id)
        self.timeout_id = None

    def _on_unmap(self, *_):
        if not self.running:
            self._stop_timer()

    def _on_destroy(self, *_):
        self._destroyed = True
        self._stop_timer()

    # stop or run on click
    def on_click(self, *_):
        if self.running:
            self.running = False
            self._stop_timer()
            self.icon.set_label(
                self.config.get("stopped_icon", _STOPWATCH_DEFAULTS["stopped_icon"]),
            )
        else:
            self.running = True
            self.start_time = monotonic() - self.elapsed_time
            self.icon.set_label(
                self.config.get("running_icon", _STOPWATCH_DEFAULTS["running_icon"]),
            )
            self._start_timer()

    def update_time(self):
        if getattr(self, "_destroyed", False):
            self.timeout_id = None
            return False
        if self.running:
            self.elapsed_time = monotonic() - self.start_time
            minutes, seconds = divmod(self.elapsed_time, 60)
            self.time_label.set_text(f"{int(minutes):02}:{int(seconds):02}")
        return True
