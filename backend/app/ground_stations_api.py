"""Ground-station registry; no orbital propagation or RF link claims."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .db import connect

router = APIRouter(prefix="/api/v1/ground-stations", tags=["ground-stations"])


class GroundStationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=128)
    latitude_deg: float = Field(ge=-90, le=90, strict=True)
    longitude_deg: float = Field(ge=-180, le=180, strict=True)
    altitude_m: float = Field(ge=-1000, le=100000, strict=True)
    min_elevation_deg: float = Field(default=10, ge=0, le=90, strict=True)
    # Safe integer bound is a serialization limit, not a physical range limit.
    max_range_km: int | None = Field(default=None, gt=0, le=9007199254740991, strict=True)
    enabled: bool = Field(default=True, strict=True)

    @field_validator("longitude_deg")
    @classmethod
    def normalize_longitude(cls, value: float) -> float:
        return -180.0 if value == 180.0 else value


@router.get("")
def list_ground_stations():
    with connect() as connection:
        records = connection.execute("SELECT * FROM ground_stations ORDER BY name,id").fetchall()
    return {"ground_stations": records}


@router.get("/{station_id}")
def get_ground_station(station_id: int):
    with connect() as connection:
        record = connection.execute("SELECT * FROM ground_stations WHERE id=%s", (station_id,)).fetchone()
    if record is None:
        raise HTTPException(404, "ground station not found")
    return record


@router.post("", status_code=201)
def create_ground_station(value: GroundStationInput):
    with connect() as connection:
        record = connection.execute(
            """INSERT INTO ground_stations(name,latitude_deg,longitude_deg,altitude_m,min_elevation_deg,max_range_km,enabled)
               VALUES (%(name)s,%(latitude_deg)s,%(longitude_deg)s,%(altitude_m)s,%(min_elevation_deg)s,%(max_range_km)s,%(enabled)s)
               RETURNING *""", value.model_dump()).fetchone()
    return record


class GroundStationActivation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = Field(strict=True)


class GroundStationBulkActivation(GroundStationActivation):
    station_ids: list[Annotated[int, Field(strict=True, gt=0, le=9007199254740991)]] = Field(min_length=1, max_length=20000)


@router.patch("/bulk-enabled")
def set_ground_stations_enabled(value: GroundStationBulkActivation):
    # One atomic update of the confirmed snapshot of registry IDs.
    # No provider-owned field is touched, including for custom/provider mixtures.
    ids = list(dict.fromkeys(value.station_ids))
    with connect() as connection:
        rows = connection.execute(
            "UPDATE ground_stations SET enabled=%s, updated_at=NOW() "
            "WHERE id=ANY(%s::bigint[]) AND enabled IS DISTINCT FROM %s RETURNING id",
            (value.enabled, ids, value.enabled)).fetchall()
    return {"updated_ids": sorted(row["id"] for row in rows)}


@router.put("/{station_id}")
def replace_ground_station(station_id: int, value: GroundStationInput):
    with connect() as connection:
        record = connection.execute(
            """UPDATE ground_stations SET name=%(name)s,latitude_deg=%(latitude_deg)s,
               longitude_deg=%(longitude_deg)s,altitude_m=%(altitude_m)s,min_elevation_deg=%(min_elevation_deg)s,
               max_range_km=%(max_range_km)s,enabled=%(enabled)s,updated_at=NOW() WHERE id=%(id)s AND origin=\'custom\' RETURNING *""",
            {**value.model_dump(), "id": station_id}).fetchone()
        if record is None:
            existing = connection.execute("SELECT origin FROM ground_stations WHERE id=%s", (station_id,)).fetchone()
            if existing is not None:
                raise HTTPException(409, "provider-managed station definitions are read-only; use activation or create a custom station")
            raise HTTPException(404, "ground station not found")
    return record


@router.patch("/{station_id}/enabled")
def set_ground_station_enabled(station_id: int, value: GroundStationActivation):
    with connect() as connection:
        record = connection.execute(
            "UPDATE ground_stations SET enabled=%s,updated_at=NOW() WHERE id=%s RETURNING *",
            (value.enabled, station_id)).fetchone()
    if record is None:
        raise HTTPException(404, "ground station not found")
    return record


@router.delete("/{station_id}", status_code=204)
def delete_ground_station(station_id: int):
    with connect() as connection:
        deleted = connection.execute("DELETE FROM ground_stations WHERE id=%s RETURNING id", (station_id,)).fetchone()
    if deleted is None:
        raise HTTPException(404, "ground station not found")
    return Response(status_code=204)
