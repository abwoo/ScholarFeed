import Foundation
import SwiftData

/// Persistence decision — exactly one store, SwiftData.
/// GRDB/SQLite + FTS5 was considered; it is NOT used. SwiftData was chosen
/// because the data model is small (papers, subscriptions, highlights),
/// iCloud sync is a future option, and it removes a third-party dependency.
/// Full-text search runs through SearchEngine in memory over the stored
/// papers (the corpus is a daily digest, not a web-scale index); if the
/// library grows past ~50k papers, revisit FTS5 then — do not add a second
/// store speculatively.
///
/// Stored* types are the persisted shapes; the domain structs in
/// Core/Models.swift (Paper, Subscription, Highlight) are what the UI uses.
/// Conversion is explicit, in both directions, below.

@Model
final class StoredPaper {
    @Attribute(.unique) var id: String
    var title: String
    var authorsJSON: String
    var doi: String?
    var pmid: String?
    var arxivId: String?
    var journal: String?
    var publishedAt: Date?
    var abstractText: String?
    var keywordsJSON: String
    var source: String
    var sourceTypeRaw: String
    var openAccess: Bool
    var pdfURLString: String?
    var isSaved: Bool
    var isRead: Bool
    var savedAt: Date?

    init(paper: Paper) {
        self.id = paper.id
        self.title = paper.title
        self.authorsJSON = (try? JSONEncoder().encode(paper.authors)).flatMap { String(data: $0, encoding: .utf8) } ?? "[]"
        self.doi = paper.doi
        self.pmid = paper.pmid
        self.arxivId = paper.arxivId
        self.journal = paper.journal
        self.publishedAt = paper.publishedAt
        self.abstractText = paper.abstract
        self.keywordsJSON = (try? JSONEncoder().encode(paper.keywords)).flatMap { String(data: $0, encoding: .utf8) } ?? "[]"
        self.source = paper.source
        self.sourceTypeRaw = paper.sourceType.rawValue
        self.openAccess = paper.openAccess
        self.pdfURLString = paper.pdfUrl?.absoluteString
        self.isSaved = false
        self.isRead = false
        self.savedAt = nil
    }

    func toPaper() -> Paper {
        let authors = (try? JSONDecoder().decode([Author].self, from: Data(authorsJSON.utf8))) ?? []
        let keywords = (try? JSONDecoder().decode([String].self, from: Data(keywordsJSON.utf8))) ?? []
        return Paper(
            id: id, title: title, authors: authors, doi: doi, pmid: pmid, arxivId: arxivId,
            journal: journal, publishedAt: publishedAt, abstract: abstractText, keywords: keywords,
            source: source, sourceType: SourceType(rawValue: sourceTypeRaw) ?? .rss,
            openAccess: openAccess, pdfUrl: pdfURLString.flatMap(URL.init(string:)), versions: []
        )
    }
}

@Model
final class StoredSubscription {
    @Attribute(.unique) var id: UUID
    var title: String
    var feedURLString: String?
    var sourceTypeRaw: String
    var collectionID: UUID?
    var feedStatusRaw: String
    var isPaused: Bool
    var sortOrder: Int

    init(subscription: Subscription, sortOrder: Int = 0) {
        self.id = subscription.id
        self.title = subscription.title
        self.feedURLString = subscription.feedURL?.absoluteString
        self.sourceTypeRaw = subscription.sourceType.rawValue
        self.collectionID = subscription.collectionID
        self.feedStatusRaw = subscription.feedStatus.rawValue
        self.isPaused = subscription.isPaused
        self.sortOrder = sortOrder
    }

    func toSubscription() -> Subscription {
        Subscription(
            id: id, title: title,
            feedURL: feedURLString.flatMap(URL.init(string:)),
            sourceType: SourceType(rawValue: sourceTypeRaw) ?? .rss,
            collectionID: collectionID,
            feedStatus: FeedStatus(rawValue: feedStatusRaw) ?? .unknown,
            isPaused: isPaused
        )
    }
}

@Model
final class StoredCollection {
    @Attribute(.unique) var id: UUID
    var name: String
    var sortOrder: Int

    init(collection: Collection) {
        self.id = collection.id
        self.name = collection.name
        self.sortOrder = collection.sortOrder
    }

    func toCollection() -> Collection {
        Collection(id: id, name: name, sortOrder: sortOrder)
    }
}

@Model
final class StoredHighlight {
    @Attribute(.unique) var id: UUID
    var paperID: String
    var text: String
    var note: String?
    var colorRaw: String
    var createdAt: Date

    init(highlight: Highlight) {
        self.id = highlight.id
        self.paperID = highlight.paperID
        self.text = highlight.text
        self.note = highlight.note
        self.colorRaw = highlight.color.rawValue
        self.createdAt = highlight.createdAt
    }

    func toHighlight() -> Highlight {
        Highlight(id: id, paperID: paperID, text: text, note: note,
                  color: HighlightColor(rawValue: colorRaw) ?? .yellow, createdAt: createdAt)
    }
}

/// Small data-access helpers used by the views. The views themselves use
/// `@Query` where a live list is needed; these helpers cover one-shot
/// upserts (refresh, OPML import) from background tasks.
enum Store {
    @MainActor
    static func upsertPapers(_ papers: [Paper], in context: ModelContext) {
        for paper in papers {
            let id = paper.id
            let descriptor = FetchDescriptor<StoredPaper>(predicate: #Predicate { $0.id == id })
            if (try? context.fetch(descriptor).first) != nil { continue }
            context.insert(StoredPaper(paper: paper))
        }
        try? context.save()
    }

    @MainActor
    static func upsertSubscriptions(_ subscriptions: [Subscription], in context: ModelContext) {
        for (index, subscription) in subscriptions.enumerated() {
            let id = subscription.id
            let descriptor = FetchDescriptor<StoredSubscription>(predicate: #Predicate { $0.id == id })
            if (try? context.fetch(descriptor).first) != nil { continue }
            context.insert(StoredSubscription(subscription: subscription, sortOrder: index))
        }
        try? context.save()
    }

    /// Upsert OPML groups the same way as subscriptions: a group whose id
    /// already exists is left alone, so re-importing the same file adds
    /// nothing. Group ids are uuid5 of the category name (see
    /// Core/UUIDv5.swift), so the same group always has the same id.
    @MainActor
    static func upsertCollections(_ collections: [Collection], in context: ModelContext) {
        for collection in collections {
            let id = collection.id
            let descriptor = FetchDescriptor<StoredCollection>(predicate: #Predicate { $0.id == id })
            if (try? context.fetch(descriptor).first) != nil { continue }
            context.insert(StoredCollection(collection: collection))
        }
        try? context.save()
    }

    /// Persisted groups, in display order. Empty when nothing was ever imported.
    @MainActor
    static func fetchCollections(in context: ModelContext) -> [Collection] {
        let descriptor = FetchDescriptor<StoredCollection>(sortBy: [SortDescriptor(\.sortOrder)])
        return (try? context.fetch(descriptor))?.map { $0.toCollection() } ?? []
    }

    /// Persisted subscriptions, in stored order. Empty when nothing was ever imported.
    @MainActor
    static func fetchSubscriptions(in context: ModelContext) -> [Subscription] {
        let descriptor = FetchDescriptor<StoredSubscription>(sortBy: [SortDescriptor(\.sortOrder)])
        return (try? context.fetch(descriptor))?.map { $0.toSubscription() } ?? []
    }

    /// The persisted library for launch restore: groups + subscriptions as
    /// last imported. Returns nil when nothing was ever imported, so the
    /// caller keeps the (labelled) sample data instead of blanking the UI.
    @MainActor
    static func loadLibrary(in context: ModelContext) -> (collections: [Collection], subscriptions: [Subscription])? {
        let collections = fetchCollections(in: context)
        let subscriptions = fetchSubscriptions(in: context)
        guard !collections.isEmpty || !subscriptions.isEmpty else { return nil }
        return (collections, subscriptions)
    }
}
