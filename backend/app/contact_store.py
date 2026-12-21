"""Persistent contact product keys and bounded reconciliation.

One session-level advisory lock is held by the contact worker while selecting
and building a product. Committed 'running' rows survive process failure and
are reclaimed by the next lock holder. No geometry work in API handlers.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from .contact_intervals import ALGORITHM_VERSION, ContactIntervals, station_geometry_key
from .ground_station_visibility import StationGeometry

# Different from the schema-migration lock. Only contact workers acquire this.
CONTACT_WORKER_LOCK = 781024620014
MAX_CONTACT_SATELLITES = 1000
ANALYSIS_LEASE_SECONDS = 60
# Global admission, not a per-request limit. Individually monitored objects
# have priority over display-leased group members; stable IDs break ties.
REQUESTED_SATELLITES = f"""
    SELECT s.id
    FROM satellites s
    JOIN (
        SELECT id FROM satellites WHERE active
        UNION
        SELECT gm.satellite_id FROM satellite_group_members gm
        JOIN satellite_groups g ON g.id=gm.group_id
        WHERE g.display_requested_until > NOW()
    ) requested ON requested.id=s.id
    ORDER BY s.active DESC,s.id
    LIMIT {MAX_CONTACT_SATELLITES}
"""


def admitted_satellite_ids(connection) -> list[int]:
    return [row["id"] for row in connection.execute(REQUESTED_SATELLITES).fetchall()]


@dataclass(frozen=True)
class ProductKey:
    run_id: UUID
    station_id: int
    geometry_key: str
    algorithm_version: str = ALGORITHM_VERSION

    def params(self):
        return self.run_id, self.station_id, self.geometry_key, self.algorithm_version


def geometry_from_row(row: dict[str, Any]) -> StationGeometry:
    return StationGeometry(latitude_deg=row["latitude_deg"], longitude_deg=row["longitude_deg"],
                           altitude_m=row["altitude_m"], min_elevation_deg=row["min_elevation_deg"],
                           max_range_km=row["max_range_km"], enabled=row["enabled"])


def select_station_geometries(connection, hidden_ids: set[int] | None = None,
                              *, enabled_only: bool = True) -> dict[int, StationGeometry]:
    rows = connection.execute(
        "SELECT id,latitude_deg,longitude_deg,altitude_m,min_elevation_deg,max_range_km,enabled "
        "FROM ground_stations WHERE (%s=FALSE OR enabled) ORDER BY id", (enabled_only,),
    ).fetchall()
    return {row["id"]: geometry_from_row(row) for row in rows
            if row["id"] not in (hidden_ids or set())}


def _scope_arrays(stations: dict[int, StationGeometry]):
    return list(stations), [station_geometry_key(s) for s in stations.values()]


def claim_next_product(connection, stations: dict[int, StationGeometry], *, live_visible: bool = True) -> dict[str, Any] | None:
    """Claim at most one current monitored run / eligible station pair.

    Missing rows are implicit pending. A superseded or hidden pair is not
    eligible for claim. Ready products, including empty ones, are immutable.
    """
    if not stations:
        return None
    ids, keys = _scope_arrays(stations)
    row = connection.execute(f"""
        WITH requested AS ({REQUESTED_SATELLITES}),
        eligible AS (
            SELECT * FROM unnest(%s::bigint[], %s::text[]) AS e(station_id,geometry_key)
        )
        SELECT pr.id AS run_id, pr.satellite_id, pr.generated_at, pr.step_seconds,
               pr.sampling_policy, e.station_id, e.geometry_key
        FROM requested req
        JOIN satellite_current_state scs ON scs.satellite_id=req.id
        JOIN propagation_runs pr ON pr.id=scs.source_run_id AND pr.status='completed'
        CROSS JOIN eligible e
        LEFT JOIN contact_analysis_leases a ON a.run_id=pr.id AND a.station_id=e.station_id AND a.expires_at>NOW()
        LEFT JOIN contact_products p ON p.run_id=pr.id AND p.station_id=e.station_id
            AND p.geometry_key=e.geometry_key AND p.algorithm_version=%s
        WHERE (%s OR a.run_id IS NOT NULL) AND (p.run_id IS NULL OR p.status='running'
               OR (p.status='error' AND p.retry_at <= NOW()))
        ORDER BY (a.run_id IS NULL), (p.run_id IS NOT NULL), pr.generated_at DESC, pr.id, e.station_id
        LIMIT 1
    """, (ids, keys, ALGORITHM_VERSION, live_visible)).fetchone()
    if row is None:
        return None
    key = ProductKey(row["run_id"], row["station_id"], row["geometry_key"])
    claimed = connection.execute("""
        INSERT INTO contact_products(run_id,station_id,geometry_key,algorithm_version,status,attempts)
        VALUES (%s,%s,%s,%s,'running',1)
        ON CONFLICT (run_id,station_id,geometry_key,algorithm_version)
        DO UPDATE SET status='running',attempts=contact_products.attempts+1,
            started_at=NOW(),updated_at=NOW(),completed_at=NULL,retry_at=NULL,error=NULL
        WHERE contact_products.status <> 'ready'
        RETURNING attempts
    """, key.params()).fetchone()
    if claimed is None:
        return None
    return {**row, "key": key, "attempts": claimed["attempts"]}


def product_still_requested(connection, key: ProductKey, *, live_visible: bool = True) -> bool:
    row = connection.execute(f"""
        WITH requested AS ({REQUESTED_SATELLITES})
        SELECT gs.latitude_deg,gs.longitude_deg,gs.altitude_m,gs.min_elevation_deg,
               gs.max_range_km,gs.enabled
        FROM ground_stations gs
        JOIN propagation_runs pr ON pr.id=%s AND pr.status='completed'
        JOIN satellite_current_state scs ON scs.source_run_id=pr.id
        JOIN requested req ON req.id=scs.satellite_id
        WHERE gs.id=%s AND gs.enabled AND (%s OR EXISTS (
            SELECT 1 FROM contact_analysis_leases a WHERE a.run_id=pr.id AND a.station_id=gs.id AND a.expires_at>NOW()
        ))
    """, (key.run_id, key.station_id, live_visible)).fetchone()
    return row is not None and station_geometry_key(geometry_from_row(row)) == key.geometry_key


def _interval_payload(intervals):
    return [{"start": i.start.astimezone(timezone.utc).isoformat(),
             "end": i.end.astimezone(timezone.utc).isoformat()} for i in intervals]


def publish_product(connection, key: ProductKey, product: ContactIntervals, sample_count: int) -> bool:
    result = connection.execute("""
        UPDATE contact_products SET status='ready',coverage=%s,windows=%s,sample_count=%s,
            updated_at=NOW(),completed_at=NOW(),retry_at=NULL,error=NULL
        WHERE run_id=%s AND station_id=%s AND geometry_key=%s AND algorithm_version=%s
          AND status='running'
    """, (Jsonb(_interval_payload(product.coverage)), Jsonb(_interval_payload(product.windows)),
          sample_count, *key.params()))
    return result.rowcount == 1


def discard_running_product(connection, key: ProductKey) -> None:
    connection.execute("""
        DELETE FROM contact_products WHERE run_id=%s AND station_id=%s
          AND geometry_key=%s AND algorithm_version=%s AND status='running'
    """, key.params())


def fail_product(connection, key: ProductKey, error: Exception, delay_seconds: int) -> None:
    connection.execute("""
        UPDATE contact_products SET status='error',updated_at=NOW(),
            retry_at=NOW()+(%s*INTERVAL '1 second'),error=%s
        WHERE run_id=%s AND station_id=%s AND geometry_key=%s AND algorithm_version=%s
          AND status='running'
    """, (delay_seconds, str(error)[:2000], *key.params()))


def prune_contact_products(connection, retention_hours: int, batch_size: int,
                           now: datetime | None = None) -> int:
    if retention_hours < 0 or batch_size <= 0:
        raise ValueError("invalid contact retention policy")
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(hours=retention_hours)
    stations = select_station_geometries(connection, enabled_only=False)
    ids, keys = _scope_arrays(stations)
    result = connection.execute(f"""
        WITH requested AS ({REQUESTED_SATELLITES}),
        current_runs AS (
            SELECT scs.source_run_id AS id FROM satellite_current_state scs
            JOIN requested req ON req.id=scs.satellite_id
        ), geometry AS (
            SELECT * FROM unnest(%s::bigint[],%s::text[]) AS g(station_id,geometry_key)
        ), obsolete AS (
            SELECT p.ctid FROM contact_products p
            WHERE p.updated_at < %s AND (
                p.algorithm_version <> %s OR
                NOT EXISTS (SELECT 1 FROM current_runs r WHERE r.id=p.run_id) OR
                NOT EXISTS (SELECT 1 FROM geometry g WHERE g.station_id=p.station_id AND g.geometry_key=p.geometry_key)
            )
            ORDER BY p.updated_at LIMIT %s
        )
        DELETE FROM contact_products p USING obsolete o WHERE p.ctid=o.ctid
    """, (ids, keys, cutoff, ALGORITHM_VERSION, batch_size))
    connection.execute("""
        DELETE FROM contact_analysis_leases WHERE ctid IN (
          SELECT ctid FROM contact_analysis_leases WHERE expires_at<=NOW() ORDER BY expires_at LIMIT %s
        )
    """, (batch_size,))
    return max(0, result.rowcount)
