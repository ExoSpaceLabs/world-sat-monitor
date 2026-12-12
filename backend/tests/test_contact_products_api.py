from datetime import datetime,timedelta,timezone
from unittest import TestCase
from uuid import uuid4

from pydantic import ValidationError
from app.contact_products_api import ProductSelection,run_provenance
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
