from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.settings_store import AppSettings, JsonSettingsStore


class JsonSettingsStoreTests(unittest.TestCase):
    def test_creates_defaults_and_persists_object_and_group_changes(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "settings.json"
            store = JsonSettingsStore(path)
            defaults = store.ensure()
            self.assertTrue(path.exists())
            self.assertEqual(defaults.version, 7)
            self.assertEqual(defaults.map.themed_base_color, "#041018")
            self.assertEqual(defaults.orbit.path.prediction_hours, 6)
            self.assertEqual(defaults.orbit.path.mode, "ground")
            self.assertEqual(defaults.group_orbit.marker_placement, "orbit")
            self.assertFalse(defaults.group_orbit.show_satellite_names)
            self.assertFalse(defaults.group_orbit.direction_vector_enabled)
            self.assertEqual(defaults.group_orbit.prediction_hours, 3)
            self.assertEqual(defaults.group_orbit.step_seconds, 120)

            changed = defaults.model_copy(deep=True)
            changed.orbit.path.mode = "orbit"
            changed.orbit.path.prediction_hours = 48
            changed.group_orbit.marker_placement = "nadir"
            changed.group_orbit.show_satellite_names = True
            changed.group_orbit.direction_vector_enabled = True
            changed.group_orbit.prediction_hours = 4
            changed.group_orbit.step_seconds = 180
            store.save(changed)

            reloaded = store.load()
            self.assertEqual(reloaded.orbit.path.mode, "orbit")
            self.assertEqual(reloaded.orbit.path.prediction_hours, 48)
            self.assertEqual(reloaded.group_orbit.marker_placement, "nadir")
            self.assertTrue(reloaded.group_orbit.show_satellite_names)
            self.assertTrue(reloaded.group_orbit.direction_vector_enabled)
            self.assertEqual(reloaded.group_orbit.prediction_hours, 4)
            self.assertEqual(reloaded.group_orbit.step_seconds, 180)

    def test_reset_rewrites_default_values(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "settings.json"
            store = JsonSettingsStore(path)
            changed = AppSettings()
            changed.map.basemap = "street"
            changed.orbit.path.enabled = False
            changed.group_orbit.marker_placement = "nadir"
            changed.group_orbit.prediction_hours = 8
            store.save(changed)
            reset = store.reset()
            self.assertEqual(reset.map.basemap, "dark")
            self.assertTrue(reset.orbit.path.enabled)
            self.assertEqual(reset.group_orbit.marker_placement, "orbit")
            self.assertEqual(reset.group_orbit.prediction_hours, 3)

    def test_migrates_legacy_satellite_settings_and_adds_group_orbit(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "settings.json"
            path.write_text(json.dumps({
                "version": 1,
                "map": {"basemap": "street", "space_environment": True, "shadow_opacity": 0.55, "debug": False, "time_scale": 1},
                "satellite": {
                    "position_update_ms": 700,
                    "path": {"enabled": True, "history_minutes": 120, "prediction_hours": 24, "resolution_seconds": 30, "refresh_seconds": 15},
                },
            }), encoding="utf-8")
            migrated = JsonSettingsStore(path).load()
            self.assertEqual(migrated.version, 7)
            self.assertEqual(migrated.orbit.position_update_ms, 700)
            self.assertEqual(migrated.orbit.path.prediction_hours, 24)
            self.assertEqual(migrated.group_orbit.marker_placement, "orbit")
            self.assertEqual(migrated.group_orbit.prediction_hours, 3)
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(raw["version"], 7)
            self.assertIn("group_orbit", raw)
            self.assertNotIn("satellite", raw)

    def test_migrates_version_six_without_overwriting_existing_preferences(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "settings.json"
            path.write_text(json.dumps({
                "version": 6,
                "map": {"basemap": "dark", "themed_base_color": "#01080d", "themed_contrast": 0.18, "space_environment": False, "shadow_opacity": 0.4, "debug": True, "time_scale": 10},
                "orbit": {"direction_vector_enabled": False, "position_update_ms": 600, "path": {"enabled": True, "mode": "orbit", "history_minutes": 60, "prediction_hours": 12, "resolution_seconds": 20, "refresh_seconds": 10}},
                "group_orbit": {"position_update_ms": 1500, "prediction_hours": 4, "step_seconds": 180, "refresh_seconds": 75},
            }), encoding="utf-8")
            migrated = JsonSettingsStore(path).load()
            self.assertEqual(migrated.version, 7)
            self.assertEqual(migrated.map.themed_base_color, "#01080d")
            self.assertFalse(migrated.map.space_environment)
            self.assertFalse(migrated.orbit.direction_vector_enabled)
            self.assertEqual(migrated.orbit.path.mode, "orbit")
            self.assertEqual(migrated.group_orbit.position_update_ms, 1500)
            self.assertEqual(migrated.group_orbit.marker_placement, "orbit")
            self.assertFalse(migrated.group_orbit.show_satellite_names)
            self.assertFalse(migrated.group_orbit.direction_vector_enabled)


    def test_ground_station_display_preferences_migrate_independently(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "settings.json"
            raw = AppSettings().model_dump(mode="json")
            raw["map"].pop("ground_station_hidden_cone_ids")
            raw["map"].pop("ground_station_hidden_marker_ids")
            raw["map"].pop("ground_station_contacts_visible")
            raw["map"].pop("ground_station_volume_opacity")
            raw["map"].pop("ground_station_render_extent_km")
            raw["map"]["ground_station_cone_range_km"] = 4500
            raw["map"]["ground_station_cones_visible"] = True
            path.write_text(json.dumps(raw), encoding="utf-8")
            store = JsonSettingsStore(path)
            saved = store.load()
            self.assertTrue(saved.map.ground_station_cones_visible)
            self.assertEqual(saved.map.ground_station_hidden_cone_ids, [])
            self.assertNotIn("ground_station_cone_range_km", saved.map.model_dump())
            self.assertEqual(saved.map.ground_station_hidden_marker_ids, [])
            self.assertFalse(saved.map.ground_station_contacts_visible)
            saved.map.ground_station_contacts_visible = True
            saved.map.ground_station_hidden_marker_ids = [17]
            saved.map.ground_station_hidden_cone_ids = [42]
            self.assertEqual(saved.map.ground_station_render_extent_km,5000)
            saved.map.ground_station_volume_opacity = 0.35
            saved.map.ground_station_render_extent_km = 10000
            store.save(saved)
            self.assertEqual(store.load().map.ground_station_hidden_cone_ids, [42])
            self.assertEqual(store.load().map.ground_station_hidden_marker_ids, [17])
            self.assertTrue(store.load().map.ground_station_contacts_visible)
            self.assertAlmostEqual(store.load().map.ground_station_volume_opacity, 0.35)
            self.assertEqual(store.load().map.ground_station_render_extent_km,10000)


if __name__ == "__main__":
    unittest.main()
