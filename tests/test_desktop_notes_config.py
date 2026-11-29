import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from modules.desktop_notes import DesktopNotes
from shared.widget_container import BaseWindow
from utils.constants import DEFAULT_CONFIG


class DesktopNotesHeightTest(unittest.TestCase):
    """The configured height applies to restored and newly created notes."""

    def test_default_height_matches_schema(self):
        schema = json.loads(Path("tsumiki.schema.json").read_text(encoding="utf-8"))
        height = schema["properties"]["modules"]["properties"]["desktop_notes"][
            "properties"
        ]["note_height"]
        self.assertEqual(height["default"], 180)
        self.assertEqual(DEFAULT_CONFIG["modules"]["desktop_notes"]["note_height"], 180)

    def test_note_height_is_used_for_restored_and_new_notes(self):
        for height, expected in ((None, 180), (260, 260)):
            with self.subTest(height=height):
                restored = {"id": "one", "x": 10, "y": 20, "text": "old"}
                new = {"id": "two", "x": 30, "y": 40, "text": "new"}
                store = Mock()
                store.for_monitor.return_value = [restored]
                store.add.return_value = new
                settings = {"note_width": 240}
                if height is not None:
                    settings["note_height"] = height
                config = {"modules": {"desktop_notes": settings}}
                with (
                    patch.object(BaseWindow, "__init__", return_value=None),
                    patch.object(DesktopNotes, "connect"),
                    patch("modules.desktop_notes.note_service", store),
                    patch(
                        "modules.desktop_notes._monitor_name", return_value="monitor"
                    ),
                    patch("modules.desktop_notes.tooltips_enabled", return_value=False),
                ):
                    desktop = DesktopNotes(config)
                    desktop.notes.add_note(30, 40)
                self.assertEqual(len(desktop.notes.widgets), 2)
                for note in desktop.notes.widgets:
                    with self.subTest(note=note.note["id"]):
                        self.assertEqual(
                            note.text_view.get_size_request(), (240, expected)
                        )


if __name__ == "__main__":
    unittest.main()
