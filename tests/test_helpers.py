import unittest

from tests.helpers import FakeSignalSource


class FakeSignalSourceTest(unittest.TestCase):
    """The shared signal source can fire and disconnect handlers by id."""

    def test_disconnect_stops_future_signal_delivery(self):
        source = FakeSignalSource()
        received = []
        handler_id = source.connect("changed", lambda *_: received.append(True))

        source.fire("changed")
        source.disconnect(handler_id)
        source.fire("changed")

        self.assertEqual([True], received)


if __name__ == "__main__":
    unittest.main()
