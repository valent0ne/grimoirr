"""Pluggable async adapters for indexers, download clients, metadata, and library APIs."""

from grimoirr.adapters.anilist import AniListClient
from grimoirr.adapters.comicvine import ComicVineClient
from grimoirr.adapters.ddl import DdlProvider
from grimoirr.adapters.komga import KomgaClient
from grimoirr.adapters.prowlarr import ProwlarrClient
from grimoirr.adapters.sabnzbd import SabnzbdClient
from grimoirr.adapters.transmission import TransmissionClient

__all__ = [
    "AniListClient",
    "ComicVineClient",
    "DdlProvider",
    "KomgaClient",
    "ProwlarrClient",
    "SabnzbdClient",
    "TransmissionClient",
]
