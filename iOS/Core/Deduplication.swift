import Foundation

/// Deduplication rules:
/// DOI is the primary key; fall back to arXiv ID, then PMID, then a
/// normalised title. Two papers with the same key are the same paper.
///
/// LOCAL-ONLY, LIGHTWEIGHT: this is just the on-device pass for the local
/// RSS mode (RSSClient) and for merging already-fetched lists in memory.
/// The backend is canonical for deduplication -- DOI/PMID/arXiv exact
/// match plus title+author+year similarity in
/// `Backend/deduplication/dedup.py` (with batch pre-ingestion dedup in
/// `Backend/ingestion/dedup_preprocess.py`). Anything the backend serves
/// is already deduplicated; this file must never re-decide identity
/// differently (e.g. it deliberately has no similarity threshold, only
/// exact keys, so it cannot merge two distinct papers the backend kept
/// apart). Do not "upgrade" this file into a second similarity engine.
enum Deduplication {

    static func key(for paper: Paper) -> String {
        if let doi = paper.doi?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased(), !doi.isEmpty {
            return "doi:\(doi)"
        }
        if let arxiv = paper.arxivId?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased(), !arxiv.isEmpty {
            return "arxiv:\(arxiv)"
        }
        if let pmid = paper.pmid?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased(), !pmid.isEmpty {
            return "pmid:\(pmid)"
        }
        return "title:\(normalisedTitle(paper.title))"
    }

    /// Lowercase, strip punctuation/whitespace, collapse repeats.
    static func normalisedTitle(_ title: String) -> String {
        let lowered = title.lowercased()
        let lettersAndDigits = lowered.unicodeScalars.filter { CharacterSet.alphanumerics.contains($0) }
        return String(String.UnicodeScalarView(lettersAndDigits))
    }

    /// Removes duplicates, keeping the first occurrence of each key.
    /// Order-preserving: the input order is the relevance order.
    static func deduplicate(_ papers: [Paper]) -> [Paper] {
        var seen = Set<String>()
        var result: [Paper] = []
        result.reserveCapacity(papers.count)
        for paper in papers {
            let key = key(for: paper)
            guard !seen.contains(key) else { continue }
            seen.insert(key)
            result.append(paper)
        }
        return result
    }

    /// Merges new papers into an existing list without re-adding known DOIs.
    static func merge(_ existing: [Paper], with newPapers: [Paper]) -> [Paper] {
        deduplicate(existing + newPapers)
    }
}
