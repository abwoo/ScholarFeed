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
            items.append(RawItem(title=title, abstract=abstract, authors=authors, journal=journal,
                                 pmid=pmid, doi=doi,
                                 url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else None))
        return items

    def health_check(self) -> HealthResult:
        try:
            _get(f"{EUTILS}/einfo.fcgi?db=pubmed")
            return HealthResult(source_id=self.source_id, ok=True, http_status=200, status="ok")
        except Exception as e:  # noqa: BLE001 - health check must not raise
            return HealthResult(source_id=self.source_id, ok=False, status="error", detail=str(e))
