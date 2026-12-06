"""Polkit authentication agent service.

Registers with polkitd on the system bus, receives ``BeginAuthentication``
calls, and drives one :class:`PolkitHelperSession` per password attempt.  The
GTK window in ``modules/polkit.py`` owns the presentation; this service owns
the queue, the helper process and the D-Bus protocol.

Polkit allows one primary agent per session.  When another agent is already
registered we retry as a *fallback* agent, which polkit only consults while no
primary agent is available.
"""

import locale
import os
import threading
from dataclasses import dataclass, field

from fabric.core.service import Signal
from fabric.utils import Gio, GLib, logger

from services.base import SingletonService
from utils.polkit_helper import (
    DEFAULT_TIMEOUT,
    PolkitHelperSession,
    username_for_uid,
)

AUTHORITY_BUS = "org.freedesktop.PolicyKit1"
AUTHORITY_PATH = "/org/freedesktop/PolicyKit1/Authority"
AUTHORITY_INTERFACE = "org.freedesktop.PolicyKit1.Authority"
AGENT_INTERFACE = "org.freedesktop.PolicyKit1.AuthenticationAgent"
AGENT_PATH = "/org/tsumiki/PolicyKit1/AuthenticationAgent"

_AGENT_XML = f"""
<node>
  <interface name="{AGENT_INTERFACE}">
    <method name="BeginAuthentication">
      <arg type="s" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="a{{ss}}" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="a(sa{{sv}})" direction="in"/>
    </method>
    <method name="CancelAuthentication">
      <arg type="s" direction="in"/>
    </method>
  </interface>
</node>
"""

_REGISTER_TIMEOUT_MS = 5000


@dataclass(frozen=True)
class PolkitIdentity:
    """A user account the request may authenticate as."""

    username: str
    uid: int
    kind: str = "unix-user"
    details: dict = field(default_factory=dict)


@dataclass
class PolkitRequest:
    """One pending authentication dialog."""

    cookie: str
    action_id: str
    message: str
    icon_name: str
    details: dict[str, str]
    identities: list[PolkitIdentity]
    selected: PolkitIdentity
    failures: int = 0
    error: str = ""
    invocation: object | None = None


def parse_identities(raw_identities) -> list[PolkitIdentity]:
    """Extract resolvable ``unix-user`` identities from a D-Bus argument."""
    identities: list[PolkitIdentity] = []
    seen: set[int] = set()
    for item in raw_identities or ():
        try:
            kind, details = item
        except (TypeError, ValueError):
            continue
        if kind != "unix-user" or not isinstance(details, dict):
            continue

        uid = details.get("uid")
        if not isinstance(uid, int):
            continue
        if uid in seen:
            continue
        username = username_for_uid(uid)
        if username is None:
            logger.debug(f"[Polkit] Ignoring unknown uid {uid}")
            continue

        seen.add(uid)
        identities.append(
            PolkitIdentity(username=username, uid=uid, details=dict(details))
        )
    return identities


def preferred_identity(
    identities: list[PolkitIdentity],
) -> PolkitIdentity | None:
    """Prefer the agent's own account, matching desktop polkit agents."""
    if not identities:
        return None
    uid = os.getuid()
    return next((item for item in identities if item.uid == uid), identities[0])


def _process_start_time() -> int:
    """Field 22 of ``/proc/self/stat`` (clock ticks since boot)."""
    try:
        with open("/proc/self/stat", encoding="ascii") as handle:
            content = handle.read()
        # ``comm`` may contain spaces, so split after its closing parenthesis.
        return int(content.rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return 0


def build_subject() -> tuple[str, dict]:
    """Describe this agent's session, falling back to its process."""
    session_id = os.environ.get("XDG_SESSION_ID", "").strip()
    if session_id:
        return (
            "unix-session",
            {"session-id": GLib.Variant("s", session_id)},
        )

    return (
        "unix-process",
        {
            "pid": GLib.Variant("u", os.getpid()),
            "uid": GLib.Variant("i", os.getuid()),
            "start-time": GLib.Variant("t", _process_start_time()),
        },
    )


def _locale_name() -> str:
    try:
        return locale.setlocale(locale.LC_MESSAGES, None) or "C"
    except locale.Error:
        return os.environ.get("LANG", "C") or "C"


class PolkitAgentService(SingletonService):
    """D-Bus authentication agent with a small FIFO request queue."""

    @Signal
    def request_started(self) -> None:
        """A request is ready for the window to display."""

    @Signal
    def request_failed(self, message: str) -> None:
        """The last password attempt failed; the window should retry."""

    @Signal
    def request_finished(self) -> None:
        """The current request completed or was dismissed."""

    @Signal
    def registration_changed(self, registered: bool) -> None:
        """The agent was registered with or lost the authority."""

    def __init__(self):
        super().__init__()
        self._bus: Gio.DBusConnection | None = None
        self._registration_id = 0
        self._owner_watch = 0
        self._registered = False
        self._fallback_registered = False

        self._requests: list[PolkitRequest] = []
        self._current: PolkitRequest | None = None
        self._session: PolkitHelperSession | None = None
        self._worker: threading.Thread | None = None
        self._generation = 0
        self._timeout = DEFAULT_TIMEOUT

    # ── public state ─────────────────────────────────────────

    @property
    def registered(self) -> bool:
        return self._registered

    @property
    def current_request(self) -> PolkitRequest | None:
        return self._current

    def set_timeout(self, seconds: float) -> None:
        self._timeout = max(10.0, float(seconds))

    def select_identity(self, username: str) -> None:
        """Switch the account the next attempt will authenticate as."""
        request = self._current
        if request is None:
            return
        match = next(
            (item for item in request.identities if item.username == username),
            None,
        )
        if match is not None:
            request.selected = match

    def submit_password(self, password: str) -> bool:
        """Start one helper attempt; returns False when one is already running."""
        request = self._current
        if request is None or self._session is not None or not password:
            return False

        session = PolkitHelperSession(
            request.selected.username,
            request.cookie,
            password,
            timeout=self._timeout,
        )
        self._session = session
        self._generation += 1
        generation = self._generation

        def work() -> None:
            result = session.run()
            GLib.idle_add(self._on_attempt_done, generation, session, result)

        self._worker = threading.Thread(
            target=work, name="polkit-helper", daemon=True
        )
        self._worker.start()
        return True

    def cancel_current(self) -> None:
        """Dismiss the visible request and move on to the next one."""
        self._cancel_current()

    # ── D-Bus registration ───────────────────────────────────

    def register(self) -> bool:
        """Export the agent object and register it with polkitd."""
        if self._registered:
            return True

        try:
            self._bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error as error:
            logger.warning(f"[Polkit] No system bus: {error.message}")
            return False

        if self._registration_id == 0:
            try:
                node = Gio.DBusNodeInfo.new_for_xml(_AGENT_XML)
                self._registration_id = self._bus.register_object(
                    AGENT_PATH,
                    node.interfaces[0],
                    self._on_method_call,
                    None,
                    None,
                )
            except GLib.Error as error:
                logger.warning(f"[Polkit] Cannot export agent object: {error.message}")
                return False

        if self._owner_watch == 0:
            self._owner_watch = self._bus.signal_subscribe(
                "org.freedesktop.DBus",
                "org.freedesktop.DBus",
                "NameOwnerChanged",
                "/org/freedesktop/DBus",
                AUTHORITY_BUS,
                Gio.DBusSignalFlags.NONE,
                self._on_authority_owner_changed,
            )

        if self._call_register(fallback=False):
            self._registered = True
            self._fallback_registered = False
            logger.debug("[Polkit] Registered authentication agent")
            self.emit("registration_changed", True)
            return True

        if self._call_register(fallback=True):
            self._registered = True
            self._fallback_registered = True
            logger.warning(
                "[Polkit] Another agent is primary; registered as fallback. "
                "Stop the other polkit agent to use Tsumiki's dialog."
            )
            self.emit("registration_changed", True)
            return True

        logger.warning(
            "[Polkit] Could not register an authentication agent. "
            "Check that polkitd is running and no other agent owns this session."
        )
        return False

    def _call_register(self, *, fallback: bool) -> bool:
        if self._bus is None:
            return False
        subject = build_subject()
        try:
            if fallback:
                parameters = GLib.Variant(
                    "((sa{sv})ssa{sv})",
                    (
                        subject,
                        _locale_name(),
                        AGENT_PATH,
                        {"fallback": GLib.Variant("b", True)},
                    ),
                )
                self._bus.call_sync(
                    AUTHORITY_BUS,
                    AUTHORITY_PATH,
                    AUTHORITY_INTERFACE,
                    "RegisterAuthenticationAgentWithOptions",
                    parameters,
                    None,
                    Gio.DBusCallFlags.NONE,
                    _REGISTER_TIMEOUT_MS,
                    None,
                )
            else:
                parameters = GLib.Variant(
                    "((sa{sv})ss)", (subject, _locale_name(), AGENT_PATH)
                )
                self._bus.call_sync(
                    AUTHORITY_BUS,
                    AUTHORITY_PATH,
                    AUTHORITY_INTERFACE,
                    "RegisterAuthenticationAgent",
                    parameters,
                    None,
                    Gio.DBusCallFlags.NONE,
                    _REGISTER_TIMEOUT_MS,
                    None,
                )
            return True
        except GLib.Error as error:
            logger.debug(f"[Polkit] Registration failed: {error.message}")
            return False

    def _on_authority_owner_changed(
        self, _connection, _sender, _path, _interface, _signal, parameters
    ) -> None:
        _name, old_owner, new_owner = parameters.unpack()
        if not new_owner:
            # polkitd went away; the registration died with it.
            self._registered = False
            self._fallback_registered = False
            self.emit("registration_changed", False)
        elif not old_owner:
            GLib.idle_add(self._reregister)

    def _reregister(self) -> bool:
        self._registered = False
        self.register()
        return False

    # ── D-Bus dispatch ───────────────────────────────────────

    def _on_method_call(
        self,
        _connection,
        _sender,
        _object_path,
        _interface_name,
        method_name,
        parameters,
        invocation,
    ) -> None:
        if method_name == "BeginAuthentication":
            arguments = parameters.unpack()
            error = self._begin_authentication(*arguments, invocation=invocation)
            if error:
                invocation.return_dbus_error(
                    "org.freedesktop.PolicyKit1.Error.Failed", error
                )
            # Success is deferred: return once authentication completes.
        elif method_name == "CancelAuthentication":
            (cookie,) = parameters.unpack()
            self._cancel_cookie(cookie)
            invocation.return_value(None)
        else:
            invocation.return_dbus_error(
                "org.freedesktop.DBus.Error.UnknownMethod",
                f"Unknown method {method_name}",
            )

    def _begin_authentication(
        self,
        action_id: str,
        message: str,
        icon_name: str,
        details: dict,
        cookie: str,
        raw_identities,
        invocation: object | None = None,
    ) -> str | None:
        identities = parse_identities(raw_identities)
        selected = preferred_identity(identities)
        if selected is None:
            logger.warning("[Polkit] Request has no usable unix-user identity")
            return "No supported identity in the authentication request."

        details = {str(key): str(value) for key, value in (details or {}).items()}
        request = PolkitRequest(
            cookie=cookie,
            action_id=action_id,
            message=details.get("polkit.message") or message,
            icon_name=details.get("polkit.icon_name") or icon_name,
            details=details,
            identities=identities,
            selected=selected,
            invocation=invocation,
        )
        self._requests.append(request)
        if self._current is None:
            self._advance()
        return None

    # ── request queue ────────────────────────────────────────

    def _advance(self) -> None:
        self._current = None
        while self._requests:
            candidate = self._requests.pop(0)
            if candidate.identities:
                self._current = candidate
                break

        if self._current is None:
            self.emit("request_finished")
        else:
            self.emit("request_started")

    def _on_attempt_done(
        self,
        generation: int,
        session: PolkitHelperSession,
        result,
    ) -> bool:
        if generation != self._generation or session is not self._session:
            return False

        self._session = None
        self._worker = None
        request = self._current
        if request is None:
            return False

        if result.success:
            invocation = request.invocation
            self._advance()
            if invocation is not None:
                invocation.return_value(None)
            return False

        request.failures += 1
        request.error = result.message or "Authentication failed."
        self.emit("request_failed", request.error)
        return False

    def _cancel_cookie(self, cookie: str) -> None:
        self._requests = [item for item in self._requests if item.cookie != cookie]
        if self._current is not None and self._current.cookie == cookie:
            self._cancel_current()

    def _cancel_current(self) -> None:
        if self._current is None:
            return
        self._generation += 1
        invocation = self._current.invocation
        session = self._session
        self._session = None
        self._worker = None
        if session is not None:
            session.cancel()
        self._advance()
        if invocation is not None:
            invocation.return_value(None)
