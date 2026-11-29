"""THIN PLACEHOLDER ONLY — email parsing is implemented in EmailWorker/ (team C's work).

This module defines the interface the Backend exposes to EmailWorker so parsed
alert emails (journal TOC alerts, Google Scholar-style alerts, publisher newsletters)
can be handed over as RawItems. No MIME parsing, no IMAP, no provider login lives here.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from adapters.base import HealthResult, RawItem
from adapters.registry import register


@dataclass
class EmailAdapterProtocol:
    """Contract EmailWorker implements. Backend only consumes RawItems through it.

    Methods (implemented by EmailWorker, not here):
      - parse_message(raw_mime: bytes) -> list[RawItem]   (extract papers from one email)
      - list_unread(...) -> list[str]                      (message ids awaiting parse)
    """
    source_id: str = "email"

    def parse_message(self, raw_mime: bytes) -> list[RawItem]:
        raise NotImplementedError(
            "Email parsing is implemented in EmailWorker/ — see adapters/email/README.md")

    def list_unread(self) -> list[str]:
        raise NotImplementedError(
            "Email listing is implemented in EmailWorker/ — see adapters/email/README.md")


@register("email")
class EmailAdapterPlaceholder:
    """Registered so the registry knows the type exists; every call defers to EmailWorker."""
    source_type = "email"

    def __init__(self, source_id: str = "email", **kwargs):
        self.source_id = source_id

    def fetch(self, since: dt.datetime | None = None, limit: int = 50) -> list[RawItem]:
        raise NotImplementedError(
            "Email ingestion is owned by EmailWorker/; Backend consumes its parsed RawItems "
            "via EmailAdapterProtocol. No email fetching happens in Backend.")

    def health_check(self) -> HealthResult:
        return HealthResult(source_id=self.source_id, ok=True, status="ok",
                            detail="placeholder only; parsing lives in EmailWorker/")
