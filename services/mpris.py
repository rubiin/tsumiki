# Standard library imports
import fnmatch

import gi

# Fabric imports
from fabric.core.service import Property, Service, Signal
from fabric.utils import GLib, bulk_connect, logger

from utils.change_cache import ChangeCache
from utils.exceptions import PlayerctlImportError
from utils.functions import safe_disconnect

try:
    gi.require_version("Playerctl", "2.0")
    from gi.repository import Gio, Playerctl
except ValueError as err:
    raise PlayerctlImportError() from err


def _player_has_owner(player: Playerctl.Player) -> bool:
    """Whether the player's MPRIS name still has an owner on the bus.

    libplayerctl aborts the process when reading ``metadata`` from a player
    whose name vanished and has no cached Metadata property, so every read
    through that getter must check ownership first.
    """
    try:
        instance = player.get_property("player-instance")
        source = player.get_property("source")
    except Exception:
        return False
    if not instance:
        return False
    bus_type = (
        Gio.BusType.SYSTEM
        if source == Playerctl.Source.DBUS_SYSTEM
        else Gio.BusType.SESSION
    )
    try:
        connection = Gio.bus_get_sync(bus_type, None)
        bus_name = f"org.mpris.MediaPlayer2.{instance}"
        result = connection.call_sync(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "NameHasOwner",
            GLib.Variant("(s)", (bus_name,)),
            GLib.VariantType("(b)"),
            Gio.DBusCallFlags.NONE,
            -1,
            None,
        )
        return bool(result.unpack()[0])
    except Exception:
        return False


_PLAYBACK_STATUS_MAP = {
    Playerctl.PlaybackStatus.PAUSED: "paused",
    Playerctl.PlaybackStatus.PLAYING: "playing",
    Playerctl.PlaybackStatus.STOPPED: "stopped",
}
_LOOP_STATUS_MAP = {
    Playerctl.LoopStatus.NONE: "none",
    Playerctl.LoopStatus.TRACK: "track",
    Playerctl.LoopStatus.PLAYLIST: "playlist",
}
_LOOP_STATUS_REVERSE_MAP = {
    "none": Playerctl.LoopStatus.NONE,
    "track": Playerctl.LoopStatus.TRACK,
    "playlist": Playerctl.LoopStatus.PLAYLIST,
}
_METADATA_PROPS = (
    "metadata",
    "title",
    "artist",
    "arturl",
    "length",
)
_CAPABILITY_PROPS = (
    "can-seek",
    "can-pause",
    "can-shuffle",
    "can-go-next",
    "can-go-previous",
)


class MprisPlayer(Service):
    """A service to manage a mpris player."""

    @Signal
    def exit(self, value: bool) -> bool: ...

    @Signal
    def changed(self) -> None: ...

    def __init__(
        self,
        player: Playerctl.Player,
        **kwargs,
    ):
        self._signal_connectors: dict = {}
        self._player: Playerctl.Player = player
        super().__init__(**kwargs)
        for sn in ["playback-status", "loop-status", "shuffle"]:
            self._signal_connectors[sn] = self._player.connect(
                sn,
                lambda *args, sn=sn: self.notifier(sn, args),
            )

        self._signal_connectors["exit"] = self._player.connect(
            "exit",
            self.on_player_exit,
        )
        self._signal_connectors["metadata"] = self._player.connect(
            "metadata",
            lambda *_: self.update_status(),
        )
        self._changes = ChangeCache()
        GLib.idle_add(self.update_status_once)

    def update_status(self):
        if self._player is None:
            return
        # One idle hop per event: players re-emit metadata ~1x/s while playing,
        # so a callback per property turned one track change into ten wakeups.
        GLib.idle_add(self._flush_metadata, priority=GLib.PRIORITY_DEFAULT_IDLE)

    def _player_alive(self) -> bool:
        return self._player is not None and _player_has_owner(self._player)

    def _flush_metadata(self):
        """Notify only the properties that actually changed, then emit once.

        ``changed`` is emitted per event rather than per property: consumers
        already rebuild from every property on that one signal.
        """
        if not self._player_alive():
            return False

        for prop in (*_METADATA_PROPS, *_CAPABILITY_PROPS):
            value = self.get_property(prop)
            if value is None:
                continue
            self._changes.apply(prop, value, self._notifier_for(prop))
        self.emit("changed")
        return False

    def _notifier_for(self, prop: str):
        """A notifier that discards the value, since notify() takes the name."""
        return lambda _value: self.notify(prop)

    def _notify_all(self):
        if self._player is None:
            return False
        for prop in self.list_properties():  # type: ignore
            self.notify(prop.name)
        self.emit("changed")
        return False

    def update_status_once(self):
        if self._player is None:
            return False
        # schedule a single notifier pass on the main loop

        GLib.idle_add(self._notify_all, priority=GLib.PRIORITY_DEFAULT_IDLE)
        return False

    def _notify_and_emit(self, name):
        if self._player is None:
            return False
        self.notify(name)
        self.emit("changed")
        return False

    def notifier(self, name: str, args=None):
        GLib.idle_add(self._notify_and_emit, name, priority=GLib.PRIORITY_DEFAULT_IDLE)

    def on_player_exit(self, player):
        for id in list(self._signal_connectors.values()):
            safe_disconnect(self._player, id)
        del self._signal_connectors
        self._player = None
        GLib.idle_add(lambda: (self.emit("exit", True), False))

    def toggle_shuffle(self, *_):
        if self.can_shuffle:
            # schedule the shuffle toggle in the GLib idle loop
            GLib.idle_add(lambda: (setattr(self, "shuffle", not self.shuffle), False))
        # else do nothing

    def play_pause(self, *_):
        if self._player is None:
            return
        if self.can_pause:
            GLib.idle_add(lambda: (self._player.play_pause(), False))

    def next(self, *_):
        if self._player is None:
            return
        if self.can_go_next:
            GLib.idle_add(lambda: (self._player.next(), False))

    def previous(self, *_):
        if self._player is None:
            return
        if self.can_go_previous:
            GLib.idle_add(lambda: (self._player.previous(), False))

    # Properties
    @Property(str, "readable")
    def player_name(self) -> str:
        return self._player.get_property("player-name")  # type: ignore

    @Property(int, "read-write", default_value=0)
    def position(self) -> int:
        if self._player is None:
            return 0
        return self._player.get_property("position")  # type: ignore

    @position.setter
    def position(self, new_pos: int):
        if self._player is None:
            return
        self._player.set_position(new_pos)

    @Property(object, "readable")
    def metadata(self) -> dict:
        if not self._player_alive():
            return {}
        metadata = self._player.get_property("metadata")  # type: ignore
        if metadata is None:
            return {}
        try:
            return dict(metadata)
        except Exception:
            return {}

    @Property(str or None, "readable")
    def arturl(self) -> str | None:
        if self._player is None:
            return None
        if "mpris:artUrl" in self.metadata:  # type: ignore
            return self.metadata["mpris:artUrl"]  # type: ignore
        return None

    @Property(str or None, "readable")
    def length(self) -> str | None:
        if self._player is None:
            return None
        if "mpris:length" in self.metadata:  # type: ignore
            return self.metadata["mpris:length"]  # type: ignore
        return None

    @Property(str, "readable")
    def artist(self) -> str:
        if not self._player_alive():
            return ""
        artist = self._player.get_artist()  # type: ignore
        if isinstance(artist, (list, tuple)):
            return ", ".join(artist)
        return artist or ""

    @Property(str, "readable")
    def album(self) -> str:
        if not self._player_alive():
            return ""
        return self._player.get_album() or ""  # type: ignore

    @Property(str, "readable")
    def title(self):
        if not self._player_alive():
            return ""
        return self._player.get_title() or ""

    @Property(bool, "read-write", default_value=False)
    def shuffle(self) -> bool:
        if self._player is None:
            return False
        return self._player.get_property("shuffle")  # type: ignore

    @shuffle.setter
    def shuffle(self, do_shuffle: bool):
        if self._player is None:
            return None
        self.notifier("shuffle")
        return self._player.set_shuffle(do_shuffle)

    @Property(str, "readable")
    def playback_status(self) -> str:
        if self._player is None:
            return "unknown"
        return _PLAYBACK_STATUS_MAP.get(
            self._player.get_property("playback_status"), "unknown"
        )  # type: ignore

    @Property(str, "read-write")
    def loop_status(self) -> str:
        if self._player is None:
            return "unknown"
        return _LOOP_STATUS_MAP.get(self._player.get_property("loop_status"), "unknown")  # type: ignore

    @loop_status.setter
    def loop_status(self, status: str):
        if self._player is None:
            return
        loop_status = _LOOP_STATUS_REVERSE_MAP.get(status)
        self._player.set_loop_status(loop_status) if loop_status else None

    @Property(bool, "readable", default_value=False)
    def can_go_next(self) -> bool:
        if self._player is None:
            return False
        return self._player.get_property("can_go_next")  # type: ignore

    @Property(bool, "readable", default_value=False)
    def can_go_previous(self) -> bool:
        if self._player is None:
            return False
        return self._player.get_property("can_go_previous")  # type: ignore

    @Property(bool, "readable", default_value=False)
    def can_seek(self) -> bool:
        if self._player is None:
            return False
        return self._player.get_property("can_seek")  # type: ignore

    @Property(bool, "readable", default_value=False)
    def can_pause(self) -> bool:
        if self._player is None:
            return False
        return self._player.get_property("can_pause")  # type: ignore

    @Property(bool, "readable", default_value=False)
    def can_shuffle(self) -> bool:
        if self._player is None:
            return False
        try:
            self._player.get_property("shuffle")
            return True
        except Exception:
            return False

    @Property(bool, "readable", default_value=False)
    def can_loop(self) -> bool:
        if self._player is None:
            return False
        try:
            self._player.get_property("loop_status")
            return True
        except Exception:
            return False


class MprisPlayerManager(Service):
    """A service to manage mpris players."""

    @Signal
    def player_appeared(self, player: Playerctl.Player) -> Playerctl.Player: ...

    @Signal
    def player_vanished(self, player_name: str) -> str: ...

    def __init__(
        self,
        **kwargs,
    ):
        self._manager = Playerctl.PlayerManager.new()
        self._priority: list[str] = []
        bulk_connect(
            self._manager,
            {
                "name-appeared": self.on_name_appeared,
                "name-vanished": self.on_name_vanished,
            },
        )
        self.add_players()
        super().__init__(**kwargs)

    def set_priority(self, patterns: list[str]):
        """Set the player priority order (glob patterns, first match wins)."""
        self._priority = list(patterns)

    def _player_name(self, player) -> str:
        return player.get_property("player-name") or ""

    def best_player(self, ignore: list[str] | None = None) -> Playerctl.Player | None:
        """Return the highest-priority visible player.

        Patterns in ``_priority`` are matched in order against each player's
        bus name; the first hit wins. Players in ``ignore`` are skipped, and
        anything left over falls back to the first non-ignored player.
        """
        ignore = ignore or []
        players = self.players
        for pattern in self._priority:
            for player in players:
                name = self._player_name(player)
                if name in ignore:
                    continue
                if fnmatch.fnmatchcase(name, pattern):
                    return player
        for player in players:
            name = self._player_name(player)
            if name not in ignore:
                return player
        return None

    def on_name_appeared(self, manager, player_name: Playerctl.PlayerName):
        logger.debug(f"[MprisPlayer] {player_name.name} appeared")
        new_player = Playerctl.Player.new_from_name(player_name)
        manager.manage_player(new_player)
        self.emit("player-appeared", new_player)  # type: ignore

    def on_name_vanished(self, manager, player_name: Playerctl.PlayerName):
        logger.debug(f"[MprisPlayer] {player_name.name} vanished")
        self.emit("player-vanished", player_name.name)  # type: ignore

    def add_players(self):
        for player in self._manager.get_property("player-names"):  # type: ignore
            self._manager.manage_player(Playerctl.Player.new_from_name(player))  # type: ignore

    @Property(object, "readable")
    def players(self):
        return self._manager.get_property("players")  # type: ignore
