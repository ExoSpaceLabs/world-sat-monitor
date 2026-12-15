"""Durable refresh queue and isolated catalogue acquisition."""
from datetime import datetime, timezone
import json
import logging
import re
import threading
import time
from urllib.parse import urlsplit, parse_qs

from .db import connect
from .ground_station_catalogue import CatalogueUnavailable
from .ground_station_catalogue_cache import publish_snapshot, MAX_STATIONS
from .satnogs_catalogue import SatnogsCatalogue, ROOT, normalize_station
from .estrack_catalogue import EstrackCatalogue

PROVIDERS = ("esa_estrack", "satnogs")
LOG = logging.getLogger(__name__)
MAX_BYTES = 32 * 1024 * 1024
TIMEOUT = 120
LOCKS = {"esa_estrack": 94712021, "satnogs": 94712022}


def request_refresh(connection, names):
    for name in names:
        connection.execute("""
            INSERT INTO gs_catalogue_refresh_state(provider,status,requested_at)
            VALUES (%s,'pending',NOW())
            ON CONFLICT(provider) DO UPDATE SET status='pending',requested_at=NOW()
            WHERE gs_catalogue_refresh_state.status NOT IN ('pending','running')
            """, (name,))


def acquire_satnogs():
    adapter = SatnogsCatalogue()
    from urllib.request import Request
    deadline = time.monotonic() + TIMEOUT
    records, used = [], 0
    fetched = datetime.now(timezone.utc)
    for page in range(1, 101):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise CatalogueUnavailable("catalogue acquisition deadline exceeded")
        request = Request(ROOT + "?page=" + str(page), headers={
            "Accept": "application/json", "User-Agent": "WorldSatMonitor/1"})
        with adapter._opener.open(request, timeout=remaining) as response:
            chunks = []
            while True:
                if time.monotonic() >= deadline:
                    raise CatalogueUnavailable("catalogue acquisition deadline exceeded")
                # urllib socket timeout is per operation, not a total deadline.
                # Bound each body read by the remaining acquisition budget.
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise CatalogueUnavailable("catalogue acquisition deadline exceeded")
                socket = getattr(getattr(response.fp, "raw", None), "_sock", None)
                if socket is not None:
                    socket.settimeout(remaining)
                chunk = response.read1(min(65536, MAX_BYTES-used+1))
                if not chunk:
                    break
                used += len(chunk)
                if used > MAX_BYTES:
                    raise CatalogueUnavailable("catalogue byte budget exceeded")
                chunks.append(chunk)
            payload = json.loads(b"".join(chunks))
            links = response.headers.get_all("Link", [])
        if isinstance(payload, list):
            batch, next_link = payload, None
            for header in links:
                for match in re.finditer(r'<([^>]+)>\s*((?:;[^,]*)?)', header):
                    if re.search(r';\s*rel\s*=\s*["\']?next["\']?(?:\s*;|\s*$)', match.group(2)):
                        next_link = match.group(1)
        elif isinstance(payload, dict) and isinstance(payload.get("results"), list):
            batch, next_link = payload["results"], payload.get("next")
        else:
            raise CatalogueUnavailable("unexpected catalogue response")
        records.extend(batch)
        if len(records) > MAX_STATIONS:
            raise CatalogueUnavailable("catalogue record budget exceeded")
        if next_link is None:
            break
        if not isinstance(next_link, str):
            raise CatalogueUnavailable("invalid pagination")
        parsed = urlsplit(next_link)
        if parsed.hostname not in (None, "network.satnogs.org") or parsed.path != "/api/stations/" or parse_qs(parsed.query).get("page") != [str(page+1)]:
            raise CatalogueUnavailable("invalid catalogue pagination")
        time.sleep(1)
    else:
        raise CatalogueUnavailable("catalogue page budget exceeded")
    stations, rejected = [], 0
    for raw in records:
        try:
            stations.append(normalize_station(raw, fetched))
        except (ValueError, TypeError):
            rejected += 1
    if time.monotonic() >= deadline:
        raise CatalogueUnavailable("catalogue acquisition deadline exceeded")
    return stations, rejected


def acquire(provider):
    if provider == "esa_estrack":
        return EstrackCatalogue().search("").stations, 0
    if provider == "satnogs":
        return acquire_satnogs()
    raise ValueError("unknown catalogue provider")


def refresh_once(provider, *, automatic=True):
    # Session lock survives commits, is released on connection close/crash.
    with connect() as connection:
        if not connection.execute("SELECT pg_try_advisory_lock(%s) AS locked", (LOCKS[provider],)).fetchone()["locked"]:
            return
        state = connection.execute("""
            SELECT r.status,r.finished_at,s.refreshed_at FROM
            (SELECT %s::text AS provider) p
            LEFT JOIN gs_catalogue_refresh_state r USING(provider)
            LEFT JOIN gs_catalogue_snapshots s USING(provider)
            """, (provider,)).fetchone()
        now = datetime.now(timezone.utc)
        due = state["refreshed_at"] is None or (now-state["refreshed_at"]).total_seconds() >= 86400
        backoff = state["status"] == "error" and state["finished_at"] and (now-state["finished_at"]).total_seconds() < 3600
        if state["status"] not in ("pending","running") and not (automatic and due and not backoff):
            return
        connection.execute("""
            INSERT INTO gs_catalogue_refresh_state(provider,status,requested_at,started_at)
            VALUES (%s,'running',NOW(),NOW())
            ON CONFLICT(provider) DO UPDATE SET status='running',started_at=NOW(),last_error=NULL
            """, (provider,))
        connection.commit()
        try:
            stations, rejected = acquire(provider)
            publish_snapshot(connection, provider, stations, rejected)
            connection.execute("""
                UPDATE gs_catalogue_refresh_state SET status='ready',finished_at=NOW(),last_error=NULL
                WHERE provider=%s
                """, (provider,))
            connection.commit()
        except Exception as error:
            connection.rollback()
            LOG.warning("Catalogue refresh failed for %s: %s", provider, error)
            connection.execute("""
                UPDATE gs_catalogue_refresh_state SET status='error',finished_at=NOW(),last_error=%s
                WHERE provider=%s
                """, (str(error)[:512],provider))
            connection.commit()


def start_workers(stop):
    import os
    automatic = os.getenv("GS_CATALOGUE_AUTO_REFRESH", "false").lower() == "true"
    def loop(provider):
        while not stop.is_set():
            try:
                refresh_once(provider, automatic=(automatic or provider=="esa_estrack"))
            except Exception:
                LOG.exception("Catalogue worker iteration failed")
            stop.wait(2)
    for provider in PROVIDERS:
        threading.Thread(target=loop,args=(provider,),daemon=True,
                         name="gs-catalogue-"+provider).start()
