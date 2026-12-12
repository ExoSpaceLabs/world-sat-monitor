"""Precomputed geometric contact windows for the stored ECEF trajectory.

This is the interval-product kernel, not a worker or persistence adapter.
For each valid linearly interpolated ECEF segment, partition at candidate
elevation, range and Earth-obstruction boundaries, then classify using the
existing visibility kernel. In particular, two invisible sampled endpoints
do NOT imply the whole interval is invisible. Timing accuracy is limited by
the stored trajectory/interpolation, not a new SGP4 propagation.

Only positive-duration windows are returned, at datetime microsecond
resolution. Consumers use half-open [start, end) intervals. Isolated tangent
instants do not constitute a contact window. Missing sample coverage is
separate from covered-but-invisible time.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
import hashlib
import json
import math
from typing import Callable, Iterable

from .ground_station_visibility import (
    StationGeometry, WGS84_A_KM, WGS84_B_KM, evaluate_visibility, station_ecef,
)
from .orbit import CartesianState

ALGORITHM_VERSION = "ecef-linear-contact-v1"
Vec = tuple[float, float, float]
Poly = tuple[float, float, float]  # constant, linear, quadratic


@dataclass(frozen=True)
class ContactSample:
    at: datetime
    position: CartesianState


@dataclass(frozen=True)
class TimeInterval:
    start: datetime
    end: datetime


@dataclass(frozen=True)
class ContactIntervals:
    coverage: tuple[TimeInterval, ...]
    windows: tuple[TimeInterval, ...]


def station_geometry_key(station: StationGeometry) -> str:
    """Physical geometry only. Activation and display preferences are scope."""
    values = [
        station.latitude_deg,
        -180.0 if station.longitude_deg == 180.0 else station.longitude_deg,
        station.altitude_m, station.min_elevation_deg, station.max_range_km,
    ]
    canonical = [None if v is None else float(v) + 0.0 for v in values]
    payload = json.dumps(canonical, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("ascii")).hexdigest()


def _vec(state: CartesianState) -> Vec:
    return state.x_ecef_km, state.y_ecef_km, state.z_ecef_km


def _dot(a: Vec, b: Vec) -> float:
    return sum(x * y for x, y in zip(a, b))


def _minus(a: Vec, b: Vec) -> Vec:
    return tuple(x - y for x, y in zip(a, b))


def _scale(a: Vec, axes: Vec) -> Vec:
    return tuple(x / y for x, y in zip(a, axes))


def _norm_poly(a: Vec, b: Vec) -> Poly:
    return _dot(a, a), 2 * _dot(a, b), _dot(b, b)


def _square_poly(a: float, b: float) -> Poly:
    return a * a, 2 * a * b, b * b


def _combine(a: Poly, b: Poly, factor: float = 1.0) -> Poly:
    return tuple(x + factor * y for x, y in zip(a, b))


def _roots(p: Poly) -> list[float]:
    """Stable roots strictly inside a segment; endpoints supplied separately."""
    scale = max(abs(x) for x in p)
    if not math.isfinite(scale) or scale == 0:
        return []
    c, b, a = (x / scale for x in p)
    if a == 0:
        roots = [-c / b] if b != 0 else []
    else:
        disc = b * b - 4 * a * c
        # Roundoff at a repeated root should not hide a candidate boundary.
        tolerance = 8 * math.ulp(max(abs(b * b), abs(4 * a * c)))
        if disc < -tolerance:
            return []
        q = -0.5 * (b + math.copysign(math.sqrt(max(0.0, disc)), b))
        roots = [q / a, c / q] if q != 0 else [-b / (2 * a)]
    return [t for t in roots if math.isfinite(t) and 0 < t < 1]


@dataclass(frozen=True)
class _PreparedStation:
    station: StationGeometry
    origin: Vec
    up: Vec
    scaled_origin: Vec
    sin_mask_squared: float

    @classmethod
    def from_station(cls, station: StationGeometry) -> _PreparedStation:
        phi, lam = map(math.radians, (station.latitude_deg, station.longitude_deg))
        up = math.cos(phi) * math.cos(lam), math.cos(phi) * math.sin(lam), math.sin(phi)
        axes = WGS84_A_KM, WGS84_A_KM, WGS84_B_KM
        surface = replace(station, altitude_m=max(0.0, station.altitude_m))
        # Match the existing point kernel's elevation tolerance.
        mask = math.sin(math.radians(station.min_elevation_deg - 1e-9))
        return cls(station, station_ecef(station), up, _scale(station_ecef(surface), axes), mask * mask)

    def partition(self, start: Vec, end: Vec) -> list[float]:
        velocity = _minus(end, start)
        delta = _minus(start, self.origin)
        range2 = _norm_poly(delta, velocity)
        u0, u1 = _dot(delta, self.up), _dot(velocity, self.up)
        polynomials = [
            (u0, u1, 0.0),
            _combine(_square_poly(u0, u1), range2, -self.sin_mask_squared),
            (range2[0] - 1e-18, range2[1], range2[2]),  # coincident threshold
        ]
        if self.station.max_range_km is not None:
            limit = self.station.max_range_km + 1e-9
            polynomials.append((range2[0] - limit * limit, range2[1], range2[2]))

        # Match the finite-segment ellipsoid obstruction test. Transform to a
        # unit sphere, then partition where the nearest point changes between
        # the origin, the target, and the interior of the line segment.
        axes = WGS84_A_KM, WGS84_A_KM, WGS84_B_KM
        scaled_start = _scale(start, axes)
        d0 = _minus(scaled_start, self.scaled_origin)
        d1 = _scale(velocity, axes)
        d2 = _norm_poly(d0, d1)
        p0, p1 = _dot(self.scaled_origin, d0), _dot(self.scaled_origin, d1)
        projection = p0, p1, 0.0
        target2 = _norm_poly(scaled_start, d1)
        radius2 = 1.0 - 1e-12
        origin2 = _dot(self.scaled_origin, self.scaled_origin)
        polynomials.extend([
            projection,
            _combine(projection, d2),
            (target2[0] - radius2, target2[1], target2[2]),
            _combine(tuple((origin2 - radius2) * x for x in d2), _square_poly(p0, p1), -1.0),
        ])
        return sorted({0.0, 1.0, *(t for p in polynomials for t in _roots(p))})


def _append(intervals: list[TimeInterval], start: datetime, end: datetime) -> None:
    if end <= start:
        return
    if intervals and intervals[-1].end == start:
        intervals[-1] = TimeInterval(intervals[-1].start, end)
    else:
        intervals.append(TimeInterval(start, end))


def _require_aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("contact sample timestamps must include a timezone")


def build_contact_intervals(
    station: StationGeometry,
    samples: Iterable[ContactSample],
    expected_step_seconds: Callable[[datetime], float],
    *,
    gap_tolerance_seconds: float = 1.0,
) -> ContactIntervals:
    """Stream ordered samples for a single station/run; never bridge a gap.

    The caller supplies the run's expected tier-specific sample cadence at
    the earlier timestamp. Disabled stations do not consume the iterable.
    """
    if not station.enabled:
        return ContactIntervals((), ())
    if not math.isfinite(gap_tolerance_seconds) or gap_tolerance_seconds < 0:
        raise ValueError("invalid contact gap tolerance")
    prepared = _PreparedStation.from_station(station)
    coverage: list[TimeInterval] = []
    windows: list[TimeInterval] = []
    previous: ContactSample | None = None
    for sample in samples:
        _require_aware(sample.at)
        if previous is None:
            previous = sample
            continue
        left, right = previous, sample
        previous = sample
        span = right.at - left.at
        seconds = span.total_seconds()
        if seconds <= 0:
            raise ValueError("contact samples must be strictly time ordered")
        expected = float(expected_step_seconds(left.at))
        if not math.isfinite(expected) or expected <= 0:
            raise ValueError("invalid expected contact sample cadence")
        a, b = _vec(left.position), _vec(right.position)
        if seconds > expected + gap_tolerance_seconds or not all(math.isfinite(x) for x in (*a, *b)):
            continue
        _append(coverage, left.at, right.at)
        cuts = prepared.partition(a, b)
        velocity = _minus(b, a)
        for t0, t1 in zip(cuts, cuts[1:]):
            middle = (t0 + t1) * 0.5
            position = CartesianState(*(x + middle * v for x, v in zip(a, velocity)))
            if evaluate_visibility(station, position).visible:
                _append(windows, left.at + span * t0, left.at + span * t1)
    return ContactIntervals(tuple(coverage), tuple(windows))
