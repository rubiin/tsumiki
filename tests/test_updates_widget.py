"""Tests for the updates widget's ``{total}`` and ``{icon}`` label fields.

The count is the text field; the available/no-updates glyph is the live icon,
which fills ``{icon}`` where the template places it and otherwise leads the
label.
"""

import json
import unittest
from unittest import mock

from shared.widget_container import ButtonWidget
from widgets.updates import UpdatesWidget, detect_os


def make_widget(**config) -> UpdatesWidget:
    """An UpdatesWidget with stubbed GTK calls and no window."""
    widget = UpdatesWidget.__new__(UpdatesWidget)
    widget.config = {"label_format": "{total}", **config}
    widget.label_format = widget.config["label_format"]
    widget._hover_reveal = False
    widget.set_tooltip_if_enabled = mock.Mock()
    widget.set_visible = mock.Mock()
    widget.is_visible = mock.Mock(return_value=True)
    widget.refresh_formatted_label = mock.Mock()
    return widget


class UpdatesTotalFieldTest(unittest.TestCase):
    """The count rides in ``{total}``, zero-padded unless ``pad_zero`` is off."""

    def test_the_count_is_passed_to_the_label(self):
        widget = make_widget()

        widget._update_values(json.dumps({"total": 3}))

        args, kwargs = widget.refresh_formatted_label.call_args
        self.assertEqual(widget.config.get("available_icon", "󰏗"), args[0])
        self.assertEqual("03", kwargs["total"])

    def test_pad_zero_off_renders_a_bare_number(self):
        widget = make_widget(pad_zero=False)

        widget._update_values(json.dumps({"total": 3}))

        self.assertEqual("3", widget.refresh_formatted_label.call_args[1]["total"])

    def test_zero_stays_unpadded(self):
        widget = make_widget()

        widget._update_values(json.dumps({"total": 0}))

        self.assertEqual("0", widget.refresh_formatted_label.call_args[1]["total"])

    def test_two_digit_counts_are_left_alone(self):
        widget = make_widget()

        widget._update_values(json.dumps({"total": 12}))

        self.assertEqual("12", widget.refresh_formatted_label.call_args[1]["total"])

    def test_the_icon_switches_on_updates(self):
        widget = make_widget(available_icon="󰏗", no_updates_icon="󰏖")

        widget._update_values(json.dumps({"total": 0}))
        self.assertEqual("󰏖", widget.refresh_formatted_label.call_args[0][0])

        widget._update_values(json.dumps({"total": 2}))
        self.assertEqual("󰏗", widget.refresh_formatted_label.call_args[0][0])

    def test_a_broken_payload_leaves_the_label_alone(self):
        widget = make_widget()

        widget._update_values("not json")

        widget.refresh_formatted_label.assert_not_called()


class UpdatesHoverRevealTest(unittest.TestCase):
    """Hover-reveal keeps the updates icon visible and reveals only the count."""

    def test_hover_reveal_builds_visible_icon_and_revealer(self):
        with (
            mock.patch.object(ButtonWidget, "__init__", autospec=True) as base_init,
            mock.patch.object(ButtonWidget, "add_formatted_label") as add_label,
            mock.patch.object(UpdatesWidget, "connect"),
            mock.patch.object(UpdatesWidget, "_check_update"),
            mock.patch.object(UpdatesWidget, "_add_delayed_repeater"),
            mock.patch("widgets.updates.nerd_font_icon") as icon,
            mock.patch("widgets.updates.Revealer") as revealer,
            mock.patch("widgets.updates.Label") as label,
        ):
            container = mock.Mock()
            base_init.side_effect = lambda self, **_kwargs: (
                setattr(
                    self,
                    "config",
                    {
                        "label_format": "{total}",
                        "hover_reveal": True,
                        "reveal_duration": 250,
                        "no_updates_icon": "󰏖",
                    },
                ),
                setattr(self, "container_box", container),
            )
            UpdatesWidget()

        icon.assert_called_once()
        self.assertEqual("󰏖", icon.call_args.kwargs["icon"])
        label.assert_called_once()
        revealer.assert_called_once_with(
            child=label.return_value,
            transition_duration=250,
            transition_type="slide_right",
        )
        container.add.assert_any_call(icon.return_value)
        container.add.assert_any_call(revealer.return_value)
        add_label.assert_not_called()

    def test_hover_reveal_is_off_unless_configured(self):
        with (
            mock.patch.object(ButtonWidget, "__init__", autospec=True) as base_init,
            mock.patch.object(ButtonWidget, "add_formatted_label") as add_label,
            mock.patch.object(UpdatesWidget, "connect"),
            mock.patch.object(UpdatesWidget, "_check_update"),
            mock.patch.object(UpdatesWidget, "_add_delayed_repeater"),
        ):
            base_init.side_effect = lambda self, **_kwargs: setattr(
                self, "config", {"label_format": "{total}"}
            )
            UpdatesWidget()

        self.assertFalse(add_label.call_args.kwargs["hover_reveal"])

    def test_hover_reveal_keeps_the_icon_child_when_the_format_has_no_icon(self):
        widget = make_widget(label_format="{total}")
        widget._hover_reveal = True
        widget._updates_icon = mock.Mock()
        widget.panel_label = mock.Mock()

        widget._set_update_display("󰏗", "03")

        widget._updates_icon.set_visible.assert_called_once_with(True)
        self.assertEqual("03", widget.panel_label.set_markup.call_args.args[0])

    def test_hover_reveal_places_the_icon_in_the_label_when_asked(self):
        widget = make_widget(label_format="{icon} {total}")
        widget._hover_reveal = True
        widget._updates_icon = mock.Mock()
        widget.panel_label = mock.Mock()

        widget._set_update_display("󰏗", "03")

        widget._updates_icon.set_visible.assert_called_once_with(False)
        self.assertEqual("󰏗 03", widget.panel_label.set_markup.call_args.args[0])


class DetectOsTest(unittest.TestCase):
    """OS detection maps distro IDs to supported update backends."""

    def _detect(self, os_id: str = "", id_like: str = "") -> str:
        values = {"ID": os_id, "ID_LIKE": id_like}
        with mock.patch("widgets.updates.GLib.get_os_info", side_effect=values.get):
            return detect_os()

    def test_detects_arch(self):
        self.assertEqual(self._detect("arch", "arch"), "arch")

    def test_detects_arch_like(self):
        self.assertEqual(self._detect("manjaro", "arch"), "arch")

    def test_detects_ubuntu(self):
        self.assertEqual(self._detect("ubuntu", "debian"), "ubuntu")

    def test_detects_debian_as_ubuntu_backend(self):
        self.assertEqual(self._detect("debian"), "ubuntu")

    def test_detects_fedora(self):
        self.assertEqual(self._detect("fedora"), "fedora")

    def test_detects_opensuse(self):
        self.assertEqual(self._detect("opensuse-tumbleweed", "opensuse suse"), "suse")

    def test_detects_sles(self):
        self.assertEqual(self._detect("sles", "suse"), "suse")

    def test_falls_back_to_arch_when_unknown(self):
        self.assertEqual(self._detect("gentoo"), "arch")


class ResolveOsTest(unittest.TestCase):
    """Config 'os' resolves to a supported backend name."""

    def test_auto_uses_detection(self):
        widget = make_widget(os="auto")
        with mock.patch("widgets.updates.detect_os", return_value="fedora") as detect:
            self.assertEqual(widget._resolve_os(), "fedora")
        detect.assert_called_once_with()

    def test_explicit_value_passes_through(self):
        widget = make_widget(os="ubuntu")
        with mock.patch("widgets.updates.detect_os") as detect:
            self.assertEqual(widget._resolve_os(), "ubuntu")
        detect.assert_not_called()

    def test_unknown_value_falls_back_to_detection(self):
        widget = make_widget(os="gentoo")
        with mock.patch("widgets.updates.detect_os", return_value="arch") as detect:
            self.assertEqual(widget._resolve_os(), "arch")
        detect.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
