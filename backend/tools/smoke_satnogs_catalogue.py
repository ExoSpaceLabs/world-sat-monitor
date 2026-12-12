"""Explicit live smoke, with a disposable EMPTY PostgreSQL database only.

No remote writes, credentials, RF commands, or full-catalogue downloads.
Ordinary tests never invoke this tool. Fail closed on unreachable provider,
unexpected schema, no importable result or a registry contract violation.
"""
from pathlib import Path
import os
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db import connect
from app.ground_station_catalogue_api import router as catalogue_router, providers
from app.ground_stations_api import router as registry_router
from app.migrations import migrate_schema
from app.satnogs_catalogue import MIN_REQUEST_INTERVAL, ROOT

ROOT_DIR = Path(__file__).resolve().parents[2]
BASE = "/api/v1/ground-station-catalogue"
REGISTRY = "/api/v1/ground-stations"


def require(response, status):
    if response.status_code != status:
        raise AssertionError(f"{response.request.method} {response.request.url.path}: "
                             f"expected HTTP {status}, got {response.status_code}: "
                             f"{response.text[:500]}")
    return response.json() if status != 204 else None


def main():
    if os.environ.get("WORLDSAT_LIVE_CATALOGUE") != "1":
        raise RuntimeError("Explicit opt-in required; use a disposable empty DB")
    with connect() as connection:
        count = connection.execute(
            "SELECT count(*) AS n FROM pg_tables WHERE schemaname='public'"
        ).fetchone()["n"]
        if count:
            raise RuntimeError("Refusing live smoke against a nonempty database")
        connection.execute((ROOT_DIR / "database/init/001_schema.sql").read_text())
    assert migrate_schema() is False

    # Instrument the actual transport, not its results. Log only shape and
    # timing, never dump entire provider pages or personal metadata.
    adapter = providers["satnogs"]
    fetch = adapter._fetch
    def observed_fetch(url):
        started = time.monotonic()
        result = fetch(url)
        items = result.get("results") if isinstance(result, dict) else result
        sample = items[0] if isinstance(items, list) and items else result
        types = {k: type(v).__name__ for k,v in sample.items()} if isinstance(sample, dict) else {}
        print(f"Provider item count={len(items) if isinstance(items,list) else None}; array response={isinstance(result,list) or (isinstance(result,dict) and result.get('array_response') is True)}")
        print(f"Live GET {url}: {type(result).__name__}; "
              f"response keys={sorted(result) if isinstance(result, dict) else []}; "
              f"sample field types={types}; elapsed={time.monotonic()-started:.3f}s")
        return result
    adapter._fetch = observed_fetch

    app = FastAPI()
    app.include_router(catalogue_router)
    app.include_router(registry_router)
    with TestClient(app) as client:
        descriptors = require(client.get(BASE+"/providers"),200)
        assert any(p["name"]=="satnogs" for p in descriptors["providers"])
        station = None
        # A small number of bounded searches, with local pagination and
        # upstream cooldown respected. Names are search terms, not fixtures.
        for term in ("CGBSAT-VHF", "M0EYT", "SV1IYO/A", "SatNOGS"):
            time.sleep(MIN_REQUEST_INTERVAL+0.1)
            first = require(client.get(BASE+"/satnogs/search",
                                       params={"q":term,"limit":1}),200)
            print(f"Search {term!r}: {len(first['stations'])} result, "
                  f"rejected={first['rejected_count']}, next={bool(first['next_cursor'])}")
            candidates = list(first["stations"])
            if first["next_cursor"]:
                time.sleep(MIN_REQUEST_INTERVAL+0.1)
                second = require(client.get(BASE+"/satnogs/search",
                    params={"q":term,"limit":25,"cursor":first["next_cursor"]}),200)
                assert not {s["provider_station_id"] for s in candidates}.intersection(
                    s["provider_station_id"] for s in second["stations"])
                candidates += second["stations"]
            for candidate in candidates:
                assert term.casefold() in candidate["name"].casefold(), "Name search returned an unrelated station"
            station = next((s for s in candidates if s["importable"]),None)
            if station:
                break
        assert station, "No importable live station matched the bounded search terms"
        external_id = station["provider_station_id"]
        time.sleep(MIN_REQUEST_INTERVAL+0.1)
        by_id = require(client.get(BASE+"/satnogs/search",
                                  params={"q":external_id,"limit":25}),200)
        assert any(s["provider_station_id"]==external_id for s in by_id["stations"])
        assert all(s["provider_station_id"]==external_id for s in by_id["stations"])
        time.sleep(MIN_REQUEST_INTERVAL+0.1)
        selection = {"provider_station_id":external_id}
        require(client.post(BASE+"/satnogs/import",json={**selection,"altitude_m":0}),422)
        require(client.post(BASE+"/satnogs/import",json=selection),409)
        assert require(client.get(REGISTRY),200)["ground_stations"]==[]
        selection["accept_approximate_height"] = True
        imported = require(client.post(BASE+"/satnogs/import",json=selection),200)
        assert imported["origin"]=="provider" and imported["provider"]=="satnogs"
        assert imported["provider_station_id"]==external_id and not imported["enabled"]
        assert imported["max_range_km"] is None
        provenance = imported["source_metadata"]
        assert provenance["source_url"]==ROOT+external_id+"/"
        assert provenance["altitude_datum"]=="UNKNOWN"
        assert provenance["altitude_policy"]=="reported_height_approximation"
        assert provenance["provider_metadata"]["reported_altitude_m"]==imported["altitude_m"]
        assert provenance["provider_metadata"]["data_licence"].startswith("CC BY-SA")
        station_url=REGISTRY+"/"+str(imported["id"])
        try:
            repeated = require(client.post(BASE+"/satnogs/import",json=selection),200)
            assert repeated["id"]==imported["id"] and not repeated["enabled"]
            assert len(require(client.get(REGISTRY),200)["ground_stations"])==1
            changed={k:imported[k] for k in ("name","latitude_deg","longitude_deg","altitude_m",
                        "min_elevation_deg","max_range_km","enabled")}
            changed["altitude_m"] += 1
            require(client.put(station_url,json=changed),409)
            require(client.patch(station_url+"/enabled",json={"enabled":True,"altitude_m":0}),422)
            enabled=require(client.patch(station_url+"/enabled",json={"enabled":True}),200)
            assert enabled["enabled"] and enabled["altitude_m"]==imported["altitude_m"]
            refreshed=require(client.post(BASE+"/satnogs/import",json=selection),200)
            assert refreshed["id"]==imported["id"] and refreshed["enabled"]
            assert not require(client.patch(station_url+"/enabled",json={"enabled":False}),200)["enabled"]
        finally:
            require(client.delete(station_url),204)
        assert require(client.get(REGISTRY),200)["ground_stations"]==[]
        print(f"PASS: live discovery, ID lookup, detail resolution, explicit height consent, "
              f"inactive idempotent import, ownership enforcement, activation and local removal "
              f"for provider station {external_id}")


if __name__ == "__main__":
    main()
