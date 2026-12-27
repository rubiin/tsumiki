"""Tests for the Todoist data layer ported from ``dms-dank-todo``."""

import json
import os
import tempfile
import unittest
from unittest import mock

from services.todoist import TodoistStore
from utils.constants import TODOIST_FILE


class TodoistStoreTest(unittest.TestCase):
    """Load, mutate and persist a Todoist JSON file."""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.path = os.path.join(self._tmpdir.name, "todos.json")

    def make_store(self, **options) -> TodoistStore:
        return TodoistStore(self.path, **options)

    def test_missing_file_starts_empty_and_writes_version_two(self):
        store = self.make_store()
        self.assertEqual([], store.todos)
        with open(self.path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual({"version": 2, "todos": []}, data)

    def test_add_normalises_whitespace_and_truncates(self):
        store = self.make_store(max_text_length=40)
        self.assertTrue(store.add("  Buy   milk  "))
        self.assertEqual("Buy milk", store.todos[0]["text"])
        self.assertFalse(store.add("   "))

        store.add("x" * 100)
        self.assertEqual(40, len(store.todos[0]["text"]))

    def test_new_top_level_todos_go_to_the_front(self):
        store = self.make_store()
        store.add("first")
        store.add("second")
        self.assertEqual(["second", "first"], [t["text"] for t in store.todos])

    def test_child_is_inserted_right_after_its_parent(self):
        store = self.make_store()
        store.add("parent")
        parent_id = store.todos[0]["id"]
        store.add("child", parent_id)
        self.assertEqual(["parent", "child"], [t["text"] for t in store.todos])
        self.assertEqual(parent_id, store.todos[1]["parentId"])

    def test_max_items_counts_visible_todos(self):
        store = self.make_store(max_items=10)
        for index in range(10):
            self.assertTrue(store.add(f"todo {index}"))
        self.assertFalse(store.add("one too many"))

    def test_toggle_sets_and_clears_completed_at(self):
        store = self.make_store()
        store.add("task")
        todo_id = store.todos[0]["id"]
        store.toggle(todo_id)
        self.assertTrue(store.todos[0]["completed"])
        self.assertTrue(store.todos[0]["completedAt"].endswith("Z"))
        store.toggle(todo_id)
        self.assertFalse(store.todos[0]["completed"])
        self.assertNotIn("completedAt", store.todos[0])

    def test_delete_soft_deletes_the_whole_subtree(self):
        store = self.make_store()
        store.add("parent")
        parent_id = store.todos[0]["id"]
        store.add("child", parent_id)
        child_id = next(t["id"] for t in store.todos if t["parentId"] == parent_id)
        store.add("grandchild", child_id)

        store.delete(parent_id)

        self.assertTrue(all(t.get("deletedAt") for t in store.todos))
        self.assertEqual(0, store.visible_count)

    def test_clear_completed_hides_only_done_todos(self):
        store = self.make_store()
        store.add("done")
        store.add("todo")
        done_id = next(t["id"] for t in store.todos if t["text"] == "done")
        store.toggle(done_id)
        store.clear_completed()

        self.assertEqual(["todo"], [t["text"] for t in store.filtered("all")])
        self.assertTrue(store.find(done_id)["deletedAt"])

    def test_move_after_uses_shared_descendant_closure_for_nested_target(self):
        store = self.make_store()
        store.todos = [
            {"id": "source", "text": "source", "parentId": None},
            {"id": "target", "text": "target", "parentId": None},
            {"id": "child", "text": "child", "parentId": "target"},
            {"id": "grandchild", "text": "grandchild", "parentId": "child"},
            {"id": "tail", "text": "tail", "parentId": None},
        ]

        with mock.patch.object(
            store,
            "_descendant_ids_within",
            wraps=store._descendant_ids_within,
        ) as descendants:
            self.assertTrue(store.move("source", "target", "after"))

        descendants.assert_any_call(mock.ANY, "target")
        self.assertEqual(
            ["target", "child", "grandchild", "source", "tail"],
            [todo["id"] for todo in store.todos],
        )

    def test_move_before_and_after_use_the_target_parent(self):
        store = self.make_store()
        for text in ("a", "b", "c"):
            store.add(text)
        a, b, c = (t["id"] for t in reversed(store.todos))

        store.move(a, c, "before")
        self.assertEqual(["a", "c", "b"], [t["text"] for t in store.todos])
        store.move(a, b, "after")
        self.assertEqual(["c", "b", "a"], [t["text"] for t in store.todos])

    def test_move_child_reparents_and_keeps_its_subtree(self):
        store = self.make_store()
        store.add("parent")
        store.add("target")
        store.add("moving")
        moving = next(t for t in store.todos if t["text"] == "moving")
        target = next(t for t in store.todos if t["text"] == "target")
        store.add("sub", moving["id"])

        self.assertTrue(store.move(moving["id"], target["id"], "child"))
        self.assertEqual(target["id"], store.find(moving["id"])["parentId"])
        sub = next(t for t in store.todos if t["text"] == "sub")
        self.assertEqual(moving["id"], sub["parentId"])

    def test_cannot_move_a_parent_into_its_own_descendant(self):
        store = self.make_store()
        store.add("parent")
        parent_id = store.todos[0]["id"]
        store.add("child", parent_id)
        child_id = next(t["id"] for t in store.todos if t["parentId"] == parent_id)

        self.assertFalse(store.move(parent_id, child_id, "child"))
        self.assertFalse(store.move(parent_id, parent_id, "after"))

    def test_active_filter_hides_completed_descendants(self):
        store = self.make_store()
        store.add("parent")
        parent_id = store.todos[0]["id"]
        store.add("child", parent_id)
        store.toggle(parent_id)

        self.assertEqual([], store.filtered("active"))
        self.assertEqual(2, len(store.filtered("all")))
        self.assertEqual(1, len(store.filtered("done")))

    def test_loader_drops_dangling_and_deleted_parents(self):
        payload = {
            "version": 2,
            "todos": [
                {"id": "a", "text": "alive", "parentId": None},
                {"id": "b", "text": "orphan", "parentId": "missing"},
                {"id": "c", "text": "gone-parent", "parentId": "d"},
                {"id": "d", "text": "deleted", "deletedAt": "2026-01-01T00:00:00Z"},
            ],
        }
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)

        store = self.make_store()
        self.assertIsNone(store.find("b")["parentId"])
        self.assertIsNone(store.find("c")["parentId"])

    def test_loader_migrates_version_one_and_dedupes_ids(self):
        payload = {
            "version": 1,
            "todos": [
                {"id": "same", "text": "one"},
                {"id": "same", "text": "two"},
                {"text": "generated"},
                {"text": 42},
            ],
        }
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)

        store = self.make_store()
        self.assertEqual(3, len(store.todos))
        self.assertNotEqual(store.todos[0]["id"], store.todos[1]["id"])
        self.assertTrue(all(t["parentId"] is None for t in store.todos))

    def test_count_label_modes(self):
        store = self.make_store()
        store.add("done")
        store.add("active")
        done_id = next(t["id"] for t in store.todos if t["text"] == "done")
        store.toggle(done_id)

        self.assertEqual("1", store.count_label("active"))
        self.assertEqual("2", store.count_label("total"))
        self.assertEqual("1", store.count_label("done"))
        self.assertEqual("", store.count_label("hidden"))
        self.assertEqual("1/2", store.count_text())

    def test_default_path_is_the_shared_todoist_file(self):
        self.assertTrue(TODOIST_FILE.endswith("/todoist.json"))
        with mock.patch("services.todoist.TODOIST_FILE", self.path):
            store = TodoistStore()
        self.assertEqual(self.path, store.path)


if __name__ == "__main__":
    unittest.main()
