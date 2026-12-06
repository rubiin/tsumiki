"""Tests for the VPN service's profile listing and activation logic."""

import unittest
from unittest import mock

try:
    import gi

    gi.require_version("NM", "1.0")
    from gi.repository import NM

    from services.network import Vpn

    HAS_NM = True
except (ImportError, ValueError):  # NetworkManager bindings unavailable
    HAS_NM = False


class _FakeGObject:
    """Duck-typed stand-in for NM.Client / NM.ActiveConnection."""

    def __init__(self):
        self.handlers: dict[str, list] = {}
        self._handlers_by_id: dict[int, tuple[str, object]] = {}
        self._next_handler_id = 0

    def connect(self, signal, callback):
        self._next_handler_id += 1
        self.handlers.setdefault(signal, []).append(callback)
        self._handlers_by_id[self._next_handler_id] = (signal, callback)
        return self._next_handler_id

    def disconnect(self, handler_id):
        signal, callback = self._handlers_by_id.pop(handler_id, (None, None))
        if callback is not None and callback in self.handlers.get(signal, []):
            self.handlers[signal].remove(callback)

    def fire(self, signal, *args):
        for callback in list(self.handlers.get(signal, [])):
            callback(self, *args)


class _FakeConnection:
    def __init__(self, uuid: str, name: str, kind: str):
        self._uuid = uuid
        self._name = name
        self._kind = kind

    def get_uuid(self) -> str:
        return self._uuid

    def get_id(self) -> str:
        return self._name

    def get_connection_type(self) -> str:
        return self._kind


class _FakeActive(_FakeGObject):
    def __init__(
        self,
        connection: _FakeConnection,
        state=NM.ActiveConnectionState.ACTIVATED,
    ):
        super().__init__()
        self._connection = connection
        self._state = state

    def get_connection(self):
        return self._connection

    def get_state(self):
        return self._state


class _FakeClient(_FakeGObject):
    def __init__(self, connections=(), active=()):
        super().__init__()
        self.connections = list(connections)
        self.active = list(active)
        self.activated: list = []
        self.deactivated: list = []

    def get_connections(self):
        return self.connections

    def get_active_connections(self):
        return self.active

    def activate_connection_async(self, connection, device, specific, cancellable, cb):
        self.activated.append(connection)

    def activate_connection_finish(self, _result):
        return None

    def deactivate_connection_async(self, active, cancellable, cb):
        self.deactivated.append(active)

    def deactivate_connection_finish(self, _result):
        return None


@unittest.skipUnless(HAS_NM, "NetworkManager bindings unavailable")
class VpnServiceTest(unittest.TestCase):
    """Profile listing, active state and toggle behaviour."""

    def setUp(self):
        self.office = _FakeConnection("uuid-office", "Office", "vpn")
        self.home = _FakeConnection("uuid-home", "Home WG", "wireguard")
        self.wifi = _FakeConnection("uuid-wifi", "Home Wi-Fi", "802-11-wireless")

    def _make(self, connections=None, active=None):
        return Vpn(_FakeClient(connections or (), active or ()))

    def test_only_vpn_and_wireguard_profiles_are_listed(self):
        vpn = self._make([self.office, self.home, self.wifi])

        entries = vpn.connections

        self.assertEqual(["Home WG", "Office"], [e["name"] for e in entries])
        self.assertEqual({"vpn", "wireguard"}, {e["kind"] for e in entries})

    def test_active_profile_is_flagged_and_named(self):
        vpn = self._make(
            [self.office, self.home],
            [_FakeActive(self.home)],
        )

        states = {e["uuid"]: e["state"] for e in vpn.connections}

        self.assertEqual("activated", states["uuid-home"])
        self.assertEqual("disconnected", states["uuid-office"])
        self.assertTrue(vpn.active)
        self.assertEqual("Home WG", vpn.active_name)

    def test_no_profiles_means_inactive(self):
        vpn = self._make()

        self.assertFalse(vpn.active)
        self.assertEqual("", vpn.active_name)

    def test_toggle_connects_the_first_profile_when_inactive(self):
        client = _FakeClient([self.office])
        vpn = Vpn(client)

        vpn.toggle()

        self.assertEqual([self.office], client.activated)
        self.assertEqual([], client.deactivated)

    def test_toggle_remembers_the_last_used_profile(self):
        client = _FakeClient([self.office, self.home])
        vpn = Vpn(client)

        vpn.activate("uuid-home")
        client.active = [_FakeActive(self.home)]
        vpn._refresh()
        client.active = []
        vpn._refresh()
        client.activated.clear()

        vpn.toggle()

        self.assertEqual([self.home], client.activated)

    def test_toggle_disconnects_the_active_profile(self):
        client = _FakeClient([self.office], [_FakeActive(self.office)])
        vpn = Vpn(client)

        vpn.toggle()

        self.assertEqual([], client.activated)
        self.assertEqual([client.active[0]], client.deactivated)

    def test_activate_ignores_unknown_and_non_vpn_uuids(self):
        client = _FakeClient([self.office, self.wifi])
        vpn = Vpn(client)

        with mock.patch("services.network.logger") as logger:
            vpn.activate("uuid-missing")
            vpn.activate("uuid-wifi")

        self.assertEqual([], client.activated)
        self.assertEqual(2, logger.warning.call_count)

    def test_active_state_change_emits_changed(self):
        active = _FakeActive(self.office, NM.ActiveConnectionState.ACTIVATING)
        client = _FakeClient([self.office], [active])
        vpn = Vpn(client)
        changes = []
        vpn.connect("changed", lambda *_: changes.append(True))

        active._state = NM.ActiveConnectionState.ACTIVATED
        active.fire("notify::state")

        self.assertEqual(1, len(changes))
        self.assertTrue(vpn.active)

    def test_removed_active_connection_is_unwatched(self):
        active = _FakeActive(self.office)
        client = _FakeClient([self.office], [active])
        vpn = Vpn(client)

        client.active = []
        vpn._refresh()

        self.assertEqual({}, vpn._watched_active)


if __name__ == "__main__":
    unittest.main()
