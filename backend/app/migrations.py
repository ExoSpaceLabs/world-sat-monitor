from __future__ import annotations

from .db import connect


MIGRATION_LOCK_ID = 94712014

LEGACY_TO_ELEMENT_SET_SQL = r"""
ALTER TABLE satellites
    ADD COLUMN IF NOT EXISTS object_type TEXT NOT NULL DEFAULT 'payload',
    ADD COLUMN IF NOT EXISTS provider_preference TEXT,
    ADD COLUMN IF NOT EXISTS metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

CREATE TABLE IF NOT EXISTS satellite_identifiers (
    id BIGSERIAL PRIMARY KEY,
    satellite_id BIGINT NOT NULL REFERENCES satellites(id) ON DELETE CASCADE,
    namespace TEXT NOT NULL,
    value TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (namespace, value),
    UNIQUE (satellite_id, namespace)
);

INSERT INTO satellite_identifiers (satellite_id, namespace, value)
SELECT id, 'NORAD_CAT_ID', norad_id::text
FROM satellites
ON CONFLICT (namespace, value) DO NOTHING;

CREATE TABLE orbital_element_sets (
    id BIGSERIAL PRIMARY KEY,
    satellite_id BIGINT NOT NULL REFERENCES satellites(id) ON DELETE CASCADE,
    epoch TIMESTAMPTZ NOT NULL,
    source TEXT NOT NULL,
    source_format TEXT NOT NULL,
    mean_element_theory TEXT NOT NULL DEFAULT 'SGP4',
    mean_motion DOUBLE PRECISION,
    eccentricity DOUBLE PRECISION,
    inclination_deg DOUBLE PRECISION,
    ra_of_asc_node_deg DOUBLE PRECISION,
    arg_of_pericenter_deg DOUBLE PRECISION,
    mean_anomaly_deg DOUBLE PRECISION,
    bstar DOUBLE PRECISION,
    mean_motion_dot DOUBLE PRECISION,
    mean_motion_ddot DOUBLE PRECISION,
    element_set_no INTEGER,
    rev_at_epoch INTEGER,
    fingerprint TEXT,
    raw_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO orbital_element_sets (
    id, satellite_id, epoch, source, source_format, mean_element_theory,
    raw_payload, fetched_at
)
SELECT id, satellite_id, epoch, source, 'TLE', 'SGP4',
       jsonb_build_object('line1', line1, 'line2', line2), fetched_at
FROM tle_sets;

SELECT setval(
    pg_get_serial_sequence('orbital_element_sets', 'id'),
    COALESCE((SELECT MAX(id) FROM orbital_element_sets), 1),
    EXISTS (SELECT 1 FROM orbital_element_sets)
);

ALTER TABLE propagation_runs ADD COLUMN source_element_set_id BIGINT;
UPDATE propagation_runs SET source_element_set_id = source_tle_id;
ALTER TABLE propagation_runs
    ADD CONSTRAINT propagation_runs_source_element_set_fk
    FOREIGN KEY (source_element_set_id) REFERENCES orbital_element_sets(id) ON DELETE SET NULL;

ALTER TABLE propagation_jobs ADD COLUMN element_set_id BIGINT;
UPDATE propagation_jobs SET element_set_id = tle_id;
ALTER TABLE propagation_jobs ALTER COLUMN element_set_id SET NOT NULL;
ALTER TABLE propagation_jobs
    ADD CONSTRAINT propagation_jobs_element_set_fk
    FOREIGN KEY (element_set_id) REFERENCES orbital_element_sets(id) ON DELETE CASCADE;

ALTER TABLE prediction_error_daily ADD COLUMN reference_element_set_id BIGINT;
UPDATE prediction_error_daily SET reference_element_set_id = reference_tle_id;
ALTER TABLE prediction_error_daily
    ADD CONSTRAINT prediction_error_reference_element_set_fk
    FOREIGN KEY (reference_element_set_id) REFERENCES orbital_element_sets(id) ON DELETE SET NULL;

ALTER TABLE propagation_runs DROP COLUMN source_tle_id;
ALTER TABLE propagation_jobs DROP COLUMN tle_id;
ALTER TABLE prediction_error_daily DROP COLUMN reference_tle_id;
DROP TABLE tle_sets;
ALTER TABLE satellites DROP COLUMN norad_id;

CREATE INDEX IF NOT EXISTS ix_satellites_active_name
    ON satellites (active, name);
CREATE INDEX IF NOT EXISTS ix_satellite_identifiers_satellite
    ON satellite_identifiers (satellite_id);
CREATE INDEX IF NOT EXISTS ix_orbital_element_sets_satellite_epoch
    ON orbital_element_sets (satellite_id, epoch DESC);
CREATE UNIQUE INDEX IF NOT EXISTS ux_orbital_element_sets_source_fingerprint
    ON orbital_element_sets (satellite_id, source, fingerprint)
    WHERE fingerprint IS NOT NULL;
"""

CURRENT_SCHEMA_SQL = r"""
ALTER TABLE satellites
    ADD COLUMN IF NOT EXISTS provider_priority TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[];

UPDATE satellites
SET provider_priority = ARRAY[
    LOWER(BTRIM(
        CASE
            WHEN metadata->>'mock' = 'true' THEN 'mock'
            WHEN NULLIF(provider_preference, '') IS NOT NULL THEN provider_preference
            ELSE 'celestrak'
        END
    ))
]
WHERE cardinality(provider_priority) = 0;

UPDATE satellites
SET provider_preference = provider_priority[1]
WHERE provider_preference IS NULL
  AND cardinality(provider_priority) > 0;

ALTER TABLE satellites
    ALTER COLUMN provider_priority SET DEFAULT ARRAY['celestrak']::TEXT[];

ALTER TABLE satellites
    DROP CONSTRAINT IF EXISTS provider_priority_cardinality_check;
ALTER TABLE satellites
    ADD CONSTRAINT provider_priority_cardinality_check
    CHECK (cardinality(provider_priority) BETWEEN 1 AND 8);

ALTER TABLE propagation_jobs
    ADD COLUMN IF NOT EXISTS history_hours INTEGER NOT NULL DEFAULT 48
        CHECK (history_hours >= 0);
ALTER TABLE propagation_jobs
    ADD COLUMN IF NOT EXISTS horizon_hours INTEGER
        CHECK (horizon_hours IS NULL OR horizon_hours > 0);

ALTER TABLE propagation_jobs
    ALTER COLUMN step_seconds SET DEFAULT 60;

ALTER TABLE propagation_jobs
    DROP CONSTRAINT IF EXISTS propagation_jobs_status_check;

ALTER TABLE propagation_jobs
    ADD CONSTRAINT propagation_jobs_status_check
    CHECK (status IN ('pending', 'running', 'completed', 'failed', 'cancelled'));

ALTER TABLE propagation_runs
    ADD COLUMN IF NOT EXISTS sampling_policy JSONB NOT NULL DEFAULT '{}'::jsonb;

CREATE INDEX IF NOT EXISTS ix_propagation_runs_completed_satellite_generated
    ON propagation_runs (satellite_id, generated_at DESC)
    INCLUDE (start_time, end_time, step_seconds, source_element_set_id, is_mock)
    WHERE status = 'completed';

CREATE TABLE IF NOT EXISTS provider_fetch_state (
    satellite_id BIGINT NOT NULL REFERENCES satellites(id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    last_attempt_at TIMESTAMPTZ,
    last_success_at TIMESTAMPTZ,
    last_error TEXT,
    latest_element_set_id BIGINT REFERENCES orbital_element_sets(id) ON DELETE SET NULL,
    consecutive_failures INTEGER NOT NULL DEFAULT 0 CHECK (consecutive_failures >= 0),
    next_retry_at TIMESTAMPTZ,
    last_error_at TIMESTAMPTZ,
    PRIMARY KEY (satellite_id, provider)
);

ALTER TABLE provider_fetch_state
    ADD COLUMN IF NOT EXISTS consecutive_failures INTEGER NOT NULL DEFAULT 0
        CHECK (consecutive_failures >= 0);
ALTER TABLE provider_fetch_state
    ADD COLUMN IF NOT EXISTS next_retry_at TIMESTAMPTZ;
ALTER TABLE provider_fetch_state
    ADD COLUMN IF NOT EXISTS last_error_at TIMESTAMPTZ;

CREATE TABLE IF NOT EXISTS satellite_current_state (
    satellite_id BIGINT PRIMARY KEY REFERENCES satellites(id) ON DELETE CASCADE,
    state_time TIMESTAMPTZ NOT NULL,
    x_ecef_km DOUBLE PRECISION NOT NULL,
    y_ecef_km DOUBLE PRECISION NOT NULL,
    z_ecef_km DOUBLE PRECISION NOT NULL,
    lat_deg DOUBLE PRECISION NOT NULL,
    lon_deg DOUBLE PRECISION NOT NULL,
    altitude_km DOUBLE PRECISION NOT NULL,
    source_run_id UUID NOT NULL REFERENCES propagation_runs(id) ON DELETE CASCADE,
    source_element_set_id BIGINT REFERENCES orbital_element_sets(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_satellite_current_state_time
    ON satellite_current_state (state_time);

CREATE TABLE IF NOT EXISTS satellite_groups (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    group_type TEXT NOT NULL DEFAULT 'custom'
        CHECK (group_type IN ('constellation', 'custom', 'mission')),
    source TEXT NOT NULL DEFAULT 'user',
    source_key TEXT,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE satellite_groups
    ADD COLUMN IF NOT EXISTS display_requested_until TIMESTAMPTZ;
ALTER TABLE satellite_groups
    ADD COLUMN IF NOT EXISTS display_prediction_hours INTEGER NOT NULL DEFAULT 3
        CHECK (display_prediction_hours > 0 AND display_prediction_hours <= 336);
ALTER TABLE satellite_groups
    ADD COLUMN IF NOT EXISTS display_step_seconds INTEGER NOT NULL DEFAULT 120
        CHECK (display_step_seconds >= 10 AND display_step_seconds <= 3600);
ALTER TABLE satellite_groups
    ADD COLUMN IF NOT EXISTS display_provider_refreshed_at TIMESTAMPTZ;
ALTER TABLE satellite_groups
    ADD COLUMN IF NOT EXISTS display_provider_failures INTEGER NOT NULL DEFAULT 0
        CHECK (display_provider_failures >= 0);
ALTER TABLE satellite_groups
    ADD COLUMN IF NOT EXISTS display_provider_retry_at TIMESTAMPTZ;
ALTER TABLE satellite_groups
    ADD COLUMN IF NOT EXISTS display_provider_last_error TEXT;

CREATE INDEX IF NOT EXISTS ix_satellite_groups_type_name
    ON satellite_groups (group_type, name);
CREATE INDEX IF NOT EXISTS ix_satellite_groups_display_requested
    ON satellite_groups (display_requested_until)
    WHERE display_requested_until IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_satellite_groups_source_key
    ON satellite_groups (source, source_key)
    WHERE source_key IS NOT NULL;

CREATE TABLE IF NOT EXISTS satellite_group_members (
    group_id BIGINT NOT NULL REFERENCES satellite_groups(id) ON DELETE CASCADE,
    satellite_id BIGINT NOT NULL REFERENCES satellites(id) ON DELETE CASCADE,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    added_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (group_id, satellite_id)
);

CREATE INDEX IF NOT EXISTS ix_satellite_group_members_satellite
    ON satellite_group_members (satellite_id, group_id);

WITH ranked_active_jobs AS (
    SELECT id,
           ROW_NUMBER() OVER (
               PARTITION BY element_set_id
               ORDER BY requested_at, id
           ) AS duplicate_rank
    FROM propagation_jobs
    WHERE status IN ('pending', 'running')
)
UPDATE propagation_jobs
SET status = 'cancelled',
    finished_at = NOW(),
    error = 'duplicate active job cancelled during schema migration'
WHERE id IN (
    SELECT id FROM ranked_active_jobs WHERE duplicate_rank > 1
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_propagation_jobs_active_element
    ON propagation_jobs (element_set_id)
    WHERE status IN ('pending', 'running');
"""


GROUND_STATIONS_SQL = r"""
CREATE TABLE IF NOT EXISTS ground_stations (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL CHECK (char_length(btrim(name)) BETWEEN 1 AND 128),
    latitude_deg DOUBLE PRECISION NOT NULL CHECK (latitude_deg BETWEEN -90 AND 90),
    longitude_deg DOUBLE PRECISION NOT NULL CHECK (longitude_deg BETWEEN -180 AND 180),
    altitude_m DOUBLE PRECISION NOT NULL CHECK (altitude_m BETWEEN -1000 AND 100000),
    min_elevation_deg DOUBLE PRECISION NOT NULL DEFAULT 10 CHECK (min_elevation_deg BETWEEN 0 AND 90),
    max_range_km BIGINT CHECK (max_range_km > 0 AND max_range_km <= 9007199254740991),
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""


GROUND_STATION_CATALOGUE_SQL = r"""
ALTER TABLE ground_stations
    ADD COLUMN IF NOT EXISTS origin TEXT NOT NULL DEFAULT 'custom',
    ADD COLUMN IF NOT EXISTS provider TEXT,
    ADD COLUMN IF NOT EXISTS provider_station_id TEXT,
    ADD COLUMN IF NOT EXISTS source_fetched_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS source_metadata JSONB NOT NULL DEFAULT '{}'::jsonb;

DO $catalogue$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='ground_stations'::regclass
                   AND conname='ground_stations_catalogue_identity_check') THEN
        ALTER TABLE ground_stations ADD CONSTRAINT ground_stations_catalogue_identity_check
        CHECK (jsonb_typeof(source_metadata)='object' AND (
            (origin='custom' AND provider IS NULL AND provider_station_id IS NULL
             AND source_fetched_at IS NULL AND source_metadata='{}'::jsonb)
            OR
            (origin='provider' AND provider IS NOT NULL AND provider ~ '^[a-z][a-z0-9_-]{0,63}
CREATE TABLE IF NOT EXISTS contact_products (
    run_id UUID NOT NULL REFERENCES propagation_runs(id) ON DELETE CASCADE,
    station_id BIGINT NOT NULL REFERENCES ground_stations(id) ON DELETE CASCADE,
    geometry_key TEXT NOT NULL CHECK (char_length(geometry_key) = 64),
    algorithm_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('running','ready','error')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    coverage JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(coverage) = 'array'),
    windows JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(windows) = 'array'),
    sample_count INTEGER NOT NULL DEFAULT 0 CHECK (sample_count >= 0),
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    retry_at TIMESTAMPTZ,
    error TEXT,
    PRIMARY KEY (run_id, station_id, geometry_key, algorithm_version),
    CHECK (status <> 'ready' OR completed_at IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS ix_contact_products_station ON contact_products(station_id,run_id);
CREATE INDEX IF NOT EXISTS ix_contact_products_cleanup ON contact_products(updated_at);
"""


def migrate_schema() -> bool:
    """Apply legacy conversion and additive worker/application schema updates.

    Returns True only when the pre-#12 TLE schema was converted.
    """
    with connect() as connection:
        connection.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_LOCK_ID,))
        state = connection.execute(
            """
            SELECT
                to_regclass('public.tle_sets') IS NOT NULL AS has_legacy_tle,
                to_regclass('public.orbital_element_sets') IS NOT NULL AS has_element_sets
            """
        ).fetchone()
        migrated_legacy = bool(state["has_legacy_tle"] and not state["has_element_sets"])
        if migrated_legacy:
            connection.execute(LEGACY_TO_ELEMENT_SET_SQL)
        connection.execute(CURRENT_SCHEMA_SQL)
        connection.execute(GROUND_STATIONS_SQL)
        # Existing GS-01/02 records had no configured range; preserve the
        # GS-03 legacy migration default if upgrading directly from that schema.
        connection.execute("ALTER TABLE ground_stations ADD COLUMN IF NOT EXISTS max_range_km BIGINT DEFAULT 1000")
        connection.execute("ALTER TABLE ground_stations ALTER COLUMN max_range_km DROP NOT NULL, ALTER COLUMN max_range_km DROP DEFAULT")
        connection.execute("""DO $migration$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='ground_stations'::regclass
               AND conname='ground_stations_max_range_km_check' AND
               pg_get_constraintdef(oid) NOT LIKE '%9007199254740991%') THEN
        ALTER TABLE ground_stations DROP CONSTRAINT ground_stations_max_range_km_check;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public'
               AND table_name='ground_stations' AND column_name='max_range_km' AND data_type<>'bigint') THEN
        ALTER TABLE ground_stations ALTER COLUMN max_range_km TYPE BIGINT;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='ground_stations'::regclass
                   AND conname='ground_stations_max_range_km_check') THEN
        ALTER TABLE ground_stations ADD CONSTRAINT ground_stations_max_range_km_check
            CHECK (max_range_km > 0 AND max_range_km <= 9007199254740991);
    END IF;
END; $migration$""")
        connection.execute(GROUND_STATION_CATALOGUE_SQL)
        connection.execute(CONTACT_PRODUCTS_SQL)
        connection.commit()
        return migrated_legacy


def migrate_legacy_schema() -> bool:
    """Backward-compatible migration entry point used by existing tests/tools."""
    return migrate_schema()

             AND provider_station_id IS NOT NULL AND char_length(btrim(provider_station_id)) BETWEEN 1 AND 256
             AND source_fetched_at IS NOT NULL AND source_metadata <> '{}'::jsonb)
        ));
    END IF;
END; $catalogue$;

CREATE UNIQUE INDEX IF NOT EXISTS ux_ground_stations_provider_identity
    ON ground_stations(provider,provider_station_id) WHERE origin='provider';
"""


CONTACT_PRODUCTS_SQL = r"""
CREATE TABLE IF NOT EXISTS contact_products (
    run_id UUID NOT NULL REFERENCES propagation_runs(id) ON DELETE CASCADE,
    station_id BIGINT NOT NULL REFERENCES ground_stations(id) ON DELETE CASCADE,
    geometry_key TEXT NOT NULL CHECK (char_length(geometry_key) = 64),
    algorithm_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('running','ready','error')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    coverage JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(coverage) = 'array'),
    windows JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(windows) = 'array'),
    sample_count INTEGER NOT NULL DEFAULT 0 CHECK (sample_count >= 0),
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    retry_at TIMESTAMPTZ,
    error TEXT,
    PRIMARY KEY (run_id, station_id, geometry_key, algorithm_version),
    CHECK (status <> 'ready' OR completed_at IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS ix_contact_products_station ON contact_products(station_id,run_id);
CREATE INDEX IF NOT EXISTS ix_contact_products_cleanup ON contact_products(updated_at);
"""


def migrate_schema() -> bool:
    """Apply legacy conversion and additive worker/application schema updates.

    Returns True only when the pre-#12 TLE schema was converted.
    """
    with connect() as connection:
        connection.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_LOCK_ID,))
        state = connection.execute(
            """
            SELECT
                to_regclass('public.tle_sets') IS NOT NULL AS has_legacy_tle,
                to_regclass('public.orbital_element_sets') IS NOT NULL AS has_element_sets
            """
        ).fetchone()
        migrated_legacy = bool(state["has_legacy_tle"] and not state["has_element_sets"])
        if migrated_legacy:
            connection.execute(LEGACY_TO_ELEMENT_SET_SQL)
        connection.execute(CURRENT_SCHEMA_SQL)
        connection.execute(GROUND_STATIONS_SQL)
        # Existing GS-01/02 records had no configured range; preserve the
        # GS-03 legacy migration default if upgrading directly from that schema.
        connection.execute("ALTER TABLE ground_stations ADD COLUMN IF NOT EXISTS max_range_km BIGINT DEFAULT 1000")
        connection.execute("ALTER TABLE ground_stations ALTER COLUMN max_range_km DROP NOT NULL, ALTER COLUMN max_range_km DROP DEFAULT")
        connection.execute("""DO $migration$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='ground_stations'::regclass
               AND conname='ground_stations_max_range_km_check' AND
               pg_get_constraintdef(oid) NOT LIKE '%9007199254740991%') THEN
        ALTER TABLE ground_stations DROP CONSTRAINT ground_stations_max_range_km_check;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public'
               AND table_name='ground_stations' AND column_name='max_range_km' AND data_type<>'bigint') THEN
        ALTER TABLE ground_stations ALTER COLUMN max_range_km TYPE BIGINT;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='ground_stations'::regclass
                   AND conname='ground_stations_max_range_km_check') THEN
        ALTER TABLE ground_stations ADD CONSTRAINT ground_stations_max_range_km_check
            CHECK (max_range_km > 0 AND max_range_km <= 9007199254740991);
    END IF;
END; $migration$""")
        connection.execute(CONTACT_PRODUCTS_SQL)
        connection.commit()
        return migrated_legacy


def migrate_legacy_schema() -> bool:
    """Backward-compatible migration entry point used by existing tests/tools."""
    return migrate_schema()
