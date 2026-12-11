from shared.button_toggle import CommandSwitcher
from utils.functions import get_defaults

_HYPRSUNSET_DEFAULTS = get_defaults("widgets.hyprsunset", {})


def _command_args(temperature: str, gamma: int) -> str:
    """Build hyprsunset flags, leaving out the default gamma."""
    args = f"-t {temperature}"
    if gamma != 100:
        args += f" -g {gamma}"
    return args


class HyprSunsetWidget(CommandSwitcher):
    """A widget to control the hyprsunset command."""

    def __init__(self, **kwargs):
        super().__init__(
            command="hyprsunset",
            enabled_icon="",
            disabled_icon="",
            name="hyprsunset",
            **kwargs,
        )
        # Config is available now that super().__init__() has run.
        self.enabled_icon = self.config.get(
            "enabled_icon", _HYPRSUNSET_DEFAULTS["enabled_icon"]
        )
        self.disabled_icon = self.config.get(
            "disabled_icon", _HYPRSUNSET_DEFAULTS["disabled_icon"]
        )
        self.refresh_formatted_label(self.enabled_icon)
        self.set_tooltip_if_enabled(
            "Adjust screen temperature", default=_HYPRSUNSET_DEFAULTS["tooltip"]
        )
        # Pass the configured temperature and gamma to hyprsunset.
        temperature = self.config.get(
            "temperature", _HYPRSUNSET_DEFAULTS["temperature"]
        )
        gamma = self.config.get("gamma", _HYPRSUNSET_DEFAULTS["gamma"])
        self.full_command = f"hyprsunset {_command_args(temperature, gamma)}"
