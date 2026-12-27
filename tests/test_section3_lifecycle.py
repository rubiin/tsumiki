import unittest
from unittest.mock import Mock

from utils.singleton import SingletonMixin


class LifecycleSingleton(SingletonMixin):
    """Test-only singleton with an initialization counter."""

    def __init__(self):
        if self._init_once():
            self.initialized = 1
        else:
            self.initialized += 1


class SingletonResetTest(unittest.TestCase):
    """Test explicit singleton reset lifecycle."""

    def setUp(self):
        LifecycleSingleton.reset_instance()

    def tearDown(self):
        LifecycleSingleton.reset_instance()

    def test_reset_forgets_instance_and_initialization(self):
        first = LifecycleSingleton()
        second = LifecycleSingleton()
        self.assertIs(first, second)
        first.reset_instance()
        third = LifecycleSingleton()
        self.assertIsNot(first, third)
        self.assertEqual(third.initialized, 1)


class OSDFadeTimerTest(unittest.TestCase):
    """Test OSD fade uses a keyed teardown-owned timer."""

    def test_schedule_key_replaces_raw_timeout(self):
        osd = Mock()
        osd._schedule_repeater = Mock(return_value=True)

        from modules.osd import OSDContainer

        OSDContainer._schedule_osd_fade(osd)

        osd._schedule_repeater.assert_called_once_with(
            "osd-fade",
            16,
            osd._advance_osd_fade,
        )


if __name__ == "__main__":
    unittest.main()
