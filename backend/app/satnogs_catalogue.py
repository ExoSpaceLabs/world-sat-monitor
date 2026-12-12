"""Read-only SatNOGS Network catalogue adapter (not an RF scheduler)."""
from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timezone
import json
import math
import re
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import ValidationError

from .ground_station_catalogue import CataloguePage, CatalogueStation, MAX_CATALOGUE_PAGE

ROOT = "https://network.satnogs.org/api/stations/"
LICENCE = "CC BY-SA"
LICENCE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"
LICENCE_SOURCE = "https://docs.satnogs.org/projects/satnogs-network/en/latest/api.html"
MAX_BYTES = 2 * 1024 * 1024
MAX_PAGE = 10000
MAX_ARRAY_RECORDS = 10000
CACHE_SECONDS = 300
CACHE_ENTRIES = 128
MIN_REQUEST_INTERVAL = 1.0  # local policy; not a claimed SatNOGS rate limit


class CatalogueUnavailable(RuntimeError):
    pass


class InvalidCatalogueQuery(ValueError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _positive_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,15}", value):
        raise InvalidCatalogueQuery("station ID must be a positive decimal integer")
    if int(value) > 9007199254740991:
        raise InvalidCatalogueQuery("station ID exceeds safe integer bound")
    return value


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError("not a numeric field")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("nonfinite numeric field")
    return result


def _optional_number(value):
    return None if value is None or value == "" else _number(value)


def normalize_station(record, fetched_at):
    if not isinstance(record, dict):
        raise ValueError("station must be an object")
    external_id = record.get("id")
    if type(external_id) is not int:
        raise ValueError("station ID must be an integer")
    station_id = _positive_id(str(external_id))
    # SatNOGS altitude is operator supplied, with no established vertical
    # datum guarantee. Approximate geometric height only, not survey truth.
    altitude = _optional_number(record.get("altitude"))
    metadata = {k: record[k] for k in (
        "antenna", "qthlocator", "created", "last_seen", "description",
        "observations", "client_version", "target_utilization"
    ) if k in record}
    metadata.update(reported_altitude_m=altitude, reported_altitude_datum="unknown",
                    data_licence=LICENCE, licence_source=LICENCE_SOURCE, licence_url=LICENCE_URL,
                    attribution="SatNOGS Network / contributing station operators",
                    transformations="numeric normalization; longitude canonicalization; reported altitude used as approximate geometric height")
    status = record.get("status")
    if status is not None and type(status) not in (str, int):
        raise ValueError("invalid station status")
    return CatalogueStation(provider="satnogs", provider_station_id=station_id,
        name=record.get("name"), latitude_deg=_number(record.get("lat")),
        longitude_deg=_number(record.get("lng")), altitude_m=altitude,
        altitude_policy="reported_height_approximation",
        min_elevation_deg=_optional_number(record.get("min_horizon")),
        max_range_km=None, fetched_at=fetched_at,
        source_url=f"{ROOT}{station_id}/", network="SatNOGS",
        operational_status=None if status is None else str(status), metadata=metadata)


class SatnogsCatalogue:
    name = "satnogs"

    def __init__(self):
        self._lock = threading.Lock()
        self._cache = OrderedDict()
        self._next_request = 0.0
        self._opener = build_opener(_NoRedirect())

    def _fetch(self, url):
        req = Request(url, headers={"Accept":"application/json",
                      "User-Agent":"WorldSatMonitor/1 (+https://github.com/ExoSpaceLabs/world-sat-monitor)"})
        try:
            with self._opener.open(req, timeout=10) as response:
                raw = response.read(MAX_BYTES + 1)
                links = response.headers.get_all('Link', [])
            if len(raw) > MAX_BYTES:
                raise CatalogueUnavailable("SatNOGS response exceeds local size budget")
            payload = json.loads(raw)
            if isinstance(payload, list):
                # Deployed SatNOGS returns arrays (live qualification #1).
                # Preserve explicit next links if provided as HTTP headers.
                next_link = None
                for header in links:
                    for match in re.finditer(r'<([^>]+)>\s*((?:;[^,]*)?)', header):
                        if re.search(r';\s*rel\s*=\s*["\']?next["\']?(?:\s*;|\s*$)', match.group(2)):
                            next_link = match.group(1)
                return {"results":payload,"next":next_link,"array_response":True}
            return payload
        except HTTPError as error:
            if error.code == 404:
                return None
            if error.code == 429:
                retry = error.headers.get("Retry-After", "")
                delay = min(3600, max(60, int(retry))) if retry.isdecimal() and len(retry) <= 8 else 60
                self._next_request = max(self._next_request, time.monotonic() + delay)
            raise CatalogueUnavailable(f"SatNOGS returned HTTP {error.code}") from error
        except (URLError, OSError, ValueError) as error:
            raise CatalogueUnavailable("SatNOGS request failed or returned invalid JSON") from error

    def _load(self, url):
        # Serialize cache misses without queuing a crowd of remote requests.
        if not self._lock.acquire(blocking=False):
            raise CatalogueUnavailable("SatNOGS request already in progress; retry shortly")
        try:
            now = time.monotonic()
            cached = self._cache.get(url)
            if cached and now - cached[0] < CACHE_SECONDS:
                self._cache.move_to_end(url)
                return cached[1], cached[2]
            if now < self._next_request:
                raise CatalogueUnavailable("SatNOGS request cooldown; retry shortly")
            self._next_request = now + MIN_REQUEST_INTERVAL
            try:
                payload = self._fetch(url)
            except CatalogueUnavailable:
                self._next_request = max(self._next_request, time.monotonic() + 5)
                raise
            fetched = datetime.now(timezone.utc)
            self._cache[url] = (time.monotonic(), payload, fetched)
            self._cache.move_to_end(url)
            while len(self._cache) > CACHE_ENTRIES:
                self._cache.popitem(last=False)
            return payload, fetched
        finally:
            self._lock.release()

    def search(self, query, *, cursor=None, limit=MAX_CATALOGUE_PAGE):
        clean = query.strip()
        if not clean or len(clean) > 128:
            raise InvalidCatalogueQuery("search query must contain 1 to 128 characters")
        if type(limit) is not int or not 1 <= limit <= MAX_CATALOGUE_PAGE:
            raise InvalidCatalogueQuery("invalid result limit")
        # Cursor is page:offset, not a URL; retain unconsumed results if the
        # requested page size is smaller than the upstream response.
        if cursor is not None and not re.fullmatch(r"[1-9][0-9]{0,4}:[0-9]{1,4}", cursor):
            raise InvalidCatalogueQuery("invalid SatNOGS cursor")
        page, offset = map(int, cursor.split(":")) if cursor else (1, 0)
        if page > MAX_PAGE or offset >= MAX_ARRAY_RECORDS:
            raise InvalidCatalogueQuery("cursor exceeds local search budget")
        selector = {"id": _positive_id(clean)} if clean.isdecimal() else {"name": clean}
        payload, fetched = self._load(ROOT + "?" + urlencode({**selector, "page":page}))
        # Also accept direct arrays from a test transport or future adapters.
        if isinstance(payload, list):
            payload = {"results":payload,"next":None,"array_response":True}
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            raise CatalogueUnavailable("unexpected SatNOGS page structure")
        records = payload["results"]
        cap = MAX_ARRAY_RECORDS if payload.get("array_response") is True else MAX_CATALOGUE_PAGE
        if len(records) > cap or offset > len(records):
            raise CatalogueUnavailable("SatNOGS page exceeds local budget or cursor is stale")
        end = min(offset+limit, len(records))
        stations, rejected = [], 0
        seen = set()
        for raw in records[offset:end]:
            try:
                station = normalize_station(raw, fetched)
                if (clean.isdecimal() and station.provider_station_id != clean) or (not clean.isdecimal() and clean.casefold() not in station.name.casefold()):
                    raise ValueError('station does not match query')
                if station.provider_station_id in seen:
                    raise ValueError("duplicate station")
                seen.add(station.provider_station_id)
                stations.append(station)
            except (ValueError, ValidationError, TypeError):
                rejected += 1
        next_cursor = None
        if end < len(records):
            next_cursor = f"{page}:{end}"
        elif payload.get("next") is not None and page < MAX_PAGE:
            # Never follow remote or caller supplied URLs. Validate the next
            # page number, then reconstruct the request against the fixed root.
            link = payload["next"]
            if not isinstance(link, str):
                raise CatalogueUnavailable("invalid SatNOGS pagination")
            parsed = urlsplit(link)
            if parsed.hostname not in (None, "network.satnogs.org") or parsed.path != "/api/stations/" or parse_qs(parsed.query).get("page") != [str(page+1)]:
                raise CatalogueUnavailable("unexpected SatNOGS pagination")
            next_cursor = f"{page+1}:0"
        return CataloguePage(stations=stations, next_cursor=next_cursor, rejected_count=rejected)

    def resolve(self, provider_station_id):
        station_id = _positive_id(provider_station_id)
        payload, fetched = self._load(ROOT + station_id + "/")
        if payload is None:
            return None
        try:
            station = normalize_station(payload, fetched)
        except (ValueError, ValidationError, TypeError) as error:
            raise CatalogueUnavailable("invalid SatNOGS station definition") from error
        if station.provider_station_id != station_id:
            raise CatalogueUnavailable("SatNOGS station identity mismatch")
        return station
