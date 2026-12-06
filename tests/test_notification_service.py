import json
import os
import tempfile
import unittest
from unittest import mock

from services.custom_notification import CustomNotifications
from tests.helpers import make_notification, notification_data, run_inline


class CustomNotificationsTest(unittest.TestCase):
    """Test replace_id / sync-hint replacement in the notification service."""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._cache_file = os.path.join(self._tmpdir.name, "notifications.json")

        patchers = [
            mock.patch(
                "services.custom_notification.NOTIFICATION_CACHE_FILE",
                self._cache_file,
            ),
            # Avoid owning the real DBus name in tests.
            mock.patch("gi.repository.Gio.bus_own_name", return_value=1),
            # Drain pooled history writes inline so the test's temp dir survives.
            mock.patch(
                "services.custom_notification.blocking_thread", side_effect=run_inline
            ),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self._tmpdir.cleanup)

        self.service = CustomNotifications()

    def test_replaces_id_updates_in_place(self):
        self.service.cache_notification({}, make_notification(summary="old"), 100)

        replacement = make_notification(replaces_id=1, summary="new", body="updated")
        self.service.cache_notification({}, replacement, 100)

        self.assertEqual(len(self.service.all_notifications), 1)
        entry = self.service.all_notifications[0]
        self.assertEqual(entry["id"], 1)
        self.assertEqual(entry["summary"], "new")
        self.assertEqual(entry["body"], "updated")

    def test_replaces_id_missing_target_appends(self):
        self.service.cache_notification({}, make_notification(summary="first"), 100)

        self.service.cache_notification(
            {}, make_notification(2, replaces_id=999, summary="orphan"), 100
        )

        self.assertEqual(len(self.service.all_notifications), 2)
        self.assertEqual(self.service.all_notifications[1]["id"], 2)
        self.assertEqual(self.service._count, 2)

    def test_sync_hint_replaces_in_place(self):
        self.service.cache_notification(
            {}, make_notification(sync_hint="synchronous", summary="old"), 100
        )
        self.service.cache_notification(
            {}, make_notification(sync_hint="synchronous", summary="new"), 100
        )

        self.assertEqual(len(self.service.all_notifications), 1)
        self.assertEqual(self.service.all_notifications[0]["id"], 1)
        self.assertEqual(self.service.all_notifications[0]["summary"], "new")
        self.assertEqual(self.service._synchronous_ids["progress-key"], 1)

    def test_private_sync_hint_keys_also_replace(self):
        for hint in ("private-synchronous", "x-canonical-private-synchronous"):
            with self.subTest(hint=hint):
                service = CustomNotifications()
                service.cache_notification(
                    {}, make_notification(sync_hint=hint, summary="old"), 100
                )
                service.cache_notification(
                    {}, make_notification(sync_hint=hint, summary="new"), 100
                )
                self.assertEqual(len(service.all_notifications), 1)
                self.assertEqual(service.all_notifications[0]["summary"], "new")

    def test_replacement_does_not_advance_count(self):
        self.service.cache_notification({}, make_notification(summary="old"), 100)
        self.assertEqual(self.service._count, 1)

        self.service.cache_notification(
            {}, make_notification(replaces_id=1, summary="new"), 100
        )
        self.assertEqual(self.service._count, 1)
        self.assertEqual(len(self.service.all_notifications), 1)

        self.service.cache_notification({}, make_notification(2, summary="fresh"), 100)
        self.assertEqual(self.service._count, 2)
        self.assertEqual(len(self.service.all_notifications), 2)
        self.assertEqual(self.service.all_notifications[1]["id"], 2)

    def test_repeated_replaces_update_one_entry(self):
        """Clients send the id the daemon returned, which stays constant."""
        self.service.cache_notification({}, make_notification(summary="0%"), 100)

        for percent in (25, 50, 100):
            self.service.cache_notification(
                {},
                make_notification(replaces_id=1, summary=f"{percent}%"),
                100,
            )

        self.assertEqual(len(self.service.all_notifications), 1)
        self.assertEqual(self.service.all_notifications[0]["id"], 1)
        self.assertEqual(self.service.all_notifications[0]["summary"], "100%")
        self.assertEqual(self.service._count, 1)

    def test_replacement_respects_per_app_limit(self):
        widget_config = {"notification": {"per_app_limits": {"test-app": 1}}}

        self.service.cache_notification(
            widget_config, make_notification(summary="old"), 100
        )
        self.service.cache_notification(
            widget_config, make_notification(replaces_id=1, summary="new"), 100
        )

        # The in-place update is already counted - no extra eviction.
        self.assertEqual(len(self.service.all_notifications), 1)
        self.assertEqual(self.service.all_notifications[0]["summary"], "new")

    def test_notification_count_emitted_on_replacement(self):
        counts = []
        self.service.connect(
            "notification_count", lambda *args: counts.append(args[-1])
        )

        self.service.cache_notification({}, make_notification(summary="old"), 100)
        self.service.cache_notification(
            {}, make_notification(replaces_id=1, summary="new"), 100
        )

        self.assertEqual(counts[-1], 1)
        self.assertEqual(self.service.count, 1)

    def test_sync_map_restored_from_cache(self):
        self.service.cache_notification(
            {}, make_notification(sync_hint="synchronous", summary="old"), 100
        )

        restored = CustomNotifications()
        self.assertEqual(restored._synchronous_ids, {"progress-key": 1})

        restored.cache_notification(
            {}, make_notification(sync_hint="synchronous", summary="new"), 100
        )
        self.assertEqual(len(restored.all_notifications), 1)
        self.assertEqual(restored.all_notifications[0]["id"], 1)
        self.assertEqual(restored.all_notifications[0]["summary"], "new")

    def test_drop_registry_entry_leaves_history_untouched(self):
        self.service._notifications = {1: make_notification()}
        self.service.all_notifications = [notification_data(summary="s", body="b")]

        self.service.drop_registry_entry(1)

        self.assertNotIn(1, self.service._notifications)
        self.assertEqual(len(self.service.all_notifications), 1)

    def test_counter_is_aligned_with_restored_history_ids(self):
        """Fabric's counter starts at zero; it must not reuse a cached id."""
        self.service.cache_notification({}, make_notification(7), 100)

        restored = CustomNotifications()

        self.assertGreaterEqual(restored._counter, 7)
        self.assertEqual(restored._resolve_notification_id(0, None), 8)

    def test_replaces_id_reuses_the_live_id(self):
        self.service._counter = 5
        self.service._notifications[3] = make_notification(3)

        self.assertEqual(self.service._resolve_notification_id(3, None), 3)

    def test_evicted_replaces_id_stays_stable(self):
        """A client's id stays valid even after the target was dismissed."""
        self.service._counter = 5

        self.assertEqual(self.service._resolve_notification_id(4, None), 4)

    def test_out_of_range_replaces_id_allocates_a_new_id(self):
        self.service._counter = 2

        self.assertEqual(self.service._resolve_notification_id(99, None), 3)

    def test_sync_hint_reuses_the_previous_id(self):
        self.service._counter = 5
        self.service._notifications[2] = make_notification(2)
        self.service._synchronous_ids["volume"] = 2

        self.assertEqual(self.service._resolve_notification_id(0, "volume"), 2)

    def test_cache_notification_does_not_deserialize_history(self):
        """Adding a notification must not re-deserialize the whole history."""
        self.service.cache_notification({}, make_notification(summary="first"), 100)

        with mock.patch.object(
            self.service,
            "_deserialize_notification",
            wraps=self.service._deserialize_notification,
        ) as deserialize:
            self.service.cache_notification(
                {}, make_notification(summary="second"), 100
            )

        deserialize.assert_not_called()

    def test_persistence_is_off_thread_and_coalesced(self):
        submitted = []

        def fake_thread(target, *args, **kwargs):
            submitted.append(target)
            return mock.Mock()

        with mock.patch(
            "services.custom_notification.blocking_thread", side_effect=fake_thread
        ):
            for summary in ("a", "b", "c"):
                self.service.cache_notification(
                    {}, make_notification(summary=summary), 100
                )

        # One writer is queued and nothing was written on the calling thread.
        self.assertEqual(len(submitted), 1)
        self.assertFalse(os.path.exists(self._cache_file))

        # Draining the writer persists the newest snapshot in order.
        submitted[0]()
        with open(self._cache_file, encoding="utf-8") as handle:
            persisted = json.load(handle)
        self.assertEqual([n["summary"] for n in persisted], ["a", "b", "c"])

    def test_persist_failure_does_not_wedge_writer(self):
        """A failed write must not disable persistence for good."""
        submitted = []

        def capture(target, *args, **kwargs):
            submitted.append(target)
            return mock.Mock()

        with (
            mock.patch(
                "services.custom_notification.write_json_file",
                side_effect=ValueError("bad"),
            ),
            mock.patch(
                "services.custom_notification.blocking_thread", side_effect=capture
            ),
        ):
            self.service.cache_notification({}, make_notification(summary="a"), 100)
            # Call the worker as the pool would: an escaping error wedges the flag.
            submitted[0]()

        self.assertFalse(self.service._persist_running)

        with mock.patch(
            "services.custom_notification.blocking_thread", side_effect=run_inline
        ):
            self.service.cache_notification({}, make_notification(summary="b"), 100)

        with open(self._cache_file, encoding="utf-8") as handle:
            persisted = json.load(handle)
        self.assertEqual([n["summary"] for n in persisted], ["a", "b"])


if __name__ == "__main__":
    unittest.main()
