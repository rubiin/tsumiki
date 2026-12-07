import re
import threading
import unittest
from pathlib import Path

from gi.repository import GLib

from utils import process

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_DIRS = ("modules", "services", "shared", "widgets", "utils")


class ProcessCentralizationTest(unittest.TestCase):
    """Subprocess construction and `Gio` process references share one module."""

    def test_gio_subprocess_references_live_in_process_module(self):
        offenders = []
        pattern = re.compile(r"\bGio\.Subprocess(?:Launcher|Flags)?\b")
        for directory in RUNTIME_DIRS:
            for path in (ROOT / directory).rglob("*.py"):
                if path == ROOT / "utils" / "process.py":
                    continue
                if pattern.search(path.read_text(encoding="utf-8")):
                    offenders.append(str(path.relative_to(ROOT)))
        self.assertEqual([], offenders)

    def test_python_subprocess_is_not_used_in_runtime(self):
        offenders = []
        pattern = re.compile(r"\b(?:import subprocess|from subprocess|subprocess\.)")
        for directory in RUNTIME_DIRS:
            offenders.extend(
                str(path.relative_to(ROOT))
                for path in (ROOT / directory).rglob("*.py")
                if pattern.search(path.read_text(encoding="utf-8"))
            )
        self.assertEqual([], offenders)


class RunTextTest(unittest.TestCase):
    """Synchronous command output returns only on success."""

    def test_returns_stdout_on_success(self):
        output = process.run_text(["sh", "-c", "printf hello"], timeout=1)
        self.assertEqual("hello", output)

    def test_returns_empty_on_nonzero(self):
        output = process.run_text(["sh", "-c", "printf hello; exit 3"], timeout=1)
        self.assertEqual("", output)

    def test_returns_empty_on_timeout(self):
        output = process.run_text(["sleep", "30"], timeout=0.05)
        self.assertEqual("", output)

    def test_returns_empty_when_command_cannot_start(self):
        output = process.run_text(["definitely-not-a-real-binary-xyz"], timeout=1)
        self.assertEqual("", output)


class RunCommandAsyncTest(unittest.TestCase):
    """Async commands report output and status through one callback."""

    def test_reports_stdout_stderr_and_success(self):
        done = threading.Event()
        result = {}
        loop = GLib.MainLoop()

        def finished(success, stdout, stderr):
            result.update(success=success, stdout=stdout, stderr=stderr)
            done.set()
            loop.quit()

        process.run_command_async(["sh", "-c", "printf out; printf err >&2"], finished)
        loop_thread = threading.Thread(target=loop.run, daemon=True)
        loop_thread.start()

        self.assertTrue(done.wait(5))
        loop.quit()
        loop_thread.join(timeout=1)
        self.assertEqual({"success": True, "stdout": "out", "stderr": "err"}, result)


class RunCommandBytesAsyncTest(unittest.TestCase):
    """Async commands can exchange raw bytes."""

    def test_returns_raw_output_and_accepts_raw_stdin(self):
        done = threading.Event()
        result = {}
        loop = GLib.MainLoop()

        def finished(success, stdout, stderr):
            result.update(success=success, stdout=stdout, stderr=stderr)
            done.set()
            loop.quit()

        process.run_command_bytes_async(
            ["cat"], finished, stdin=b"\x89PNG\xff"
        )
        loop_thread = threading.Thread(target=loop.run, daemon=True)
        loop_thread.start()

        self.assertTrue(done.wait(5))
        loop.quit()
        loop_thread.join(timeout=1)
        self.assertEqual(
            {"success": True, "stdout": b"\x89PNG\xff", "stderr": b""}, result
        )


if __name__ == "__main__":
    unittest.main()
