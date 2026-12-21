"""Read-only contact products and bounded analysis demand; no numerical work in API handlers."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .config import settings
from .contact_intervals import ALGORITHM_VERSION, station_geometry_key
from .contact_store import geometry_from_row, admitted_satellite_ids, MAX_CONTACT_SATELLITES, ANALYSIS_LEASE_SECONDS
from .db import connect
from .ground_station_contacts_api import Id, MAX_STATIONS, MAX_SATELLITES, MAX_PAIRS
from .provider_resilience import source_freshness

router = APIRouter(prefix="/api/v1/contacts", tags=["contacts"])
MAX_PRODUCT_INTERVALS = 100_000


class RunSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    satellite_id: Id
    run_id: UUID


class ProductSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    station_ids: list[Id] = Field(min_length=1, max_length=MAX_STATIONS)
    runs: list[RunSelection] = Field(min_length=1, max_length=MAX_SATELLITES)

    @field_validator("station_ids")
    @classmethod
    def unique_stations(cls, values):
        return list(dict.fromkeys(values))

    @model_validator(mode="after")
    def bound_selection(self):
        if len({r.satellite_id for r in self.runs}) != len(self.runs):
            raise ValueError("one exact run per satellite required")
        if len(self.station_ids) * len(self.runs) > MAX_PAIRS:
            raise ValueError(f"contact selection exceeds {MAX_PAIRS} pairs")
        return self


def run_provenance(row, now):
    mock = bool(row["is_mock"])
    epoch = row["element_epoch"]
    age, freshness = source_freshness(epoch, now, settings.provider_refresh_seconds)
    # source_freshness uses integer age and inclusive stale threshold.
    valid_until = (epoch + timedelta(seconds=max(max(1,settings.provider_refresh_seconds)*6,86400)+1)
                   if epoch is not None and not mock else None)
    return {
        "satellite_id": row["satellite_id"], "run_id": str(row["run_id"]),
        "generated_at": row["generated_at"], "start_time": row["start_time"],
        "end_time": row["end_time"], "source_element_set_id": row["source_element_set_id"],
        "element_epoch": epoch, "element_source": row["element_source"],
        "element_age_seconds": age, "freshness": "synthetic" if mock else freshness,
        "is_mock": mock, "valid_until": valid_until,
    }


def read_products(connection, value: ProductSelection, now: datetime):
    stations = connection.execute("""
        SELECT id,name,latitude_deg,longitude_deg,altitude_m,min_elevation_deg,max_range_km,enabled
        FROM ground_stations WHERE id=ANY(%s::bigint[]) ORDER BY id
    """, (value.station_ids,)).fetchall()
    enabled = [{**s, "geometry_key":station_geometry_key(geometry_from_row(s))}
               for s in stations if s["enabled"]]
    result = {
        "generated_at": now, "algorithm_version": ALGORITHM_VERSION,
        "model":"wgs84-geometric", "rf_verified":False,
        "stations": enabled, "runs": [], "products": [],
        "missing_station_ids": sorted(set(value.station_ids)-{s["id"] for s in stations}),
        "disabled_station_ids": [s["id"] for s in stations if not s["enabled"]],
        "unavailable_run_ids": [], "excluded_satellite_ids": [],
    }
    if not enabled:
        return result
    admitted = set(admitted_satellite_ids(connection))
    selected = [r for r in value.runs if r.satellite_id in admitted]
    result["excluded_satellite_ids"] = [r.satellite_id for r in value.runs if r.satellite_id not in admitted]
    run_ids = [r.run_id for r in selected]
    satellite_ids = [r.satellite_id for r in selected]
    if not selected:
        result["unavailable_run_ids"] = [str(r.run_id) for r in value.runs]
        return result
    runs = connection.execute("""
        WITH selected AS (
          SELECT * FROM unnest(%s::uuid[],%s::bigint[]) AS q(run_id,satellite_id)
        )
        SELECT pr.id AS run_id,pr.satellite_id,pr.generated_at,pr.start_time,pr.end_time,
               pr.source_element_set_id,pr.is_mock,oes.epoch AS element_epoch,
               oes.source AS element_source,scs.source_run_id=pr.id AS is_current
        FROM selected q JOIN propagation_runs pr ON pr.id=q.run_id
          AND pr.satellite_id=q.satellite_id AND pr.status='completed'
        LEFT JOIN orbital_element_sets oes ON oes.id=pr.source_element_set_id
        LEFT JOIN satellite_current_state scs ON scs.satellite_id=pr.satellite_id
        ORDER BY pr.satellite_id
    """, (run_ids,satellite_ids)).fetchall()
    result["runs"] = [run_provenance(r,now) for r in runs]
    valid_runs = {r["run_id"]:r for r in runs}
    result["unavailable_run_ids"] = [str(r.run_id) for r in value.runs if r.run_id not in valid_runs or r.satellite_id not in admitted]
    if not runs:
        return result
    params = ([s["id"] for s in enabled], [s["geometry_key"] for s in enabled],
              list(valid_runs), ALGORITHM_VERSION)
    join = """
        FROM unnest(%s::bigint[],%s::text[]) AS s(station_id,geometry_key)
        CROSS JOIN unnest(%s::uuid[]) AS r(run_id)
        LEFT JOIN contact_products p ON p.run_id=r.run_id AND p.station_id=s.station_id
            AND p.geometry_key=s.geometry_key AND p.algorithm_version=%s
    """
    budget = connection.execute(
        "SELECT COALESCE(sum(jsonb_array_length(p.coverage)+jsonb_array_length(p.windows)),0) AS n"+join,
        params).fetchone()["n"]
    if budget > MAX_PRODUCT_INTERVALS:
        raise HTTPException(413,"contact product response exceeds interval budget; reduce selection")
    products = connection.execute("""
        SELECT r.run_id,s.station_id,s.geometry_key,p.status,p.completed_at,p.retry_at,p.sample_count,
               p.coverage,p.windows
    """+join+" ORDER BY r.run_id,s.station_id",params).fetchall()
    result["products"] = [
        {**p, "run_id":str(p["run_id"]),
         "satellite_id":valid_runs[p["run_id"]]["satellite_id"],
         "status":p["status"] or ("pending" if valid_runs[p["run_id"]]["is_current"] else "unavailable"),
         "coverage":p["coverage"] if p["status"]=="ready" else [],
         "windows":p["windows"] if p["status"]=="ready" else []}
        for p in products
    ]
    return result


@router.post("/products")
def contact_products(value: ProductSelection):
    with connect() as connection:
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        return read_products(connection,value,datetime.now(timezone.utc))


@router.get("/admission")
def contact_admission():
    """Lightweight live allocation; independent of display time and products."""
    with connect() as connection:
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        ids=admitted_satellite_ids(connection)
    return {"max_monitored_satellites":MAX_CONTACT_SATELLITES,"satellite_ids":ids}

@router.post("/analysis-demand")
def contact_analysis_demand(value: ProductSelection):
    """Renew bounded, short-lived analysis demand without evaluating geometry.

    The read-only products endpoint remains unchanged. Only the exact current
    run of one admitted satellite and enabled stations can be scheduled.
    """
    if len(value.runs) != 1:
        raise HTTPException(422, "analysis demand requires one satellite")
    run = value.runs[0]
    with connect() as connection:
        if run.satellite_id not in set(admitted_satellite_ids(connection)):
            return {"leased_pairs": 0, "lease_seconds": ANALYSIS_LEASE_SECONDS}
        result = connection.execute("""
            INSERT INTO contact_analysis_leases(run_id,station_id,expires_at)
            SELECT pr.id,gs.id,NOW()+(%s*INTERVAL '1 second')
            FROM propagation_runs pr
            JOIN satellite_current_state scs ON scs.source_run_id=pr.id AND scs.satellite_id=pr.satellite_id
            CROSS JOIN ground_stations gs
            WHERE pr.id=%s AND pr.satellite_id=%s AND pr.status='completed'
              AND gs.enabled AND gs.id=ANY(%s::bigint[])
            ON CONFLICT(run_id,station_id) DO UPDATE SET expires_at=EXCLUDED.expires_at
        """, (ANALYSIS_LEASE_SECONDS,run.run_id,run.satellite_id,value.station_ids))
        return {"leased_pairs": result.rowcount, "lease_seconds": ANALYSIS_LEASE_SECONDS}
