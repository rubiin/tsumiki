import os
import shlex
import shutil
import signal
import threading
from collections.abc import Callable, Sequence
from contextlib import suppress
from typing import Any

from fabric.utils import logger
from gi.repository import Gio, GLib

Subprocess = Gio.Subprocess
SubprocessFlags = Gio.SubprocessFlags
SubprocessLauncher = Gio.SubprocessLauncher
AsyncResult = Gio.AsyncResult

NONE = Gio.SubprocessFlags.NONE
STDIN_PIPE = Gio.SubprocessFlags.STDIN_PIPE
STDOUT_PIPE = Gio.SubprocessFlags.STDOUT_PIPE
STDERR_PIPE = Gio.SubprocessFlags.STDERR_PIPE
STDERR_SILENCE = Gio.SubprocessFlags.STDERR_SILENCE

__all__ = [
    "NONE",
    "STDERR_PIPE",
    "STDERR_SILENCE",
    "STDIN_PIPE",
    "STDOUT_PIPE",
    "AsyncResult",
    "ProcessTimeoutError",
    "Subprocess",
    "SubprocessFlags",
    "SubprocessLauncher",
    "communicate",
    "kill_process_group",
    "make_launcher",
    "returncode",
    "run_command_async",
    "run_command_async_capture",
    "run_command_bytes_async",
    "spawn",
    "terminate",
    "wait",
]


class ProcessTimeoutError(TimeoutError):
    """A process exceeded its timeout."""


def spawn(
    argv: Sequence[str],
    flags: Gio.SubprocessFlags = Gio.SubprocessFlags.NONE,
    *,
    env: dict[str, str] | None = None,
    process_group: bool = False,
    stdin_devnull: bool = False,
) -> Gio.Subprocess:
    """Spawn *argv* without a shell; all process creation lives here."""
    argv_list = list(argv)
    launcher = Gio.SubprocessLauncher.new(flags)
    if env is not None:
        for key in os.environ:
            launcher.unsetenv(key)
        for key, value in env.items():
            launcher.setenv(key, value, True)
    if stdin_devnull:
        launcher.set_stdin_file_path(os.devnull)
    if process_group:
        session_launcher = shutil.which("setsid")
        if session_launcher:
            argv_list.insert(0, session_launcher)
    return launcher.spawnv(argv_list)


def make_launcher(
    flags: Gio.SubprocessFlags = Gio.SubprocessFlags.NONE,
) -> Gio.SubprocessLauncher:
    """Return a `Gio.SubprocessLauncher`; callers share this process boundary."""
    return Gio.SubprocessLauncher.new(flags)


def _output_bytes(value) -> bytes:
    return value.get_data() if value is not None else b""


def kill_process_group(proc: Gio.Subprocess) -> None:
    """SIGKILL a child-led process group, or only the child as a fallback."""
    pid_text = proc.get_identifier()
    try:
        pid = int(pid_text) if pid_text else None
        if pid and os.getpgid(pid) == pid:
            os.killpg(pid, signal.SIGKILL)
        else:
            proc.force_exit()
    except (OSError, GLib.Error):
        with suppress(OSError, GLib.Error):
            proc.force_exit()


def communicate(
    proc: Gio.Subprocess,
    stdin: str | bytes | None = None,
    timeout: float | None = None,
) -> tuple[bytes, bytes]:
    """Write optional *stdin*, read stdout/stderr, enforce *timeout*."""
    if timeout is not None and timeout < 0:
        raise ValueError("timeout must be non-negative")
    cancellable = Gio.Cancellable()
    timed_out = False

    def _timeout() -> None:
        nonlocal timed_out
        timed_out = True
        cancellable.cancel()
        kill_process_group(proc)

    timer = threading.Timer(timeout, _timeout) if timeout is not None else None
    if timer is not None:
        timer.daemon = True
        timer.start()
    if isinstance(stdin, str):
        stdin = stdin.encode("utf-8")
    stdin_buf = GLib.Bytes.new(stdin) if stdin is not None else None
    try:
        _ok, stdout, stderr = proc.communicate(stdin_buf, cancellable)
    except GLib.Error:
        if timed_out:
            raise ProcessTimeoutError from None
        raise
    finally:
        if timer is not None:
            timer.cancel()
    if timed_out:
        raise ProcessTimeoutError
    return _output_bytes(stdout), _output_bytes(stderr)


def run_command_bytes_async(
    argv: list[str],
    callback: Callable[[bool, bytes, bytes], None] | None = None,
    *,
    stdin: str | bytes | None = None,
):
    """Run *argv*, returning raw stdout/stderr bytes to *callback*."""
    flags = STDOUT_PIPE | STDERR_PIPE
    if stdin is not None:
        flags |= STDIN_PIPE
    try:
        proc = spawn(argv, flags)
    except (GLib.Error, OSError, ValueError, TypeError) as e:
        message = getattr(e, "message", str(e))
        logger.error(f"[PROCESS] Failed to start {argv[0]}: {message}")
        if callback:
            callback(False, b"", str(message).encode("utf-8", "replace"))
        return
    if isinstance(stdin, str):
        stdin = stdin.encode("utf-8")
    stdin_buf = GLib.Bytes.new(stdin) if stdin is not None else None

    def on_done(child: Gio.Subprocess, task: Gio.AsyncResult, _user_data):
        try:
            _ok, stdout, stderr = child.communicate_finish(task)
        except GLib.Error as e:
            if callback:
                callback(False, b"", e.message.encode("utf-8", "replace"))
            return
        if callback:
            callback(
                child.get_successful(),
                _output_bytes(stdout),
                _output_bytes(stderr),
            )

    proc.communicate_async(stdin_buf, None, on_done, None)


def returncode(proc: Gio.Subprocess) -> int:
    """Return a shell-style exit code for an exited process."""
    if proc.get_if_exited():
        return proc.get_exit_status()
    if proc.get_if_signaled():
        return -proc.get_term_sig()
    return 1


def wait(proc: Gio.Subprocess, timeout: float | None = None) -> bool:
    """Wait for *proc*, raising `TimeoutError` after *timeout* seconds."""
    if timeout is None:
        return proc.wait(None)
    if timeout < 0:
        raise ValueError("timeout must be non-negative")
    cancellable = Gio.Cancellable()
    timed_out = False

    def _timeout() -> None:
        nonlocal timed_out
        timed_out = True
        cancellable.cancel()
        with suppress(OSError, GLib.Error):
            proc.force_exit()

    timer = threading.Timer(timeout, _timeout)
    timer.daemon = True
    timer.start()
    try:
        result = proc.wait(cancellable)
    except GLib.Error:
        if timed_out:
            raise TimeoutError from None
        raise
    finally:
        timer.cancel()
    if timed_out:
        raise TimeoutError
    return result


def terminate(proc: Gio.Subprocess, timeout: float = 1.0) -> None:
    """Terminate *proc*, escalating to `force_exit` after *timeout*."""
    try:
        proc.send_signal(signal.SIGTERM)
    except (OSError, GLib.Error):
        return
    try:
        wait(proc, timeout)
    except TimeoutError:
        with suppress(OSError, GLib.Error):
            proc.force_exit()
        with suppress(OSError, GLib.Error, TimeoutError):
            wait(proc, timeout)
    except (OSError, GLib.Error):
        pass


def run_command_async(
    argv: list[str] | str,
    callback: Callable[[str], Any] | None = None,
) -> tuple[Subprocess, Gio.DataInputStream]:
    """Run *argv* without a shell; call *callback* once per stdout line."""
    argv_list = shlex.split(argv) if isinstance(argv, str) else list(argv)
    proc = spawn(argv_list, STDOUT_PIPE | STDERR_PIPE)
    stream = Gio.DataInputStream(
        base_stream=proc.get_stdout_pipe(),
        close_base_stream=True,
    )

    def read_again(source: Gio.DataInputStream) -> None:
        source.read_line_async(GLib.PRIORITY_DEFAULT, None, on_line)

    def on_line(source: Gio.DataInputStream, result: Gio.AsyncResult) -> None:
        try:
            output, *_ = source.read_line_finish_utf8(result)
        except GLib.Error:
            return
        if output is None:
            return
        if callback:
            callback(output)
        read_again(source)

    read_again(stream)
    return proc, stream


def run_command_async_capture(
    argv: list[str],
    callback: Callable[[bool, str, str], None] | None = None,
):
    """Capture stdout/stderr and call *callback* once with success, output, error."""
    try:
        process = spawn(argv, STDOUT_PIPE | STDERR_PIPE)
    except (GLib.Error, OSError, ValueError) as e:
        message = getattr(e, "message", str(e))
        logger.error(f"[PROCESS] Failed to start {argv[0]}: {message}")
        if callback:
            callback(False, "", message)
        return

    def on_done(proc: Gio.Subprocess, task: Gio.AsyncResult):
        try:
            _, stdout, stderr = proc.communicate_utf8_finish(task)
        except GLib.Error as e:
            if callback:
                callback(False, "", e.message)
            return
        if callback:
            callback(proc.get_successful(), stdout or "", stderr or "")

    process.communicate_utf8_async(None, None, on_done)
