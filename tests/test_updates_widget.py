"""Tests for the ``{total}`` field of the updates widget's ``label_format``.

The count is the only text field; the available/no-updates glyph is passed as
the label's leading glyph rather than through an ``{icon}`` placeholder.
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
    """The widget forwards ``hover_reveal`` to the panel label builder.

    The revealer itself is built by ``add_formatted_label``; what must not be
    lost again is the wiring that tells it to build one.
    """

    def _build(self, **config):
        with (
            mock.patch.object(ButtonWidget, "__init__", autospec=True) as base_init,
            mock.patch.object(ButtonWidget, "add_formatted_label") as add_label,
            mock.patch.object(UpdatesWidget, "connect"),
            mock.patch.object(UpdatesWidget, "_check_update"),
            mock.patch.object(UpdatesWidget, "_add_delayed_repeater"),
        ):
            base_init.side_effect = lambda self, **_kwargs: setattr(
                self, "config", {"label_format": "{total}", **config}
            )
            UpdatesWidget()

        return add_label

    def test_hover_reveal_is_forwarded(self):
        add_label = self._build(hover_reveal=True, reveal_duration=250)

        self.assertTrue(add_label.call_args.kwargs["hover_reveal"])
        self.assertEqual(250, add_label.call_args.kwargs["reveal_duration"])

    def test_hover_reveal_is_off_unless_configured(self):
        self.assertFalse(self._build().call_args.kwargs["hover_reveal"])


class DetectOsTest(unittest.TestCase):
    """OS detection maps /etc/os-release IDs to supported update backends."""

    def _detect(self, os_release: str) -> str:
        with mock.patch("widgets.updates.Path.read_text", return_value=os_release):
            return detect_os()

    def test_detects_arch(self):
        self.assertEqual(self._detect('ID=arch\nID_LIKE=arch\n'), "arch")

    def test_detects_arch_like(self):
        self.assertEqual(self._detect('ID=manjaro\nID_LIKE=arch\n'), "arch")

    def test_detects_ubuntu(self):
        self.assertEqual(self._detect('ID=ubuntu\nID_LIKE=debian\n'), "ubuntu")

    def test_detects_debian_as_ubuntu_backend(self):
        self.assertEqual(self._detect('ID=debian\n'), "ubuntu")

    def test_detects_fedora(self):
        self.assertEqual(self._detect('ID=fedora\n'), "fedora")

    def test_detects_opensuse(self):
        self.assertEqual(
            self._detect('ID=opensuse-tumbleweed\nID_LIKE="opensuse suse"\n'),
            "suse",
        )

    def test_detects_sles(self):
        self.assertEqual(self._detect('ID=sles\nID_LIKE="suse"\n'), "suse")

    def test_falls_back_to_arch_when_unknown(self):
        self.assertEqual(self._detect('ID=gentoo\n'), "arch")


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
