"""Keystroke visualizer service, ported from the DMS screenkey plugin.

Reads key events from ``libinput debug-events`` (all keyboards) or ``evtest``
(one device) and turns them into a small history of shortcuts, typed text and
mouse clicks. The overlay module only renders the state kept here.
"""

import contextlib
import grp
import json
import os
import re
import shutil
import subprocess
import threading

from fabric.core.service import Signal
from fabric.utils import GLib, logger

from services.base import SingletonService
from utils.constants import APP_DATA_DIRECTORY

STATE_FILE = f"{APP_DATA_DIRECTORY}/screenkey.json"

MODIFIER_ORDER = (
    ("ctrl", "Ctrl"),
    ("alt", "Alt"),
    ("shift", "Shift"),
    ("super", "Super"),
)

KEY_MAP = {
    **{f"KEY_{chr(c)}": chr(c) for c in range(ord("A"), ord("Z") + 1)},
    **{f"KEY_{n}": str(n) for n in range(10)},
    "KEY_SPACE": "Space",
    "KEY_ENTER": "Enter",
    "KEY_KPENTER": "Enter",
    "KEY_TAB": "Tab",
    "KEY_BACKSPACE": "Backspace",
    "KEY_ESC": "Esc",
    "KEY_UP": "↑",
    "KEY_DOWN": "↓",
    "KEY_LEFT": "←",
    "KEY_RIGHT": "→",
    "KEY_MINUS": "-",
    "KEY_EQUAL": "=",
    "KEY_LEFTBRACE": "[",
    "KEY_RIGHTBRACE": "]",
    "KEY_SEMICOLON": ";",
    "KEY_APOSTROPHE": "'",
    "KEY_GRAVE": "`",
    "KEY_BACKSLASH": "\\",
    "KEY_COMMA": ",",
    "KEY_DOT": ".",
    "KEY_SLASH": "/",
    "KEY_CAPSLOCK": "Caps Lock",
    "KEY_PAGEUP": "PgUp",
    "KEY_PAGEDOWN": "PgDown",
    "KEY_INSERT": "Ins",
    "KEY_DELETE": "Del",
    "KEY_HOME": "Home",
    "KEY_END": "End",
    **{f"KEY_F{n}": f"F{n}" for n in range(1, 13)},
}

CHAR_MAP = {
    **{f"KEY_{c}": c.lower() for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"},
    **{f"KEY_{n}": str(n) for n in range(10)},
    "KEY_SPACE": " ",
    "KEY_MINUS": "-",
    "KEY_EQUAL": "=",
    "KEY_LEFTBRACE": "[",
    "KEY_RIGHTBRACE": "]",
    "KEY_SEMICOLON": ";",
    "KEY_APOSTROPHE": "'",
    "KEY_GRAVE": "`",
    "KEY_BACKSLASH": "\\",
    "KEY_COMMA": ",",
    "KEY_DOT": ".",
    "KEY_SLASH": "/",
}

SHIFT_CHAR_MAP = {
    **{f"KEY_{c}": c for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"},
    "KEY_0": ")",
    "KEY_1": "!",
    "KEY_2": "@",
    "KEY_3": "#",
    "KEY_4": "$",
    "KEY_5": "%",
    "KEY_6": "^",
    "KEY_7": "&",
    "KEY_8": "*",
    "KEY_9": "(",
    "KEY_MINUS": "_",
    "KEY_EQUAL": "+",
    "KEY_LEFTBRACE": "{",
    "KEY_RIGHTBRACE": "}",
    "KEY_SEMICOLON": ":",
    "KEY_APOSTROPHE": '"',
    "KEY_GRAVE": "~",
    "KEY_BACKSLASH": "|",
    "KEY_COMMA": "<",
    "KEY_DOT": ">",
    "KEY_SLASH": "?",
}

MODIFIER_KEYS = {
    "KEY_LEFTCTRL": "ctrl",
    "KEY_RIGHTCTRL": "ctrl",
    "KEY_LEFTSHIFT": "shift",
    "KEY_RIGHTSHIFT": "shift",
    "KEY_LEFTALT": "alt",
    "KEY_RIGHTALT": "alt",
    "KEY_LEFTMETA": "super",
    "KEY_RIGHTMETA": "super",
}

LOCK_KEYS = {"KEY_CAPSLOCK", "KEY_NUMLOCK", "KEY_SCROLLLOCK"}

MAC_SYMBOLS = {
    "Ctrl": "⌃",
    "Alt": "⌥",
    "Shift": "⇧",
    "Super": "⌘",
    "Enter": "⏎",
    "Backspace": "⌫",
    "Tab": "⇥",
    "Esc": "⎋",
    "Space": "␣",
}


def _in_input_group():
    try:
        gid = grp.getgrnam("input").gr_gid
    except KeyError:
        return False
    return gid in os.getgroups()


BUTTON_NAMES = {
    272: "LMB Click",
    273: "RMB Click",
    274: "MMB Click",
}

DEFAULT_SETTINGS = {
    "visualizer_enabled": True,
    "fade_timeout": 1500,
    "font_size": 24,
    "position": "bottom_center",
    "margin_size": 24,
    "overlay_opacity": 90,
    "char_limit": 20,
    "history_limit": 1,
    "custom_separator": "+",
    "show_shortcuts": True,
    "show_normal_keys": False,
    "show_mouse_clicks": False,
    "show_modifier_status": False,
    "show_only_modifiers": False,
    "ignore_filter_keys": True,
    "mac_symbols": False,
    "keycap_style": "default",
    "rounded_keycaps": True,
    "selected_device": "all",
}


def merge_settings(settings, styling=None):
    """Overlay module and styling config onto the default settings."""
    merged = dict(DEFAULT_SETTINGS)
    for source in (settings, styling):
        merged.update({k: v for k, v in (source or {}).items() if k in merged})
    return merged


_KEY_RE = re.compile(r"(KEY_[A-Z0-9_]+)")
_BUTTON_RE = re.compile(r"(BTN_[A-Z0-9_]+)")
_LIBINPUT_CODE_RE = re.compile(r"\((\d+)\)")
_EVTEST_CODE_RE = re.compile(r"code\s+(\d+)")
_EVTEST_VALUE_RE = re.compile(r"value\s+(\d)")


def display_key(name):
    """Human label for a kernel key name."""
    return KEY_MAP.get(name) or name.replace("KEY_", "")


def key_char(name, shift=False):
    """Text a key contributes to the typing buffer, or ``""``."""
    if shift:
        return SHIFT_CHAR_MAP.get(name) or CHAR_MAP.get(name) or ""
    return CHAR_MAP.get(name) or ""


def mac_symbol(text):
    """Replace a label with its macOS glyph, leaving unknown text alone."""
    return MAC_SYMBOLS.get(text, text)


def is_modifier(name):
    return name in MODIFIER_KEYS


def _button_name(code, name):
    if name:
        if "BTN_LEFT" in name:
            return BUTTON_NAMES[272]
        if "BTN_RIGHT" in name:
            return BUTTON_NAMES[273]
        if "BTN_MIDDLE" in name:
            return BUTTON_NAMES[274]
    return BUTTON_NAMES.get(code)


def parse_input_line(line):
    """Parse one ``libinput``/``evtest`` line.

    Returns ``(kind, name, code, action)`` where kind is ``key`` or ``mouse``,
    or ``None`` when the line holds no event we care about.
    """
    if "EV_KEY" in line:
        button = _BUTTON_RE.search(line)
        code_match = _EVTEST_CODE_RE.search(line)
        value_match = _EVTEST_VALUE_RE.search(line)
        code = int(code_match.group(1)) if code_match else 0
        value = int(value_match.group(1)) if value_match else -1
        if button:
            if value != 1:
                return None
            return ("mouse", _button_name(code, button.group(1)), code, "pressed")
        key = _KEY_RE.search(line)
        if not key:
            return None
        action = {1: "pressed", 0: "released", 2: "repeat"}.get(value)
        if action is None:
            return None
        return ("key", key.group(1), code, action)

    if "KEYBOARD_KEY" in line:
        key = _KEY_RE.search(line)
        if not key:
            return None
        code_match = _LIBINPUT_CODE_RE.search(line)
        code = int(code_match.group(1)) if code_match else 0
        for action in ("pressed", "released", "repeat"):
            if action in line:
                return ("key", key.group(1), code, action)
        return None

    if "POINTER_BUTTON" in line and "pressed" in line:
        button = _BUTTON_RE.search(line)
        code_match = _LIBINPUT_CODE_RE.search(line)
        code = int(code_match.group(1)) if code_match else 0
        name = _button_name(code, button.group(1) if button else "")
        if name:
            return ("mouse", name, code, "pressed")

    return None


def build_input_commands(
    selected_device, show_mouse, devices, have_libinput, have_evtest
):
    """Pick the keyboard/mouse commands, falling back to evtest on one device."""
    mouse = [["libinput", "debug-events"]] if show_mouse and have_libinput else []
    if selected_device and selected_device != "all":
        if have_evtest:
            return ["evtest", selected_device], mouse, ""
        return None, [], "evtest is not installed; cannot watch one device"
    if have_libinput:
        return ["libinput", "debug-events", "--show-keycodes"], mouse, ""
    if devices and have_evtest:
        path = devices[0]["value"]
        return (
            ["evtest", path],
            [],
            f"libinput CLI missing; watching {path} with evtest instead",
        )
    return (
        None,
        [],
        "Install libinput-tools (debug-events) or evtest, then re-login",
    )


def discover_keyboards(source):
    """Keyboard devices from the contents of ``/proc/bus/input/devices``."""
    exclude = (
        "power button",
        "video bus",
        "speaker",
        "headphone",
        "lid switch",
        "touchpad",
        "extra buttons",
        "uinput",
        "server",
        "webcam",
        "video",
    )
    devices = []
    for section in source.strip().split("\n\n"):
        name = ""
        handlers = ""
        for line in section.splitlines():
            if line.startswith("N: Name="):
                match = re.search(r'Name="([^"]+)"', line)
                if match:
                    name = match.group(1)
            elif line.startswith("H: Handlers="):
                handlers = line.split("=", 1)[1]
        if not name or "kbd" not in handlers:
            continue
        lowered = name.lower()
        if "kanata" not in lowered and (
            "mouse" in handlers or any(word in lowered for word in exclude)
        ):
            continue
        match = re.search(r"event(\d+)", handlers)
        if not match:
            continue
        path = f"/dev/input/event{match.group(1)}"
        devices.append({"label": f"{name} ({path.rsplit('/', 1)[-1]})", "value": path})
    return devices


class ScreenkeyEngine:
    """Pure keystroke state; no GTK or processes, so it is easy to test."""

    def __init__(self, settings=None):
        self.settings = dict(DEFAULT_SETTINGS)
        if settings:
            self.settings.update(settings)
        self.history = []
        self.buffer = ""
        self.modifiers = {"ctrl": False, "alt": False, "shift": False, "super": False}

    def clear(self):
        """Drop history and the typing buffer, keeping held modifiers."""
        changed = bool(self.history or self.buffer)
        self.history = []
        self.buffer = ""
        return changed

    def reset(self):
        """Drop everything, including modifier state."""
        changed = bool(self.history or self.buffer or any(self.modifiers.values()))
        self.history = []
        self.buffer = ""
        for key in self.modifiers:
            self.modifiers[key] = False
        return changed

    @property
    def visible(self):
        held = any(self.modifiers.values())
        return bool(self.history) or (self.settings["show_modifier_status"] and held)

    def active_modifiers(self):
        return [label for key, label in MODIFIER_ORDER if self.modifiers[key]]

    def _add(self, text, is_combo, keys=None, mouse=False):
        limit = max(1, int(self.settings.get("history_limit", 1)))
        item = {
            "text": text,
            "is_combo": is_combo,
            "keys": list(keys or []),
            "mouse": mouse,
        }
        if limit == 1:
            self.history = [item]
        elif self.history and not self.history[-1]["is_combo"] and not is_combo:
            self.history[-1] = item
        else:
            self.history.append(item)
            if len(self.history) > limit:
                del self.history[: len(self.history) - limit]
        return True

    def handle_mouse(self, button):
        if not self.settings.get("show_mouse_clicks", False):
            return False
        self.buffer = ""
        return self._add(button, False, mouse=True)

    def handle_key(self, name, pressed):
        """Apply one key event; returns whether the rendered state changed."""
        if pressed == "repeat":
            return False
        modifier = MODIFIER_KEYS.get(name)
        if modifier:
            self.modifiers[modifier] = pressed == "pressed"
            if (
                pressed == "pressed"
                and self.settings.get("show_only_modifiers", False)
                and not self.settings.get("show_modifier_status", False)
            ):
                self.buffer = ""
                labels = self.active_modifiers()
                return self._add(" + ".join(labels), True, labels)
            return True

        if pressed == "released":
            return False

        if self.settings.get("ignore_filter_keys", True) and name in LOCK_KEYS:
            return False

        if self.modifiers["ctrl"] or self.modifiers["alt"] or self.modifiers["super"]:
            if not self.settings.get("show_shortcuts", True):
                return False
            keys = [*self.active_modifiers(), display_key(name)]
            self.buffer = ""
            return self._add(" + ".join(keys), True, keys)

        if not self.settings.get("show_normal_keys", False):
            return False

        char = key_char(name, self.modifiers["shift"])
        if char:
            limit = max(1, int(self.settings.get("char_limit", 20)))
            self.buffer = (self.buffer + char)[-limit:]
            return self._add(self.buffer, False)

        if name == "KEY_BACKSPACE":
            if self.buffer:
                self.buffer = self.buffer[:-1]
                return self._add(self.buffer, False)
            return self._add("Backspace", False)

        label = display_key(name)
        if not label:
            return False
        self.buffer = ""
        return self._add(label, False)


class ScreenkeyService(SingletonService):
    """Owns the input process and publishes the engine state to the overlay."""

    @Signal
    def updated(self) -> None:
        """The rendered keystroke state changed."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.settings = dict(DEFAULT_SETTINGS)
        self.engine = ScreenkeyEngine(self.settings)
        self.devices = []
        self._proc = None
        self._mouse_proc = None
        self._fade_id = 0
        self._configured = False

    # ── configuration ─────────────────────────────────────────

    def configure(self, settings, styling=None):
        merged = merge_settings(settings, styling)
        saved = self._load_state()
        if "visualizer_enabled" in saved:
            merged["visualizer_enabled"] = bool(saved["visualizer_enabled"])
        self.settings = merged
        self.engine = ScreenkeyEngine(merged)
        self.devices = self.scan_devices()
        self._configured = True
        if self.enabled and not _in_input_group():
            logger.warning(
                "[Screenkey] User is not in the 'input' group for this session; "
                "run 'sudo usermod -aG input $USER' and log out/in"
            )
        self._start_input()
        self.emit("updated")

    def _load_state(self):
        try:
            with open(STATE_FILE, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_state(self):
        try:
            os.makedirs(APP_DATA_DIRECTORY, exist_ok=True)
            with open(STATE_FILE, "w", encoding="utf-8") as handle:
                json.dump(
                    {"visualizer_enabled": self.settings["visualizer_enabled"]},
                    handle,
                    indent=2,
                )
        except OSError as error:
            logger.warning(f"[Screenkey] Could not save state: {error}")

    def scan_devices(self):
        try:
            with open(
                "/proc/bus/input/devices", encoding="utf-8", errors="replace"
            ) as handle:
                return discover_keyboards(handle.read())
        except OSError:
            return []

    # ── toggle ────────────────────────────────────────────────

    @property
    def enabled(self):
        return bool(self.settings.get("visualizer_enabled", False))

    def set_enabled(self, enabled):
        enabled = bool(enabled)
        if enabled == self.enabled and self._configured:
            return
        self.settings["visualizer_enabled"] = enabled
        self.engine.reset()
        self._save_state()
        if enabled:
            self._start_input()
        else:
            self._stop_input()
        self._cancel_fade()
        self.emit("updated")

    def toggle(self):
        self.set_enabled(not self.enabled)
        state = "enabled" if self.enabled else "disabled"
        logger.info(f"[Screenkey] Visualizer {state}")

    # ── input process ─────────────────────────────────────────

    def _start_input(self):
        self._stop_input()
        if not self._configured or not self.enabled:
            return
        keyboard, mouse, note = build_input_commands(
            str(self.settings.get("selected_device", "all")),
            bool(self.settings.get("show_mouse_clicks", False)),
            self.devices,
            shutil.which("libinput") is not None,
            shutil.which("evtest") is not None,
        )
        if note:
            logger.warning(f"[Screenkey] {note}")
        if keyboard is None:
            return
        logger.info(f"[Screenkey] Watching input with: {' '.join(keyboard)}")
        self._spawn(keyboard, mouse=False)
        for command in mouse:
            self._spawn(command, mouse=True)

    @staticmethod
    def _line_buffered(command):
        """Force line buffering; tools otherwise block output when piped."""
        if shutil.which("stdbuf"):
            return ["stdbuf", "-oL", *command]
        return command

    def _spawn(self, command, mouse=False):
        binary = command[0]
        command = self._line_buffered(command)
        if shutil.which(binary) is None:
            logger.warning(
                f"[Screenkey] '{binary}' is not installed; install libinput/evtest "
                "and make sure your user is in the 'input' group"
            )
            return
        try:
            proc = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                start_new_session=True,
            )
        except OSError as error:
            logger.warning(f"[Screenkey] Could not start {binary}: {error}")
            return
        if mouse:
            self._mouse_proc = proc
        else:
            self._proc = proc
        threading.Thread(target=self._read_lines, args=(proc,), daemon=True).start()
        threading.Thread(
            target=self._watch_errors, args=(proc, binary), daemon=True
        ).start()

    def _read_lines(self, proc):
        if proc.stdout is None:
            return
        try:
            for line in proc.stdout:
                GLib.idle_add(self._consume, line)
        except (OSError, ValueError):
            return

    @staticmethod
    def _watch_errors(proc, binary):
        """Log permission/tool errors instead of discarding stderr."""
        if proc.stderr is not None:
            for line in proc.stderr:
                message = line.strip()
                if not message:
                    continue
                if "permission" in message.lower() or "error" in message.lower():
                    logger.warning(f"[Screenkey] {message}")
                else:
                    logger.debug(f"[Screenkey] {message}")
        code = proc.wait()
        if code not in (0, -15):
            logger.warning(
                f"[Screenkey] {binary} exited with {code}; "
                "check the 'input' group and re-login"
            )

    def _stop_input(self):
        for attr in ("_proc", "_mouse_proc"):
            proc = getattr(self, attr)
            if proc is None:
                continue
            try:
                proc.terminate()
                proc.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                with contextlib.suppress(OSError):
                    proc.kill()
            setattr(self, attr, None)

    # ── events ────────────────────────────────────────────────

    def _consume(self, line):
        if not self.enabled:
            return False
        parsed = parse_input_line(line)
        if parsed is None:
            return False
        kind, name, _code, action = parsed
        if kind == "mouse":
            changed = self.engine.handle_mouse(name)
        else:
            changed = self.engine.handle_key(name, action)
        if changed:
            self.emit("updated")
            self._arm_fade()
        return False

    def _arm_fade(self):
        self._cancel_fade()
        if not self.engine.visible:
            return
        timeout = max(500, int(self.settings.get("fade_timeout", 1500)))
        self._fade_id = GLib.timeout_add(timeout, self._on_fade)

    def _on_fade(self):
        self._fade_id = 0
        if self.engine.clear():
            self.emit("updated")
        return False

    def _cancel_fade(self):
        if self._fade_id:
            GLib.source_remove(self._fade_id)
            self._fade_id = 0


screenkey_service = ScreenkeyService()
