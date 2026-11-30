"""PubMed E-utilities: esearch + efetch. No key required for basic use; NCBI asks for
an email + max 3 req/s without a key. RSS variant: NCBI also serves saved-search RSS."""
from __future__ import annotations

import datetime as dt
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from adapters.base import HealthResult, RawItem
from adapters.registry import register

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

_MONTHS = {"jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
           "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
           "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
           "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
           # Seasons (PubDate Month is sometimes a season, not a month).
           "spring": 3, "summer": 6, "fall": 9, "autumn": 9, "winter": 12}


def _parse_month(raw: str | None) -> int | None:
    """Month may be '11', 'Nov', 'November' or a season ('Fall')."""
    if not raw:
        return None
    raw = raw.strip()
    if raw.isdigit():
        m = int(raw)
        return m if 1 <= m <= 12 else None
    return _MONTHS.get(raw.lower())


def _date_from_parts(year, month, day) -> tuple[dt.datetime | None, str | None]:
    """(datetime, precision) with precision in day/month/year. Missing month/day
    default to the 1st and the precision records how coarse the date really is."""
    if not year or not str(year).strip().isdigit():
        return None, None
    y = int(str(year).strip())
    m = _parse_month(month)
    if m is None:
        return dt.datetime(y, 1, 1, tzinfo=dt.timezone.utc), "year"
    if not day or not str(day).strip().isdigit():
        return dt.datetime(y, m, 1, tzinfo=dt.timezone.utc), "month"
    d = int(str(day).strip())
    try:
        return dt.datetime(y, m, d, tzinfo=dt.timezone.utc), "day"
    except ValueError:
        return dt.datetime(y, m, 1, tzinfo=dt.timezone.utc), "month"


def _parse_pub_date(med, pubmed_data) -> tuple[dt.datetime | None, str | None]:
    """Publication date for one efetch article.

    Preference order (first complete date wins):
    1. JournalIssue PubDate with Year+Month+Day (the issue date).
    2. History PubMedPubDate with PubStatus=epub (electronic publication date).
    3. ArticleDate (also electronic publication).
    4. JournalIssue PubDate with only Year+Month, or only Year (precision recorded).
    Returns (published, date_precision); precision is None when no date was found.
    """
    pub_date = med.find("Journal/JournalIssue/PubDate") if med is not None else None
    if pub_date is not None:
        full, prec = _date_from_parts(pub_date.findtext("Year"), pub_date.findtext("Month"),
                                      pub_date.findtext("Day"))
        if prec == "day":
            return full, prec
    if pubmed_data is not None:
        for pd in pubmed_data.findall("History/PubMedPubDate"):
            if (pd.get("PubStatus") or "").lower() == "epub":
                full, prec = _date_from_parts(pd.findtext("Year"), pd.findtext("Month"),
                                              pd.findtext("Day"))
                if full is not None:
                    return full, prec
    article_date = med.find("ArticleDate") if med is not None else None
    if article_date is not None:
        full, prec = _date_from_parts(article_date.findtext("Year"), article_date.findtext("Month"),
                                      article_date.findtext("Day"))
        if full is not None:
            return full, prec
    if pub_date is not None:
        return _date_from_parts(pub_date.findtext("Year"), pub_date.findtext("Month"),
                                pub_date.findtext("Day"))
    return None, None


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "ScholarFeed/0.1 (mailto: unset)"})
    with urllib.request.urlopen(req, timeout=30) as res:
        return res.read()


@register("pubmed")
class PubMedAdapter:
    source_type = "pubmed"

    def __init__(self, source_id: str, email: str = "", **kwargs):
        self.source_id = source_id  # NCBI query term, e.g. "EEG decoding[Title/Abstract]"
        self.email = email

    def fetch(self, since: dt.datetime | None = None, limit: int = 50) -> list[RawItem]:
        term = self.source_id
        if since:
            term += f" AND {since.strftime('%Y/%m/%d')}[dp] : 3000[dp]"
        qs = urllib.parse.urlencode({"db": "pubmed", "term": term, "retmax": limit,
                                     "retmode": "json", "email": self.email})
        import json
        data = json.loads(_get(f"{EUTILS}/esearch.fcgi?{qs}"))
        ids = data.get("esearchresult", {}).get("idlist", [])
        if not ids:
            return []
        qs2 = urllib.parse.urlencode({"db": "pubmed", "id": ",".join(ids),
                                      "retmode": "xml", "email": self.email})
        root = ET.fromstring(_get(f"{EUTILS}/efetch.fcgi?{qs2}"))
        items = []
        for art in root.findall("PubmedArticle"):
            med = art.find("MedlineCitation/Article")
            if med is None:
                continue
            title = "".join(med.findtext("ArticleTitle") or "").strip()
            abstract = " ".join(t.text or "" for t in med.findall("Abstract/AbstractText")).strip() or None
            journal = med.findtext("Journal/Title")
            authors = []
            for a in med.findall("AuthorList/Author"):
                ln, fn = a.findtext("LastName") or "", a.findtext("ForeName") or ""
                if ln:
                    authors.append(f"{fn} {ln}".strip())
            pmid = art.findtext("MedlineCitation/PMID")
            doi = None
            for aid in art.findall("PubmedData/ArticleIdList/ArticleId"):
                if aid.get("IdType") == "doi":
                    doi = aid.text
            published, date_precision = _parse_pub_date(
                med, art.find("PubmedData"))
            extra = {}
            if date_precision:
                extra["date_precision"] = date_precision
            items.append(RawItem(title=title, abstract=abstract, authors=authors, journal=journal,
                                 pmid=pmid, doi=doi, published=published, extra=extra,
                                 url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else None))
        return items

    def health_check(self) -> HealthResult:
        try:
            _get(f"{EUTILS}/einfo.fcgi?db=pubmed")
            return HealthResult(source_id=self.source_id, ok=True, http_status=200, status="ok")
        except Exception:  # noqa: BLE001 - health check must not raise
            return HealthResult(source_id=self.source_id, ok=False, status="error",
                                detail="网络错误：无法连接 PubMed")
