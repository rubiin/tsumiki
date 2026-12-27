from fabric.utils import Gdk


def is_escape(event) -> bool:
    """Return whether a GTK3 key event is Escape."""
    return getattr(event, "keyval", None) == Gdk.KEY_Escape


def is_key_activate(event) -> bool:
    """Return whether a GTK3 key event activates a focused control."""
    return getattr(event, "keyval", None) in (
        Gdk.KEY_Return,
        Gdk.KEY_KP_Enter,
        Gdk.KEY_space,
    )


def is_primary_press(event) -> bool:
    """Return whether a GTK3 button event is a primary press."""
    return getattr(event, "button", None) == Gdk.BUTTON_PRIMARY
