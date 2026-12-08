import unittest
from unittest import mock

from utils.plugin_manager import PluginResult, copy_result


class CopyResultTest(unittest.TestCase):
    """Shared copy-result plugin executor."""

    def test_copies_truthy_data_as_text_and_closes_launcher(self):
        with mock.patch("utils.plugin_manager.copy_to_clipboard") as copy:
            closed = copy_result(PluginResult("x", data=123))

        self.assertFalse(closed)
        copy.assert_called_once_with("123")

    def test_does_not_copy_when_no_result_data(self):
        with mock.patch("utils.plugin_manager.copy_to_clipboard") as copy:
            self.assertFalse(copy_result(None))
            self.assertFalse(copy_result(PluginResult("x")))
            self.assertFalse(copy_result(PluginResult("x", data="")))

        copy.assert_not_called()


if __name__ == "__main__":
    unittest.main()
