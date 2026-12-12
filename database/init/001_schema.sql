CREATE TABLE IF NOT EXISTS satellites (id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL, active BOOLEAN NOT NULL DEFAULT FALSE, object_type TEXT NOT NULL DEFAULT 'payload', provider_preference TEXT, provider_priority TEXT[] NOT NULL DEFAULT ARRAY['celestrak']::TEXT[] CONSTRAINT provider_priority_cardinality_check CHECK (cardinality(provider_priority) BETWEEN 1 AND 8), metadata JSONB NOT NULL DEFAULT '{}'::jsonb, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
CREATE INDEX IF NOT EXISTS ix_satellites_active_name ON satellites (active, name);
CREATE TABLE IF NOT EXISTS satellite_identifiers (id BIGSERIAL PRIMARY KEY, satellite_id BIGINT NOT NULL REFERENCES satellites(id) ON DELETE CASCADE, namespace TEXT NOT NULL, value TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), UNIQUE (namespace, value), UNIQUE (satellite_id, namespace));
CREATE INDEX IF NOT EXISTS ix_satellite_identifiers_satellite ON satellite_identifiers (satellite_id);
CREATE TABLE IF NOT EXISTS satellite_groups (id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL, group_type TEXT NOT NULL DEFAULT 'custom' CHECK (group_type IN ('constellation', 'custom', 'mission')), source TEXT NOT NULL DEFAULT 'user', source_key TEXT, metadata JSONB NOT NULL DEFAULT '{}'::jsonb, display_requested_until TIMESTAMPTZ, display_prediction_hours INTEGER NOT NULL DEFAULT 3 CHECK (display_prediction_hours > 0 AND display_prediction_hours <= 336), display_step_seconds INTEGER NOT NULL DEFAULT 120 CHECK (display_step_seconds >= 10 AND display_step_seconds <= 3600), display_provider_refreshed_at TIMESTAMPTZ, display_provider_failures INTEGER NOT NULL DEFAULT 0 CHECK (display_provider_failures >= 0), display_provider_retry_at TIMESTAMPTZ, display_provider_last_error TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
CREATE INDEX IF NOT EXISTS ix_satellite_groups_type_name ON satellite_groups (group_type, name);
CREATE INDEX IF NOT EXISTS ix_satellite_groups_display_requested ON satellite_groups (display_requested_until) WHERE display_requested_until IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_satellite_groups_source_key ON satellite_groups (source, source_key) WHERE source_key IS NOT NULL;
CREATE TABLE IF NOT EXISTS satellite_group_members (group_id BIGINT NOT NULL REFERENCES satellite_groups(id) ON DELETE CASCADE, satellite_id BIGINT NOT NULL REFERENCES satellites(id) ON DELETE CASCADE, metadata JSONB NOT NULL DEFAULT '{}'::jsonb, added_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), PRIMARY KEY (group_id, satellite_id));
CREATE INDEX IF NOT EXISTS ix_satellite_group_members_satellite ON satellite_group_members (satellite_id, group_id);
CREATE TABLE IF NOT EXISTS orbital_element_sets (id BIGSERIAL PRIMARY KEY, satellite_id BIGINT NOT NULL REFERENCES satellites(id) ON DELETE CASCADE, epoch TIMESTAMPTZ NOT NULL, source TEXT NOT NULL, source_format TEXT NOT NULL, mean_element_theory TEXT NOT NULL DEFAULT 'SGP4', mean_motion DOUBLE PRECISION, eccentricity DOUBLE PRECISION, inclination_deg DOUBLE PRECISION, ra_of_asc_node_deg DOUBLE PRECISION, arg_of_pericenter_deg DOUBLE PRECISION, mean_anomaly_deg DOUBLE PRECISION, bstar DOUBLE PRECISION, mean_motion_dot DOUBLE PRECISION, mean_motion_ddot DOUBLE PRECISION, element_set_no INTEGER, rev_at_epoch INTEGER, fingerprint TEXT, raw_payload JSONB NOT NULL DEFAULT '{}'::jsonb, fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
CREATE INDEX IF NOT EXISTS ix_orbital_element_sets_satellite_epoch ON orbital_element_sets (satellite_id, epoch DESC);
CREATE UNIQUE INDEX IF NOT EXISTS ux_orbital_element_sets_source_fingerprint ON orbital_element_sets (satellite_id, source, fingerprint) WHERE fingerprint IS NOT NULL;
CREATE TABLE IF NOT EXISTS provider_fetch_state (satellite_id BIGINT NOT NULL REFERENCES satellites(id) ON DELETE CASCADE, provider TEXT NOT NULL, last_attempt_at TIMESTAMPTZ, last_success_at TIMESTAMPTZ, last_error TEXT, latest_element_set_id BIGINT REFERENCES orbital_element_sets(id) ON DELETE SET NULL, consecutive_failures INTEGER NOT NULL DEFAULT 0 CHECK (consecutive_failures >= 0), next_retry_at TIMESTAMPTZ, last_error_at TIMESTAMPTZ, PRIMARY KEY (satellite_id, provider));
CREATE TABLE IF NOT EXISTS propagation_runs (id UUID PRIMARY KEY, satellite_id BIGINT NOT NULL REFERENCES satellites(id) ON DELETE CASCADE, source_element_set_id BIGINT REFERENCES orbital_element_sets(id) ON DELETE SET NULL, generated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), start_time TIMESTAMPTZ NOT NULL, end_time TIMESTAMPTZ NOT NULL, step_seconds INTEGER NOT NULL CHECK (step_seconds > 0), sampling_policy JSONB NOT NULL DEFAULT '{}'::jsonb, status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'completed', 'failed')), is_mock BOOLEAN NOT NULL DEFAULT FALSE, CHECK (end_time > start_time));
CREATE INDEX IF NOT EXISTS ix_propagation_runs_satellite_time ON propagation_runs (satellite_id, generated_at DESC, start_time, end_time);
CREATE INDEX IF NOT EXISTS ix_propagation_runs_completed_satellite_generated ON propagation_runs (satellite_id, generated_at DESC) INCLUDE (start_time, end_time, step_seconds, source_element_set_id, is_mock) WHERE status = 'completed';
CREATE TABLE IF NOT EXISTS position_samples (run_id UUID NOT NULL REFERENCES propagation_runs(id) ON DELETE CASCADE, satellite_id BIGINT NOT NULL REFERENCES satellites(id) ON DELETE CASCADE, sample_time TIMESTAMPTZ NOT NULL, x_ecef_km DOUBLE PRECISION NOT NULL, y_ecef_km DOUBLE PRECISION NOT NULL, z_ecef_km DOUBLE PRECISION NOT NULL, lat_deg DOUBLE PRECISION NOT NULL, lon_deg DOUBLE PRECISION NOT NULL, altitude_km DOUBLE PRECISION NOT NULL, PRIMARY KEY (run_id, sample_time));
CREATE INDEX IF NOT EXISTS ix_position_samples_satellite_time ON position_samples (satellite_id, sample_time);
CREATE TABLE IF NOT EXISTS satellite_current_state (satellite_id BIGINT PRIMARY KEY REFERENCES satellites(id) ON DELETE CASCADE, state_time TIMESTAMPTZ NOT NULL, x_ecef_km DOUBLE PRECISION NOT NULL, y_ecef_km DOUBLE PRECISION NOT NULL, z_ecef_km DOUBLE PRECISION NOT NULL, lat_deg DOUBLE PRECISION NOT NULL, lon_deg DOUBLE PRECISION NOT NULL, altitude_km DOUBLE PRECISION NOT NULL, source_run_id UUID NOT NULL REFERENCES propagation_runs(id) ON DELETE CASCADE, source_element_set_id BIGINT REFERENCES orbital_element_sets(id) ON DELETE SET NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
CREATE INDEX IF NOT EXISTS ix_satellite_current_state_time ON satellite_current_state (state_time);
CREATE TABLE IF NOT EXISTS propagation_jobs (id BIGSERIAL PRIMARY KEY, satellite_id BIGINT NOT NULL REFERENCES satellites(id) ON DELETE CASCADE, element_set_id BIGINT NOT NULL REFERENCES orbital_element_sets(id) ON DELETE CASCADE, requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), history_hours INTEGER NOT NULL DEFAULT 48 CHECK (history_hours >= 0), horizon_days INTEGER NOT NULL DEFAULT 14 CHECK (horizon_days > 0), horizon_hours INTEGER CHECK (horizon_hours IS NULL OR horizon_hours > 0), step_seconds INTEGER NOT NULL DEFAULT 60 CHECK (step_seconds > 0), status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'running', 'completed', 'failed', 'cancelled')), started_at TIMESTAMPTZ, finished_at TIMESTAMPTZ, error TEXT);
CREATE INDEX IF NOT EXISTS ix_propagation_jobs_status_requested ON propagation_jobs (status, requested_at);
CREATE UNIQUE INDEX IF NOT EXISTS ux_propagation_jobs_active_element ON propagation_jobs (element_set_id) WHERE status IN ('pending', 'running');
CREATE TABLE IF NOT EXISTS prediction_error_daily (id BIGSERIAL PRIMARY KEY, satellite_id BIGINT NOT NULL REFERENCES satellites(id) ON DELETE CASCADE, evaluated_run_id UUID NOT NULL REFERENCES propagation_runs(id) ON DELETE CASCADE, reference_element_set_id BIGINT REFERENCES orbital_element_sets(id) ON DELETE SET NULL, horizon_day SMALLINT NOT NULL CHECK (horizon_day BETWEEN 1 AND 30), mean_error_km DOUBLE PRECISION NOT NULL CHECK (mean_error_km >= 0), rms_error_km DOUBLE PRECISION NOT NULL CHECK (rms_error_km >= 0), p95_error_km DOUBLE PRECISION NOT NULL CHECK (p95_error_km >= 0), max_error_km DOUBLE PRECISION NOT NULL CHECK (max_error_km >= 0), sample_count INTEGER NOT NULL CHECK (sample_count >= 0), evaluated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), reference_kind TEXT NOT NULL DEFAULT 'orbital_element_set', UNIQUE (evaluated_run_id, horizon_day));
CREATE INDEX IF NOT EXISTS ix_prediction_error_satellite_horizon ON prediction_error_daily (satellite_id, horizon_day, evaluated_at DESC);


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

             AND provider_station_id IS NOT NULL AND char_length(btrim(provider_station_id)) BETWEEN 1 AND 256
             AND source_fetched_at IS NOT NULL AND source_metadata <> '{}'::jsonb)
        ));
    END IF;
END; $catalogue$;

CREATE UNIQUE INDEX IF NOT EXISTS ux_ground_stations_provider_identity
    ON ground_stations(provider,provider_station_id) WHERE origin='provider';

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
