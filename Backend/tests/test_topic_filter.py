"""Pre-ingest topic filtering (regression: bioRxiv's bulk endpoint returns a
whole time window unfiltered, and two 2026-11-30 validation items with no
EEG/BCI term at all — a breast-cancer survival model and a tumour
cell-migration resource — reached the digest pool)."""
from adapters.base import RawItem
from ingestion.topic_filter import filter_items_by_keywords, matches_keywords

KEYWORDS = ["EEG", "electroencephalography", "brain-computer interface", "BCI"]

SURVIVAL = RawItem(
    title="Layer-Weighted Source-Anchored Transfer Learning for Multi-Omics "
          "Survival Prediction and Risk Stratification in Younger Breast Cancer Patients",
    abstract="Younger breast cancer patients often present with more aggressive disease. "
             "We developed Layered Source-Anchored Transfer Elastic Net (LSAT-EN).")
MIGRATION = RawItem(
    title="Media matters: A resource for understanding the determinants of "
          "migratory potential of malignant and non-malignant cells",
    abstract="Cell mobility is critical for wound repair and cancer metastasis. "
             "We developed a high-throughput wound-healing/invasion assay.")
EEG_PAPER = RawItem(
    title="HSTTA: Hierarchical Selective Test-Time Adaptation for Label-Free "
          "Cross-Subject EEG-to-Image Retrieval",
    abstract="Cross-subject EEG-to-image retrieval suffers from inter-subject drift.")


def test_validation_false_positives_are_filtered_out():
    assert not matches_keywords(SURVIVAL, KEYWORDS)
    assert not matches_keywords(MIGRATION, KEYWORDS)
    assert filter_items_by_keywords([SURVIVAL, MIGRATION, EEG_PAPER], KEYWORDS) == [EEG_PAPER]


def test_acronym_matches_on_word_boundaries_only():
    # "BCI" inside another token must not match; standalone "BCI" must.
    assert not matches_keywords(RawItem(title="ABCInterface study"), ["BCI"])
    assert matches_keywords(RawItem(title="A BCI for locked-in patients"), ["BCI"])
    assert matches_keywords(RawItem(title="EEG decoding"), ["EEG"])


def test_empty_keywords_means_no_filtering():
    items = [SURVIVAL, MIGRATION]
    assert filter_items_by_keywords(items, []) == items
    assert filter_items_by_keywords(items, None) == items
    assert matches_keywords(SURVIVAL, []) is True
