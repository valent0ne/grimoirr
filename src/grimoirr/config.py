"""Environment-backed configuration for Grimoirr."""

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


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
    komga_api_key: SecretStr | None = None

    anilist_token: SecretStr | None = None
    comicvine_api_key: SecretStr | None = None

    # Notifications
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None

    # Optional built-in HTTP Basic Auth
    auth_username: str | None = None
    auth_password: SecretStr | None = None

    # Watchdog & automation scheduler defaults
    stalled_torrent_timeout_minutes: int = 120
    scheduler_enabled: bool = True
    import_poll_seconds: int = 120
    watchdog_interval_minutes: int = 15
    search_interval_minutes: int = 360
    search_delay_seconds: float = 1.5
    remove_completed_torrents: bool = False
    sabnzbd_download_dir: Path = Path("/downloads/sabnzbd/completed")
    transmission_download_dir: Path = Path("/downloads/transmission/complete")
    sabnzbd_category: str | None = None
    transmission_labels: str = ""
