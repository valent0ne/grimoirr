# 🔮 grimoirr

[![Version](https://img.shields.io/github/v/tag/valent0ne/grimoirr?label=version&sort=semver&style=flat)](https://github.com/valent0ne/grimoirr/tags) ![Python](https://img.shields.io/badge/python-3.12%2B-3776AB?style=flat&logo=python&logoColor=white) [![License](https://img.shields.io/github/license/valent0ne/grimoirr?style=flat)](LICENSE) [![Sponsor](https://img.shields.io/badge/Sponsor-valent0ne-EA4AAA?style=flat&logo=githubsponsors&logoColor=white)](https://github.com/sponsors/valent0ne)

Volume-first `*arr` automation service for **comics** and **manga**, built to keep readers like **Komga** stocked with verified collected editions instead of scattered single issues or chapters.

## Why *Grimoirr*?

Existing comic and manga managers are split between weekly single-issue tools and chapter-only web scrapers. *Grimoirr* treats **collected volumes**—Omnibuses, Compendiums, Deluxe Hardcovers, TPBs, and official tankōbon `.cbz` archives—as first-class citizens, with automated Usenet-first fallback, archive integrity validation, and configurable quality upgrades.

## Features

- **Volume-First Quality Engine:** Parses edition tiers, archive formats, volume numbers, digital tags, language markers, and non-comic media noise. Scores candidates against configurable `QualityProfile` rules and rejects single issues/chapters by default.
- **Configurable Auto-Upgrades:** Per-profile upgrade policy (`auto`, `notify`, `off`) to upgrade `.pdf` → `.cbr` → `.cbz` or TPBs → Deluxe/Omnibus/Compendium editions.
- **Metadata & Wanted Sync:**
  - **Manga:** AniList GraphQL (`PLANNING` + `CURRENT`).
  - **Comics:** ComicVine API (primary) with custom/manual series fallback.
  - **Library Sync:** Komga API scanner to detect already-owned volumes and avoid duplicates.
- **Pluggable Indexers & Download Clients:**
  - **Prowlarr** unified Usenet + torrent search and grab.
  - **SABnzbd** (HTTPS/TLS including self-signed certs) and **Transmission** (automatic `409` session handshake).
  - **DDL Provider Protocol:** Clean pluggable interface for user-supplied direct-download adapters (no hardcoded sites).
- **Single-Container Stack (FastAPI + SQLite WAL + Typer CLI):** Typed Pydantic models, SQLAlchemy 2.0 ORM, async `httpx` adapters, and a built-in dark-mode responsive Web UI.

## Screenshots

*Rendered with synthetic demo titles and generated cover art.*

### Desktop

| Library | Series Detail |
| --- | --- |
| <img src="docs/screenshots/desktop-library.png" alt="Desktop Library" width="440" /> | <img src="docs/screenshots/desktop-series-detail.png" alt="Desktop Series Detail" width="440" /> |
| **Downloads** | **Quality Profiles** |
| <img src="docs/screenshots/desktop-downloads.png" alt="Desktop Downloads" width="440" /> | <img src="docs/screenshots/desktop-profiles.png" alt="Desktop Quality Profiles" width="440" /> |

### Mobile

| Library | Series Detail |
| --- | --- |
| <img src="docs/screenshots/mobile-library.png" alt="Mobile Library" width="280" /> | <img src="docs/screenshots/mobile-series-detail.png" alt="Mobile Series Detail" width="280" /> |

| Downloads | Quality Profiles |
| --- | --- |
| <img src="docs/screenshots/mobile-downloads.png" alt="Mobile Downloads" width="280" /> | <img src="docs/screenshots/mobile-profiles.png" alt="Mobile Quality Profiles" width="280" /> |

## Default Edition & Format Priority

| Axis | Default Priority (Highest → Lowest) | Notes |
| --- | --- | --- |
| **Edition Tier** | `Compendium / Omnibus / Absolute` → `Deluxe / Complete` → `Volume / TPB / Tankōbon` → `Single Issue / Chapter` | Single issues/chapters rejected by default |
| **Archive Format** | `.cbz` → `.cbr` → `.pdf` | Non-archive media rejected |
| **Protocol** | `Usenet` → `Torrent` | Torrents below `min_seeders` rejected |
| **Upgrade Mode** | `auto` *(default)* | Configurable per profile: `auto`, `notify`, `off` |
| **Singles Policy** | `off` *(default)* | Configurable per profile: `off` (Volumes Only), `manual` (Manual Only), `auto` (Auto, Volume-First) |
| **Languages** | `en` *(default)* | Ordered comma-separated priority list (e.g. `en, it` prefers English over Italian); `*` allows any |

## Prerequisites & Setup

Requires **Python 3.12+** and **[uv](https://docs.astral.sh/uv/)**:

```bash
git clone https://github.com/valent0ne/grimoirr.git
cd grimoirr
uv sync --group dev
```

Run tests and linter:

```bash
uv run ruff check src tests
uv run pytest -v
```

## Usage

### CLI

```bash
uv run grimoirr version
uv run grimoirr doctor
uv run grimoirr series-list
uv run grimoirr serve --host 0.0.0.0 --port 8787
```

### Docker

```bash
cp .env.example .env
docker build -t grimoirr:latest .
docker run -d --name grimoirr -p 8787:8787 --env-file .env -v ./data:/app/data grimoirr:latest
```

Open `http://localhost:8787/` for the built-in dark-mode Web UI with a Sonarr-style left sidebar (**Series** with search-first **Add Series** page & dedicated **Series Detail** view with tabbed **Volumes** / **Singles** / **Other** lists, bulk monitor/delete actions, and a native volume search modal, **Downloads**, **History** sub-items **Recent Imports** & **Blocklist** with pagination, **Quality Profiles**, **Scoring**, **Automation**, **Settings** with per-item configuration modals, and optional **Form Login**).

## Configuration

All settings use the `GRIMOIRR_` environment prefix (`pydantic-settings`). Secrets are stored as `SecretStr` and never logged.

| Env Variable | Purpose |
| --- | --- |
| `GRIMOIRR_DB_PATH` | SQLite database path (`Path`) |
| `GRIMOIRR_COMICS_ROOT` / `GRIMOIRR_MANGA_ROOT` | Library root directories (`Path`) |
| `GRIMOIRR_PUID` / `GRIMOIRR_PGID` | File ownership UID/GID applied on import (defaults `1000` / `100`) |
| `GRIMOIRR_STALLED_TORRENT_TIMEOUT_MINUTES` | Watchdog stall threshold for 0-seed torrents (default `120`) |
| `GRIMOIRR_PROWLARR_URL` / `GRIMOIRR_PROWLARR_API_KEY` | Prowlarr connection |
| `GRIMOIRR_SABNZBD_URL` / `GRIMOIRR_SABNZBD_API_KEY` | SABnzbd connection (`GRIMOIRR_SABNZBD_VERIFY_SSL`) |
| `GRIMOIRR_TRANSMISSION_URL` / `GRIMOIRR_TRANSMISSION_USERNAME` / `GRIMOIRR_TRANSMISSION_PASSWORD` | Transmission RPC connection |
| `GRIMOIRR_KOMGA_URL` / `GRIMOIRR_KOMGA_API_KEY` | Komga API connection |
| `GRIMOIRR_KOMGA_EXTERNAL_URL` | Optional public Komga URL used for "Open in Komga" browser links |
| `GRIMOIRR_EXTERNAL_URL` | Optional public Grimoirr URL used for "View Media in Grimoirr" links in Telegram alerts |
| `GRIMOIRR_ANILIST_TOKEN` | AniList OAuth bearer token |
| `GRIMOIRR_COMICVINE_API_KEY` | ComicVine API key |
| `GRIMOIRR_TELEGRAM_BOT_TOKEN` / `GRIMOIRR_TELEGRAM_CHAT_ID` | Optional Telegram notifications |
| `GRIMOIRR_TELEGRAM_ENABLED` / `GRIMOIRR_TELEGRAM_NOTIFY_ON_GRAB` / `GRIMOIRR_TELEGRAM_NOTIFY_ON_IMPORT` | Telegram master switch and per-event alert toggles (defaults `true`) |
| `GRIMOIRR_AUTH_USERNAME` / `GRIMOIRR_AUTH_PASSWORD` | Optional built-in Form Login (signed cookie + Basic Auth fallback) |
| `GRIMOIRR_TRUSTED_PROXIES` | Comma-separated proxy IPs/CIDRs trusted for forwarding headers |
| `GRIMOIRR_SCHEDULER_ENABLED` | Enable background automation loops (default `true`) |
| `GRIMOIRR_IMPORT_POLL_SECONDS` / `GRIMOIRR_IDLE_POLL_SECONDS` / `GRIMOIRR_WATCHDOG_INTERVAL_MINUTES` / `GRIMOIRR_SEARCH_INTERVAL_MINUTES` / `GRIMOIRR_SEARCH_DELAY_SECONDS` | Automation loop intervals, idle backoff (default `3600s`), and search pacing delay |
| `GRIMOIRR_AUTO_REFRESH_METADATA` / `GRIMOIRR_METADATA_REFRESH_DELAY_SECONDS` | Contextual metadata refresh on add/import (default `true`) and pacing delay (default `2.5s`) |
| `GRIMOIRR_CONVERT_PDF_TO_CBZ` | Convert imported `.pdf` files to `.cbz` automatically (default `false`) |
| `GRIMOIRR_REMOVE_COMPLETED_TORRENTS` | Auto-remove completed Transmission torrents after clean copy (default `false`) |
| `GRIMOIRR_SABNZBD_DOWNLOAD_DIR` / `GRIMOIRR_TRANSMISSION_DOWNLOAD_DIR` | Completed download directories |
| `GRIMOIRR_SABNZBD_CATEGORY` / `GRIMOIRR_TRANSMISSION_LABELS` | Optional download client filters |
| `GRIMOIRR_RENAME_ENABLED` | Rename downloaded files on import (default `true`) |
| `GRIMOIRR_RENAME_VOLUME_FORMAT` | Volume naming template (default `{Series Title} - {Volume}{ Edition}{ (Year)}{ (Digital)}`) |
| `GRIMOIRR_RENAME_SINGLE_FORMAT` | Single issue/chapter template (default `{Series Title} - {Issue}{ (Year)}{ (Digital)}`) |
| `GRIMOIRR_RENAME_COLON_REPLACEMENT` | Colon handling: `smart`, `dash`, `space_dash`, or `delete` (default `smart`) |

## Support

`grimoirr` is free, open source, and built in my spare time. If it helps organize your collection:

[![GitHub Sponsors](https://img.shields.io/badge/GitHub%20Sponsors-Support-EA4AAA?logo=githubsponsors&logoColor=white&style=for-the-badge)](https://github.com/sponsors/valent0ne) [![Ko-fi](https://img.shields.io/badge/Ko--fi-Support-FF5E5B?logo=ko-fi&logoColor=white&style=for-the-badge)](https://ko-fi.com/valent0ne) [![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-Support-FFDD00?logo=buy-me-a-coffee&logoColor=black&style=for-the-badge)](https://www.buymeacoffee.com/valent0ne)

## License

This project is licensed under the [GNU Affero General Public License v3.0 or later (AGPL-3.0-or-later)](LICENSE).

## Legal Notice

`grimoirr` is an independent, open-source library automation utility. It does not distribute, host, or provide access to copyrighted comics or manga, and ships with no preconfigured content sources. Users are solely responsible for ensuring they have the necessary rights and permissions for all sources and files they configure.
