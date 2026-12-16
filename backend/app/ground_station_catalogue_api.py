"""Server-resolved ground station catalogue reads and imports."""
import json
import logging
from typing import Literal
from uuid import UUID
import psycopg
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from .db import connect
from .ground_station_catalogue_cache import cached_status, search_cached, resolve_cached
from .ground_station_catalogue_sync import request_refresh, PROVIDERS
from .ground_station_catalogue_store import upsert_catalogue_station, insert_catalogue_station
from .ground_station_catalogue import CatalogueStation, CatalogueUnavailable, InvalidCatalogueQuery
from .satnogs_catalogue import SatnogsCatalogue, LICENCE, LICENCE_SOURCE
from .estrack_catalogue import EstrackCatalogue, LICENCE as ESA_LICENCE, RULES_URL

router = APIRouter(prefix="/api/v1/ground-station-catalogue", tags=["ground-station-catalogue"])
providers = {"satnogs": SatnogsCatalogue(), "esa_estrack": EstrackCatalogue()}


def _provider(name):
    if name not in providers:
        raise HTTPException(404, "ground station catalogue provider not found")
    return providers[name]


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except InvalidCatalogueQuery as error:
        raise HTTPException(422, str(error)) from error
    except CatalogueUnavailable as error:
        raise HTTPException(503, str(error)) from error


def _preview(station):
    return {**station.model_dump(mode="json"), "importable":station.importable,
            "source_metadata":station.provenance()}


@router.get("/providers")
def list_providers():
    return {"providers":[{"name":"satnogs","label":"SatNOGS Network","licence":LICENCE,
                          "licence_source":LICENCE_SOURCE,"bulk_import":True},
                         {"name":"esa_estrack","label":"ESA ESTRACK (versioned snapshot)",
                          "licence":ESA_LICENCE,"licence_source":RULES_URL,"bulk_import":True}]}


@router.get("/{provider}/search")
def search(provider: str, q: str = Query(default="",max_length=128),
           cursor: str | None = Query(default=None,max_length=64),
           limit: int = Query(default=25,ge=1,le=100)):
    _provider(provider)
    with connect() as connection:
        stations, next_cursor, rejected = _call(search_cached,connection,provider,q,cursor,limit)
    return {"stations":[_preview(s) for s in stations],
            "next_cursor":next_cursor,"rejected_count":rejected}


@router.get("/status")
def catalogue_status():
    with connect() as connection:
        return {"providers":[cached_status(connection,p) for p in PROVIDERS]}


@router.post("/refresh",status_code=202)
def refresh_all():
    with connect() as connection:
        request_refresh(connection,PROVIDERS)
    return {"requested":list(PROVIDERS)}


@router.post("/{provider}/refresh",status_code=202)
def refresh_provider(provider: str):
    _provider(provider)
    with connect() as connection:
        request_refresh(connection,[provider])
    return {"requested":[provider]}


class ImportSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    provider_station_id: str = Field(min_length=1,max_length=256)
    accept_approximate_height: bool = Field(default=False, strict=True)


@router.post("/{provider}/import")
def import_station(provider: str, value: ImportSelection):
    # No user-supplied definition or URL is ever persisted.
    _provider(provider)
    with connect() as connection:
        if cached_status(connection,provider)["generation"] is None:
            raise HTTPException(503,"catalogue not synchronized; request refresh")
        station = resolve_cached(connection,provider,value.provider_station_id)
    if station is None:
        raise HTTPException(404,"provider station not found")
    if station.provider != provider or station.provider_station_id != value.provider_station_id:
        raise HTTPException(503,"provider identity mismatch")
    if not station.importable:
        raise HTTPException(409,"provider station height unavailable")
    if station.altitude_policy == "reported_height_approximation" and not value.accept_approximate_height:
        raise HTTPException(409,"explicit acceptance of approximate geometric height required")
    with connect() as connection:
        return upsert_catalogue_station(connection,station)


MAX_BULK = 20000
BULK_BATCH_SIZE = 100
LOGGER = logging.getLogger(__name__)


class BulkIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    provider: Literal["satnogs","esa_estrack"]
    provider_station_id: str = Field(min_length=1,max_length=256)


class BulkSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stations: list[BulkIdentity] = Field(min_length=1,max_length=MAX_BULK)
    accept_approximate_height: bool = Field(default=False,strict=True)


class BulkCatalogue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    generation: UUID
    confirm: Literal[True]
    accept_approximate_height: bool = Field(default=False,strict=True)


def _bulk_records(connection, identities, accept):
    outcomes = []
    for provider, external_id, definition in identities:
        item = {"provider":provider,"provider_station_id":external_id}
        if definition is None:
            outcomes.append({**item,"status":"skipped","reason":"not_in_catalogue"})
            continue
        try:
            station = CatalogueStation.model_validate(definition)
            if station.provider != provider or station.provider_station_id != external_id:
                raise ValueError("identity mismatch")
            if not station.importable:
                outcomes.append({**item,"status":"skipped","reason":"missing_height"})
                continue
            if station.altitude_policy == "reported_height_approximation" and not accept:
                outcomes.append({**item,"status":"skipped","reason":"approximate_height_not_accepted"})
                continue
            # A savepoint isolates a failed registry insertion from other records.
            with connection.transaction():
                record = insert_catalogue_station(connection,station)
            outcomes.append({**item,"status":"imported" if record else "skipped",
                             "reason":None if record else "already_imported"})
        except (ValueError,psycopg.Error):
            outcomes.append({**item,"status":"failed","reason":"invalid_definition_or_registry_error"})
    return {"total":len(outcomes),**{status:sum(o["status"]==status for o in outcomes)
              for status in ("imported","skipped","failed")},"outcomes":outcomes}


def _stream_bulk(identities, accept):
    """Report only committed batches; retry after interruption is insert-only.

    Definitions are already captured in a single validated statement snapshot.
    No transaction or cursor is held open while yielding to a slow client.
    """
    total = len(identities)
    counts = dict(imported=0, skipped=0, failed=0)
    outcomes = []

    def event(value):
        return json.dumps(value, separators=(",", ":")) + "\n"

    def progress():
        return dict(type="progress", total=total, processed=len(outcomes), **counts)

    yield event(progress())
    for offset in range(0, total, BULK_BATCH_SIZE):
        try:
            with connect() as connection:
                with connection.transaction():
                    batch = _bulk_records(connection, identities[offset:offset+BULK_BATCH_SIZE], accept)
            # Update counters only after the transaction commits.
            outcomes.extend(batch["outcomes"])
            for status in counts:
                counts[status] += batch[status]
        except psycopg.Error:
            LOGGER.exception("bulk ground station import interrupted")
            yield event(dict(type="error", detail="Import interrupted; refresh Managed and retry. Committed batches are retained."))
            return
        yield event(progress())
    yield event(dict(type="result", result=dict(total=total, **counts, outcomes=outcomes)))


def _bulk_response(identities, accept, stream):
    if stream:
        return StreamingResponse(_stream_bulk(identities, accept),
                                 media_type="application/x-ndjson",
                                 headers={"X-Accel-Buffering":"no", "Cache-Control":"no-store"})
    with connect() as connection:
        with connection.transaction():
            return _bulk_records(connection, identities, accept)


@router.post("/import-selected")
def import_selected(value: BulkSelection, stream: bool = False):
    keys = list(dict.fromkeys((s.provider,s.provider_station_id) for s in value.stations))
    with connect() as connection:
        # Fetch mixed-provider definitions under one database statement snapshot.
        rows = connection.execute("""
            SELECT k.provider,k.external_id,r.definition
            FROM unnest(%s::text[],%s::text[]) WITH ORDINALITY AS k(provider,external_id,position)
            LEFT JOIN gs_catalogue_records r USING(provider,external_id)
            ORDER BY k.position
            """, ([k[0] for k in keys],[k[1] for k in keys])).fetchall()
    identities = [(r["provider"],r["external_id"],r["definition"]) for r in rows]
    return _bulk_response(identities, value.accept_approximate_height, stream)


@router.post("/{provider}/import-all")
def import_all(provider: str, value: BulkCatalogue, stream: bool = False):
    _provider(provider)
    with connect() as connection:
        rows = connection.execute("""
            SELECT s.generation,r.external_id,r.definition
            FROM gs_catalogue_snapshots s
            LEFT JOIN gs_catalogue_records r USING(provider)
            WHERE s.provider=%s ORDER BY r.external_id
            """, (provider,)).fetchall()
        if not rows:
            raise HTTPException(503,"catalogue not synchronized")
        if rows[0]["generation"] != value.generation:
            raise HTTPException(409,"catalogue changed; review and confirm again")
        if len(rows)>MAX_BULK:
            raise HTTPException(409,"catalogue exceeds bulk import budget")
    identities = [(provider,r["external_id"],r["definition"]) for r in rows if r["external_id"] is not None]
    return _bulk_response(identities, value.accept_approximate_height, stream)
