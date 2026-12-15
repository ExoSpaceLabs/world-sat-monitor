"""PostgreSQL qualification of durable refresh, publication and cached API."""
from datetime import datetime, timezone
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db import connect
from app.migrations import migrate_schema
from app.ground_station_catalogue import CatalogueStation, CatalogueUnavailable
from app.ground_station_catalogue_cache import cached_status, search_cached
from app.ground_station_catalogue_sync import refresh_once, request_refresh, LOCKS
from app.ground_station_catalogue_api import router

provider = "fixture_sync"
migrate_schema()
app = FastAPI()
app.include_router(router)
client = TestClient(app)

def station(i, name):
    return CatalogueStation(provider=provider, provider_station_id=str(i),
        name=name, latitude_deg=12.0, longitude_deg=20.0, altitude_m=100.0,
        fetched_at=datetime.now(timezone.utc), source_url="https://example.invalid/stations")

def status():
    with connect() as connection:
        return cached_status(connection, provider)

def queue():
    with connect() as connection:
        request_refresh(connection, [provider])

def browse(query="", cursor=None, limit=1):
    with connect() as connection:
        return search_cached(connection, provider, query, cursor, limit)

try:
    with patch.dict(LOCKS, {provider:94712029}):
        records = [station(1,"Alpha"), station(2,"Malargüe")]
        queue()
        assert status()["status"] == "pending"
        with patch("app.ground_station_catalogue_sync.acquire", return_value=(records,0)):
            refresh_once(provider, automatic=False)
        first = status()
        assert first["status"] == "ready" and first["station_count"] == 2
        page, cursor, _ = browse()
        assert page[0].name == "Alpha" and cursor
        page, end, _ = browse(cursor=cursor)
        assert page[0].name == "Malargüe" and end is None
        assert browse("Malargue")[0][0].provider_station_id == "2"
        queue()
        with patch("app.ground_station_catalogue_sync.acquire", side_effect=CatalogueUnavailable("fixture offline")):
            refresh_once(provider, automatic=False)
        failed = status()
        assert failed["status"] == "error" and failed["generation"] == first["generation"]
        assert failed["last_error"] == "fixture offline"
        assert browse(cursor=cursor)[0][0].name == "Malargüe"
        queue()
        # A second worker may not acquire the same provider lock.
        with connect() as lock:
            lock.execute("SELECT pg_advisory_lock(%s)", (LOCKS[provider],))
            with patch("app.ground_station_catalogue_sync.acquire") as acquire:
                refresh_once(provider, automatic=False)
                acquire.assert_not_called()
        assert status()["status"] == "pending"
        # Simulate interruption after the running state was committed.
        with connect() as connection:
            connection.execute("UPDATE gs_catalogue_refresh_state SET status='running' WHERE provider=%s",(provider,))
        with patch("app.ground_station_catalogue_sync.acquire", return_value=([station(3,"Recovered")],0)):
            refresh_once(provider, automatic=False)
        assert status()["status"] == "ready" and status()["generation"] != first["generation"]
        assert browse()[0][0].name == "Recovered"
        from app.ground_station_catalogue import InvalidCatalogueQuery
        try:
            browse(cursor=cursor)
            raise AssertionError("obsolete cursor accepted")
        except InvalidCatalogueQuery:
            pass
        assert client.get("/api/v1/ground-station-catalogue/status").status_code == 200
        assert client.post("/api/v1/ground-station-catalogue/unknown/refresh").status_code == 404
        print("PASS: persistent publication, local pagination, failure preservation, lock exclusion, interrupted recovery and status API")
finally:
    with connect() as connection:
        connection.execute("DELETE FROM gs_catalogue_refresh_state WHERE provider=%s",(provider,))
        connection.execute("DELETE FROM gs_catalogue_snapshots WHERE provider=%s",(provider,))
