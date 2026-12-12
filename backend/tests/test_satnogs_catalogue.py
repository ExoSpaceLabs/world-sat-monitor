import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from app.satnogs_catalogue import SatnogsCatalogue, normalize_station, CatalogueUnavailable, InvalidCatalogueQuery, ROOT
from app.ground_station_catalogue_api import ImportSelection, import_station
from fastapi import HTTPException
from pydantic import ValidationError

NOW=datetime.now(timezone.utc)
# Synthetic fixture following published OpenAPI field contract; not live data.
RAW={"id":123,"name":"Fixture station","lat":38.1,"lng":180,
     "altitude":"42","min_horizon":"12.5","antenna":[{"band":"UHF"}],"status":"Online"}


class SatnogsCatalogueTests(unittest.TestCase):
    def test_normalization_and_provenance(self):
        station=normalize_station(RAW,NOW)
        self.assertEqual(station.provider_station_id,"123")
        self.assertEqual(station.longitude_deg,-180)
        self.assertEqual(station.altitude_m,42)
        self.assertEqual(station.min_elevation_deg,12.5)
        self.assertIsNone(station.max_range_km)
        self.assertEqual(station.provenance()["altitude_datum"],"UNKNOWN")
        self.assertEqual(station.provenance()["provider_metadata"]["data_licence"],"CC BY-SA")
        self.assertFalse(normalize_station({**RAW,"altitude":None},NOW).importable)
        self.assertIsNone(normalize_station({**RAW,"min_horizon":None},NOW).min_elevation_deg)

    def test_paged_search_cache_and_rejection(self):
        catalogue=SatnogsCatalogue()
        page={"results":[RAW,{**RAW,"id":124,"lat":999},{**RAW,"id":125}],
              "next":ROOT+"?name=Fixture&page=2"}
        with patch.object(catalogue,"_fetch",return_value=page) as fetch:
            first=catalogue.search("Fixture",limit=1)
            self.assertEqual(first.next_cursor,"1:1")
            second=catalogue.search("Fixture",cursor=first.next_cursor,limit=2)
            self.assertEqual(second.rejected_count,1)
            self.assertEqual(second.stations[0].provider_station_id,"125")
            self.assertEqual(second.next_cursor,"2:0")
            self.assertEqual(first.stations[0].fetched_at,second.stations[0].fetched_at)
            fetch.assert_called_once_with(ROOT+"?name=Fixture&page=1")

    def test_invalid_queries_and_pagination(self):
        catalogue=SatnogsCatalogue()
        for cursor in ["https://example.invalid","0:0","10001:0","1:100"]:
            with self.assertRaises(InvalidCatalogueQuery):
                catalogue.search("Fixture",cursor=cursor)
        with patch.object(catalogue,"_fetch",return_value={"results":[RAW],"next":"https://example.invalid/api/stations/?page=2"}):
            with self.assertRaises(CatalogueUnavailable):
                catalogue.search("123")
        with self.assertRaises(InvalidCatalogueQuery):
            catalogue.resolve("../123")

    def test_detail_identity_and_provider_failure(self):
        catalogue=SatnogsCatalogue()
        with patch.object(catalogue,"_fetch",return_value=RAW) as fetch:
            self.assertEqual(catalogue.resolve("123").name,RAW["name"])
            self.assertEqual(catalogue.resolve("123").name,RAW["name"])
            fetch.assert_called_once_with(ROOT+"123/")
        with patch.object(SatnogsCatalogue(),"_fetch",return_value=RAW):
            other=SatnogsCatalogue()
            with patch.object(other,"_fetch",return_value=RAW):
                with self.assertRaises(CatalogueUnavailable):
                    other.resolve("124")
        failing=SatnogsCatalogue()
        with patch.object(failing,"_fetch",side_effect=CatalogueUnavailable("offline")) as fetch:
            for _ in range(2):
                with self.assertRaises(CatalogueUnavailable):
                    failing.resolve("123")
            fetch.assert_called_once()

    def test_import_only_resolved_definition_and_explicit_approximation(self):
        station=normalize_station(RAW,NOW)
        with self.assertRaises(ValidationError):
            ImportSelection(provider_station_id="123",altitude_m=0)
        with patch("app.ground_station_catalogue_api.providers",{"satnogs":unittest.mock.Mock(resolve=unittest.mock.Mock(return_value=station))}):
            with self.assertRaises(HTTPException) as error:
                import_station("satnogs",ImportSelection(provider_station_id="123"))
            self.assertEqual(error.exception.status_code,409)
            with patch("app.ground_station_catalogue_api.connect") as connect, patch("app.ground_station_catalogue_api.upsert_catalogue_station",return_value={"enabled":False}) as upsert:
                self.assertEqual(import_station("satnogs",ImportSelection(provider_station_id="123",accept_approximate_height=True)),{"enabled":False})
                upsert.assert_called_once_with(connect.return_value.__enter__.return_value,station)
