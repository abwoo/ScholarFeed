import Foundation

// MARK: - Paper (aligned with the backend Paper core model)
//
// Field-for-field the same names the backend uses, so APIClient can decode
// backend JSON directly into this type:
// id, title, authors, doi, pmid, arxivId, journal, publishedAt, abstract,
// keywords, source, sourceType, openAccess, pdfUrl, versions.

struct Paper: Identifiable, Codable, Hashable, Sendable {
    var id: String              // DOI when available, else source-local ID
    var title: String
    var authors: [Author]
    var doi: String?
    var pmid: String?
    var arxivId: String?
    var journal: String?        // journal / container title, e.g. "Nature Neuroscience"
    var publishedAt: Date?
    var abstract: String?
    var keywords: [String]
    var source: String          // feed title or provider name
    var sourceType: SourceType
    var openAccess: Bool
    var pdfUrl: URL?
    /// Optional cover image (RSS media:content / enclosure / thumbnail,
    /// filled by RSSClient; nil when the feed published none). Local-only
    /// display field: it is NOT part of the backend Paper contract, so it
    /// is excluded from CodingKeys below and never breaks backend decoding.
    var imageURL: URL? = nil
    var versions: [PaperVersion]

    /// Backend contract keys only — see the header comment. `imageURL`
    /// is deliberately absent: the backend never sends it, and a missing
    /// key must decode to nil rather than fail the whole paper.
    enum CodingKeys: String, CodingKey {
        case id, title, authors, doi, pmid, arxivId, journal, publishedAt
        case abstract, keywords, source, sourceType, openAccess, pdfUrl, versions
    }

    /// Short author string, e.g. "Zhang et al." — never invented; empty when unknown.
    var authorSummary: String {
        guard let first = authors.first else { return "" }
        if authors.count == 1 { return first.displayName }
        return "\(first.familyName) et al."
    }

    /// Deduplication key: DOI first (lowercased, trimmed), then arXiv ID,
    /// then PMID, then a normalised title. See Core/Deduplication.swift.
    var deduplicationKey: String {
        Deduplication.key(for: self)
    }
}

/// 容错解码（2026-11-30，错误处理轮）：后端/本地源的一条坏记录
/// （缺字段、字段类型不对、sourceType 写了未知值）只影响这一篇，
/// 不拖垮整个列表。缺失字段给兜底：标题“标题未知”、空数组、
/// sourceType 默认 `.rss`、id 缺失时给一个本地唯一 id（不编 DOI）。
/// 放在 extension 里，结构体的 memberwise init 不受影响。
extension Paper {
    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        // `try? decodeIfPresent` 产生双重可选，先用 `?? nil` 压平一层。
        let rawID: String? = (try? container.decodeIfPresent(String.self, forKey: .id)) ?? nil
        id = rawID ?? "unknown-\(UUID().uuidString)"
        let rawTitle: String? = (try? container.decodeIfPresent(String.self, forKey: .title)) ?? nil
        title = rawTitle.flatMap { $0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? nil : $0 }
            ?? "标题未知"
        authors = ((try? container.decodeIfPresent([Author].self, forKey: .authors)) ?? nil) ?? []
        doi = (try? container.decodeIfPresent(String.self, forKey: .doi)) ?? nil
        pmid = (try? container.decodeIfPresent(String.self, forKey: .pmid)) ?? nil
        arxivId = (try? container.decodeIfPresent(String.self, forKey: .arxivId)) ?? nil
        journal = (try? container.decodeIfPresent(String.self, forKey: .journal)) ?? nil
        publishedAt = (try? container.decodeIfPresent(Date.self, forKey: .publishedAt)) ?? nil
        abstract = (try? container.decodeIfPresent(String.self, forKey: .abstract)) ?? nil
        keywords = ((try? container.decodeIfPresent([String].self, forKey: .keywords)) ?? nil) ?? []
        source = ((try? container.decodeIfPresent(String.self, forKey: .source)) ?? nil) ?? ""
        sourceType = ((try? container.decodeIfPresent(SourceType.self, forKey: .sourceType)) ?? nil) ?? .rss
        openAccess = ((try? container.decodeIfPresent(Bool.self, forKey: .openAccess)) ?? nil) ?? false
        pdfUrl = (try? container.decodeIfPresent(URL.self, forKey: .pdfUrl)) ?? nil
        versions = ((try? container.decodeIfPresent([PaperVersion].self, forKey: .versions)) ?? nil) ?? []
        imageURL = nil
    }
}

struct Author: Codable, Hashable, Sendable {
    var givenName: String?
    var familyName: String
    var affiliation: String?
    var orcid: String?

    var displayName: String {
        [givenName, familyName].compactMap { $0 }.joined(separator: " ")
    }
}

struct PaperVersion: Codable, Hashable, Sendable {
    var version: Int
    var publishedAt: Date?
    var pdfUrl: URL?
    var comment: String?
}

enum SourceType: String, Codable, CaseIterable, Sendable {
    case rss = "RSS"
    case atom = "Atom"
    case jsonFeed = "JSON Feed"
    case googleScholar = "Google Scholar"
    case pubMed = "PubMed"
    case scopus = "Scopus"
    case toc = "TOC"
    case preprint = "Preprint"
    case crossref = "Crossref"
    case europePMC = "Europe PMC"
    case arxiv = "arXiv"

    var displayName: String { rawValue }
}

// MARK: - Journal

struct Journal: Identifiable, Codable, Hashable, Sendable {
    var id: String              // stable slug, e.g. "nature-neuroscience"
    var name: String            // e.g. "Nature Neuroscience"
    var publisher: String?
    var rssURL: URL?
    var tier: JournalTier       // Priority tier: 1 daily / 2 alternate days / 3 keyword-only
    var isSubscribed: Bool
}

enum JournalTier: Int, Codable, CaseIterable, Sendable {
    case tier1 = 1, tier2, tier3

    var displayName: String {
        switch self {
        case .tier1: return "Tier 1 · Daily"
        case .tier2: return "Tier 2 · Alternate days"
        case .tier3: return "Tier 3 · Keyword hits only"
        }
    }
}

// MARK: - Subscription & Collection

/// One subscribed source: a journal TOC feed, a keyword alert, a DOI/author
/// tracker, a PubMed query, or a preprint search. Mirrors the OPML categories
/// in the user's own collections (created by the user or imported from their OPML).
struct Subscription: Identifiable, Codable, Hashable, Sendable {
    var id: UUID
    var title: String
    var feedURL: URL?
    var websiteURL: URL?
    var sourceType: SourceType
    var collectionID: UUID?
    var feedStatus: FeedStatus
    var updateFrequency: UpdateFrequency
    var isPaused: Bool
    var unreadCount: Int
    var lastCheckedAt: Date?
    var lastError: String?

    init(
        id: UUID = UUID(),
        title: String,
        feedURL: URL? = nil,
        websiteURL: URL? = nil,
        sourceType: SourceType = .rss,
        collectionID: UUID? = nil,
        feedStatus: FeedStatus = .active,
        updateFrequency: UpdateFrequency = .daily,
        isPaused: Bool = false,
        unreadCount: Int = 0,
        lastCheckedAt: Date? = nil,
        lastError: String? = nil
    ) {
        self.id = id
        self.title = title
        self.feedURL = feedURL
        self.websiteURL = websiteURL
        self.sourceType = sourceType
        self.collectionID = collectionID
        self.feedStatus = feedStatus
        self.updateFrequency = updateFrequency
        self.isPaused = isPaused
        self.unreadCount = unreadCount
        self.lastCheckedAt = lastCheckedAt
        self.lastError = lastError
    }
}

/// Feed health, as shown in FeedsView. "Awaiting email" is for sources that
/// only publish via email alerts (e.g. some Google Scholar alerts): the app
/// never pretends those are live feeds.
enum FeedStatus: String, Codable, CaseIterable, Sendable {
    case active = "Active"
    case redirected = "Redirected"
    case notFound = "404"
    case awaitingEmail = "Awaiting email"
    case paused = "Paused"
    case unknown = "Unknown"

    var displayName: String { rawValue }
}

enum UpdateFrequency: String, Codable, CaseIterable, Sendable {
    case hourly = "Hourly"
    case daily = "Daily"
    case alternateDays = "Alternate days"
    case weekly = "Weekly"
    case manual = "Manual"

    var displayName: String { rawValue }

    /// Backend stores lowercase slugs ("daily", "alternate_days"); the iOS
    /// raw values are display strings ("Daily", "Alternate days"). Map
    /// either form so a backend value never falls back silently.
    static func fromBackend(_ value: String?) -> UpdateFrequency {
        switch value?.lowercased().replacingOccurrences(of: "_", with: " ") {
        case "hourly": return .hourly
        case "alternate days": return .alternateDays
        case "weekly": return .weekly
        case "manual": return .manual
        default: return .daily
        }
    }
}

/// A user grouping of subscriptions. Created by the user or imported
/// from their own OPML file; the app ships with no collections.
///
/// Collapse state is NOT stored here: FeedsView keeps it in
/// @AppStorage("collapsedCollectionIDs") (a JSON-encoded Set<UUID>), which
/// is the single track. An earlier `isExpanded` field on this struct was
/// never read or written anywhere and has been removed, so there is no
/// second source of truth to drift out of sync.
struct Collection: Identifiable, Codable, Hashable, Sendable {
    var id: UUID
    var name: String            // e.g. "01 Core top journals"
    var sortOrder: Int

    init(id: UUID = UUID(), name: String, sortOrder: Int) {
        self.id = id
        self.name = name
        self.sortOrder = sortOrder
    }
}

// MARK: - Keyword clusters (user-defined)

struct KeywordCluster: Identifiable, Codable, Hashable, Sendable {
    var id: Int
    var name: String
    var keywords: [String]
}

// MARK: - Library: highlights, notes, tags, history

struct Highlight: Identifiable, Codable, Hashable, Sendable {
    var id: UUID
    var paperID: String
    var text: String
    var note: String?
    var color: HighlightColor
    var createdAt: Date
    // UTF-16 offset/length of the selection in the source text
    // (UITextView bridge, 2026-11-30): where the yellow background goes.
    // Nil for rows saved before the bridge (copy/paste path) — those
    // resolve by searching for `text` instead. Storing the text as well
    // keeps a highlight resolvable even when the range no longer matches.
    var rangeLocation: Int? = nil
    var rangeLength: Int? = nil

    init(id: UUID = UUID(), paperID: String, text: String, note: String? = nil, color: HighlightColor = .yellow, createdAt: Date = Date(), rangeLocation: Int? = nil, rangeLength: Int? = nil) {
        self.id = id
        self.paperID = paperID
        self.text = text
        self.note = note
        self.color = color
        self.createdAt = createdAt
        self.rangeLocation = rangeLocation
        self.rangeLength = rangeLength
    }
}

enum HighlightColor: String, Codable, CaseIterable, Sendable {
    case yellow, green, blue, pink

    var displayName: String { rawValue.capitalized }
}

struct PaperNote: Identifiable, Codable, Hashable, Sendable {
    var id: UUID
    var paperID: String
    var body: String
    var updatedAt: Date

    init(id: UUID = UUID(), paperID: String, body: String, updatedAt: Date = Date()) {
        self.id = id
        self.paperID = paperID
        self.body = body
        self.updatedAt = updatedAt
    }
}

struct ReadingHistoryEntry: Identifiable, Codable, Hashable, Sendable {
    var id: UUID
    var paperID: String
    var title: String
    var readAt: Date

    init(id: UUID = UUID(), paperID: String, title: String, readAt: Date = Date()) {
        self.id = id
        self.paperID = paperID
        self.title = title
        self.readAt = readAt
    }
}

// MARK: - Daily digest

struct DailyDigest: Identifiable, Codable, Hashable, Sendable {
    var id: UUID
    var date: Date
    var papers: [Paper]
    var deepDivePaperIDs: [String]   // first 3: worth a deep read

    var deepDivePapers: [Paper] {
        papers.filter { deepDivePaperIDs.contains($0.id) }
    }
    var remainingPapers: [Paper] {
        papers.filter { !deepDivePaperIDs.contains($0.id) }
    }
}

// MARK: - Extractive paper summary (backend, abstract-only)
//
// Returned by GET /api/v1/papers/{id}/summary. Every field is a sentence
// copied from the paper's abstract by the backend -- nothing is invented.
// When the paper has no abstract, hasAbstract is false and all four
// content fields are empty strings; the Reader shows "摘要暂不可用".
struct PaperSummary: Codable, Hashable, Sendable {
    var paperID: String
    var basis: String               // "abstract" (full text is never used here)
    var hasAbstract: Bool
    var researchQuestion: String
    var method: String
    var result: String
    var limitations: String
    var text: String                // rendered template text, may be empty

    enum CodingKeys: String, CodingKey {
        case paperID = "paper_id"
        case basis
        case hasAbstract = "has_abstract"
        case researchQuestion = "research_question"
        case method, result, limitations, text
    }

    /// True when the backend actually extracted at least one sentence.
    var isEmpty: Bool {
        researchQuestion.isEmpty && method.isEmpty && result.isEmpty && limitations.isEmpty
    }
}
