"""bioRxiv fetch filters by topic before returning items (wiring test:
the filter must actually run inside BioRxivAdapter.fetch, not just exist
as a standalone function)."""
import adapters.biorxiv_medrxiv.biorxiv_adapter as bx

COLLECTION = {
    "collection": [
        {"title": "EEG decoding with deep nets", "abstract": "EEG study.",
         "authors": "A; B", "doi": "10.1101/1", "date": "2026-11-22",
         "category": "neuroscience", "version": "1"},
        {"title": "Multi-Omics Survival Prediction in Breast Cancer",
         "abstract": "Survival model.", "authors": "C", "doi": "10.1101/2",
         "date": "2026-11-22", "category": "cancer biology", "version": "1"},
    ]
}


def test_fetch_filters_with_keywords(monkeypatch):
    monkeypatch.setattr(bx, "_get_json", lambda url: COLLECTION)
    items = bx.BioRxivAdapter("biorxiv").fetch(limit=10, keywords=["EEG"])
    assert [i.title for i in items] == ["EEG decoding with deep nets"]


def test_fetch_without_keywords_returns_everything(monkeypatch):
    monkeypatch.setattr(bx, "_get_json", lambda url: COLLECTION)
    items = bx.BioRxivAdapter("biorxiv").fetch(limit=10)
    assert len(items) == 2
