import contextlib
import hashlib
import json
import os
import socket
import tempfile

from fabric.core.service import Signal
from fabric.utils import GLib, logger

from services.base import SingletonService
from utils.constants import AMBIENT_SOUNDS_FILE, ASSETS_DIR
from utils.functions import (
    find_executable,
    get_defaults,
    send_notification,
    write_json_file,
)
from utils.process import STDERR_SILENCE, spawn, terminate

# Material Design Icons, matching the plugin's icon set. Escapes keep the
# source ASCII while the font renders the glyph.
BUNDLED_SOUNDS = (
    {"name": "rain", "icon": "\U000f0e0a"},
    {"name": "storm", "icon": "\U000f0593"},
    {"name": "wind", "icon": "\U000f059d"},
    {"name": "waves", "icon": "\U000f078d"},
    {"name": "stream", "icon": "\U000f185a"},
    {"name": "birds", "icon": "\U000f15c6"},
    {"name": "forest", "icon": "\U000f1897"},
    {"name": "summer-night", "icon": "\U000f0f65"},
    {"name": "fireplace", "icon": "\U000f0e2e"},
    {"name": "coffee-shop", "icon": "\U000f06ca"},
    {"name": "city", "icon": "\U000f0a36"},
    {"name": "train", "icon": "\U000f052c"},
    {"name": "boat", "icon": "\U000f0ec8"},
    {"name": "guitar", "icon": "\U000f0771"},
    {"name": "warm-piano", "icon": "\U000f067d"},
    {"name": "ambient-music", "icon": "\U000f0025"},
    {"name": "lofi-beats", "icon": "\U000f02cb"},
    {"name": "fan", "icon": "\U000f0210"},
    {"name": "airplane", "icon": "\U000f001d"},
    {"name": "laundry-room", "icon": "\U000f072a"},
    {"name": "white-noise", "icon": "\U000f15ff"},
    {"name": "pink-noise", "icon": "\U000f15fc"},
    {"name": "brown-noise", "icon": "\U000f15fe"},
    {"name": "green-noise", "icon": "\U000f15fd"},
)

SOUND_ALIASES = {"acoustic-guitar": "guitar"}

SLEEP_PRESETS = (15, 30, 45, 60, 90, 120)

WHEN_DONE_AUDIO = (("stopAll", "Stop"), ("mute", "Mute"))
WHEN_DONE_SYSTEM = (("lock", "Lock"), ("suspend", "Suspend"), ("powerOff", "Power"))
WHEN_DONE_VALUES = tuple(value for value, _ in WHEN_DONE_AUDIO + WHEN_DONE_SYSTEM)

DEFAULT_PRESET = {
    "name": "Relaxing Rain",
    "sounds": ["rain", "birds", "wind"],
    "volume": 75,
}

STATE_VERSION = 1


def _clamp_int(value, fallback: int, minimum: int = 0, maximum: int = 100) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return fallback
    return max(minimum, min(maximum, number))


def _clean_sounds(value) -> list[str]:
    if not isinstance(value, list):
        return []
    names = []
    for entry in value:
        if not isinstance(entry, str):
            continue
        name = SOUND_ALIASES.get(entry, entry)
        if name in _SOUND_NAMES and name not in names:
            names.append(name)
    return names


def _clean_preset(entry, default_volume: int) -> dict | None:
    if not isinstance(entry, dict):
        return None
    name = entry.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    return {
        "name": name.strip(),
        "sounds": _clean_sounds(entry.get("sounds")),
        "volume": _clamp_int(entry.get("volume"), default_volume),
    }


_SOUND_NAMES = tuple(sound["name"] for sound in BUNDLED_SOUNDS)
_SOUND_ICONS = {sound["name"]: sound["icon"] for sound in BUNDLED_SOUNDS}


def _label(name: str) -> str:
    return name.replace("-", " ")


def sound_label(name: str) -> str:
    """Human-readable title for a sound id."""
    return _label(name)


def sound_icon(name: str) -> str:
    """Bundled icon glyph for a sound id."""
    return _SOUND_ICONS.get(name, "\U000f0387")


def sound_path(name: str) -> str:
    """Absolute path of the bundled ``.ogg`` for *name*."""
    return os.path.join(ASSETS_DIR, "ambient_sounds", f"{name}.ogg")


def _service_options() -> dict:
    """Widget options with the user's ``config.toml`` values winning."""
    from utils.config import tsumiki_config

    options = dict(get_defaults("widgets.ambient_sounds", {}))
    options.update(tsumiki_config.get("widgets", {}).get("ambient_sounds", {}))
    return options


def _ipc_socket(sound: str) -> str:
    digest = hashlib.sha1(sound.encode("utf-8")).hexdigest()[:12]
    name = f"tsumiki-ambient-{os.getpid()}-{digest}.sock"
    return os.path.join(tempfile.gettempdir(), name)


class AmbientSoundsStore:
    """Load, mutate and persist the ambient sounds JSON file."""

    def __init__(self, path: str | None = None, default_volume: int = 100):
        self.path = path or AMBIENT_SOUNDS_FILE
        self.default_volume = _clamp_int(default_volume, 100)
        self.master_volume = self.default_volume
        self.is_muted = False
        self.selected_preset = ""
        self.presets: list[dict] = []
        self.sound_volumes: dict[str, int] = {}
        self.when_done_actions: list[str] = ["stopAll"]
        self.load()

    def load(self) -> None:
        data = None
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            data = None
        if not isinstance(data, dict):
            data = {}

        self.master_volume = _clamp_int(data.get("masterVolume"), self.default_volume)
        self.is_muted = bool(data.get("isMuted", False))
        self.selected_preset = str(data.get("selectedPreset") or "")

        presets = []
        for entry in data.get("presets") or []:
            preset = _clean_preset(entry, self.default_volume)
            if (
                preset
                and preset["sounds"]
                and preset["name"].lower() not in {p["name"].lower() for p in presets}
            ):
                presets.append(preset)
        if not presets:
            presets = [dict(DEFAULT_PRESET)]
        self.presets = presets
        if not self.find_preset(self.selected_preset):
            self.selected_preset = presets[0]["name"]

        volumes = {}
        raw_volumes = data.get("soundVolumes")
        if isinstance(raw_volumes, dict):
            for name, volume in raw_volumes.items():
                if isinstance(name, str) and name in _SOUND_NAMES:
                    volumes[name] = _clamp_int(volume, self.default_volume)
        self.sound_volumes = volumes

        actions = [
            action
            for action in data.get("whenDoneActions") or []
            if action in WHEN_DONE_VALUES
        ]
        self.when_done_actions = actions or ["stopAll"]

    def to_dict(self) -> dict:
        return {
            "version": STATE_VERSION,
            "masterVolume": self.master_volume,
            "isMuted": self.is_muted,
            "selectedPreset": self.selected_preset,
            "presets": self.presets,
            "soundVolumes": self.sound_volumes,
            "whenDoneActions": self.when_done_actions,
        }

    def save(self) -> None:
        write_json_file(self.path, self.to_dict())

    def set_master_volume(self, value: int) -> int:
        self.master_volume = _clamp_int(value, self.master_volume)
        self.save()
        return self.master_volume

    def sound_volume(self, name: str) -> int:
        return self.sound_volumes.get(name, self.default_volume)

    def set_sound_volume(self, name: str, value: int) -> int:
        self.sound_volumes[name] = _clamp_int(value, self.default_volume)
        self.save()
        return self.sound_volumes[name]

    def find_preset(self, name: str) -> dict | None:
        if not name:
            return None
        lowered = name.lower()
        for preset in self.presets:
            if preset["name"].lower() == lowered:
                return preset
        return None

    def preset_names(self) -> list[str]:
        return [preset["name"] for preset in self.presets]

    def add_preset(self, name: str, sounds: list[str], volume: int) -> bool:
        name = (name or "").strip()
        cleaned = _clean_sounds(sounds)
        if not name or self.find_preset(name) or not cleaned:
            return False
        self.presets.append(
            {
                "name": name,
                "sounds": cleaned,
                "volume": _clamp_int(volume, self.default_volume),
            }
        )
        self.save()
        return True

    def overwrite_preset(self, name: str, sounds: list[str], volume: int) -> bool:
        preset = self.find_preset(name)
        if preset is None or not sounds:
            return False
        preset["sounds"] = _clean_sounds(sounds)
        preset["volume"] = _clamp_int(volume, self.default_volume)
        self.save()
        return True

    def rename_preset(self, old_name: str, new_name: str) -> bool:
        preset = self.find_preset(old_name)
        new_name = (new_name or "").strip()
        if preset is None or not new_name:
            return False
        duplicate = self.find_preset(new_name)
        if duplicate is not None and duplicate is not preset:
            return False
        preset["name"] = new_name
        if self.selected_preset.lower() == old_name.lower():
            self.selected_preset = new_name
        self.save()
        return True

    def delete_preset(self, name: str) -> bool:
        preset = self.find_preset(name)
        if preset is None:
            return False
        self.presets.remove(preset)
        if self.selected_preset.lower() == name.lower():
            self.selected_preset = ""
        self.save()
        return True

    def toggle_when_done(self, value: str) -> list[str]:
        if value not in WHEN_DONE_VALUES:
            return self.when_done_actions
        actions = list(self.when_done_actions)
        if value in dict(WHEN_DONE_AUDIO):
            actions = [a for a in actions if a not in dict(WHEN_DONE_AUDIO)] + (
                [value] if value not in actions else []
            )
        elif value in dict(WHEN_DONE_SYSTEM):
            actions = [a for a in actions if a not in dict(WHEN_DONE_SYSTEM)] + (
                [value] if value not in actions else []
            )
        else:
            actions = [a for a in actions if a != value] + (
                [value] if value not in actions else []
            )
        if not actions:
            actions = ["stopAll"]
        self.when_done_actions = actions
        self.save()
        return actions


class _PlayerSession:
    """One looping playback process for one sound."""

    def __init__(
        self,
        sound: str,
        path: str,
        volume: float,
        backend: str,
        on_exit=None,
    ):
        self.sound = sound
        self.path = path
        self.volume = max(0, min(100, round(volume)))
        self.backend = backend
        self.on_exit = on_exit
        self.socket_path = _ipc_socket(sound)
        self.process = None
        self._ipc: socket.socket | None = None
        self._retry_id = None
        self.stopping = False

    def _command(self) -> list[str]:
        if self.backend == "mpv":
            return [
                "mpv",
                "--no-video",
                "--no-terminal",
                "--really-quiet",
                "--loop-file=inf",
                "--audio-client-name=tsumiki-ambient",
                f"--volume={self.volume}",
                f"--input-ipc-server={self.socket_path}",
                self.path,
            ]
        return [
            "ffplay",
            "-nodisp",
            "-autoexit",
            "-loglevel",
            "quiet",
            "-loop",
            "0",
            "-volume",
            str(self.volume),
            self.path,
        ]

    def start(self) -> None:
        with contextlib.suppress(OSError):
            os.unlink(self.socket_path)
        self.stopping = False
        try:
            self.process = spawn(self._command(), STDERR_SILENCE)
        except (GLib.Error, OSError, ValueError) as error:
            logger.error(f"[ambient] failed to start {self.sound}: {error}")
            self.process = None
            return
        self.process.wait_async(None, self._on_exit)

    def _on_exit(self, process, result) -> None:
        with contextlib.suppress(GLib.Error):
            process.wait_finish(result)
        if self.stopping or self.on_exit is None:
            return
        self.on_exit(self.sound, self)

    def stop(self) -> None:
        self.stopping = True
        if self._retry_id is not None:
            GLib.source_remove(self._retry_id)
            self._retry_id = None
        self._close_ipc()
        if self.process is not None:
            terminate(self.process)
            self.process = None
        with contextlib.suppress(OSError):
            os.unlink(self.socket_path)

    def set_volume(self, volume: float) -> None:
        volume = max(0, min(100, round(volume)))
        if volume == self.volume:
            return
        self.volume = volume
        if self.process is None:
            return
        if self.backend == "mpv":
            # mpv creates the socket a moment after the process starts.
            if not self._send_volume() and self._retry_id is None:
                self._retry_id = GLib.timeout_add(200, self._retry_volume)
            return
        # ffplay has no runtime volume control, so restart with the new value.
        self.stop()
        self.start()

    def _retry_volume(self) -> bool:
        self._retry_id = None
        self._send_volume()
        return False

    def _connect(self) -> socket.socket | None:
        if self._ipc is not None:
            return self._ipc
        try:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(0.5)
            sock.connect(self.socket_path)
        except OSError:
            with contextlib.suppress(OSError):
                sock.close()
            return None
        self._ipc = sock
        return sock

    def _send_volume(self) -> bool:
        sock = self._connect()
        if sock is None:
            return False
        payload = json.dumps({"command": ["set_property", "volume", self.volume]})
        try:
            sock.sendall(payload.encode("utf-8") + b"\n")
        except OSError:
            self._close_ipc()
            return False
        return True

    def _close_ipc(self) -> None:
        if self._ipc is not None:
            with contextlib.suppress(OSError):
                self._ipc.close()
            self._ipc = None


class AmbientSoundsService(SingletonService):
    """Shared ambient mix: playback, presets, mute and the sleep timer."""

    @Signal
    def changed(self) -> None:
        """Playback, volume, mute or preset state changed."""

    @Signal
    def timer_changed(self) -> None:
        """The sleep timer started, ticked or finished."""

    def __init__(self):
        super().__init__()
        if not self._init_once():
            return
        options = _service_options()
        self.default_volume = _clamp_int(options.get("default_volume"), 75)
        self.volume_step = _clamp_int(options.get("volume_step"), 5, 1, 100)
        self.sleep_enabled = bool(options.get("sleep_timer", True))
        self.sleep_minutes = _clamp_int(
            options.get("sleep_timer_minutes"), 30, 1, 24 * 60
        )
        self.auto_start = str(options.get("auto_start", "off") or "off")
        self.auto_start_preset = str(options.get("auto_start_preset") or "")
        self.auto_start_sounds = _clean_sounds(options.get("auto_start_sounds"))
        self.startup_delay = _clamp_int(options.get("startup_delay"), 2, 0, 600)
        self.middle_click_preset = str(options.get("middle_click_preset") or "")

        self.store = AmbientSoundsStore(default_volume=self.default_volume)
        self.backend = self._probe_backend()
        self._sessions: dict[str, _PlayerSession] = {}
        self._last_playing: list[str] = []
        self._paused = False
        self._started_any = False
        self._timer_id = None
        self._timer_remaining = 0
        self._timer_total = 0

        GLib.timeout_add_seconds(max(1, self.startup_delay), self._auto_start_once)

    # ── state ──────────────────────────────────────────────────────────
    @property
    def sounds(self) -> tuple[dict, ...]:
        return BUNDLED_SOUNDS

    @property
    def playing(self) -> tuple[str, ...]:
        return tuple(self._sessions)

    @property
    def active_sounds(self) -> tuple[str, ...]:
        """Sounds the grid shows as selected, whether playing or not."""
        if self._sessions:
            return tuple(self._sessions)
        if self._paused:
            return tuple(self._last_playing)
        if not self._started_any:
            preset = self.store.find_preset(self.store.selected_preset)
            return tuple(preset["sounds"]) if preset else ()
        return ()

    @property
    def master_volume(self) -> int:
        return self.store.master_volume

    @property
    def muted(self) -> bool:
        return self.store.is_muted

    @property
    def selected_preset(self) -> str:
        return self.store.selected_preset

    @property
    def presets(self) -> list[dict]:
        return self.store.presets

    @property
    def when_done_actions(self) -> list[str]:
        return list(self.store.when_done_actions)

    @property
    def timer_remaining(self) -> int:
        return self._timer_remaining

    @property
    def timer_total(self) -> int:
        return self._timer_total

    @property
    def timer_running(self) -> bool:
        return self._timer_id is not None

    def sound_volume(self, sound: str) -> int:
        return self.store.sound_volume(sound)

    def effective_volume(self, sound: str) -> int:
        # Port of the plugin: per-sound volume scaled by the master volume.
        if self.store.is_muted:
            return 0
        return round(self.store.sound_volume(sound) * self.store.master_volume / 100)

    # ── playback ───────────────────────────────────────────────────────
    def _probe_backend(self) -> str:
        if find_executable("mpv"):
            return "mpv"
        if find_executable("ffplay"):
            return "ffplay"
        return ""

    def _auto_start_once(self) -> bool:
        if self.auto_start == "preset":
            preset = self.store.find_preset(self.auto_start_preset)
            if preset is not None:
                self.apply_preset(preset["name"])
        elif self.auto_start == "sounds":
            for sound in self.auto_start_sounds:
                self.start(sound)
        if self.sleep_enabled and self.sleep_minutes > 0:
            self.start_timer(self.sleep_minutes)
        return False

    def start(self, sound: str) -> bool:
        sound = SOUND_ALIASES.get(sound, sound)
        if sound not in _SOUND_NAMES:
            logger.warning(f"[ambient] unknown sound {sound!r}")
            return False
        if sound in self._sessions:
            return True
        if not self.backend:
            send_notification(
                "Ambient Sounds",
                "Install mpv or ffplay to play ambient sounds.",
                urgency="normal",
                icon="audio-x-generic",
                app_name="Tsumiki",
            )
            return False
        path = sound_path(sound)
        if not os.path.exists(path):
            send_notification(
                "Ambient Sounds",
                f"Missing audio file for {sound_label(sound)}.",
                icon="dialog-error",
                app_name="Tsumiki",
            )
            return False

        session = _PlayerSession(
            sound,
            path,
            self.effective_volume(sound),
            self.backend,
            on_exit=self._session_exited,
        )
        self._sessions[sound] = session
        session.start()
        if session.process is None:
            self._sessions.pop(sound, None)
            return False
        self._started_any = True
        self.emit("changed")
        return True

    def _session_exited(self, sound: str, session: "_PlayerSession") -> None:
        if self._sessions.get(sound) is not session:
            return
        self._sessions.pop(sound, None)
        session.stop()
        self.emit("changed")

    def stop(self, sound: str) -> None:
        session = self._sessions.pop(sound, None)
        if session is None:
            return
        session.stop()
        if not self._sessions:
            self._paused = False
            self.store.is_muted = False
            self.store.save()
        self.emit("changed")

    def toggle(self, sound: str) -> bool:
        if sound in self._sessions:
            self.stop(sound)
            return False
        return self.start(sound)

    def stop_all(self, *, remember: bool = False) -> None:
        self._last_playing = list(self._sessions)
        for session in list(self._sessions.values()):
            session.stop()
        self._sessions.clear()
        self._paused = remember and bool(self._last_playing)
        self.store.is_muted = False
        self.store.save()
        self.emit("changed")

    def toggle_play_pause(self) -> None:
        if self._sessions:
            # A pause keeps the mix selected so the grid still shows it.
            self.stop_all(remember=True)
            return
        for sound in list(self._last_playing):
            self.start(sound)
        if self._sessions:
            self._paused = False
            return
        preset = self.store.find_preset(self.store.selected_preset)
        if preset is None and self.store.presets:
            preset = self.store.presets[0]
        if preset is not None:
            self.apply_preset(preset["name"])

    # ── volume and mute ────────────────────────────────────────────────
    def set_master_volume(self, value: int) -> None:
        volume = self.store.set_master_volume(value)
        if volume > 0 and self.store.is_muted:
            self.store.is_muted = False
            self.store.save()
        self._apply_volumes()
        self.emit("changed")

    def adjust_master_volume(self, delta: int) -> None:
        self.set_master_volume(self.store.master_volume + delta)

    def set_sound_volume(self, sound: str, value: int) -> None:
        self.store.set_sound_volume(sound, value)
        session = self._sessions.get(sound)
        if session is not None:
            session.set_volume(self.effective_volume(sound))
        self.emit("changed")

    def adjust_sound_volume(self, sound: str, delta: int) -> None:
        self.set_sound_volume(sound, self.store.sound_volume(sound) + delta)

    def toggle_mute(self) -> None:
        self.store.is_muted = not self.store.is_muted
        self.store.save()
        self._apply_volumes()
        self.emit("changed")

    def _apply_volumes(self) -> None:
        for sound, session in self._sessions.items():
            session.set_volume(self.effective_volume(sound))

    # ── presets ────────────────────────────────────────────────────────
    def apply_preset(self, name: str) -> bool:
        preset = self.store.find_preset(name)
        if preset is None:
            return False
        self._paused = False
        if not preset["sounds"]:
            send_notification(
                "Ambient Sounds",
                f"{preset['name']} has no sounds to play.",
                app_name="Tsumiki",
            )
            return False
        self.store.selected_preset = preset["name"]
        self.store.is_muted = False
        self.store.set_master_volume(preset["volume"])

        target = preset["sounds"]
        for sound in list(self._sessions):
            if sound not in target:
                session = self._sessions.pop(sound)
                session.stop()
        started = [sound for sound in target if sound in self._sessions]
        started.extend(
            sound
            for sound in target
            if sound not in self._sessions and self.start(sound)
        )
        self._last_playing = started
        self._apply_volumes()
        self.store.save()
        self.emit("changed")
        return True

    def toggle_preset(self, name: str) -> None:
        preset = self.store.find_preset(name)
        if preset is None:
            return
        if set(self._sessions) == set(preset["sounds"]):
            self.stop_all()
        else:
            self.apply_preset(name)

    def toggle_middle_click_preset(self) -> None:
        name = self.middle_click_preset
        preset = self.store.find_preset(name)
        if preset is None and self.store.presets:
            preset = self.store.presets[0]
        if preset is not None:
            self.toggle_preset(preset["name"])

    def save_preset(self, name: str) -> bool:
        sounds = list(self._sessions) or list(self._last_playing)
        if not sounds:
            send_notification(
                "Ambient Sounds",
                "Play some sounds first to save a preset.",
                app_name="Tsumiki",
            )
            return False
        if not name.strip():
            base = f"Preset {len(self.store.presets) + 1}"
            name, suffix = base, 2
            while self.store.find_preset(name) is not None:
                name = f"{base} ({suffix})"
                suffix += 1
        if self.store.find_preset(name) is not None:
            send_notification(
                "Ambient Sounds",
                f"A preset named {name} already exists.",
                app_name="Tsumiki",
            )
            return False
        if not self.store.add_preset(name, sounds, self.store.master_volume):
            send_notification(
                "Ambient Sounds",
                "Could not save the preset; no valid sounds were selected.",
                app_name="Tsumiki",
            )
            return False
        self.store.selected_preset = name
        self.store.save()
        self.emit("changed")
        send_notification(
            "Ambient Sounds",
            f"Saved {name} with {len(sounds)} sound{'s' if len(sounds) != 1 else ''}.",
            app_name="Tsumiki",
        )
        return True

    def overwrite_preset(self, name: str) -> bool:
        if not self._sessions:
            return False
        if not self.store.overwrite_preset(
            name, list(self._sessions), self.store.master_volume
        ):
            return False
        self.store.selected_preset = name
        self.store.save()
        self.emit("changed")
        return True

    def rename_preset(self, old_name: str, new_name: str) -> bool:
        if not self.store.rename_preset(old_name, new_name):
            return False
        self.emit("changed")
        return True

    def delete_preset(self, name: str) -> bool:
        if not self.store.delete_preset(name):
            return False
        self.emit("changed")
        return True

    # ── sleep timer ────────────────────────────────────────────────────
    def start_timer(self, minutes: int) -> None:
        self.cancel_timer()
        minutes = _clamp_int(minutes, self.sleep_minutes, 1, 24 * 60)
        self._timer_total = minutes * 60
        self._timer_remaining = self._timer_total
        self._timer_id = GLib.timeout_add_seconds(1, self._tick_timer)
        self.emit("timer_changed")

    def cancel_timer(self) -> None:
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None
        if self._timer_remaining:
            self._timer_remaining = 0
            self._timer_total = 0
            self.emit("timer_changed")

    def _tick_timer(self) -> bool:
        self._timer_remaining = max(0, self._timer_remaining - 1)
        if not self._timer_remaining:
            self._timer_id = None
            self._timer_total = 0
            self.emit("timer_changed")
            self._execute_when_done()
            return False
        self.emit("timer_changed")
        return True

    def _execute_when_done(self) -> None:
        actions = self.store.when_done_actions
        if "stopAll" in actions:
            self.stop_all()
        elif "mute" in actions:
            self.store.is_muted = True
            self.store.save()
            self._apply_volumes()
            self.emit("changed")

        commands = {
            "lock": ["loginctl", "lock-session"],
            "suspend": ["systemctl", "suspend"],
            "powerOff": ["systemctl", "poweroff"],
        }
        for action, command in commands.items():
            if action not in actions:
                continue
            try:
                spawn(command, STDERR_SILENCE)
            except (GLib.Error, OSError, ValueError) as error:
                logger.error(f"[ambient] {action} failed: {error}")
        if any(action in actions for action in commands):
            send_notification(
                "Ambient Sounds",
                "Sleep timer finished.",
                app_name="Tsumiki",
            )

    def toggle_when_done(self, value: str) -> None:
        self.store.toggle_when_done(value)
        self.emit("changed")

    def destroy(self) -> None:
        self.cancel_timer()
        for session in list(self._sessions.values()):
            session.stop()
        self._sessions.clear()
