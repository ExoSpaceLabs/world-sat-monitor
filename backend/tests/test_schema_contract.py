from __future__ import annotations

from pathlib import Path
import unittest


SCHEMA = Path("database/init/001_schema.sql").read_text(encoding="utf-8")


class SchemaContractTests(unittest.TestCase):
    def test_orbital_elements_are_canonical_not_tle_lines(self):
        self.assertIn("CREATE TABLE IF NOT EXISTS orbital_element_sets", SCHEMA)
        self.assertNotIn("CREATE TABLE IF NOT EXISTS tle_sets", SCHEMA)
        self.assertNotIn("line1 TEXT", SCHEMA)
        self.assertNotIn("line2 TEXT", SCHEMA)

    def test_satellite_external_identifiers_are_separate(self):
        self.assertIn("CREATE TABLE IF NOT EXISTS satellite_identifiers", SCHEMA)
        satellites_block = SCHEMA.split("CREATE TABLE IF NOT EXISTS satellites", 1)[1].split(");", 1)[0]
        self.assertNotIn("norad_id", satellites_block)

    def test_satellites_have_ordered_provider_priority(self):
        satellites_block = SCHEMA.split("CREATE TABLE IF NOT EXISTS satellites", 1)[1].split(");", 1)[0]
        self.assertIn("provider_priority TEXT[]", satellites_block)
        self.assertIn("DEFAULT ARRAY['celestrak']::TEXT[]", satellites_block)

    def test_groups_are_reusable_many_to_many_entities(self):
        self.assertIn("CREATE TABLE IF NOT EXISTS satellite_groups", SCHEMA)
        self.assertIn("CREATE TABLE IF NOT EXISTS satellite_group_members", SCHEMA)
        self.assertIn("CHECK (group_type IN ('constellation', 'custom', 'mission'))", SCHEMA)
        self.assertIn("PRIMARY KEY (group_id, satellite_id)", SCHEMA)
        self.assertIn("REFERENCES satellite_groups(id) ON DELETE CASCADE", SCHEMA)
        self.assertIn("REFERENCES satellites(id) ON DELETE CASCADE", SCHEMA)
        self.assertIn("ux_satellite_groups_source_key", SCHEMA)

    def test_catalogue_schema_matches_additive_migration(self):
        from app.migrations import GROUND_STATION_CATALOGUE_SQL
        self.assertIn(GROUND_STATION_CATALOGUE_SQL.strip(), SCHEMA)
        self.assertIn("ground_stations_catalogue_identity_check", SCHEMA)
        self.assertIn("ux_ground_stations_provider_identity", SCHEMA)

    def test_schema_initializers_do_not_split_postgresql_scripts(self):
        for path in ("backend/tools/benchmark_constellation.py",
                     "backend/tests/integration_provider_group_import.py"):
            with self.subTest(path=path):
                source = Path(path).read_text(encoding="utf-8")
                self.assertNotIn('schema.split(";")', source)
                self.assertIn("connection.execute(schema)", source)

    def test_propagation_references_generalized_element_sets(self):
        self.assertIn("source_element_set_id", SCHEMA)
        self.assertIn("element_set_id BIGINT", SCHEMA)
        self.assertIn("reference_element_set_id", SCHEMA)
        self.assertNotIn("source_tle_id", SCHEMA)
        self.assertNotIn("reference_tle_id", SCHEMA)


if __name__ == "__main__":
    unittest.main()
