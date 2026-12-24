"""Capture Hyprland toplevel windows with python-wayland.

Hyprland exposes ``hyprland_toplevel_export_manager_v1``, which copies a window
into a shared-memory buffer. python-wayland 1.0 cannot dispatch events that
carry a ``new_id`` argument, so the foreign-toplevel list protocol is not used;
the window address from hyprctl identifies the toplevel instead.
"""

from __future__ import annotations

import contextlib
import json
import mmap
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fabric.utils import GLib, logger

from utils.decorators import blocking_thread
from utils.functions import run_command

from .base import SingletonService

try:
    import wayland
    from wayland.client import wayland_class

    WAYLAND_AVAILABLE = True
except Exception:
    wayland = None  # type: ignore[assignment]
    wayland_class = None  # type: ignore[assignment]
    WAYLAND_AVAILABLE = False

_EXPORT_MANAGER = "hyprland_toplevel_export_manager_v1"
_FRAME_INTERFACE = "hyprland_toplevel_export_frame_v1"
_CTL_TIMEOUT = 2.0

# wl_shm formats as (Pillow mode, Pillow raw mode). All are 32-bit pixels;
# alpha is dropped later because a preview should not show transparent holes.
_WL_SHM_FORMATS: dict[int, tuple[str, str]] = {
    0x0: ("RGBA", "BGRA"),  # argb8888 / xrgb8888
    0x1: ("RGBA", "BGRA"),
    0x34324241: ("RGBA", "RGBA"),  # abgr8888
    0x34324258: ("RGBA", "RGBA"),  # xbgr8888
}

_REGISTRY_CLASS = None
_FRAME_CLASS = None


@dataclass(frozen=True, slots=True)
class WindowInfo:
    """A Hyprland client window."""

    address: str
    title: str = ""
    app_id: str = ""


def window_handle(address: str | int) -> int:
    """Convert a Hyprland window address into the protocol's 32-bit handle."""
    if isinstance(address, bool) or address is None:
        raise ValueError("Invalid window address")

    if isinstance(address, int):
        value = address
    else:
        text = str(address).strip().lower()
        if text.startswith("0x"):
            text = text[2:]
        if not text or any(char not in "0123456789abcdef" for char in text):
            raise ValueError(f"Invalid window address: {address!r}")
        value = int(text, 16)

    if value <= 0:
        raise ValueError(f"Invalid window address: {address!r}")
    return value & 0xFFFFFFFF


def wl_format_to_pillow(fmt: int) -> tuple[str, str]:
    """Map a wl_shm format to (Pillow mode, raw mode)."""
    try:
        return _WL_SHM_FORMATS[int(fmt)]
    except (KeyError, TypeError, ValueError) as err:
        raise ValueError(f"Unsupported wl_shm format: {fmt!r}") from err


def build_preview_image(
    data: bytes,
    width: int,
    height: int,
    stride: int,
    fmt: int,
    flags: int = 0,
    max_size: tuple[int, int] | None = None,
):
    """Turn raw shm pixels into a Pillow image, optionally downscaled.

    Hyprland can mark a frame as vertically inverted; bit 0 of the frame flags
    is ``y_invert``.
    """
    from PIL import Image

    mode, raw_mode = wl_format_to_pillow(fmt)
    image = Image.frombuffer(
        mode, (width, height), data, "raw", raw_mode, stride, 1
    )
    if flags & 1:
        image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    image = image.convert("RGB")

    if max_size:
        max_width, max_height = max_size
        if (
            max_width > 0
            and max_height > 0
            and (image.width > max_width or image.height > max_height)
        ):
            image.thumbnail(
                (max_width, max_height), Image.Resampling.LANCZOS
            )
    return image


def pick_window(
    windows: list[WindowInfo],
    *,
    address: str = "",
    app_id: str = "",
    title: str = "",
    match: str = "",
) -> WindowInfo | None:
    """Pick a window by address, app_id, title, then substring match."""
    if address:
        return WindowInfo(address=address)

    for window in windows:
        if app_id and window.app_id == app_id:
            return window

    for window in windows:
        if title and window.title == title:
            return window

    needle = match.lower()
    if needle:
        for window in windows:
            haystack = f"{window.app_id} {window.title}".lower()
            if needle in haystack:
                return window
    return None


def _hyprctl_json(command: str) -> Any:
    """Run a hyprctl JSON query synchronously."""
    raw = run_command(["hyprctl", command, "-j"], timeout=_CTL_TIMEOUT)
    if raw is None:
        raise RuntimeError(f"hyprctl {command} failed")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as err:
        raise RuntimeError(f"Invalid JSON from hyprctl {command}") from err


def _window_from_client(client: dict[str, Any]) -> WindowInfo | None:
    address = client.get("address")
    if not isinstance(address, str) or not address or address == "0x0":
        return None
    return WindowInfo(
        address=address,
        title=client.get("title") or "",
        app_id=client.get("initialClass") or client.get("class") or "",
    )


def _ensure_wayland_classes():
    """Register the Wayland proxy classes once; returns (registry, frame)."""
    global _REGISTRY_CLASS, _FRAME_CLASS
    if _REGISTRY_CLASS is not None and _FRAME_CLASS is not None:
        return _REGISTRY_CLASS, _FRAME_CLASS

    @wayland_class("wl_registry")
    class _Registry(wayland.wl_registry):  # type: ignore[misc]
        def __init__(self):
            super().__init__()
            self.wl_shm = None
            self.export_manager = None

        def on_global(self, name, interface, version):
            if interface == "wl_shm":
                self.wl_shm = self.bind(name, interface, version)
            elif interface == _EXPORT_MANAGER:
                self.export_manager = self.bind(name, interface, version)

    @wayland_class(_FRAME_INTERFACE)
    class _Frame(wayland.hyprland_toplevel_export_frame_v1):  # type: ignore[misc]
        state: dict[str, Any] | None = None

        @classmethod
        def _update(cls, **values):
            if cls.state is not None:
                cls.state.update(values)

        def on_buffer(self, format, width, height, stride, **_kwargs):
            self._update(format=format, width=width, height=height, stride=stride)

        def on_flags(self, flags, **_kwargs):
            self._update(flags=flags)

        def on_buffer_done(self, *_args, **_kwargs):
            self._update(buffer_done=True)

        def on_ready(self, *_args, **_kwargs):
            self._update(ready=True)

        def on_failed(self, *_args, **_kwargs):
            self._update(failed=True)

    _REGISTRY_CLASS = _Registry
    _FRAME_CLASS = _Frame
    return _REGISTRY_CLASS, _FRAME_CLASS


class WindowCaptureService(SingletonService):
    """Service that lists and captures Hyprland application windows."""

    def __init__(self, **kwargs):
        if not self._init_once():
            return
        super().__init__(**kwargs)
        self._lock = threading.Lock()
        self._display = None
        self._registry = None
        self._wl_shm = None
        self._export_manager = None
        self._frame_class = None

    @staticmethod
    def is_available() -> bool:
        """Whether python-wayland is importable."""
        return WAYLAND_AVAILABLE

    def list_windows_sync(self) -> list[WindowInfo]:
        """List current Hyprland client windows (blocking)."""
        clients = _hyprctl_json("clients")
        if not isinstance(clients, list):
            return []
        windows = []
        for client in clients:
            if isinstance(client, dict):
                window = _window_from_client(client)
                if window is not None:
                    windows.append(window)
        return windows

    def list_windows(self) -> list[WindowInfo]:
        """List current Hyprland client windows (blocking)."""
        return self.list_windows_sync()

    def _pump(self, display, predicate: Callable[[], bool], what: str) -> None:
        """Dispatch Wayland events until *predicate* is true or time runs out."""
        deadline = time.monotonic() + _CTL_TIMEOUT
        while not predicate():
            if time.monotonic() >= deadline:
                raise RuntimeError(f"Timed out waiting for {what}")
            display.dispatch_timeout(0.05)

    def _ensure_connection(self) -> None:
        """Open the Wayland connection once and bind the capture manager."""
        if not WAYLAND_AVAILABLE:
            raise RuntimeError("python-wayland is not installed")

        _, frame_class = _ensure_wayland_classes()

        if self._display is None:
            self._display = wayland.wl_display()
            self._registry = self._display.get_registry()

        if self._wl_shm is None or self._export_manager is None:
            registry = self._registry
            self._pump(
                self._display,
                lambda: registry.wl_shm is not None
                and registry.export_manager is not None,
                "Wayland globals",
            )
            self._wl_shm = registry.wl_shm
            self._export_manager = registry.export_manager

        self._frame_class = frame_class

    def _resolve_window(
        self,
        *,
        address: str = "",
        app_id: str = "",
        title: str = "",
        match: str = "",
    ) -> WindowInfo:
        """Find the target window, using the active window when unfiltered."""
        if address:
            return WindowInfo(address=address)

        if not app_id and not title and not match:
            active = _hyprctl_json("activewindow")
            window = (
                _window_from_client(active) if isinstance(active, dict) else None
            )
            if window is None:
                raise RuntimeError("No active window")
            return window

        chosen = pick_window(
            self.list_windows_sync(),
            app_id=app_id,
            title=title,
            match=match,
        )
        if chosen is None:
            raise RuntimeError("No matching window found")
        return chosen

    def _capture_handle_sync(
        self,
        handle: int,
        *,
        include_cursor: bool = False,
        max_size: tuple[int, int] | None = None,
    ):
        """Capture one window handle to a Pillow image (blocking)."""
        with self._lock:
            self._ensure_connection()
            frame_class = self._frame_class
            state: dict[str, Any] = {
                "format": None,
                "width": 0,
                "height": 0,
                "stride": 0,
                "flags": 0,
                "buffer_done": False,
                "ready": False,
                "failed": False,
            }
            frame_class.state = state

            frame = None
            pool = None
            buffer = None
            fd = None
            try:
                frame = self._export_manager.capture_toplevel(
                    1 if include_cursor else 0, handle
                )
                self._pump(
                    self._display,
                    lambda: state["buffer_done"] or state["failed"],
                    "capture buffer constraints",
                )
                if state["failed"]:
                    raise RuntimeError("Hyprland failed to capture the window")

                fmt = state["format"]
                width = state["width"]
                height = state["height"]
                stride = state["stride"]
                if fmt is None or width <= 0 or height <= 0 or stride < width * 4:
                    raise RuntimeError(f"Incomplete buffer constraints: {state}")

                size = stride * height
                fd = os.memfd_create("tsumiki-window-capture")
                os.ftruncate(fd, size)
                pool = self._wl_shm.create_pool(fd, size)
                buffer = pool.create_buffer(0, width, height, stride, fmt)
                frame.copy(buffer, 1)

                self._pump(
                    self._display,
                    lambda: state["ready"] or state["failed"],
                    "captured frame",
                )
                if state["failed"] or not state["ready"]:
                    raise RuntimeError("Hyprland failed to copy the frame")

                with mmap.mmap(fd, size, mmap.MAP_SHARED, mmap.PROT_READ) as mapped:
                    data = mapped[:size]

                return build_preview_image(
                    data,
                    width,
                    height,
                    stride,
                    fmt,
                    state["flags"],
                    max_size,
                )
            finally:
                if frame is not None:
                    with contextlib.suppress(Exception):
                        frame.destroy()
                if buffer is not None:
                    with contextlib.suppress(Exception):
                        buffer.destroy()
                if pool is not None:
                    with contextlib.suppress(Exception):
                        pool.destroy()
                if fd is not None:
                    with contextlib.suppress(OSError):
                        os.close(fd)
                frame_class.state = None

    def capture_window_sync(
        self,
        *,
        address: str = "",
        app_id: str = "",
        title: str = "",
        match: str = "",
        output_path: str | None = None,
        include_cursor: bool = False,
        max_size: tuple[int, int] | None = None,
    ):
        """Capture a window to a Pillow image (blocking)."""
        window = self._resolve_window(
            address=address,
            app_id=app_id,
            title=title,
            match=match,
        )
        image = self._capture_handle_sync(
            window_handle(window.address),
            include_cursor=include_cursor,
            max_size=max_size,
        )
        if output_path:
            os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
            image.save(output_path)
        return image

    def capture_active_window_sync(
        self,
        *,
        output_path: str | None = None,
        include_cursor: bool = False,
        max_size: tuple[int, int] | None = None,
    ):
        """Capture the focused window to a Pillow image (blocking)."""
        return self.capture_window_sync(
            output_path=output_path,
            include_cursor=include_cursor,
            max_size=max_size,
        )

    def capture_window(
        self,
        *,
        address: str = "",
        app_id: str = "",
        title: str = "",
        match: str = "",
        output_path: str | None = None,
        include_cursor: bool = False,
        max_size: tuple[int, int] | None = None,
        on_done: Callable[[Any], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        """Capture a window off the UI thread; callbacks run on the GLib loop."""

        def worker():
            try:
                image = self.capture_window_sync(
                    address=address,
                    app_id=app_id,
                    title=title,
                    match=match,
                    output_path=output_path,
                    include_cursor=include_cursor,
                    max_size=max_size,
                )
            except Exception as err:
                logger.debug(f"[WindowCapture] Capture failed: {err}")
                if on_error:
                    GLib.idle_add(on_error, err)
                return

            if on_done:
                GLib.idle_add(on_done, image)

        blocking_thread(worker)

    def capture_active_window(
        self,
        *,
        output_path: str | None = None,
        include_cursor: bool = False,
        max_size: tuple[int, int] | None = None,
        on_done: Callable[[Any], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        """Capture the focused window off the UI thread."""
        self.capture_window(
            output_path=output_path,
            include_cursor=include_cursor,
            max_size=max_size,
            on_done=on_done,
            on_error=on_error,
        )
