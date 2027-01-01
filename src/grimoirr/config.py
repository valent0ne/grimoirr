"""Environment-backed configuration for Grimoirr."""

from pathlib import Path
from typing import Any

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from grimoirr.importer.renamer import (
    DEFAULT_SINGLE_FORMAT,
    DEFAULT_VOLUME_FORMAT,
    ColonReplacement,
    validate_template,
)

EDITABLE_URL_FIELDS: tuple[str, ...] = (
    "prowlarr_url",
    "sabnzbd_url",
    "transmission_url",
    "komga_url",
    "komga_external_url",
    "grimoirr_external_url",
)
EDITABLE_STR_FIELDS: tuple[str, ...] = (
    "transmission_username",
    "telegram_chat_id",
    "sabnzbd_category",
    "transmission_labels",
    "rename_volume_format",
    "rename_single_format",
    "rename_colon_replacement",
)
EDITABLE_BOOL_FIELDS: tuple[str, ...] = (
    "sabnzbd_verify_ssl",
    "rename_enabled",
    "convert_pdf_to_cbz",
    "telegram_enabled",
    "telegram_notify_on_grab",
    "telegram_notify_on_import",
)
NON_NULLABLE_STR_FIELDS: frozenset[str] = frozenset(
    {"rename_volume_format", "rename_single_format", "rename_colon_replacement"}
)
EDITABLE_PATH_FIELDS: tuple[str, ...] = (
    "comics_root",
    "manga_root",
    "sabnzbd_download_dir",
    "transmission_download_dir",
)
EDITABLE_SECRET_FIELDS: tuple[str, ...] = (
    "prowlarr_api_key",
    "sabnzbd_api_key",
    "transmission_password",
    "komga_api_key",
    "anilist_token",
    "comicvine_api_key",
    "telegram_bot_token",
)
SETTINGS_KEY_PREFIX = "cfg:"


class GrimoirrSettings(BaseSettings):
    """Application settings loaded from GRIMOIRR_* environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="GRIMOIRR_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Storage
    db_path: Path = Path("data/grimoirr.db")
    comics_root: Path = Path("media/comics")
    manga_root: Path = Path("media/manga")
    puid: int = 1000
    pgid: int = 100

    # Indexers & download clients
    prowlarr_url: str | None = None
    prowlarr_api_key: SecretStr | None = None

    sabnzbd_url: str | None = None
    sabnzbd_api_key: SecretStr | None = None
    sabnzbd_verify_ssl: bool = True

    transmission_url: str | None = None
    transmission_username: str | None = None
    transmission_password: SecretStr | None = None

    # Library & metadata
    komga_url: str | None = None
    komga_external_url: str | None = None
    komga_api_key: SecretStr | None = None

    anilist_token: SecretStr | None = None
    comicvine_api_key: SecretStr | None = None

    # Notifications
    grimoirr_external_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices("GRIMOIRR_EXTERNAL_URL", "GRIMOIRR_GRIMOIRR_EXTERNAL_URL"),
    )
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None
    telegram_enabled: bool = True
    telegram_notify_on_grab: bool = True
    telegram_notify_on_import: bool = True

    # Optional built-in Form Login (signed session cookie + HTTP Basic Auth fallback)
    auth_username: str | None = None
    auth_password: SecretStr | None = None
    trusted_proxies: str = "127.0.0.1,::1,172.16.0.0/12"

    # Watchdog & automation scheduler defaults
    stalled_torrent_timeout_minutes: int = 120
    scheduler_enabled: bool = True
    import_poll_seconds: int = 120
    idle_poll_seconds: int = 3600
    watchdog_interval_minutes: int = 15
    search_interval_minutes: int = 360
    search_delay_seconds: float = 1.5
    auto_refresh_metadata: bool = True
    metadata_refresh_delay_seconds: float = 2.5
    remove_completed_torrents: bool = False
    sabnzbd_download_dir: Path = Path("/downloads/sabnzbd/completed")
    transmission_download_dir: Path = Path("/downloads/transmission/complete")
    sabnzbd_category: str | None = None
    transmission_labels: str = ""

    # File renaming (Sonarr-style customizable templates)
    rename_enabled: bool = True
    convert_pdf_to_cbz: bool = False
    rename_volume_format: str = DEFAULT_VOLUME_FORMAT
    rename_single_format: str = DEFAULT_SINGLE_FORMAT
    rename_colon_replacement: str = ColonReplacement.SMART.value


def apply_persisted_settings(cfg: GrimoirrSettings, repo: Any) -> None:
    """Overlay persisted UI-configured settings from app_settings onto cfg."""
    stored = repo.list_settings(prefix=SETTINGS_KEY_PREFIX)
    for field in EDITABLE_URL_FIELDS + EDITABLE_STR_FIELDS:
        key = f"{SETTINGS_KEY_PREFIX}{field}"
        if key not in stored:
            continue
        raw = stored[key]
        if field == "transmission_labels":
            setattr(cfg, field, raw)
        elif field == "rename_colon_replacement":
            cleaned = raw.strip()
            try:
                setattr(cfg, field, ColonReplacement(cleaned).value)
            except ValueError:
                continue
        elif field in {"rename_volume_format", "rename_single_format"}:
            cleaned = raw.strip()
            if not cleaned:
                continue
            try:
                setattr(cfg, field, validate_template(cleaned))
            except ValueError:
                continue
        else:
            setattr(cfg, field, raw or None)
    for field in EDITABLE_BOOL_FIELDS:
        key = f"{SETTINGS_KEY_PREFIX}{field}"
        if key not in stored:
            continue
        setattr(cfg, field, stored[key].strip().lower() not in {"false", "0", "no", "off"})
    for field in EDITABLE_PATH_FIELDS:
        key = f"{SETTINGS_KEY_PREFIX}{field}"
        if key not in stored:
            continue
        raw = stored[key].strip()
        if raw and "\x00" not in raw:
            setattr(cfg, field, Path(raw))
    for field in EDITABLE_SECRET_FIELDS:
        key = f"{SETTINGS_KEY_PREFIX}{field}"
        if key not in stored:
            continue
        raw = stored[key]
        if raw:
            setattr(cfg, field, SecretStr(raw))
