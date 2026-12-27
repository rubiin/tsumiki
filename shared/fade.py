from collections.abc import Callable
from time import monotonic


def fade_widget(
    widget,
    duration_ms: int,
    frame_ms: int,
    on_complete: Callable[[], None] | None = None,
    *,
    timer_key: str = "fade",
) -> bool:
    """Fade *widget* to full opacity using its teardown-tracked repeater."""
    started = monotonic()

    def step() -> bool:
        progress = min(1.0, (monotonic() - started) * 1000 / duration_ms)
        widget.set_opacity(progress)
        if progress < 1.0:
            return True
        if on_complete:
            on_complete()
        return False

    widget._cancel_timeout(timer_key)
    return widget._schedule_repeater(timer_key, frame_ms, step)
