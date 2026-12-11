"""Tests for the ambient sounds state layer ported from ``ambientSound``."""

import json
import os
import tempfile
import unittest
from unittest import mock

from services.ambient_sounds import DEFAULT_PRESET, AmbientSoundsStore
from utils.functions import write_json_file


class AmbientSoundsStoreTest(unittest.TestCase):
    """Load, mutate and persist the ambient sounds JSON file."""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.path = os.path.join(self._tmpdir.name, "ambient_sounds.json")

        # Persist inline so a test reads exactly what the store just wrote.
        patcher = mock.patch(
            "services.ambient_sounds.write_json_file",
            side_effect=lambda path, data: write_json_file(path, data, sync=True),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def make_store(self, default_volume: int = 100) -> AmbientSoundsStore:
        return AmbientSoundsStore(path=self.path, default_volume=default_volume)

    def write_state(self, data: dict) -> None:
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)

    def read_state(self) -> dict:
        with open(self.path, encoding="utf-8") as handle:
            return json.load(handle)

    def test_missing_file_seeds_the_default_preset(self):
        store = self.make_store()

        self.assertEqual([DEFAULT_PRESET], store.presets)
        self.assertEqual("Relaxing Rain", store.selected_preset)
        self.assertEqual(100, store.master_volume)
        self.assertEqual(["stopAll"], store.when_done_actions)

    def test_master_volume_uses_default_then_clamps(self):
        self.assertEqual(70, self.make_store(default_volume=70).master_volume)

        store = self.make_store(default_volume=70)
        self.assertEqual(0, store.set_master_volume(-20))
        self.assertEqual(0, store.set_master_volume("nonsense"))
        self.assertEqual(42, store.set_master_volume(42))

    def test_sound_volumes_round_trip(self):
        store = self.make_store(default_volume=60)
        store.set_sound_volume("rain", 30)
        store.set_sound_volume("wind", 140)

        saved = self.read_state()
        self.assertEqual({"rain": 30, "wind": 100}, saved["soundVolumes"])

        reloaded = self.make_store(default_volume=60)
        self.assertEqual(30, reloaded.sound_volume("rain"))
        self.assertEqual(100, reloaded.sound_volume("wind"))
        self.assertEqual(60, reloaded.sound_volume("birds"))

    def test_unknown_sounds_and_state_are_dropped(self):
        self.write_state(
            {
                "masterVolume": 50,
                "presets": [
                    {
                        "name": "Mix",
                        "sounds": ["rain", "nope", "acoustic-guitar"],
                        "volume": 40,
                    }
                ],
                "soundVolumes": {"rain": 20, "nope": 50},
                "whenDoneActions": ["mute", "selfDestruct"],
            }
        )

        store = self.make_store()

        self.assertEqual(["rain", "guitar"], store.presets[0]["sounds"])
        self.assertEqual({"rain": 20}, store.sound_volumes)
        self.assertEqual(["mute"], store.when_done_actions)

    def test_add_preset_rejects_empty_or_unknown_sounds(self):
        store = self.make_store()

        self.assertFalse(store.add_preset("Empty", [], 50))
        self.assertFalse(store.add_preset("Bogus", ["nope"], 50))
        self.assertEqual(["Relaxing Rain"], store.preset_names())

    def test_preset_names_are_unique_case_insensitively(self):
        store = self.make_store()

        self.assertFalse(store.add_preset("relaxing rain", ["rain"], 50))
        self.assertTrue(store.add_preset("Night", ["rain", "wind"], 50))
        self.assertFalse(store.add_preset("NIGHT", ["rain"], 50))
        self.assertEqual(["Relaxing Rain", "Night"], store.preset_names())

    def test_empty_presets_are_dropped_on_load(self):
        self.write_state(
            {
                "presets": [
                    {"name": "Broken", "sounds": [], "volume": 40},
                    {"name": "Mix", "sounds": ["rain"], "volume": 40},
                ]
            }
        )

        store = self.make_store()

        self.assertEqual(["Mix"], store.preset_names())
        self.assertEqual("Mix", store.selected_preset)

    def test_preset_crud(self):
        store = self.make_store()

        self.assertTrue(store.rename_preset("Relaxing Rain", "Rainy"))
        self.assertIsNone(store.find_preset("Relaxing Rain"))
        self.assertIsNotNone(store.find_preset("rainy"))

        self.assertTrue(store.overwrite_preset("Rainy", ["storm"], 30))
        self.assertEqual(["storm"], store.find_preset("Rainy")["sounds"])

        self.assertTrue(store.delete_preset("Rainy"))
        self.assertEqual([], store.presets)

    def test_when_done_actions_keep_one_action_per_group(self):
        store = self.make_store()

        store.toggle_when_done("mute")
        self.assertEqual(["mute"], store.when_done_actions)

        store.toggle_when_done("lock")
        self.assertEqual(["mute", "lock"], store.when_done_actions)

        store.toggle_when_done("suspend")
        self.assertEqual(["mute", "suspend"], store.when_done_actions)

        store.toggle_when_done("mute")
        store.toggle_when_done("suspend")
        self.assertEqual(["stopAll"], store.when_done_actions)

    def test_unreadable_file_falls_back_to_defaults(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("not json")

        store = self.make_store()

        self.assertEqual([DEFAULT_PRESET], store.presets)

    def test_save_writes_the_runtime_keys(self):
        store = self.make_store(default_volume=80)
        with mock.patch("services.ambient_sounds.write_json_file") as write:
            store.set_master_volume(55)

        write.assert_called_once()
        _path, data = write.call_args.args
        self.assertEqual(self.path, _path)
        self.assertEqual(
            {
                "version",
                "masterVolume",
                "isMuted",
                "selectedPreset",
                "presets",
                "soundVolumes",
                "whenDoneActions",
            },
            set(data),
        )
        self.assertEqual(55, data["masterVolume"])


if __name__ == "__main__":
    unittest.main()
