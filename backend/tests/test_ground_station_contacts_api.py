from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import patch

from pydantic import ValidationError

from app.ground_station_contacts_api import ContactSelection, build_contact_snapshot, current_contacts
from app.ground_station_visibility import WGS84_A_KM, evaluate_visibility


class ContactSnapshotTests(TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.selection = ContactSelection(station_ids=[1, 2, 3, 99], satellite_ids=[10, 11, 12, 13, 14, 99], at=self.now)
        self.station = dict(id=1, name="zenith", latitude_deg=0., longitude_deg=0.,
                            altitude_m=0., min_elevation_deg=10., max_range_km=None, enabled=True)
        self.state = dict(id=10, name="fixture", norad_id="10", active=True,
                          run_id="run", generated_at=self.now, source_element_set_id=7,
                          is_mock=False, element_epoch=self.now, element_source="fixture", step_seconds=60, sampling_policy={},
                          before_time=self.now-timedelta(seconds=10), after_time=self.now+timedelta(seconds=10),
                          before_x_ecef_km=WGS84_A_KM+490, before_y_ecef_km=0., before_z_ecef_km=0.,
                          after_x_ecef_km=WGS84_A_KM+510, after_y_ecef_km=0., after_z_ecef_km=0.)

    def test_selection_validation(self):
        for stations, satellites, at in [([], [1], self.now), ([0], [1], self.now),
                ([True], [1], self.now), ([1], ["1"], self.now),
                ([1], [1], self.now.replace(tzinfo=None)),
                (list(range(1, 101)), list(range(1, 101)), self.now)]:
            with self.subTest(stations=stations[:3], satellites=satellites[:3]), self.assertRaises(ValidationError):
                ContactSelection(station_ids=stations, satellite_ids=satellites, at=at)
        self.assertEqual(ContactSelection(station_ids=[1,1],satellite_ids=[2,2],at=self.now).station_ids,[1])

    def test_snapshot_uses_ecef_and_excludes_disabled(self):
        stations = [self.station, dict(self.station,id=2,longitude_deg=180.), dict(self.station,id=3,enabled=False)]
        satellites = [self.state, dict(self.state,id=11,run_id=None),
                      dict(self.state,id=12,element_epoch=self.now-timedelta(days=30)),
                      dict(self.state,id=13,element_epoch=None,is_mock=True),
                      dict(self.state,id=14,after_time=self.now+timedelta(days=1))]
        with patch("app.ground_station_contacts_api.evaluate_visibility", wraps=evaluate_visibility) as evaluate:
            result = build_contact_snapshot(self.selection,stations,satellites,self.now)
            self.assertEqual(evaluate.call_count,4)
        self.assertEqual(result["missing_station_ids"],[99])
        self.assertEqual(result["disabled_station_ids"],[3])
        self.assertEqual(result["missing_satellite_ids"],[99])
        self.assertFalse(result["rf_verified"])
        contacts={(x["station_id"],x["satellite_id"]):x for x in result["contacts"]}
        self.assertTrue(contacts[1,10]["visible"])
        self.assertAlmostEqual(contacts[1,10]["range_km"],500)
        self.assertAlmostEqual(contacts[1,10]["range_rate_km_s"],1)
        self.assertEqual(contacts[2,10]["reason"],"earth_obstructed")
        self.assertEqual(contacts[1,11]["reason"],"missing_position")
        self.assertEqual(contacts[1,12]["reason"],"stale_elements")
        self.assertTrue(contacts[1,13]["visible"])
        self.assertEqual(contacts[1,14]["reason"],"sample_gap")
        self.assertEqual(result["satellites"][3]["source"]["freshness"],"synthetic")
        self.assertEqual(result["satellites"][0]["source"]["velocity_method"],"linear_sample_slope")
        self.assertEqual(result["evaluated_pairs"],4)

    def test_all_disabled_skips_numerical_processing(self):
        with patch("app.ground_station_contacts_api._prepare_state") as prepare:
            result=build_contact_snapshot(self.selection,[dict(self.station,enabled=False)], [self.state],self.now)
        prepare.assert_not_called()
        self.assertEqual(result["contacts"],[])
        self.assertEqual(result["disabled_station_ids"],[1])

    def test_exact_sample_no_invented_velocity_and_invalid_states(self):
        selection=ContactSelection(station_ids=[1],satellite_ids=[10],at=self.now)
        row=dict(self.state,before_time=self.now,after_time=self.now,after_x_ecef_km=self.state["before_x_ecef_km"])
        result=build_contact_snapshot(selection,[self.station],[row],self.now)
        self.assertTrue(result["contacts"][0]["visible"])
        self.assertIsNone(result["contacts"][0]["range_rate_km_s"])
        result=build_contact_snapshot(selection,[self.station],[dict(row,before_x_ecef_km=float("nan"))],self.now)
        self.assertEqual(result["contacts"][0]["reason"],"invalid_position")
        self.assertIsNone(result["satellites"][0]["position_ecef_km"])
        result=build_contact_snapshot(selection,[self.station],[dict(row,element_epoch=None)],self.now)
        self.assertEqual(result["contacts"][0]["reason"],"unknown_elements")

    def test_timestamp_limit_before_database_access(self):
        selection=ContactSelection(station_ids=[1],satellite_ids=[10],at=self.now+timedelta(days=16))
        with patch("app.ground_station_contacts_api.connect") as connect:
            from fastapi import HTTPException
            with self.assertRaises(HTTPException) as error:
                current_contacts(selection)
            self.assertEqual(error.exception.status_code,422)
            connect.assert_not_called()

    def test_group_specific_cadence_and_missing_sample(self):
        selection=ContactSelection(station_ids=[1],satellite_ids=[10],at=self.now)
        row=dict(self.state,step_seconds=1200,before_time=self.now-timedelta(seconds=600),after_time=self.now+timedelta(seconds=600))
        self.assertTrue(build_contact_snapshot(selection,[self.station],[row],self.now)["contacts"][0]["visible"])
        row["step_seconds"]=60
        self.assertEqual(build_contact_snapshot(selection,[self.station],[row],self.now)["contacts"][0]["reason"],"sample_gap")
