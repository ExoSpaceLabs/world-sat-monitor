"""Deterministic tests for the persistent catalogue publication boundary."""
import unittest
from unittest.mock import MagicMock
from datetime import datetime, timezone

from app.ground_station_catalogue import CatalogueStation, CatalogueUnavailable
from app.ground_station_catalogue_cache import (
    validate_snapshot, publish_snapshot, search_text, resolve_cached,
)


def station(external_id="1", provider="satnogs"):
    return CatalogueStation(provider=provider, provider_station_id=external_id,
        name="Malargüe", latitude_deg=1.0, longitude_deg=2.0,
        altitude_m=10.0, fetched_at=datetime.now(timezone.utc),
        source_url="https://example.invalid/stations/1",
        metadata={"aliases": ["DSA-3"]})


class CatalogueCacheTests(unittest.TestCase):
    def test_validate_rejects_empty_duplicate_and_wrong_provider(self):
        for records in ([], [station(), station()], [station(provider="esa_estrack")]):
            with self.assertRaises(CatalogueUnavailable):
                validate_snapshot("satnogs", records)
        validate_snapshot("satnogs", [station(), station("2")])

    def test_search_text_normalization(self):
        text = search_text(station())
        self.assertIn("malargue", text)
        self.assertIn("dsa-3", text)

    def test_invalid_snapshot_never_writes(self):
        connection = MagicMock()
        with self.assertRaises(CatalogueUnavailable):
            publish_snapshot(connection, "satnogs", [])
        connection.execute.assert_not_called()

    def test_publish_uses_caller_transaction_and_preserves_definition(self):
        connection = MagicMock()
        record = station()
        publish_snapshot(connection, "satnogs", [record])
        self.assertEqual(connection.execute.call_count, 2)
        connection.commit.assert_not_called()
        cursor = connection.cursor.return_value.__enter__.return_value
        args = cursor.executemany.call_args.args[1]
        self.assertEqual(args[0][:2], ("satnogs", "1"))
        self.assertEqual(args[0][3].obj, record.model_dump(mode="json"))

    def test_cached_resolution_preserves_source_fields(self):
        connection = MagicMock()
        record = station()
        connection.execute.return_value.fetchone.return_value = {
            "definition": record.model_dump(mode="json")}
        self.assertEqual(resolve_cached(connection, "satnogs", "1"), record)
        connection.execute.return_value.fetchone.return_value = None
        self.assertIsNone(resolve_cached(connection, "satnogs", "missing"))
