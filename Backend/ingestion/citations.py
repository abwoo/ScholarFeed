"""Citation chain: references (who this paper cited) and cited-by
(who cited this paper) — 2026-11-30, second-tier capability, A group.

Free public sources only, no key anywhere:

- Crossref ``/works/{doi}`` — the ``reference`` list on the work
  record. Free, no key. Gives DOI / title / authors / year per
  reference when the publisher deposited them.
- OpenAlex ``/works`` — ``referenced_works`` (OpenAlex ids of the
  references) and ``cited_by_api_url`` (works citing this one).
  Free, no key. Referenced ids are resolved in batches through the
  ``filter=openalex:id1|id2...`` endpoint so one paper costs a
  handful of requests, not one per reference.

Honesty rules (same as the full-text pipeline):
- Nothing is ever invented: a reference without a title stays
  title-less (``title`` None) and is still listed with whatever
  fields the source actually gave — the UI shows "标题未知" for it.
- When a source fails (OpenAlex 429 on the shared IP is the known
  one), the result is ``status="source_unavailable"`` with a Chinese
  reason — never an empty list pretending "no citations", never a
  fabricated list.
- A paper with no DOI and no OpenAlex id cannot be looked up at all:
  ``status="not_verified"`` with a Chinese reason ("未核实").
- Only successful fetches are cached (in-memory TTL cache, 7 days
  by default, env ``SCHOLARFEED_CITATIONS_TTL_DAYS``); failures are
  never cached, so a later retry can succeed.

OpenAlex 429 handling: exponential back-off (2s, 4s, 8s, ...,
``Retry-After`` wins when present), total wait capped at 60 s.
Crossref gets the same treatment — it is polite to retry rather
than fail a whole chain on one 429. ``sleep_fn`` is injectable so
tests run instantly (they pass a recorder instead of time.sleep).

All network access goes through ``httpx`` with a 20 s timeout per
request. Tests pass a MockTransport client in; no test ever hits
the real network.
"""
from __future__ import annotations

import datetime as dt
import os
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from urllib.parse import quote, urlencode

import httpx

from adapters.base import backoff_delay

CROSSREF_BASE = "https://api.crossref.org/works"
OPENALEX_BASE = "https://api.openalex.org/works"
FETCH_TIMEOUT = 20.0
DEFAULT_CACHE_TTL_DAYS = 7
CACHE_TTL_ENV_VAR = "SCHOLARFEED_CITATIONS_TTL_DAYS"

# Back-off: 2s, 4s, 8s, 16s, 32s — total wait never exceeds 60 s.
# The delay itself lives in adapters/base.py (single source of truth
# for the Retry-After 60 s cap); _backoff_seconds below just delegates.
_MAX_TOTAL_WAIT_SECONDS = 60.0
_MAX_ATTEMPTS = 5

USER_AGENT = ("ScholarFeed/0.1 (academic feed reader; "
              "mailto: scholarfeed@example.invalid)")

NO_IDENTIFIER_REASON = "该论文没有 DOI，无法从 Crossref / OpenAlex 查引用链（未核实）"


@dataclass
class Citation:
    """One cited / citing work. Only fields the source actually gave
    are set — ``title`` / ``year`` / ``doi`` may all be None."""
    title: str | None = None
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    doi: str | None = None
    url: str | None = None
    source: str = ""  # "crossref" | "openalex"

    def to_dict(self) -> dict:
        return {"title": self.title, "authors": list(self.authors),
                "year": self.year, "doi": self.doi, "url": self.url,
                "source": self.source}


@dataclass
class CitationResult:
    """Outcome of one direction. ``status`` is ``"ok"``,
    ``"source_unavailable"`` or ``"not_verified"``; ``items`` is []
    unless status is "ok". ``reason`` is a Chinese explanation when
    status is not "ok" ("" when ok)."""
    status: str
    items: list[Citation] = field(default_factory=list)
    reason: str = ""
    source: str = ""  # which upstream answered: crossref | openalex | ""
    from_cache: bool = False

    def to_dict(self) -> dict:
        return {"status": self.status,
                "items": [c.to_dict() for c in self.items],
                "reason": self.reason, "source": self.source,
                "from_cache": self.from_cache}


# ---------------------------------------------------------------------------
# Cache (in-memory TTL, same convention as the full-text cache: only
# successes are stored, TTL 7 days by default)
# ---------------------------------------------------------------------------

# Bounded LRU cache: at most _CACHE_MAXSIZE entries; the least
# recently used entry is evicted first. Expired entries are dropped
# opportunistically on put (see _cache_put).
_CACHE_MAXSIZE = 512
_cache: OrderedDict[tuple[str, str], tuple[dt.datetime, CitationResult]] = OrderedDict()


def default_ttl_days() -> int:
    try:
        return max(1, int(os.environ.get(CACHE_TTL_ENV_VAR, "")
                          or DEFAULT_CACHE_TTL_DAYS))
    except ValueError:
        return DEFAULT_CACHE_TTL_DAYS


def _cache_key(doi: str | None, openalex_id: str | None,
               direction: str) -> str:
    # DOI and OpenAlex id are both lowercased: "W123" and "w123" are
    # the same work and must hit the same cache entry.
    return (doi or "").strip().lower() or (openalex_id or "").strip().lower()


def _cache_get(key: str, direction: str) -> CitationResult | None:
    row = _cache.get((key, direction))
    if row is None:
        return None
    fetched_at, result = row
    if (dt.datetime.now(dt.timezone.utc) - fetched_at) > dt.timedelta(
            days=default_ttl_days()):
        del _cache[(key, direction)]
        return None
    _cache.move_to_end((key, direction))
    result.from_cache = True
    return result


def _cache_put(key: str, direction: str, result: CitationResult) -> None:
    now = dt.datetime.now(dt.timezone.utc)
    ttl = dt.timedelta(days=default_ttl_days())
    # Opportunistic sweep of cold (expired) entries, then LRU eviction
    # of the oldest entries until the cache fits its bound.
    for k in [k for k, (fetched_at, _) in _cache.items()
              if now - fetched_at > ttl]:
        del _cache[k]
    _cache[(key, direction)] = (now, result)
    _cache.move_to_end((key, direction))
    while len(_cache) > _CACHE_MAXSIZE:
        _cache.popitem(last=False)


def clear_cache() -> None:
    """Test hook: drop every cached citation result."""
    _cache.clear()


# ---------------------------------------------------------------------------
# HTTP client + back-off
# ---------------------------------------------------------------------------

def _default_client() -> httpx.Client:
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    verify = os.environ.get("SSL_CERT_FILE") or True
    return httpx.Client(timeout=FETCH_TIMEOUT, follow_redirects=True,
                        proxy=proxy, trust_env=False, verify=verify)


def _backoff_seconds(attempt: int, retry_after: str | None) -> float:
    """Delay before retry ``attempt`` (0-based). Retry-After wins when
    it parses; otherwise 2s, 4s, 8s, ... — delegated to
    ``adapters.base.backoff_delay`` so the 60 s Retry-After cap lives
    in exactly one place (arXiv / Crossref / OpenAlex share it)."""
    return backoff_delay(attempt, retry_after)


def _get_json(client: httpx.Client, url: str, *,
              sleep_fn=time.sleep) -> dict:
    """GET a JSON endpoint with exponential back-off on 429.

    Returns the parsed JSON. Raises ``httpx.HTTPStatusError`` for
    non-retryable failures; on 429 it retries until the 60 s
    total-wait cap, then raises ``RateLimitedError`` with a Chinese
    message. 5xx responses and transport errors are retried too
    (at most 3 times, 2/4/8 s) — a single dropped connection or a
    transient upstream 500 must not fail the whole citation chain."""
    waited = 0.0
    transient_retries = 0
    last_exc: Exception | None = None
    for attempt in range(_MAX_ATTEMPTS):
        try:
            resp = client.get(url, headers={"User-Agent": USER_AGENT,
                                            "Accept": "application/json"})
        except httpx.HTTPError as e:
            last_exc = e
            if transient_retries < 3:
                sleep_fn(2.0 * (2 ** transient_retries))
                transient_retries += 1
                continue
            raise
        if resp.status_code >= 500:
            last_exc = httpx.HTTPStatusError(
                f"上游返回 HTTP {resp.status_code}", request=resp.request,
                response=resp)
            if transient_retries < 3:
                sleep_fn(2.0 * (2 ** transient_retries))
                transient_retries += 1
                continue
            resp.raise_for_status()
        if resp.status_code == 429:
            delay = _backoff_seconds(
                attempt, resp.headers.get("Retry-After"))
            last_exc = RateLimitedError(
                "请求过于频繁（HTTP 429），对方限流。")
            if waited + delay > _MAX_TOTAL_WAIT_SECONDS or \
                    attempt == _MAX_ATTEMPTS - 1:
                raise last_exc
            waited += delay
            sleep_fn(delay)
            continue
        if resp.status_code == 404:
            raise NotFoundError(f"对方未收录该记录（HTTP 404）：{url}")
        try:
            resp.raise_for_status()
        except httpx.HTTPStatusError as e:
            raise
        try:
            data = resp.json()
        except ValueError as e:
            raise BadResponseError("对方返回的内容不是合法 JSON") from e
        if not isinstance(data, dict):
            raise BadResponseError("对方返回的内容不是合法 JSON 对象")
        return data
    assert last_exc is not None
    raise last_exc


class RateLimitedError(Exception):
    """Upstream rate-limited us (HTTP 429) even after back-off."""


class NotFoundError(Exception):
    """Upstream has no record for this identifier (HTTP 404)."""


class BadResponseError(Exception):
    """Upstream returned something unusable (non-JSON / wrong shape)."""


# ---------------------------------------------------------------------------
# Normalisation — Crossref / OpenAlex shapes -> Citation
# ---------------------------------------------------------------------------

def _crossref_author_name(author: dict) -> str:
    given = (author.get("given") or "").strip()
    family = (author.get("family") or "").strip()
    return " ".join(p for p in (given, family) if p)


def _crossref_reference_to_citation(ref: dict) -> Citation:
    """One Crossref ``message.reference`` entry -> Citation.

    Crossref references are uneven: some carry only ``unstructured``
    text, some a DOI + title + authors + year. Every field is taken
    only when present — nothing is guessed from the unstructured
    string (parsing it would invent authors/years)."""
    doi = (ref.get("DOI") or "").strip() or None
    title = (ref.get("article-title") or "").strip() or None
    authors = [_crossref_author_name(a) for a in (ref.get("author") or [])
               if isinstance(a, dict)]
    authors = [a for a in authors if a]
    year = ref.get("year")
    if not isinstance(year, int):
        try:
            year = int(year) if year is not None else None
        except (TypeError, ValueError):
            year = None
    url = f"https://doi.org/{doi}" if doi else None
    return Citation(title=title, authors=authors, year=year, doi=doi,
                    url=url, source="crossref")


def _openalex_authors(work: dict) -> list[str]:
    out = []
    for a in (work.get("authorships") or []):
        if isinstance(a, dict):
            name = ((a.get("author") or {}).get("display_name") or "").strip()
            if name:
                out.append(name)
    return out


def _openalex_work_to_citation(work: dict) -> Citation:
    doi = (work.get("doi") or "").replace("https://doi.org/", "").strip() or None
    year = work.get("publication_year")
    if not isinstance(year, int):
        try:
            year = int(year) if year is not None else None
        except (TypeError, ValueError):
            year = None
    return Citation(
        title=(work.get("title") or "").strip() or None,
        authors=_openalex_authors(work), year=year, doi=doi,
        url=work.get("doi") or work.get("id") or None,
        source="openalex")


# ---------------------------------------------------------------------------
# OpenAlex helpers
# ---------------------------------------------------------------------------

_OPENALEX_SELECT = "id,title,doi,publication_year,authorships"


def _openalex_work(client: httpx.Client, *, doi: str | None,
                   openalex_id: str | None, sleep_fn) -> dict:
    """Fetch one OpenAlex work record (with referenced_works and
    cited_by_api_url). DOI first, OpenAlex id as fallback."""
    if doi:
        url = (f"{OPENALEX_BASE}/https://doi.org/{quote(doi)}?"
               + urlencode({"select": _OPENALEX_SELECT
                            + ",referenced_works,cited_by_api_url"}))
    else:
        ident = (openalex_id or "").strip()
        if ident.startswith("https://openalex.org/"):
            ident = ident.rsplit("/", 1)[-1]
        url = (f"{OPENALEX_BASE}/{quote(ident)}?"
               + urlencode({"select": _OPENALEX_SELECT
                            + ",referenced_works,cited_by_api_url"}))
    return _get_json(client, url, sleep_fn=sleep_fn)


def _openalex_resolve_ids(client: httpx.Client, ids: list[str],
                          *, sleep_fn) -> list[Citation]:
    """Resolve OpenAlex work ids to Citations, in batches of 50
    (the ``filter=openalex:id1|id2...`` form). A failed batch is a
    miss for those ids, never invented rows."""
    out: list[Citation] = []
    for start in range(0, len(ids), 50):
        batch = ids[start:start + 50]
        url = (f"{OPENALEX_BASE}?"
               + urlencode({"filter": "openalex:" + "|".join(batch),
                            "per-page": len(batch),
                            "select": _OPENALEX_SELECT}))
        data = _get_json(client, url, sleep_fn=sleep_fn)
        for work in (data.get("results") or []):
            if isinstance(work, dict):
                out.append(_openalex_work_to_citation(work))
    return out


def _openalex_cited_by(client: httpx.Client, cited_by_url: str,
                       *, sleep_fn) -> list[Citation]:
    """Works citing this one, via the work's own cited_by_api_url
    (first page, up to 50). The URL already carries its filter, so
    only select/per-page are appended."""
    sep = "&" if "?" in cited_by_url else "?"
    url = (f"{cited_by_url}{sep}"
           + urlencode({"per-page": 50, "select": _OPENALEX_SELECT}))
    data = _get_json(client, url, sleep_fn=sleep_fn)
    return [_openalex_work_to_citation(w)
            for w in (data.get("results") or [])
            if isinstance(w, dict)]


# ---------------------------------------------------------------------------
# Public fetchers
# ---------------------------------------------------------------------------

def _unavailable(reason: str, source: str = "") -> CitationResult:
    return CitationResult(status="source_unavailable", items=[],
                          reason=reason, source=source)


def fetch_references(*, doi: str | None, openalex_id: str | None = None,
                     client: httpx.Client | None = None,
                     sleep_fn=time.sleep) -> CitationResult:
    """This paper's references (who it cited).

    Crossref first (its reference list is the most complete when the
    publisher deposited it); OpenAlex ``referenced_works`` as the
    fallback when Crossref has no usable reference list. A paper with
    neither a DOI nor an OpenAlex id is ``not_verified``."""
    doi = (doi or "").strip() or None
    openalex_id = (openalex_id or "").strip() or None
    if not doi and not openalex_id:
        return CitationResult(status="not_verified", items=[],
                              reason=NO_IDENTIFIER_REASON)
    key = _cache_key(doi, openalex_id, "references")
    cached = _cache_get(key, "references")
    if cached is not None:
        return cached

    own_client = client is None
    client = client or _default_client()
    try:
        result = _fetch_references_uncached(client, doi, openalex_id,
                                            sleep_fn=sleep_fn)
    finally:
        if own_client:
            client.close()
    if result.status == "ok":
        _cache_put(key, "references", result)
    return result


def _fetch_references_uncached(client: httpx.Client, doi: str | None,
                               openalex_id: str | None,
                               *, sleep_fn) -> CitationResult:
    # (a) Crossref reference list.
    if doi:
        try:
            data = _get_json(client, f"{CROSSREF_BASE}/{quote(doi)}",
                             sleep_fn=sleep_fn)
            refs = ((data.get("message") or {}).get("reference") or [])
            items = [_crossref_reference_to_citation(r)
                     for r in refs if isinstance(r, dict)]
            # A reference list with at least one entry that carries a
            # title or DOI is usable; a bare unstructured-only list
            # (no titles, no DOIs) says nothing verifiable, so fall
            # through to OpenAlex instead of returning it as-is.
            if any(c.title or c.doi for c in items):
                return CitationResult(status="ok", items=items,
                                      source="crossref")
        except NotFoundError:
            pass  # Crossref has no such DOI — try OpenAlex.
        except RateLimitedError:
            return _unavailable(
                "Crossref 限流（HTTP 429）：共享 IP 请求过于频繁，"
                "请稍后重试。引用链暂不可用，未编造任何引用。",
                source="crossref")
        except (httpx.HTTPError, BadResponseError) as e:
            return _unavailable(
                f"Crossref 查询失败：{e}。引用链暂不可用，未编造任何引用。",
                source="crossref")
    # (b) OpenAlex referenced_works.
    try:
        work = _openalex_work(client, doi=doi, openalex_id=openalex_id,
                              sleep_fn=sleep_fn)
    except NotFoundError:
        return CitationResult(
            status="not_verified", items=[],
            reason="Crossref 与 OpenAlex 均未收录该论文，无法确认引用链（未核实）。")
    except RateLimitedError:
        return _unavailable(
            "OpenAlex 限流（HTTP 429）：共享 IP 额度已用完，"
            "请稍后重试。引用链暂不可用，未编造任何引用。",
            source="openalex")
    except (httpx.HTTPError, BadResponseError) as e:
        return _unavailable(
            f"OpenAlex 查询失败：{e}。引用链暂不可用，未编造任何引用。",
            source="openalex")
    ids = [w for w in (work.get("referenced_works") or [])
           if isinstance(w, str) and w]
    if not ids:
        return CitationResult(status="ok", items=[], source="openalex")
    try:
        items = _openalex_resolve_ids(client, ids, sleep_fn=sleep_fn)
    except RateLimitedError:
        return _unavailable(
            "OpenAlex 限流（HTTP 429）：共享 IP 额度已用完，"
            "请稍后重试。引用链暂不可用，未编造任何引用。",
            source="openalex")
    except (httpx.HTTPError, BadResponseError) as e:
        return _unavailable(
            f"OpenAlex 查询失败：{e}。引用链暂不可用，未编造任何引用。",
            source="openalex")
    return CitationResult(status="ok", items=items, source="openalex")


def fetch_cited_by(*, doi: str | None, openalex_id: str | None = None,
                   client: httpx.Client | None = None,
                   sleep_fn=time.sleep) -> CitationResult:
    """Who cited this paper (OpenAlex ``cited_by_api_url``).

    Crossref has no cited-by endpoint for free, so this direction is
    OpenAlex-only. A paper with neither a DOI nor an OpenAlex id is
    ``not_verified``."""
    doi = (doi or "").strip() or None
    openalex_id = (openalex_id or "").strip() or None
    if not doi and not openalex_id:
        return CitationResult(status="not_verified", items=[],
                              reason=NO_IDENTIFIER_REASON)
    key = _cache_key(doi, openalex_id, "cited_by")
    cached = _cache_get(key, "cited_by")
    if cached is not None:
        return cached

    own_client = client is None
    client = client or _default_client()
    try:
        result = _fetch_cited_by_uncached(client, doi, openalex_id,
                                          sleep_fn=sleep_fn)
    finally:
        if own_client:
            client.close()
    if result.status == "ok":
        _cache_put(key, "cited_by", result)
    return result


def _fetch_cited_by_uncached(client: httpx.Client, doi: str | None,
                             openalex_id: str | None,
                             *, sleep_fn) -> CitationResult:
    try:
        work = _openalex_work(client, doi=doi, openalex_id=openalex_id,
                              sleep_fn=sleep_fn)
    except NotFoundError:
        return CitationResult(
            status="not_verified", items=[],
            reason="OpenAlex 未收录该论文，无法确认被引情况（未核实）。")
    except RateLimitedError:
        return _unavailable(
            "OpenAlex 限流（HTTP 429）：共享 IP 额度已用完，"
            "请稍后重试。被引列表暂不可用，未编造任何引用。",
            source="openalex")
    except (httpx.HTTPError, BadResponseError) as e:
        return _unavailable(
            f"OpenAlex 查询失败：{e}。被引列表暂不可用，未编造任何引用。",
            source="openalex")
    cited_by_url = (work.get("cited_by_api_url") or "").strip()
    if not cited_by_url:
        return CitationResult(status="ok", items=[], source="openalex")
    try:
        items = _openalex_cited_by(client, cited_by_url, sleep_fn=sleep_fn)
    except RateLimitedError:
        return _unavailable(
            "OpenAlex 限流（HTTP 429）：共享 IP 额度已用完，"
            "请稍后重试。被引列表暂不可用，未编造任何引用。",
            source="openalex")
    except (httpx.HTTPError, BadResponseError) as e:
        return _unavailable(
            f"OpenAlex 查询失败：{e}。被引列表暂不可用，未编造任何引用。",
            source="openalex")
    return CitationResult(status="ok", items=items, source="openalex")
