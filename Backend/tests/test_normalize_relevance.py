from adapters.base import RawItem
from intelligence.classification import classify
from intelligence.relevance import score_paper
from normalization.normalize import clean_title, normalize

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
    # No built-in clusters: with no clusters argument, even an EEG
    # paper is Uncategorized. Clusters are data supplied by the caller
    # (see test_classification_mechanism.py). "EEG decoding" here is
    # only a validation-vertical example, not a pre-installed default.
    from intelligence.classification import load_example_clusters
    assert classify("EEG decoding for BCI", None) == ["Uncategorized"]
    assert classify("Quantum dot lasers", None) == ["Uncategorized"]
    example = load_example_clusters()
    assert "neuroscience" in classify(
        "EEG decoding for BCI", None, clusters=example)


def test_clean_title_strips_author_suffix():
    # NBER RSS titles carry " -- by Author Name" as feed metadata, not
    # as part of the title; normalisation strips the suffix.
    assert clean_title("Spurious Information in Large Markets -- by Jane Doe") == \
        "Spurious Information in Large Markets"
    assert clean_title("The Effect of Fiscal Rules on Public Debt — by John Smith") == \
        "The Effect of Fiscal Rules on Public Debt"
    assert clean_title("A Title -- by A. B. Smith and C. D. Jones") == "A Title"
    # Not an author suffix: no "by", or nothing after "by" — leave alone.
    assert clean_title("Growth -- by Design") == "Growth -- by Design"
    assert clean_title("A Study -- Part II") == "A Study -- Part II"
    assert clean_title("Plain Title") == "Plain Title"
    # End-to-end through normalize().
    p = normalize(RawItem(title="Some Working Paper -- by Jane Doe"))
    assert p["title"] == "Some Working Paper"
