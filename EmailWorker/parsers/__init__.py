"""Parser registry: name -> module. The worker looks parsers up here so
adding a new source means adding one file + one line in REGISTRY.
"""
from __future__ import annotations

from . import (
    cnki,
    elsevier_toc,
    generic,
    ieee_alert,
    pubmed,
    scholar,
    scopus,
    springer_nature_toc,
    wiley_toc,
    wos,
)

REGISTRY = {
    "scholar": scholar,
    "pubmed": pubmed,
    "scopus": scopus,
    "wos": wos,
    "cnki": cnki,
    "springer_nature_toc": springer_nature_toc,
    "elsevier_toc": elsevier_toc,
    "wiley_toc": wiley_toc,
    "ieee_alert": ieee_alert,
    "generic": generic,
}

__all__ = ["REGISTRY"]
