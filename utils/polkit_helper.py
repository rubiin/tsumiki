"""Bridge to the privileged polkit authentication helper.

Polkit only accepts an authentication response from a privileged process, so a
graphical agent never talks PAM itself: it drives ``polkit-agent-helper-1``,
which runs setuid and reports the result to polkitd.  Newer polkit versions
expose the same helper through a socket, which is preferred when present.

The helper protocol is line based::

    agent -> helper   cookie\\n
    helper -> agent   PAM_PROMPT_ECHO_OFF Password:
    agent -> helper   <password>\\n
    helper -> agent   SUCCESS | FAILURE

Text is escaped with ``g_strescape`` and must be unescaped before display.
"""

from __future__ import annotations

import contextlib
import os
import pwd
import select
import threading
from dataclasses import dataclass
from time import monotonic
from typing import Literal

from gi.repository import GLib

from utils import process

HELPER_PATH = "/usr/lib/polkit-1/polkit-agent-helper-1"
DEFAULT_TIMEOUT = 90.0
_MAX_PROMPTS = 3

_PROMPT_ECHO_OFF = "PAM_PROMPT_ECHO_OFF"
_PROMPT_ECHO_ON = "PAM_PROMPT_ECHO_ON"
_TEXT_INFO = "PAM_TEXT_INFO"
_ERROR_MSG = "PAM_ERROR_MSG"


@dataclass(frozen=True)
class HelperMessage:
    """One decoded line from the helper."""

    kind: Literal["prompt", "info", "error", "success", "failure", "unknown"]
    text: str = ""
    echo_on: bool = False


@dataclass(frozen=True)
class HelperResult:
    """Outcome of one authentication attempt."""

    success: bool
    message: str = ""


def decode_strescape(text: str) -> str:
    """Decode the ``g_strescape`` output the helper writes.

    Non-ASCII bytes are octal escaped, so they are collected as bytes and
    decoded as UTF-8 at the end rather than fed through ``unicode_escape``.
    """
    escapes = {
        "n": 10,
        "t": 9,
        "r": 13,
        "b": 8,
        "f": 12,
        "v": 11,
        "\\": 92,
        '"': 34,
        "'": 39,
    }
    out = bytearray()
    index = 0
    while index < len(text):
        char = text[index]
        if char != "\\":
            out.extend(char.encode("utf-8"))
            index += 1
            continue

        if index + 1 >= len(text):
            break
        nxt = text[index + 1]
        if nxt in "01234567":
            end = index + 1
            while end < len(text) and end < index + 4 and text[end] in "01234567":
                end += 1
            out.append(int(text[index + 1 : end], 8) & 0xFF)
            index = end
            continue

        out.append(escapes.get(nxt, ord(nxt)) & 0xFF)
        index += 2

    return out.decode("utf-8", "replace")


def parse_helper_line(line: str) -> HelperMessage:
    """Classify one helper line after unescaping."""
    line = line.rstrip("\r\n")
    if line == "SUCCESS":
        return HelperMessage("success")
    if line == "FAILURE":
        return HelperMessage("failure")

    command, _, value = line.partition(" ")
    value = value.strip()
    if command == _PROMPT_ECHO_OFF:
        return HelperMessage("prompt", value, echo_on=False)
    if command == _PROMPT_ECHO_ON:
        return HelperMessage("prompt", value, echo_on=True)
    if command == _TEXT_INFO:
        return HelperMessage("info", value)
    if command == _ERROR_MSG:
        return HelperMessage("error", value)
    return HelperMessage("unknown", value)


def username_for_uid(uid: int) -> str | None:
    """Return the account name for *uid* or ``None`` when it does not exist."""
    try:
        return pwd.getpwuid(int(uid)).pw_name
    except (KeyError, TypeError, ValueError):
        return None


class HelperCancelledError(RuntimeError):
    """Raised inside the worker when the dialog is dismissed."""


class PolkitHelperSession:
    """One authentication attempt against the polkit helper.

    ``run`` blocks, so callers should put it on a worker thread.  ``cancel`` is
    safe to call from the GTK thread and unblocks a waiting ``run``.
    """

    def __init__(
        self,
        username: str,
        cookie: str,
        password: str,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        helper_path: str = HELPER_PATH,
    ):
        self._username = username
        self._cookie = cookie
        self._password = password
        self._timeout = max(1.0, float(timeout))
        self._helper_path = helper_path
        self._lock = threading.Lock()
        self._cancelled = False
        self._process: process.Subprocess | None = None
        self._writer = None
        self._reader = None
        self._reader_fd = -1

    # ── lifecycle ────────────────────────────────────────────

    def cancel(self) -> None:
        """Stop the helper, causing an in-flight ``run`` to unwind."""
        with self._lock:
            self._cancelled = True
        self._close()

    def run(self) -> HelperResult:
        """Drive the helper to completion; safe to call only once."""
        try:
            self._start()
            self._write(self._cookie + "\n")
            return self._converse()
        except HelperCancelledError:
            return HelperResult(False, "Authentication cancelled.")
        except TimeoutError:
            return HelperResult(False, "Authentication timed out.")
        except (OSError, ValueError, TypeError, GLib.Error) as error:
            message = getattr(error, "message", str(error))
            return HelperResult(False, f"Could not start the polkit helper: {message}")
        finally:
            self._close()

    def _start(self) -> None:
        self._spawn_helper()

    def _spawn_helper(self) -> None:
        proc = process.spawn(
            [self._helper_path, self._username],
            process.STDIN_PIPE | process.STDOUT_PIPE | process.STDERR_SILENCE,
        )
        reader_source = proc.get_stdout_pipe()
        writer_source = proc.get_stdin_pipe()
        if reader_source is None or writer_source is None:
            proc.force_exit()
            raise OSError("helper is not connected")
        reader_fd = reader_source.get_fd()
        writer_fd = writer_source.get_fd()
        self._process = proc
        self._reader = os.fdopen(os.dup(reader_fd), "rb")
        self._writer = os.fdopen(os.dup(writer_fd), "wb", buffering=0)
        self._reader_fd = self._reader.fileno()
        with contextlib.suppress(OSError, ValueError, GLib.Error):
            reader_source.close(None)
        with contextlib.suppress(OSError, ValueError, GLib.Error):
            writer_source.close(None)

    def _write(self, text: str) -> None:
        if self._cancelled:
            raise HelperCancelledError
        if self._writer is None:
            raise OSError("helper is not connected")
        try:
            self._writer.write(text.encode("utf-8"))
            self._writer.flush()
        except (BrokenPipeError, ValueError, OSError) as error:
            if self._cancelled:
                raise HelperCancelledError from error
            raise

    def _read_line(self, deadline: float) -> str:
        while True:
            if self._cancelled:
                raise HelperCancelledError
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError
            try:
                readable, _, _ = select.select(
                    [self._reader_fd], [], [], min(remaining, 0.2)
                )
            except (OSError, ValueError) as error:
                if self._cancelled:
                    raise HelperCancelledError from error
                raise
            if not readable:
                continue

            try:
                raw = self._reader.readline()
            except (OSError, ValueError) as error:
                if self._cancelled:
                    raise HelperCancelledError from error
                raise
            if not raw:
                return ""
            return decode_strescape(raw.decode("utf-8", "replace").rstrip("\r\n"))

    # ── conversation ──────────────────────────────────────────

    def _converse(self) -> HelperResult:
        deadline = monotonic() + self._timeout
        prompts = 0
        last_error = ""

        while True:
            line = self._read_line(deadline)
            if line == "":
                return HelperResult(False, last_error or "Authentication failed.")

            message = parse_helper_line(line)
            if message.kind == "prompt":
                prompts += 1
                if prompts > _MAX_PROMPTS:
                    return HelperResult(False, "Too many authentication prompts.")
                response = self._username if message.echo_on else self._password
                self._write(response + "\n")
            elif message.kind == "error":
                last_error = message.text or last_error
            elif message.kind == "info":
                continue
            elif message.kind == "success":
                return HelperResult(True)
            elif message.kind == "failure":
                return HelperResult(False, last_error or "Authentication failed.")

    def _close(self, *, force: bool = False) -> None:
        proc = self._process
        reader = self._reader
        writer = self._writer
        self._process = None
        self._reader = None
        self._writer = None
        self._reader_fd = -1

        for stream in (writer, reader):
            if stream is None:
                continue
            with contextlib.suppress(OSError, ValueError):
                stream.close()

        if proc is None:
            return
        if force:
            with contextlib.suppress(OSError, ValueError, GLib.Error):
                proc.force_exit()
            return
        process.terminate(proc, timeout=1)
