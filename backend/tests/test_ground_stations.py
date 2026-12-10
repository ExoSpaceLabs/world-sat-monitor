import unittest
from pydantic import ValidationError
from app.ground_stations_api import GroundStationInput


class GroundStationTests(unittest.TestCase):
    def test_bounds_defaults_and_dateline(self):
        value = GroundStationInput(name="  QA  ", latitude_deg=90, longitude_deg=180, altitude_m=0)
        self.assertEqual(value.name, "QA")
        self.assertEqual(value.longitude_deg, -180)
        self.assertEqual(value.min_elevation_deg, 10)
        self.assertIsNone(value.max_range_km)
        self.assertEqual(value.model_copy(update={"max_range_km": 35786}).max_range_km, 35786)
        self.assertEqual(GroundStationInput(name="GEO", latitude_deg=0, longitude_deg=0, altitude_m=0, max_range_km=35786).max_range_km, 35786)
        self.assertTrue(value.enabled)

    def test_invalid_values(self):
        base = dict(name="QA", latitude_deg=0, longitude_deg=0, altitude_m=0)
        for key, value in [("name", " "), ("latitude_deg", 91), ("longitude_deg", -181),
                           ("altitude_m", float("nan")), ("altitude_m", 100001),
                           ("max_range_km", 0), ("max_range_km", -1), ("max_range_km", 9007199254740992), ("max_range_km", 100.5),
                           ("min_elevation_deg", -1), ("min_elevation_deg", 91),
                           ("latitude_deg", True), ("enabled", "true")]:
            with self.subTest(key=key, value=value), self.assertRaises(ValidationError):
                GroundStationInput(**{**base, key: value})
