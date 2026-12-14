"""Synthetic deterministic fixture; actual coordinates qualified separately."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.estrack_catalogue import CORE_ANTENNAS, EstrackCatalogue, SNAPSHOT, VERSION, SOURCE_URL
from app.ground_station_catalogue import CatalogueUnavailable, InvalidCatalogueQuery
from app.ground_station_visibility import StationGeometry, station_ecef


class EstrackCatalogueTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"snapshot.json"
        records=[]
        for i,body in enumerate(CORE_ANTENNAS):
            lat,lon,height=float(i*3-10),float(i*5-20),float(100+i)
            xyz=station_ecef(StationGeometry(lat,lon,height,0,None))
            records.append(dict(naif_id=body,latitude_deg=lat,longitude_deg=lon,altitude_m=height,itrf93_xyz_km=xyz))
        self.snapshot=dict(kernel_version=VERSION,kernel_sha256="a"*64,frame_sha256="b"*64,
                           retrieved_at="2026-01-01T00:00:00Z",epoch_et=0.0,source_frame="ITRF93",antennas=records)
        self.path.write_text(json.dumps(self.snapshot))

    def test_core_search_identity_and_pages(self):
        c=EstrackCatalogue(self.path)
        self.assertEqual(len(c.search("ESTRACK").stations),9)
        self.assertEqual(len(c.search("Kiruna").stations),2)
        self.assertEqual(len(c.search("New Norcia").stations),3)
        self.assertEqual(c.search("Malargue").stations[0].provider_station_id,"399512")
        self.assertEqual(c.search("DSA-4").stations[0].provider_station_id,"398992")
        self.assertEqual(c.search("399500").stations[0].provider_station_id,"399500")
        first=c.search("ESA",limit=4)
        second=c.search("ESA",limit=5,cursor=first.next_cursor)
        self.assertEqual(len(first.stations)+len(second.stations),9)
        self.assertFalse(set(s.provider_station_id for s in first.stations)&set(s.provider_station_id for s in second.stations))
        self.assertIsNone(second.next_cursor)
        self.assertEqual(c.search("no such station").stations,[])
        self.assertIsNone(c.resolve("999999"))

    def test_provenance(self):
        c=EstrackCatalogue(self.path)
        s=c.resolve("399501")
        self.assertTrue(s.importable)
        self.assertEqual(s.altitude_policy,"normalized_wgs84")
        self.assertEqual(s.provenance()["altitude_datum"],"WGS84_ELLIPSOID")
        self.assertEqual(str(s.source_url),SOURCE_URL)
        self.assertEqual(s.source_version,VERSION)
        self.assertIsNone(s.operational_status)
        self.assertIsNone(s.max_range_km)
        self.assertIsNone(s.min_elevation_deg)
        self.assertEqual(s.registry_fields()["min_elevation_deg"],0)
        self.assertEqual(s.metadata["source_frame"],"ITRF93")
        self.assertEqual(s.metadata["source_epoch_et_seconds"],0)
        s.metadata["site"]="corrupted copy"
        self.assertNotEqual(c.resolve("399501").metadata["site"],"corrupted copy")

    def test_reject_invalid_snapshot_and_queries(self):
        c=EstrackCatalogue(self.path)
        for cursor in ["0","https://example.invalid","-1","99"]:
            with self.assertRaises(InvalidCatalogueQuery):
                c.search("ESA",cursor=cursor)
        with self.assertRaises(CatalogueUnavailable):
            EstrackCatalogue(self.path.with_name("missing.json")).search("ESA")
        self.snapshot["antennas"][0]["altitude_m"]+=500
        self.path.write_text(json.dumps(self.snapshot))
        with self.assertRaises(CatalogueUnavailable):
            EstrackCatalogue(self.path).search("ESA")

    def test_shipped_snapshot_if_present(self):
        # Before the source qualification job returns, the draft PR has no
        # snapshot. Final acceptance must include the verified generated file.
        if not SNAPSHOT.exists():
            self.skipTest("awaiting independent source qualification snapshot")
        c=EstrackCatalogue()
        self.assertEqual(len(c.search("ESTRACK").stations),9)
        self.assertEqual(len(c.search("New Norcia").stations),3)
