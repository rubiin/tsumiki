from functools import partial
from importlib import import_module
from time import monotonic
from typing import Literal

from fabric.utils import idle_add
from fabric.widgets.box import Box
from fabric.widgets.image import Image
from fabric.widgets.label import Label
from fabric.widgets.revealer import Revealer

from shared.widget_container import BaseWidget, BaseWindow
from utils.functions import get_defaults
from utils.icons import get_symbolic_icon
from utils.types import Keyboard_Mode
from utils.widget_settings import BarConfig
from utils.widget_utils import (
    create_scale,
)

OSD_SWAP_MS = 150
OSD_SWAP_FRAME_MS = 16
_OSD_DEFAULTS = get_defaults("modules.osd", {})

#: config ``osds`` entry -> (attribute name, module, container class, signal)
_OSD_TYPES = (
    ("volume", "audio", "audio", "AudioOSDContainer", "volume-changed"),
    (
        "brightness",
        "brightness",
        "brightness",
        "BrightnessOSDContainer",
        "screen-brightness-changed",
    ),
    ("microphone", "microphone", "microphone", "MicrophoneOSDContainer", "mic-changed"),
    ("lockkeys", "lockkeys", "lockkeys", "LockkeysOSDContainer", "locks-changed"),
)

#: Elements each OSD style leaves out; roles are matched by ``styled_children``.
_STYLE_HIDDEN = {
    "compact": ("scale",),
    "bar": ("icon",),
}


def styled_children(style: str, *parts: tuple[str, object]) -> tuple:
    """The *parts* the configured ``style`` keeps, in their given order.

    A style only ever drops elements, so an unknown value keeps everything and
    a detached part (a slider left out of ``bar``) stays usable by the code
    that updates it.
    """
    return tuple(
        widget for role, widget in parts if role not in _STYLE_HIDDEN.get(style, ())
    )


class GenericOSDContainer(Box, BaseWidget):
    """A generic OSD container to display the OSD for brightness and audio."""

    def __init__(self, config: dict, **kwargs):
        is_vertical = (
            config.get("orientation", _OSD_DEFAULTS["orientation"]) == "vertical"
        )
        self.style = config.get("style", _OSD_DEFAULTS["style"])

        style_classes = [self.style]
        if is_vertical:
            style_classes.append("vertical")

        super().__init__(
            orientation=config.get("orientation", _OSD_DEFAULTS["orientation"]),
            spacing=10,
            name="osd-container",
            style_classes=style_classes,
            **kwargs,
        )
        self.config = config

        self.icon_size = config.get("icon_size", _OSD_DEFAULTS["icon_size"])

        self.icon = Image(
            icon_name=get_symbolic_icon("brightness.screen"),
            icon_size=self.icon_size,
        )

        scale_style = (
            "scale {min-height: 150px; min-width: 11px;}" if is_vertical else ""
        )

        self.scale = create_scale(
            name="osd-scale",
            orientation=config.get("orientation", _OSD_DEFAULTS["orientation"]),
            h_expand=is_vertical,
            v_expand=is_vertical,
            duration=0.8,
            curve=(0.34, 1.56, 0.64, 1.0),
            inverted=is_vertical,
            style=scale_style,
        )

        self.children = styled_children(
            self.style, ("icon", self.icon), ("scale", self.scale)
        )

        self.show_level = config.get("percentage", _OSD_DEFAULTS["percentage"])

        if self.show_level:
            self.level = Label(name="osd-level", h_align="center", h_expand=True)
            self.add(self.level)

    def set_icon(self, icon_name: str) -> None:
        """Swap the OSD icon at the configured size."""
        self.icon.set_from_icon_name(icon_name, self.icon_size)

    def update_values(self, value):
        """Update the value."""
        round_value = round(value)
        self.scale.set_value(round_value)

        if self.show_level:
            self.level.set_label(f"{round_value}%")


class OSDContainer(BaseWindow):
    """A widget to display the OSD for audio and brightness."""

    _HIDE_TIMER = "hide"
    _FINALIZE_TIMER = "finalize-hide"

    def __init__(
        self,
        config: BarConfig,
        keyboard_mode: Keyboard_Mode = "none",
        **kwargs,
    ):
        self.config = config.get("modules", {}).get("osd", {})

        self.timeout = self.config.get("timeout", _OSD_DEFAULTS["timeout"])

        osds = self.config.get("osds", _OSD_DEFAULTS["osds"])

        for config_name, attr, module_name, class_name, signal in _OSD_TYPES:
            if config_name not in osds:
                continue
            module = import_module(f".osds.{module_name}", package=__package__)
            container = getattr(module, class_name)(config=self.config)
            container.connect(signal, partial(self.show_box, box_to_show=attr))
            setattr(self, f"{attr}_container", container)

        self.revealer = Revealer(
            name="osd-revealer",
            transition_type=self.config.get(
                "transition_type", _OSD_DEFAULTS["transition_type"]
            ),
            transition_duration=self.config.get(
                "transition_duration", _OSD_DEFAULTS["transition_duration"]
            ),
            child_revealed=False,
        )

        super().__init__(
            layer=self.config.get("layer", _OSD_DEFAULTS["layer"]),
            anchor=self.config.get("anchor", _OSD_DEFAULTS["anchor"]),
            child=self.revealer,
            visible=False,
            pass_through=True,
            keyboard_mode=keyboard_mode,
            name="osd",
            title="tsumiki",
            **kwargs,
        )

    def show_box(
        self, box_to_show: Literal["audio", "brightness", "microphone", "lockkeys"]
    ):
        child_to_show = getattr(self, f"{box_to_show}_container")

        swapped = self.revealer.get_child() != child_to_show
        if swapped:
            if self.revealer.get_child():
                self.revealer.remove(self.revealer.get_child())
            self.revealer.add(child_to_show)
            child_to_show.set_opacity(0.0)
            self._osd_fade_child = child_to_show
            self._osd_fade_started = monotonic()
            self._schedule_osd_fade()

        # First make the window visible
        self.set_visible(True)

        # Reset hide timer and pending finalize
        self._cancel_timeout(self._HIDE_TIMER)
        self._cancel_timeout(self._FINALIZE_TIMER)

        # Delay reveal to ensure animation plays
        idle_add(lambda: self.revealer.set_reveal_child(True))

        self._schedule_timeout(self._HIDE_TIMER, self.timeout, self._hide)

    def _schedule_osd_fade(self) -> bool:
        return self._schedule_repeater(
            "osd-fade",
            OSD_SWAP_FRAME_MS,
            self._advance_osd_fade,
        )

    def _advance_osd_fade(self) -> bool:
        child = getattr(self, "_osd_fade_child", None)
        elapsed_ms = (monotonic() - self._osd_fade_started) * 1000
        progress = min(1.0, elapsed_ms / OSD_SWAP_MS)
        alpha = 1 - (1 - progress) ** 2
        if child is not None:
            child.set_opacity(alpha)
        if progress < 1.0:
            return True
        if child is not None:
            child.set_opacity(1.0)
        return False

    def _hide(self):
        self.revealer.set_reveal_child(False)  # Trigger hide animation

        # Wait for the animation to finish before hiding the window completely
        self._schedule_timeout(
            self._FINALIZE_TIMER,
            self.revealer.get_transition_duration(),
            self._finalize_hide,
        )
        return False

    def _finalize_hide(self):
        self.set_visible(False)
        return False
