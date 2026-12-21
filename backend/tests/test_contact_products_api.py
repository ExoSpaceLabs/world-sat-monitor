from datetime import datetime,timedelta,timezone
from unittest import TestCase
from unittest.mock import patch
from fastapi import HTTPException
from uuid import uuid4

from pydantic import ValidationError
from app.contact_products_api import ProductSelection,run_provenance,contact_analysis_demand
from app.config import settings


class ProductReadTests(TestCase):
    def test_exact_run_selection_and_bounds(self):
        run={"satellite_id":1,"run_id":str(uuid4())}
        self.assertEqual(ProductSelection(station_ids=[1,1],runs=[run]).station_ids,[1])
        for stations,runs in [([], [run]),([True],[run]),([1],[]),([1],[run,run]),
                              ([1],[{"satellite_id":1,"run_id":"invalid"}]),
                              (list(range(1,101)),[{"satellite_id":i,"run_id":str(uuid4())} for i in range(1,101)])]:
            with self.assertRaises(ValidationError):
                ProductSelection(station_ids=stations,runs=runs)

    def test_provenance_validity_boundary(self):
        now=datetime.now(timezone.utc)
        row=dict(satellite_id=1,run_id=uuid4(),generated_at=now,start_time=now,
                 end_time=now+timedelta(days=2),source_element_set_id=1,
                 is_mock=False,element_epoch=now,element_source="fixture")
        source=run_provenance(row,now)
        self.assertEqual(source["valid_until"],now+timedelta(seconds=max(max(1,settings.provider_refresh_seconds)*6,86400)+1))
        self.assertEqual(source["freshness"],"fresh")
        self.assertEqual(run_provenance(row,source["valid_until"])["freshness"],"stale")
        self.assertIsNone(run_provenance(dict(row,is_mock=True),now)["valid_until"])
        self.assertEqual(run_provenance(dict(row,element_epoch=None),now)["freshness"],"unknown")

    def test_analysis_demand_only_one_admitted_satellite(self):
        value=ProductSelection(station_ids=[1],runs=[{"satellite_id":1,"run_id":str(uuid4())},{"satellite_id":2,"run_id":str(uuid4())}])
        with self.assertRaises(HTTPException) as error, patch("app.contact_products_api.connect") as connect:
            contact_analysis_demand(value)
        self.assertEqual(error.exception.status_code,422)
        connect.assert_not_called()
        value=ProductSelection(station_ids=[1],runs=[{"satellite_id":1,"run_id":str(uuid4())}])
        with patch("app.contact_products_api.connect") as connect, patch("app.contact_products_api.admitted_satellite_ids",return_value=[]):
            connection=connect.return_value.__enter__.return_value
            self.assertEqual(contact_analysis_demand(value)["leased_pairs"],0)
            connection.execute.assert_not_called()
