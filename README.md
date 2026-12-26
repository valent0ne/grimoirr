# Grimoirr

Volume-first `*arr` automation service for **comics** and **manga**, built to feed readers like Komga with verified collected editions instead of scattered single issues or chapters.

## Goals

- **Volume-first quality scoring:** Prioritizes Omnibuses, Compendiums, Deluxe Hardcovers, TPBs, and official tankōbon `.cbz` volumes over single issues/chapters, with configurable upgrade rules.
- **Metadata & Wanted Sync:**
  - **Manga:** AniList GraphQL (`PLANNING` + `CURRENT`).
  - **Comics:** ComicVine (primary) with custom/manual series fallback.
  - **Library Sync:** Komga API scanner to detect already-owned volumes and skip duplicates.
- **Pluggable Indexers & Clients:** Prowlarr (Usenet + torrents), SABnzbd, Transmission, plus a pluggable DDL provider interface.
- **Self-Healing Queue Watchdog:** Automatically detects failed/incomplete NZBs and stalled zero-seed torrents, blocklists them, and falls back to the next ranked release.
- **Zero-Garbage Importer:** Validates archive magic bytes (`PK\x03\x04`, `Rar!`, `%PDF`), minimum file size, strips junk files, flattens into `<media_root>/{comics,manga}/<Series>/`, fixes ownership, triggers Komga scan, and sends Telegram alerts.
- **Web UI + REST API + CLI:** Single-container FastAPI backend with React/Vite/Tailwind UI and Typer CLI.

## Development

```bash
uv sync --group dev
uv run pytest
uv run ruff check .
```

## License

Licensed under the [GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0).
