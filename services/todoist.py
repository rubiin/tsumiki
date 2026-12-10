"""Todoist storage and service.

A port of the DMS ``dms-dank-todo`` plugin's data layer: a flat,
order-preserving list of todos where nesting is expressed through
``parentId``. Deletes are soft (``deletedAt``) so the JSON file keeps history,
and every save is an atomic replacement.
"""

import json
import os
import random
import string
import time
from datetime import datetime, timezone

from fabric.core.service import Signal
from fabric.utils import logger

from services.base import SingletonService
from utils.constants import TODOIST_FILE
from utils.functions import get_defaults, write_json_file

DEFAULT_MAX_ITEMS = 200
DEFAULT_MAX_TEXT_LENGTH = 500
DEFAULT_COUNT_MODE = "active"
COUNT_MODES = ("active", "total", "done", "hidden")

# QML caps depth resolution so a corrupt parent cycle cannot hang the UI.
_MAX_DEPTH = 16


def _now_iso() -> str:
    """ISO-8601 with milliseconds and a ``Z`` suffix, like ``toISOString()``."""
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _uid() -> str:
    return f"{int(time.time() * 1000):x}" + "".join(
        random.choices(string.ascii_lowercase + string.digits, k=6)
    )


def _clamp_int(value, fallback: int, minimum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return fallback
    return max(minimum, number)


class TodoistStore:
    """Load, mutate and persist one Todoist file."""

    def __init__(
        self,
        path: str | None = None,
        max_items: int = DEFAULT_MAX_ITEMS,
        max_text_length: int = DEFAULT_MAX_TEXT_LENGTH,
    ):
        self.path = path or TODOIST_FILE
        self.max_items = _clamp_int(max_items, DEFAULT_MAX_ITEMS, 10)
        self.max_text_length = _clamp_int(max_text_length, DEFAULT_MAX_TEXT_LENGTH, 40)
        self.todos: list[dict] = []
        self.load()

    # ── Loading and saving ──────────────────────────────────────

    def load(self) -> None:
        """Replace the in-memory list with the file's contents."""
        self.todos = []
        try:
            with open(self.path, encoding="utf-8") as handle:
                raw = json.load(handle)
        except FileNotFoundError:
            self._ensure_directory()
            self.save()
            return
        except (OSError, ValueError) as exc:
            logger.warning(f"[Todoist] Ignoring unreadable todos file: {exc}")
            return

        if isinstance(raw, dict) and isinstance(raw.get("todos"), list):
            entries = raw["todos"]
        elif isinstance(raw, list):
            entries = raw
        else:
            entries = []

        clean: list[dict] = []
        seen_ids: set[str] = set()
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("text"), str):
                continue

            entry_id = entry.get("id")
            if not isinstance(entry_id, str) or not entry_id or entry_id in seen_ids:
                entry_id = _uid()
            seen_ids.add(entry_id)

            parent_id = entry.get("parentId")
            clean.append(
                {
                    "id": entry_id,
                    "text": entry["text"][: self.max_text_length],
                    "completed": bool(entry.get("completed")),
                    "parentId": (
                        parent_id if isinstance(parent_id, str) and parent_id else None
                    ),
                    "createdAt": entry.get("createdAt") or _now_iso(),
                    "completedAt": entry.get("completedAt"),
                    "deletedAt": entry.get("deletedAt"),
                }
            )

        by_id = {item["id"]: item for item in clean}
        for item in clean:
            parent_id = item["parentId"]
            if parent_id is None:
                continue
            parent = by_id.get(parent_id)
            if parent is None or parent.get("deletedAt"):
                item["parentId"] = None

        self.todos = clean

    def save(self) -> None:
        """Write ``version: 2`` JSON atomically."""
        directory = os.path.dirname(self.path)
        if directory:
            try:
                os.makedirs(directory, exist_ok=True)
            except OSError as exc:
                logger.warning(f"[Todoist] Couldn't create todos folder: {exc}")
                return
        write_json_file(
            self.path,
            {"version": 2, "todos": self.todos},
            sync=True,
        )

    def _ensure_directory(self) -> None:
        directory = os.path.dirname(self.path)
        if not directory:
            return
        try:
            os.makedirs(directory, exist_ok=True)
        except OSError as exc:
            logger.warning(f"[Todoist] Couldn't create todos folder: {exc}")

    # ── Counts and views ────────────────────────────────────────

    def visible(self) -> list[dict]:
        return [item for item in self.todos if not item.get("deletedAt")]

    @property
    def visible_count(self) -> int:
        return len(self.visible())

    @property
    def active_count(self) -> int:
        return sum(1 for item in self.visible() if not item.get("completed"))

    @property
    def done_count(self) -> int:
        return self.visible_count - self.active_count

    def count_label(self, mode: str) -> str:
        if mode == "total":
            return str(self.visible_count)
        if mode == "done":
            return str(self.done_count)
        if mode == "hidden":
            return ""
        return str(self.active_count)

    def count_text(self) -> str:
        return f"{self.active_count}/{self.visible_count}"

    def filtered(self, filter_key: str) -> list[dict]:
        visible = self.visible()
        if filter_key == "active":
            return [
                item
                for item in visible
                if not item.get("completed")
                and not self.has_completed_ancestor(item["id"])
            ]
        if filter_key == "done":
            return [item for item in visible if item.get("completed")]
        return visible

    # ── Hierarchy helpers ───────────────────────────────────────

    def find(self, todo_id: str) -> dict | None:
        return next((item for item in self.todos if item["id"] == todo_id), None)

    def has_completed_ancestor(self, todo_id: str) -> bool:
        visited: set[str] = set()
        current = self.find(todo_id)
        while current and current.get("parentId"):
            parent_id = current["parentId"]
            if parent_id in visited:
                return False
            visited.add(parent_id)
            current = self.find(parent_id)
            if current and not current.get("deletedAt") and current.get("completed"):
                return True
        return False

    def depth_of(self, todo_id: str) -> int:
        depth = 0
        current = self.find(todo_id)
        visited: set[str] = set()
        while current and current.get("parentId"):
            depth += 1
            if depth > _MAX_DEPTH or current["parentId"] in visited:
                return depth
            visited.add(current["parentId"])
            current = self.find(current["parentId"])
        return depth

    def descendant_ids(self, todo_id: str) -> set[str]:
        result: set[str] = set()
        changed = True
        while changed:
            changed = False
            for item in self.todos:
                parent_id = item.get("parentId")
                if not parent_id:
                    continue
                if (parent_id == todo_id or parent_id in result) and item[
                    "id"
                ] not in result:
                    result.add(item["id"])
                    changed = True
        return result

    def is_descendant(self, candidate_id: str, ancestor_id: str) -> bool:
        """True when *candidate_id* is *ancestor_id* or sits below it."""
        if not candidate_id or not ancestor_id:
            return False
        if candidate_id == ancestor_id:
            return True
        return candidate_id in self.descendant_ids(ancestor_id)

    def _subtree_indices(self, todo_id: str) -> list[int]:
        indices: list[int] = []
        start = next(
            (i for i, item in enumerate(self.todos) if item["id"] == todo_id), -1
        )
        if start == -1:
            return indices
        descendants = self.descendant_ids(todo_id)
        indices.append(start)
        indices.extend(
            index
            for index in range(start + 1, len(self.todos))
            if self.todos[index]["id"] in descendants
        )
        return indices

    # ── Mutations ───────────────────────────────────────────────

    def add(self, text: str, parent_id: str | None = None) -> bool:
        trimmed = " ".join(str(text or "").split())
        if not trimmed:
            return False
        if self.visible_count >= self.max_items:
            logger.info(f"[Todoist] Max {self.max_items} todos reached")
            return False

        item = {
            "id": _uid(),
            "text": trimmed[: self.max_text_length],
            "completed": False,
            "parentId": parent_id or None,
            "createdAt": _now_iso(),
        }

        if item["parentId"]:
            parent_index = next(
                (
                    i
                    for i, todo in enumerate(self.todos)
                    if todo["id"] == item["parentId"] and not todo.get("deletedAt")
                ),
                -1,
            )
            if parent_index == -1:
                item["parentId"] = None
                self.todos.insert(0, item)
            else:
                self.todos.insert(parent_index + 1, item)
        else:
            self.todos.insert(0, item)

        self.save()
        return True

    def toggle(self, todo_id: str) -> None:
        item = next(
            (
                todo
                for todo in self.todos
                if todo["id"] == todo_id and not todo.get("deletedAt")
            ),
            None,
        )
        if item is None:
            return
        item["completed"] = not item.get("completed")
        if item["completed"]:
            item["completedAt"] = _now_iso()
        else:
            item.pop("completedAt", None)
        self.save()

    def delete(self, todo_id: str) -> None:
        target_ids = {todo_id} | self.descendant_ids(todo_id)
        deleted_at = _now_iso()
        changed = False
        for item in self.todos:
            if item["id"] in target_ids and not item.get("deletedAt"):
                item["deletedAt"] = deleted_at
                changed = True
        if changed:
            self.save()

    def edit(self, todo_id: str, new_text: str) -> bool:
        trimmed = " ".join(str(new_text or "").split())
        if not trimmed:
            return False
        item = next(
            (
                todo
                for todo in self.todos
                if todo["id"] == todo_id and not todo.get("deletedAt")
            ),
            None,
        )
        if item is None:
            return False
        item["text"] = trimmed[: self.max_text_length]
        self.save()
        return True

    def clear_completed(self) -> None:
        deleted_at = _now_iso()
        changed = False
        for item in self.todos:
            if not item.get("deletedAt") and item.get("completed"):
                item["deletedAt"] = deleted_at
                changed = True
        if changed:
            self.save()

    def move(self, source_id: str, target_id: str, position: str) -> bool:
        if not source_id or not target_id or source_id == target_id:
            return False
        if self.is_descendant(target_id, source_id):
            return False

        source = next(
            (
                todo
                for todo in self.todos
                if todo["id"] == source_id and not todo.get("deletedAt")
            ),
            None,
        )
        target = next(
            (
                todo
                for todo in self.todos
                if todo["id"] == target_id and not todo.get("deletedAt")
            ),
            None,
        )
        if source is None or target is None:
            return False

        source_block = [self.todos[index] for index in self._subtree_indices(source_id)]
        source_ids = {item["id"] for item in source_block}
        remaining = [item for item in self.todos if item["id"] not in source_ids]

        target_index = next(
            (i for i, item in enumerate(remaining) if item["id"] == target_id), -1
        )
        if target_index == -1:
            return False

        if position == "before":
            new_parent_id = target.get("parentId") or None
            insert_at = target_index
        elif position == "child":
            new_parent_id = target_id
            insert_at = target_index + 1
        else:
            new_parent_id = target.get("parentId") or None
            descendants = self._descendant_ids_within(remaining, target_id)
            end = target_index
            for index in range(target_index + 1, len(remaining)):
                if remaining[index]["id"] in descendants:
                    end = index
                else:
                    break
            insert_at = end + 1

        source_block[0] = {**source_block[0], "parentId": new_parent_id}
        remaining[insert_at:insert_at] = source_block
        self.todos = remaining
        self.save()
        return True

    @staticmethod
    def _descendant_ids_within(todos: list[dict], todo_id: str) -> set[str]:
        result: set[str] = set()
        changed = True
        while changed:
            changed = False
            for item in todos:
                parent_id = item.get("parentId")
                if not parent_id:
                    continue
                if (parent_id == todo_id or parent_id in result) and item[
                    "id"
                ] not in result:
                    result.add(item["id"])
                    changed = True
        return result


def _service_options() -> dict:
    from utils.config import tsumiki_config

    widgets = tsumiki_config.get("widgets", {})
    options = widgets.get("todoist", {}) if isinstance(widgets, dict) else {}
    return options if isinstance(options, dict) else {}


class TodoistService(SingletonService):
    """Shared store so every bar instance keeps one todo list in sync."""

    @Signal
    def changed(self) -> None:
        """Emitted after the list is mutated or reloaded."""

    def __init__(self):
        if not self._init_once():
            return
        super().__init__()

        options = _service_options()
        defaults = get_defaults("widgets.todoist", {})
        self.count_mode = self._normalize_count_mode(
            options.get("count_mode", defaults.get("count_mode", DEFAULT_COUNT_MODE))
        )
        self.store = TodoistStore(
            max_items=options.get("max_items", DEFAULT_MAX_ITEMS),
            max_text_length=options.get("max_text_length", DEFAULT_MAX_TEXT_LENGTH),
        )

    @staticmethod
    def _normalize_count_mode(value) -> str:
        return value if value in COUNT_MODES else DEFAULT_COUNT_MODE

    # ── Reads ───────────────────────────────────────────────────

    @property
    def todos(self) -> list[dict]:
        return self.store.todos

    @property
    def active_count(self) -> int:
        return self.store.active_count

    @property
    def visible_count(self) -> int:
        return self.store.visible_count

    @property
    def done_count(self) -> int:
        return self.store.done_count

    def count_label(self) -> str:
        return self.store.count_label(self.count_mode)

    def count_text(self) -> str:
        return self.store.count_text()

    def filtered(self, filter_key: str) -> list[dict]:
        return self.store.filtered(filter_key)

    def find(self, todo_id: str) -> dict | None:
        return self.store.find(todo_id)

    def depth_of(self, todo_id: str) -> int:
        return self.store.depth_of(todo_id)

    def is_descendant(self, candidate_id: str, ancestor_id: str) -> bool:
        return self.store.is_descendant(candidate_id, ancestor_id)

    def as_json(self) -> str:
        return json.dumps(self.store.filtered("all"))

    # ── Mutations ───────────────────────────────────────────────

    def add(self, text: str, parent_id: str | None = None) -> bool:
        if not self.store.add(text, parent_id):
            return False
        self.emit("changed")
        return True

    def toggle(self, todo_id: str) -> None:
        self.store.toggle(todo_id)
        self.emit("changed")

    def delete(self, todo_id: str) -> None:
        self.store.delete(todo_id)
        self.emit("changed")

    def edit(self, todo_id: str, text: str) -> bool:
        if not self.store.edit(todo_id, text):
            return False
        self.emit("changed")
        return True

    def clear_completed(self) -> None:
        self.store.clear_completed()
        self.emit("changed")

    def move(self, source_id: str, target_id: str, position: str) -> bool:
        if not self.store.move(source_id, target_id, position):
            return False
        self.emit("changed")
        return True

    def reload(self) -> None:
        self.store.load()
        self.emit("changed")


def get_todoist_service() -> TodoistService:
    """Build the singleton on first use, not at import time."""
    return TodoistService()
