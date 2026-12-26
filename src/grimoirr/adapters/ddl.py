"""Pluggable DDL provider protocol (no hardcoded sites in public repo)."""

from pathlib import Path
from typing import Protocol

from grimoirr.models import ReleaseCandidate


class DdlProvider(Protocol):
    """Interface for user-supplied direct-download comic or manga providers."""

    name: str

    async def search(self, query: str) -> list[ReleaseCandidate]:
        """Search the provider and return candidate releases."""
        ...

    async def download(self, candidate: ReleaseCandidate, dest_dir: Path) -> list[Path]:
        """Download candidate archives into dest_dir and return local paths."""
        ...
