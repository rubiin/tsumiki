import contextlib
import json
import shlex
import signal

from fabric.utils import (
    Gdk,
    Gio,
    GLib,
    bulk_connect,
    idle_add,
    logger,
    os,
    remove_handler,
)
from fabric.widgets.label import Label

from shared.widget_container import ButtonWidget
from utils import process
from utils.functions import truncate_text
from utils.widget_utils import DelayedRepeater, nerd_font_icon

# Module-level constants - evaluated once at import
_BUTTON_HANDLERS = {
    1: "on_click",
    2: "on_click_middle",
    3: "on_click_right",
}

_SCROLL_HANDLERS = {
    Gdk.ScrollDirection.UP: "on_scroll_up",
    Gdk.ScrollDirection.DOWN: "on_scroll_down",
}

# Config keys naming a command run on interaction. One of these without an
# ``exec`` makes a click-only button, which is not a misconfiguration.
_EVENT_HANDLER_KEYS = (
    "on_click",
    "on_click_middle",
    "on_click_right",
    "on_scroll_up",
    "on_scroll_down",
)


# ``{value}`` is the command output, named like every other widget's
# ``label_format`` fields so a config reads the same whichever widget it styles.
_VALUE_PLACEHOLDER = "{value}"


def _get_config_value(module_config: dict, *keys: str, default=None):
    for key in keys:
        if key in module_config:
            return module_config[key]
    return default


def _apply_format(template: str, value: str) -> str:
    """Fill a format string with the command output.

    A template with no ``{value}`` shows the raw output, so an unrecognised
    format degrades to the command result rather than blanking the label.
    """
    if not template or _VALUE_PLACEHOLDER not in template:
        return value
    return template.replace(_VALUE_PLACEHOLDER, value)


def _resolve_icon(module_config: dict):
    """Return the widget's static glyph, which is ``format_icons.default``."""
    return (module_config.get("format_icons", {})).get("default")


class CustomWidgetPresenter:
    """Formats and applies command output to widget UI."""

    def __init__(self, module_config: dict, text_label: Label, icon, host_widget):
        self._config = module_config
        self._text_label = text_label
        self._icon = icon
        self._host_widget = host_widget
        self._format_str = module_config.get("label_format", _VALUE_PLACEHOLDER)
        self._max_len = _get_config_value(
            module_config,
            "max_length",
            "max-length",
            default=0,
        )
        self._min_len = _get_config_value(
            module_config,
            "min_length",
            "min-length",
            default=0,
        )
        self._tooltip_enabled = _get_config_value(
            module_config, "tooltip", default=True
        )
        self._tooltip_format = _get_config_value(
            module_config,
            "tooltip_format",
            "tooltip-format",
            default=None,
        )
        # Static tooltip, for a widget whose text never changes.
        self._tooltip_text = _get_config_value(module_config, "tooltip_text")
        self._hide_empty_text = _get_config_value(
            module_config,
            "hide_empty_text",
            "hide-empty-text",
            default=False,
        )
        self._last_class: str | None = None

        if self._tooltip_enabled and self._tooltip_text:
            self._host_widget.set_tooltip_text(self._tooltip_text)

    def handle_output(self, output: str):
        stripped = (output or "").strip()
        if not stripped:
            if self._hide_empty_text:
                self._host_widget.set_visible(False)
            return
        if self._hide_empty_text:
            self._host_widget.set_visible(True)
        return_type = self._config.get("return_type", "plain")
        if return_type == "json" or stripped.startswith("{"):
            self._handle_json_output(stripped)
            return
        self._handle_text_output(stripped)

    def _format_text(self, text: str) -> str:
        display_text = _apply_format(self._format_str, text)
        if self._min_len > 0 and len(display_text) < self._min_len:
            display_text = display_text.ljust(self._min_len)
        if self._max_len > 0:
            display_text = truncate_text(display_text, self._max_len)
        return display_text

    def _format_tooltip(self, tooltip_text: str) -> str:
        if self._tooltip_format:
            return _apply_format(self._tooltip_format, tooltip_text)
        return tooltip_text

    def _update_icon(self, alt: str | None, percentage: int | None):
        if not self._icon:
            return

        format_icons = self._config.get("format_icons", {})
        if not format_icons:
            return

        icon = None
        if alt and alt in format_icons:
            icon = format_icons[alt]
        elif percentage is not None:
            # Dict order is the user's, so thresholds must be walked high to low
            # or 80% would match a "50" entry that happens to come first.
            thresholds = sorted(
                (int(k) for k in format_icons if isinstance(k, str) and k.isdigit()),
                reverse=True,
            )
            for threshold in thresholds:
                if percentage >= threshold:
                    icon = format_icons[str(threshold)]
                    break

        if icon:
            self._icon.set_label(icon)

    def _handle_json_output(self, output: str):
        try:
            data = json.loads(output)
            if not isinstance(data, dict):
                self._handle_text_output(str(data))
                return
            text = data.get("text", "")
            alt = data.get("alt", "")
            percentage = data.get("percentage")
            self._text_label.set_label(self._format_text(text))

            if self._tooltip_enabled:
                tooltip = data.get("tooltip", "")
                if tooltip:
                    # Plain text: command output can hold '&' or '<' that is not
                    # valid Pango, which silently renders an empty tooltip.
                    self._host_widget.set_tooltip_text(
                        self._format_tooltip(str(tooltip))
                    )
                else:
                    self._host_widget.set_tooltip_text("")

            new_class = data.get("class")
            if new_class != self._last_class:
                if self._last_class:
                    self._host_widget.remove_style_class(self._last_class)
                if new_class:
                    self._host_widget.add_style_class(new_class)
                self._last_class = new_class

            self._update_icon(alt, percentage)

        except json.JSONDecodeError as err:
            logger.warning(f"[CustomWidget] Invalid JSON output: {err}")
            self._handle_text_output(output)

    def _handle_text_output(self, output: str):
        self._text_label.set_label(self._format_text(output))
        if self._tooltip_enabled:
            self._host_widget.set_tooltip_text(self._format_tooltip(str(output)))


class CustomWidgetExecutor:
    """Owns command lifecycle, timers, process streaming, and signal cleanup."""

    def __init__(self, module_config: dict, on_output, arm_repeater=None):
        self._config = module_config
        self._destroyed = False
        self._on_output = on_output
        self._arm_repeater = arm_repeater
        self._exec_cmd = module_config.get("exec")
        self._exec_if = _get_config_value(module_config, "exec_if", "exec-if")
        self._interval = module_config.get("interval", 0)
        self._process: process.Subprocess | None = None
        self._delayed_repeater: DelayedRepeater | None = None
        self._restart_timer_id: int | None = None
        self._actual_signal: int | None = None
        self._original_signal_handler = None

    def register_signal(self, sig_num: int):
        actual_signal = signal.SIGRTMIN + sig_num
        self._original_signal_handler = signal.getsignal(actual_signal)

        def on_signal(*_):
            self.execute_once()

        signal.signal(actual_signal, on_signal)
        self._actual_signal = actual_signal

    def start(self):
        if not self._exec_cmd:
            if not _get_config_value(self._config, *_EVENT_HANDLER_KEYS):
                logger.warning("[CustomWidget] No 'exec' command specified")
            return

        if self._interval > 0:
            self.execute_once()
            if self._arm_repeater is not None:
                self._delayed_repeater = self._arm_repeater(
                    self._interval,
                    self._periodic_execute,
                )
            return

        if self._config.get("restart_interval", 0) > 0:
            self._start_continuous()
            return

        self.execute_once()

    def execute_once(self):
        if getattr(self, "_destroyed", False):
            return
        if not self._exec_cmd:
            return
        if self._exec_if:
            self._run_condition(self._do_execute_once)
            return
        self._do_execute_once()

    def _do_execute_once(self):
        if getattr(self, "_destroyed", False):
            return
        argv = shlex.split(os.path.expanduser(self._exec_cmd))
        process.run_command_async_capture(
            argv,
            lambda _ok, stdout, _err: (
                None
                if getattr(self, "_destroyed", False)
                else self._on_output(stdout.strip())
            ),
        )

    def _run_condition(self, on_ok):
        """Run ``exec_if``; call ``on_ok`` only when it exits 0."""
        try:
            proc = process.spawn(
                shlex.split(os.path.expanduser(self._exec_if)),
                process.NONE,
            )
        except Exception as err:
            logger.warning(f"[CustomWidget] Failed to start exec_if: {err}")
            return

        def _done(child, res):
            if getattr(self, "_destroyed", False):
                return
            try:
                child.wait_check_finish(res)
            except Exception:
                # Condition not met; skip this update.
                return
            if not getattr(self, "_destroyed", False):
                on_ok()

        proc.wait_check_async(None, _done)

    def _periodic_execute(self, *_) -> bool:
        if getattr(self, "_destroyed", False):
            return False
        self.execute_once()
        return True

    def _start_continuous(self):
        if getattr(self, "_destroyed", False):
            return
        if not self._exec_cmd:
            return
        if self._process and self._process.get_if_running():
            return
        if self._exec_if:
            self._run_condition(self._start_continuous_inner)
            return
        self._start_continuous_inner()

    def _start_continuous_inner(self):
        if getattr(self, "_destroyed", False):
            return
        restart = self._config.get("restart_interval", 0)

        try:
            argv = shlex.split(os.path.expanduser(self._exec_cmd))
            proc = process.spawn(argv, process.STDOUT_PIPE | process.STDERR_PIPE)
            self._process = proc

            stdout = Gio.DataInputStream(
                base_stream=proc.get_stdout_pipe(),
                close_base_stream=True,
            )

            def reader_loop(stream: Gio.DataInputStream):
                def read_line(s: Gio.DataInputStream, res: Gio.AsyncResult):
                    try:
                        output, *_ = s.read_line_finish_utf8(res)
                    except GLib.Error:
                        return
                    if isinstance(output, str):
                        if not getattr(self, "_destroyed", False):
                            idle_add(self._on_output, output.strip())
                        if getattr(self, "_destroyed", False):
                            return
                        reader_loop(s)

                stream.read_line_async(GLib.PRIORITY_DEFAULT, None, read_line)

            reader_loop(stdout)

            # Drain stderr so a noisy process cannot block on a full pipe buffer.
            stderr = Gio.DataInputStream(
                base_stream=proc.get_stderr_pipe(),
                close_base_stream=True,
            )

            def drain_stderr(stream: Gio.DataInputStream):
                def read_line(s: Gio.DataInputStream, res: Gio.AsyncResult):
                    try:
                        line, *_ = s.read_line_finish_utf8(res)
                    except GLib.Error:
                        return
                    if line is None:
                        return
                    drain_stderr(s)

                stream.read_line_async(GLib.PRIORITY_DEFAULT, None, read_line)

            drain_stderr(stderr)

            if restart > 0:

                def _on_exit(p, task):
                    with contextlib.suppress(Exception):
                        p.wait_finish(task)
                    if getattr(self, "_destroyed", False):
                        return
                    self._restart_timer_id = GLib.timeout_add(
                        restart * 1000, self._start_continuous
                    )

                proc.wait_async(GLib.PRIORITY_DEFAULT, None, _on_exit)
        except Exception as err:
            logger.exception(
                f"[CustomWidget] Failed to start continuous command: {err}"
            )

    def cleanup(self):
        self._destroyed = True

        if self._delayed_repeater is not None:
            self._delayed_repeater.cancel()
            self._delayed_repeater = None

        if self._restart_timer_id is not None:
            remove_handler(self._restart_timer_id)
            self._restart_timer_id = None

        if (
            self._actual_signal is not None
            and self._original_signal_handler is not None
        ):
            signal.signal(self._actual_signal, self._original_signal_handler)
            self._actual_signal = None
            self._original_signal_handler = None

        if not self._process:
            return
        self._process.force_exit()
        self._process = None


class CustomWidget(ButtonWidget):
    """A Waybar-compatible custom widget."""

    __slots__ = (
        "_exec_on_event",
        "_executor",
        "_presenter",
        "icon",
        "module_config",
        "text_label",
        "widget_instance_id",
        "widget_type",
    )

    def __init__(
        self,
        widget_name: str = "custom_widget",
        config: dict | None = None,
        **kwargs,
    ):
        super().__init__(name=widget_name, **kwargs)

        # Use passed config or get from widget_config
        self.module_config = config or self.config

        self.widget_type = "custom_widget"
        instance_id = (
            self.module_config.get("id")
            if isinstance(self.module_config, dict)
            else None
        )
        self.widget_instance_id = (
            str(instance_id)
            if isinstance(instance_id, str) and instance_id.strip()
            else None
        )
        if self.widget_instance_id:
            safe_id = "".join(
                ch if ch.isalnum() or ch in ("-", "_") else "-"
                for ch in self.widget_instance_id
            )
            if safe_id:
                self.add_style_class(f"instance-{safe_id}")

        # Re-run after instance identity is known (ButtonWidget init ran earlier).
        self._setup_instance_color_overrides(
            widget_type=self.widget_type,
            instance_id=self.widget_instance_id,
        )

        # Cache frequently accessed config values
        self._exec_on_event = _get_config_value(
            self.module_config,
            "exec_on_event",
            "exec-on-event",
            default=False,
        )

        icon = _resolve_icon(self.module_config)
        if icon:
            self.icon = nerd_font_icon(
                icon=icon,
                props={"style_classes": ["panel-font-icon"]},
            )
            self.container_box.add(self.icon)
        else:
            self.icon = None

        self.text_label = Label(label="", style_classes="panel-text")
        self.container_box.add(self.text_label)

        rotation = self.module_config.get("rotate", 0)
        if rotation:
            self.text_label.set_angle(rotation)

        self.add_events(Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK)

        bulk_connect(
            self,
            {
                "button-press-event": self._on_button_press,
                "scroll-event": self._on_scroll,
            },
        )

        self._presenter = CustomWidgetPresenter(
            self.module_config,
            self.text_label,
            self.icon,
            self,
        )
        self._executor = CustomWidgetExecutor(
            self.module_config,
            self._presenter.handle_output,
            self._add_delayed_repeater,
        )

        # Register signal handler for external updates (like waybar's signal feature)
        sig = self.module_config.get("signal")
        if sig and isinstance(sig, int):
            try:
                self._register_signal(sig)
            except Exception as e:
                logger.exception(f"[CustomWidget] Failed to register signal: {e}")

        self._start_execution()

        # GTK destroys children from C, so cleanup hangs off the signal.
        self.connect("destroy", self._on_destroy)

    def _register_signal(self, sig_num: int):
        """Register a Unix signal handler to trigger updates."""
        self._executor.register_signal(sig_num)

    def _start_execution(self):
        """Start command execution via executor."""
        self._executor.start()

    def _execute_command(self):
        """Execute the configured command asynchronously."""
        self._executor.execute_once()

    def _handle_output(self, output: str):
        """Handle command output (plain text or JSON)."""
        self._presenter.handle_output(output)

    def _format_text(self, text: str) -> str:
        """Apply format string and max_length to text."""
        return self._presenter._format_text(text)

    def _update_icon(self, alt: str | None, percentage: int | None):
        """Update icon based on alt or percentage."""
        self._presenter._update_icon(alt, percentage)

    def _handle_json_output(self, output: str):
        """Parse Waybar-compatible JSON output."""
        self._presenter._handle_json_output(output)

    def _handle_text_output(self, output: str):
        """Handle plain text output."""
        self._presenter._handle_text_output(output)

    def _run_event_command(self, handler_key: str) -> bool:
        """Run a configured event command and optionally refresh the widget."""
        cmd = _get_config_value(
            self.module_config,
            handler_key,
            handler_key.replace("_", "-"),
            default=None,
        )
        if not cmd:
            return False

        process.run_command_async(shlex.split(os.path.expanduser(cmd)))
        if self._exec_on_event:
            self._execute_command()
        return True

    def _on_button_press(self, widget, event) -> bool:
        """Handle button press events."""
        handler_key = _BUTTON_HANDLERS.get(event.button)
        if not handler_key:
            return False
        return self._run_event_command(handler_key)

    def _on_scroll(self, widget, event) -> bool:
        """Handle scroll events (both discrete and smooth scrolling)."""
        direction = event.direction

        # Handle smooth scrolling (touchpads and modern mice)
        if direction == Gdk.ScrollDirection.SMOOTH:
            _, _, delta_y = event.get_scroll_deltas()
            if delta_y > 0:
                handler_key = "on_scroll_down"
            elif delta_y < 0:
                handler_key = "on_scroll_up"
            else:
                return False
        else:
            # Handle discrete scrolling (traditional scroll wheels)
            handler_key = _SCROLL_HANDLERS.get(direction)
            if not handler_key:
                return False

        return self._run_event_command(handler_key)

    def _on_destroy(self, *_):
        """Stop the command timers and kill the subprocess; runs for C destroys."""
        self._executor.cleanup()
