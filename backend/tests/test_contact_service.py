from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from app.contact_service import expected_cadence, read_live_scope, run_contact_once


class ContactServiceTests(TestCase):
    def test_scope_is_independent_of_child_toggles(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary)/"settings.json"
            self.assertFalse(read_live_scope(path).visible)
            for contact in (False, True):
                path.write_text(json.dumps({"map":{
                    "ground_stations_visible": True,
                    "ground_station_hidden_marker_ids": [2,3],
                    "ground_station_contacts_visible": contact,
                    "ground_station_cones_visible": not contact,
                }}))
                scope = read_live_scope(path)
                self.assertTrue(scope.includes(1))
                self.assertFalse(scope.includes(2))
                self.assertFalse(scope.includes(3))
            path.write_text(json.dumps({"map":{"ground_stations_visible":False}}))
            with patch("app.contact_service.connect") as connect:
                self.assertFalse(run_contact_once(path))
                connect.assert_not_called()

    def test_malformed_scope_fails_closed(self):
        with TemporaryDirectory() as temporary:
            path=Path(temporary)/"settings.json"
            for value in ([], {"map":[]}, {"map":{"ground_station_hidden_marker_ids":[True]}}):
                path.write_text(json.dumps(value))
                with self.assertRaises(ValueError), patch("app.contact_service.connect") as connect:
                    run_contact_once(path)
                connect.assert_not_called()

    def test_stored_sampling_cadence(self):
        now=datetime.now(timezone.utc)
        policy={"kind":"tiered-v1","near_horizon_hours":24,"mid_horizon_hours":72,
                "mid_step_seconds":300,"far_step_seconds":900}
        cadence=expected_cadence({"step_seconds":60,"generated_at":now,"sampling_policy":policy})
        self.assertEqual(cadence(now),60)
        self.assertEqual(cadence(now+timedelta(hours=25)),300)
        self.assertEqual(cadence(now+timedelta(hours=73)),900)
        self.assertEqual(expected_cadence({"step_seconds":1200,"sampling_policy":{}})(now),1200)
