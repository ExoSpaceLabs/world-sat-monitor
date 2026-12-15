"""Provider-independent ground station discovery contract.

Provider adapters return validated source definitions, never user-editable
GroundStationInput objects. Missing measurements stay unknown until a specific
adapter can establish their meaning. Explicitly labelled approximations are
permitted for geometric-only calculations.
"""
from __future__ import annotations

import json
from typing import Literal, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, HttpUrl, JsonValue, field_validator

MAX_CATALOGUE_PAGE = 100
MAX_SOURCE_METADATA_BYTES = 32768


class CatalogueUnavailable(RuntimeError):
    pass


class InvalidCatalogueQuery(ValueError):
    pass


class CatalogueStation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)
    provider: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    provider_station_id: str = Field(min_length=1, max_length=256)
    name: str = Field(min_length=1, max_length=128)
    latitude_deg: float = Field(ge=-90, le=90, strict=True)
    longitude_deg: float = Field(ge=-180, le=180, strict=True)
    # Effective geometric height. An approximation must be explicitly labelled;
    # never promote an unqualified source altitude to a verified datum.
    altitude_m: float | None = Field(default=None, ge=-1000, le=100000, strict=True)
    altitude_policy: Literal['normalized_wgs84', 'reported_height_approximation'] = 'normalized_wgs84'
    min_elevation_deg: float | None = Field(default=None, ge=0, le=90, strict=True)
    max_range_km: int | None = Field(default=None, gt=0, le=9007199254740991, strict=True)
    fetched_at: AwareDatetime
    source_url: HttpUrl
    source_version: str | None = Field(default=None, max_length=256)
    operator: str | None = Field(default=None, max_length=256)
    network: str | None = Field(default=None, max_length=256)
    operational_status: str | None = Field(default=None, max_length=128)
    metadata: dict[str, JsonValue] = Field(default_factory=dict)

    @field_validator("longitude_deg")
    @classmethod
    def normalize_longitude(cls, value: float) -> float:
        return -180.0 if value == 180.0 else value

    @field_validator("metadata")
    @classmethod
    def limit_metadata(cls, value):
        try:
            size = len(json.dumps(value, allow_nan=False, ensure_ascii=False).encode("utf-8"))
        except (ValueError, UnicodeError) as error:
            raise ValueError("invalid source metadata") from error
        if size > MAX_SOURCE_METADATA_BYTES:
            raise ValueError("source metadata exceeds storage budget")
        return value

    @property
    def importable(self) -> bool:
        return self.altitude_m is not None

    def registry_fields(self) -> dict:
        if not self.importable:
            raise ValueError("normalized WGS84 ellipsoid height is unavailable")
        return {
            "provider": self.provider, "provider_station_id": self.provider_station_id,
            "name": self.name, "latitude_deg": self.latitude_deg, "longitude_deg": self.longitude_deg,
            "altitude_m": self.altitude_m,
            "min_elevation_deg": self.min_elevation_deg if self.min_elevation_deg is not None else 0.0,
            "max_range_km": self.max_range_km, "source_fetched_at": self.fetched_at,
        }

    def provenance(self) -> dict:
        return {
            "source_url": str(self.source_url), "source_version": self.source_version,
            "operator": self.operator, "network": self.network, "operational_status": self.operational_status,
            "altitude_datum": ("WGS84_ELLIPSOID" if self.altitude_policy == "normalized_wgs84" else "UNKNOWN") if self.altitude_m is not None else None,
            "altitude_policy": self.altitude_policy if self.altitude_m is not None else "unavailable",
            "reported_min_elevation_deg": self.min_elevation_deg,
            "reported_max_range_km": self.max_range_km,
            "elevation_policy": "reported" if self.min_elevation_deg is not None else "geometric_horizon",
            "range_policy": "reported" if self.max_range_km is not None else "unspecified",
            "provider_metadata": self.metadata,
        }


class CataloguePage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stations: list[CatalogueStation] = Field(max_length=MAX_CATALOGUE_PAGE)
    next_cursor: str | None = Field(default=None, max_length=2048)
    rejected_count: int = Field(default=0, ge=0)


class GroundStationCatalogue(Protocol):
    """Server-configured provider; cursors are opaque, never arbitrary client URLs."""
    name: str

    def search(self, query: str, *, cursor: str | None = None,
               limit: int = MAX_CATALOGUE_PAGE) -> CataloguePage: ...

    def resolve(self, provider_station_id: str) -> CatalogueStation | None: ...
