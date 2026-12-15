"""Trusted adapter-to-registry boundary. No public import route in GS-CAT-01."""
from psycopg.types.json import Jsonb
from .ground_station_catalogue import CatalogueStation


def upsert_catalogue_station(connection, station: CatalogueStation) -> dict:
    """Import inactive; refresh only newer provider data, preserving local state.

    Caller owns the transaction. Stable provider identity is enforced by SQL,
    so retries and concurrent imports cannot duplicate a station. A stale or
    equal retrieval timestamp never overwrites a newer source definition.
    """
    fields = station.registry_fields()
    fields["source_metadata"] = Jsonb(station.provenance())
    record = connection.execute("""
        INSERT INTO ground_stations
          (origin,provider,provider_station_id,name,latitude_deg,longitude_deg,
           altitude_m,min_elevation_deg,max_range_km,enabled,source_fetched_at,source_metadata)
        VALUES ('provider',%(provider)s,%(provider_station_id)s,%(name)s,%(latitude_deg)s,
                %(longitude_deg)s,%(altitude_m)s,%(min_elevation_deg)s,%(max_range_km)s,
                FALSE,%(source_fetched_at)s,%(source_metadata)s)
        ON CONFLICT (provider,provider_station_id) WHERE origin='provider'
        DO UPDATE SET name=EXCLUDED.name,latitude_deg=EXCLUDED.latitude_deg,
            longitude_deg=EXCLUDED.longitude_deg,altitude_m=EXCLUDED.altitude_m,
            min_elevation_deg=EXCLUDED.min_elevation_deg,max_range_km=EXCLUDED.max_range_km,
            source_fetched_at=EXCLUDED.source_fetched_at,source_metadata=EXCLUDED.source_metadata,
            updated_at=NOW()
        WHERE ground_stations.source_fetched_at < EXCLUDED.source_fetched_at
        RETURNING *
    """, fields).fetchone()
    if record is None:
        record = connection.execute("""
            SELECT * FROM ground_stations WHERE origin='provider' AND provider=%s AND provider_station_id=%s
        """, (station.provider, station.provider_station_id)).fetchone()
    if record is None:
        raise RuntimeError("catalogue station disappeared during import")
    return record


def insert_catalogue_station(connection, station: CatalogueStation):
    """Bulk import is insert-only, including on concurrent identity conflict."""
    fields = station.registry_fields()
    fields["source_metadata"] = Jsonb(station.provenance())
    return connection.execute("""
        INSERT INTO ground_stations
          (origin,provider,provider_station_id,name,latitude_deg,longitude_deg,
           altitude_m,min_elevation_deg,max_range_km,enabled,source_fetched_at,source_metadata)
        VALUES ('provider',%(provider)s,%(provider_station_id)s,%(name)s,%(latitude_deg)s,
                %(longitude_deg)s,%(altitude_m)s,%(min_elevation_deg)s,%(max_range_km)s,
                FALSE,%(source_fetched_at)s,%(source_metadata)s)
        ON CONFLICT (provider,provider_station_id) WHERE origin='provider' DO NOTHING
        RETURNING id
    """, fields).fetchone()
