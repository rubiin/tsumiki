"""Tests for utils/config_watcher.py — config file change watcher."""

import hashlib
import os
import shutil
import tempfile
import unittest
from unittest import mock

from utils.config_watcher import (
    _CONFIG_FILES,
    _DEFAULT_RESTART_DELAY,
    _RESTART_COOLDOWN_MS,
    ConfigWatcher,
    start_config_watching,
    stop_config_watching,
)

_DONE_HINT = mock.sentinel.done_hint


class ConfigConstantsTest(unittest.TestCase):
    """Verify module-level constants are sensible."""

    def test_restart_delay_positive(self):
        self.assertGreater(_DEFAULT_RESTART_DELAY, 0)

    def test_cooldown_ms_positive(self):
        self.assertGreater(_RESTART_COOLDOWN_MS, 0)

    def test_config_files_is_frozenset(self):
        self.assertIsInstance(_CONFIG_FILES, frozenset)
        self.assertIn("config.toml", _CONFIG_FILES)


def _make_bare_watcher(**overrides):
    """Create a bare ConfigWatcher bypassing __init__ (slots-safe)."""
    with mock.patch.object(ConfigWatcher, "__init__", lambda self: None):
        w = ConfigWatcher.__new__(ConfigWatcher)
    defaults = {
        "watched_names": {"config.toml"},
        "_file_hashes": {},
        "_config_snapshot": {},
        "_restart_pending": False,
        "_restart_timer_id": None,
        "_restart_delay": _DEFAULT_RESTART_DELAY,
        "_last_restart_at_us": 0,
        "_cooldown_timer_id": None,
        "monitors": [],
    }
    defaults.update(overrides)
    for k, v in defaults.items():
        setattr(w, k, v)
    return w


class ConfigWatcherHashTest(unittest.TestCase):
    """Test _read_file_hash with real temp files."""

    def setUp(self):
        fd, self._path = tempfile.mkstemp()
        with os.fdopen(fd, "wb") as f:
            f.write(b"test content")

    def tearDown(self):
        os.unlink(self._path)

    def test_hash_matches_sha256(self):
        w = _make_bare_watcher()
        result = w._read_file_hash(self._path)
        expected = hashlib.sha256(b"test content").hexdigest()
        self.assertEqual(result, expected)

    def test_same_content_same_hash(self):
        w = _make_bare_watcher()
        h1 = w._read_file_hash(self._path)
        h2 = w._read_file_hash(self._path)
        self.assertEqual(h1, h2)

    def test_missing_file_returns_none(self):
        w = _make_bare_watcher()
        result = w._read_file_hash("/nonexistent/file.txt")
        self.assertIsNone(result)


class ConfigWatcherRestartDelayTest(unittest.TestCase):
    """Test _get_restart_delay with various config values."""

    def _make_watcher(self):
        with mock.patch.object(ConfigWatcher, "__init__", lambda self: None):
            return ConfigWatcher.__new__(ConfigWatcher)

    def test_default_delay(self):
        w = self._make_watcher()
        with mock.patch("utils.config_watcher.tsumiki_config", {}):
            self.assertEqual(w._get_restart_delay(), _DEFAULT_RESTART_DELAY)

    def test_custom_delay(self):
        w = self._make_watcher()
        cfg = {"general": {"restart_delay": 500}}
        with mock.patch("utils.config_watcher.tsumiki_config", cfg):
            self.assertEqual(w._get_restart_delay(), 500)

    def test_none_delay_uses_default(self):
        w = self._make_watcher()
        cfg = {"general": {"restart_delay": None}}
        with mock.patch("utils.config_watcher.tsumiki_config", cfg):
            self.assertEqual(w._get_restart_delay(), _DEFAULT_RESTART_DELAY)

    def test_invalid_delay_uses_default(self):
        w = self._make_watcher()
        cfg = {"general": {"restart_delay": "bad"}}
        with mock.patch("utils.config_watcher.tsumiki_config", cfg):
            self.assertEqual(w._get_restart_delay(), _DEFAULT_RESTART_DELAY)


class ConfigWatcherOnFileChangedTest(unittest.TestCase):
    """Test _on_file_changed event filtering with real temp files."""

    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()
        self._path_a = os.path.join(self._tmpdir, "config.toml")
        with open(self._path_a, "wb") as f:
            f.write(b"content_a")
        self._path_b = os.path.join(self._tmpdir, "other.toml")
        with open(self._path_b, "wb") as f:
            f.write(b"content_b")

    def tearDown(self):
        os.unlink(self._path_a)
        os.unlink(self._path_b)
        os.rmdir(self._tmpdir)

    def _make_file_mock(self, path):
        m = mock.Mock()
        m.get_path.return_value = path
        m.get_basename.return_value = os.path.basename(path)
        return m

    def test_ignores_unrelated_event_types(self):
        """Only events that can carry a new file body are worth reading."""
        from fabric.utils import Gio

        w = _make_bare_watcher()
        file_mock = self._make_file_mock(self._path_a)
        with mock.patch("utils.config_watcher.GLib.timeout_add") as mock_timeout:
            for event in (Gio.FileMonitorEvent.DELETED, Gio.FileMonitorEvent.MOVED_OUT):
                w._on_file_changed(None, file_mock, None, event)
        self.assertFalse(w._restart_pending)
        mock_timeout.assert_not_called()

    def test_ignores_unwatched_files(self):
        w = _make_bare_watcher()
        file_mock = self._make_file_mock(self._path_b)
        with mock.patch.object(ConfigWatcher, "_is_relevant_event", return_value=True):
            w._on_file_changed(None, file_mock, None, _DONE_HINT)
        self.assertFalse(w._restart_pending)

    def test_same_hash_does_not_trigger(self):
        w = _make_bare_watcher()
        h = w._read_file_hash(self._path_a)
        w._file_hashes[self._path_a] = h
        file_mock = self._make_file_mock(self._path_a)
        with mock.patch.object(ConfigWatcher, "_is_relevant_event", return_value=True):
            w._on_file_changed(None, file_mock, None, _DONE_HINT)
        self.assertFalse(w._restart_pending)

    def test_different_hash_triggers_restart(self):
        w = _make_bare_watcher()
        w._file_hashes[self._path_a] = "old_hash"
        file_mock = self._make_file_mock(self._path_a)
        with (
            mock.patch.object(ConfigWatcher, "_is_relevant_event", return_value=True),
            mock.patch("utils.config_watcher.GLib.timeout_add"),
        ):
            w._on_file_changed(None, file_mock, None, _DONE_HINT)
        self.assertTrue(w._restart_pending)

    def test_already_pending_skips_timer(self):
        w = _make_bare_watcher(_restart_pending=True)
        file_mock = self._make_file_mock(self._path_a)
        with (
            mock.patch.object(ConfigWatcher, "_is_relevant_event", return_value=True),
            mock.patch("utils.config_watcher.GLib.timeout_add") as mock_timeout,
        ):
            w._on_file_changed(None, file_mock, None, _DONE_HINT)
        mock_timeout.assert_not_called()


class ConfigWatcherEventTypeTest(unittest.TestCase):
    """An atomic save reports several event types; all of them must be heard.

    A fresh ``config.toml`` may only ever report ``CREATED``, and the hash
    comparison — not the event type — is what keeps that from restarting twice.
    """

    def setUp(self):
        from fabric.utils import Gio

        self.events = Gio.FileMonitorEvent
        self._tmpdir = tempfile.mkdtemp()
        self._path = os.path.join(self._tmpdir, "config.toml")
        self.addCleanup(shutil.rmtree, self._tmpdir, ignore_errors=True)

    def _write(self, text: str) -> None:
        with open(self._path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def _file_mock(self):
        file_mock = mock.Mock()
        file_mock.get_path.return_value = self._path
        file_mock.get_basename.return_value = "config.toml"
        return file_mock

    def _deliver(self, watcher, *event_types):
        file_mock = self._file_mock()
        with mock.patch("utils.config_watcher.GLib.timeout_add") as timeout:
            for event in event_types:
                watcher._on_file_changed(None, file_mock, None, event)
        return timeout

    def test_a_created_only_sequence_triggers_a_restart(self):
        self._write('[general]\nlanguage = "en"\n')
        watcher = _make_bare_watcher()

        timeout = self._deliver(watcher, self.events.CREATED)

        self.assertTrue(watcher._restart_pending)
        timeout.assert_called_once()

    def test_an_atomic_save_sequence_triggers_exactly_one_restart(self):
        """RENAMED + CHANGED + CHANGES_DONE_HINT is one save, not three."""
        self._write('[general]\nlanguage = "en"\n')
        watcher = _make_bare_watcher()

        timeout = self._deliver(
            watcher,
            self.events.MOVED_IN,
            self.events.CHANGED,
            self.events.CHANGES_DONE_HINT,
        )

        self.assertTrue(watcher._restart_pending)
        timeout.assert_called_once()
        self.assertEqual(
            watcher._read_file_hash(self._path), watcher._file_hashes[self._path]
        )

    def test_a_repeated_event_for_the_same_content_does_nothing(self):
        self._write('[general]\nlanguage = "en"\n')
        watcher = _make_bare_watcher()

        timeout = self._deliver(watcher, self.events.CREATED, self.events.CHANGED)

        self.assertTrue(watcher._restart_pending)
        timeout.assert_called_once()

    def test_a_deleted_config_does_not_schedule_a_restart(self):
        """The file is gone, so there is no hash to compare and nothing to do."""
        watcher = _make_bare_watcher()

        timeout = self._deliver(watcher, self.events.DELETED)

        self.assertFalse(watcher._restart_pending)
        timeout.assert_not_called()


class ConfigWatcherSelfWriteTest(unittest.TestCase):
    """A config write the app made itself must not restart the app.

    ``auto_restart`` ships true, so a theme toggle used to tear the bar down
    1.5 s after the click.
    """

    def setUp(self):
        import utils.config_watcher as cw
        from utils import functions as functions_module

        self._functions = functions_module

        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self._path = os.path.join(self._tmpdir.name, "config.toml")
        self._write('[styling]\nmode = "light"\n')

        self._watcher = _make_bare_watcher(_file_hashes={self._path: "stale"})
        cw._watcher = self._watcher
        self.addCleanup(setattr, cw, "_watcher", None)

        self._path_patch = mock.patch.object(
            functions_module, "get_relative_path", return_value=self._path
        )
        self._path_patch.start()
        self.addCleanup(self._path_patch.stop)

    def _write(self, text: str) -> None:
        with open(self._path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def _notify_change(self) -> None:
        file_mock = mock.Mock()
        file_mock.get_path.return_value = self._path
        file_mock.get_basename.return_value = "config.toml"
        with (
            mock.patch.object(ConfigWatcher, "_is_relevant_event", return_value=True),
            mock.patch("utils.config_watcher.GLib.timeout_add"),
        ):
            self._watcher._on_file_changed(None, file_mock, None, _DONE_HINT)

    def test_our_own_write_does_not_schedule_a_restart(self):
        self._functions._update_config_key(["styling", "mode"], "dark")

        self._notify_change()

        self.assertFalse(self._watcher._restart_pending)

    def test_an_external_change_still_schedules_a_restart(self):
        self._write(
            '[styling]\nmode = "dark"\ntheme_name = "edited"\n'
            '[general]\nlanguage = "en"\n'
        )

        self._notify_change()

        self.assertTrue(self._watcher._restart_pending)

    def test_the_hash_baseline_still_advances_after_our_write(self):
        self._functions._update_config_key(["styling", "mode"], "dark")

        self.assertEqual(
            self._watcher._file_hashes[self._path],
            self._watcher._read_file_hash(self._path),
        )

    def test_the_writer_uses_the_seam_not_the_watchers_internals(self):
        from utils.config_watcher import ConfigWatcher

        with mock.patch.object(ConfigWatcher, "note_self_write") as seam:
            self._functions._update_config_key(["styling", "mode"], "dark")

        seam.assert_called_once_with(self._path)

    def test_the_writer_no_longer_touches_the_watchers_primitives(self):
        import inspect

        from utils import functions as functions_module

        source = inspect.getsource(functions_module._absorb_own_config_write)
        self.assertNotIn("_file_hashes", source)
        self.assertNotIn("_read_file_hash", source)


class ConfigWatcherStylingChangeTest(unittest.TestCase):
    """A ``[styling]``-only edit is applied live instead of restarting the bar."""

    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()
        self._path = os.path.join(self._tmpdir, "config.toml")
        self.addCleanup(shutil.rmtree, self._tmpdir, ignore_errors=True)
        self._write('[general]\nlanguage = "en"\n[styling]\nmode = "light"\n')

    def _write(self, text: str) -> None:
        with open(self._path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def _deliver(self, watcher) -> None:
        file_mock = mock.Mock()
        file_mock.get_path.return_value = self._path
        file_mock.get_basename.return_value = "config.toml"
        with mock.patch.object(ConfigWatcher, "_is_relevant_event", return_value=True):
            watcher._on_file_changed(None, file_mock, None, _DONE_HINT)

    def _watcher(self):
        return _make_bare_watcher(
            _config_snapshot={
                "general": {"language": "en"},
                "styling": {"mode": "dark"},
            }
        )

    def test_styling_only_change_is_applied_without_a_restart(self):
        watcher = self._watcher()

        with (
            mock.patch("utils.config_watcher.GLib.timeout_add") as timeout,
            mock.patch.object(ConfigWatcher, "_apply_styling") as apply,
        ):
            self._deliver(watcher)

        self.assertFalse(watcher._restart_pending)
        timeout.assert_not_called()
        apply.assert_called_once_with({"mode": "light"})
        self.assertEqual(watcher._config_snapshot["styling"], {"mode": "light"})

    def test_apply_styling_merges_defaults_and_reloads_the_style_service(self):
        watcher = self._watcher()
        live = {"mode": "dark", "stale": True}
        with (
            mock.patch("utils.config_watcher.tsumiki_config", {"styling": live}),
            mock.patch("services.style_service") as style,
        ):
            watcher._apply_styling({"mode": "light"})

        self.assertEqual(live["mode"], "light")
        self.assertNotIn("stale", live)
        self.assertIn("bar", live)
        style.reload_from_config.assert_called_once()

    def test_styling_change_alongside_other_keys_still_restarts(self):
        self._write('[general]\nlanguage = "de"\n[styling]\nmode = "light"\n')
        watcher = self._watcher()

        with (
            mock.patch("utils.config_watcher.GLib.timeout_add"),
            mock.patch.object(ConfigWatcher, "_apply_styling") as apply,
        ):
            self._deliver(watcher)

        self.assertTrue(watcher._restart_pending)
        apply.assert_not_called()


class ConfigWatcherStopTest(unittest.TestCase):
    """Test stop cleans up monitors and timers."""

    def test_stop_clears_state(self):
        mock_monitor = mock.Mock()
        w = _make_bare_watcher(
            monitors=[mock_monitor],
            _file_hashes={"/tmp/config.toml": "abc"},
            _restart_timer_id=42,
            _cooldown_timer_id=99,
        )
        with mock.patch("utils.config_watcher.GLib.source_remove") as rm:
            w.stop()

        mock_monitor.cancel.assert_called_once()
        self.assertEqual(w.monitors, [])
        self.assertEqual(w._file_hashes, {})
        self.assertIsNone(w._restart_timer_id)
        self.assertIsNone(w._cooldown_timer_id)
        self.assertEqual(rm.call_count, 2)


class StartStopConfigWatchingTest(unittest.TestCase):
    """Test the module-level start/stop lifecycle functions."""

    def setUp(self):
        import utils.config_watcher as cw

        cw._watcher = None

    def tearDown(self):
        import utils.config_watcher as cw

        cw._watcher = None

    def test_start_creates_watcher(self):
        with mock.patch("utils.config_watcher.ConfigWatcher") as mock_cw:
            start_config_watching()
            mock_cw.assert_called_once()

    def test_start_is_idempotent(self):
        with mock.patch("utils.config_watcher.ConfigWatcher") as mock_cw:
            start_config_watching()
            start_config_watching()
            self.assertEqual(mock_cw.call_count, 1)

    def test_stop_clears_watcher(self):
        import utils.config_watcher as cw

        mock_watcher = mock.Mock()
        cw._watcher = mock_watcher

        stop_config_watching()
        mock_watcher.stop.assert_called_once()
        self.assertIsNone(cw._watcher)

    def test_stop_when_none_is_noop(self):
        stop_config_watching()


if __name__ == "__main__":
    unittest.main()
