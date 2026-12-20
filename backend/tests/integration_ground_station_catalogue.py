"""Real PostgreSQL ownership, identity and refresh qualification."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import errors

from app.db import connect
from app.ground_stations_api import router
from app.ground_station_catalogue import CatalogueStation
from app.ground_station_catalogue_store import upsert_catalogue_station
from app.contact_intervals import station_geometry_key
from app.contact_store import geometry_from_row
from app.migrations import migrate_schema

assert migrate_schema() is False
app = FastAPI()
app.include_router(router)
client = TestClient(app)
tag = uuid4().hex
now = datetime.now(timezone.utc)
definition = dict(name="QA-"+tag, latitude_deg=12, longitude_deg=20, altitude_m=100)
custom_id = None
try:
    created = client.post("/api/v1/ground-stations", json=definition)
    assert created.status_code == 201, created.text
    custom = created.json()
    custom_id = custom["id"]
    assert custom["origin"] == "custom" and custom["provider"] is None
    assert client.put(f"/api/v1/ground-stations/{custom_id}",json={**definition,"name":"Custom updated"}).status_code == 200
    assert client.post("/api/v1/ground-stations",json={**definition,"origin":"provider"}).status_code == 422

    source = CatalogueStation(**definition, provider="fixture",provider_station_id=tag,
        fetched_at=now,source_url="https://example.invalid/fixture",operator="QA")
    with connect() as connection:
        first = upsert_catalogue_station(connection,source)
        second = upsert_catalogue_station(connection,source)
        assert first == second and first["origin"] == "provider" and not first["enabled"]
        assert first["min_elevation_deg"] == 0 and first["max_range_km"] is None
        assert first["source_metadata"]["reported_min_elevation_deg"] is None
    station_id=first["id"]
    url=f"/api/v1/ground-stations/{station_id}"
    assert client.put(url,json={**definition,"name":"unauthorized"}).status_code == 409
    assert client.put(url,json={**definition,"enabled":True}).status_code == 409
    assert client.patch(url+"/enabled",json={"enabled":True,"altitude_m":0}).status_code == 422
    enabled=client.patch(url+"/enabled",json={"enabled":True})
    assert enabled.status_code == 200 and enabled.json()["enabled"]
    assert enabled.json()["name"]==definition["name"]
    assert client.patch("/api/v1/ground-stations/9223372036854775807/enabled",json={"enabled":True}).status_code==404

    # Mixed-origin bulk activation touches only explicitly confirmed IDs.
    bulk="/api/v1/ground-stations/bulk-enabled"
    before_provider=client.get(url).json()
    disabled=client.patch(bulk,json={"station_ids":[custom_id,station_id,station_id],"enabled":False})
    assert disabled.status_code==200 and set(disabled.json()["updated_ids"])=={custom_id,station_id},disabled.text
    for target in (custom_id,station_id):
        assert not client.get(f"/api/v1/ground-stations/{target}").json()["enabled"]
    assert client.patch(bulk,json={"station_ids":[custom_id,station_id],"enabled":False}).json()=={"updated_ids":[]}
    enabled=client.patch(bulk,json={"station_ids":[station_id],"enabled":True})
    assert enabled.json()=={"updated_ids":[station_id]} and not client.get(f"/api/v1/ground-stations/{custom_id}").json()["enabled"]
    after_provider=client.get(url).json()
    assert {k:v for k,v in before_provider.items() if k not in ("enabled","updated_at")}=={k:v for k,v in after_provider.items() if k not in ("enabled","updated_at")}
    for bad in ({"station_ids":[],"enabled":True},{"station_ids":[True],"enabled":True},{"station_ids":[station_id],"enabled":True,"altitude_m":0}):
        assert client.patch(bulk,json=bad).status_code==422
    assert client.patch(bulk,json={"station_ids":[9007199254740991],"enabled":False}).json()=={"updated_ids":[]}

    # Later metadata-only refresh does not change physical contact identity.
    key = station_geometry_key(geometry_from_row(first))
    with connect() as connection:
        newer = source.model_copy(update={"fetched_at":now+timedelta(seconds=1),"name":"Renamed"})
        refreshed=upsert_catalogue_station(connection,newer)
        assert refreshed["id"]==station_id and refreshed["enabled"]
        assert station_geometry_key(geometry_from_row(refreshed))==key
        changed=upsert_catalogue_station(connection,newer.model_copy(update={
            "fetched_at":now+timedelta(seconds=2),"min_elevation_deg":15}))
        assert changed["id"]==station_id and changed["enabled"]
        assert station_geometry_key(geometry_from_row(changed))!=key
        assert upsert_catalogue_station(connection,source)==changed
        assert upsert_catalogue_station(connection,newer)==changed
    # SQL also rejects duplicated identity and inconsistent origins.
    try:
        with connect() as connection:
            connection.execute("""INSERT INTO ground_stations(origin,provider,provider_station_id,name,latitude_deg,longitude_deg,altitude_m,source_fetched_at,source_metadata)
                SELECT origin,provider,provider_station_id,name,latitude_deg,longitude_deg,altitude_m,source_fetched_at,source_metadata
                FROM ground_stations WHERE id=%s""",(station_id,))
        raise AssertionError("duplicate identity accepted")
    except errors.UniqueViolation:
        pass
    for statement,params in [
        ("UPDATE ground_stations SET origin='custom' WHERE id=%s",(station_id,)),
        ("UPDATE ground_stations SET origin='provider' WHERE id=%s",(custom_id,)),
    ]:
        try:
            with connect() as connection:
                connection.execute(statement,params)
            raise AssertionError("invalid ownership accepted")
        except errors.CheckViolation:
            pass
    assert migrate_schema() is False
    persisted=client.get(url).json()
    assert persisted["id"]==station_id and persisted["enabled"] and persisted["min_elevation_deg"]==15
    assert client.get(f"/api/v1/ground-stations/{custom_id}").json()["origin"]=="custom"
    assert client.delete(url).status_code==204
    assert client.get(url).status_code==404
    # Explicit reimport after local removal creates a new, inactive record.
    with connect() as connection:
        imported=upsert_catalogue_station(connection,source)
        assert imported["id"]!=station_id and not imported["enabled"]
    print("ground station catalogue ownership, refresh, geometry invalidation and migration verified")
finally:
    with connect() as connection:
        connection.execute("DELETE FROM ground_stations WHERE provider='fixture' AND provider_station_id=%s",(tag,))
        if custom_id is not None:
            connection.execute("DELETE FROM ground_stations WHERE id=%s",(custom_id,))
