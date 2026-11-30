"""Paper classification — mechanism, not a fixed list of disciplines.

Why this file looks the way it does (econ/math validation, 2026-11-30):
the previous version hard-coded 5 clusters (neuroscience,
artificial_intelligence, signal_methods, clinical, hardware) and matched
keywords by substring. On econ/math papers 72/92 had no cluster, and the
hits that did occur were mostly false positives: "neural" matched
"neural network", "cognitive" matched "quantum cognition". Adding a 6th
or 7th hard-coded cluster would repeat the same failure on the next
discipline, so this rewrite removes the fixed list entirely.

Three layers, in priority order — all of them are *data*, never code:

1. User-defined clusters (data). A cluster is a name plus a keyword
   list, supplied by the caller / stored as ResearchInterest rows
   (see clusters_from_research_interests). Adding a discipline means
   adding rows of data, not editing this file. Factory default: no
   clusters at all.
2. Source discipline labels (data). arXiv categories, journal /
   database discipline fields, etc. are looked up in
   discipline_map.json (a data file next to this module). A category
   not listed there maps to nothing — classify() never guesses.
3. Word-boundary matching + longest-phrase-wins + Uncategorized
   fallback. Keywords match only as whole phrases (word boundaries on
   both ends, hyphens normalised to spaces). When a short keyword and
   a longer phrase overlap the same span, the longer phrase wins and
   the shorter match is suppressed — so "neural network" (an AI
   phrase) is not also counted as a "neural" (neuroscience) hit.
   If nothing matches at any layer, the paper is "Uncategorized":
   it is never forced into a wrong cluster.

Public API:
  classify(title, abstract=None, *, keywords=None, clusters=None,
           source_discipline=None, source_categories=None)
      -> list[str]: cluster + discipline labels, or ["Uncategorized"].
  classify_paper(...) -> dict with clusters / disciplines / labels /
      uncategorized / matched, for callers that need the detail.
  disciplines_for_source(source, discipline_map=None) -> list[str]
  clusters_from_research_interests(rows) -> list[ClusterDefinition]
  load_example_clusters() -> list[ClusterDefinition]  (examples only)
  load_discipline_map() -> dict
"""
from __future__ import annotations

import json
import pathlib
import re
from dataclasses import dataclass, field

UNCATEGORIZED = "Uncategorized"

_DATA_DIR = pathlib.Path(__file__).resolve().parent
_DISCIPLINE_MAP_PATH = _DATA_DIR / "discipline_map.json"
_EXAMPLE_CLUSTERS_PATH = _DATA_DIR / "example_clusters.json"
_IRREGULAR_PLURALS_PATH = _DATA_DIR / "irregular_plurals.json"


@dataclass(frozen=True)
class ClusterDefinition:
    """One user-defined cluster: a name plus its keyword phrases.

    Keywords must be full phrases or whole-word acronyms (e.g. "eeg",
    "brain-computer interface", "causal inference"). Bare generic
    words such as "neural" or "cognitive" are not valid here in
    practice: they match too broadly, which is exactly the false
    positive this rewrite fixes.
    """

    name: str
    keywords: tuple[str, ...] = field(default_factory=tuple)
    description: str = ""


# ---------------------------------------------------------------------------
# Data loading (data files, not code)
# ---------------------------------------------------------------------------

def load_discipline_map(path: pathlib.Path | str | None = None) -> dict[str, str]:
    """Load the source-category -> discipline-label mapping (JSON data)."""
    p = pathlib.Path(path) if path else _DISCIPLINE_MAP_PATH
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    return {str(k): str(v) for k, v in data.items() if k != "_note"}


def load_irregular_plurals(path: pathlib.Path | str | None = None) -> dict[str, str]:
    """Load the irregular singular -> plural map (JSON data, not code).

    Only the pairs listed in irregular_plurals.json are covered;
    regular plurals are handled by a general rule in _phrase_pattern.
    """
    p = pathlib.Path(path) if path else _IRREGULAR_PLURALS_PATH
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    return {str(k).lower(): str(v).lower()
            for k, v in data.items() if k != "_note" and v}


_IRREGULAR_SINGULAR_TO_PLURAL = load_irregular_plurals()
_IRREGULAR_PLURAL_TO_SINGULAR = {v: k for k, v in _IRREGULAR_SINGULAR_TO_PLURAL.items()}


def irregular_plural_pair(word: str) -> tuple[str, str] | None:
    """(singular, plural) for `word` if it is an irregular noun, else None.

    Works in both directions: "matrix" -> ("matrix", "matrices") and
    "matrices" -> ("matrix", "matrices"). Shared with topic filtering
    so every word-boundary matcher expands irregular plurals the same way.
    """
    w = (word or "").strip().lower()
    if not w:
        return None
    if w in _IRREGULAR_SINGULAR_TO_PLURAL:
        return (w, _IRREGULAR_SINGULAR_TO_PLURAL[w])
    if w in _IRREGULAR_PLURAL_TO_SINGULAR:
        return (_IRREGULAR_PLURAL_TO_SINGULAR[w], w)
    return None


def plural_pattern_fragment(word: str) -> str:
    """Regex fragment matching `word` in singular and plural form.

    Irregular nouns match either listed form; regular nouns match the
    word with an optional trailing "s"; words already ending in "s"
    match as-is.
    """
    pair = irregular_plural_pair(word)
    if pair is not None:
        return "(?:" + "|".join(re.escape(w) for w in pair) + ")"
    w = _normalize(word)
    if not w:
        raise ValueError("empty keyword")
    if w.endswith("s"):
        return re.escape(w)
    return re.escape(w) + r"s?"


def load_example_clusters(path: pathlib.Path | str | None = None) -> list[ClusterDefinition]:
    """Load the *example* cluster definitions (JSON data).

    These are examples only — classify() never uses them unless the
    caller explicitly passes them in. Factory default is no clusters.
    """
    p = pathlib.Path(path) if path else _EXAMPLE_CLUSTERS_PATH
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    out: list[ClusterDefinition] = []
    for entry in data.get("clusters", []):
        out.append(ClusterDefinition(
            name=str(entry["name"]),
            keywords=tuple(str(k) for k in entry.get("keywords", [])),
            description=str(entry.get("description", "")),
        ))
    return out


def clusters_from_research_interests(rows) -> list[ClusterDefinition]:
    """Group ResearchInterest rows (dicts or ORM objects) into clusters.

    Each row supplies one keyword for one cluster name; rows with an
    empty cluster name are skipped. Order of first appearance is kept,
    keywords are de-duplicated. This is layer 1: the user's clusters
    live in the database, not in this file.
    """
    grouped: dict[str, list[str]] = {}
    for row in rows or []:
        if isinstance(row, dict):
            keyword, cluster = row.get("keyword"), row.get("cluster")
        else:
            keyword, cluster = getattr(row, "keyword", None), getattr(row, "cluster", None)
        if not keyword or not cluster:
            continue
        keyword, cluster = str(keyword).strip(), str(cluster).strip()
        if not keyword or not cluster:
            continue
        if keyword not in grouped.setdefault(cluster, []):
            grouped[cluster].append(keyword)
    return [ClusterDefinition(name=name, keywords=tuple(kws))
            for name, kws in grouped.items()]


def _coerce_clusters(clusters) -> list[ClusterDefinition]:
    """Accept ClusterDefinition list, dicts, or {name: [keywords]} mapping."""
    if not clusters:
        return []
    if isinstance(clusters, dict):
        return [ClusterDefinition(name=str(k), keywords=tuple(str(x) for x in v))
                for k, v in clusters.items()]
    out: list[ClusterDefinition] = []
    for item in clusters:
        if isinstance(item, ClusterDefinition):
            out.append(item)
        elif isinstance(item, dict):
            out.append(ClusterDefinition(
                name=str(item["name"]),
                keywords=tuple(str(x) for x in item.get("keywords", [])),
                description=str(item.get("description", "")),
            ))
        else:  # pragma: no cover - defensive, not a supported input shape
            raise TypeError(f"unsupported cluster definition: {item!r}")
    return out


# ---------------------------------------------------------------------------
# Matching: word boundaries + longest-phrase-wins
# ---------------------------------------------------------------------------

def _normalize(s: str) -> str:
    """Lower-case, normalise dashes/underscores to spaces, collapse whitespace."""
    s = (s or "").lower()
    s = re.sub(r"[\u2010-\u2015\u2212_]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _phrase_pattern(keyword: str) -> "re.Pattern[str]":
    """Regex matching `keyword` as a whole phrase, word boundaries both ends.

    The last word also matches its plural: regular plurals by a general
    "-s" rule ("neural network" matches "neural networks"), irregular
    plurals by the data file irregular_plurals.json ("random matrix"
    matches "random matrices", and vice versa). This is a general
    English-plural rule plus a data table, not a discipline list.
    """
    words = _normalize(keyword).split()
    if not words:
        raise ValueError("empty keyword")
    parts = [re.escape(w) for w in words[:-1]]
    parts.append(plural_pattern_fragment(words[-1]))
    body = r"\s+".join(parts)
    return re.compile(rf"(?<!\w){body}(?!\w)")


def _find_matches(text: str, clusters: list[ClusterDefinition]):
    """All (start, end, cluster, keyword) matches, longest phrase first.

    Overlapping matches are resolved greedily by phrase length, so a
    longer phrase ("neural network") consumes its span and a shorter
    keyword inside it ("neural") is suppressed.
    """
    raw: list[tuple[int, int, str, str]] = []
    for cluster in clusters:
        for keyword in cluster.keywords:
            if not keyword or not keyword.strip():
                continue
            try:
                pattern = _phrase_pattern(keyword)
            except ValueError:
                continue
            for m in pattern.finditer(text):
                raw.append((m.start(), m.end(), cluster.name, keyword))
    # Longest span first, then earliest start, then cluster name (deterministic).
    raw.sort(key=lambda item: (-(item[1] - item[0]), item[0], item[2]))
    accepted: list[tuple[int, int, str, str]] = []
    for start, end, name, keyword in raw:
        if any(start < a_end and end > a_start for a_start, a_end, _, _ in accepted):
            continue
        accepted.append((start, end, name, keyword))
    accepted.sort(key=lambda item: (item[0], item[2]))
    return accepted


# ---------------------------------------------------------------------------
# Layer 2: source discipline labels (data-file lookup, never guessing)
# ---------------------------------------------------------------------------

def disciplines_for_source(source, discipline_map: dict[str, str] | None = None) -> list[str]:
    """Map a source category/id to discipline labels via the data file.

    Accepts an arXiv category ("econ.EM"), a list of them, or a string
    containing them ("cat:econ.EM", "econ.EM, math.OC"). A token already
    equal to a discipline label passes through. Unknown tokens map to
    nothing — no guessing, no fallback to a related discipline.
    """
    mapping = discipline_map if discipline_map is not None else load_discipline_map()
    labels_known = set(mapping.values())
    if source is None:
        return []
    if isinstance(source, (list, tuple, set)):
        tokens: list[str] = []
        for item in source:
            tokens.extend(str(item).replace(",", " ").replace(";", " ").split())
    else:
        tokens = str(source).replace(",", " ").replace(";", " ").split()
    out: list[str] = []
    for token in tokens:
        token = token.strip().strip("()[]")
        for prefix in ("cat:", "arxiv:", "id_list:"):
            if token.lower().startswith(prefix):
                token = token[len(prefix):]
        token = token.strip()
        if not token:
            continue
        if token in labels_known:
            label = token
        elif token in mapping:
            label = mapping[token]
        elif "." in token and token.split(".", 1)[0] in mapping:
            label = mapping[token.split(".", 1)[0]]
        else:
            continue
        if label not in out:
            out.append(label)
    return out


# ---------------------------------------------------------------------------
# Public classify API
# ---------------------------------------------------------------------------

def classify_paper(title: str, abstract: str | None = None, *,
                   keywords: list[str] | None = None,
                   clusters=None,
                   source_discipline=None,
                   source_categories=None,
                   discipline_map: dict[str, str] | None = None) -> dict:
    """Classify one paper. Returns clusters / disciplines / labels / detail.

    `keywords` are the paper's own keywords (extra text to match
    against, not cluster definitions). `clusters` are the caller's
    user-defined clusters — if omitted, there are none, by design.
    `source_discipline` / `source_categories` are source metadata
    (e.g. arXiv categories); they are looked up in discipline_map.json.
    """
    cluster_defs = _coerce_clusters(clusters)
    text = _normalize(f"{title or ''} {abstract or ''} {' '.join(keywords or [])}")
    matched = _find_matches(text, cluster_defs)
    cluster_names: list[str] = []
    for _, _, name, _ in matched:
        if name not in cluster_names:
            cluster_names.append(name)
    # Preserve caller-supplied cluster order for determinism.
    order = {c.name: i for i, c in enumerate(cluster_defs)}
    cluster_names.sort(key=lambda n: order.get(n, 0))

    disciplines: list[str] = []
    for src in (source_discipline, source_categories):
        for label in disciplines_for_source(src, discipline_map):
            if label not in disciplines:
                disciplines.append(label)

    labels: list[str] = []
    for name in cluster_names + disciplines:
        if name not in labels:
            labels.append(name)
    uncategorized = not labels
    if uncategorized:
        labels = [UNCATEGORIZED]
    return {
        "clusters": cluster_names,
        "disciplines": disciplines,
        "labels": labels,
        "uncategorized": uncategorized,
        "matched": [{"cluster": name, "keyword": kw}
                    for _, _, name, kw in matched],
    }


def classify(title: str, abstract: str | None = None, *,
             keywords: list[str] | None = None,
             clusters=None,
             source_discipline=None,
             source_categories=None,
             discipline_map: dict[str, str] | None = None) -> list[str]:
    """Returns cluster + discipline labels, or ["Uncategorized"].

    No clusters argument means no clusters: the factory default is
    empty, so a paper with no user-defined clusters and no recognised
    source discipline is Uncategorized — never forced into a wrong one.
    """
    return classify_paper(
        title, abstract, keywords=keywords, clusters=clusters,
        source_discipline=source_discipline,
        source_categories=source_categories,
        discipline_map=discipline_map,
    )["labels"]


def journal_tier(journal_name: str | None, tier1: list[str], tier2: list[str]) -> int:
    if not journal_name:
        return 3
    if journal_name in tier1:
        return 1
    if journal_name in tier2:
        return 2
    return 3
