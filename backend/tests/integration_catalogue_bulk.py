"""Real PostgreSQL qualification of mixed-provider and full-snapshot bulk import.

Run only against the isolated CI database. No external acquisition.
"""
from datetime import datetime, timezone
import json
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db import connect
from app.migrations import migrate_schema
from app.ground_station_catalogue import CatalogueStation
from app.ground_station_catalogue_cache import publish_snapshot
from app.ground_station_catalogue_api import router, _stream_bulk

migrate_schema()
app = FastAPI()
app.include_router(router)
client = TestClient(app)
root = "/api/v1/ground-station-catalogue"
prefix = "bulk-qa-" + uuid4().hex
providers = ["satnogs", "esa_estrack"]

def station(provider, suffix, altitude=100.0):
    return CatalogueStation(provider=provider, provider_station_id=prefix+suffix,
        name="QA "+suffix, latitude_deg=12.0, longitude_deg=20.0, altitude_m=altitude,
        altitude_policy="reported_height_approximation" if provider=="satnogs" else "normalized_wgs84",
        fetched_at=datetime.now(timezone.utc), source_url="https://example.invalid/stations")

def identity(s):
    return {"provider":s.provider,"provider_station_id":s.provider_station_id}

sat = station("satnogs","same")
esa = station("esa_estrack","same")
missing = station("satnogs","missing",None)
extra = station("esa_estrack","unlisted")
with connect() as connection:
    # CI only: refuse to overwrite real or previously populated snapshots.
    assert not connection.execute("SELECT 1 FROM gs_catalogue_snapshots WHERE provider=ANY(%s)",(providers,)).fetchone()
try:
    with connect() as connection:
        sat_generation = publish_snapshot(connection,"satnogs",[sat,missing])
        esa_generation = publish_snapshot(connection,"esa_estrack",[esa,extra])
    def selected(records,accept=True):
        response = client.post(root+"/import-selected",json={"stations":records,"accept_approximate_height":accept})
        assert response.status_code==200,response.text
        return response.json()
    result=selected([identity(sat),identity(esa),identity(missing),identity(sat),
                     {"provider":"esa_estrack","provider_station_id":prefix+"absent"}],False)
    assert (result["total"],result["imported"],result["skipped"],result["failed"])==(4,1,3,0),result
    assert {o["reason"] for o in result["outcomes"]}=={None,"missing_height","not_in_catalogue","approximate_height_not_accepted"}
    with connect() as connection:
        connection.execute("UPDATE ground_stations SET enabled=TRUE WHERE provider=%s AND provider_station_id=%s",("esa_estrack",esa.provider_station_id))
    result=selected([identity(sat),identity(esa)])
    assert (result["imported"],result["skipped"])==(1,1),result
    with connect() as connection:
        rows=connection.execute("SELECT provider,enabled FROM ground_stations WHERE provider_station_id=%s ORDER BY provider",(sat.provider_station_id,)).fetchall()
        assert rows==[{"provider":"esa_estrack","enabled":True},{"provider":"satnogs","enabled":False}],rows
    payload={"generation":str(esa_generation),"confirm":True,"accept_approximate_height":True}
    response=client.post(root+"/esa_estrack/import-all",json={**payload,"generation":str(uuid4())})
    assert response.status_code==409,response.text
    response=client.post(root+"/esa_estrack/import-all",json={**payload,"confirm":False})
    assert response.status_code==422,response.text
    response=client.post(root+"/esa_estrack/import-all",json=payload)
    assert response.status_code==200,response.text
    result=response.json()
    assert (result["total"],result["imported"],result["skipped"])==(2,1,1),result
    result=selected([identity(sat),identity(esa),identity(extra)])
    assert (result["imported"],result["skipped"])==(0,3),result
    assert client.post(root+"/import-selected",json={"stations":[{**identity(sat),"latitude_deg":0}]}).status_code==422
    with connect() as connection:
        assert connection.execute("SELECT count(*) AS n FROM ground_stations WHERE provider_station_id LIKE %s",(prefix+"%",)).fetchone()["n"]==3
    # Progress is emitted only after the current batch commits, including if
    # a consumer stops reading. Retry uses the same server-owned identities.
    first, second = station("esa_estrack","stream-first"), station("esa_estrack","stream-second")
    with connect() as connection:
        new_generation=publish_snapshot(connection,"esa_estrack",[first,second])
    with patch("app.ground_station_catalogue_api.BULK_BATCH_SIZE",1):
        records=[(s.provider,s.provider_station_id,s.model_dump(mode="json")) for s in (first,second)]
        stream=_stream_bulk(records,True)
        assert json.loads(next(stream))["processed"]==0
        progress=json.loads(next(stream))
        assert progress=={"type":"progress","total":2,"processed":1,"imported":1,"skipped":0,"failed":0}
        with connect() as connection:
            rows=connection.execute("SELECT provider_station_id,enabled FROM ground_stations WHERE provider_station_id=ANY(%s)",
                                    ([first.provider_station_id,second.provider_station_id],)).fetchall()
            assert rows==[{"provider_station_id":first.provider_station_id,"enabled":False}],rows
        stream.close()
        streamed_payload={**payload,"generation":str(new_generation)}
        stale=client.post(root+"/esa_estrack/import-all?stream=true",json=payload)
        assert stale.status_code==409,stale.text
        response=client.post(root+"/esa_estrack/import-all?stream=true",json=streamed_payload)
        assert response.status_code==200 and response.headers["content-type"].startswith("application/x-ndjson"),response.text
        assert response.headers["x-accel-buffering"]=="no"
        events=[json.loads(line) for line in response.iter_lines()]
        assert [e["processed"] for e in events[:-1]]==[0,1,2],events
        assert events[-1]["type"]=="result"
        result=events[-1]["result"]
        assert (result["total"],result["imported"],result["skipped"],result["failed"])==(2,1,1,0),result
        response=client.post(root+"/import-selected?stream=true",json={"stations":[identity(sat),identity(first)]})
        assert response.status_code==200,response.text
        result=json.loads(list(response.iter_lines())[-1])["result"]
        assert result["skipped"]==2 and result["imported"]==0,result
    print("PASS: mixed-provider identity, duplicate skip, consent, missing height, generation guard, full import, activation preservation, committed progress, interruption and retry")
finally:
    with connect() as connection:
        connection.execute("DELETE FROM ground_stations WHERE provider_station_id LIKE %s",(prefix+"%",))
        connection.execute("DELETE FROM gs_catalogue_snapshots WHERE provider=ANY(%s)",(providers,))
