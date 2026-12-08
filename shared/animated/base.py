"""Shared lifecycle for widgets animated by ``Animator``."""


class AnimatedBase:
    """Mixin for widgets that animate a numeric ``value``."""

    def _init_animation_state(self, *, duration: float, curve):
        self.duration = duration
        self.curve = curve
        self.animator = None
        self._destroyed = False
        self.connect("destroy", self._on_destroy)

    def _on_destroy(self, *_):
        # Animation can outlive the widget; callbacks would touch freed memory.
        self._destroyed = True
        if self.animator is not None:
            self.animator.pause()

    def set_notify_value(self, p, *_):
        if self._destroyed or p.value == self.value:
            return
        self.set_value(p.value)
