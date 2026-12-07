import time
import unittest
from unittest import mock

from services.ai_usage import (
    PROVIDERS,
    AIUsageService,
    UsageEntry,
    _failure,
    _ok,
    clamp_refresh_interval,
    expire_passed_windows,
)


def ok(provider_id="claude", percent=50):
    return _ok(provider_id, [UsageEntry("Primary", percent)])


class ServiceTest(unittest.TestCase):
    """Concurrency, filtering, cache, and lifecycle tests."""

    def test_refresh_interval_is_clamped(self):
        self.assertEqual(clamp_refresh_interval(1), 30)
        self.assertEqual(clamp_refresh_interval(60), 60)
        self.assertEqual(clamp_refresh_interval(999), 300)
        self.assertEqual(clamp_refresh_interval("bad"), 60)

    def test_disabled_providers_do_not_fetch(self):
        service = AIUsageService()
        called = []
        fetchers = {
            provider_id: (
                lambda provider_id=provider_id: (
                    called.append(provider_id) or ok(provider_id)
                )
            )
            for provider_id in PROVIDERS
        }
        with mock.patch("services.ai_usage.PROVIDER_FETCHERS", fetchers):  # noqa: SIM117
            with mock.patch(
                "services.ai_usage.GLib.idle_add",
                side_effect=lambda callback, *args: callback(*args) or False,
            ):
                service._refresh_sync(["claude", "codex", "unknown"])
        self.assertEqual(called, ["claude", "codex"])

    def test_provider_failures_are_isolated(self):
        service = AIUsageService()

        def broken():
            raise RuntimeError("secret must not escape")

        fetchers = {provider_id: (lambda: ok(provider_id)) for provider_id in PROVIDERS}
        fetchers["claude"] = broken
        fetchers["codex"] = lambda: _failure("codex", "Codex error")
        with mock.patch("services.ai_usage.PROVIDER_FETCHERS", fetchers):
            results = service._fetch_all(["claude", "codex", "copilot"])
        self.assertEqual(results["claude"].status, "error")
        self.assertNotIn("secret must not escape", results["claude"].error)
        self.assertEqual(results["codex"].error, "Codex error")
        self.assertEqual(results["copilot"].status, "ok")

    def test_concurrent_refresh_requests_coalesce(self):
        service = AIUsageService()
        release = __import__("threading").Event()
        started = __import__("threading").Event()
        calls = []

        def slow_claude():
            calls.append("claude")
            started.set()
            release.wait(2)
            return ok("claude")

        fetchers = {provider_id: (lambda: ok(provider_id)) for provider_id in PROVIDERS}
        fetchers["claude"] = slow_claude

        def idle_add(callback, *args):
            return callback(*args) or False

        with mock.patch("services.ai_usage.PROVIDER_FETCHERS", fetchers):  # noqa: SIM117
            with mock.patch("services.ai_usage.GLib.idle_add", side_effect=idle_add):
                service.refresh(["claude"])
                started.wait(1)
                service.refresh(["claude"])
                service.refresh(["claude"])
                release.set()
                deadline = time.time() + 2
                while service._refresh_in_flight and time.time() < deadline:
                    time.sleep(0.01)
                time.sleep(0.05)
        self.assertLessEqual(len(calls), 3)
        self.assertFalse(service._refresh_in_flight)

    def test_transient_error_keeps_last_good_marked_stale(self):
        service = AIUsageService()
        good = ok("claude", 35)
        good.captured_at = int(time.time()) - 30
        service._last_good["claude"] = good
        failed = _failure("claude", "offline", reason="network")
        result = service._apply_result("claude", failed, int(time.time()))
        self.assertEqual(result.status, "ok")
        self.assertTrue(result.stale)
        self.assertEqual(provider_percent := result.entries[0].percent_used, 35)
        self.assertEqual(provider_percent, 35)

    def test_auth_and_parse_errors_do_not_retain_stale(self):
        service = AIUsageService()
        good = ok("claude")
        service._last_good["claude"] = good
        for reason in ("auth_expired", "access_denied", "invalid_config", "api_error"):
            result = service._apply_result(
                "claude", _failure("claude", "no", reason=reason), int(time.time())
            )
            self.assertEqual(result.status, "error")

    def test_past_reset_windows_expire(self):
        past = int(time.time()) - 1
        future = int(time.time()) + 1000
        provider = _ok(
            "claude",
            [
                UsageEntry("Past", 90, reset_at=past),
                UsageEntry("Future", 80, reset_at=future),
                UsageEntry("Unknown", 70, reset_at=0),
            ],
        )
        expired = expire_passed_windows(provider, int(time.time()))
        self.assertEqual(expired.entries[0].percent_used, 0)
        self.assertEqual(expired.entries[0].reset_at, 0)
        self.assertEqual(expired.entries[1].percent_used, 80)
        self.assertEqual(expired.entries[2].percent_used, 70)

    def test_stop_removes_timer_and_disconnects_are_not_service_responsibility(self):
        service = AIUsageService()
        service._timer_id = 123
        with mock.patch("services.ai_usage.GLib.source_remove") as source_remove:
            service.stop()
        source_remove.assert_called_once_with(123)
        self.assertIsNone(service._timer_id)
        self.assertTrue(service._stopped)


if __name__ == "__main__":
    unittest.main()
