"""PDF backend flow (close-out group 4): download cache (mocked network),
metadata extraction and PDFAsset persistence.

The fixture PDF is generated here, byte by byte — no binary fixture is
checked into the repo and no test hits the network. Real-network validation
against arXiv lives in Documentation/validation-pdf-backend.md.
"""
import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from ingestion.pdf_assets import (
    download_pdf, extract_pdf_metadata, is_valid_pdf, record_pdf_asset,
)
from models import Base, Paper, PDFAsset


def _minimal_pdf(title: str = "Test Paper Title", pages: int = 1) -> bytes:
    """A minimal but structurally legal PDF: catalog -> pages (/Count) ->
    page objects, Info dict with /Title, correct xref offsets, %%EOF."""
    page_objs = []
    kids = " ".join(f"{3 + i} 0 R" for i in range(pages))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>".encode(),
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
    ]
    # One /Page object per page (objects 4..); object 3 above is the first.
    while len(objects) < 3 + pages:
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>")
    info_obj = len(objects) + 1
    objects.append(f"<< /Title ({title}) >>".encode())
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_pos = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R "
            f"/Info {info_obj} 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n").encode()
    return bytes(out)


def _mock_client(handler, **kwargs):
    return httpx.Client(transport=httpx.MockTransport(handler), **kwargs)


# --- metadata extraction on the generated fixture ---

def test_extract_metadata_from_minimal_pdf():
    data = _minimal_pdf(title="Test Paper Title", pages=2)
    assert is_valid_pdf(data)
    meta = extract_pdf_metadata(data)
    assert meta["size_bytes"] == len(data)
    assert meta["page_count"] == 2
    assert meta["title"] == "Test Paper Title"


def test_extract_metadata_empty_title_is_none_not_invented():
    data = _minimal_pdf(title="", pages=1)
    assert extract_pdf_metadata(data)["title"] is None


def test_non_pdf_bytes_are_rejected():
    assert not is_valid_pdf(b"<html>not a pdf</html>")
    assert not is_valid_pdf(b"%PDF-1.4 truncated, no EOF marker")
    with pytest.raises(ValueError, match="not a valid PDF"):
        extract_pdf_metadata(b"hello")


# --- download + cache, network mocked ---

def test_download_caches_and_second_call_does_not_hit_network(tmp_path):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, content=_minimal_pdf(), headers={
            "content-type": "application/pdf",
            "content-length": str(len(_minimal_pdf()))})

    url = "https://arxiv.org/pdf/1706.03762"
    path, from_cache = download_pdf(url, tmp_path, client=_mock_client(handler))
    assert not from_cache and path.exists() and is_valid_pdf(path.read_bytes())
    assert extract_pdf_metadata(path.read_bytes())["page_count"] == 1
    path2, from_cache2 = download_pdf(url, tmp_path, client=_mock_client(handler))
    assert from_cache2 and path2 == path
    assert calls["n"] == 1  # second call served from disk cache


def test_download_rejects_non_pdf_response_and_leaves_no_file(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>Cloudflare challenge</html>",
                              headers={"content-type": "text/html"})

    with pytest.raises(ValueError, match="not a PDF"):
        download_pdf("https://example.org/paper.pdf", tmp_path,
                     client=_mock_client(handler))
    assert list(tmp_path.iterdir()) == []


def test_download_rejects_over_limit_body(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 100,
                              headers={"content-length": "100"})

    with pytest.raises(ValueError, match="over limit"):
        download_pdf("https://example.org/big.pdf", tmp_path, max_bytes=10,
                     client=_mock_client(handler))


# --- PDFAsset row ---

def test_record_pdf_asset_persists_row():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    paper = Paper(title="Attention Is All You Need", arxiv_id="1706.03762")
    session.add(paper)
    session.commit()
    row = record_pdf_asset(session, paper.id,
                           storage_key="abc123.pdf", source="arxiv",
                           size_bytes=2215244)
    assert isinstance(row, PDFAsset)
    assert row.paper_id == paper.id
    assert row.source == "arxiv" and row.size_bytes == 2215244
    assert session.query(PDFAsset).count() == 1
