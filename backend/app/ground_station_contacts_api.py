"""Bounded, read-only geometric contact snapshots from persisted ECEF samples.

Map visibility is a client selection policy, not a physical constraint. Only
explicit station/satellite IDs are accepted; disabled stations are never evaluated.
No propagation, upstream provider requests, cone geometry, or RF claims.
"""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import math
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime, field_validator, model_validator

from .config import settings
from .contact_store import MAX_CONTACT_SATELLITES
from .db import connect
from .ground_station_visibility import StationGeometry, evaluate_visibility, station_ecef
from .orbit import interpolate_ecef
from .provider_resilience import source_freshness
from .sampling_policy import PropagationSamplingPolicy

router = APIRouter(prefix="/api/v1/contacts", tags=["contacts"])
MAX_STATIONS = 200
MAX_SATELLITES = 512
MAX_PAIRS = 4096
MAX_TIME_OFFSET = timedelta(days=15)
Id = Annotated[int, Field(strict=True, gt=0, le=9007199254740991)]


class ContactSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    station_ids: list[Id] = Field(min_length=1, max_length=MAX_STATIONS)
    satellite_ids: list[Id] = Field(min_length=1, max_length=MAX_SATELLITES)
    at: AwareDatetime

    @field_validator("station_ids", "satellite_ids")
    @classmethod
    def unique_ids(cls, values: list[int]) -> list[int]:
        return list(dict.fromkeys(values))

    @model_validator(mode="after")
    def bound_pairs(self):
        if len(self.station_ids) * len(self.satellite_ids) > MAX_PAIRS:
            raise ValueError(f"contact selection exceeds {MAX_PAIRS} pairs")
        return self


@router.get("/capabilities")
def contact_capabilities():
    return {"available": True, "max_stations": MAX_STATIONS,
            "max_satellites": MAX_SATELLITES, "max_pairs": MAX_PAIRS,
            "max_time_offset_days": MAX_TIME_OFFSET.days,
            "model": "wgs84-geometric", "rf_verified": False,
            "precomputed_products": True, "max_monitored_satellites": MAX_CONTACT_SATELLITES}


def load_contact_states(connection, satellite_ids: list[int], at: datetime):
    """Same latest covering run and bracketing policy as the position API.

    LEFT joins deliberately preserve satellites without a complete state.
    One bounded indexed query, not one query per station-satellite pair.
    """
    return connection.execute("""
        SELECT s.id, s.name, s.active, norad.value AS norad_id,
               run.id AS run_id, run.generated_at, run.source_element_set_id,
               run.step_seconds, run.sampling_policy,
               run.is_mock, elements.epoch AS element_epoch,
               elements.source AS element_source,
               before.sample_time AS before_time,
               before.x_ecef_km AS before_x_ecef_km,
               before.y_ecef_km AS before_y_ecef_km,
               before.z_ecef_km AS before_z_ecef_km,
               after.sample_time AS after_time,
               after.x_ecef_km AS after_x_ecef_km,
               after.y_ecef_km AS after_y_ecef_km,
               after.z_ecef_km AS after_z_ecef_km
        FROM satellites s
        LEFT JOIN satellite_identifiers norad
          ON norad.satellite_id = s.id AND norad.namespace = 'NORAD_CAT_ID'
        LEFT JOIN LATERAL (
            SELECT id, generated_at, source_element_set_id, is_mock, step_seconds, sampling_policy
            FROM propagation_runs
            WHERE satellite_id = s.id AND status = 'completed'
              AND start_time <= %s AND end_time >= %s
            ORDER BY generated_at DESC LIMIT 1
        ) run ON TRUE
        LEFT JOIN orbital_element_sets elements ON elements.id = run.source_element_set_id
        LEFT JOIN LATERAL (
            SELECT sample_time, x_ecef_km, y_ecef_km, z_ecef_km
            FROM position_samples
            WHERE run_id = run.id AND sample_time <= %s
            ORDER BY sample_time DESC LIMIT 1
        ) before ON TRUE
        LEFT JOIN LATERAL (
            SELECT sample_time, x_ecef_km, y_ecef_km, z_ecef_km
            FROM position_samples
            WHERE run_id = run.id AND sample_time >= %s
            ORDER BY sample_time ASC LIMIT 1
        ) after ON TRUE
        WHERE s.id = ANY(%s::bigint[])
        ORDER BY s.id
    """, (at, at, at, at, satellite_ids)).fetchall()


def _station_geometry(row: dict[str, Any]) -> StationGeometry:
    return StationGeometry(latitude_deg=row["latitude_deg"], longitude_deg=row["longitude_deg"],
                           altitude_m=row["altitude_m"], min_elevation_deg=row["min_elevation_deg"],
                           max_range_km=row["max_range_km"], enabled=row["enabled"])


def _prepare_state(row: dict[str, Any], at: datetime, now: datetime):
    """Return state, approximate velocity, rejection reason and provenance."""
    mock = bool(row.get("is_mock"))
    epoch = row.get("element_epoch")
    age, freshness = source_freshness(epoch, max(at, now), settings.provider_refresh_seconds)
    source = {
        "run_id": str(row["run_id"]) if row.get("run_id") is not None else None,
        "generated_at": row.get("generated_at"),
        "source_element_set_id": row.get("source_element_set_id"),
        "element_epoch": epoch, "element_source": row.get("element_source"),
        "element_age_seconds": age, "freshness": "synthetic" if mock else freshness,
        "is_mock": mock, "before_time": row.get("before_time"), "after_time": row.get("after_time"),
        "interpolated": None, "velocity_method": None,
    }
    if row.get("run_id") is None or row.get("before_time") is None or row.get("after_time") is None:
        return None, None, "missing_position", source
    # Never extrapolate or bridge a missing sample. Respect the cadence stored
    # with this run, including group-specific base steps and tier transitions.
    span = (row["after_time"] - row["before_time"]).total_seconds()
    base = int(row.get("step_seconds") or settings.propagation_step_seconds)
    policy = row.get("sampling_policy") or {}
    if policy.get("kind") == "tiered-v1":
        cadence = PropagationSamplingPolicy(
            base_step_seconds=base, near_horizon_hours=int(policy["near_horizon_hours"]),
            mid_horizon_hours=int(policy["mid_horizon_hours"]),
            mid_step_seconds=int(policy["mid_step_seconds"]), far_step_seconds=int(policy["far_step_seconds"]),
        ).step_seconds_at(row["before_time"], row["generated_at"])
    else:
        cadence = base
    max_gap = cadence + 1
    source["expected_sample_step_seconds"] = cadence
    if not row["before_time"] <= at <= row["after_time"] or span < 0 or span > max_gap:
        return None, None, "sample_gap", source
    if not mock and freshness in ("unknown", "stale"):
        return None, None, "stale_elements" if freshness == "stale" else "unknown_elements", source
    axes = ("x_ecef_km", "y_ecef_km", "z_ecef_km")
    before = {"sample_time": row["before_time"], **{a: row[f"before_{a}"] for a in axes}}
    after = {"sample_time": row["after_time"], **{a: row[f"after_{a}"] for a in axes}}
    if not all(math.isfinite(float(sample[a])) for sample in (before, after) for a in axes):
        return None, None, "invalid_position", source
    state, interpolated = interpolate_ecef(before, after, at)
    source["interpolated"] = interpolated
    if not all(math.isfinite(x) for x in asdict(state).values()):
        return None, None, "invalid_position", source
    velocity = tuple((float(after[a]) - float(before[a])) / span for a in axes) if span > 0 else None
    if velocity is not None and all(math.isfinite(x) for x in velocity):
        source["velocity_method"] = "linear_sample_slope"
    else:
        velocity = None
    return state, velocity, None, source


def build_contact_snapshot(value: ContactSelection, stations: list[dict[str, Any]],
                           satellites: list[dict[str, Any]], now: datetime):
    at = value.at.astimezone(timezone.utc)
    station_by_id = {row["id"]: row for row in stations}
    satellite_by_id = {row["id"]: row for row in satellites}
    station_payloads, satellite_payloads, contacts = [], [], []
    geometries = []
    for sid in value.station_ids:
        row = station_by_id.get(sid)
        if row is None or not row["enabled"]:
            continue
        geometry = _station_geometry(row)
        geometries.append((sid, geometry))
        station_payloads.append({"id": sid, "name": row["name"], "latitude_deg": geometry.latitude_deg,
                                 "longitude_deg": geometry.longitude_deg, "altitude_m": geometry.altitude_m,
                                 "min_elevation_deg": geometry.min_elevation_deg, "max_range_km": geometry.max_range_km,
                                 "ecef_km": list(station_ecef(geometry))})
    # No state preparation or pair evaluation if every requested station is excluded.
    if geometries:
        for sid in value.satellite_ids:
            row = satellite_by_id.get(sid)
            if row is None:
                continue
            state, velocity, rejection, source = _prepare_state(row, at, now)
            satellite_payloads.append({"id": sid, "name": row["name"], "norad_id": row.get("norad_id"),
                                       "state_time": at if state is not None else None,
                                       "position_ecef_km": asdict(state) if state is not None else None,
                                       "source": source, "rejection": rejection})
            for station_id, geometry in geometries:
                if rejection is not None:
                    result = {"visible": False, "reason": rejection, "azimuth_deg": None,
                              "elevation_deg": None, "range_km": None, "range_rate_km_s": None}
                else:
                    result = asdict(evaluate_visibility(geometry, state, velocity))
                    # Never serialize a nonfinite derived quantity.
                    for key in ("azimuth_deg", "elevation_deg", "range_km", "range_rate_km_s"):
                        if result[key] is not None and not math.isfinite(result[key]):
                            result[key] = None
                contacts.append({"station_id": station_id, "satellite_id": sid, **result})
    return {
        "at": at, "generated_at": now, "model": "wgs84-geometric", "rf_verified": False,
        "requested_pairs": len(value.station_ids) * len(value.satellite_ids),
        "evaluated_pairs": sum(c["reason"] not in ("missing_position", "sample_gap", "stale_elements", "unknown_elements", "invalid_position") for c in contacts),
        "missing_station_ids": [sid for sid in value.station_ids if sid not in station_by_id],
        "disabled_station_ids": [sid for sid in value.station_ids if sid in station_by_id and not station_by_id[sid]["enabled"]],
        "missing_satellite_ids": [sid for sid in value.satellite_ids if sid not in satellite_by_id] if geometries else [],
        "stations": station_payloads, "satellites": satellite_payloads, "contacts": contacts,
    }


@router.post("/current")
def current_contacts(value: ContactSelection):
    now = datetime.now(timezone.utc)
    at = value.at.astimezone(timezone.utc)
    if abs(at - now) > MAX_TIME_OFFSET:
        raise HTTPException(422, "contact snapshot time must be within 15 days of current UTC")
    with connect() as connection:
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        stations = connection.execute(
            "SELECT id,name,latitude_deg,longitude_deg,altitude_m,min_elevation_deg,max_range_km,enabled "
            "FROM ground_stations WHERE id=ANY(%s::bigint[])",
            (value.station_ids,),
        ).fetchall()
        satellites = load_contact_states(connection, value.satellite_ids, at) if any(s["enabled"] for s in stations) else []
    return build_contact_snapshot(value, stations, satellites, now)
