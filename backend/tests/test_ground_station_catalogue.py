from datetime import datetime, timezone
import unittest
from pydantic import ValidationError
from app.ground_station_catalogue import CatalogueStation, CataloguePage
from app.ground_stations_api import GroundStationInput, GroundStationActivation


class GroundStationCatalogueTests(unittest.TestCase):
    def record(self, **changes):
        return CatalogueStation(**{
            "provider":"fixture", "provider_station_id":"A-1", "name":" Site ",
            "latitude_deg":20, "longitude_deg":180, "altitude_m":100,
            "fetched_at":datetime.now(timezone.utc), "source_url":"https://example.invalid/stations/A-1",
            **changes,
        })

    def test_unknown_constraints_keep_provenance(self):
        record = self.record()
        self.assertEqual(record.name, "Site")
        self.assertEqual(record.longitude_deg, -180)
        self.assertTrue(record.importable)
        self.assertEqual(record.registry_fields()["min_elevation_deg"], 0)
        self.assertIsNone(record.registry_fields()["max_range_km"])
        self.assertIsNone(record.provenance()["reported_min_elevation_deg"])
        self.assertEqual(record.provenance()["elevation_policy"], "geometric_horizon")
        self.assertEqual(record.provenance()["range_policy"], "unspecified")
        known = self.record(min_elevation_deg=12, max_range_km=9000)
        self.assertEqual(known.registry_fields()["min_elevation_deg"], 12)
        self.assertEqual(known.provenance()["reported_max_range_km"], 9000)

    def test_missing_height_is_discoverable_not_importable(self):
        record = self.record(altitude_m=None)
        self.assertFalse(record.importable)
        with self.assertRaisesRegex(ValueError, "ellipsoid height"):
            record.registry_fields()

    def test_invalid_source_definitions(self):
        for changes in ({"provider":"CUSTOM!"}, {"provider_station_id":" "}, {"latitude_deg":91},
                        {"altitude_m":float("inf")}, {"fetched_at":datetime(2026,1,1)},
                        {"source_url":"file:///tmp/station"}, {"metadata":{"x":"x"*33000}},
                        {"enabled":True}, {"max_range_km":0}):
            with self.subTest(changes=list(changes)), self.assertRaises(ValidationError):
                self.record(**changes)
        with self.assertRaises(ValidationError):
            CataloguePage(stations=[self.record()]*101)

    def test_user_models_reject_source_or_geometry_in_activation(self):
        with self.assertRaises(ValidationError):
            GroundStationInput(name="spoof",latitude_deg=0,longitude_deg=0,altitude_m=0,origin="provider")
        with self.assertRaises(ValidationError):
            GroundStationActivation(enabled=True,latitude_deg=0)
        with self.assertRaises(ValidationError):
            GroundStationActivation(enabled="true")
