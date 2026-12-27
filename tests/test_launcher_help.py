import unittest
from unittest import mock

from modules import launcher as launcher_module
from modules.launcher import Launcher


def bare_launcher():
    launcher = Launcher.__new__(Launcher)
    launcher._cancel_plugin_query_timer = mock.Mock()
    launcher._cancel_active_plugin = mock.Mock()
    launcher._render_command_list = mock.Mock()
    launcher._render_plugin_hint = mock.Mock()
    launcher._schedule_plugin_query = mock.Mock()
    launcher._plugin_mode = False
    launcher._plugin_rows = []
    launcher._plugin_selected = 0
    launcher._plugin_gen = 0
    launcher._plugin_command = ""
    launcher._plugin_args = ""
    launcher.plugin_manager = mock.Mock()
    launcher.plugin_manager.get.return_value = None
    launcher.plugin_manager.match.return_value = []
    return launcher


class LauncherHelpTest(unittest.TestCase):
    """`/help` lists commands."""

    def test_footer_only_advertises_help(self):
        launcher = bare_launcher()
        launcher.plugin_manager = mock.Mock()
        launcher.plugin_manager.all.return_value = [
            mock.Mock(name=f"plugin-{index}") for index in range(10)
        ]

        with mock.patch.object(launcher_module, "Label", side_effect=dict) as label:
            hints = launcher._footer_hints()

        self.assertEqual(1, len(hints))
        self.assertEqual("/help", label.call_args.kwargs["label"])
        launcher.plugin_manager.all.assert_not_called()

    def test_help_lists_all_available_commands(self):
        launcher = bare_launcher()
        launcher._arrange_plugins("/help")
        launcher._render_command_list.assert_called_once_with("")
        launcher._render_plugin_hint.assert_not_called()
        launcher.plugin_manager.get.assert_not_called()

    def test_ordinary_search_cancels_pending_and_active_plugin_work(self):
        launcher = bare_launcher()
        launcher._prepare_viewport_render = mock.Mock()
        launcher.config = mock.Mock(layout_mode="list", plugins_enabled=True)
        launcher.plugin_manager = None
        launcher._ensure_apps_loaded = mock.Mock()
        launcher._all_apps = []
        launcher._filter_applications = mock.Mock(return_value=iter(()))
        launcher._schedule_viewport_render = mock.Mock(return_value=0)

        handler_manager = mock.Mock(set_new_handler=mock.Mock())
        with mock.patch.object(
            launcher_module.HandlerManager,
            "__enter__",
            return_value=handler_manager,
        ):
            launcher.arrange_viewport("firefox")

        launcher._cancel_plugin_query_timer.assert_called_once_with()
        launcher._cancel_active_plugin.assert_called_once_with()

    def test_help_accepts_optional_filter(self):
        launcher = bare_launcher()
        launcher._arrange_plugins("/help port")
        launcher._render_command_list.assert_called_once_with("port")

    def test_render_command_list_uses_all_or_match(self):
        launcher = bare_launcher()
        del launcher._render_command_list
        plugin = mock.Mock(name="port", description="List ports", icon=None)
        plugin.name = "port"
        launcher._append_plugin_row = mock.Mock()
        launcher._create_command_row = mock.Mock(side_effect=lambda item: item)
        launcher.plugin_manager.all.return_value = [plugin]
        launcher.plugin_manager.match.return_value = [plugin]

        launcher._render_command_list("")
        launcher.plugin_manager.all.assert_called_once_with()
        launcher._append_plugin_row.assert_called_with(plugin)

        launcher._render_command_list("po")
        launcher.plugin_manager.match.assert_called_with("po")


if __name__ == "__main__":
    unittest.main()
