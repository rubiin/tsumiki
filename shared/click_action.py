"""Parser, per-toplevel registry and dispatcher for ``dropdown:<name>`` actions."""

import re
from dataclasses import dataclass
from typing import Any

from fabric.utils import Gdk, logger

DROPDOWN_PREFIX = "dropdown:"
CLICK_SLOTS = ("left_click", "right_click", "middle_click", "scroll_up", "scroll_down")
BUTTON_SLOTS = {1: "left_click", 2: "middle_click", 3: "right_click"}

_NAME_RE = re.compile(r"[\w-]+")
_ENTRIES: list["PopoverEntry"] = []


@dataclass
class PopoverEntry:
    """A registered popover: its dropdown name and owning widget."""

    name: str
    owner: Any


def dropdown_target(action: object) -> str | None:
    """Return the target name of a valid ``dropdown:X``, else *None*; never raises."""
    if not isinstance(action, str) or not action.startswith(DROPDOWN_PREFIX):
        return None
    name = action[len(DROPDOWN_PREFIX) :]
    return name if _NAME_RE.fullmatch(name) else None


def _toplevel(widget: Any) -> Any:
    try:
        toplevel = widget.get_toplevel()
    except Exception:
        return widget
    return widget if toplevel is None else toplevel


def _same_toplevel(left: Any, right: Any) -> bool:
    if left is right:
        return True
    try:
        return bool(left == right)
    except Exception:
        return False


def _unknown_message(name: object) -> str:
    return f"Unknown dropdown:{name}: no popover registered on this bar"


def register_popover(owner: Any, name: str) -> None:
    """Register *owner* under *name*; the scope is resolved later, at click time."""
    if owner is None or not isinstance(name, str) or not _NAME_RE.fullmatch(name):
        logger.warning(f"Invalid popover registration: name={name!r}")
        return
    if any(entry.owner is owner and entry.name == name for entry in _ENTRIES):
        return
    scope = _toplevel(owner)
    if any(
        entry.name == name and _same_toplevel(_toplevel(entry.owner), scope)
        for entry in _ENTRIES
    ):
        logger.warning(
            f"Duplicate popover name {name!r} on this bar; first registration wins"
        )
    _ENTRIES.append(PopoverEntry(name=name, owner=owner))


def unregister_popover(owner: Any, name: str) -> None:
    """Remove only entries owned by *owner* under *name*."""
    _ENTRIES[:] = [
        entry
        for entry in _ENTRIES
        if not (entry.owner is owner and entry.name == name)
    ]


def _resolve(name: str, trigger: Any, *, warn_unknown: bool) -> PopoverEntry | None:
    scope = _toplevel(trigger)
    matches = [
        entry
        for entry in _ENTRIES
        if entry.name == name and _same_toplevel(_toplevel(entry.owner), scope)
    ]
    if not matches:
        if warn_unknown:
            logger.warning(_unknown_message(name))
        return None
    if len(matches) > 1:
        logger.warning(
            f"Duplicate popover name {name!r} on this bar; first registration wins"
        )
    return matches[0]


def resolve_popover(name: str, trigger: Any) -> PopoverEntry | None:
    """Return the first entry for *name* on *trigger*'s toplevel, else *None*."""
    return _resolve(name, trigger, warn_unknown=True)


def dispatch_dropdown_action(trigger: Any, action: object) -> bool:
    """Handle one configured value; True means legacy for this trigger is replaced."""
    if action in (None, ""):
        return False
    if not isinstance(action, str) or not action.startswith(DROPDOWN_PREFIX):
        logger.warning(
            f"Invalid click action {action!r}: expected '' or 'dropdown:<name>'"
        )
        return True
    name = action[len(DROPDOWN_PREFIX) :]
    if not _NAME_RE.fullmatch(name):
        logger.warning(
            f"Invalid click action {action!r}: expected '' or 'dropdown:<name>'"
        )
        return True
    entry = _resolve(name, trigger, warn_unknown=False)
    if entry is None:
        logger.warning(_unknown_message(name))
        return True
    toggle = getattr(entry.owner, "toggle_popover", None)
    if not callable(toggle):
        logger.warning(f"Dropdown target {name!r} has no callable toggle_popover()")
        return True
    toggle()
    return True


def dispatch_dropdown(trigger: Any, slot: str) -> bool:
    """Dispatch ``trigger.config[slot]``; invalid slots warn and return False."""
    if slot not in CLICK_SLOTS:
        logger.warning(f"Invalid click slot {slot!r}")
        return False
    config = getattr(trigger, "config", None)
    action = config.get(slot, "") if isinstance(config, dict) else ""
    return dispatch_dropdown_action(trigger, action)


def button_slot(event: Any) -> str | None:
    """Map a button-press event (1/2/3) to its slot, else *None*."""
    try:
        return BUTTON_SLOTS.get(getattr(event, "button", None))
    except TypeError:
        return None


def scroll_slot(event: Any) -> str | None:
    """Map a scroll event to ``scroll_up``/``scroll_down``; horizontal is *None*."""
    direction = getattr(event, "direction", None)
    if direction is None:
        return None
    try:
        if direction == Gdk.ScrollDirection.SMOOTH:
            _, _dx, dy = event.get_scroll_deltas()
            if dy < 0:
                return "scroll_up"
            if dy > 0:
                return "scroll_down"
            return None
        if direction == Gdk.ScrollDirection.UP:
            return "scroll_up"
        if direction == Gdk.ScrollDirection.DOWN:
            return "scroll_down"
    except Exception:
        return None
    return None


def popover_click_defaults(
    popover_name: str, *, conflicted: bool = False
) -> dict[str, str]:
    """Default click-action config for a popover widget."""
    target = f"{DROPDOWN_PREFIX}{popover_name}" if popover_name else ""
    return {
        "left_click": target,
        "right_click": "",
        "middle_click": "",
    }
