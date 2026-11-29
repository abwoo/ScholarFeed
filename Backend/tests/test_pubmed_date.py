"""PubMed publication-date parsing (regression: adapter used to leave
`published` empty, so digests could not sort PubMed items by date)."""
import datetime as dt
import json

import adapters.pubmed.pubmed_adapter as pm

ESEARCH = json.dumps({"esearchresult": {"idlist": ["123"]}}).encode()


def _efetch(pubdate_xml: str, history_xml: str = "", article_date_xml: str = "") -> bytes:
    return f"""<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>123</PMID>
<Article><ArticleTitle>EEG decoding</ArticleTitle>
<Abstract><AbstractText>Abstract.</AbstractText></Abstract>
<Journal><JournalIssue><Volume>1</Volume>{pubdate_xml}</JournalIssue>
<Title>Journal of Neural Engineering</Title></Journal>
<AuthorList><Author><LastName>Doe</LastName><ForeName>Jane</ForeName></Author></AuthorList>
{article_date_xml}
</Article></MedlineCitation>
<PubmedData><History>{history_xml}</History>
<ArticleIdList><ArticleId IdType="doi">10.1088/xyz</ArticleId></ArticleIdList>
</PubmedData></PubmedArticle></PubmedArticleSet>""".encode()


def _fetch(monkeypatch, efetch_bytes: bytes):
    calls = {"n": 0}

    def fake_get(url: str) -> bytes:
        calls["n"] += 1
        return ESEARCH if "esearch" in url else efetch_bytes

    monkeypatch.setattr(pm, "_get", fake_get)
    return pm.PubMedAdapter("EEG decoding").fetch(limit=1)


def test_full_pubdate_day_precision(monkeypatch):
    items = _fetch(monkeypatch, _efetch(
        "<PubDate><Year>2026</Year><Month>Nov</Month><Day>24</Day></PubDate>"))
    assert len(items) == 1
    assert items[0].published == dt.datetime(2026, 11, 24, tzinfo=dt.timezone.utc)
    assert items[0].extra["date_precision"] == "day"


def test_year_month_only_is_month_precision(monkeypatch):
    items = _fetch(monkeypatch, _efetch(
        "<PubDate><Year>2026</Year><Month>Mar</Month></PubDate>"))
    assert items[0].published == dt.datetime(2026, 3, 1, tzinfo=dt.timezone.utc)
    assert items[0].extra["date_precision"] == "month"


def test_year_only_is_year_precision(monkeypatch):
    items = _fetch(monkeypatch, _efetch("<PubDate><Year>2026</Year></PubDate>"))
    assert items[0].published == dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
    assert items[0].extra["date_precision"] == "year"


def test_epub_history_used_when_pubdate_incomplete(monkeypatch):
    items = _fetch(monkeypatch, _efetch(
        "<PubDate><Year>2026</Year></PubDate>",
        history_xml='<PubMedPubDate PubStatus="epub"><Year>2026</Year>'
                    '<Month>10</Month><Day>5</Day></PubMedPubDate>'))
    assert items[0].published == dt.datetime(2026, 10, 5, tzinfo=dt.timezone.utc)
    assert items[0].extra["date_precision"] == "day"


def test_season_month_maps_to_first_month_of_season(monkeypatch):
    items = _fetch(monkeypatch, _efetch(
        "<PubDate><Year>2025</Year><Month>Fall</Month></PubDate>"))
    assert items[0].published == dt.datetime(2025, 9, 1, tzinfo=dt.timezone.utc)
    assert items[0].extra["date_precision"] == "month"


def test_no_date_anywhere_leaves_published_empty(monkeypatch):
    items = _fetch(monkeypatch, _efetch(""))
    assert items[0].published is None
    assert "date_precision" not in items[0].extra
