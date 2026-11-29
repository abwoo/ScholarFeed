"""Adapter registry: maps source_type -> adapter factory. No adapter is silently faked:
sources without a public API raise/warn NEEDS_AUTH instead of pretending to work."""
from __future__ import annotations

from adapters.base import SourceAdapter

_REGISTRY: dict[str, type] = {}


def register(source_type: str):
    def deco(cls):
        _REGISTRY[source_type] = cls
        return cls
    return deco


def get_adapter(source_type: str, source_id: str, **kwargs) -> SourceAdapter:
    cls = _REGISTRY.get(source_type)
    if cls is None:
        raise ValueError(f"no adapter registered for source_type={source_type!r} "
                         f"(NEEDS_AUTH sources are not registered until credentials exist)")
    return cls(source_id=source_id, **kwargs)


def registered_types() -> list[str]:
    return sorted(_REGISTRY)


def _load_all() -> None:
    # Importing registers each adapter. Keep imports explicit so a missing dep fails loudly here.
    import adapters.arxiv.arxiv_adapter  # noqa: F401
    import adapters.biorxiv_medrxiv.biorxiv_adapter  # noqa: F401
    import adapters.crossref.crossref_client  # noqa: F401
    import adapters.email.email_adapter  # noqa: F401
    import adapters.europepmc.europepmc_client  # noqa: F401
    import adapters.openalex.openalex_client  # noqa: F401
    import adapters.osf.osf_client  # noqa: F401
    import adapters.pubmed.pubmed_adapter  # noqa: F401
    import adapters.rss.rss_adapter  # noqa: F401
    import adapters.semantic_scholar.semantic_scholar_client  # noqa: F401
    # ieee_sciencedirect_researchsquare_ssrn: NOT imported — no public unauthenticated
    # interface; see that package's NEEDS_AUTH notes. Register only after auth is supplied.


_load_all()
