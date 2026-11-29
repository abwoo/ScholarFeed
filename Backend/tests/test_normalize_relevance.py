from adapters.base import RawItem
from intelligence.classification import classify
from intelligence.relevance import score_paper
from normalization.normalize import normalize

KWS = [{"keyword": "EEG decoding", "cluster": "neuroscience", "weight": 1.0},
       {"keyword": "sleep stage", "cluster": "clinical", "weight": 1.0}]


def test_normalize_cleans_doi_and_authors():
    p = normalize(RawItem(title="  EEG   decoding  ", doi="https://doi.org/10.1000/X",
                          authors=["Jane  Doe", "et al"], journal="Nature"))
    assert p["title"] == "EEG decoding"
    assert p["doi"] == "10.1000/x"
    assert p["authors"] == ["Jane Doe"]


def test_relevance_title_hit_beats_abstract_only():
    s_title, m1 = score_paper("EEG decoding with deep nets", "unrelated text", KWS)
    s_abs, m2 = score_paper("Unrelated title", "we study EEG decoding here", KWS)
    assert s_title > s_abs and "EEG decoding" in m1


def test_classify_clusters():
    # "EEG decoding" is a validation-vertical example (see README §验证路线),
    # not a pre-installed subscription: it only exercises the classifier.
    assert "neuroscience" in classify("EEG decoding for BCI", None)
    assert classify("Quantum dot lasers", None) == []
