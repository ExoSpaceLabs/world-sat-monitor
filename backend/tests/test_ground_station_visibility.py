from dataclasses import replace
import math
import unittest

from app.ground_station_visibility import StationGeometry, evaluate_visibility, station_ecef
from app.orbit import CartesianState


class GroundStationVisibilityTests(unittest.TestCase):
    def setUp(self):
        self.station = StationGeometry(0, 0, 0, 10, 1000)
        self.a = 6378.137

    def test_equator_zenith_and_range_rate(self):
        result = evaluate_visibility(self.station, CartesianState(self.a + 500, 0, 0), (2, 7, 0))
        self.assertTrue(result.visible)
        self.assertIsNone(result.azimuth_deg)
        self.assertAlmostEqual(result.elevation_deg, 90)
        self.assertAlmostEqual(result.range_km, 500)
        self.assertAlmostEqual(result.range_rate_km_s, 2)

    def test_elevation_azimuth_and_inclusive_limits(self):
        # Independent local equatorial basis: east = +Y, north = +Z, up = +X.
        state = CartesianState(self.a + 500, 500 * math.sqrt(3), 0)
        result = evaluate_visibility(replace(self.station, min_elevation_deg=30), state)
        self.assertTrue(result.visible)
        self.assertAlmostEqual(result.azimuth_deg, 90)
        self.assertAlmostEqual(result.elevation_deg, 30)
        self.assertAlmostEqual(result.range_km, 1000)
        self.assertEqual(evaluate_visibility(replace(self.station, min_elevation_deg=31), state).reason, "below_elevation_mask")
        self.assertEqual(evaluate_visibility(replace(self.station, max_range_km=999), state).reason, "beyond_nominal_range")
        north = evaluate_visibility(self.station, CartesianState(self.a + 500, 0, 500))
        self.assertAlmostEqual(north.azimuth_deg, 0)
        self.assertAlmostEqual(north.elevation_deg, 45)

    def test_horizon_tangent_and_earth_obstruction(self):
        station = replace(self.station, min_elevation_deg=0)
        self.assertTrue(evaluate_visibility(station, CartesianState(self.a, 500, 0)).visible)
        self.assertEqual(evaluate_visibility(station, CartesianState(-self.a - 500, 0, 0)).reason, "earth_obstructed")
        self.assertEqual(evaluate_visibility(station, CartesianState(0, 0, 0)).reason, "earth_obstructed")

    def test_poles_dateline_and_negative_ellipsoid_height(self):
        pole = replace(self.station, latitude_deg=90, longitude_deg=179)
        self.assertAlmostEqual(station_ecef(pole)[2], 6356.752314245, places=8)
        self.assertTrue(evaluate_visibility(pole, CartesianState(0, 0, 6856.752314245)).visible)
        dateline = replace(self.station, longitude_deg=-180)
        self.assertTrue(evaluate_visibility(dateline, CartesianState(-self.a - 500, 0, 0)).visible)
        below = replace(self.station, altitude_m=-400)
        result = evaluate_visibility(below, CartesianState(self.a + 500, 0, 0))
        self.assertTrue(result.visible)
        self.assertAlmostEqual(result.range_km, 500.4)

    def test_disabled_invalid_and_coincident(self):
        target = CartesianState(self.a + 500, 0, 0)
        self.assertEqual(evaluate_visibility(replace(self.station, enabled=False), target).reason, "station_disabled")
        self.assertEqual(evaluate_visibility(self.station, CartesianState(math.nan, 0, 0)).reason, "invalid_position")
        self.assertEqual(evaluate_visibility(self.station, CartesianState(*station_ecef(self.station))).reason, "invalid_position")
        self.assertIsNone(evaluate_visibility(self.station, target, (math.nan, 0, 0)).range_rate_km_s)
        with self.assertRaises(ValueError):
            replace(self.station, min_elevation_deg=91)

    def test_unlimited_and_geostationary_range(self):
        geo = CartesianState(self.a + 35786, 0, 0)
        self.assertEqual(evaluate_visibility(replace(self.station,max_range_km=5000),geo).reason,"beyond_nominal_range")
        self.assertTrue(evaluate_visibility(replace(self.station,max_range_km=35786),geo).visible)
        self.assertTrue(evaluate_visibility(replace(self.station,max_range_km=None),geo).visible)
        self.assertTrue(evaluate_visibility(replace(self.station,max_range_km=None),CartesianState(self.a+384400,0,0)).visible)
        self.assertEqual(evaluate_visibility(replace(self.station,max_range_km=None),CartesianState(-self.a-500,0,0)).reason,"earth_obstructed")
        with self.assertRaises(ValueError):
            replace(self.station,max_range_km=0)
