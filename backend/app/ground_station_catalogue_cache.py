"""Persistent catalogue snapshots, separate from the managed station registry.

Callers own transactions. Publish only a fully acquired and validated snapshot.
"""
from datetime import datetime, timezone
import unicodedata
from uuid import uuid4

from psycopg.types.json import Jsonb
from .ground_station_catalogue import CatalogueStation, CatalogueUnavailable

MAX_STATIONS = 10000

CACHE_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS gs_catalogue_snapshots (
    provider TEXT PRIMARY KEY,
    generation UUID NOT NULL,
    refreshed_at TIMESTAMPTZ NOT NULL,
    station_count INTEGER NOT NULL CHECK (station_count BETWEEN 1 AND 10000),
    rejected_count INTEGER NOT NULL DEFAULT 0 CHECK (rejected_count >= 0)
);
CREATE TABLE IF NOT EXISTS gs_catalogue_records (
    provider TEXT NOT NULL REFERENCES gs_catalogue_snapshots(provider) ON DELETE CASCADE,
    external_id TEXT NOT NULL,
    search_text TEXT NOT NULL,
    definition JSONB NOT NULL CHECK (jsonb_typeof(definition)='object'),
    PRIMARY KEY(provider, external_id)
);
CREATE TABLE IF NOT EXISTS gs_catalogue_refresh_state (
    provider TEXT PRIMARY KEY,
    requested_at TIMESTAMPTZ,
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    last_error TEXT,
    status TEXT NOT NULL CHECK (status IN ('pending','running','ready','error'))
);
"""


def fold(value):
    return "".join(c for c in unicodedata.normalize("NFKD", value.casefold())
                   if not unicodedata.combining(c))


def search_text(station):
    aliases = station.metadata.get("aliases", [])
    terms = [station.name, station.provider_station_id, station.operator,
             station.network, station.metadata.get("site"),
             station.metadata.get("qthlocator")]
    if isinstance(aliases, list):
        terms.extend(a for a in aliases if isinstance(a, str))
    return fold(" ".join(str(t) for t in terms if t is not None))


def validate_snapshot(provider, stations):
    if not 1 <= len(stations) <= MAX_STATIONS:
        raise CatalogueUnavailable("catalogue snapshot empty or exceeds station budget")
    seen = set()
    for station in stations:
        if station.provider != provider or station.provider_station_id in seen:
            raise CatalogueUnavailable("catalogue identity mismatch or duplicate")
        seen.add(station.provider_station_id)


def publish_snapshot(connection, provider, stations, rejected_count=0):
    """Atomic replacement. A failed transaction leaves the previous generation."""
    validate_snapshot(provider, stations)
    generation = uuid4()
    connection.execute("""
        INSERT INTO gs_catalogue_snapshots
            (provider,generation,refreshed_at,station_count,rejected_count)
        VALUES (%s,%s,%s,%s,%s)
        ON CONFLICT(provider) DO UPDATE SET generation=EXCLUDED.generation,
            refreshed_at=EXCLUDED.refreshed_at,station_count=EXCLUDED.station_count,
            rejected_count=EXCLUDED.rejected_count
        """, (provider,generation,datetime.now(timezone.utc),len(stations),rejected_count))
    connection.execute("DELETE FROM gs_catalogue_records WHERE provider=%s", (provider,))
    with connection.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO gs_catalogue_records(provider,external_id,search_text,definition)
            VALUES (%s,%s,%s,%s)
            """, [(provider,s.provider_station_id,search_text(s),
                    Jsonb(s.model_dump(mode="json"))) for s in stations])
    return generation


def resolve_cached(connection, provider, external_id):
    row = connection.execute("""
        SELECT definition FROM gs_catalogue_records WHERE provider=%s AND external_id=%s
        """, (provider,external_id)).fetchone()
    return CatalogueStation.model_validate(row["definition"]) if row else None


def cached_status(connection, provider):
    return connection.execute("""
        SELECT p.provider, s.generation, s.refreshed_at, s.station_count,
               s.rejected_count, COALESCE(r.status,'pending') AS status,
               r.requested_at,r.started_at,r.finished_at,r.last_error,
               COALESCE(s.refreshed_at < NOW()-INTERVAL '24 hours', TRUE) AS stale
        FROM (SELECT %s::text AS provider) p
        LEFT JOIN gs_catalogue_snapshots s USING(provider)
        LEFT JOIN gs_catalogue_refresh_state r USING(provider)
        """, (provider,)).fetchone()


def search_cached(connection, provider, query, cursor=None, limit=25):
    """Single SQL statement binds page and generation to a consistent snapshot."""
    from .ground_station_catalogue import InvalidCatalogueQuery
    import re
    import hashlib
    clean = fold(query.strip())
    key = hashlib.sha256(clean.encode()).hexdigest()[:12]
    offset = 0
    expected = None
    if cursor:
        match = re.fullmatch(r"([a-f0-9]{32}):([a-f0-9]{12}):([0-9]{1,5})", cursor)
        if not match or match[2] != key or int(match[3]) >= MAX_STATIONS:
            raise InvalidCatalogueQuery("invalid catalogue cursor")
        expected, offset = match[1], int(match[3])
    if not 1 <= limit <= 100:
        raise InvalidCatalogueQuery("invalid catalogue limit")
    row = connection.execute("""
        SELECT s.generation,s.rejected_count,
               COALESCE((SELECT jsonb_agg(x.definition ORDER BY x.sort_name,x.external_id)
                FROM (SELECT definition, lower(definition->>'name') AS sort_name,external_id
                      FROM gs_catalogue_records
                      WHERE provider=s.provider AND
                      CASE WHEN %s THEN external_id=%s ELSE strpos(search_text,%s)>0 OR %s='' END
                      ORDER BY sort_name,external_id OFFSET %s LIMIT %s) x),'[]'::jsonb) AS records
        FROM gs_catalogue_snapshots s WHERE s.provider=%s
        """, (clean.isdecimal(),clean,clean,clean,offset,limit+1,provider)).fetchone()
    if row is None:
        raise CatalogueUnavailable("catalogue not synchronized; request refresh")
    generation = row["generation"].hex
    if expected and expected != generation:
        raise InvalidCatalogueQuery("catalogue changed; restart browsing")
    records = row["records"]
    next_cursor = f"{generation}:{key}:{offset+limit}" if len(records)>limit else None
    return [CatalogueStation.model_validate(s) for s in records[:limit]],next_cursor,row["rejected_count"]
