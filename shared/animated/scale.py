from functools import partial

from fabric.utils import GLib, idle_add, remove_handler
from fabric.widgets.scale import Scale

from ..animator import cubic_bezier
from ..widget_container import BaseWidget
from .base import AnimatedBase


class AnimatedScale(AnimatedBase, Scale, BaseWidget):
    """A widget to display a scale with animated transitions."""

    def __init__(self, name, curve, duration=0.8, **kwargs):
        super().__init__(name=name, **kwargs)
        self._init_animation_state(duration=duration, curve=curve)
        self._pending_value = None
        self._animation_timeout = None

    def _execute_animation(self):
        if self._destroyed:
            return GLib.SOURCE_REMOVE

        if self._pending_value is not None:
            target_value = self._pending_value
            self._pending_value = None
            self._animation_timeout = None

            if abs(self.value - target_value) > 0.5:
                self.animator.pause()
                self.animator.min_value = self.value
                self.animator.max_value = target_value
                self.animator.play()
            else:
                self.set_value(target_value)

        return GLib.SOURCE_REMOVE

    def animate_value(self, value: float):
        from ..animator import Animator

        self._pending_value = value

        if self.animator is None:
            self.animator = Animator(
                timing_function=partial(cubic_bezier, *self.curve),
                duration=self.duration,
                min_value=self.min_value,
                max_value=self.value,
                tick_widget=self,
                notify_value=self.set_notify_value,
            )

        if self._animation_timeout:
            remove_handler(self._animation_timeout)

        # idle_add, not a timeout: rapid calls cancel the previous idle.
        self._animation_timeout = self._register_repeater(
            idle_add(self._execute_animation)
        )
        return
