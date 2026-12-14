"""Server-resolved ground station catalogue reads and individual imports."""
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from .db import connect
from .ground_station_catalogue_cache import cached_status, search_cached, resolve_cached
from .ground_station_catalogue_sync import request_refresh, PROVIDERS
from .ground_station_catalogue_store import upsert_catalogue_station
from .ground_station_catalogue import CatalogueUnavailable, InvalidCatalogueQuery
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
                          "licence_source":LICENCE_SOURCE,"bulk_import":False},
                         {"name":"esa_estrack","label":"ESA ESTRACK (versioned snapshot)",
                          "licence":ESA_LICENCE,"licence_source":RULES_URL,"bulk_import":False}]}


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
