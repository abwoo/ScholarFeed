"""Open-access PDF download, cache and metadata — backend part of the PDF flow.

Scope (2026-11-30, close-out group 4): download an explicitly supplied
open-access PDF URL (e.g. ``https://arxiv.org/pdf/<id>``), cache it on disk,
verify it is a real PDF, extract page count / size / embedded title, and
record one :class:`models.PDFAsset` row. On-device offline reading is the
user's side (iOS Reader); this module is the server side only.

Rules, enforced here rather than by convention:
- No paywall circumvention. Callers pass the URL; this module never resolves
  a DOI to a pirate copy, never follows an auth-gated link, and only accepts
  a response whose body is a real PDF (``%PDF-`` magic + ``%%EOF``).
- No new dependencies: download via ``httpx`` (already required), metadata
  parsed with the standard library only — page count is resolved through the
  document catalog's ``/Pages`` reference (nested page trees make a naive
  first-``/Count`` match wrong), title from the ``/Title`` entry, ``None``
  when the file carries no title (arXiv PDFs usually have an empty title;
  the title is then the paper title from the discovery source, never
  invented here).
- Cache is content-addressed by URL (sha256), so a re-download of the same
  URL is a cache hit and never hits the network again.
"""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

import httpx

from models import PDFAsset

DEFAULT_MAX_BYTES = 50 * 1024 * 1024  # 50 MiB: papers are a few MiB; anything bigger is a mistake
DOWNLOAD_TIMEOUT = 60.0

# Total on-disk PDF cache quota (default 500 MiB, env
# SCHOLARFEED_PDF_CACHE_MAX_MB). Oldest files are evicted first (LRU
# by mtime) when a new download pushes the directory over quota.
PDF_CACHE_MAX_MB_ENV_VAR = "SCHOLARFEED_PDF_CACHE_MAX_MB"
DEFAULT_PDF_CACHE_MAX_BYTES = 500 * 1024 * 1024


def pdf_cache_max_bytes() -> int:
    try:
        return max(1, int(os.environ.get(PDF_CACHE_MAX_MB_ENV_VAR, "")
                          or DEFAULT_PDF_CACHE_MAX_BYTES // (1024 * 1024))) * 1024 * 1024
    except ValueError:
        return DEFAULT_PDF_CACHE_MAX_BYTES


def _enforce_pdf_cache_quota(dest_dir: Path, keep: Path | None = None,
                             max_bytes: int | None = None) -> None:
    """Evict oldest cached PDFs until the directory fits the quota.
    ``keep`` (the file just written) is never evicted."""
    limit = max_bytes if max_bytes is not None else pdf_cache_max_bytes()
    files = sorted((p for p in dest_dir.glob("*.pdf") if p.is_file()),
                   key=lambda p: p.stat().st_mtime)
    total = sum(p.stat().st_size for p in files)
    for p in files:
        if total <= limit:
            break
        if keep is not None and p.resolve() == keep.resolve():
            continue
        try:
            size = p.stat().st_size
            p.unlink()
            total -= size
        except OSError:
            continue

_PDF_MAGIC = b"%PDF-"
_EOF_MARKER = b"%%EOF"


def _default_client() -> httpx.Client:
    """httpx client for PDF downloads.

    The proxy is taken explicitly from the environment instead of
    ``trust_env=True``: some sandboxes export a ``no_proxy`` list containing
    bare IPv6 entries (``::1``) that httpx 0.29 cannot parse as URL patterns
    (``InvalidURL: Invalid port: ':1]'``) and that would break every
    download before any request is made. No proxy env means direct access.
    ``trust_env=False`` also drops ``SSL_CERT_FILE``, so the CA bundle is
    passed explicitly as ``verify`` (egress proxies that terminate TLS need
    their CA; without it verification stays on the default bundle).
    """
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    verify = os.environ.get("SSL_CERT_FILE") or True
    return httpx.Client(timeout=DOWNLOAD_TIMEOUT, follow_redirects=True,
                        proxy=proxy, trust_env=False, verify=verify)


def cache_key_for_url(url: str) -> str:
    """Stable cache filename stem for a URL (sha256 hex)."""
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


def is_valid_pdf(data: bytes) -> bool:
    """True only for bytes that look like a complete PDF: magic header + EOF marker."""
    return data.startswith(_PDF_MAGIC) and _EOF_MARKER in data[-8192:]


def _unescape_pdf_string(raw: bytes) -> str:
    """Decode a PDF literal string body (bytes between parens)."""
    out = bytearray()
    i = 0
    while i < len(raw):
        b = raw[i]
        if b == 0x5C and i + 1 < len(raw):  # backslash escape
            nxt = raw[i + 1]
            if nxt in b"nrtbf":
                out.append({ord("n"): 10, ord("r"): 13, ord("t"): 9,
                            ord("b"): 8, ord("f"): 12}[nxt])
                i += 2
            elif nxt in b"()\\":
                out.append(nxt)
                i += 2
            else:  # octal escape \ddd, or line continuation
                m = re.match(rb"[0-7]{1,3}", raw[i + 1:])
                if m:
                    out.append(int(m.group(0), 8) & 0xFF)
                    i += 1 + len(m.group(0))
                else:
                    i += 2
        elif b == 0x0D:  # CR / CRLF inside a literal string is a line break
            out.append(10)
            i += 2 if i + 1 < len(raw) and raw[i + 1] == 0x0A else 1
        else:
            out.append(b)
            i += 1
    text = bytes(out).decode("utf-8", errors="replace")
    # UTF-16BE with BOM (common for non-ASCII titles in PDF metadata).
    if text.startswith("\ufeff"):
        try:
            return bytes(out).decode("utf-16")
        except UnicodeDecodeError:
            return text[1:]
    return text


def _extract_title(data: bytes) -> str | None:
    """Embedded /Title, or None when absent/empty. Never falls back to guessing."""
    m = re.search(rb"/Title\s*\(((?:\\.|[^\\()])*)\)", data)
    if m:
        title = _unescape_pdf_string(m.group(1)).strip()
        return title or None
    m = re.search(rb"/Title\s*<([0-9A-Fa-f\s]+)>", data)
    if m:
        raw = bytes.fromhex(re.sub(rb"\s", b"", m.group(1)).decode("ascii"))
        if raw.startswith(b"\xfe\xff"):
            try:
                title = raw[2:].decode("utf-16-be").strip()
            except UnicodeDecodeError:
                title = ""
        else:
            title = raw.decode("utf-8", errors="replace").strip()
        return title or None
    return None


def _extract_page_count(data: bytes) -> int | None:
    """Page count via trailer -> /Root -> catalog /Pages -> /Count.

    PDFs nest page trees, so the first /Count in the file is usually a
    subtree (e.g. 6), not the document total. Resolve the root chain first;
    fall back to counting /Type /Page objects (leaf pages), which agreed
    with the root count on both arXiv validation samples.
    """
    root_match = re.search(rb"/Root\s+(\d+)\s+\d+\s+R", data)
    if root_match:
        catalog = re.search(
            rb"(?:^|\n)" + re.escape(root_match.group(1)) + rb"\s+\d+\s+obj\b(.*?)\bendobj",
            data, re.S)
        if catalog:
            pages_match = re.search(rb"/Pages\s+(\d+)\s+\d+\s+R", catalog.group(1))
            if pages_match:
                pages = re.search(
                    rb"(?:^|\n)" + re.escape(pages_match.group(1)) + rb"\s+\d+\s+obj\b(.*?)\bendobj",
                    data, re.S)
                if pages:
                    count = re.search(rb"/Count\s+(\d+)", pages.group(1))
                    if count:
                        return int(count.group(1))
    leaf_pages = len(re.findall(rb"/Type\s*/Page[^s]", data))
    return leaf_pages or None


def extract_pdf_metadata(data: bytes) -> dict:
    """Metadata for already-downloaded PDF bytes.

    Returns ``{"size_bytes": int, "page_count": int | None,
    "title": str | None}``. Raises ValueError for non-PDF bytes.
    """
    if not is_valid_pdf(data):
        raise ValueError("not a valid PDF: missing %PDF- header or %%EOF marker")
    return {
        "size_bytes": len(data),
        "page_count": _extract_page_count(data),
        "title": _extract_title(data),
    }


def download_pdf(url: str, dest_dir: str | Path, *, max_bytes: int = DEFAULT_MAX_BYTES,
                 client: httpx.Client | None = None) -> tuple[Path, bool]:
    """Download an open-access PDF to ``dest_dir/<sha256(url)>.pdf``.

    Returns ``(path, from_cache)``. A cached file that still validates is
    returned without touching the network. Raises ValueError for a non-PDF
    response or an over-limit body, httpx.HTTPError for transport failures.
    The caller supplies the URL: only open-access URLs (e.g. arXiv) belong
    here, never a paywalled publisher link.
    """
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{cache_key_for_url(url)}.pdf"
    if dest.exists():
        cached = dest.read_bytes()
        if is_valid_pdf(cached):
            return dest, True
        dest.unlink()  # corrupt/partial cache entry: refetch instead of trusting it

    own_client = client is None
    client = client or _default_client()
    try:
        with client.stream("GET", url) as resp:
            resp.raise_for_status()
            declared = resp.headers.get("content-length")
            if declared is not None and int(declared) > max_bytes:
                raise ValueError(f"PDF at {url} declares {declared} bytes, over limit {max_bytes}")
            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(f"PDF at {url} exceeds limit {max_bytes} bytes")
                chunks.append(chunk)
            data = b"".join(chunks)
    finally:
        if own_client:
            client.close()
    if not is_valid_pdf(data):
        raise ValueError(f"response from {url} is not a PDF "
                         f"(content-type={resp.headers.get('content-type')!r})")
    tmp = dest.with_suffix(".pdf.tmp")
    tmp.write_bytes(data)
    tmp.replace(dest)
    _enforce_pdf_cache_quota(dest_dir, keep=dest)
    return dest, False


def record_pdf_asset(session, paper_id: int, storage_key: str,
                     source: str, size_bytes: int | None) -> PDFAsset:
    """Persist one PDFAsset row for a downloaded PDF. ``source`` names the
    open-access origin (e.g. ``"arxiv"``); ``storage_key`` is the cache
    filename. Upsert on (paper_id, storage_key): re-recording the same
    file updates the row instead of minting a duplicate."""
    row = (session.query(PDFAsset)
           .filter(PDFAsset.paper_id == paper_id,
                   PDFAsset.storage_key == storage_key).first())
    if row is None:
        row = PDFAsset(paper_id=paper_id, storage_key=storage_key,
                       source=source, size_bytes=size_bytes)
        session.add(row)
    else:
        row.source = source
        row.size_bytes = size_bytes
    session.commit()
    session.refresh(row)
    return row
