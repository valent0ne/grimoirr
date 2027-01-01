# AGENTS.md

Project guidelines for AI coding agents working on `grimoirr`.

## Documentation & Planning

- Store all specification/design files in `docs/specs/` and implementation plan files in `docs/plans/` (e.g. `docs/specs/YYYY-MM-DD-<topic>-design.md`, `docs/plans/YYYY-MM-DD-<topic>-plan.md`).
- Keep `README.md` up to date whenever CLI commands, configuration flags, or deployment steps change.
- Keep `DESIGN.md` up to date whenever UI patterns, tokens, cover dimensions, pill/badge rules, or responsive layouts change.
- Keep `.gitignore` updated so virtual environments, build artifacts, `.env`, and SQLite state are never committed.

## Engineering Principles

- **OOP:** Model pipeline stages and domain concepts (`ReleaseParser`, `QualityScorer`, `GrimoirrRepository`, `ProwlarrClient`, `SabnzbdClient`, `TransmissionClient`, `KomgaClient`, `AniListClient`, `ComicVineClient`) as cohesive, single-responsibility classes with clear interfaces.
- **Typed Objects Over Plain Dicts:** Prefer structured objects (`Pydantic` models or `dataclass`es) over untyped `dict`s for domain records, configuration, and API payloads; reserve plain `dict`s for dynamic lookup tables or serialization boundaries.
- **No Magic Strings:** Replace repeated, configuration, or protocol-significant string literals with `Enum`s (`MediaType`, `EditionTier`, `ArchiveFormat`, `ReleaseProtocol`, `UpgradeMode`, `SeriesStatus`, `UpgradeAction`) or named module constants.
- **KISS:** Prefer straightforward, readable implementations over clever abstractions.
- **DRY:** Extract shared helpers instead of duplicating logic across adapters or routes.
- **YAGNI:** Build only what is required for the current spec; do not add speculative features, unused config knobs, or premature plugin systems.

## Cross-Platform & Quality Standards

- Target Python 3.12+ and ensure compatibility across **macOS**, **Linux**, and **Windows** using `pathlib.Path` exclusively for filesystem paths.
- Use `uv run ruff check src tests` and `uv run pytest -v` before claiming completion; keep all tests offline using `httpx.MockTransport` and synthetic test data.

## Git Workflow, Commits & Versioning

- **Branch Workflow (`main` > `develop` > feature branches):**
  - Maintain `main` as the stable release branch and `develop` as the integration branch.
  - Always branch feature/fix branches (e.g., `feat/<topic>`, `fix/<topic>`) off `develop` and merge them back into `develop`.
  - Never merge feature branches directly into `main`; only `develop` merges into `main`.
- **Conventional Commits:** Use Conventional Commits (`feat:`, `fix:`, `refactor:`, `docs:`, `test:`, `chore:`, with optional scope like `feat(scoring): ...`) for all commit messages.
- **No Co-Author Trailers:** Never include co-authoring trailers or messages (such as `Co-Authored-By:`) in commit messages.
- **Semantic Versioning:** Tag releases on `main` using Semantic Versioning (`vMAJOR.MINOR.PATCH`, e.g., `v0.1.0`), aligned with `pyproject.toml` version bumps.
