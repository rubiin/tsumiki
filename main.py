import importlib

from fabric import Application
from fabric.utils import (
    GLib,
    get_relative_path,
    idle_add,
    logger,
    monitor_file,
    os,
    remove_handler,
)

import utils.functions as helpers
from modules.bar import Bar
from utils.config import tsumiki_config
from utils.constants import APP_DATA_DIRECTORY, APPLICATION_NAME
from utils.i18n import get_i18n


def main():
    """Main function to run the application."""
    # Defer config loading until main() is called

    general_options = tsumiki_config.get(
        "general",
    )

    module_options = tsumiki_config.get("modules", {})

    def module_enabled(name: str) -> bool:
        return bool((module_options.get(name, {})).get("enabled", False))

    # sync=True: the inline sass compile below writes into this directory.
    helpers.ensure_directory(APP_DATA_DIRECTORY, sync=True)

    language = general_options.get("language", "en")
    get_i18n().load(language)

    from services import style_service

    style_service.write_settings_css()
    style_service.apply_theme_from_config()

    helpers.set_process_name(APPLICATION_NAME)

    app = Application(APPLICATION_NAME)

    # Compile before any widget exists, or the bars get mapped unstyled and flash.
    style_service.refresh_blocking()

    Bar.create_bars(app, tsumiki_config)

    # ── Module registry: config key → (module path, class name) ──────────
    module_registry = {
        "notification": ("modules.notification", "NotificationPopup"),
        "overview": ("modules.overview", "OverViewOverlay"),
        "screen_corners": ("modules.corners", "ScreenCorners"),
        "desktop_quotes": ("modules.desktop_quotes", "DesktopQuote"),
        "desktop_notes": ("modules.desktop_notes", "DesktopNotes"),
        "activate_linux": ("modules.activate_linux", "ActivateLinux"),
        "launcher": ("modules.launcher", "Launcher"),
        "dock": ("modules.dock", "Dock"),
        "desktop_clock": ("modules.desktop_clock", "DesktopClock"),
        "markets": ("modules.markets_desktop", "MarketsDesktop"),
        "osd": ("modules.osd", "OSDContainer"),
        "screenkey": ("modules.screenkey", "ScreenkeyOverlay"),
        "polkit": ("modules.polkit", "PolkitAgentWindow"),
        # Shares a singleton with the bar button, so it is created once even
        # when the widget reaches for it first.
        "cheatsheet": ("modules.cheatsheet", "CheatSheetWindow"),
    }

    def _add_modules():
        for name, (module_path, class_name) in module_registry.items():
            if not module_enabled(name):
                continue
            try:
                module = importlib.import_module(module_path)
                cls = getattr(module, class_name)
                logger.debug(f"[Main] Adding {name} module")
                app.add_window(cls(tsumiki_config))
            except Exception:
                logger.exception(f"[Main] Failed to load module '{name}'")
        return False

    idle_add(_add_modules)

    if not general_options.get("debug", False):
        for log in [
            "fabric",
            "widgets",
            "utils",
            "utils.config",
            "modules",
            "services",
            "config",
        ]:
            logger.disable(log)

    if general_options.get("auto_restart", True):
        from utils.config_watcher import start_config_watching

        start_config_watching()

    if general_options.get("monitor_styles", False):
        main_css_file = monitor_file(get_relative_path("styles"))
        common_css_file = monitor_file(get_relative_path("styles/common"))
        css_reload_timeout_id = 0
        css_reload_debounce_ms = 200

        def schedule_css_reload(*_):
            nonlocal css_reload_timeout_id
            if css_reload_timeout_id:
                remove_handler(css_reload_timeout_id)

            css_reload_timeout_id = GLib.timeout_add(
                css_reload_debounce_ms,
                lambda: (style_service.refresh(), False),
            )

        main_css_file.connect("changed", schedule_css_reload)
        common_css_file.connect("changed", schedule_css_reload)

    logger.debug(f"[Main] Starting {APPLICATION_NAME}...")
    logger.debug(f"Starting shell... pid:{os.getpid()}")

    @Application.action()
    def toggle_window(name: str):
        logger.debug("[Main] Toggling window", name)
        available_windows = [window.get_name() for window in app.get_windows()]

        if name not in available_windows:
            logger.warning(
                f"[Main] No window named '{name}' found! "
                f"Available windows: {available_windows}"
            )
            return False

        window = next((w for w in app.get_windows() if w.get_name() == name), None)
        if window:
            window.toggle()

        return False

    @Application.action()
    def open_inspector():
        app.open_inspector()

        return False

    @Application.action()
    def list_windows():
        """List all available windows."""
        windows = {}
        for window in app.get_windows():
            windows[window.get_name()] = window.get_visible()
        return str(windows)

    @Application.action()
    def reload_config():
        """Reload Tsumiki configuration."""
        try:
            from utils.config import TsumikiConfig

            config = TsumikiConfig()
            config._load_config()
            logger.debug("[Main] Configuration reloaded")
            return ""
        except Exception as e:
            logger.error(f"[Main] Failed to reload config: {e}")
            return str(e)

    @Application.action()
    def execute_command(command: str):
        """Execute a shell command and return the output."""
        try:
            return helpers.run_command(command, timeout=10, check=True) or ""
        except helpers.CommandError as e:
            if e.kind == "timeout":
                return "Command timed out after 10 seconds"
            detail = (e.stderr or "").strip()
            return f"Error: {detail}" if detail else f"Error: {e}"
        except Exception as e:
            return f"Error: {e}"

    # ── Todoist IPC ─────────────────────────────────────────────
    # Mirrors the dms-dank-todo plugin commands:
    #   tsumiki.sh -ipc invoke todoist-add "Buy milk"

    def _todoist_service():
        from services.todoist import get_todoist_service

        return get_todoist_service()

    @Application.action()
    def todoist_add(text: str):
        return "OK" if _todoist_service().add(text) else "FAILED"

    @Application.action()
    def todoist_add_child(text: str, parent_id: str):
        return "OK" if _todoist_service().add(text, parent_id) else "FAILED"

    @Application.action()
    def todoist_toggle(todo_id: str):
        _todoist_service().toggle(todo_id)
        return "OK"

    @Application.action()
    def todoist_edit(todo_id: str, text: str):
        _todoist_service().edit(todo_id, text)
        return "OK"

    @Application.action()
    def todoist_remove(todo_id: str):
        _todoist_service().delete(todo_id)
        return "OK"

    @Application.action()
    def todoist_move(source_id: str, target_id: str, position: str):
        _todoist_service().move(source_id, target_id, position)
        return "OK"

    @Application.action()
    def todoist_clear_done():
        _todoist_service().clear_completed()
        return "OK"

    @Application.action()
    def todoist_list():
        return _todoist_service().as_json()

    @Application.action()
    def todoist_count():
        return _todoist_service().count_text()

    app.run()


if __name__ == "__main__":
    main()
