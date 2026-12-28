import json
from datetime import datetime

from fabric.utils import (
    GLib,
    cooldown,
    idle_add,
    logger,
)
from fabric.widgets.label import Label
from fabric.widgets.revealer import Revealer

from shared.widget_container import (
    ButtonWidget,
    format_panel_label,
    template_uses_field,
)
from utils.constants import ASSETS_DIR
from utils.functions import get_defaults
from utils.process import run_command_async
from utils.widget_utils import nerd_font_icon

_UPDATES_DEFAULTS = get_defaults("widgets.updates", {})

_SUPPORTED_OS = {"arch", "ubuntu", "fedora", "suse"}


def detect_os() -> str:
    """Detect the distro family for update checks."""
    distro_id = (GLib.get_os_info("ID") or "").lower()
    id_like = (GLib.get_os_info("ID_LIKE") or "").lower()
    tokens = {distro_id, *id_like.split()}

    if "arch" in tokens:
        return "arch"
    if "ubuntu" in tokens or "debian" in tokens:
        return "ubuntu"
    if "fedora" in tokens or "rhel" in tokens:
        return "fedora"
    if "suse" in tokens or "opensuse" in tokens or distro_id.startswith("opensuse"):
        return "suse"

    logger.warning(
        f"[UpdatesWidget] Unsupported OS '{distro_id}' detected, falling back to arch."
    )
    return "arch"


class UpdatesWidget(ButtonWidget):
    """A widget to display the number of available updates."""

    def __init__(
        self,
        **kwargs,
    ):
        # Initialize the EventBox with specific name and style
        super().__init__(name="updates", **kwargs)

        self.update_time = datetime.now()

        self.base_command = self._build_base_command()

        self.label_format = self.config.get(
            "label_format", _UPDATES_DEFAULTS["label_format"]
        )
        self._hover_reveal = self.config.get(
            "hover_reveal", _UPDATES_DEFAULTS["hover_reveal"]
        )
        initial_icon = self.config.get(
            "no_updates_icon", _UPDATES_DEFAULTS["no_updates_icon"]
        )

        if self._hover_reveal:
            self._updates_icon = nerd_font_icon(
                icon=initial_icon,
                props={"style_classes": ["panel-font-icon"]},
            )
            self.container_box.add(self._updates_icon)
            self.panel_label = Label(style_classes=["panel-text", "panel-format"])
            self.revealer = Revealer(
                child=self.panel_label,
                transition_duration=self.config.get(
                    "reveal_duration", _UPDATES_DEFAULTS["reveal_duration"]
                ),
                transition_type="slide_right",
            )
            self.container_box.add(self.revealer)
            self._set_update_display(initial_icon, self._format_total(0))
        else:
            self.add_formatted_label(
                self.label_format,
                initial_icon,
                hover_reveal=False,
                reveal_duration=self.config.get(
                    "reveal_duration", _UPDATES_DEFAULTS["reveal_duration"]
                ),
                total=self._format_total(0),
            )

        self.connect("button-press-event", self.on_click)

        # Defer the first check so bar startup is not blocked by subprocess work.
        idle_add(lambda: (self._check_update(), False)[1])

        # reusing the fabricator to call specified intervals
        self._add_delayed_repeater(1000, self._should_update)

    def _resolve_os(self) -> str:
        configured = str(self.config.get("os", _UPDATES_DEFAULTS["os"])).lower()
        if configured == "auto":
            return detect_os()
        if configured in _SUPPORTED_OS:
            return configured
        logger.warning(
            f"[UpdatesWidget] Unknown os '{configured}', falling back to auto-detect."
        )
        return detect_os()

    def _build_base_command(self) -> str:
        script = f"{ASSETS_DIR}/scripts/systemupdates.sh"
        command = [f"{script} os={self._resolve_os()}"]

        # Add terminal option
        command.append(f"--terminal={self.config.get('terminal', 'kitty')}")

        command.extend(
            [
                f"--{opt}"
                for opt in ("flatpak", "snap", "brew", "mise")
                if self.config.get(opt, False)
            ]
        )
        return " ".join(command)

    def _should_update(self, *_):
        """Trigger an update when the configured interval has elapsed."""
        if (datetime.now() - self.update_time).total_seconds() >= self.config.get(
            "interval", _UPDATES_DEFAULTS["interval"]
        ):
            self._check_update()
            self.update_time = datetime.now()
        return True

    def _format_total(self, total: int) -> str:
        """Render *total* for the ``{total}`` field, honouring ``pad_zero``.

        Zero stays a bare ``0`` so an idle bar does not show a padded count.
        """
        if total == 0 or not self.config.get("pad_zero", _UPDATES_DEFAULTS["pad_zero"]):
            return str(total)
        return str(total).rjust(2, "0")

    def _set_update_display(self, icon: str, total: str) -> None:
        if self._hover_reveal:
            self._updates_icon.set_label(icon)
            icon_in_label = template_uses_field(self.label_format, "icon")
            self._updates_icon.set_visible(not icon_in_label)
            self.panel_label.set_markup(
                format_panel_label(
                    self.label_format,
                    icon if icon_in_label else "",
                    total=total,
                )
            )
            return
        self.refresh_formatted_label(icon, total=total)

    def _update_values(self, value: str):
        """Update the UI based on the returned update data."""
        try:
            data = json.loads(value)
            total = int(data.get("total", "0"))

            icon = (
                self.config.get("available_icon", _UPDATES_DEFAULTS["available_icon"])
                if total > 0
                else self.config.get(
                    "no_updates_icon", _UPDATES_DEFAULTS["no_updates_icon"]
                )
            )
            self._set_update_display(icon, self._format_total(total))

            # Tooltip
            self.set_tooltip_if_enabled(
                data.get("tooltip", ""), default=_UPDATES_DEFAULTS["tooltip"]
            )

            # Auto-hide logic
            if (
                self.config.get("auto_hide", _UPDATES_DEFAULTS["auto_hide"])
                and self.is_visible()
            ):
                self.set_visible(False)

        except (json.JSONDecodeError, ValueError) as e:
            logger.exception(f"[UpdatesWidget] Failed to parse update data: {e}")

    def on_click(self, _, event):
        """Trigger a manual update check on click."""
        self._check_update(update=(event.button == 1))
        return True

    @cooldown(1)
    def _check_update(self, update=False):
        """Run the update check asynchronously."""
        suffix = " up" if update else ""
        log_msg = (
            "Updating available updates..." if update else "Checking for updates..."
        )
        logger.debug(f"[Updates] {log_msg}")

        run_command_async(
            f"{self.base_command}{suffix}",
            self._update_values,
        )

        return True
