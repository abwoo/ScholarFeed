import Foundation

/// Local full-text search over papers.
/// Matches title, authors, journal, abstract and keywords; results are
/// ranked by where the query hit (title > authors/journal > abstract >
/// keywords), then by recency. No network, no index server — this is the
/// in-app search used by SearchView and by the SQLite FTS5 index's
/// in-memory fallback. Tokenisation is deliberately simple (lowercased,
/// split on non-alphanumerics) so behaviour is identical on every device.
enum SearchEngine {

    struct ScoredPaper: Identifiable, Sendable {
        var id: String { paper.id }
        var paper: Paper
        var score: Int
    }

    static func search(_ query: String, in papers: [Paper]) -> [ScoredPaper] {
        let tokens = tokenise(query)
        guard !tokens.isEmpty else { return [] }
        var scored: [ScoredPaper] = []
        for paper in papers {
            let score = score(paper, tokens: tokens)
            if score > 0 {
                scored.append(ScoredPaper(paper: paper, score: score))
            }
        }
        return scored.sorted {
            if $0.score != $1.score { return $0.score > $1.score }
            return ($0.paper.publishedAt ?? .distantPast) > ($1.paper.publishedAt ?? .distantPast)
        }
    }

    static func tokenise(_ query: String) -> [String] {
        query.lowercased()
            .components(separatedBy: CharacterSet.alphanumerics.inverted)
            .filter { !$0.isEmpty }
    }

    /// AND semantics: every token must appear somewhere; the score counts
    /// how strongly it matched.
    private static func score(_ paper: Paper, tokens: [String]) -> Int {
        let title = paper.title.lowercased()
        let authors = paper.authors.map(\.displayName).joined(separator: " ").lowercased()
        let journal = (paper.journal ?? "").lowercased()
        let abstract = (paper.abstract ?? "").lowercased()
        let keywords = paper.keywords.joined(separator: " ").lowercased()

        var total = 0
        for token in tokens {
            var tokenScore = 0
            if title.contains(token) { tokenScore += 10 }
            if authors.contains(token) { tokenScore += 6 }
            if journal.contains(token) { tokenScore += 6 }
            if keywords.contains(token) { tokenScore += 4 }
            if abstract.contains(token) { tokenScore += 2 }
            guard tokenScore > 0 else { return 0 } // AND: token missing anywhere
            total += tokenScore
        }
        return total
    }
}
