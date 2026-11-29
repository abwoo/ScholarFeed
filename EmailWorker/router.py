"""Source router: ParsedEmail -> parser name.

Routing signals, in priority order: sender domain, subject keywords,
body markers. Anything unrecognized falls through to "generic", which
preserves the raw email so nothing is silently dropped and a human can
correct it later (see corrections.py).

Two domains are SHARED between sources, so a bare domain match is NOT
enough for them:
- elsevier.com serves BOTH Scopus alerts and Elsevier/ScienceDirect TOC
  mail. Scopus needs "scopus" in the subject/body as corroboration.
- "Table of Contents" is a generic subject used by Springer, Elsevier
  AND Wiley. A TOC subject alone never routes anywhere; it needs a
  publisher signal in the sender domain or body links.

Parser registry lives in parsers/__init__.py; this module only decides
*which* parser name applies, it does not import parser implementations
(the worker does that, so a broken parser cannot break routing).
"""
from __future__ import annotations

from .mime import ParsedEmail


def _in(haystack: str, *needles: str) -> bool:
    hay = haystack.lower()
    return any(n.lower() in hay for n in needles)


def route(email: ParsedEmail) -> str:
    """Return the parser name for this email, or 'generic' if unrecognized."""
    sender = f"{email.from_addr} {email.from_domain}".lower()
    subject = email.subject or ""
    body = f"{email.text_body}\n{email.html_body}"

    # Google Scholar Alert: distinctive sender + subject.
    if "scholaralerts" in sender or _in(subject, "scholar alert", "google scholar"):
        return "scholar"

    # PubMed / NCBI: distinctive sender + subject.
    if "ncbi.nlm.nih.gov" in sender or "nlm.nih.gov" in sender or _in(subject, "pubmed"):
        return "pubmed"

    # CNKI: distinctive sender / subject / body marker.
    if "cnki.net" in sender or _in(subject, "cnki", "知网") or "中国知网" in body:
        return "cnki"

    # Web of Science / Clarivate.
    if ("clarivate.com" in sender or "webofscience.com" in sender
            or _in(subject, "web of science", "wos alert", "citation alert")):
        return "wos"

    # IEEE.
    if "ieee.org" in sender or _in(subject, "ieee") or "ieeexplore.ieee.org" in body:
        return "ieee_alert"

    # TOC mail: subject alone is generic -- require a publisher signal.
    is_toc = _in(subject, "table of contents", "new issue")
    if is_toc or "link.springer.com" in body or "nature.com/articles" in body:
        if "springer.com" in sender or "nature.com" in sender \
                or "link.springer.com" in body or "nature.com/articles" in body:
            return "springer_nature_toc"
        if "elsevier.com" in sender or "sciencedirect.com" in sender \
                or "sciencedirect.com" in body or "linkinghub.elsevier.com" in body:
            return "elsevier_toc"
        if "wiley.com" in sender or "onlinelibrary.wiley.com" in body:
            return "wiley_toc"

    # Wiley (non-TOC alerts also carry Wiley links).
    if "wiley.com" in sender or "onlinelibrary.wiley.com/doi" in body:
        return "wiley_toc"

    # Elsevier TOC without a TOC subject (body links only).
    if ("elsevier.com" in sender or "sciencedirect.com" in sender) and (
            "sciencedirect.com" in body or "linkinghub.elsevier.com" in body):
        return "elsevier_toc"

    # Scopus: scopus.com sender, or a Scopus subject/body marker.
    # NOTE: a bare elsevier.com sender is NOT enough (shared domain).
    if "scopus.com" in sender or _in(subject, "scopus") or _in(body, "scopus alert", "scopus.com"):
        return "scopus"

    # Springer Nature (non-TOC alerts).
    if "springer.com" in sender or "nature.com" in sender:
        return "springer_nature_toc"

    return "generic"


def explain_route(email: ParsedEmail) -> dict:
    """Routing decision + the signals that fired, for debugging/logs."""
    name = route(email)
    return {
        "parser": name,
        "from": email.from_addr,
        "from_domain": email.from_domain,
        "subject": email.subject,
        "recognized": name != "generic",
    }
