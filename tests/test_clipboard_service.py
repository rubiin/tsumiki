import unittest
from unittest import mock

from services.clipboard import ClipboardService


class FakeClipboard:
    """In-memory stand-in for `Gtk.Clipboard`."""

    def __init__(self, text=None):
        self.text = text
        self.owner_change = None
        self.stores = 0

    def connect(self, signal, callback):
        if signal == "owner-change":
            self.owner_change = callback
        return 1

    def wait_for_text(self):
        return self.text

    def set_text(self, text, _length):
        self.text = text
        self.emit_owner_change()

    def clear(self):
        self.text = None
        self.emit_owner_change()

    def store(self):
        self.stores += 1

    def emit_owner_change(self):
        if self.owner_change is not None:
            self.owner_change(self, None)


class ClipboardServiceTest(unittest.TestCase):
    """System clipboard operations without requiring a display server."""

    def test_get_text_returns_clipboard_text_or_empty_string(self):
        self.assertEqual("hello", ClipboardService(FakeClipboard("hello")).get_text())
        self.assertEqual("", ClipboardService(FakeClipboard(None)).get_text())

    def test_set_text_writes_and_stores_text(self):
        clipboard = FakeClipboard()
        ClipboardService(clipboard).set_text("hello")
        self.assertEqual("hello", clipboard.text)
        self.assertEqual(1, clipboard.stores)

    def test_clear_clears_clipboard(self):
        clipboard = FakeClipboard("hello")
        ClipboardService(clipboard).clear()
        self.assertIsNone(clipboard.text)

    def test_changed_is_emitted_when_clipboard_owner_changes(self):
        clipboard = FakeClipboard()
        service = ClipboardService(clipboard)
        changes = []
        service.connect("changed", lambda *_: changes.append(True))
        clipboard.emit_owner_change()
        self.assertEqual([True], changes)


class ClipboardHistoryTest(unittest.TestCase):
    """Clipboard history operations are owned by `ClipboardService`."""

    def make_service(self):
        return ClipboardService(FakeClipboard())

    def test_list_history_returns_nonempty_entries_without_html_metadata(self):
        def run(_argv, callback, *, stdin=None):
            callback(
                True,
                b"1\thello\n\n2\t<meta http-equiv=\"content-type\" ...>\n3\timage",
                b"",
            )

        received = []
        with mock.patch(
            "services.clipboard.process.run_command_bytes_async", side_effect=run
        ):
            self.make_service().list_history(received.append)

        self.assertEqual(["1\thello", "3\timage"], received[0])

    def test_list_history_returns_empty_list_on_failure(self):
        def run(_argv, callback, *, stdin=None):
            callback(False, b"1\thello", b"failed")

        received = []
        with mock.patch(
            "services.clipboard.process.run_command_bytes_async", side_effect=run
        ):
            self.make_service().list_history(received.append)

        self.assertEqual([[]], received)

    def test_decode_item_returns_decoded_bytes_or_empty_bytes(self):
        calls = []

        def run(argv, callback, *, stdin=None):
            calls.append(argv)
            callback(True, b"\x89PNG", b"")

        received = []
        with mock.patch(
            "services.clipboard.process.run_command_bytes_async", side_effect=run
        ):
            self.make_service().decode_item("42", received.append)

        self.assertEqual([["cliphist", "decode", "42"]], calls)
        self.assertEqual([b"\x89PNG"], received)

    def test_decode_item_returns_empty_bytes_on_failure(self):
        def run(_argv, callback, *, stdin=None):
            callback(False, b"partial", b"failed")

        received = []
        with mock.patch(
            "services.clipboard.process.run_command_bytes_async", side_effect=run
        ):
            self.make_service().decode_item("42", received.append)

        self.assertEqual([b""], received)

    def test_paste_item_decodes_and_copies_bytes(self):
        calls = []

        def run(argv, callback, *, stdin=None):
            calls.append((argv, stdin))
            if argv[0] == "cliphist":
                callback(True, b"content", b"")
            else:
                callback(True, b"", b"")

        done = []
        with mock.patch(
            "services.clipboard.process.run_command_bytes_async", side_effect=run
        ):
            self.make_service().paste_item("42", done.append)

        self.assertEqual(
            [(["cliphist", "decode", "42"], None), (["wl-copy"], b"content")], calls
        )
        self.assertEqual([True], done)

    def test_paste_item_does_not_copy_empty_or_failed_decode(self):
        calls = []

        def run(argv, callback, *, stdin=None):
            calls.append(argv)
            callback(True, b"", b"")

        done = []
        with mock.patch(
            "services.clipboard.process.run_command_bytes_async", side_effect=run
        ):
            self.make_service().paste_item("42", done.append)

        self.assertEqual([["cliphist", "decode", "42"]], calls)
        self.assertEqual([False], done)

    def test_delete_item_deletes_history_entry(self):
        calls = []

        def run(argv, callback, *, stdin=None):
            calls.append(argv)
            callback(True, b"", b"")

        done = []
        with mock.patch(
            "services.clipboard.process.run_command_bytes_async", side_effect=run
        ):
            self.make_service().delete_item("42", done.append)

        self.assertEqual([["cliphist", "delete", "42"]], calls)
        self.assertEqual([True], done)

    def test_clear_history_wipes_history(self):
        calls = []

        def run(argv, callback, *, stdin=None):
            calls.append(argv)
            callback(True, b"", b"")

        done = []
        with mock.patch(
            "services.clipboard.process.run_command_bytes_async", side_effect=run
        ):
            self.make_service().clear_history(done.append)

        self.assertEqual([["cliphist", "wipe"]], calls)
        self.assertEqual([True], done)

    def test_image_content_classification(self):
        service = self.make_service()
        self.assertTrue(service.is_image_data("\x89PNG..."))
        self.assertTrue(service.is_image_data("data:image/png;base64,x"))
        self.assertTrue(service.is_file_image("file:///tmp/a.png"))
        self.assertFalse(service.is_file_image("file:///tmp/a.txt"))
        self.assertFalse(service.is_image_data("hello"))


if __name__ == "__main__":
    unittest.main()
