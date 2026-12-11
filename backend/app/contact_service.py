"""Dedicated backend contact prediction worker; no propagation or provider I/O."""
from __future__ import annotations

from dataclasses import dataclass
import json
import logging
from pathlib import Path
import time
from typing import Iterator

from .config import settings
from .contact_intervals import ContactSample, build_contact_intervals
from .contact_store import (
    CONTACT_WORKER_LOCK, ProductKey, claim_next_product, discard_running_product,
    fail_product, product_still_requested, prune_contact_products, publish_product,
    select_station_geometries,
)
from .db import connect, wait_for_database
from .migrations import migrate_schema
from .orbit import CartesianState
from .sampling_policy import PropagationSamplingPolicy
from .worker_health import WorkerHealth, start_health_server

LOGGER = logging.getLogger("worldsat.contacts")
CANCEL_CHECK_SAMPLES = 128
FETCH_BATCH = 256


@dataclass(frozen=True)
class LiveStationScope:
    visible: bool
    hidden_ids: frozenset[int]

    def includes(self, station_id: int) -> bool:
        return self.visible and station_id not in self.hidden_ids


def read_live_scope(path: str | Path) -> LiveStationScope:
    """Read the backend's atomically published settings without modifying them.

    Fail closed on missing file, or malformed settings (raise to worker health).
    Contact/cone toggles and names are deliberately not scope constraints.
    """
    try:
        with Path(path).open("r", encoding="utf-8") as stream:
            raw = json.load(stream)
    except FileNotFoundError:
        return LiveStationScope(False, frozenset())
    if not isinstance(raw, dict) or not isinstance(raw.get("map"), dict):
        raise ValueError("invalid live station settings")
    value = raw["map"]
    hidden = value.get("ground_station_hidden_marker_ids", [])
    if not isinstance(hidden, list) or any(type(i) is not int or i <= 0 for i in hidden):
        raise ValueError("invalid hidden station IDs")
    return LiveStationScope(value.get("ground_stations_visible") is True, frozenset(hidden))


class ObsoleteProduct(Exception):
    pass


def expected_cadence(job):
    base = int(job["step_seconds"])
    policy = job.get("sampling_policy") or {}
    if policy.get("kind") == "tiered-v1":
        sampling = PropagationSamplingPolicy(
            base_step_seconds=base, near_horizon_hours=int(policy["near_horizon_hours"]),
            mid_horizon_hours=int(policy["mid_horizon_hours"]),
            mid_step_seconds=int(policy["mid_step_seconds"]), far_step_seconds=int(policy["far_step_seconds"]),
        )
        return lambda at: sampling.step_seconds_at(at, job["generated_at"])
    return lambda _: base


def _check_requested(connection, key: ProductKey, path: str | Path) -> None:
    if not read_live_scope(path).includes(key.station_id):
        raise ObsoleteProduct("station hidden")
    requested = product_still_requested(connection, key)
    connection.commit()
    if not requested:
        raise ObsoleteProduct("station or propagation generation changed")


def _samples(job, guard, path, count: list[int]) -> Iterator[ContactSample]:
    key = job["key"]
    # Separate read transaction; server-side cursor bounds Python memory.
    # Completed trajectories are immutable apart from retention.
    with connect() as reader:
        reader.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        with reader.cursor(name="contact_trajectory") as cursor:
            cursor.itersize = FETCH_BATCH
            cursor.execute("""
                SELECT sample_time,x_ecef_km,y_ecef_km,z_ecef_km
                FROM position_samples WHERE run_id=%s ORDER BY sample_time
            """, (key.run_id,))
            for row in cursor:
                if count[0] % CANCEL_CHECK_SAMPLES == 0:
                    _check_requested(guard, key, path)
                count[0] += 1
                yield ContactSample(row["sample_time"], CartesianState(
                    row["x_ecef_km"], row["y_ecef_km"], row["z_ecef_km"]))


def run_contact_once(path: str | Path | None = None) -> bool:
    """Reconcile at most one pair. Durable claim, crash recovery, bounded memory."""
    path = settings.app_settings_path if path is None else path
    scope = read_live_scope(path)
    if not scope.visible:
        return False
    with connect() as guard:
        acquired = guard.execute("SELECT pg_try_advisory_lock(%s) AS locked",
                                 (CONTACT_WORKER_LOCK,)).fetchone()["locked"]
        guard.commit()
        if not acquired:
            return False
        # Session lock is released automatically when this connection closes,
        # including after a worker crash. Never hold a write transaction while
        # traversing a potentially long trajectory.
        stations = select_station_geometries(guard, set(scope.hidden_ids))
        job = claim_next_product(guard, stations)
        guard.commit()
        if job is None:
            return False
        key = job["key"]
        count = [0]
        started = time.monotonic()
        try:
            _check_requested(guard, key, path)
            # Explicitly close the generator on cancellation or kernel error.
            samples = _samples(job, guard, path, count)
            try:
                product = build_contact_intervals(stations[key.station_id], samples, expected_cadence(job))
            finally:
                samples.close()
            _check_requested(guard, key, path)
            published = publish_product(guard, key, product, count[0])
            guard.commit()
            if published:
                LOGGER.info("contact product ready run=%s station=%s samples=%s windows=%s seconds=%.3f",
                            key.run_id, key.station_id, count[0], len(product.windows), time.monotonic()-started)
        except ObsoleteProduct as error:
            guard.rollback()
            discard_running_product(guard, key)
            guard.commit()
            LOGGER.info("contact product cancelled run=%s station=%s reason=%s", key.run_id, key.station_id, error)
        except Exception as error:
            guard.rollback()
            delay = min(settings.contact_retry_max_seconds,
                        settings.contact_retry_base_seconds * 2 ** min(job["attempts"]-1, 16))
            fail_product(guard, key, error, delay)
            guard.commit()
            LOGGER.exception("contact product failed run=%s station=%s retry=%ss", key.run_id, key.station_id, delay)
        return True


def cleanup_once() -> int:
    with connect() as connection:
        count = prune_contact_products(connection, settings.contact_retention_hours,
                                       settings.contact_cleanup_batch_size)
        connection.commit()
        return count


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    wait_for_database()
    migrate_schema()
    health = WorkerHealth("contact-predictor")
    start_health_server(settings.contact_health_port, health)
    LOGGER.info("contact predictor started poll=%ss", settings.contact_poll_seconds)
    last_cleanup = 0.0
    while True:
        try:
            processed = run_contact_once()
            if time.monotonic()-last_cleanup >= settings.contact_cleanup_interval_seconds:
                deleted = cleanup_once()
                last_cleanup = time.monotonic()
                if deleted:
                    LOGGER.info("pruned %s obsolete contact products", deleted)
            health.success()
            # Yield CPU to propagation and API workloads even with backlog.
            time.sleep(0.05 if processed else max(0.2, settings.contact_poll_seconds))
        except Exception as error:
            health.failure(error)
            LOGGER.exception("contact worker cycle failed")
            time.sleep(max(0.2, settings.contact_poll_seconds))


if __name__ == "__main__":
    main()
