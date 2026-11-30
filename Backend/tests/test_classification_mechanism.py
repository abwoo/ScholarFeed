"""Classification mechanism tests — mechanism only, never a discipline.

These tests must pass for *any* discipline, including disciplines that
do not exist yet. They therefore never assert that a particular
built-in cluster exists: the factory default cluster list is empty.
Every cluster used here is supplied as data inside the test (or loaded
from example_clusters.json, which is explicitly example data, not a
default). Paper titles below are synthetic / paraphrased examples,
not copies of the private validation pools.
"""
from intelligence.classification import (
    UNCATEGORIZED,
    classify,
    classify_paper,
    clusters_from_research_interests,
    disciplines_for_source,
    load_discipline_map,
    load_example_clusters,
)


# --- Layer 0: no built-in clusters ---------------------------------------

def test_no_built_in_clusters():
    # Even textbook EEG / AI / econ titles are Uncategorized with no
    # clusters supplied: there is nothing hard-coded to match them.
    assert classify("EEG decoding for brain-computer interfaces", None) == [UNCATEGORIZED]
    assert classify("Neural network training for scientific discovery", None) == [UNCATEGORIZED]
    assert classify("Causal inference for treatment effects", None) == [UNCATEGORIZED]
    assert classify("Quantum dot lasers", None) == [UNCATEGORIZED]


def test_example_clusters_are_not_defaults():
    # example_clusters.json loads fine, but classify() never uses it
    # unless the caller explicitly passes it in.
    example = load_example_clusters()
    assert example, "example file must contain example definitions"
    assert classify("EEG decoding for brain-computer interfaces", None) == [UNCATEGORIZED]
    assert "neuroscience" in classify(
        "EEG decoding for brain-computer interfaces", None, clusters=example)


# --- Layer 1: a new discipline is data only -------------------------------

def test_new_discipline_is_data_only():
    # A discipline that appears nowhere in the codebase — fictional
    # "marine archaeology" — classifies correctly from data alone.
    # If this test passes, adding a real discipline needs no code change.
    clusters = [{"name": "marine_archaeology",
                 "keywords": ["shipwreck survey", "underwater archaeology"]}]
    assert classify("Shipwreck survey in the Aegean Sea", None,
                    clusters=clusters) == ["marine_archaeology"]
    assert classify("Underwater archaeology of Roman harbours", None,
                    clusters=clusters) == ["marine_archaeology"]
    assert classify("Causal inference for treatment effects", None,
                    clusters=clusters) == [UNCATEGORIZED]


def test_econ_and_math_are_data_only():
    # Economics + mathematics, supplied as data (the example file's
    # econ/math entries), classify without any code knowing about them.
    example = load_example_clusters()
    assert "economics" in classify(
        "Causal inference for treatment effects in randomised trials",
        None, clusters=example)
    assert "mathematics" in classify(
        "Stochastic optimization for optimal transport problems",
        None, clusters=example)
    # A paper matching neither is Uncategorized, not forced anywhere.
    assert classify("Shipwreck survey in the Aegean Sea", None,
                    clusters=example) == [UNCATEGORIZED]


def test_clusters_from_research_interests():
    # Layer 1's real storage: ResearchInterest rows grouped by cluster.
    rows = [
        {"keyword": "causal inference", "cluster": "economics"},
        {"keyword": "mechanism design", "cluster": "economics"},
        {"keyword": "causal inference", "cluster": "economics"},  # duplicate: dropped
        {"keyword": "optimal transport", "cluster": "mathematics"},
        {"keyword": "orphan keyword", "cluster": ""},  # no cluster: skipped
    ]
    clusters = clusters_from_research_interests(rows)
    assert [c.name for c in clusters] == ["economics", "mathematics"]
    assert "economics" in classify(
        "Mechanism design and causal inference", None, clusters=clusters)


# --- Layer 3: word boundaries + longest-phrase-wins ------------------------

def test_longest_phrase_wins_over_single_word():
    # The econ/math false positive, reproduced in miniature: a cluster
    # defining the bare word "neural" must NOT claim "neural network"
    # when another cluster defines the full phrase "neural network".
    clusters = [
        {"name": "neuroscience", "keywords": ["neural"]},
        {"name": "artificial_intelligence", "keywords": ["neural network"]},
    ]
    assert classify("Neural network training for image classification",
                    None, clusters=clusters) == ["artificial_intelligence"]


def test_phrase_must_match_in_full():
    # "cognitive decline" is a phrase; "cognitive bias" does not contain it.
    clusters = [{"name": "clinical_example",
                 "keywords": ["cognitive decline"]}]
    assert classify("Cognitive decline in ageing cohorts", None,
                    clusters=clusters) == ["clinical_example"]
    assert classify("Cognitive bias in decision making", None,
                    clusters=clusters) == [UNCATEGORIZED]
    # "quantum cognition" contains the word "cognition", but no cluster
    # here defines it, so it is Uncategorized — not neuroscience.
    assert classify("Quantum cognition and decision theory", None,
                    clusters=clusters) == [UNCATEGORIZED]


def test_plural_forms_match():
    # General plural rule, not a discipline list: a phrase keyword
    # matches its regular plural form too.
    clusters = [{"name": "artificial_intelligence",
                 "keywords": ["neural network", "foundation model"]}]
    assert "artificial_intelligence" in classify(
        "Training neural networks for image classification", None,
        clusters=clusters)
    assert "artificial_intelligence" in classify(
        "A survey of EEG foundation models", None, clusters=clusters)


def test_irregular_plurals_match_both_directions():
    # Irregular plurals come from the data file irregular_plurals.json,
    # not from code: a singular keyword matches plural text and a
    # plural keyword matches singular text.
    clusters = [{"name": "mathematics", "keywords": ["random matrix"]}]
    assert "mathematics" in classify(
        "Random matrices and their spectra", None, clusters=clusters)
    assert "mathematics" in classify(
        "A random matrix approach to spectra", None, clusters=clusters)
    clusters_plural = [{"name": "mathematics", "keywords": ["random matrices"]}]
    assert "mathematics" in classify(
        "A random matrix approach to spectra", None, clusters=clusters_plural)
    assert "mathematics" in classify(
        "Random matrices and their spectra", None, clusters=clusters_plural)


def test_irregular_plurals_cover_listed_pairs():
    # Every pair actually written into irregular_plurals.json must work
    # in both directions; pairs not in the file are out of scope here.
    from intelligence.classification import load_irregular_plurals
    table = load_irregular_plurals()
    assert table["matrix"] == "matrices"
    assert table["analysis"] == "analyses"
    assert table["datum"] == "data"
    cases = [
        ("hypothesis", "hypotheses"),
        ("criterion", "criteria"),
        ("phenomenon", "phenomena"),
        ("thesis", "theses"),
        ("index", "indices"),
        ("appendix", "appendices"),
        ("nucleus", "nuclei"),
        ("vertex", "vertices"),
        ("axis", "axes"),
        ("basis", "bases"),
        ("crisis", "crises"),
        ("diagnosis", "diagnoses"),
    ]
    for singular, plural in cases:
        assert table[singular] == plural, singular
        clusters = [{"name": "test_cluster", "keywords": [singular]}]
        assert "test_cluster" in classify(
            f"A study of {plural} in the sample", None, clusters=clusters), singular
        assert "test_cluster" in classify(
            f"A study of the {singular} in the sample", None, clusters=clusters), singular
        clusters_plural = [{"name": "test_cluster", "keywords": [plural]}]
        assert "test_cluster" in classify(
            f"A study of the {singular} in the sample", None,
            clusters=clusters_plural), plural


def test_irregular_plural_still_needs_word_boundaries():
    # "matrices" must not match inside a longer token.
    clusters = [{"name": "mathematics", "keywords": ["matrix"]}]
    assert classify("Pseudomatrices in disguise", None,
                    clusters=clusters) == [UNCATEGORIZED]


def test_word_boundary_not_substring():
    clusters = [{"name": "neuroscience_example", "keywords": ["eeg"]}]
    assert "neuroscience_example" in classify("EEG decoding study", None,
                                              clusters=clusters)
    assert classify("Cheeg study of nothing in particular", None,
                    clusters=clusters) == [UNCATEGORIZED]
    assert classify("A beeg problem in statistics", None,
                    clusters=clusters) == [UNCATEGORIZED]


# --- Layer 2: source discipline labels (data file, never guessing) --------

def test_discipline_map_is_data():
    mapping = load_discipline_map()
    assert mapping["econ.EM"] == "economics"
    assert mapping["math.OC"] == "mathematics"
    assert mapping["cs.AI"] == "computer_science"
    assert disciplines_for_source("econ.EM") == ["economics"]
    assert disciplines_for_source("math.OC") == ["mathematics"]
    assert disciplines_for_source("cs.AI") == ["computer_science"]
    assert disciplines_for_source(["econ.EM", "math.OC"]) == ["economics", "mathematics"]
    assert disciplines_for_source("cat:econ.EM") == ["economics"]
    # Unknown category maps to nothing — no guessing.
    assert disciplines_for_source("xyz.99") == []
    assert disciplines_for_source(None) == []


def test_source_discipline_classifies_without_keywords():
    # A paper whose title says nothing can still be labelled from its
    # source category — and an unknown source stays Uncategorized.
    assert classify("A short untitled note", None,
                    source_discipline="econ.EM") == ["economics"]
    assert classify("A short untitled note", None,
                    source_discipline="xyz.99") == [UNCATEGORIZED]


# --- Uncategorized fallback ------------------------------------------------

def test_uncategorized_detail():
    detail = classify_paper("Quantum dot lasers", None)
    assert detail["uncategorized"] is True
    assert detail["labels"] == [UNCATEGORIZED]
    assert detail["clusters"] == [] and detail["disciplines"] == []
    detail = classify_paper(
        "Causal inference for treatment effects", None,
        clusters=load_example_clusters())
    assert detail["uncategorized"] is False
    assert detail["clusters"] == ["economics"]


# --- Three-round retest, synthetic titles (mechanism, not a discipline) ----

def test_three_rounds_same_mechanism():
    """EEG/BCI, AI for Science and econ/math through the same code path.

    Titles are synthetic paraphrases (not copies of the private
    validation pools). Each round supplies its clusters as data; the
    classifier itself is never told which discipline it is looking at.
    """
    example = load_example_clusters()
    rounds = [
        ("EEG decoding with a foundation model for motor imagery",
         "neuroscience"),
        ("Agentic AI for scientific discovery with foundation models",
         "artificial_intelligence"),
        ("Causal inference and mechanism design in randomised trials",
         "economics"),
        ("Stochastic optimization for optimal transport problems",
         "mathematics"),
    ]
    for title, expected in rounds:
        labels = classify(title, None, clusters=example)
        assert expected in labels, f"{title!r} -> {labels}, expected {expected}"
    # And a paper from none of the three rounds stays Uncategorized.
    assert classify("Shipwreck survey in the Aegean Sea", None,
                    clusters=example) == [UNCATEGORIZED]
