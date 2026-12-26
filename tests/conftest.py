"""Shared pytest fixtures for Grimoirr test suite."""

import pytest


@pytest.fixture(autouse=True)
def _disable_auto_metadata_refresh(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests offline and deterministic by disabling automatic metadata lookups."""
    monkeypatch.setenv("GRIMOIRR_AUTO_REFRESH_METADATA", "false")
