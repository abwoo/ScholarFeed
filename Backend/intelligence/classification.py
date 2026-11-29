"""Paper classification into the 8 keyword clusters + journal tiers.

Clusters (from monitor-plan.md): eeg_bci, agentic_ai, brain_models, signal_methods,
wearable_hardware, clinical_sleep, quantum_sensing, japan_riken.
"""
from __future__ import annotations

CLUSTERS = ["eeg_bci", "agentic_ai", "brain_models", "signal_methods",
            "wearable_hardware", "clinical_sleep", "quantum_sensing", "japan_riken"]

CLUSTER_KEYWORDS: dict[str, list[str]] = {
    "eeg_bci": ["eeg", "bci", "brain-computer", "motor imagery", "erp", "microstate"],
    "agentic_ai": ["agentic ai", "ai scientist", "autonomous research", "ai agent"],
    "brain_models": ["foundation model", "neural decoding", "digital twin", "brain model"],
    "signal_methods": ["artifact removal", "source localization", "transfer learning",
                       "cross-subject"],
    "wearable_hardware": ["dry electrode", "ear-eeg", "wearable eeg", "flexible sensor"],
    "clinical_sleep": ["epilepsy", "sleep stage", "cognitive decline", "neurorehabilitation"],
    "quantum_sensing": ["nv center", "quantum sensing", "opm-meg", "quantum neuroscience"],
    "japan_riken": ["riken", "japan"],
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
