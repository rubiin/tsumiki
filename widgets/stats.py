import json
from time import monotonic

from fabric.utils import exec_shell_command, exec_shell_command_async, idle_add, logger
from fabric.widgets.box import Box
from fabric.widgets.label import Label
from fabric.widgets.overlay import Overlay

import utils.functions as helpers
from services import networkspeed_service
from shared.graph import Graph
from shared.mixins import PopoverMixin, StatDisplayMixin
from shared.widget_container import ButtonWidget
from utils.colors import Colors
from utils.icons import get_text_icon
from utils.widget_utils import (
    connect_util_fabricator_changed,
    disconnect_util_fabricator_changed,
)

_CPU_DEFAULTS = helpers.get_defaults("widgets.cpu", {})
_MEMORY_DEFAULTS = helpers.get_defaults("widgets.memory", {})
_GPU_DEFAULTS = helpers.get_defaults("widgets.gpu", {})
_DISK_DEFAULTS = helpers.get_defaults("widgets.disk", {})
_NETWORK_USAGE_DEFAULTS = helpers.get_defaults("widgets.network_usage", {})


class FabricatorBoundWidget(ButtonWidget):
    """Button widget with safe util_fabricator signal lifecycle."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._util_changed_handler_id = None
        self.connect("destroy", self._disconnect_fabricator)

    def _bind_fabricator_changed(self, callback):
        self._util_changed_handler_id = connect_util_fabricator_changed(callback)

    def _disconnect_fabricator(self, *_):
        if self._util_changed_handler_id is None:
            return

        disconnect_util_fabricator_changed(self._util_changed_handler_id)
        self._util_changed_handler_id = None


class CpuWidget(FabricatorBoundWidget, StatDisplayMixin):
    """A widget to display the current CPU usage."""

    def __init__(
        self,
        **kwargs,
    ):
        # Initialize the Box with specific name and style
        super().__init__(
            name="cpu",
            **kwargs,
        )

        exec_shell_command_async(
            "bash -c \"lscpu | grep 'Model name' | awk -F: '{print $2}'\"",
            self.set_cpu_name,
        )

        # Setup display mode using mixin
        self.setup_stat_display(self.container_box)

        # Set up a fabricator to call the update_label method when the CPU usage changes
        self._bind_fabricator_changed(self._update_ui)

    def set_cpu_name(self, cpu_name: str):
        self.cpu_name = cpu_name.strip()

    def _update_ui(self, _, value: dict):
        # Update the label with the current CPU usage if enabled
        frequency = value.get("cpu_freq")
        usage = value.get("cpu_usage")

        # Use mixin to update display
        self.update_stat_display(usage, f"{usage}%")

        # Update the tooltip with the memory usage details if enabled
        if (
            self.config.get("tooltip", _CPU_DEFAULTS["tooltip"])
            and self.tooltips_enabled
        ):
            temp = value.get("temperature")

            temp = temp.get(self.config.get("sensor", _CPU_DEFAULTS["sensor"]))

            if temp is None:
                return "N/A"

            # current temperature
            temp = temp[-1][1] if temp else 0

            temp = (
                round(temp)
                if self.config.get("round", _CPU_DEFAULTS["round"])
                else temp
            )

            is_celsius = (
                self.config.get("temperature_unit", _CPU_DEFAULTS["temperature_unit"])
                == "celsius"
            )

            temp = (
                f"{temp} °C"
                if is_celsius
                else f"{helpers.celsius_to_fahrenheit(temp)} °F"
            )

            if isinstance(frequency, (list, tuple)) and frequency:
                freq_text = f"{round(frequency[0], 2)} MHz"
            else:
                freq_text = "Unknown"

            tooltip_text = (
                f"{self.cpu_name}\n"
                f"{get_text_icon('thermometer')} Temperature: {temp}\n"
                f"{get_text_icon('powerprofiles.performance')} Utilization: {usage}\n"
                f"{get_text_icon('cpu')} Clock Speed: {freq_text}"
            )

            self.set_tooltip_if_enabled(tooltip_text)

        return True


class GpuWidget(FabricatorBoundWidget, StatDisplayMixin):
    """A widget to display the current GPU usage."""

    def __init__(
        self,
        **kwargs,
    ):
        # Initialize the Box with specific name and style
        super().__init__(
            name="gpu",
            **kwargs,
        )

        # Setup display mode using mixin
        self.setup_stat_display(self.container_box)

        # Set up a fabricator to call the update_label method when the CPU usage changes
        self._bind_fabricator_changed(self._update_ui)

        self._gpu_request_in_flight = False
        self._last_gpu_poll = 0.0
        self._gpu_poll_interval = float(
            self.config.get("poll_interval", _GPU_DEFAULTS["poll_interval"])
        )

    def _update_ui(self, *_):
        if self._gpu_request_in_flight:
            return True

        now = monotonic()
        if (now - self._last_gpu_poll) < self._gpu_poll_interval:
            return True

        self._gpu_request_in_flight = True
        self._last_gpu_poll = now
        self._poll_gpu_stats()

        return True

    @helpers.run_in_thread
    def _poll_gpu_stats(self):
        """Poll ``nvtop -s`` off the main thread and post results back."""
        try:
            out = exec_shell_command("nvtop -s")
            data = json.loads(out)
            value = json.dumps(data[0])
        except Exception as e:
            logger.error(f"{Colors.ERROR}Error parsing JSON: {e}")
            value = None
        idle_add(self._finish_gpu_poll, value)

    def _finish_gpu_poll(self, value):
        """Main-thread continuation: clear the in-flight guard, then update UI."""
        self._gpu_request_in_flight = False
        if value is not None:
            self._on_gpu_stats_received(value)

    def _on_gpu_stats_received(self, value: str):
        """Handle GPU stats received from async command."""

        stats = json.loads(value)

        frequency = stats.get("gpu_clock", "0 MHz")
        usage_str = stats.get("mem_util", "0").strip("%")
        try:
            usage = float(usage_str)
        except ValueError:
            usage = 0
        gpu_name = stats.get("device_name", "N/A")

        # Use mixin to update display
        self.update_stat_display(usage, f"{usage_str}%")

        # Update the tooltip with the memory usage details if enabled
        if (
            self.config.get("tooltip", _GPU_DEFAULTS["tooltip"])
            and self.tooltips_enabled
        ):
            temp = stats.get("temp")

            if temp is None:
                return "N/A"

            tooltip_text = (
                f"{gpu_name}\n"
                f" Temperature: {temp}{_GPU_DEFAULTS['temperature_unit']}\n"
                f"󰾆 Utilization: {usage}\n"
                f" Clock Speed: {frequency}"
            )

            self.set_tooltip_if_enabled(tooltip_text)

        return True


class MemoryWidget(FabricatorBoundWidget, StatDisplayMixin):
    """A widget to display the current memory usage."""

    def __init__(
        self,
        **kwargs,
    ):
        # Initialize the Box with specific name and style
        super().__init__(
            name="memory",
            **kwargs,
        )

        # Setup display mode using mixin
        self.setup_stat_display(self.container_box)

        # Set up a fabricator to call the update_label method  at specified intervals
        self._bind_fabricator_changed(self._update_ui)

    def _update_ui(self, _, value: dict):
        # Get the current memory usage
        memory = value.get("memory")
        self.used_memory = memory.used
        self.total_memory = memory.total
        self.percent_used = memory.percent

        # Use mixin to update display
        self.update_stat_display(self.percent_used, f"{self.get_used()}")

        # Update the tooltip with the memory usage details if enabled
        self.set_tooltip_if_enabled(
            f"󰾆 {self.percent_used}%\n{get_text_icon('memory')} {self.ratio()}",
        )

        return True

    def get_used(self):
        return helpers.convert_bytes(
            self.used_memory, self.config.get("unit", _MEMORY_DEFAULTS["unit"])
        )

    def get_total(self):
        return helpers.convert_bytes(
            self.total_memory, self.config.get("unit", _MEMORY_DEFAULTS["unit"])
        )

    def ratio(self):
        return f"{self.get_used()}/{self.get_total()}"


class StorageWidget(FabricatorBoundWidget, StatDisplayMixin):
    """A widget to display the current storage usage."""

    def __init__(
        self,
        **kwargs,
    ):
        # Initialize the Box with specific name and style
        super().__init__(
            name="storage",
            **kwargs,
        )

        # Setup display mode using mixin
        self.setup_stat_display(self.container_box)

        # Set up a fabricator to call the update_label method at specified intervals
        self._bind_fabricator_changed(self._update_ui)

    def _update_ui(self, _, value: dict):
        # Get the current disk usage
        self.disk = value.get("disk")
        percent = self.disk.percent

        # Use mixin to update display
        self.update_stat_display(percent, f"{self.get_used()}")

        # Update the tooltip with the storage usage details if enabled
        self.set_tooltip_if_enabled(
            f"󰾆 {percent}%\n{get_text_icon('storage')} {self.ratio()}"
        )

        return True

    def get_used(self):
        return helpers.convert_bytes(
            self.disk.used, self.config.get("unit", _DISK_DEFAULTS["unit"])
        )

    def get_total(self):
        return helpers.convert_bytes(
            self.disk.total, self.config.get("unit", _DISK_DEFAULTS["unit"])
        )

    def ratio(self):
        return f"{self.get_used()}/{self.get_total()}"


class NetworkUsagePopover(Box):
    """Popover with live download and upload history."""

    def __init__(self, parent=None, **kwargs):
        super().__init__(
            name="network-usage-popover",
            orientation="v",
            spacing=12,
            style_classes=["network-usage-popover"],
            **kwargs,
        )
        self._parent = parent
        self.download_graph = Graph(
            data=[0.0] * 20,
            min_value=0,
            max_value=100,
            fill=True,
            smooth=True,
            dynamic=True,
            size=(360, 144),
            style_classes=["graph"],
            value_formatter=self._format_download,
        )
        self.upload_graph = Graph(
            data=[0.0] * 20,
            min_value=0,
            max_value=100,
            fill=True,
            smooth=True,
            dynamic=True,
            size=(360, 144),
            style_classes=["graph", "overlayed"],
            value_formatter=self._format_upload,
            paint_readout=False,
        )
        self.download_label = Label(
            name="network-download-value",
            label="0 B/s",
            style_classes=["network-usage-metric-value", "network-usage-download"],
        )
        self.upload_label = Label(
            name="network-upload-value",
            label="0 B/s",
            style_classes=["network-usage-metric-value", "network-usage-upload"],
        )

        header = Box(
            orientation="h",
            spacing=12,
            style_classes=["network-usage-header"],
            children=[
                Box(
                    orientation="v",
                    spacing=2,
                    h_expand=True,
                    children=[
                        Label(
                            label="Network activity",
                            h_align="start",
                            style_classes=["network-usage-title"],
                        ),
                        Label(
                            label="Live throughput",
                            h_align="start",
                            style_classes=["network-usage-subtitle"],
                        ),
                    ],
                ),
            ],
        )
        metrics = Box(
            spacing=8,
            style_classes=["network-usage-metrics"],
            children=[
                self._build_metric("Download", self.download_label, "download"),
                self._build_metric("Upload", self.upload_label, "upload"),
            ],
        )
        chart = Overlay(
            child=Box(style_classes=["network-usage-chart"]),
            overlays=[self.upload_graph, self.download_graph],
        )
        # A pointer event lands on one overlay only (the topmost one), so whichever
        # graph sees the motion has to pass it on or the other curve is unhoverable.
        for graph in (self.download_graph, self.upload_graph):
            graph.connect("motion-notify-event", self._on_graph_motion)
            graph.connect("leave-notify-event", self._on_graph_leave)
        # The download graph is the top overlay, so its fill and line would cut
        # through the upload chip; repaint that chip after them.
        self.download_graph.connect_after("draw", self._on_chart_draw)
        self.children = [header, metrics, chart]

    def _format_download(self, value: float, _index: int) -> str:
        """Hover on the download graph reads only the download series."""
        if self._parent is None:
            return f"{value:g}"
        return f"Download {self._parent.format_speed(value)}"

    def _format_upload(self, value: float, _index: int) -> str:
        """Hover on the upload graph reads only the upload series."""
        if self._parent is None:
            return f"{value:g}"
        return f"Upload {self._parent.format_speed(value)}"

    @staticmethod
    def _build_metric(label: str, value: Label, direction: str) -> Box:
        return Box(
            orientation="v",
            spacing=6,
            h_expand=True,
            style_classes=["network-usage-metric", f"network-usage-{direction}"],
            children=[
                Label(
                    label=label.upper(),
                    h_align="center",
                    style_classes=["network-usage-metric-label"],
                ),
                value,
            ],
        )

    def update_rates(self, download_speed: float, upload_speed: float) -> None:
        self.download_graph.push(download_speed)
        self.upload_graph.push(upload_speed)
        self.download_label.set_label(self._parent.format_speed(download_speed))
        self.upload_label.set_label(self._parent.format_speed(upload_speed))

    def _forward_hover(self, x: float, y: float) -> None:
        """Give the same pointer position to both overlaid graphs."""
        for graph in (self.download_graph, self.upload_graph):
            if (x, y) != graph._hover:
                graph._hover = (x, y)
                graph.queue_draw()

    def _clear_hover(self) -> None:
        for graph in (self.download_graph, self.upload_graph):
            if graph._hover is not None:
                graph._hover = None
                graph.queue_draw()

    def _on_graph_motion(self, _widget, event) -> bool:
        """Share one pointer position with both overlaid graphs."""
        self._forward_hover(event.x, event.y)
        return False

    def _on_graph_leave(self, _widget, _event) -> bool:
        """Clear both graphs when the pointer leaves the chart."""
        self._clear_hover()
        return False

    def _on_chart_draw(self, _widget, cr) -> bool:
        """Raise the upload chip above the series painted on top of it."""
        self.upload_graph.draw_readout(cr)
        return False

    def close(self, *_):
        if self._parent:
            self._parent.hide_popover()


class NetworkUsageWidget(FabricatorBoundWidget, PopoverMixin):
    """A widget to display the current network usage."""

    def __init__(
        self,
        **kwargs,
    ):
        super().__init__(
            name="network_usage",
            **kwargs,
        )

        self.label_format: str = self.config.get(
            "label_format", _NETWORK_USAGE_DEFAULTS["label_format"]
        )
        self.compact_mode = self.config.get(
            "compact_mode", _NETWORK_USAGE_DEFAULTS["compact_mode"]
        )

        # Thresholds (in bytes/s)
        self.download_threshold = self.config.get(
            "download_threshold", _NETWORK_USAGE_DEFAULTS["download_threshold"]
        )
        self.upload_threshold = self.config.get(
            "upload_threshold", _NETWORK_USAGE_DEFAULTS["upload_threshold"]
        )

        # Number of digits for formatting
        self.kb_digits = self.config.get(
            "kb_digits", _NETWORK_USAGE_DEFAULTS["kb_digits"]
        )
        self.mb_digits = self.config.get(
            "mb_digits", _NETWORK_USAGE_DEFAULTS["mb_digits"]
        )

        initial_label = "0 KB/s" if self.compact_mode else "0 MB"
        self.network_label = Label(
            name="network_label", label=initial_label, style_classes="panel-text"
        )

        self.container_box.children = [self.network_label]

        self.client = networkspeed_service
        self._network_popover = None
        self.setup_popover(self._build_popover)

        # Cache and interval for network stats (interval in milliseconds)
        self._last_network_poll = 0.0
        self._network_poll_interval = (
            float(self.config.get("interval", _NETWORK_USAGE_DEFAULTS["interval"]))
            / 1000.0
        )

        # Set up a fabricator to call the update_label method at specified intervals
        self._bind_fabricator_changed(self._update_ui)

    def format_speed(self, speed: float):
        speed_bps = max(float(speed), 0.0)
        if self.compact_mode:
            return self._format_compact_speed(speed_bps)

        if speed_bps < 1024:
            return f"{speed_bps:.0f} B/s"
        if speed_bps < 1024 * 1024:
            return f"{speed_bps / 1024:.{self.kb_digits}f} KB/s"
        return f"{speed_bps / (1024 * 1024):.{self.mb_digits}f} MB/s"

    @staticmethod
    def _format_compact_speed(speed_bps: float) -> str:
        if speed_bps <= 0:
            return "0 KB/s"

        kb = speed_bps / 1024
        if kb < 1:
            return "1 KB/s"
        if kb < 1000:
            return f"{round(kb):.0f} KB/s"

        mb = speed_bps / (1024 * 1024)
        if mb < 1:
            return "1 MB/s"
        if mb < 1000:
            return f"{round(mb):.0f} MB/s"

        gb = speed_bps / (1024**3)
        if gb < 1:
            return "1 GB/s"
        return f"{round(gb):.0f} GB/s"

    def _build_popover(self):
        self._network_popover = NetworkUsagePopover(parent=self)
        return self._network_popover

    def _update_popover_sample(
        self, download_speed: float, upload_speed: float
    ) -> None:
        popup = self.popup
        if (
            self._network_popover is not None
            and popup is not None
            and popup.get_visible()
        ):
            self._network_popover.update_rates(download_speed, upload_speed)

    def _update_ui(self, *_):
        """Update the network usage label with the current network usage."""

        now = monotonic()
        if (now - self._last_network_poll) < self._network_poll_interval:
            return True

        self._last_network_poll = now

        network_speed = self.client.get_network_speed()

        download_speed = network_speed.get("download", 0)
        upload_speed = network_speed.get("upload", 0)
        self._update_popover_sample(download_speed, upload_speed)

        upload_display = upload_speed if upload_speed >= self.upload_threshold else 0

        download_display = (
            download_speed if download_speed >= self.download_threshold else 0
        )

        label_text = self.label_format.format(
            upload=self.format_speed(upload_display),
            download=self.format_speed(download_display),
        )

        idle_add(self.network_label.set_label, label_text)

        self.set_tooltip_if_enabled(
            f"Download: {self.format_speed(download_speed)}\n"
            f"Upload: {self.format_speed(upload_speed)}"
        )

        return True
