from __future__ import annotations

from dataclasses import dataclass
import os


def _as_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv(
        "DATABASE_URL",
        "postgresql://worldsat:worldsat@db:5432/worldsat",
    )
    app_settings_path: str = os.getenv(
        "APP_SETTINGS_PATH",
        "/data/settings.json",
    )
    mock_seed_enabled: bool = _as_bool("MOCK_SEED_ENABLED", True)

    provider_poll_seconds: float = float(os.getenv("PROVIDER_POLL_SECONDS", "5"))
    provider_refresh_seconds: int = int(os.getenv("PROVIDER_REFRESH_SECONDS", "7200"))
    provider_retry_base_seconds: int = int(os.getenv("PROVIDER_RETRY_BASE_SECONDS", "30"))
    provider_retry_max_seconds: int = int(os.getenv("PROVIDER_RETRY_MAX_SECONDS", "1800"))
    celestrak_enabled: bool = _as_bool("CELESTRAK_ENABLED", True)
    celestrak_base_url: str = os.getenv(
        "CELESTRAK_BASE_URL",
        "https://celestrak.org/NORAD/elements/gp.php",
    )
    celestrak_catalog_url: str = os.getenv(
        "CELESTRAK_CATALOG_URL",
        "https://celestrak.org/satcat/records.php",
    )
    celestrak_groups_url: str = os.getenv(
        "CELESTRAK_GROUPS_URL",
        "https://celestrak.org/NORAD/elements/",
    )
    celestrak_timeout_seconds: float = float(os.getenv("CELESTRAK_TIMEOUT_SECONDS", "15"))
    celestrak_request_attempts: int = max(1, int(os.getenv("CELESTRAK_REQUEST_ATTEMPTS", "2")))
    celestrak_retry_delay_seconds: float = max(
        0.0, float(os.getenv("CELESTRAK_RETRY_DELAY_SECONDS", "0.5"))
    )
    celestrak_catalog_cache_seconds: int = max(
        0, int(os.getenv("CELESTRAK_CATALOG_CACHE_SECONDS", "7200"))
    )
    celestrak_catalog_stale_seconds: int = max(
        0, int(os.getenv("CELESTRAK_CATALOG_STALE_SECONDS", "86400"))
    )
    spacetrack_enabled: bool = _as_bool("SPACETRACK_ENABLED", False)
    spacetrack_identity: str = os.getenv("SPACETRACK_IDENTITY", "")
    spacetrack_password: str = os.getenv("SPACETRACK_PASSWORD", "")
    spacetrack_base_url: str = os.getenv("SPACETRACK_BASE_URL", "https://www.space-track.org")
    spacetrack_timeout_seconds: float = float(os.getenv("SPACETRACK_TIMEOUT_SECONDS", "15"))
    spacetrack_batch_size: int = int(os.getenv("SPACETRACK_BATCH_SIZE", "80"))
    spacetrack_refresh_seconds: float = float(os.getenv("SPACETRACK_REFRESH_SECONDS", "3600"))
    
    provider_health_port: int = int(os.getenv("PROVIDER_HEALTH_PORT", "8010"))

    propagator_poll_seconds: float = float(os.getenv("PROPAGATOR_POLL_SECONDS", "2"))
    propagator_health_port: int = int(os.getenv("PROPAGATOR_HEALTH_PORT", "8011"))
    propagation_history_hours: int = int(os.getenv("PROPAGATION_HISTORY_HOURS", "48"))
    propagation_horizon_days: int = int(os.getenv("PROPAGATION_HORIZON_DAYS", "14"))
    propagation_step_seconds: int = int(os.getenv("PROPAGATION_STEP_SECONDS", "60"))
    propagation_near_horizon_hours: int = int(os.getenv("PROPAGATION_NEAR_HORIZON_HOURS", "24"))
    propagation_mid_horizon_hours: int = int(os.getenv("PROPAGATION_MID_HORIZON_HOURS", "72"))
    propagation_mid_step_seconds: int = int(os.getenv("PROPAGATION_MID_STEP_SECONDS", "300"))
    propagation_far_step_seconds: int = int(os.getenv("PROPAGATION_FAR_STEP_SECONDS", "900"))
    propagation_sample_retention_hours: int = int(os.getenv("PROPAGATION_SAMPLE_RETENTION_HOURS", "24"))
    propagation_cleanup_interval_seconds: int = int(os.getenv("PROPAGATION_CLEANUP_INTERVAL_SECONDS", "300"))
    propagation_cleanup_batch_size: int = int(os.getenv("PROPAGATION_CLEANUP_BATCH_SIZE", "250000"))

    contact_poll_seconds: float = float(os.getenv("CONTACT_POLL_SECONDS", "2"))
    contact_health_port: int = int(os.getenv("CONTACT_HEALTH_PORT", "8012"))
    contact_retention_hours: int = max(1, int(os.getenv("CONTACT_RETENTION_HOURS", "24")))
    contact_cleanup_interval_seconds: int = max(10, int(os.getenv("CONTACT_CLEANUP_INTERVAL_SECONDS", "300")))
    contact_cleanup_batch_size: int = max(1, int(os.getenv("CONTACT_CLEANUP_BATCH_SIZE", "1000")))
    contact_retry_base_seconds: int = max(1, int(os.getenv("CONTACT_RETRY_BASE_SECONDS", "10")))
    contact_retry_max_seconds: int = max(1, int(os.getenv("CONTACT_RETRY_MAX_SECONDS", "600")))

settings = Settings()
