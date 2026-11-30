"""Backend full-text pipeline (2026-11-30, first-tier capability).

Fetches the real open-access full text of a paper, in priority order,
and caches it. Never invents text: when no open source yields a body,
the result is an explicit ``abstract_only`` status with a Chinese
reason — the caller shows the abstract and says so, instead of
presenting a fabricated "full text".

Priority (first substantial hit wins):
  (a) RSS ``content:encoded`` — the feed entry already carried the body.
      Only reachable when the caller still has the entry (pass
      ``rss_content=`` or a RawItem/dict carrying it); the RSS parser
      stores it in ``RawItem.extra["content_encoded"]``. It is NOT
      persisted on the Paper row, so a later API call cannot use (a)
      unless the fetch was already cached.
  (b) arXiv HTML — ``export.arxiv.org/html/<id>``, arXiv papers only.
      Free, no key. The HTML is kept so figures can be extracted later.
  (c) Europe PMC / PubMed Central — free REST API, no key. Search by
      DOI (or PMID) for a PMCID, then ``fullTextXML``; only when the
      record is marked open access. A non-open-access record is skipped
      with a reason, never forced through a paywall.
  (d) Open PDF — reuse ``ingestion.pdf_assets.download_pdf`` and then
      extract text. ``Backend/requirements.txt`` contains NO PDF text
      extraction library (no pypdf / pdfminer / PyMuPDF), and this
      module deliberately does not add a heavy dependency: the step is
      implemented but dormant — it runs only if such a library is
      present in the environment, and otherwise records a reason and
      moves on to (e).
  (e) Exa contents — the fallback for everything else (including PDFs,
      whose text cannot be extracted locally, see (d)). ONE production
      call site: ``_fetch_via_exa`` below, which calls
      ``plugins.exa.get_contents`` with only the paper's original URL.
      Without an Exa key it raises ``PluginNotConnectedError`` with a
      Chinese reason pointing at 设置 → 插件 → Exa; the API maps that
      to HTTP 502. Exa is never called when an earlier source already
      succeeded, and never called when ``allow_exa=False``.

Cache (``models.FullTextCache``): one row per paper, keyed by paper id.
A fresh row (default TTL 7 days, env ``SCHOLARFEED_FULLTEXT_TTL_DAYS``)
is returned without touching the network. Only successful fetches are
cached; ``abstract_only`` outcomes are not stored. A stale row is
ignored and overwritten by the next successful fetch.

All network access goes through ``httpx`` with a 20 s timeout per
request (Exa keeps its own 30 s timeout inside ``plugins.exa``).
Tests pass a MockTransport client in, or monkeypatch
``_default_client``; no test ever hits the real network.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import os
import re
import time
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin
import xml.etree.ElementTree as ET

import httpx
from sqlalchemy.orm import Session

from models import FullTextCache, Paper
from plugins.errors import PluginError, PluginNotConnectedError

ARXIV_HTML_BASE = "https://export.arxiv.org/html/"
EUROPEPMC_SEARCH_BASE = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
EUROPEPMC_REST_BASE = "https://www.ebi.ac.uk/europepmc/webservices/rest"
FETCH_TIMEOUT = 20.0
DEFAULT_CACHE_TTL_DAYS = 7
CACHE_TTL_ENV_VAR = "SCHOLARFEED_FULLTEXT_TTL_DAYS"

# A fetched body shorter than this is not a full text (error page,
# abstract-only page, empty Exa result) — treat as a miss, not a hit.
_MIN_BODY_CHARS = 200
_MIN_RSS_CHARS = 100

# Cache write cap: text / html longer than this are truncated (text)
# or dropped (html) before insert, so one huge paper cannot bloat
# the full_text_cache table.
_MAX_CACHE_CHARS = 2 * 1024 * 1024

EXA_SETUP_HINT = ("请到 设置 → 插件 → Exa 接入你的 API Key"
                  "（在 dashboard.exa.ai/api-keys 创建，免费额度可用）。")

ABSTRACT_ONLY_REASON = "未能从开放来源获取全文（可能为付费墙），仅显示摘要"


class FullTextUnavailable(Exception):
    """One fetch step (or the whole pipeline) found no usable full text.
    The message is a Chinese reason for the API / UI, never a stack trace."""


@dataclass
class FullTextResult:
    """Outcome of one fetch. ``status`` is ``"full_text"`` or
    ``"abstract_only"``; ``text`` is None in the latter case — callers
    must not substitute the abstract and call it full text."""
    paper_id: int | None
    status: str  # full_text | abstract_only
    source: str | None  # rss_content | arxiv_html | europe_pmc | pdf | exa | None
    text: str | None
    html: str | None = None  # source HTML when the fetch had one (figures)
    html_url: str | None = None  # URL the HTML was fetched from (figure URL base)
    figures: list[dict] = field(default_factory=list)
    reason: str = ""
    fetched_at: dt.datetime | None = None
    from_cache: bool = False

    @property
    def has_full_text(self) -> bool:
        return self.status == "full_text" and bool(self.text and self.text.strip())


# ---------------------------------------------------------------------------
# Cache TTL
# ---------------------------------------------------------------------------

def default_ttl_days() -> int:
    """Cache TTL in days: env SCHOLARFEED_FULLTEXT_TTL_DAYS, else 7."""
    try:
        return max(1, int(os.environ.get(CACHE_TTL_ENV_VAR, "") or DEFAULT_CACHE_TTL_DAYS))
    except ValueError:
        return DEFAULT_CACHE_TTL_DAYS


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _as_aware(value: dt.datetime | None) -> dt.datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=dt.timezone.utc)


# ---------------------------------------------------------------------------
# HTTP client (same proxy/CA reasoning as ingestion/pdf_assets.py)
# ---------------------------------------------------------------------------

def _default_client() -> httpx.Client:
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    verify = os.environ.get("SSL_CERT_FILE") or True
    return httpx.Client(timeout=FETCH_TIMEOUT, follow_redirects=True,
                        proxy=proxy, trust_env=False, verify=verify)


# ---------------------------------------------------------------------------
# HTML -> text and figures (standard library only: html.parser)
# ---------------------------------------------------------------------------

class _TextExtractor(HTMLParser):
    """Collect visible text, skipping script/style/nav boilerplate."""

    _SKIP = {"script", "style", "noscript", "svg"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip_depth += 1
        elif tag in ("p", "div", "section", "h1", "h2", "h3", "h4", "li", "br"):
            self._chunks.append("\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip_depth:
            self._skip_depth -= 1
        elif tag in ("p", "div", "section", "h1", "h2", "h3", "h4", "li"):
            self._chunks.append("\n")

    def handle_data(self, data):
        if not self._skip_depth:
            self._chunks.append(data)

    def text(self) -> str:
        raw = "".join(self._chunks)
        raw = re.sub(r"[ \t\r]+", " ", raw)
        raw = re.sub(r"\n\s*\n+", "\n\n", raw)
        return raw.strip()


def html_to_text(html_str: str) -> str:
    """Visible text of an HTML document, whitespace-collapsed."""
    parser = _TextExtractor()
    parser.feed(html_str or "")
    parser.close()
    return parser.text()


class _FigureExtractor(HTMLParser):
    """Collect <img> / <figure> / <table> in document order.

    Shared by the full-text pipeline and GET /papers/{id}/figures, so
    both surfaces report the same figures. Relative URLs are resolved
    against ``base_url``. A <table> has no image URL, so its ``url``
    is None; its caption comes from <caption>."""

    def __init__(self, base_url: str = ""):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.figures: list[dict] = []
        self._in_figure = False
        self._figure_caption: list[str] = []
        self._in_figcaption = False
        self._in_table = False
        self._table_caption: list[str] = []
        self._in_table_caption = False
        self._pending_img: dict | None = None

    def handle_starttag(self, tag, attrs):
        attrs_d = dict(attrs)
        if tag == "figure":
            self._in_figure = True
            self._figure_caption = []
        elif tag == "figcaption":
            self._in_figcaption = True
        elif tag == "table":
            self._in_table = True
            self._table_caption = []
        elif tag == "caption" and self._in_table:
            self._in_table_caption = True
        elif tag == "img":
            src = (attrs_d.get("src") or "").strip()
            if not src or src.startswith("data:"):
                return
            url = urljoin(self.base_url, src) if self.base_url else src
            img = {"type": "image",
                   "caption": (attrs_d.get("alt") or "").strip(),
                   "url": url}
            if self._in_figure:
                # Inside <figure>: hold it until </figure> so the
                # figcaption (which comes after the img) can replace alt.
                self._pending_img = img
            else:
                # <img> is a void element: HTMLParser never calls
                # handle_endtag for it, so a standalone image must be
                # recorded here, in document order.
                self.figures.append(img)

    def handle_endtag(self, tag):
        if tag == "figcaption":
            self._in_figcaption = False
        elif tag == "figure":
            if self._pending_img is not None:
                caption = " ".join(self._figure_caption).strip()
                if caption:
                    self._pending_img["caption"] = caption
                self.figures.append(self._pending_img)
                self._pending_img = None
            self._in_figure = False
        elif tag == "caption":
            self._in_table_caption = False
        elif tag == "table":
            caption = " ".join(self._table_caption).strip()
            self.figures.append({"type": "table", "caption": caption, "url": None})
            self._in_table = False

    def handle_data(self, data):
        text = data.strip()
        if not text:
            return
        if self._in_figcaption:
            self._figure_caption.append(text)
        elif self._in_table_caption:
            self._table_caption.append(text)


def extract_figures(html_str: str | None, base_url: str = "") -> list[dict]:
    """Figures/tables of a full-text HTML document.

    Returns ``[{type: "image" | "table", caption: str, url: str | None}]``
    in document order. Only HTML sources yield figures: a PDF's images
    cannot be listed from its text, and an Exa text result carries no
    HTML — those cases return ``[]`` and the caller says so."""
    if not html_str:
        return []
    parser = _FigureExtractor(base_url or "")
    parser.feed(html_str)
    parser.close()
    if parser._pending_img is not None:  # <img> with no closing tag seen
        parser.figures.append(parser._pending_img)
        parser._pending_img = None
    # De-duplicate identical image URLs, keeping document order.
    seen: set[str] = set()
    out: list[dict] = []
    for fig in parser.figures:
        key = fig["url"] or f"table:{fig['caption']}"
        if key in seen:
            continue
        seen.add(key)
        out.append(fig)
    return out


# ---------------------------------------------------------------------------
# Paper fields, from whatever shape the caller has
# ---------------------------------------------------------------------------

def _paper_fields(paper_like, rss_content: str | None = None) -> dict:
    """Normalise Paper ORM / dict / RawItem to one field dict.

    ``rss_content`` (explicit argument) wins; otherwise look for
    ``content_encoded`` / ``full_content`` / ``rss_content`` on the
    object itself (RawItem.extra, or a dict key)."""
    f: dict = {"paper_id": None, "arxiv_id": None, "doi": None, "pmid": None,
               "pmcid": None, "url": None, "pdf_url": None, "rss_content": rss_content}
    if paper_like is None:
        return f
    if isinstance(paper_like, dict):
        f.update({k: paper_like.get(k) for k in
                  ("arxiv_id", "doi", "pmid", "pmcid", "url", "pdf_url")})
        f["paper_id"] = paper_like.get("paper_id") or paper_like.get("db_id")
        if f["rss_content"] is None:
            f["rss_content"] = (paper_like.get("rss_content")
                                or paper_like.get("content_encoded")
                                or paper_like.get("full_content"))
        return f
    # ORM Paper or RawItem: attribute access.
    for k in ("arxiv_id", "doi", "pmid", "url", "pdf_url"):
        f[k] = getattr(paper_like, k, None)
    f["paper_id"] = getattr(paper_like, "id", None)
    if isinstance(paper_like, Paper):
        try:
            for ident in (paper_like.identifiers or []):
                if getattr(ident, "scheme", None) == "pmcid":
                    f["pmcid"] = ident.value
        except Exception:  # detached instance / lazy load unavailable
            pass
    extra = getattr(paper_like, "extra", None) or {}
    if isinstance(extra, dict):
        if f["pmcid"] is None:
            f["pmcid"] = extra.get("pmcid")
        if f["rss_content"] is None:
            f["rss_content"] = (extra.get("content_encoded")
                                or extra.get("full_content")
                                or extra.get("rss_content"))
        identifiers = extra.get("identifiers")
        if isinstance(identifiers, dict) and f["pmcid"] is None:
            f["pmcid"] = identifiers.get("pmcid")
    if f["rss_content"] is None:
        f["rss_content"] = getattr(paper_like, "rss_content", None)
    return f


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------

def get_cached_full_text(session: Session, paper_id: int,
                         ttl_days: int | None = None) -> FullTextResult | None:
    """Fresh cached full text, or None (no row / stale row). Never raises
    for a missing row; a stale row is left in place and overwritten by
    the next successful fetch."""
    row = session.query(FullTextCache).filter(
        FullTextCache.paper_id == paper_id).first()
    if row is None:
        return None
    ttl = ttl_days if ttl_days is not None else default_ttl_days()
    fetched = _as_aware(row.fetched_at)
    if fetched is None or (_now() - fetched) > dt.timedelta(days=ttl):
        return None
    figures = list(row.figures or [])
    return FullTextResult(paper_id=paper_id, status="full_text",
                          source=row.source, text=row.text, html=row.html,
                          figures=figures, fetched_at=fetched, from_cache=True)


def prune_expired_full_text_cache(session: Session,
                                  ttl_days: int | None = None) -> int:
    """Delete cache rows older than the TTL. Returns how many rows were
    removed. Called opportunistically on every cache write (see
    :func:`save_full_text_cache`) and by the daily digest task, so
    expired rows do not accumulate forever."""
    ttl = ttl_days if ttl_days is not None else default_ttl_days()
    cutoff = _now() - dt.timedelta(days=ttl)
    deleted = (session.query(FullTextCache)
               .filter(FullTextCache.fetched_at < cutoff)
               .delete(synchronize_session=False))
    session.commit()
    return deleted


def save_full_text_cache(session: Session, paper_id: int,
                         result: FullTextResult) -> FullTextCache:
    """Upsert one cache row from a successful fetch. Only callers with
    ``status == "full_text"`` should call this. Text is truncated to
    2 MB and over-long HTML is dropped (not cached) before insert."""
    text = result.text or ""
    if len(text) > _MAX_CACHE_CHARS:
        text = text[:_MAX_CACHE_CHARS]
    html = result.html
    if html is not None and len(html) > _MAX_CACHE_CHARS:
        html = None
    row = session.query(FullTextCache).filter(
        FullTextCache.paper_id == paper_id).first()
    now = _now()
    if row is None:
        row = FullTextCache(paper_id=paper_id, source=result.source or "unknown",
                            text=text, html=html,
                            figures=result.figures or [], fetched_at=now)
        session.add(row)
    else:
        row.source = result.source or row.source
        row.text = text
        row.html = html
        row.figures = result.figures or []
        row.fetched_at = now
    session.commit()
    session.refresh(row)
    try:
        prune_expired_full_text_cache(session)
    except Exception:
        pass
    return row


# ---------------------------------------------------------------------------
# Fetch steps (b)–(e)
# ---------------------------------------------------------------------------

def _fetch_arxiv_html(client: httpx.Client, arxiv_id: str) -> FullTextResult:
    """(b) arXiv HTML. Raises FullTextUnavailable with a Chinese reason
    on 404 / paywall-ish status / too-short body."""
    arxiv_id = (arxiv_id or "").strip()
    url = f"{ARXIV_HTML_BASE}{arxiv_id}"
    try:
        resp = client.get(url, headers={"Accept": "text/html"})
    except httpx.HTTPError as e:
        raise FullTextUnavailable("arXiv HTML 获取失败：网络错误，请稍后重试") from e
    if resp.status_code == 404:
        raise FullTextUnavailable("arXiv 未提供该论文的 HTML 全文（404）")
    if resp.status_code in (401, 403):
        raise FullTextUnavailable(f"arXiv HTML 被拒绝访问（HTTP {resp.status_code}），可能为付费墙")
    if resp.status_code >= 400:
        raise FullTextUnavailable(f"arXiv HTML 获取失败（HTTP {resp.status_code}）")
    html_str = resp.text or ""
    text = html_to_text(html_str)
    if len(text) < _MIN_BODY_CHARS:
        raise FullTextUnavailable("arXiv HTML 正文过短，未能提取到有效全文")
    return FullTextResult(paper_id=None, status="full_text", source="arxiv_html",
                          text=text, html=html_str, html_url=url,
                          figures=extract_figures(html_str, base_url=url),
                          fetched_at=_now())


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _jats_body_text(xml_bytes: bytes) -> str:
    """Body text of a Europe PMC fullTextXML (JATS): section titles +
    paragraph text, in document order."""
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        raise FullTextUnavailable("Europe PMC 全文 XML 解析失败") from e
    body = None
    for el in root.iter():
        if _local(el.tag) == "body":
            body = el
            break
    if body is None:
        raise FullTextUnavailable("Europe PMC 全文缺少正文部分")
    parts: list[str] = []
    for el in body.iter():
        if _local(el.tag) in ("title", "p"):
            text = "".join(el.itertext()).strip()
            if text:
                parts.append(text)
    text = "\n\n".join(parts).strip()
    if len(text) < _MIN_BODY_CHARS:
        raise FullTextUnavailable("Europe PMC 全文正文过短，未能提取到有效全文")
    return text


def _fetch_europe_pmc(client: httpx.Client, *, doi: str | None,
                      pmid: str | None, pmcid: str | None) -> FullTextResult:
    """(c) Europe PMC full text. ``pmcid`` skips the search step; without
    it, search by DOI (else PMID) and only proceed when the record is
    marked open access — a non-OA record is a miss, not a paywall to
    work around."""
    pmcid = (pmcid or "").strip()
    if not pmcid:
        query = f'DOI:"{doi}"' if doi else (f"EXT_ID:{pmid}" if pmid else "")
        if not query:
            raise FullTextUnavailable("Europe PMC：无 DOI/PMID 可检索")
        try:
            resp = client.get(EUROPEPMC_SEARCH_BASE,
                              params={"query": query, "format": "json",
                                      "resultType": "core", "pageSize": 1})
        except httpx.HTTPError as e:
            raise FullTextUnavailable("Europe PMC 检索失败：网络错误，请稍后重试") from e
        if resp.status_code in (401, 403):
            raise FullTextUnavailable(f"Europe PMC 检索被拒绝（HTTP {resp.status_code}）")
        if resp.status_code >= 400:
            raise FullTextUnavailable(f"Europe PMC 检索失败（HTTP {resp.status_code}）")
        try:
            results = resp.json().get("resultList", {}).get("result", [])
        except ValueError as e:
            raise FullTextUnavailable("Europe PMC 检索返回内容不是合法 JSON") from e
        if not results:
            raise FullTextUnavailable("Europe PMC 未收录该论文")
        first = results[0]
        pmcid = (first.get("pmcid") or "").strip()
        if not pmcid:
            raise FullTextUnavailable("Europe PMC 该论文无开放全文版本（无 PMCID）")
        if str(first.get("isOpenAccess", "")).upper() != "Y":
            raise FullTextUnavailable("Europe PMC 标注该论文为非开放获取，无法获取全文")
    url = f"{EUROPEPMC_REST_BASE}/PMC{pmcid[3:] if pmcid.startswith('PMC') else pmcid}/fullTextXML"
    try:
        resp = client.get(url, headers={"Accept": "application/xml, text/xml"})
    except httpx.HTTPError as e:
        raise FullTextUnavailable("Europe PMC 全文获取失败：网络错误，请稍后重试") from e
    if resp.status_code == 404:
        raise FullTextUnavailable("Europe PMC 未提供该论文的全文 XML（404）")
    if resp.status_code in (401, 403):
        raise FullTextUnavailable(f"Europe PMC 全文被拒绝访问（HTTP {resp.status_code}），可能为付费墙")
    if resp.status_code >= 400:
        raise FullTextUnavailable(f"Europe PMC 全文获取失败（HTTP {resp.status_code}）")
    text = _jats_body_text(resp.content)
    return FullTextResult(paper_id=None, status="full_text", source="europe_pmc",
                          text=text, html=None, figures=[], fetched_at=_now())


def _pdf_text_library() -> str | None:
    """Name of an installed PDF text-extraction library, or None.

    requirements.txt ships none of these on purpose (no heavy new
    dependency for one step): with none installed, step (d) is skipped
    and the pipeline falls through to the Exa fallback (e)."""
    for name in ("pypdf", "pdfminer"):
        if importlib.util.find_spec(name) is not None:
            return name
    return None


def _fetch_open_pdf(client: httpx.Client, pdf_url: str,
                    dest_dir: str | None = None) -> FullTextResult:
    """(d) Open PDF: download via pdf_assets, then extract text — only
    when a PDF text library is installed. Raises FullTextUnavailable
    otherwise (with the reason), so the caller can fall through to Exa.
    ``dest_dir`` is a test hook; production callers leave it unset and
    a temporary directory is used."""
    lib = _pdf_text_library()
    if lib is None:
        raise FullTextUnavailable(
            "PDF 正文提取：当前环境未安装 PDF 提文字库（requirements 未含 "
            "pypdf/pdfminer），跳过本地 PDF 提文字，改走 Exa 兜底")
    import tempfile
    from ingestion.pdf_assets import download_pdf

    workdir = dest_dir
    tmp = None
    if workdir is None:
        tmp = tempfile.TemporaryDirectory()
        workdir = tmp.name
    try:
        path, _from_cache = download_pdf(pdf_url, workdir, client=client)
        text = ""
        if lib == "pypdf":
            from pypdf import PdfReader
            reader = PdfReader(str(path))
            text = "\n".join((page.extract_text() or "") for page in reader.pages)
        else:
            from pdfminer.high_level import extract_text as _pdfminer_text
            text = _pdfminer_text(str(path)) or ""
    except FullTextUnavailable:
        raise
    except Exception as e:  # download / parse failure: a miss, not a crash
        raise FullTextUnavailable(f"开放 PDF 获取失败：{e}") from e
    finally:
        if tmp is not None:
            tmp.cleanup()
    text = re.sub(r"[ \t]+", " ", text or "").strip()
    if len(text) < _MIN_BODY_CHARS:
        raise FullTextUnavailable("开放 PDF 未能提取到有效正文")
    return FullTextResult(paper_id=None, status="full_text", source="pdf",
                          text=text, html=None, figures=[], fetched_at=_now())


def _fetch_via_exa(url: str, api_key: str | None = None) -> FullTextResult:
    """(e) Exa contents fallback — the ONLY production call site of the
    Exa plugin from the full-text pipeline. Only the paper's original
    URL is passed. No key → PluginNotConnectedError propagates (the
    API maps it to HTTP 502 with the setup hint); an Exa-side failure
    becomes FullTextUnavailable."""
    from plugins import exa

    try:
        data = exa.get_contents([url], api_key=api_key)
    except PluginNotConnectedError as e:
        raise PluginNotConnectedError(
            str(e) + " " + EXA_SETUP_HINT) from e
    except PluginError as e:
        raise FullTextUnavailable(f"Exa 抓取失败：{e}") from e
    results = (data or {}).get("results") or []
    for item in results:
        text = ((item or {}).get("text") or "").strip()
        if len(text) >= _MIN_BODY_CHARS:
            return FullTextResult(paper_id=None, status="full_text", source="exa",
                                  text=text, html=None, figures=[],
                                  fetched_at=_now())
    raise FullTextUnavailable("Exa 未返回该论文的有效正文")


# ---------------------------------------------------------------------------
# Pipeline entry point
# ---------------------------------------------------------------------------

def fetch_full_text(paper_like, *, rss_content: str | None = None,
                    allow_exa: bool = True, force: bool = False,
                    client: httpx.Client | None = None,
                    api_key: str | None = None,
                    session: Session | None = None,
                    ttl_days: int | None = None) -> FullTextResult:
    """Fetch a paper's full text by priority (a) → (e).

    ``session`` enables the cache: a fresh cached row is returned
    without network access (unless ``force=True``), and a successful
    fetch is stored. Without a session there is no caching.
    Raises ``PluginNotConnectedError`` only when the pipeline reaches
    the Exa step and no key is configured — every other miss returns
    an ``abstract_only`` result with a Chinese reason, never invented
    text."""
    f = _paper_fields(paper_like, rss_content=rss_content)
    paper_id = f["paper_id"]
    ttl = ttl_days if ttl_days is not None else default_ttl_days()

    if session is not None and paper_id is not None and not force:
        cached = get_cached_full_text(session, paper_id, ttl_days=ttl)
        if cached is not None:
            return cached

    reasons: list[str] = []
    own_client = client is None
    client = client or _default_client()
    try:
        # (a) RSS content:encoded — already in hand, no network.
        rss = (f["rss_content"] or "").strip() if f["rss_content"] else ""
        if rss:
            text = html_to_text(rss)
            if len(text) >= _MIN_RSS_CHARS:
                result = FullTextResult(
                    paper_id=paper_id, status="full_text", source="rss_content",
                    text=text, html=rss, html_url=f["url"] or "",
                    figures=extract_figures(rss, base_url=f["url"] or ""),
                    fetched_at=_now())
                return _finish(session, paper_id, result)
            reasons.append("RSS 自带全文过短，未能作为正文使用")
        # (b) arXiv HTML — one retry on a transient failure (network
        # error / 5xx); a 404 or too-short body is final, not retried.
        if f["arxiv_id"]:
            try:
                result = _fetch_with_one_retry(
                    lambda: _fetch_arxiv_html(client, f["arxiv_id"]))
                result.paper_id = paper_id
                return _finish(session, paper_id, result)
            except FullTextUnavailable as e:
                reasons.append(str(e))
        # (c) Europe PMC — same single retry.
        if f["doi"] or f["pmid"] or f["pmcid"]:
            try:
                result = _fetch_with_one_retry(
                    lambda: _fetch_europe_pmc(client, doi=f["doi"],
                                              pmid=f["pmid"],
                                              pmcid=f["pmcid"]))
                result.paper_id = paper_id
                return _finish(session, paper_id, result)
            except FullTextUnavailable as e:
                reasons.append(str(e))
        # (d) Open PDF (dormant without a PDF text library — see _fetch_open_pdf).
        if f["pdf_url"]:
            try:
                result = _fetch_open_pdf(client, f["pdf_url"])
                result.paper_id = paper_id
                return _finish(session, paper_id, result)
            except FullTextUnavailable as e:
                reasons.append(str(e))
        # (e) Exa contents fallback — only the original URL is passed.
        if allow_exa:
            url = f["url"] or f["pdf_url"]
            if url:
                result = _fetch_via_exa(url, api_key=api_key)  # may raise PluginNotConnectedError
                result.paper_id = paper_id
                return _finish(session, paper_id, result)
            reasons.append("Exa 兜底：该论文无原文链接可抓取")
        else:
            reasons.append("Exa 兜底已关闭（allow_exa=false）")
    finally:
        if own_client:
            client.close()

    reason = "；".join(reasons) if reasons else ABSTRACT_ONLY_REASON
    if reasons:
        # The per-step reasons explain why; the closing sentence states
        # the outcome in plain terms so a client never has to infer it.
        reason += "；仅显示摘要"
    return FullTextResult(paper_id=paper_id, status="abstract_only", source=None,
                          text=None, html=None, figures=[], reason=reason,
                          fetched_at=_now())


def _is_transient_fulltext_failure(exc: FullTextUnavailable) -> bool:
    """Retryable fetch failures: network errors and 5xx statuses.
    404s, paywalls and too-short bodies are final."""
    msg = str(exc)
    if "网络错误" in msg:
        return True
    import re as _re
    return bool(_re.search(r"HTTP 5\d\d", msg))


def _fetch_with_one_retry(fetch) -> FullTextResult:
    """Run one fetch step, retrying once on a transient failure."""
    try:
        return fetch()
    except FullTextUnavailable as e:
        if not _is_transient_fulltext_failure(e):
            raise
        time.sleep(1.0)
        return fetch()


def _finish(session: Session | None, paper_id: int | None,
            result: FullTextResult) -> FullTextResult:
    """Store a successful fetch in the cache (when a session + paper id
    are available) and mark the result's cache state."""
    if session is not None and paper_id is not None:
        save_full_text_cache(session, paper_id, result)
        result.from_cache = False
    return result
