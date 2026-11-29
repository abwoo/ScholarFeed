"""MIME parsing: raw email bytes -> ParsedEmail (stdlib email + bs4/html.parser).

- multipart/alternative, multipart/mixed, nested parts: walked recursively.
- text/plain is kept verbatim; text/html is kept raw AND converted to text.
- Attachments are collected as metadata + bytes (callers decide what to do;
  PDFs are NOT parsed here -- that belongs to a future attachment step).
- HTML -> text prefers beautifulsoup4/lxml when installed, otherwise falls
  back to a stdlib html.parser stripper so the engine still works with
  requirements.txt uninstalled.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from html.parser import HTMLParser


@dataclass
class Attachment:
    filename: str = ""
    content_type: str = ""
    size_bytes: int = 0
    payload: bytes = b""


@dataclass
class ParsedEmail:
    message_id: str = ""
    from_addr: str = ""
    from_domain: str = ""
    subject: str = ""
    date: str = ""
    text_body: str = ""
    html_body: str = ""
    attachments: list[Attachment] = field(default_factory=list)
    raw_bytes: bytes = b""

    @property
    def body_text(self) -> str:
        """Best plain-text view: text/plain if present, else HTML->text."""
        if self.text_body.strip():
            return self.text_body
        if self.html_body.strip():
            return html_to_text(self.html_body)
        return ""

    @property
    def has_html(self) -> bool:
        return bool(self.html_body.strip())


class _StdlibHtmlStripper(HTMLParser):
    """Stdlib fallback HTML->text converter (no bs4 needed)."""

    BLOCK_TAGS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "br"}

    def __init__(self) -> None:
        super().__init__()
        self._chunks: list[str] = []
        self._skip = 0  # depth inside script/style/head (content dropped)

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self._skip += 1
            return
        if tag in self.BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head") and self._skip > 0:
            self._skip -= 1

    def handle_data(self, data):
        if self._skip:
            return
        if data.strip():
            self._chunks.append(data)

    def get_text(self) -> str:
        text = "".join(self._chunks)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n\s*\n+", "\n\n", text)
        return text.strip()


def html_to_text(html: str) -> str:
    """Convert HTML to readable plain text.

    Prefers BeautifulSoup (lxml) when available; stdlib fallback otherwise.
    Script/style content is always dropped.
    """
    if not html:
        return ""
    try:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "lxml")
        for tag in soup(["script", "style", "head"]):
            tag.decompose()
        text = soup.get_text(" ")
        return re.sub(r"\s+", " ", text).strip()
    except Exception:
        stripper = _StdlibHtmlStripper()
        stripper.feed(html)
        return stripper.get_text()


def extract_links(html: str) -> list[dict]:
    """Return [{'text': ..., 'href': ...}] for every <a href> in HTML."""
    links: list[dict] = []
    if not html:
        return links
    try:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "lxml")
        for a in soup.find_all("a", href=True):
            links.append({"text": a.get_text(" ", strip=True), "href": a["href"]})
        return links
    except Exception:
        for href, text in re.findall(
            r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
            html, flags=re.IGNORECASE | re.DOTALL,
        ):
            clean = re.sub(r"<[^>]+>", "", text).strip()
            links.append({"text": clean, "href": href})
        return links


def parse_email_bytes(raw: bytes) -> ParsedEmail:
    """Parse raw RFC 822 bytes into a ParsedEmail. Never raises on bad MIME:
    on total failure returns a ParsedEmail carrying the raw bytes as text."""
    parsed = ParsedEmail(raw_bytes=raw)
    try:
        msg: EmailMessage = BytesParser(policy=policy.default).parsebytes(raw)
    except Exception:
        parsed.text_body = raw.decode("utf-8", errors="replace")
        return parsed

    parsed.message_id = str(msg.get("Message-ID", "") or "")
    parsed.from_addr = str(msg.get("From", "") or "")
    parsed.subject = str(msg.get("Subject", "") or "")
    parsed.date = str(msg.get("Date", "") or "")
    m = re.search(r"@([\w.\-]+)", parsed.from_addr)
    parsed.from_domain = m.group(1).lower() if m else ""

    text_parts: list[str] = []
    html_parts: list[str] = []
    for part in msg.walk():
        ctype = (part.get_content_type() or "").lower()
        if ctype == "text/plain" and not part.get_filename():
            try:
                text_parts.append(part.get_content())
            except Exception:
                pass
        elif ctype == "text/html" and not part.get_filename():
            try:
                html_parts.append(part.get_content())
            except Exception:
                pass
        elif part.get_filename():
            try:
                payload = part.get_payload(decode=True) or b""
            except Exception:
                payload = b""
            parsed.attachments.append(
                Attachment(
                    filename=part.get_filename() or "",
                    content_type=ctype,
                    size_bytes=len(payload),
                    payload=payload,
                )
            )
    parsed.text_body = "\n\n".join(p for p in text_parts if p and p.strip())
    parsed.html_body = "\n\n".join(p for p in html_parts if p and p.strip())
    return parsed


def parse_email_file(path: str) -> ParsedEmail:
    """Read a .eml file from disk and parse it (local-test path)."""
    with open(path, "rb") as f:
        return parse_email_bytes(f.read())
