from __future__ import annotations

from pathlib import Path

from app.db import connect
from app.migrations import migrate_legacy_schema


fixture = Path("backend/tests/fixtures/legacy_schema.sql").read_text(encoding="utf-8")
with connect() as connection:
    for statement in fixture.split(";"):
        if statement.strip():
            connection.execute(statement)
    connection.commit()

assert migrate_legacy_schema() is True
assert migrate_legacy_schema() is False

with connect() as connection:
    tables = connection.execute(
        """
        SELECT to_regclass('public.tle_sets') AS legacy,
               to_regclass('public.orbital_element_sets') AS elements,
               to_regclass('public.satellite_identifiers') AS identifiers
        """
    ).fetchone()
    assert tables["legacy"] is None
    assert tables["elements"] == "orbital_element_sets"
    assert tables["identifiers"] == "satellite_identifiers"

    identifier = connection.execute(
        "SELECT namespace, value FROM satellite_identifiers WHERE satellite_id = 1"
    ).fetchone()
    assert identifier == {"namespace": "NORAD_CAT_ID", "value": "99001"}

    provider_priority = connection.execute(
        "SELECT provider_preference, provider_priority FROM satellites WHERE id = 1"
    ).fetchone()
    assert provider_priority["provider_preference"] == "celestrak"
    assert provider_priority["provider_priority"] == ["celestrak"]

    element_set = connection.execute(
        """
        SELECT source_format, mean_element_theory,
               raw_payload->>'line1' AS line1,
               raw_payload->>'line2' AS line2
        FROM orbital_element_sets WHERE id = 1
        """
    ).fetchone()
    assert element_set == {
        "source_format": "TLE",
        "mean_element_theory": "SGP4",
        "line1": "1 LEGACY",
        "line2": "2 LEGACY",
    }

    run = connection.execute(
        "SELECT source_element_set_id FROM propagation_runs WHERE satellite_id = 1"
    ).fetchone()
    job = connection.execute(
        "SELECT element_set_id FROM propagation_jobs WHERE satellite_id = 1"
    ).fetchone()
    quality = connection.execute(
        "SELECT reference_element_set_id FROM prediction_error_daily WHERE satellite_id = 1"
    ).fetchone()
    assert run["source_element_set_id"] == 1
    assert job["element_set_id"] == 1
    assert quality["reference_element_set_id"] == 1

    legacy_column_count = connection.execute(
        """
        SELECT count(*) AS count
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'satellites'
          AND column_name = 'norad_id'
        """
    ).fetchone()
    assert legacy_column_count["count"] == 0

print("legacy schema migration verified")

# Simulate an existing GS-01/02 database, which has no nominal range column.
with connect() as connection:
    connection.execute("ALTER TABLE ground_stations DROP COLUMN max_range_km")
    row = connection.execute("""INSERT INTO ground_stations(name,latitude_deg,longitude_deg,altitude_m,min_elevation_deg,enabled)
        VALUES ('LEGACY-GS',45,15,12,7.5,false) RETURNING id""").fetchone()
    station_id = row["id"]
    connection.commit()
assert migrate_legacy_schema() is False
assert migrate_legacy_schema() is False
with connect() as connection:
    station = connection.execute("SELECT * FROM ground_stations WHERE id=%s", (station_id,)).fetchone()
    assert station["origin"] == "custom" and station["provider"] is None
    assert station["source_fetched_at"] is None and station["source_metadata"] == {}
    assert station["name"] == "LEGACY-GS" and station["latitude_deg"] == 45
    assert station["min_elevation_deg"] == 7.5 and station["enabled"] is False
    assert station["max_range_km"] == 1000
    connection.execute("UPDATE ground_stations SET max_range_km=2700 WHERE id=%s", (station_id,))
    connection.commit()
assert migrate_legacy_schema() is False
with connect() as connection:
    assert connection.execute("SELECT max_range_km FROM ground_stations WHERE id=%s", (station_id,)).fetchone()["max_range_km"] == 2700
print("ground station range migration verified")

# Verify upgrade from the explicitly bounded GS-03 schema and future null values.
with connect() as connection:
    connection.execute("ALTER TABLE ground_stations DROP CONSTRAINT ground_stations_max_range_km_check")
    connection.execute("ALTER TABLE ground_stations ALTER COLUMN max_range_km TYPE INTEGER, ALTER COLUMN max_range_km SET DEFAULT 1000, ALTER COLUMN max_range_km SET NOT NULL")
    connection.execute("ALTER TABLE ground_stations ADD CONSTRAINT ground_stations_max_range_km_check CHECK (max_range_km BETWEEN 100 AND 5000)")
    connection.execute("UPDATE ground_stations SET max_range_km=5000 WHERE id=%s", (station_id,))
    connection.commit()
assert migrate_legacy_schema() is False
with connect() as connection:
    assert connection.execute("SELECT max_range_km FROM ground_stations WHERE id=%s",(station_id,)).fetchone()["max_range_km"] == 5000
    connection.execute("UPDATE ground_stations SET max_range_km=35786 WHERE id=%s",(station_id,))
    connection.commit()
assert migrate_legacy_schema() is False
with connect() as connection:
    assert connection.execute("SELECT max_range_km FROM ground_stations WHERE id=%s",(station_id,)).fetchone()["max_range_km"] == 35786
    connection.execute("UPDATE ground_stations SET max_range_km=NULL WHERE id=%s",(station_id,))
    connection.commit()
assert migrate_legacy_schema() is False
with connect() as connection:
    assert connection.execute("SELECT max_range_km FROM ground_stations WHERE id=%s",(station_id,)).fetchone()["max_range_km"] is None
print("optional ground station range migration verified")
