"""Wheel handling for the ambient sound tiles and panel button."""

import unittest

from fabric.utils import Gdk

from widgets.ambient_sounds import _scroll_sign


class ScrollSignTest(unittest.TestCase):
    """Discrete wheels set only ``direction``; touchpads set deltas."""

    class Event:
        def __init__(self, direction=Gdk.ScrollDirection.SMOOTH, delta_y=0.0):
            self.direction = direction
            self.delta_y = delta_y

        def get_scroll_deltas(self):
            return True, 0.0, self.delta_y

    def test_discrete_wheel_uses_direction(self):
        up = self.Event(Gdk.ScrollDirection.UP)
        down = self.Event(Gdk.ScrollDirection.DOWN)

        self.assertEqual(1, _scroll_sign(up))
        self.assertEqual(-1, _scroll_sign(down))

    def test_smooth_scroll_uses_delta_sign(self):
        self.assertEqual(-1, _scroll_sign(self.Event(delta_y=2.5)))
        self.assertEqual(1, _scroll_sign(self.Event(delta_y=-2.5)))

    def test_zero_scroll_is_ignored(self):
        self.assertEqual(0, _scroll_sign(self.Event(delta_y=0.0)))


if __name__ == "__main__":
    unittest.main()
