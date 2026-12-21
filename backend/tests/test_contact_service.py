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
                self.assertTrue(scope.visible)
                self.assertFalse(hasattr(scope, "hidden_ids"))
            path.write_text(json.dumps({"map":{"ground_stations_visible":False}}))
            with patch("app.contact_service.connect") as connect, \
                 patch("app.contact_service.select_station_geometries",return_value={}) as stations, \
                 patch("app.contact_service.claim_next_product",return_value=None) as claim:
                guard=connect.return_value.__enter__.return_value
                guard.execute.return_value.fetchone.side_effect=[{"locked":True},{"active":True}]
                self.assertFalse(run_contact_once(path))
                claim.assert_called_once_with(guard,{},live_visible=False)
                stations.assert_called_once_with(guard)
                guard.execute.return_value.fetchone.side_effect=[{"locked":True},{"active":False}]
                claim.reset_mock()
                stations.reset_mock()
                self.assertFalse(run_contact_once(path))
                claim.assert_not_called()
                stations.assert_not_called()

    def test_malformed_scope_fails_closed(self):
        with TemporaryDirectory() as temporary:
            path=Path(temporary)/"settings.json"
            for value in ([], {"map":[]}):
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
