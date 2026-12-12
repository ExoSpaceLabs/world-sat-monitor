"""Measure cached contact reads, reconciliation and representative kernel cost.

The database fixture has one distinct completed run per satellite, eight
stations, and ready products. It is not a full propagation or worker campaign.
Kernel timing is measured separately; full backlog CPU estimates deliberately
exclude database I/O, cancellation checks, retries and scheduling overhead.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import math
import time
from uuid import uuid4

from psycopg.types.json import Jsonb
from benchmark_constellation import initialize_schema, measure
from app.contact_intervals import ALGORITHM_VERSION, ContactSample, build_contact_intervals, station_geometry_key
from app.contact_products_api import ProductSelection, read_products
from app.contact_store import claim_next_product, discard_running_product, geometry_from_row, admitted_satellite_ids, MAX_CONTACT_SATELLITES, product_still_requested, ProductKey
from app.db import connect
from app.orbit import CartesianState
from app.sampling_policy import PropagationSamplingPolicy

SATELLITE_COUNT = 5000
STATION_COUNT = 8
API_SIZES = (100, 512)
READ_P95_TARGET_MS = 2000.0
RECONCILE_P95_TARGET_MS = 1500.0


def seed(connection, now):
    tag = "contact-benchmark-" + uuid4().hex
    start, end = now-timedelta(hours=48), now+timedelta(days=14)
    ids = [row["id"] for row in connection.execute("""
        INSERT INTO satellites(name,active,metadata)
        SELECT %s || '-' || n::text,true,jsonb_build_object('benchmark_token',%s::text)
        FROM generate_series(1,%s::integer) n RETURNING id
    """,(tag,tag,SATELLITE_COUNT)).fetchall()]
    ids.sort()
    runs = [uuid4() for _ in ids]
    connection.execute("""
        INSERT INTO propagation_runs(id,satellite_id,generated_at,start_time,end_time,step_seconds,status,is_mock)
        SELECT x.run_id,x.satellite_id,%s,%s,%s,60,'completed',true
        FROM unnest(%s::uuid[],%s::bigint[]) AS x(run_id,satellite_id)
    """,(now,start,end,runs,ids))
    connection.execute("""
        INSERT INTO satellite_current_state(satellite_id,state_time,x_ecef_km,y_ecef_km,z_ecef_km,
            lat_deg,lon_deg,altitude_km,source_run_id)
        SELECT x.satellite_id,%s,6871,0,0,0,0,500,x.run_id
        FROM unnest(%s::uuid[],%s::bigint[]) AS x(run_id,satellite_id)
    """,(now,runs,ids))
    station_rows = connection.execute("""
        INSERT INTO ground_stations(name,latitude_deg,longitude_deg,altitude_m,min_elevation_deg,max_range_km,enabled)
        SELECT %s || '-GS-' || n::text,-50+n*10,-160+n*35,0,10,NULL,true
        FROM generate_series(1,%s::integer) n RETURNING *
    """,(tag,STATION_COUNT)).fetchall()
    stations = {row["id"]:geometry_from_row(row) for row in station_rows}
    station_ids = list(stations)
    keys = [station_geometry_key(s) for s in stations.values()]
    coverage = [{"start":start.isoformat(),"end":end.isoformat()}]
    # Compact but nontrivial payload; deliberately not an RF or orbit fixture.
    windows = [{"start":(now+timedelta(hours=2*i)).isoformat(),
                "end":(now+timedelta(hours=2*i,minutes=8)).isoformat()} for i in range(12)]
    connection.execute("""
        INSERT INTO contact_products(run_id,station_id,geometry_key,algorithm_version,status,attempts,
            coverage,windows,sample_count,completed_at)
        SELECT r.run_id,s.station_id,s.geometry_key,%s,'ready',1,%s,%s,6000,%s
        FROM unnest(%s::uuid[]) AS r(run_id)
        CROSS JOIN unnest(%s::bigint[],%s::text[]) AS s(station_id,geometry_key)
    """,(ALGORITHM_VERSION,Jsonb(coverage),Jsonb(windows),now,runs[:MAX_CONTACT_SATELLITES],station_ids,keys))
    for table in ("satellites","propagation_runs","satellite_current_state","ground_stations","contact_products"):
        connection.execute("ANALYZE "+table)
    return ids,runs,stations


def kernel_timing(stations, now):
    policy=PropagationSamplingPolicy(60)
    start,end=now-timedelta(hours=48),now+timedelta(days=14)
    samples=[]
    for at in policy.iter_sample_times(start,end,now):
        seconds=(at-now).total_seconds()
        phase=seconds*2*math.pi/5700
        # Representative rotating, inclined circular ECEF-like trajectory.
        earth=seconds*2*math.pi/86164
        x=6871*math.cos(phase)
        y=6871*math.sin(phase)*math.cos(.9)
        z=6871*math.sin(phase)*math.sin(.9)
        samples.append(ContactSample(at,CartesianState(x*math.cos(earth)+y*math.sin(earth),
            -x*math.sin(earth)+y*math.cos(earth),z)))
    measurements=[]
    window_count=0
    for station in stations.values():
        started=time.perf_counter()
        product=build_contact_intervals(station,samples,lambda at:policy.step_seconds_at(at,now))
        measurements.append(time.perf_counter()-started)
        if not product.coverage:
            raise RuntimeError("representative contact trajectory has no coverage")
        window_count+=len(product.windows)
    if not window_count:
        raise RuntimeError("representative contact trajectory has no contact windows")
    seconds=sum(measurements)
    return {"samples_per_run":len(samples),"station_pairs_measured":len(measurements),
            "total_kernel_seconds":round(seconds,3),"windows":window_count,
            "mean_seconds_per_pair":round(seconds/len(measurements),4),
            "estimated_serial_kernel_hours":{str(n):round(seconds*n/3600,3) for n in (100,MAX_CONTACT_SATELLITES)},
            "estimate_excludes":"database I/O, worker coordination, retries, actual constellation variation"}


def run(enforce):
    initialize_schema()
    now=datetime.now(timezone.utc)
    with connect() as connection:
        ids,runs,stations=seed(connection,now)
        admitted=admitted_satellite_ids(connection)
        if admitted != ids[:MAX_CONTACT_SATELLITES]:
            raise RuntimeError("global contact cap or deterministic admission failed")
        excluded=read_products(connection,ProductSelection(station_ids=list(stations),
            runs=[{"satellite_id":ids[-1],"run_id":runs[-1]}]),now)
        if excluded["products"] or excluded["excluded_satellite_ids"] != [ids[-1]]:
            raise RuntimeError("non-admitted satellite exposed contact products")
        first=next(iter(stations))
        if product_still_requested(connection,ProductKey(runs[-1],first,station_geometry_key(stations[first]))):
            raise RuntimeError("non-admitted product passed cancellation guard")
        reads={}
        for size in API_SIZES:
            selection=ProductSelection(station_ids=list(stations),
                runs=[{"satellite_id":sid,"run_id":rid} for sid,rid in zip(ids[:size],runs[:size])])
            def read():
                value=read_products(connection,selection,now)
                if len(value["products"])!=size*len(stations) or any(p["status"]!="ready" for p in value["products"]):
                    raise RuntimeError("cached product count or status mismatch")
                return value
            timing=measure(read,repeats=5)
            response=read()
            reads[str(size)]={**timing,"pairs":len(response["products"]),
                "intervals":sum(len(p["coverage"])+len(p["windows"]) for p in response["products"]),
                "json_bytes":len(json.dumps(response,default=str,separators=(",",":")).encode()),
                "target_p95_ms":READ_P95_TARGET_MS}
        def idle():
            if claim_next_product(connection,stations) is not None:
                raise RuntimeError("ready products must not be claimed again")
        idle_timing=measure(idle,repeats=5)
        first=next(iter(stations))
        connection.execute("DELETE FROM contact_products WHERE run_id=%s AND station_id=%s",(runs[MAX_CONTACT_SATELLITES-1],first))
        def one_missing():
            job=claim_next_product(connection,stations)
            if job is None or job["run_id"]!=runs[MAX_CONTACT_SATELLITES-1] or job["station_id"]!=first:
                raise RuntimeError("reconciliation did not claim the exact missing product")
            discard_running_product(connection,job["key"])
        missing_timing=measure(one_missing,repeats=5)
        if enforce:
            for timing in reads.values():
                if timing["p95_ms"]>READ_P95_TARGET_MS:
                    raise RuntimeError("cached contact read exceeded CI p95 budget")
            if max(idle_timing["p95_ms"],missing_timing["p95_ms"])>RECONCILE_P95_TARGET_MS:
                raise RuntimeError("contact reconciliation exceeded CI p95 budget")
        # Releasing an active slot admits the next requested satellite.
        connection.execute("UPDATE satellites SET active=false WHERE id=%s",(ids[0],))
        if admitted_satellite_ids(connection) != ids[1:MAX_CONTACT_SATELLITES+1]:
            raise RuntimeError("released contact slot was not reassigned")
        connection.rollback()
    return {"satellites":SATELLITE_COUNT,"stations":STATION_COUNT,
            "max_monitored_satellites":MAX_CONTACT_SATELLITES,
            "ready_product_fixture_pairs":MAX_CONTACT_SATELLITES*STATION_COUNT,
            "cached_reads":reads,"idle_reconciliation":idle_timing,
            "one_missing_reconciliation":missing_timing,
            "reconciliation_target_p95_ms":RECONCILE_P95_TARGET_MS,
            "representative_kernel":kernel_timing(stations,now)}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--enforce",action="store_true")
    args=parser.parse_args()
    print(json.dumps(run(args.enforce),indent=2,sort_keys=True))
