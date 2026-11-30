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
    var imageURLString: String?
    var isSaved: Bool
    var isRead: Bool
    var savedAt: Date?
    /// When this row was last (re)fetched. Drives the Today cache: rows
    /// older than 24h are stale and never shown on cold start (see
    /// `fetchCachedTodayPapers`). Nil only for rows written before this
    /// field existed; those are treated as expired.
    var cachedAt: Date?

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
        self.imageURLString = paper.imageURL?.absoluteString
        self.isSaved = false
        self.isRead = false
        self.savedAt = nil
        self.cachedAt = Date()
    }

    /// Refreshes the stored metadata from a newly fetched copy of the
    /// same paper. Never touches isSaved / isRead / savedAt: a refresh
    /// must not un-save or un-read a paper.
    func update(from paper: Paper) {
        title = paper.title
        authorsJSON = (try? JSONEncoder().encode(paper.authors)).flatMap { String(data: $0, encoding: .utf8) } ?? "[]"
        doi = paper.doi
        pmid = paper.pmid
        arxivId = paper.arxivId
        journal = paper.journal
        publishedAt = paper.publishedAt
        abstractText = paper.abstract
        keywordsJSON = (try? JSONEncoder().encode(paper.keywords)).flatMap { String(data: $0, encoding: .utf8) } ?? "[]"
        source = paper.source
        sourceTypeRaw = paper.sourceType.rawValue
        openAccess = paper.openAccess
        pdfURLString = paper.pdfUrl?.absoluteString
        imageURLString = paper.imageURL?.absoluteString
        cachedAt = Date()
    }

    func toPaper() -> Paper {
        let authors = (try? JSONDecoder().decode([Author].self, from: Data(authorsJSON.utf8))) ?? []
        let keywords = (try? JSONDecoder().decode([String].self, from: Data(keywordsJSON.utf8))) ?? []
        return Paper(
            id: id, title: title, authors: authors, doi: doi, pmid: pmid, arxivId: arxivId,
            journal: journal, publishedAt: publishedAt, abstract: abstractText, keywords: keywords,
            source: source, sourceType: SourceType(rawValue: sourceTypeRaw) ?? .rss,
            openAccess: openAccess, pdfUrl: pdfURLString.flatMap(URL.init(string:)),
            imageURL: imageURLString.flatMap(URL.init(string:)), versions: []
        )
    }
}

/// Migration note (2026-11-30): unreadCount / lastCheckedAt /
/// websiteURLString / updateFrequencyRaw / lastError were added with
/// defaults (0 / nil / "Daily"); SwiftData lightweight migration handles
/// existing stores, no manual migration step. Rows written before the
/// new columns existed read back as 0 / nil / .daily.
@Model
final class StoredSubscription {
    @Attribute(.unique) var id: UUID
    var title: String
    var feedURLString: String?
    var websiteURLString: String?
    var sourceTypeRaw: String
    var collectionID: UUID?
    var feedStatusRaw: String
    var isPaused: Bool
    var sortOrder: Int
    /// Unread badge count for this subscription. Only ever changed by
    /// AppState (refresh adds genuinely new papers, opening a paper
    /// subtracts one); the store just holds the number.
    var unreadCount: Int = 0
    var lastCheckedAt: Date?
    /// Raw value of UpdateFrequency (.hourly/.daily/.alternateDays/
    /// .weekly/.manual). Stored as a String so an unknown future value
    /// degrades to .daily instead of failing the row.
    var updateFrequencyRaw: String = UpdateFrequency.daily.rawValue
    var lastError: String?

    init(subscription: Subscription, sortOrder: Int = 0) {
        self.id = subscription.id
        self.title = subscription.title
        self.feedURLString = subscription.feedURL?.absoluteString
        self.websiteURLString = subscription.websiteURL?.absoluteString
        self.sourceTypeRaw = subscription.sourceType.rawValue
        self.collectionID = subscription.collectionID
        self.feedStatusRaw = subscription.feedStatus.rawValue
        self.isPaused = subscription.isPaused
        self.sortOrder = sortOrder
        self.unreadCount = subscription.unreadCount
        self.lastCheckedAt = subscription.lastCheckedAt
        self.updateFrequencyRaw = subscription.updateFrequency.rawValue
        self.lastError = subscription.lastError
    }

    func toSubscription() -> Subscription {
        Subscription(
            id: id, title: title,
            feedURL: feedURLString.flatMap(URL.init(string:)),
            websiteURL: websiteURLString.flatMap(URL.init(string:)),
            sourceType: SourceType(rawValue: sourceTypeRaw) ?? .rss,
            collectionID: collectionID,
            feedStatus: FeedStatus(rawValue: feedStatusRaw) ?? .unknown,
            updateFrequency: UpdateFrequency(rawValue: updateFrequencyRaw) ?? .daily,
            isPaused: isPaused,
            unreadCount: unreadCount,
            lastCheckedAt: lastCheckedAt,
            lastError: lastError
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
    /// Upserts papers into the Today cache. A row that already exists has
    /// its metadata refreshed (and its cachedAt touched) but keeps its
    /// isSaved / isRead / savedAt — a refresh must never un-save or
    /// un-read a paper. Pass `isRead` / `isSaved` only when the caller
    /// knows the flag's new value (open-in-Reader, toggle-save); nil
    /// leaves the stored flag alone.
    @MainActor
    static func upsertPapers(_ papers: [Paper], in context: ModelContext, isRead: Bool? = nil, isSaved: Bool? = nil) {
        for paper in papers {
            let id = paper.id
            let descriptor = FetchDescriptor<StoredPaper>(predicate: #Predicate { $0.id == id })
            if let row = try? context.fetch(descriptor).first {
                row.update(from: paper)
                applyPaperFlags(row, isRead: isRead, isSaved: isSaved)
            } else {
                let row = StoredPaper(paper: paper)
                applyPaperFlags(row, isRead: isRead, isSaved: isSaved)
                context.insert(row)
            }
        }
        try? context.save()
    }

    /// Applies explicit isRead / isSaved flags to a row (insert or
    /// update path). `savedAt` follows isSaved: set on save, cleared
    /// on un-save.
    private static func applyPaperFlags(_ row: StoredPaper, isRead: Bool?, isSaved: Bool?) {
        if let isRead { row.isRead = isRead }
        if let isSaved {
            row.isSaved = isSaved
            row.savedAt = isSaved ? (row.savedAt ?? Date()) : nil
        }
    }

    /// All stored paper ids, for "is this paper new?" checks at refresh
    /// time. No paper bodies are loaded.
    @MainActor
    static func fetchPaperIDs(in context: ModelContext) -> Set<String> {
        let descriptor = FetchDescriptor<StoredPaper>()
        return Set((try? context.fetch(descriptor))?.map(\.id) ?? [])
    }

    /// Every stored paper, newest first. Used to rebuild the download
    /// index from filenames (title -> id mapping) at launch.
    @MainActor
    static func fetchPapers(in context: ModelContext) -> [Paper] {
        let descriptor = FetchDescriptor<StoredPaper>(sortBy: [SortDescriptor(\.publishedAt, order: .reverse)])
        return (try? context.fetch(descriptor))?.map { $0.toPaper() } ?? []
    }

    /// Saved (bookmarked) papers, most recently saved first. This is
    /// what restores AppState.savedPapers at launch.
    @MainActor
    static func fetchSavedPapers(in context: ModelContext) -> [Paper] {
        let descriptor = FetchDescriptor<StoredPaper>(
            predicate: #Predicate { $0.isSaved == true },
            sortBy: [SortDescriptor(\.savedAt, order: .reverse)])
        return (try? context.fetch(descriptor))?.map { $0.toPaper() } ?? []
    }

    /// Ids of every paper already marked read, for the "decrement unread
    /// only once per paper" guard in AppState.recordRead.
    @MainActor
    static func fetchReadPaperIDs(in context: ModelContext) -> Set<String> {
        let descriptor = FetchDescriptor<StoredPaper>(predicate: #Predicate { $0.isRead == true })
        return Set((try? context.fetch(descriptor))?.map(\.id) ?? [])
    }

    /// The Today cache: papers fetched within the last `maxAge` seconds,
    /// newest first. Rows with no cachedAt (written before the field
    /// existed) count as expired and are never returned, so a cold start
    /// can never show a cache older than a day. The age filter runs in
    /// Swift, not in the predicate — the corpus is a daily digest, and
    /// it keeps the fetch free of optional-comparison predicate edge cases.
    @MainActor
    static func fetchCachedTodayPapers(maxAge: TimeInterval, in context: ModelContext) -> [Paper] {
        let cutoff = Date().addingTimeInterval(-maxAge)
        let descriptor = FetchDescriptor<StoredPaper>(sortBy: [SortDescriptor(\.publishedAt, order: .reverse)])
        let rows = (try? context.fetch(descriptor)) ?? []
        return rows.filter { ($0.cachedAt ?? .distantPast) >= cutoff }.map { $0.toPaper() }
    }

    /// Marks one paper read, inserting its row when the paper was never
    /// cached (e.g. opened from Search or a detail page). Returns true
    /// when the paper was already read, so the caller can skip the
    /// unread-count decrement for a re-open.
    @MainActor
    @discardableResult
    static func markPaperRead(_ paper: Paper, in context: ModelContext) -> Bool {
        let id = paper.id
        let descriptor = FetchDescriptor<StoredPaper>(predicate: #Predicate { $0.id == id })
        if let row = try? context.fetch(descriptor).first {
            let wasRead = row.isRead
            row.isRead = true
            try? context.save()
            return wasRead
        }
        let row = StoredPaper(paper: paper)
        row.isRead = true
        context.insert(row)
        try? context.save()
        return false
    }

    /// Sets one paper's saved flag, inserting its row when the paper was
    /// never cached. Un-saving keeps the row (it may still be in the
    /// Today cache or the read history); only the flag flips.
    @MainActor
    static func setPaperSaved(_ paper: Paper, isSaved: Bool, in context: ModelContext) {
        upsertPapers([paper], in: context, isSaved: isSaved)
    }

    /// Marks every stored paper read (AppState.markAllRead). Does not
    /// delete anything.
    @MainActor
    static func markAllPapersRead(in context: ModelContext) {
        let descriptor = FetchDescriptor<StoredPaper>()
        for row in (try? context.fetch(descriptor)) ?? [] {
            row.isRead = true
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

    // MARK: - Deletes / renames / updates (2026-11-30, Feeds fix)

    /// Deletes one subscription from SwiftData. Callers must remove it
    /// from `AppState.subscriptions` as well; deleting from memory alone
    /// is what made "deleted" subscriptions come back after relaunch.
    @MainActor
    static func deleteSubscription(_ id: UUID, in context: ModelContext) {
        deleteSubscriptions([id], in: context)
    }

    /// Deletes several subscriptions from SwiftData.
    @MainActor
    static func deleteSubscriptions(_ ids: [UUID], in context: ModelContext) {
        guard !ids.isEmpty else { return }
        let idSet = Set(ids)
        let descriptor = FetchDescriptor<StoredSubscription>()
        let rows = (try? context.fetch(descriptor)) ?? []
        for row in rows where idSet.contains(row.id) {
            context.delete(row)
        }
        try? context.save()
    }

    /// Deletes one collection (group) from SwiftData. Does NOT touch
    /// subscriptions: the caller decides first whether they move to
    /// "Uncategorised" or are deleted with the group.
    @MainActor
    static func deleteCollection(_ id: UUID, in context: ModelContext) {
        let descriptor = FetchDescriptor<StoredCollection>(predicate: #Predicate { $0.id == id })
        if let row = try? context.fetch(descriptor).first {
            context.delete(row)
        }
        try? context.save()
    }

    /// Renames a collection in SwiftData. No-op when the collection was
    /// never persisted (e.g. a sample-data group): the in-memory rename
    /// in the view still applies.
    @MainActor
    static func renameCollection(_ id: UUID, to name: String, in context: ModelContext) {
        let descriptor = FetchDescriptor<StoredCollection>(predicate: #Predicate { $0.id == id })
        guard let row = try? context.fetch(descriptor).first else { return }
        row.name = name
        try? context.save()
    }

    /// Updates the persisted fields of a subscription that already has a
    /// row. Writes the full field set: title, feed URL, website URL,
    /// source type, collection, status, paused, update frequency,
    /// unread count, last checked time and last error. Never inserts: a
    /// subscription that only lives in memory must not leak into the
    /// store through an update.
    @MainActor
    static func updateSubscription(_ subscription: Subscription, in context: ModelContext) {
        let id = subscription.id
        let descriptor = FetchDescriptor<StoredSubscription>(predicate: #Predicate { $0.id == id })
        guard let row = try? context.fetch(descriptor).first else { return }
        row.title = subscription.title
        row.feedURLString = subscription.feedURL?.absoluteString
        row.websiteURLString = subscription.websiteURL?.absoluteString
        row.sourceTypeRaw = subscription.sourceType.rawValue
        row.collectionID = subscription.collectionID
        row.feedStatusRaw = subscription.feedStatus.rawValue
        row.isPaused = subscription.isPaused
        row.updateFrequencyRaw = subscription.updateFrequency.rawValue
        row.unreadCount = subscription.unreadCount
        row.lastCheckedAt = subscription.lastCheckedAt
        row.lastError = subscription.lastError
        try? context.save()
    }

    /// Batch version of `updateSubscription`: updates every row that
    /// already exists, leaves the stored order untouched.
    @MainActor
    static func updateSubscriptions(_ subscriptions: [Subscription], in context: ModelContext) {
        for subscription in subscriptions {
            updateSubscription(subscription, in: context)
        }
    }

    /// Persists a drag-to-reorder: the stored `sortOrder` of each existing
    /// row becomes its index in the given (in-memory) order.
    @MainActor
    static func saveSubscriptionOrder(_ subscriptions: [Subscription], in context: ModelContext) {
        for (index, subscription) in subscriptions.enumerated() {
            let id = subscription.id
            let descriptor = FetchDescriptor<StoredSubscription>(predicate: #Predicate { $0.id == id })
            guard let row = try? context.fetch(descriptor).first else { continue }
            row.sortOrder = index
        }
        try? context.save()
    }

    /// Same as `saveSubscriptionOrder`, for collections: persists the
    /// drag/menu reorder of groups so it survives relaunch (previously
    /// the collection order was only written back to memory).
    @MainActor
    static func saveCollectionOrder(_ collections: [Collection], in context: ModelContext) {
        for (index, collection) in collections.enumerated() {
            let id = collection.id
            let descriptor = FetchDescriptor<StoredCollection>(predicate: #Predicate { $0.id == id })
            guard let row = try? context.fetch(descriptor).first else { continue }
            row.sortOrder = index
        }
        try? context.save()
    }

    /// Persisted subscriptions, in stored order. Empty when nothing was ever imported.
    @MainActor
    static func fetchSubscriptions(in context: ModelContext) -> [Subscription] {
        let descriptor = FetchDescriptor<StoredSubscription>(sortBy: [SortDescriptor(\.sortOrder)])
        return (try? context.fetch(descriptor))?.map { $0.toSubscription() } ?? []
    }

    /// The persisted library for launch restore: groups + subscriptions as
    /// last imported. Returns nil when nothing was ever imported, so the
    /// caller keeps the empty first-launch state. (SampleData is empty;
    /// there is no sample fallback any more.)
    @MainActor
    static func loadLibrary(in context: ModelContext) -> (collections: [Collection], subscriptions: [Subscription])? {
        let collections = fetchCollections(in: context)
        let subscriptions = fetchSubscriptions(in: context)
        guard !collections.isEmpty || !subscriptions.isEmpty else { return nil }
        return (collections, subscriptions)
    }
}
