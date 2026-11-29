###############################################################################
# CNKI PARSER -- READ THIS LIMITATION FIRST (DO NOT REMOVE OR SOFTEN)
#
#  CNKI HAS NO PUBLIC API AND NO PUBLIC RSS FEED.
#  Whether CNKI offers any usable subscription/alert email interface for
#  this user is UNVERIFIED and has NOT been tested against a real CNKI
#  email. DO NOT assume CNKI mail can be pulled, subscribed, or fetched.
#
#  What this module does (v1 scope, honest):
#    1. Best-effort parsing of a CNKI subscription email IF the user
#       forwards one -- titles / authors / journal / date from the mail
#       body (HTML table rows or plain-text lines). Anything it cannot
#       parse falls through to the generic parser with the raw text kept.
#    2. Nothing else. No scraping of cnki.net, no login automation, no
#       paywall bypass, no invented DOI (CNKI papers usually have no DOI
#       in the mail; doi stays "" unless the mail itself contains one).
#
#  Until a real CNKI email is tested, the supported path is MANUAL IMPORT:
#  see manual_import.py -- user copies an export/list into CSV or JSON and
#  imports it as PaperDrafts.
#
#  TO VERIFY LATER (needs the user): forward one real CNKI subscription
#  email to the dedicated mailbox, then re-run tests against it and update
#  this header with the verified format + date.
###############################################################################
"""CNKI (中国知网) subscription-mail parser -- best-effort, UNVERIFIED.

See the header comment above: no public API/RSS, subscription interface
availability untested. This parser only reads mail the user forwards.
"""
from __future__ import annotations

import re

from ..mime import ParsedEmail
from ..models import PaperDraft
from . import base

NAME = "cnki"
SOURCE_TYPE = "cnki_alert"

# CNKI subscription interface: UNVERIFIED -- no public API/RSS; needs live test.
CNKI_API_STATUS = "unverified: no public API/RSS; subscription interface availability untested"


def can_handle(email: ParsedEmail) -> bool:
    sender = f"{email.from_addr} {email.from_domain}".lower()
    subject = (email.subject or "").lower()
    body = f"{email.text_body} {email.html_body}"
    return "cnki.net" in sender or "cnki" in subject or "中国知网" in body or "知网" in subject


def _parse_html(email: ParsedEmail) -> list[PaperDraft]:
    soup = base.soup_or_none(email.html_body)
    if soup is None:
        return []
    drafts: list[PaperDraft] = []
    blocks = soup.select(".cnki-result")
    if not blocks:
        # CNKI mails commonly list papers as table rows: title link in
        # the first cell, authors / journal / date in following cells.
        for row in soup.find_all("tr"):
            link = row.find("a", href=re.compile(r"cnki\.net", re.I))
            if link:
                blocks.append(row)
    for block in blocks:
        link = block.find("a", href=True)
        if not link:
            continue
        title = link.get_text(" ", strip=True)
        if len(title) < 3:
            continue
        # Table rows carry structure: [title, authors, journal, date].
        # Use the cells directly instead of mashing them into one string.
        cells = [c.get_text(" ", strip=True) for c in block.find_all("td")]
        if len(cells) >= 2:
            authors = base.clean(cells[1])
            journal = base.clean(cells[2]) if len(cells) > 2 else ""
            pub_date = base.find_date(cells[3]) if len(cells) > 3 else ""
            drafts.append(PaperDraft(
                title=base.clean(title), authors=authors, journal=journal,
                published_date=pub_date, source_type=SOURCE_TYPE,
                source_url=link.get("href", ""),
                raw_ref=block.get_text(" ", strip=True)[:2000],
            ))
            continue
        meta_el = block.select_one(".meta")
        meta = meta_el.get_text(" ", strip=True) if meta_el else ""
        drafts.append(
            base.draft_from_block(
                title=title,
                source_type=SOURCE_TYPE,
                source_url=link.get("href", ""),
                meta=meta,
                raw_ref=block.get_text(" ", strip=True),
            )
        )
    return drafts


def _parse_text(email: ParsedEmail) -> list[PaperDraft]:
    """Plain-text fallback: lines like '标题：xxx 作者：xxx 来源：xxx'."""
    text = email.body_text
    drafts: list[PaperDraft] = []
    for m in re.finditer(r"标题[:：]\s*(.+)", text):
        title = base.clean(m.group(1))
        if len(title) < 3:
            continue
        tail = text[m.end(): m.end() + 500]
        authors_m = re.search(r"作者[:：]\s*(.+)", tail)
        journal_m = re.search(r"(?:来源|期刊|刊名)[:：]\s*(.+)", tail)
        date_m = re.search(r"(?:日期|发表时间|出版日期)[:：]\s*(.+)", tail)
        drafts.append(PaperDraft(
            title=title,
            authors=base.clean(authors_m.group(1)) if authors_m else "",
            journal=base.clean(journal_m.group(1)) if journal_m else "",
            published_date=base.find_date(date_m.group(1)) if date_m else "",
            source_type=SOURCE_TYPE,
            raw_ref=text[m.start(): m.end() + 500][:2000],
        ))
    return drafts


def parse(email: ParsedEmail) -> list[PaperDraft]:
    drafts = _parse_html(email)
    return drafts if drafts else _parse_text(email)
