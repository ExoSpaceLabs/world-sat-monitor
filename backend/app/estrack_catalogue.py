"""Versioned, offline ESA core antenna catalogue derived from NAIF ESTRACK SPK."""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import re
import threading
import unicodedata

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, field_validator

from .ground_station_catalogue import (
    CataloguePage, CatalogueStation, CatalogueUnavailable, InvalidCatalogueQuery,
    MAX_CATALOGUE_PAGE,
)

VERSION = "estrack_v07"
SOURCE_URL = "https://naif.jpl.nasa.gov/pub/naif/EUROPACLIPPER/kernels/spk/estrack_v07.bsp"
FRAME_URL = "https://naif.jpl.nasa.gov/pub/naif/EUROPACLIPPER/kernels/fk/estrack_v07.tf"
RULES_URL = "https://naif.jpl.nasa.gov/naif/rules.html"
CREDIT_URL = "https://naif.jpl.nasa.gov/naif/credit.html"
NETWORK_URL = "https://www.esa.int/about-us/directorates/operations/esa-ground-stations"
LICENCE = "NAIF SPICE data usage rules"
SNAPSHOT = Path(__file__).with_name("data") / "estrack-v07.json"
MAX_SNAPSHOT_BYTES = 131072

# Core network only; the kernel also includes historical/partner antennas.
# Stable identity is the NAIF body code, not the human-facing antenna name.
CORE_ANTENNAS = {
    "399500": ("Kiruna KIR-1", "Kiruna", ["KI1", "KIR-1", "KIRUNA1"]),
    "399513": ("Kiruna KIR-2", "Kiruna", ["KI2", "KIR-2", "KIRUNA2"]),
    "399501": ("Kourou", "Kourou", ["KRU"]),
    "399505": ("Santa Maria", "Santa Maria", ["SMA", "STA_MARIA"]),
    "398990": ("New Norcia NNO-1 (DSA 1)", "New Norcia", ["NNO", "NNO1", "DSA-1"]),
    "398991": ("New Norcia NNO-2", "New Norcia", ["NNO2", "NNO-2"]),
    "398992": ("New Norcia NNO-3 (DSA 4)", "New Norcia", ["NNO3", "DSA-4"]),
    "399508": ("Cebreros (DSA 2)", "Cebreros", ["CEB", "DSA-2"]),
    "399512": ("Malargüe (DSA 3)", "Malargüe", ["MLG", "DSA-3"]),
}


class AntennaPosition(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    naif_id: str
    latitude_deg: float = Field(ge=-90, le=90, strict=True)
    longitude_deg: float = Field(ge=-180, le=180, strict=True)
    altitude_m: float = Field(ge=-1000, le=100000, strict=True)
    source_xyz_km: tuple[float, float, float]


class EstrackSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kernel_version: str
    kernel_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    frame_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    retrieved_at: AwareDatetime
    epoch_et: float
    source_frame: str
    antennas: list[AntennaPosition] = Field(min_length=len(CORE_ANTENNAS), max_length=len(CORE_ANTENNAS))

    @field_validator("antennas")
    @classmethod
    def validate_core(cls, records):
        if {s.naif_id for s in records} != set(CORE_ANTENNAS):
            raise ValueError("snapshot must contain exactly the configured core antenna identities")
        # Independent reconstruction checks that persisted normalized values
        # match the original Cartesian source, not geocentric angles.
        from .ground_station_visibility import StationGeometry, station_ecef
        import math
        for record in records:
            xyz = station_ecef(StationGeometry(record.latitude_deg, record.longitude_deg,
                                               record.altitude_m, 0, None))
            if math.dist(xyz, record.source_xyz_km) > 0.000001:
                raise ValueError("snapshot WGS84 ellipsoid conversion mismatch")
        return records


def _fold(value: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", value.casefold())
                   if not unicodedata.combining(c))


class EstrackCatalogue:
    name = "esa_estrack"

    def __init__(self, path: Path = SNAPSHOT):
        self._path = path
        self._stations: tuple[CatalogueStation, ...] | None = None
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._stations is not None:
                return self._stations
            try:
                with self._path.open("rb") as file:
                    raw = file.read(MAX_SNAPSHOT_BYTES+1)
                if len(raw) > MAX_SNAPSHOT_BYTES:
                    raise ValueError("snapshot exceeds size budget")
                snapshot = EstrackSnapshot.model_validate_json(raw)
                if snapshot.kernel_version != VERSION or snapshot.source_frame not in ("ITRF93","EARTH_FIXED") or snapshot.epoch_et != 0.0:
                    raise ValueError("unexpected snapshot kernel/frame/epoch")
                stations = []
                for record in snapshot.antennas:
                    name, site, aliases = CORE_ANTENNAS[record.naif_id]
                    stations.append(CatalogueStation(
                        provider=self.name, provider_station_id=record.naif_id, name=name,
                        latitude_deg=record.latitude_deg, longitude_deg=record.longitude_deg,
                        altitude_m=record.altitude_m, fetched_at=snapshot.retrieved_at,
                        source_url=SOURCE_URL, source_version=VERSION, operator="ESA",
                        network="ESTRACK", operational_status=None,
                        metadata={
                            "site":site, "aliases":aliases, "naif_body_code":record.naif_id,
                            "source_frame":snapshot.source_frame, "frame_interpretation":"ITRF93 (identity mapping for EARTH_FIXED per FK)", "source_epoch_et_seconds":snapshot.epoch_et,
                            "source_epoch":"J2000 (ET=0)", "source_xyz_km":list(record.source_xyz_km),
                            "kernel_sha256":snapshot.kernel_sha256, "frame_sha256":snapshot.frame_sha256,
                            "frame_source":FRAME_URL, "network_source":NETWORK_URL,
                            "data_licence":LICENCE, "licence_url":RULES_URL,
                            "attribution":"ESA SPICE Service / ESA ESTRACK; NASA/JPL NAIF SPICE archive",
                            "transformations":"Earth-fixed Cartesian position (EARTH_FIXED interpreted as ITRF93 where applicable) expressed using the WGS84 ellipsoid; no epoch/frame realization adjustment; static geometric approximation, not precise tracking or live status",
                            "source_kind":"versioned_offline_snapshot",
                        }))
                self._stations = tuple(sorted(stations, key=lambda s: (s.name.casefold(),s.provider_station_id)))
                return self._stations
            except (OSError, ValueError, ValidationError) as error:
                raise CatalogueUnavailable("ESA ESTRACK snapshot unavailable or invalid") from error

    def search(self, query, *, cursor=None, limit=MAX_CATALOGUE_PAGE):
        clean = _fold(query.strip())
        if not clean or len(clean)>128 or type(limit) is not int or not 1<=limit<=MAX_CATALOGUE_PAGE:
            raise InvalidCatalogueQuery("invalid ESA catalogue search")
        if cursor is not None and not re.fullmatch(r"[1-9][0-9]?",cursor):
            raise InvalidCatalogueQuery("invalid ESA catalogue cursor")
        offset=int(cursor) if cursor else 0
        matches=[]
        for station in self._load():
            terms=[station.name,station.provider_station_id,station.network,station.operator,
                   station.metadata["site"],*station.metadata["aliases"]]
            if any(clean in _fold(str(term)) for term in terms):
                matches.append(station)
        if offset>len(matches):
            raise InvalidCatalogueQuery("ESA catalogue cursor out of range")
        end=min(offset+limit,len(matches))
        return CataloguePage(stations=[s.model_copy(deep=True) for s in matches[offset:end]],
                             next_cursor=str(end) if end<len(matches) else None)

    def resolve(self, provider_station_id):
        return next((s.model_copy(deep=True) for s in self._load()
                     if s.provider_station_id==provider_station_id),None)
