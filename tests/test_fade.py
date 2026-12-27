import unittest
from unittest import mock

from shared.fade import fade_widget


class FadeWidgetTest(unittest.TestCase):
    """The helper schedules opacity updates on a tracked widget timer."""

    def test_schedules_a_tracked_fade_and_calls_completion_once(self):
        owner = mock.Mock()
        widget = mock.Mock()
        completed = mock.Mock()
        owner._schedule_repeater.return_value = True

        with mock.patch("shared.fade.monotonic", side_effect=[5.0, 5.05, 5.2]):
            armed = fade_widget(
                widget, 200, 16, on_complete=completed, owner=owner
            )
            step = owner._schedule_repeater.call_args.args[2]
            self.assertTrue(step())
            self.assertFalse(step())

        self.assertTrue(armed)
        owner._cancel_timeout.assert_called_once_with("fade")
        owner._schedule_repeater.assert_called_once_with("fade", 16, step)
        opacity_calls = [call.args[0] for call in widget.set_opacity.call_args_list]
        self.assertAlmostEqual(0.25, opacity_calls[0])
        self.assertEqual([1.0], opacity_calls[1:])
        completed.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
