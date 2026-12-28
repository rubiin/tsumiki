"""Polkit authentication dialog.

The D-Bus side lives in :mod:`services.polkit_agent`; this module renders the
request as a centered, keyboard-driven modal and relays passwords to the
service.  The dialog is intentionally not dismissible by clicking the scrim:
closing it requires Cancel or Escape, matching desktop polkit agents.
"""

from fabric.utils import Gdk, GLib, Gtk, bulk_connect, idle_add, logger
from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.entry import Entry
from fabric.widgets.label import Label
from fabric.widgets.revealer import Revealer

from services import polkit_service
from shared.gtk_events import is_escape
from shared.popup import make_layout
from shared.widget_container import BaseWindow
from utils.functions import get_defaults
from utils.widget_settings import BarConfig

_POLKIT_DEFAULTS = get_defaults("modules.polkit", {})
_DEFAULT_ICON = "dialog-password-symbolic"
_REVEAL_DELAY_MS = 170


def safe_markup(text: str) -> str:
    """Escape request text so polkit-controlled strings cannot inject markup."""
    return GLib.markup_escape_text(str(text or ""))


def request_rows(request) -> list[tuple[str, str]]:
    """Human-facing details for the expander, minus polkit-internal keys."""
    rows = [
        (key, value)
        for key, value in request.details.items()
        if not key.startswith("polkit.")
    ]
    if request.action_id:
        rows.append(("Action", request.action_id))
    return rows


class PolkitAgentWindow(BaseWindow):
    """Centered modal shown when polkitd needs a password."""

    def __init__(self, widget_config: BarConfig, **kwargs):
        self._config_root = widget_config
        self._config = widget_config.get("modules", {}).get("polkit", {})
        self._service = polkit_service
        self._service.set_timeout(
            self._config.get("auth_timeout", _POLKIT_DEFAULTS["auth_timeout"])
        )
        self._busy = False

        self._build()

        super().__init__(
            name="polkit-window",
            title="tsumiki-polkit",
            layer=self._config.get("layer", _POLKIT_DEFAULTS["layer"]),
            anchor="top bottom left right",
            keyboard_mode="exclusive",
            exclusivity="normal",
            visible=False,
            child=self.scrim,
            on_key_press_event=self._on_window_key_press,
            **kwargs,
        )
        bulk_connect(
            self._service,
            {
                "request-started": self._on_request_started,
                "request-failed": self._on_request_failed,
                "request-finished": self._on_request_finished,
                "registration-changed": self._on_registration_changed,
            },
        )

        idle_add(self._start_service)

    # ── widget tree ──────────────────────────────────────────

    def _build(self) -> None:
        width = max(300, int(self._config.get("width", _POLKIT_DEFAULTS["width"])))

        # ── Header: avatar + name + subtitle ──
        self.avatar = Label(
            name="polkit-avatar",
            label="?",
            h_align="center",
            v_align="center",
        )
        self.user_label = Label(name="polkit-user-name", label="", h_align="start")
        self.user_hint = Label(name="polkit-user-hint", label="", h_align="start")
        user_text = Box(
            name="polkit-user-text",
            orientation="v",
            spacing=2,
            h_align="start",
            v_align="center",
            children=(self.user_label, self.user_hint),
        )
        header = Box(
            name="polkit-header",
            orientation="h",
            spacing=14,
            v_align="center",
            children=(self.avatar, user_text),
        )

        # ── Password form ──
        self.password_label = Label(
            name="polkit-password-label",
            label="Password",
            h_align="start",
        )
        self.password_entry = Entry(
            name="polkit-password",
            placeholder="Enter your password",
            h_expand=True,
            password=True,
            v_align="center",
            input_purpose=Gtk.InputPurpose.PASSWORD,
            on_activate=lambda *_: self._submit(),
        )
        self.password_entry.connect("key-press-event", self._on_entry_key_press)

        self.submit_button = Button(
            name="polkit-submit",
            label="→",
            v_align="center",
            h_align="center",
            on_clicked=lambda *_: self._submit(),
        )
        self.password_field = Box(
            name="polkit-password-field",
            orientation="h",
            spacing=6,
            h_align="fill",
            v_align="center",
            children=(self.password_entry, self.submit_button),
        )
        password_box = Box(
            name="polkit-password-box",
            orientation="v",
            spacing=8,
            h_align="fill",
            children=(self.password_label, self.password_field),
        )

        # hidden error retained for failed auth; not part of the base layout
        self.error_label = Label(
            name="polkit-error-label", label="", h_align="start", wrap=True
        )
        self.error_box = Box(
            name="polkit-error",
            orientation="h",
            spacing=8,
            visible=False,
            children=(self.error_label,),
        )
        self.error_box.set_no_show_all(True)

        self.hint_label = Label(
            name="polkit-hint",
            label="Enter unlocks · Esc cancels",
            h_align="center",
        )

        self.card = Box(
            name="polkit-card",
            orientation="v",
            spacing=20,
            h_align="center",
            v_align="center",
            size=(width, -1),
            children=(header, password_box, self.error_box, self.hint_label),
        )

        self.revealer = Revealer(
            name="polkit-revealer",
            child=self.card,
            transition_type="crossfade",
            transition_duration=_REVEAL_DELAY_MS,
            reveal_child=False,
        )
        self.scrim = make_layout(
            anchor="center",
            name="polkit-window",
            popup=self.revealer,
            on_button_press_event=lambda *_: True,
        )
        self.scrim.set_name("polkit-scrim")

    # ── service callbacks ────────────────────────────────────

    def _start_service(self) -> bool:
        self._service.register()
        return False

    def _on_registration_changed(self, _service, registered: bool) -> None:
        logger.debug(f"[Polkit] Agent registration: {registered}")

    def _on_request_started(self, *_args) -> None:
        request = self._service.current_request
        if request is None:
            return

        self._cancel_timeout("hide")
        username = request.selected.username
        self.user_label.set_label(_display_name(username))
        self.user_hint.set_label(f"{username} on {_hostname()}")
        self.avatar.set_label(_initials(username))

        self._set_busy(False)
        self.password_entry.set_text("")
        self._set_error("")
        self._show()

    def _on_request_failed(self, _service, message: str) -> None:
        self._set_busy(False)
        self.password_entry.set_text("")
        self._set_error(message or "Authentication failed. Please try again.")
        self._shake()
        self.password_entry.grab_focus()

    def _on_request_finished(self, *_args) -> None:
        self._set_busy(False)
        self.password_entry.set_text("")
        self._set_error("")
        self.revealer.set_reveal_child(False)
        self._schedule_timeout("hide", _REVEAL_DELAY_MS, self._hide_window)

    def _show(self) -> None:
        self.show_all()
        self.error_box.set_visible(bool(self.error_label.get_label()))
        self.revealer.set_reveal_child(True)
        self._schedule_timeout("focus", 40, self._focus_entry)

    def _focus_entry(self) -> bool:
        self.password_entry.grab_focus()
        return False

    def _hide_window(self) -> bool:
        self.hide()
        return False

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.password_entry.set_sensitive(not busy)
        self.submit_button.set_sensitive(not busy)
        if not busy:
            self.password_entry.grab_focus()

    def _set_error(self, message: str) -> None:
        self.error_label.set_label(message)
        self.error_box.set_visible(bool(message))

    def _shake(self) -> None:
        self.password_entry.add_style_class("polkit-error")
        self._schedule_timeout(
            "shake", 320, lambda: self.password_entry.remove_style_class("polkit-error")
        )

    # ── input ────────────────────────────────────────────────

    def _submit(self) -> None:
        if self._busy:
            return
        password = self.password_entry.get_text()
        if not password:
            self._set_error("Enter your password to continue.")
            self._shake()
            self.password_entry.grab_focus()
            return
        if not self._service.submit_password(password):
            self._set_error("Could not start authentication. Please try again.")
            return
        self.password_entry.set_text("")
        self._set_error("")
        self._set_busy(True)

    def _cancel(self) -> None:
        self._set_busy(False)
        self.password_entry.set_text("")
        self._service.cancel_current()

    def _on_window_key_press(self, _widget, event: Gdk.EventKey) -> bool:
        if is_escape(event):
            self._cancel()
            return True
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._submit()
            return True
        return False

    def _on_entry_key_press(self, _widget, event: Gdk.EventKey) -> bool:
        return False


def _hostname() -> str:
    import socket

    try:
        return socket.gethostname() or "localhost"
    except OSError:
        return "localhost"


def _display_name(username: str) -> str:
    return (username or "User").strip() or "User"


def _initials(username: str) -> str:
    name = (username or "").strip()
    return name[0].upper() if name else "?"
