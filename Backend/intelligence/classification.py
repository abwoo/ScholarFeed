"""Paper classification into generic keyword clusters + journal tiers.

The built-in clusters below are generic topic groups shipped as defaults;
users define their own keyword clusters in the app, which take precedence.
No personal subscription list is embedded here.
"""
from __future__ import annotations

CLUSTERS = ["neuroscience", "artificial_intelligence", "signal_methods",
            "clinical", "hardware"]

CLUSTER_KEYWORDS: dict[str, list[str]] = {
    "neuroscience": ["eeg", "bci", "brain-computer", "motor imagery", "erp",
                     "microstate", "neural", "cognitive", "brain"],
    "artificial_intelligence": ["agentic ai", "ai scientist", "autonomous research",
                                "ai agent", "foundation model", "machine learning",
                                "neural network"],
    "signal_methods": ["artifact removal", "source localization", "transfer learning",
                       "cross-subject", "signal processing"],
    "clinical": ["epilepsy", "sleep stage", "cognitive decline",
                 "neurorehabilitation", "clinical"],
    "hardware": ["dry electrode", "wearable", "flexible sensor", "sensor"],
}


def classify(title: str, abstract: str | None, keywords: list[str] | None = None) -> list[str]:
    """Returns cluster names matched in title/abstract/keyword hits (ordered by CLUSTERS)."""
    text = f"{title or ''} {(abstract or '')} {' '.join(keywords or [])}".lower()
    return [c for c in CLUSTERS if any(k in text for k in CLUSTER_KEYWORDS[c])]


def journal_tier(journal_name: str | None, tier1: list[str], tier2: list[str]) -> int:
    if not journal_name:
        return 3
    if journal_name in tier1:
        return 1
    if journal_name in tier2:
        return 2
    return 3
