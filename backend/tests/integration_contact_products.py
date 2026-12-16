"""PostgreSQL integration for GS-04D; use the isolated CI migration database."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from app.contact_intervals import ALGORITHM_VERSION, build_contact_intervals
from app.contact_service import run_contact_once
from app.contact_products_api import ProductSelection, contact_products
from app.contact_store import CONTACT_WORKER_LOCK, prune_contact_products
from app.db import connect
from app.migrations import migrate_schema
from app.ground_station_visibility import WGS84_A_KM

assert migrate_schema() is False
tag=uuid4().hex[:8]
now=datetime.now(timezone.utc)
station_ids=[]
other_stations=[]
satellite_id=None


def rows_for(run_id, station_id):
    with connect() as connection:
        return connection.execute(
            "SELECT * FROM contact_products WHERE run_id=%s AND station_id=%s ORDER BY updated_at",
            (run_id,station_id)).fetchall()


def create_run(generated):
    run_id=uuid4()
    with connect() as connection:
        connection.execute("""
            INSERT INTO propagation_runs(id,satellite_id,generated_at,start_time,end_time,step_seconds,status,is_mock)
            VALUES (%s,%s,%s,%s,%s,10,'completed',true)
        """,(run_id,satellite_id,generated,now,now+timedelta(seconds=20)))
        for offset in (0,10,20):
            connection.execute("""
                INSERT INTO position_samples(run_id,satellite_id,sample_time,x_ecef_km,y_ecef_km,z_ecef_km,lat_deg,lon_deg,altitude_km)
                VALUES (%s,%s,%s,%s,0,0,0,0,507.137)
            """,(run_id,satellite_id,now+timedelta(seconds=offset),WGS84_A_KM+500))
        connection.execute("""
            INSERT INTO satellite_current_state(satellite_id,state_time,x_ecef_km,y_ecef_km,z_ecef_km,
                lat_deg,lon_deg,altitude_km,source_run_id)
            VALUES (%s,%s,%s,0,0,0,0,507.137,%s)
            ON CONFLICT(satellite_id) DO UPDATE SET source_run_id=EXCLUDED.source_run_id
        """,(satellite_id,now,WGS84_A_KM+500,run_id))
    return run_id


try:
    with connect() as connection:
        satellite_id=connection.execute(
            "INSERT INTO satellites(name,active) VALUES (%s,true) RETURNING id",("CONTACT-QA-"+tag,)
        ).fetchone()["id"]
        for enabled in (True,False,False):
            station_ids.append(connection.execute("""
                INSERT INTO ground_stations(name,latitude_deg,longitude_deg,altitude_m,min_elevation_deg,max_range_km,enabled)
                VALUES (%s,0,0,0,10,NULL,%s) RETURNING id
            """,("CONTACT-QA-"+tag,enabled)).fetchone()["id"])
        other_stations=[row["id"] for row in connection.execute(
            "SELECT id FROM ground_stations WHERE enabled AND NOT(id=ANY(%s::bigint[]))",(station_ids,)).fetchall()]
        connection.execute("UPDATE ground_stations SET enabled=FALSE WHERE id=ANY(%s::bigint[])",(other_stations,))
    station,hidden,disabled=station_ids
    run1=create_run(now)
    with TemporaryDirectory() as temporary:
        path=Path(temporary)/"settings.json"
        def scope(visible=True,inactive_ids=None,contact=False):
            inactive = [hidden] if inactive_ids is None else inactive_ids
            with connect() as connection:
                connection.execute("UPDATE ground_stations SET enabled=NOT(id=ANY(%s::bigint[])) WHERE id=ANY(%s::bigint[])",
                                   (inactive+[disabled],station_ids))
            path.write_text(json.dumps({"map":{"ground_stations_visible":visible,
                "ground_station_hidden_marker_ids":[station,hidden],  # legacy preferences must not block enabled stations
                "ground_station_contacts_visible":contact,"ground_station_cones_visible":False}}))
        def drain():
            # Only a small deterministic fixture population is expected here.
            for _ in range(24):
                if not run_contact_once(path):
                    return
            raise AssertionError("contact queue did not drain")

        scope(False)
        assert not run_contact_once(path)
        assert not rows_for(run1,station)
        scope()
        # The session lock prevents concurrent computation across processes.
        with connect() as lock:
            lock.execute("SELECT pg_advisory_lock(%s)",(CONTACT_WORKER_LOCK,))
            assert not run_contact_once(path)
        drain()
        p=rows_for(run1,station)[0]
        assert p["status"]=="ready" and p["sample_count"]==3 and p["attempts"]==1
        assert p["algorithm_version"]==ALGORITHM_VERSION
        assert len(p["coverage"])==1 and p["windows"]==p["coverage"]
        assert not rows_for(run1,hidden) and not rows_for(run1,disabled)
        selection=ProductSelection(station_ids=[station,hidden,disabled],runs=[{"satellite_id":satellite_id,"run_id":run1}])
        scope(inactive_ids=[])  # enabled second station is pending before worker reconciliation
        before_read=rows_for(run1,station)
        with patch("app.contact_intervals.build_contact_intervals",side_effect=AssertionError("read must not calculate")):
            cached=contact_products(selection)
        assert cached["disabled_station_ids"]==[disabled]
        assert cached["runs"][0]["is_mock"] is True
        assert cached["runs"][0]["valid_until"] is None
        by_station={v["station_id"]:v for v in cached["products"]}
        assert by_station[station]["status"]=="ready" and by_station[station]["windows"]==p["windows"]
        assert by_station[hidden]["status"]=="pending" and by_station[hidden]["windows"]==[]
        assert rows_for(run1,station)==before_read
        wrong=contact_products(ProductSelection(station_ids=[station],runs=[{"satellite_id":satellite_id+1000000,"run_id":run1}]))
        assert not wrong["products"] and wrong["unavailable_run_ids"]==[str(run1)]
        # Child display settings and station rename do not change the key.
        scope(contact=True)
        with connect() as connection:
            connection.execute("UPDATE ground_stations SET name='RENAMED',updated_at=NOW() WHERE id=%s",(station,))
        drain()
        assert rows_for(run1,station)==[p]
        # Disable/re-enable: valid matching product is reused, not recomputed.
        scope(inactive_ids=[station,hidden])
        assert not run_contact_once(path)
        scope()
        drain()
        assert rows_for(run1,station)==[p]
        # A committed physical change produces a new key and a valid empty result.
        with connect() as connection:
            connection.execute("UPDATE ground_stations SET max_range_km=100 WHERE id=%s",(station,))
        drain()
        records=rows_for(run1,station)
        assert len(records)==2
        q=next(row for row in records if row["geometry_key"]!=p["geometry_key"])
        assert q["status"]=="ready" and q["coverage"] and q["windows"]==[]
        current=contact_products(selection)
        assert next(v for v in current["products"] if v["station_id"]==station)["geometry_key"]==q["geometry_key"]
        assert next(v for v in current["products"] if v["station_id"]==station)["windows"]==[]
        # New propagation generation -> new product; old generation retained.
        run2=create_run(now+timedelta(seconds=1))
        # Simulate the durable claim left by a crashed process.
        with connect() as connection:
            connection.execute("""
                INSERT INTO contact_products(run_id,station_id,geometry_key,algorithm_version,status,attempts)
                VALUES (%s,%s,%s,%s,'running',1)
            """,(run2,station,q["geometry_key"],ALGORITHM_VERSION))
        drain()
        recovered=rows_for(run2,station)[0]
        assert recovered["status"]=="ready" and recovered["attempts"]==2
        assert len(rows_for(run1,station))==2
        # Enable another station; disable it after the kernel completes.
        # Cancellation at publication must not expose an obsolete ready result.
        scope(inactive_ids=[station])
        def disable_after_build(*args,**kwargs):
            result=build_contact_intervals(*args,**kwargs)
            scope(inactive_ids=[station,hidden])
            return result
        with patch("app.contact_service.build_contact_intervals",side_effect=disable_after_build):
            assert run_contact_once(path)
        assert not rows_for(run2,hidden)
        # Failure is durable and backoff prevents immediate retry.
        scope(inactive_ids=[station])
        with patch("app.contact_service.build_contact_intervals",side_effect=RuntimeError("fixture failure")):
            assert run_contact_once(path)
        failure=rows_for(run2,hidden)[0]
        assert failure["status"]=="error" and failure["retry_at"] is not None
        drain()
        assert rows_for(run2,hidden)==[failure]
        with connect() as connection:
            connection.execute("UPDATE contact_products SET retry_at=NOW()-INTERVAL '1 second' WHERE run_id=%s AND station_id=%s",(run2,hidden))
        drain()
        assert rows_for(run2,hidden)[0]["status"]=="ready"
        assert rows_for(run2,hidden)[0]["attempts"]==2
        # Retention is bounded; current valid products survive old-key cleanup.
        with connect() as connection:
            connection.execute("UPDATE contact_products SET updated_at=NOW()-INTERVAL '48 hours' WHERE run_id=ANY(%s::uuid[])",([run1,run2],))
            prune_contact_products(connection,24,1)
            assert connection.execute("SELECT count(*) AS n FROM contact_products WHERE run_id=%s",(run1,)).fetchone()["n"]==1
            prune_contact_products(connection,24,1000)
        assert not rows_for(run1,station)
        assert rows_for(run2,station) and rows_for(run2,hidden)
        # Foreign keys clean all dependent products when a station is removed.
        with connect() as connection:
            connection.execute("DELETE FROM ground_stations WHERE id=%s",(hidden,))
        assert not rows_for(run2,hidden)
    print("contact product lifecycle verified: scope, immutable keys, new generation, crash recovery, cancellation, retry, retention")
finally:
    with connect() as connection:
        if other_stations:
            connection.execute("UPDATE ground_stations SET enabled=TRUE WHERE id=ANY(%s::bigint[])",(other_stations,))
        if station_ids:
            connection.execute("DELETE FROM ground_stations WHERE id=ANY(%s::bigint[])",(station_ids,))
        if satellite_id is not None:
            connection.execute("DELETE FROM satellites WHERE id=%s",(satellite_id,))
