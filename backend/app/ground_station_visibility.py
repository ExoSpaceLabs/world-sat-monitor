"""Pure geometric ground-station visibility, independent of rendering and storage.

Positions and optional velocities are Earth-fixed Cartesian km and km/s.
Station coordinates are WGS84 geodetic degrees and ellipsoid height metres.
No RF link budget, atmospheric refraction, terrain or freshness inference.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Literal

from .orbit import CartesianState

WGS84_A_KM = 6378.137
WGS84_F = 1.0 / 298.257223563
WGS84_B_KM = WGS84_A_KM * (1.0 - WGS84_F)
WGS84_E2 = WGS84_F * (2.0 - WGS84_F)
Vec = tuple[float, float, float]
VisibilityReason = Literal[
    "visible", "station_disabled", "invalid_position",
    "earth_obstructed", "below_elevation_mask", "beyond_nominal_range",
]


@dataclass(frozen=True)
class StationGeometry:
    latitude_deg: float
    longitude_deg: float
    altitude_m: float
    min_elevation_deg: float
    max_range_km: float | None
    enabled: bool = True

    def __post_init__(self) -> None:
        for value, lower, upper in (
            (self.latitude_deg, -90, 90), (self.longitude_deg, -180, 180),
            (self.altitude_m, -1000, 100000), (self.min_elevation_deg, 0, 90),
        ):
            if not math.isfinite(value) or not lower <= value <= upper:
                raise ValueError("Invalid ground station geometry")
        if self.max_range_km is not None and (not math.isfinite(self.max_range_km) or not 0 < self.max_range_km <= 9007199254740991):
            raise ValueError("Invalid nominal slant range")


@dataclass(frozen=True)
class Visibility:
    visible: bool
    reason: VisibilityReason
    azimuth_deg: float | None = None
    elevation_deg: float | None = None
    range_km: float | None = None
    range_rate_km_s: float | None = None


def _dot(a: Vec, b: Vec) -> float:
    return sum(x * y for x, y in zip(a, b))


def _ecef(station: StationGeometry, height_m: float) -> Vec:
    phi, lam = map(math.radians, (station.latitude_deg, station.longitude_deg))
    sin_phi, cos_phi = math.sin(phi), math.cos(phi)
    n = WGS84_A_KM / math.sqrt(1 - WGS84_E2 * sin_phi**2)
    h = height_m / 1000
    return ((n + h) * cos_phi * math.cos(lam),
            (n + h) * cos_phi * math.sin(lam),
            (n * (1 - WGS84_E2) + h) * sin_phi)


def station_ecef(station: StationGeometry) -> Vec:
    return _ecef(station, station.altitude_m)


def _obstructed(origin: Vec, target: Vec) -> bool:
    # Transform ellipsoid into a unit sphere and find the nearest point
    # on the actual finite line segment, not the infinite ray.
    axes = (WGS84_A_KM, WGS84_A_KM, WGS84_B_KM)
    start = tuple(x / a for x, a in zip(origin, axes))
    delta = tuple((y - x) / a for x, y, a in zip(origin, target, axes))
    length2 = _dot(delta, delta)
    t = min(1.0, max(0.0, -_dot(start, delta) / length2)) if length2 else 0.0
    closest = tuple(x + t * d for x, d in zip(start, delta))
    # A tangency is not an obstruction. Tolerance only handles roundoff.
    return _dot(closest, closest) < 1.0 - 1e-12


def evaluate_visibility(
    station: StationGeometry,
    position: CartesianState,
    velocity_ecef_km_s: Vec | None = None,
) -> Visibility:
    if not station.enabled:
        return Visibility(False, "station_disabled")
    target = (position.x_ecef_km, position.y_ecef_km, position.z_ecef_km)
    if not all(math.isfinite(x) for x in target):
        return Visibility(False, "invalid_position")
    origin = station_ecef(station)
    delta = tuple(y - x for x, y in zip(origin, target))
    distance = math.hypot(*delta)
    if not math.isfinite(distance) or distance <= 1e-9:
        return Visibility(False, "invalid_position")
    phi, lam = map(math.radians, (station.latitude_deg, station.longitude_deg))
    s, c, sl, cl = math.sin(phi), math.cos(phi), math.sin(lam), math.cos(lam)
    east = _dot(delta, (-sl, cl, 0.0))
    north = _dot(delta, (-s * cl, -s * sl, c))
    up = _dot(delta, (c * cl, c * sl, s))
    horizontal = math.hypot(east, north)
    elevation = math.degrees(math.atan2(up, horizontal))
    azimuth = math.degrees(math.atan2(east, north)) % 360 if horizontal > 1e-9 else None
    rate = None
    if velocity_ecef_km_s is not None and len(velocity_ecef_km_s) == 3 and all(
        math.isfinite(x) for x in velocity_ecef_km_s
    ):
        rate = _dot(delta, velocity_ecef_km_s) / distance
    # Below-ellipsoid sites are legitimate. Use the reference surface for
    # obstruction only; retain actual ellipsoid height in ENU and range.
    obstruction_origin = _ecef(station, max(0.0, station.altitude_m))
    reason: VisibilityReason
    if _obstructed(obstruction_origin, target):
        reason = "earth_obstructed"
    elif elevation + 1e-9 < station.min_elevation_deg:
        reason = "below_elevation_mask"
    elif station.max_range_km is not None and distance > station.max_range_km + 1e-9:
        reason = "beyond_nominal_range"
    else:
        reason = "visible"
    return Visibility(reason == "visible", reason, azimuth, elevation, distance, rate)
