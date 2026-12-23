import contextlib
from typing import Any, Literal

import gi
from fabric.core.service import Property, Service, Signal
from fabric.utils import Gio, GLib, bulk_connect, logger, time

from utils import process
from utils.constants import NETWORK_RECENCY_THRESHOLD_SECONDS
from utils.decorators import replace_timeout
from utils.exceptions import NetworkManagerNotFoundError

from .base import SingletonService

try:
    gi.require_version("NM", "1.0")
    from gi.repository import NM
except ValueError as err:
    raise NetworkManagerNotFoundError() from err

_WIFI_STRENGTH_MAP = {
    80: "network-wireless-signal-excellent-symbolic",
    60: "network-wireless-signal-good-symbolic",
    40: "network-wireless-signal-ok-symbolic",
    20: "network-wireless-signal-weak-symbolic",
    0: "network-wireless-signal-none-symbolic",
}
_ACTIVE_CONN_STATE_MAP = {
    NM.ActiveConnectionState.ACTIVATED: "activated",
    NM.ActiveConnectionState.ACTIVATING: "activating",
    NM.ActiveConnectionState.DEACTIVATING: "deactivating",
    NM.ActiveConnectionState.DEACTIVATED: "deactivated",
}
_DEVICE_STATE_MAP = {
    NM.DeviceState.UNMANAGED: "unmanaged",
    NM.DeviceState.UNAVAILABLE: "unavailable",
    NM.DeviceState.DISCONNECTED: "disconnected",
    NM.DeviceState.PREPARE: "prepare",
    NM.DeviceState.CONFIG: "config",
    NM.DeviceState.NEED_AUTH: "need_auth",
    NM.DeviceState.IP_CONFIG: "ip_config",
    NM.DeviceState.IP_CHECK: "ip_check",
    NM.DeviceState.SECONDARIES: "secondaries",
    NM.DeviceState.ACTIVATED: "activated",
    NM.DeviceState.DEACTIVATING: "deactivating",
    NM.DeviceState.FAILED: "failed",
}

# A scan announces every visible AP at once, and each rebuild re-reads all of
# them, so a burst of signals is collapsed into one pass.
_AP_UPDATE_COALESCE_MS = 250


class Wifi(Service):
    """A service to manage wifi devices"""

    @Signal
    def changed(self) -> None: ...

    @Signal
    def enabled(self) -> bool: ...

    @Signal
    def scanning(self, is_scanning: bool) -> None: ...

    def __init__(self, client: NM.Client, device: NM.DeviceWifi, **kwargs):
        self._client: NM.Client = client
        self._device: NM.DeviceWifi = device
        self._ap: NM.AccessPoint | None = None
        self._ap_signal: int | None = None
        self._ap_update_timer: int | None = None
        super().__init__(**kwargs)

        self._client.connect(
            "notify::wireless-enabled",
            lambda *_: self.notifier("enabled"),
        )
        if self._device:
            # access-point-added stays: a network joining a background scan
            # announces nothing else, and the submenu only ever re-reads the list.
            bulk_connect(
                self._device,
                {
                    "notify::active-access-point": self._activate_ap,
                    "access-point-added": self._queue_ap_update,
                    "access-point-removed": self._queue_ap_update,
                    "state-changed": self._queue_ap_update,
                },
            )
            self._activate_ap()

    def _queue_ap_update(self, *_):
        """Arm the single pending rebuild, replacing any earlier one."""
        replace_timeout(
            self, "_ap_update_timer", _AP_UPDATE_COALESCE_MS, self._flush_ap_update
        )

    def _flush_ap_update(self):
        # Cleared first so a signal raised during the rebuild arms a new timer.
        self._ap_update_timer = None
        self.ap_update()
        return False

    def ap_update(self, *_):
        self.emit("changed")
        for sn in [
            "enabled",
            "internet",
            "strength",
            "frequency",
            "access-points",
            "ssid",
            "state",
            "icon-name",
        ]:
            self.notify(sn)

    def _activate_ap(self, *_):
        previous_ap = self._ap
        if self._ap and self._ap_signal is not None:
            self._ap.disconnect(self._ap_signal)
            self._ap_signal = None

        self._ap = self._device.get_active_access_point()
        if not self._ap:
            if previous_ap is not None:
                self._queue_ap_update()
            return

        self._ap_signal = self._ap.connect(
            "notify::strength", lambda *_: self._queue_ap_update()
        )  # type: ignore

        # Roaming changes the AP while the device stays activated, so no
        # state-changed arrives; refresh the ssid/strength/active highlight here.
        if self._ap is not previous_ap:
            self._queue_ap_update()

    def toggle_wifi(self):
        self._client.wireless_set_enabled(not self._client.wireless_get_enabled())

    def scan(self):
        """Start scanning for WiFi networks and emit scanning signal"""
        if self._device:
            self.emit("scanning", True)

            def _on_scan_done(device, result):
                with contextlib.suppress(GLib.Error):
                    device.request_scan_finish(result)
                self.emit("scanning", False)
                # A scan that finds nothing new emits no AP signal at all.
                self._queue_ap_update()

            self._device.request_scan_async(None, _on_scan_done)

    @staticmethod
    def _ap_ssid(ap: NM.AccessPoint) -> str | None:
        ssid_data = ap.get_ssid()
        return NM.utils_ssid_to_utf8(ssid_data.get_data()) if ssid_data else None

    def is_active_ap(self, ap) -> bool:
        """Return whether *ap* is the access point the device is connected to.

        *ap* is an access-point dict from :attr:`access_points`, or a BSSID.
        SSID is a fallback because one SSID is often broadcast on several
        BSSIDs (2.4/5 GHz, mesh) and the list keeps a single entry for it.
        """
        if not self._ap:
            return False

        if isinstance(ap, str):
            active_bssid = self._ap.get_bssid()
            return bool(active_bssid) and active_bssid == ap

        active_bssid = self._ap.get_bssid()
        if active_bssid and ap.get("bssid") == active_bssid:
            return True

        active_path = self._ap.get_path()
        if active_path and ap.get("path") == active_path:
            return True

        active_ssid = self._ap_ssid(self._ap)
        return bool(active_ssid) and ap.get("ssid") == active_ssid

    def notifier(self, name: str, *_):
        self.notify(name)
        self.emit("changed")
        return

    def forget_access_point(self, ssid):
        # List saved connections, then delete the matching one.
        def _on_connections(_ok: bool, stdout: str, _err: str):
            for line in stdout.splitlines():
                connection_id = line.strip()
                if not connection_id or connection_id != ssid:
                    continue
                process.run_command_async(
                    ["nmcli", "connection", "delete", "id", connection_id],
                    self._log_nmcli,
                )
                logger.debug(
                    f"[NetworkService] Deleted saved connection: {connection_id}"
                )

        process.run_command_async(
            ["nmcli", "-g", "NAME", "connection", "show"], _on_connections
        )

    def connect_network(self, ssid: str, password: str = "", remember: bool = True):
        """Connect to a WiFi network (async; connection is a side effect)."""
        if not ssid:
            logger.exception("[NetworkService] SSID cannot be empty")
            return
        if password:
            cmd = [
                "nmcli",
                "device",
                "wifi",
                "connect",
                ssid,
                "password",
                password,
            ]
            if not remember:
                cmd.append("--temporary")
            process.run_command_async(cmd, self._log_nmcli)
        else:
            process.run_command_async(["nmcli", "con", "up", ssid], self._log_nmcli)

    def disconnect_network(self, ssid: str):
        """Disconnect from a WiFi network (async; side effect only)."""
        if not ssid:
            logger.exception("[NetworkService] SSID cannot be empty")
            return
        # A list, not a shell string: an SSID is a user-chosen name.
        process.run_command_async(["nmcli", "con", "down", ssid], self._log_nmcli)

    def _log_nmcli(self, _ok: bool, stdout: str, stderr: str):
        out = (stdout or stderr or "").strip()
        if out:
            logger.debug(f"[NetworkService] nmcli: {out}")

    @Property(bool, "read-write", default_value=False)
    def enabled(self) -> bool:  # noqa: F811
        return bool(self._client.wireless_get_enabled())

    @enabled.setter
    def enabled(self, value: bool):
        self._client.wireless_set_enabled(value)

    @Property(int, "readable")
    def strength(self):
        return self._ap.get_strength() if self._ap else -1

    @Property(str, "readable")
    def icon_name(self):
        if not self._ap:
            return "network-wireless-disabled-symbolic"

        if self.internet == "activated":
            return _WIFI_STRENGTH_MAP.get(
                min(80, 20 * round(self._ap.get_strength() / 20)),
                "network-wireless-no-route-symbolic",
            )
        if self.internet == "activating":
            return "network-wireless-acquiring-symbolic"

        return "network-wireless-offline-symbolic"

    @Property(int, "readable")
    def frequency(self):
        return self._ap.get_frequency() if self._ap else -1

    @Property(str, "readable")
    def internet(self) -> str:
        active_connection = self._device.get_active_connection()
        if not active_connection:
            return "disconnected"

        return _ACTIVE_CONN_STATE_MAP.get(
            active_connection.get_state(),
            "unknown",
        )

    def make_ap_dict(self, network_data):
        ap = network_data["ap"]
        ssid = network_data["ssid"]
        strength = network_data["strength"]

        return {
            "bssid": ap.get_bssid(),
            "path": ap.get_path(),
            "last_seen": ap.get_last_seen(),
            "wpa_flags": ap.get_wpa_flags(),
            "ssid": ssid,
            "active-ap": self._ap,
            "strength": strength,
            "frequency": ap.get_frequency(),
            "icon-name": _WIFI_STRENGTH_MAP.get(
                min(80, 20 * round(strength / 20)),
                "network-wireless-no-route-symbolic",
            ),
            "secured": self._is_ap_secured(ap),
        }

    def _is_ap_secured(self, ap: NM.AccessPoint) -> bool:
        # NM security flags are non-zero for secured networks.
        return bool(ap.get_wpa_flags() or ap.get_rsn_flags() or ap.get_flags())

    @Property(object, "readable")
    def access_points(self) -> list[object]:
        points: list[NM.AccessPoint] = self._device.get_access_points()

        # Filter and deduplicate access points
        unique_networks = {}
        current_time = time.time()

        for ap in points:
            if not ap.get_ssid():
                continue

            ssid_data = ap.get_ssid().get_data()
            if not ssid_data:
                continue

            ssid = NM.utils_ssid_to_utf8(ssid_data)
            if not ssid or ssid.strip() == "":
                continue

            if ssid == "Unknown":
                continue

            strength = ap.get_strength()
            bssid = ap.get_bssid()
            last_seen = ap.get_last_seen()

            network_info = {
                "ap": ap,
                "strength": strength,
                "bssid": bssid,
                "ssid": ssid,
                "last_seen": last_seen,
                "is_recent": last_seen == 0
                or (current_time - last_seen) <= NETWORK_RECENCY_THRESHOLD_SECONDS,
            }

            # Duplicate SSIDs: keep the most recent, else the strongest.
            if ssid in unique_networks:
                existing = unique_networks[ssid]
                new_is_more_recent = (
                    network_info["is_recent"] and not existing["is_recent"]
                )
                is_stronger_with_same_recency = (
                    network_info["is_recent"] == existing["is_recent"]
                    and strength > existing["strength"]
                )
                if new_is_more_recent or is_stronger_with_same_recency:
                    unique_networks[ssid] = network_info
            else:
                unique_networks[ssid] = network_info

        sorted_networks = sorted(
            unique_networks.values(), key=lambda x: x["strength"], reverse=True
        )

        return list(map(self.make_ap_dict, sorted_networks))

    @Property(str, "readable")
    def ssid(self):
        if not self._ap:
            return "Disconnected"
        return self._ap_ssid(self._ap) or "Unknown"

    @Property(str, "readable")
    def state(self) -> str:
        return _DEVICE_STATE_MAP.get(self._device.get_state(), "unknown")


_VPN_CONNECTION_TYPES = frozenset({"vpn", "wireguard"})
_VPN_ACTIVE_STATES = ("activated", "activating")


class Vpn(Service):
    """A service to manage NetworkManager VPN and WireGuard connections."""

    @Signal
    def changed(self) -> None: ...

    def __init__(self, client: NM.Client, **kwargs):
        self._client: NM.Client = client
        self._last_uuid: str | None = None
        self._watched_active: dict[int, tuple[NM.ActiveConnection, int]] = {}
        super().__init__(**kwargs)

        bulk_connect(
            self._client,
            {
                "connection-added": self._refresh,
                "connection-removed": self._refresh,
                "notify::active-connections": self._refresh,
            },
        )
        self._refresh()

    def _track_active_connections(self):
        """Follow each active connection's state; the client list only grows."""
        current = {
            id(active): active for active in self._client.get_active_connections()
        }

        for key in list(self._watched_active):
            if key not in current:
                active, handler = self._watched_active.pop(key)
                with contextlib.suppress(Exception):
                    active.disconnect(handler)

        for key, active in current.items():
            if key not in self._watched_active:
                handler = active.connect("notify::state", self._refresh)
                self._watched_active[key] = (active, handler)

    def _refresh(self, *_):
        self._track_active_connections()
        active = next(
            (c for c in self._connection_entries() if c["state"] in _VPN_ACTIVE_STATES),
            None,
        )
        if active:
            self._last_uuid = active["uuid"]

        for name in ("connections", "active", "active-name"):
            self.notify(name)
        self.emit("changed")

    def _active_states(self) -> dict[str, str]:
        """Map connection uuid -> state for every active connection."""
        states: dict[str, str] = {}
        for active in self._client.get_active_connections():
            connection = active.get_connection()
            if connection is None:
                continue
            states[connection.get_uuid()] = _ACTIVE_CONN_STATE_MAP.get(
                active.get_state(), "unknown"
            )
        return states

    def _connection_entries(self) -> list[dict]:
        active = self._active_states()
        entries = []
        for connection in self._client.get_connections():
            kind = connection.get_connection_type()
            if kind not in _VPN_CONNECTION_TYPES:
                continue
            uuid = connection.get_uuid()
            entries.append(
                {
                    "uuid": uuid,
                    "name": connection.get_id() or uuid,
                    "kind": kind,
                    "state": active.get(uuid, "disconnected"),
                }
            )
        return sorted(entries, key=lambda entry: entry["name"].lower())

    def activate(self, uuid: str):
        """Bring up the VPN profile *uuid* (async; state arrives via signals)."""
        connection = next(
            (
                c
                for c in self._client.get_connections()
                if c.get_uuid() == uuid
                and c.get_connection_type() in _VPN_CONNECTION_TYPES
            ),
            None,
        )
        if connection is None:
            logger.warning(f"[VPN] No VPN profile with uuid {uuid}")
            return

        self._last_uuid = uuid
        self._client.activate_connection_async(
            connection, None, None, None, self._on_activate_done
        )

    def deactivate(self, uuid: str | None = None):
        """Tear down the active VPN, or only the one matching *uuid*."""
        for active in self._client.get_active_connections():
            connection = active.get_connection()
            if connection is None:
                continue
            if connection.get_connection_type() not in _VPN_CONNECTION_TYPES:
                continue
            if uuid is not None and connection.get_uuid() != uuid:
                continue
            self._client.deactivate_connection_async(
                active, None, self._on_deactivate_done
            )

    def toggle(self):
        """Deactivate the active VPN, else connect the last-used/first profile."""
        entries = self._connection_entries()
        active = next(
            (entry for entry in entries if entry["state"] in _VPN_ACTIVE_STATES),
            None,
        )
        if active is not None:
            self.deactivate(active["uuid"])
            return

        uuids = {entry["uuid"] for entry in entries}
        target = self._last_uuid if self._last_uuid in uuids else None
        if target is None and entries:
            target = entries[0]["uuid"]
        if target is not None:
            self.activate(target)

    def _on_activate_done(self, client: NM.Client, result, *_):
        try:
            client.activate_connection_finish(result)
        except Exception as e:
            logger.warning(f"[VPN] Activation failed: {e}")

    def _on_deactivate_done(self, client: NM.Client, result, *_):
        try:
            client.deactivate_connection_finish(result)
        except Exception as e:
            logger.warning(f"[VPN] Deactivation failed: {e}")

    @Property(object, "readable")
    def connections(self) -> list[dict]:
        return self._connection_entries()

    @Property(bool, "readable", default_value=False)
    def active(self) -> bool:
        return any(
            entry["state"] in _VPN_ACTIVE_STATES for entry in self._connection_entries()
        )

    @Property(str, "readable")
    def active_name(self) -> str:
        for entry in self._connection_entries():
            if entry["state"] in _VPN_ACTIVE_STATES:
                return entry["name"]
        return ""


class Ethernet(Service):
    """A service to manage ethernet devices"""

    @Signal
    def changed(self) -> None: ...

    @Signal
    def enabled(self) -> bool: ...

    @Property(int, "readable")
    def speed(self) -> int:
        return self._device.get_speed()

    @Property(str, "readable")
    def internet(self) -> str:
        active_connection = self._device.get_active_connection()
        if not active_connection:
            return "disconnected"

        return _ACTIVE_CONN_STATE_MAP.get(
            active_connection.get_state(),
            "disconnected",
        )

    @Property(str, "readable")
    def icon_name(self) -> str:
        network = self.internet
        if network == "activated":
            return "network-wired-symbolic"

        if network == "activating":
            return "network-wired-acquiring-symbolic"

        if self._device.get_connectivity != NM.ConnectivityState.FULL:
            return "network-wired-no-route-symbolic"

        return "network-wired-disconnected-symbolic"

    def __init__(self, client: NM.Client, device: NM.DeviceEthernet, **kwargs) -> None:
        super().__init__(**kwargs)
        self._client: NM.Client = client
        self._device: NM.DeviceEthernet = device

        for names in (
            "active-connection",
            "icon-name",
            "internet",
            "speed",
            "state",
        ):
            self._device.connect(f"notify::{names}", self._on_device_notify, names)

    def _on_device_notify(self, _device, _param_spec, prop_name: str):
        self.notifier(prop_name)

    def notifier(self, names):
        self.notify(names)
        self.emit("changed")


class NetworkService(SingletonService):
    """A service to manage network devices"""

    @Signal
    def device_ready(self) -> None: ...

    def __init__(self, **kwargs):
        self._client: NM.Client | None = None
        self.wifi_device: Wifi | None = None
        self.ethernet_device: Ethernet | None = None
        self.vpn: Vpn | None = None
        self._last_primary_device: Literal["wifi", "wired"] | None = None
        super().__init__(**kwargs)
        NM.Client.new_async(
            cancellable=None,
            callback=self._init_network_client,
            **kwargs,
        )

    def _init_network_client(self, client: NM.Client, task: Gio.Task, **kwargs):
        self._client = client

        for signal_name in (
            "notify::primary-connection",
            "notify::connectivity",
            "notify::wireless-enabled",
        ):
            self._client.connect(signal_name, self._on_client_state_changed)

        wifi_device: NM.DeviceWifi | None = self._get_device(NM.DeviceType.WIFI)  # type: ignore
        ethernet_device: NM.DeviceEthernet | None = self._get_device(
            NM.DeviceType.ETHERNET
        )

        if wifi_device:
            self.wifi_device = Wifi(self._client, wifi_device)
            self.emit("device-ready")

        if ethernet_device:
            self.ethernet_device = Ethernet(client=self._client, device=ethernet_device)
            self.emit("device-ready")

        # VPN profiles live on the client, not on a device, and must exist even
        # on machines with no wifi/ethernet hardware.
        self.vpn = Vpn(self._client)
        self.emit("device-ready")

        self._notify_primary_device_changed(force=True)

    def _on_client_state_changed(self, *_):
        self._notify_primary_device_changed()

    def _notify_primary_device_changed(self, force: bool = False):
        current_primary_device = self._get_primary_device()
        if not force and current_primary_device == self._last_primary_device:
            return

        self._last_primary_device = current_primary_device
        self.notify("primary-device")
        # Keep existing refresh contract used by quick settings consumers.
        self.emit("device-ready")

    def _get_device(self, device_type) -> Any:
        devices: list[NM.Device] = self._client.get_devices()  # type: ignore
        return next(
            (x for x in devices if x.get_device_type() == device_type),
            None,
        )

    def _get_primary_device(self) -> Literal["wifi", "wired"] | None:
        if not self._client:
            return None

        if self._client.get_primary_connection() is None:
            return "wifi"
        return (
            "wifi"
            if "wireless"
            in str(self._client.get_primary_connection().get_connection_type())
            else "wired"
            if "ethernet"
            in str(self._client.get_primary_connection().get_connection_type())
            else None
        )

    @Property(str, "readable")
    def primary_device(self) -> Literal["wifi", "wired"] | None:
        return self._get_primary_device()
