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
| ![Desktop Library](docs/screenshots/desktop-library.png) | ![Desktop Series Detail](docs/screenshots/desktop-series-detail.png) |

| Downloads | Quality Profiles |
| --- | --- |
| ![Desktop Downloads](docs/screenshots/desktop-downloads.png) | ![Desktop Quality Profiles](docs/screenshots/desktop-profiles.png) |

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

### REST API

- `GET /api/v1/health` — service health and version
- `GET /api/v1/auth/status` — check whether authentication is enabled and current session state
- `POST /api/v1/auth/login` — sign in and receive an HMAC-signed `HttpOnly` session cookie
- `POST /api/v1/auth/logout` — clear the session cookie
- `GET /api/v1/profiles` — list quality profiles (`comics-collected-default`, `manga-tankobon-default`)
- `POST /api/v1/profiles` — create a custom quality profile
- `PUT /api/v1/profiles/{profile_id}` — update a quality profile
- `DELETE /api/v1/profiles/{profile_id}` — delete an unused custom quality profile
- `GET /api/v1/metadata/search?query=...&media_type=comics|manga` — search ComicVine / AniList metadata
- `POST /api/v1/metadata/refresh-all` — enqueue rate-limited bulk metadata refresh (optional `?only_missing=true`)
- `GET /api/v1/series` — list tracked series
- `POST /api/v1/series` — add a comic or manga series
- `GET /api/v1/series/{series_id}` — get full series detail with owned & missing volumes, single issues/chapters, and other editions
- `PATCH /api/v1/series/{series_id}` — update series status, profile, folder, or metadata
- `DELETE /api/v1/series/{series_id}` — remove a tracked series (optional `?delete_files=true` to delete its folder on disk)
- `POST /api/v1/series/{series_id}/metadata/refresh` — refresh rich metadata from AniList or ComicVine
- `GET /api/v1/series/{series_id}/cover` — serve cached cover from `<db_dir>/covers/` or extract from the first `.cbz` archive
- `GET /api/v1/series/{series_id}/volumes` — list owned volumes for a series
- `PATCH /api/v1/series/{series_id}/volumes/{volume_number}/monitor` — toggle per-volume monitoring
- `POST /api/v1/series/{series_id}/volumes/bulk-monitor` — bulk toggle monitoring for multiple volumes
- `POST /api/v1/series/{series_id}/volumes/bulk-delete` — bulk delete owned volume files from disk and database
- `DELETE /api/v1/series/{series_id}/volumes/{volume_id}` — delete an owned volume file from disk and database
- `POST /api/v1/series/{series_id}/scan` — scan the series folder and record newly discovered volumes
- `GET /api/v1/series/{series_id}/rename/preview` — preview retroactive file renames for a series
- `POST /api/v1/series/{series_id}/rename` — rename owned series files on disk and update database records
- `POST /api/v1/series/{series_id}/search` — search Prowlarr and rank candidates (optional `?volume=N` filter)
- `POST /api/v1/series/{series_id}/grab` — grab a ranked release via Prowlarr
- `POST /api/v1/sync/anilist` — sync wanted manga (`PLANNING` / `CURRENT`) from AniList (`user_id` optional when `GRIMOIRR_ANILIST_TOKEN` is configured)
- `POST /api/v1/export/anilist` — idempotent export of Grimoirr manga to AniList `PLANNING` (skips any existing status or related/alternate edition; supports `dry_run`)
- `POST /api/v1/export/goodreads` — deduplicated Goodreads `to-read` CSV export (checks all shelves via RSS and/or uploaded export CSV, skipping alternate editions)
- `GET /api/v1/system/status` — non-secret integration, storage path, and scheduler health
- `GET /api/v1/system/stats` — aggregate library counts (`series`, `wanted`, `downloading`, `complete`, `owned_volumes`) for dashboards such as Homepage
- `GET /api/v1/system/config` — read live integration URLs, paths, naming rules, and secret presence flags (never raw secrets)
- `PATCH /api/v1/system/config` — update integrations, storage paths, and file naming rules live (persisted in SQLite)
- `POST /api/v1/system/naming/preview` — validate naming templates and return sample rendered filenames and supported tokens
- `GET /api/v1/downloads` — unified live SABnzbd & Transmission queue view (filtered to Grimoirr items by default; optional `?show_all=true`)
- `DELETE /api/v1/downloads/{client}/{item_id}` — remove a download queue/history item
- `GET /api/v1/library/discover` — discover untracked library folders on disk
- `POST /api/v1/library/import` — bulk-register discovered folders and scan owned volumes
- `POST /api/v1/library/scan-all` — rescan all tracked series folders
- `POST /api/v1/library/rename-all` — rename owned files across all tracked series and trigger Komga scan
- `POST /api/v1/komga/scan` — trigger Komga library scan
- `GET /api/v1/series/{series_id}/komga-link` — resolve the browser URL for a series in Komga (uses `GRIMOIRR_KOMGA_EXTERNAL_URL` when set)
- `POST /api/v1/notifications/test` — send a test Telegram notification
- `GET /api/v1/scheduler/status` — inspect background automation job status
- `PATCH /api/v1/scheduler/jobs/{job}` — enable or pause a scheduled job (`import`, `watchdog`, `search`)
- `PATCH /api/v1/scheduler/settings` — toggle auto-removal of completed Transmission torrents after import
- `POST /api/v1/scheduler/run/{job}` — trigger `import`, `watchdog`, or `search` sweep on demand
- `GET /api/v1/history` — list recent imports (supports `?limit=&offset=` and returns `X-Total-Count` header)
- `GET /api/v1/blocklist` — list blocklisted releases (supports `?limit=&offset=` and returns `X-Total-Count` header)
- `POST /api/v1/blocklist` — add a release to the blocklist (idempotent via normalized title)
- `DELETE /api/v1/blocklist/{entry_id}` — remove an entry from the blocklist
- `POST /api/v1/scoring/preview` — parse, reject/accept, and score candidate release titles against a profile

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
| `GRIMOIRR_ANILIST_TOKEN` | AniList OAuth bearer token |
| `GRIMOIRR_GOODREADS_USER_ID` | Optional Goodreads user ID for RSS deduplication during TBR CSV export |
| `GRIMOIRR_GOODREADS_RSS_KEY` | Optional Goodreads RSS key for private shelves |
| `GRIMOIRR_COMICVINE_API_KEY` | ComicVine API key |
| `GRIMOIRR_TELEGRAM_BOT_TOKEN` / `GRIMOIRR_TELEGRAM_CHAT_ID` | Optional Telegram notifications |
| `GRIMOIRR_AUTH_USERNAME` / `GRIMOIRR_AUTH_PASSWORD` | Optional built-in Form Login (signed cookie + Basic Auth fallback) |
| `GRIMOIRR_TRUSTED_PROXIES` | Comma-separated proxy IPs/CIDRs trusted for forwarding headers |
| `GRIMOIRR_SCHEDULER_ENABLED` | Enable background automation loops (default `true`) |
| `GRIMOIRR_IMPORT_POLL_SECONDS` / `GRIMOIRR_IDLE_POLL_SECONDS` / `GRIMOIRR_WATCHDOG_INTERVAL_MINUTES` / `GRIMOIRR_SEARCH_INTERVAL_MINUTES` / `GRIMOIRR_SEARCH_DELAY_SECONDS` | Automation loop intervals, idle backoff (default `3600s`), and search pacing delay |
| `GRIMOIRR_AUTO_REFRESH_METADATA` / `GRIMOIRR_METADATA_REFRESH_DELAY_SECONDS` | Contextual metadata refresh on add/import (default `true`) and pacing delay (default `2.5s`) |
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
