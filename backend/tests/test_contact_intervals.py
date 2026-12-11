from dataclasses import replace
from datetime import datetime, timedelta, timezone
import math
import random
import unittest

from app.contact_intervals import ContactSample, TimeInterval, build_contact_intervals, station_geometry_key
from app.ground_station_visibility import StationGeometry, WGS84_A_KM, evaluate_visibility
from app.orbit import CartesianState


class ContactIntervalsTests(unittest.TestCase):
    def setUp(self):
        self.at = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
        self.station = StationGeometry(0, 0, 0, 0, None)
        self.a = WGS84_A_KM

    def sample(self, seconds, x, y=0, z=0):
        return ContactSample(self.at + timedelta(seconds=seconds), CartesianState(x, y, z))

    def test_short_contact_inside_two_invisible_samples(self):
        station = replace(self.station, max_range_km=600)
        samples = [self.sample(0, self.a+500, -1000), self.sample(100, self.a+500, 1000)]
        self.assertTrue(all(not evaluate_visibility(station, s.position).visible for s in samples))
        product = build_contact_intervals(station, samples, lambda _: 100)
        self.assertEqual(product.coverage, (TimeInterval(samples[0].at, samples[1].at),))
        self.assertEqual(len(product.windows), 1)
        window = product.windows[0]
        half = math.sqrt(600**2 - 500**2) / 20
        self.assertAlmostEqual((window.start-self.at).total_seconds(), 50-half, places=5)
        self.assertAlmostEqual((window.end-self.at).total_seconds(), 50+half, places=5)

    def test_elevation_crossing_and_full_coverage(self):
        station = replace(self.station, min_elevation_deg=45)
        samples = [self.sample(0, self.a+500, 1000), self.sample(100, self.a+500, 0)]
        product = build_contact_intervals(station, samples, lambda _: 100)
        self.assertEqual(len(product.windows), 1)
        self.assertAlmostEqual((product.windows[0].start-self.at).total_seconds(), 50, places=5)
        self.assertEqual(product.windows[0].end, samples[-1].at)

    def test_gap_and_invalid_sample_do_not_become_no_contact_coverage(self):
        samples = [self.sample(0, self.a+500), self.sample(10, self.a+500),
                   self.sample(100, self.a+500), self.sample(110, self.a+500),
                   self.sample(120, math.nan), self.sample(130, self.a+500)]
        product = build_contact_intervals(self.station, samples, lambda _: 10)
        expected = (TimeInterval(samples[0].at,samples[1].at), TimeInterval(samples[2].at,samples[3].at))
        self.assertEqual(product.coverage, expected)
        self.assertEqual(product.windows, expected)

    def test_adjacent_windows_merge_and_blocked_coverage_is_distinct(self):
        samples = [self.sample(t, self.a+500) for t in (0,10,20)]
        product = build_contact_intervals(self.station, samples, lambda _: 10)
        self.assertEqual(product.windows,(TimeInterval(samples[0].at,samples[-1].at),))
        blocked = [self.sample(t, -self.a-500) for t in (0,10,20)]
        product = build_contact_intervals(self.station,blocked,lambda _:10)
        self.assertEqual(len(product.coverage),1)
        self.assertEqual(product.windows,())

    def test_negative_height_obstruction_boundary(self):
        station = replace(self.station,altitude_m=-400)
        samples = [self.sample(0,self.a-.2),self.sample(20,self.a+.2)]
        product=build_contact_intervals(station,samples,lambda _:20)
        self.assertEqual(len(product.windows),1)
        self.assertAlmostEqual((product.windows[0].start-self.at).total_seconds(),10,places=3)
        self.assertEqual(product.windows[0].end,samples[-1].at)

    def test_disabled_never_consumes_samples_and_key_is_physical(self):
        def forbidden():
            raise AssertionError("disabled station consumed a trajectory")
            yield
        self.assertEqual(build_contact_intervals(replace(self.station,enabled=False),forbidden(),lambda _:10).coverage,())
        key=station_geometry_key(self.station)
        self.assertEqual(station_geometry_key(replace(self.station,enabled=False)),key)
        self.assertEqual(station_geometry_key(replace(self.station,latitude_deg=-0.0)),key)
        self.assertNotEqual(station_geometry_key(replace(self.station,min_elevation_deg=10)),key)
        self.assertNotEqual(station_geometry_key(replace(self.station,max_range_km=5000)),key)

    def test_sorted_and_timezone_validation(self):
        with self.assertRaises(ValueError):
            build_contact_intervals(self.station,[self.sample(10,self.a+500),self.sample(0,self.a+500)],lambda _:10)
        with self.assertRaises(ValueError):
            build_contact_intervals(self.station,[ContactSample(self.at.replace(tzinfo=None),CartesianState(self.a+500,0,0))],lambda _:10)

    def test_interval_membership_agrees_with_point_kernel(self):
        rng=random.Random(107)
        for i in range(24):
            station=replace(self.station,min_elevation_deg=rng.choice([0,5,30,75]),
                            max_range_km=rng.choice([None,500,1500,10000]),
                            altitude_m=rng.choice([-400,0,1000]))
            # Cross a wide range of directions near the station, including
            # through-Earth and interior-only intersections.
            start=CartesianState(self.a+rng.uniform(-1000,1500),rng.uniform(-2000,2000),rng.uniform(-1500,1500))
            end=CartesianState(self.a+rng.uniform(-1000,1500),rng.uniform(-2000,2000),rng.uniform(-1500,1500))
            last=self.at+timedelta(seconds=100)
            product=build_contact_intervals(station,[ContactSample(self.at,start),ContactSample(last,end)],lambda _:100)
            for k in range(1,100):
                t=k/100
                instant=self.at+timedelta(seconds=k)
                p=CartesianState(*(a+(b-a)*t for a,b in zip(
                    (start.x_ecef_km,start.y_ecef_km,start.z_ecef_km),
                    (end.x_ecef_km,end.y_ecef_km,end.z_ecef_km))))
                actual=any(w.start<=instant<w.end for w in product.windows)
                self.assertEqual(actual,evaluate_visibility(station,p).visible,(i,k,station))
