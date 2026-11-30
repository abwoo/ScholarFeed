"""OpenAlex API (api.openalex.org). No key for basic use.

WARNING: shared-IP daily quota is unstable — DO NOT use as primary
source. Use only for metadata enrichment (see enrichment/enrich.py) with graceful
degradation when the quota is exhausted.

Rate-limit behaviour (verified 2026-11-30 on this shared IP): anonymous calls
429 immediately. `_get_json` retries 429 with exponential backoff (2/4/8 s,
Retry-After wins) and then raises `RateLimitedError` — a clear, catchable
signal, never a bare crash. `mailto` is only sent when the deployer
configures an `email` (the project has no public contact mailbox, so none
is baked in); a mailto puts the caller in OpenAlex's polite pool.
"""
from __future__ import annotations

import datetime as dt
import urllib.error
import urllib.parse

from adapters.base import (USER_AGENT, HealthResult, RawItem, RateLimitedError,
                           fetch_json_with_backoff)
from adapters.registry import register

BASE = "https://api.openalex.org/works"


def _get_json(url: str) -> dict:
    return fetch_json_with_backoff(url, {"User-Agent": USER_AGENT}, source="openalex")


@register("openalex")
class OpenAlexAdapter:
    source_type = "openalex"

    def __init__(self, source_id: str, email: str = "", **kwargs):
        self.source_id = source_id  # OpenAlex filter, e.g. "search:EEG decoding"
        self.email = email

    def fetch(self, since: dt.datetime | None = None, limit: int = 25) -> list[RawItem]:
        qs = urllib.parse.urlencode({"search": self.source_id, "per-page": limit,
                                     **({"mailto": self.email} if self.email else {})})
        data = _get_json(f"{BASE}?{qs}")
        items = []
        for w in data.get("results", []):
            authors = [a.get("author", {}).get("display_name", "") for a in w.get("authorships", [])]
            items.append(RawItem(
                title=w.get("title", ""), abstract=_reconstruct(w.get("abstract_inverted_index")),
                authors=[a for a in authors if a],
                journal=(w.get("primary_location") or {}).get("source", {}).get("display_name"),
                doi=(w.get("doi") or "").replace("https://doi.org/", "") or None,
                url=w.get("doi") or w.get("id"),
                published=_parse(w.get("publication_date")),
                identifiers={"openalex_id": w.get("id", "")}))
        return items

    def enrich_by_doi(self, doi: str) -> dict:
        """Metadata enrichment for one DOI; returns {} on quota error (never raises)."""
        try:
            return _get_json(f"{BASE}/https://doi.org/{urllib.parse.quote(doi)}")
        except Exception:  # noqa: BLE001 - quota exhaustion is expected
            return {}

    def health_check(self) -> HealthResult:
        try:
            _get_json(f"{BASE}?per-page=1")
            return HealthResult(source_id=self.source_id, ok=True, http_status=200, status="ok")
        except RateLimitedError:
            return HealthResult(source_id=self.source_id, ok=False, http_status=429,
                                status="rate_limited", detail="OpenAlex 限流，请稍后重试")
        except urllib.error.HTTPError as e:
            detail = ("OpenAlex 限流，请稍后重试" if e.code == 429
                      else f"OpenAlex 健康检查失败（HTTP {e.code}）")
            return HealthResult(source_id=self.source_id, ok=False, http_status=e.code,
                                status="rate_limited" if e.code == 429 else "error", detail=detail)
        except Exception:  # noqa: BLE001
            return HealthResult(source_id=self.source_id, ok=False, status="error",
                                detail="网络错误：无法连接 OpenAlex")


def _reconstruct(inv) -> str | None:
    if not inv:
        return None
    words = sorted(((pos, w) for w, poss in inv.items() for pos in poss))
    return " ".join(w for _, w in words)


def _parse(s):
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s).replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None
