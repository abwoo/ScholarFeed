# NEEDS_AUTH — not connected

These four sources have **no public unauthenticated API that ScholarFeed may use**, so no
adapter is registered for them and nothing here pretends to fetch from them.

| Source | Status | What exists | What is needed |
|---|---|---|---|
| IEEE Xplore | NEEDS_AUTH | IEEE Xplore API exists but requires a personal API key (IEEE API portal) | `IEEE_API_KEY` in env; then implement `ieee.py` against `https://ieeexploreapi.ieee.org/api/v1/search/articles` |
| ScienceDirect / Scopus | NEEDS_AUTH — **unverified, institutional access required** | Elsevier APIs exist (ScienceDirect / Scopus) but require an institutional API key + IP/entitlement | Institution API key (`ELSEVIER_API_KEY`) + entitlement check; Scopus/WoS are explicitly **unverified** per project rules |
| Research Square | NEEDS_AUTH | Public preprint pages exist; no stable public search API documented for programmatic use | Confirm an official API / RSS endpoint before implementing; do not scrape |
| SSRN | NEEDS_AUTH | No public search API; eLibrary access is account/entitlement based | Confirm an official API before implementing; do not scrape |

Rules: never scrape these sites, never bypass a paywall, never hardcode a key.
When a key/entitlement is supplied, implement the adapter in this package, register it in
`adapters/registry.py`, and add a health check + test the same way as the other adapters.
